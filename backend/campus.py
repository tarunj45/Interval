import csv
import io
import os
import re
import secrets
from datetime import date, timedelta

from flask import abort
from sqlalchemy import select, update
from werkzeug.security import generate_password_hash

from .database.models import Audit, Catalog, Delivery, Enrollment, Notice, Term, User, db


ROLES = ("admin", "scheduler", "teacher", "student")
CODE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,69}")
EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def fail(message, status=400):
    abort(status, description=message)


def text(value, name, maximum=120, optional=False):
    value = str(value or "").strip()
    if (not value and not optional) or len(value) > maximum:
        fail(f"{name} must contain {'at most' if optional else '1 to'} {maximum} characters.")
    return value


def integer(value, name, minimum, maximum):
    try:
        number = int(value)
        if isinstance(value, float) and value != number:
            raise ValueError
    except (ValueError, TypeError):
        fail(f"{name} must be a whole number.")
    if not minimum <= number <= maximum:
        fail(f"{name} must be between {minimum} and {maximum}.")
    return number


def date_value(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        fail("Enter a valid calendar date.")


def minute(value, label):
    if isinstance(value, str) and ":" in value:
        parts = value.split(":")
        try:
            hour, mins = map(int, parts)
            if not 0 <= mins < 60:
                raise ValueError
            value = hour * 60 + mins
        except ValueError:
            fail(f"{label} requires a time in HH:MM format.")
    result = integer(value, label, 0, 1440)
    if result % 30:
        fail(f"{label} must use a 30-minute increment.")
    return result


def split_values(value):
    if isinstance(value, list):
        return value
    return re.split(r"[,;]", str(value or ""))


def features(value):
    return sorted({text(item, "Equipment", 45).lower() for item in split_values(value) if str(item).strip()})


def availability(record):
    days = sorted({integer(value, "Weekday", 0, 5) for value in split_values(record.get("days", "0,1,2,3,4")) if str(value).strip()})
    opens = minute(record.get("opens", "08:00"), "Opening time")
    closes = minute(record.get("closes", "18:00"), "Closing time")
    if not days or opens >= closes:
        fail("Set at least one weekday and a closing time after opening.")
    return {"days": days, "opens": opens, "closes": closes}


def entries(term_id, kind=None):
    query = select(Catalog).where(Catalog.term_id == term_id)
    if kind:
        query = query.where(Catalog.kind == kind)
    return db.session.scalars(query.order_by(Catalog.kind, Catalog.code)).all()


def users_in_section(term_id, section):
    students = set(db.session.scalars(select(Enrollment.user_id).where(
        Enrollment.term_id == term_id, Enrollment.section == section,
    )))
    row = db.session.scalar(select(Catalog).filter_by(term_id=term_id, kind="section", code=section))
    if row:
        students.update([row.data["teacher"], *row.data.get("lab_staff", [])])
    return students


def access_sections(user, term_id):
    if user.role == "student":
        return set(db.session.scalars(select(Enrollment.section).filter_by(term_id=term_id, user_id=user.id)))
    rows = entries(term_id, "section")
    if user.role == "teacher":
        return {row.code for row in rows if user.id in {row.data["teacher"], *row.data.get("lab_staff", [])}}
    if user.role == "scheduler":
        return {row.code for row in rows if row.data["department"] == user.department}
    return {row.code for row in rows}


def revision(term, actor, action):
    # An in-database increment prevents two concurrent edits losing a revision.
    db.session.execute(update(Term).where(Term.id == term.id).values(revision=Term.revision + 1))
    db.session.add(Audit(term_id=term.id, actor_id=actor.id, action=action[:180]))


def password_hash(value):
    value = str(value or "")
    if not 12 <= len(value) <= 128:
        fail("Use a password between 12 and 128 characters.")
    return generate_password_hash(value)


def new_user(record):
    email = text(record.get("email"), "Email", 190).lower()
    if not EMAIL.fullmatch(email):
        fail("Enter a valid email address.")
    role = record.get("role")
    if role not in ROLES:
        fail("Select a valid account role.")
    department = text(record.get("department"), "Department", 100, role != "scheduler")
    return User(
        email=email, name=text(record.get("name"), "Name"), role=role,
        department=department, password=password_hash(record.get("password")),
    )


def staff_id(value):
    user = db.session.get(User, integer(value, "Teacher", 1, 2147483647))
    if not user or user.role != "teacher":
        fail("Select an existing teacher account.")
    return user.id


def normalize(kind, record, term):
    if kind == "room":
        return {
            "name": text(record.get("name"), "Room name"),
            "campus": text(record.get("campus"), "Campus", 60),
            "building": text(record.get("building"), "Building", 60),
            "floor": text(record.get("floor"), "Floor", 20, True),
            "capacity": integer(record.get("capacity"), "Capacity", 1, 10000),
            "features": features(record.get("features")),
            **availability(record),
        }
    if kind == "section":
        pattern = record.get("pattern") or "weekly"
        if pattern not in ("weekly", "odd", "even"):
            fail("Select a valid recurrence.")
        result = {
            "name": text(record.get("name"), "Course name"),
            "department": text(record.get("department"), "Department", 100),
            "teacher": staff_id(record.get("teacher")),
            "lab_staff": list(dict.fromkeys(staff_id(item) for item in split_values(record.get("lab_staff")) if str(item).strip())),
            "group": text(record.get("group"), "Cohort", 80, True),
            "size": integer(record.get("size"), "Expected enrollment", 1, 10000),
            "lectures": integer(record.get("lectures", 0), "Lectures", 0, 6),
            "labs": integer(record.get("labs", 0), "Labs per batch", 0, 6),
            "lecture_length": minute(record.get("lecture_length", 60), "Lecture duration"),
            "lab_length": minute(record.get("lab_length", 120), "Lab duration"),
            "batch": integer(record.get("batch", 30), "Batch size", 1, 10000),
            "features": features(record.get("features")),
            "lab_features": features(record.get("lab_features")),
            "pattern": pattern,
        }
        if not result["lectures"] and not result["labs"]:
            fail("A section needs at least one lecture or lab.")
        if min(result["lecture_length"], result["lab_length"]) < 30:
            fail("Class durations must be at least 30 minutes.")
        if result["labs"] and (result["size"] + result["batch"] - 1) // result["batch"] > 30:
            fail("Set a batch size that produces at most 30 lab batches.")
        return result
    if kind == "staff":
        return {**availability(record)}
    if kind == "closure":
        room = text(record.get("room"), "Room code", 70)
        if not db.session.scalar(select(Catalog).filter_by(term_id=term.id, code=room, kind="room")):
            fail("Select an existing room.")
        first, last = date_value(record.get("from")), date_value(record.get("through"))
        if not term.starts <= first <= last <= term.ends:
            fail("The closure must fit inside the term.")
        return {"room": room, "from": first.isoformat(), "through": last.isoformat(),
                "reason": text(record.get("reason"), "Reason", 180, True)}
    fail("Unknown catalog type.")


def store_catalog(term, kind, record, actor):
    code = text(record.get("code"), "Code", 70)
    if not CODE.fullmatch(code):
        fail("Codes may use letters, digits, periods, hyphens, and underscores.")
    row = db.session.scalar(select(Catalog).filter_by(term_id=term.id, kind=kind, code=code))
    data = normalize(kind, record, term)
    if actor.role == "scheduler" and (kind != "section"
            or data["department"] != actor.department
            or (row and row.data["department"] != actor.department)):
        fail("This catalog is outside your department permissions.", 403)
    if kind == "staff":
        staff_id(code)
    if row:
        row.data = data
    else:
        db.session.add(Catalog(term_id=term.id, kind=kind, code=code, data=data))


def catalog_csv(content):
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
        if not reader.fieldnames or "code" not in reader.fieldnames:
            fail("The CSV needs a code column.")
        rows = list(reader)
    except (UnicodeError, csv.Error):
        fail("Use a valid UTF-8 CSV file.")
    if not rows or len(rows) > 10000:
        fail("Upload between 1 and 10,000 data rows.")
    return rows


def notice(key, user, title, body, url, email=False):
    item = Notice(event_key=key, user_id=user.id, title=title, body=body, url=url)
    db.session.add(item)
    if email and user.email_alerts and os.environ.get("SMTP_HOST"):
        db.session.flush()
        db.session.add(Delivery(notice_id=item.id))


def schedule_notices(term, old, new):
    from .scheduler import clock

    def per_user(version):
        result = {}
        if not version:
            return result
        for row in version.entries:
            key = row.get("origin", row["key"])
            copy = (row["title"], row["room"], row["start"], row["end"])
            for recipient in {row["teacher"], *row["audience"]}:
                target = result.setdefault(recipient, {})
                for day in row["dates"]:
                    target[key, day] = copy
        return result

    before, after = per_user(old), per_user(new)
    for user_id in sorted(before.keys() | after.keys()):
        previous, current = before.get(user_id, {}), after.get(user_id, {})
        differences = [key for key in sorted(previous.keys() | current.keys())
                       if previous.get(key) != current.get(key)]
        if not differences:
            continue
        today = date.today().isoformat()
        upcoming = sorted((key for key in differences if key[1] >= today), key=lambda key: key[1])
        if old and not upcoming:
            continue
        lines = []
        for key in upcoming[:8]:
            first, second = previous.get(key), current.get(key)
            before_text = f"{clock(first[2])} in {first[1]}" if first else "Unscheduled"
            after_text = f"{clock(second[2])} in {second[1]}" if second else "Cancelled"
            lines.append(f"{key[1]} · {(second or first)[0]} · {before_text} → {after_text}")
        if len(upcoming) > 8:
            lines.append(f"Open the timetable for {len(upcoming) - 8} more changes.")
        user = db.session.get(User, user_id)
        if user:
            notice(f"schedule-{new.id}", user,
                   "Timetable updated" if old else "Timetable published",
                   "\n".join(lines) or f"The timetable for {term.name} is available.",
                   f"/?term={term.id}#board", email=True)


def seed_sample(actor):
    if db.session.scalar(select(Term).limit(1)):
        fail("Sample data is available for an empty installation.")
    now = date.today()
    first = now - timedelta(days=now.weekday())
    term = Term(name="Northbridge · current term", starts=first, ends=first + timedelta(weeks=12, days=5),
                holidays=[], travel=30)
    db.session.add(term)
    db.session.flush()
    password = os.environ.get("SAMPLE_PASSWORD") or secrets.token_urlsafe(15)
    for name, email, role, department in [
        ("Maya Rao", "maya@northbridge.example", "teacher", "Computing"),
        ("Ishan Shah", "ishan@northbridge.example", "teacher", "Engineering"),
        ("Nina Joseph", "nina@northbridge.example", "teacher", "Computing"),
        ("Aarav Mehta", "aarav@northbridge.example", "student", "Computing"),
        ("Anika Das", "anika@northbridge.example", "student", "Engineering"),
        ("Dev Patel", "dev@northbridge.example", "scheduler", "Computing"),
    ]:
        db.session.add(new_user(dict(name=name, email=email, role=role, department=department, password=password)))
    db.session.flush()
    people = {user.email.split("@")[0]: user.id for user in db.session.scalars(select(User))}
    rooms = [
        ("A101", "Ada Hall", "North", "Academic Block", "Ground", 80, "projector,step-free"),
        ("A202", "Turing Studio", "North", "Academic Block", "2", 56, "projector"),
        ("L201", "Systems Lab", "North", "Innovation Centre", "2", 36, "projector,computers,step-free"),
        ("L305", "Robotics Lab", "North", "Innovation Centre", "3", 32, "projector,computers,robotics"),
        ("B104", "Hopper Hall", "South", "Engineering Block", "Ground", 100, "projector,step-free"),
        ("B210", "Design Studio", "South", "Engineering Block", "2", 45, "projector,computers"),
    ]
    for code, name, campus, building, floor, capacity, equipment in rooms:
        store_catalog(term, "room", dict(code=code, name=name, campus=campus, building=building,
                                         floor=floor, capacity=capacity, features=equipment), actor)
    sections = [
        ("CS201", "Data Structures", "Computing", "maya", "CS Year 2", 64, 3, 1, "computers"),
        ("CS220", "Database Systems", "Computing", "nina", "CS Year 2", 56, 3, 1, "computers"),
        ("CS312", "Human–Computer Interaction", "Computing", "nina", "CS Year 3", 43, 3, 1, "computers"),
        ("EE231", "Control Systems", "Engineering", "ishan", "EE Year 2", 52, 3, 1, "robotics"),
        ("EE250", "Embedded Computing", "Engineering", "ishan", "EE Year 2", 40, 2, 1, "computers"),
        ("CS205", "Discrete Mathematics", "Computing", "maya", "CS Year 2", 62, 3, 0, ""),
        ("CS303", "Computer Networks", "Computing", "maya", "CS Year 3", 44, 3, 1, "computers"),
        ("EE303", "Signal Processing", "Engineering", "ishan", "EE Year 3", 47, 3, 1, "computers"),
    ]
    for code, name, department, teacher, group, size, lectures, labs, equipment in sections:
        store_catalog(term, "section", dict(code=code, name=name, department=department,
            teacher=people[teacher], group=group, size=size, lectures=lectures, labs=labs,
            features="projector", lab_features=equipment, batch=30), actor)
    for user, courses in {"aarav": ["CS201", "CS220", "CS205"], "anika": ["EE231", "EE250", "EE303"]}.items():
        for code in courses:
            db.session.add(Enrollment(term_id=term.id, user_id=people[user], section=code))
    revision(term, actor, "Imported fictional Northbridge campus")
    db.session.commit()
    return term, password
