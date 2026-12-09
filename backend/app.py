import hmac
import io
import csv
import hashlib
import os
import re
import secrets
import ssl
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

import click
from flask import (Flask, abort, g, jsonify, request, send_file,
                   send_from_directory, session)
from sqlalchemy import select, text, update
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.pool import NullPool
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash
from werkzeug.utils import secure_filename

from . import campus
from . import scheduler
from .database.models import Audit, Catalog, ChangeRequest, Enrollment, Job, Note, NoteAttachment, Notice, Term, User, Version, db, utcnow
from .reporting import register as register_reports


project_dir = Path(__file__).resolve().parents[1]
frontend_dir = project_dir / "frontend"
serverless = os.environ.get("VERCEL") == "1" or os.environ.get("INTERVAL_RUNTIME") == "vercel"
app = Flask(__name__, instance_path=str(project_dir / "instance"),
            static_folder=None if serverless else str(frontend_dir / "assets"), static_url_path="/assets")
if serverless:
    @app.get("/assets/<path:filename>", endpoint="static")
    def serve_asset(filename):
        return send_from_directory(frontend_dir / "assets", filename)
database = os.environ.get("DATABASE_URL")
if not database and os.environ.get("DB_HOST"):
    database = URL.create("mysql+pymysql", username=os.environ.get("DB_USER", "interval"),
                          password=os.environ["MYSQL_PASSWORD"], host=os.environ["DB_HOST"],
                          port=int(os.environ.get("DB_PORT", "3306")),
                          database=os.environ.get("DB_NAME", "interval"), query={"charset": "utf8mb4"})
engine_options = {"poolclass": NullPool} if serverless else {"pool_pre_ping": True}
ca_bundle = os.environ.get("DB_SSL_CA")
ca_pem = os.environ.get("DB_SSL_CA_PEM")
if ca_bundle or ca_pem:
    if not database or not str(database).startswith("mysql+pymysql"):
        raise RuntimeError("A MySQL connection is required to configure a MySQL CA.")
    tls = ssl.create_default_context(cafile=ca_bundle, cadata=ca_pem)
    engine_options["connect_args"] = {"ssl": tls}
if serverless and (not database or not str(database).startswith("mysql+pymysql") or not (ca_bundle or ca_pem)):
    raise RuntimeError("Vercel requires a MySQL connection and a trusted MySQL CA. Set DATABASE_URL and DB_SSL_CA_PEM.")
secret = os.environ.get("SECRET_KEY")
if database and (not secret or len(secret) < 32):
    raise RuntimeError("Set SECRET_KEY to at least 32 random characters for deployed databases.")
app.config.update(
    SECRET_KEY=secret or secrets.token_hex(32),
    SQLALCHEMY_DATABASE_URI=database or "sqlite:///interval.db",
    SQLALCHEMY_ENGINE_OPTIONS=engine_options,
    SESSION_COOKIE_SECURE=serverless or os.environ.get("COOKIE_SECURE") == "1",
    SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    MAX_CONTENT_LENGTH=(4 if serverless else 12) * 1024 * 1024,
)
if not serverless:
    Path(app.instance_path).mkdir(exist_ok=True)
db.init_app(app)
upload_dir = Path(os.environ.get("UPLOAD_DIR", str(Path(app.instance_path) / "uploads"))).resolve()
campus_zone = ZoneInfo(os.environ.get("CAMPUS_TZ", "Asia/Kolkata"))
login_attempts = {}
login_lock = Lock()


@app.before_request
def request_context():
    if request.endpoint != "worker_tick" and request.method not in {"GET", "HEAD", "OPTIONS"}:
        expected = session.get("csrf", "")
        supplied = request.headers.get("X-CSRF-Token", "")
        if not expected or not hmac.compare_digest(expected, supplied):
            campus.fail("This session has expired. Reload the page and try again.", 403)
    g.user = db.session.get(User, session["user"]) if "user" in session else None


@app.after_request
def response_headers(response):
    response.headers.setdefault("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if request.endpoint != "static":
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.errorhandler(HTTPException)
def http_error(error):
    return jsonify(error=error.description), error.code


@app.errorhandler(IntegrityError)
def data_error(_error):
    db.session.rollback()
    return jsonify(error="An item already uses this code or email. Refresh and try again."), 409


def allow(*roles):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            if not g.user:
                campus.fail("Sign in to continue.", 401)
            if roles and g.user.role not in roles:
                campus.fail("Your account does not have access to this action.", 403)
            return function(*args, **kwargs)
        return wrapped
    return decorate


def body():
    result = request.get_json()
    if not isinstance(result, dict):
        campus.fail("Send an object with the request.")
    return result


def term_by_id(term_id):
    return db.get_or_404(Term, term_id)


def term_json(term):
    return {key: getattr(term, key) for key in ("id", "name", "revision", "current_id", "holidays", "travel")} | {
        "starts": term.starts.isoformat(), "ends": term.ends.isoformat(),
    }


def user_json(user):
    return {key: getattr(user, key) for key in ("id", "name", "email", "role", "department", "email_alerts", "reminder_minutes")}


def version_json(version, full=False):
    item = {"id": version.id, "title": version.title, "revision": version.revision, "count": len(version.entries),
            "missing": version.missing, "published": version.published.isoformat() + "Z" if version.published else None,
            "created": version.created.isoformat() + "Z", "options": version.options}
    if full:
        item["entries"] = safe_entries(version.entries, g.user)
    return item


def safe_entries(rows, user):
    if user.role == "teacher":
        rows = [item for item in rows if item["teacher"] == user.id]
    elif user.role == "student":
        rows = [item for item in rows if user.id in item["audience"]]
    return [{key: value for key, value in item.items() if key not in {"audience", "resources"}} for item in rows]


def snapshot(term, previous=None, options=None):
    return scheduler.make_snapshot(term, campus.entries(term.id),
        db.session.scalars(select(Enrollment).filter_by(term_id=term.id)).all(),
        previous.entries if previous else [], options or {})


def draft(term, version_id):
    version = db.get_or_404(Version, version_id)
    if version.term_id != term.id:
        abort(404)
    return version


def request_json(item):
    return {key: getattr(item, key) for key in ("id", "owner_id", "section", "kind", "state", "response", "body")}


@app.get("/")
def index():
    return send_from_directory(frontend_dir, "index.html")


@app.get("/health")
def health():
    try:
        db.session.execute(select(Term.id).limit(1))
    except SQLAlchemyError:
        app.logger.exception("Database readiness check failed")
        return {"status": "unavailable"}, 503
    return {"status": "ok", "database": db.engine.dialect.name}


@app.route("/api/internal/worker", methods=["GET", "POST"])
def worker_tick():
    secret = os.environ.get("CRON_SECRET", "")
    authorization = request.headers.get("Authorization", "")
    if len(secret) < 32 or not hmac.compare_digest(authorization.encode(), f"Bearer {secret}".encode()):
        abort(401)
    from .worker import run_tick

    if db.engine.dialect.name != "mysql":
        return {"ok": True, "activity": run_tick(app)}
    schema = db.engine.url.database or ""
    lock = "interval-worker-" + hashlib.sha256(schema.encode()).hexdigest()[:40]
    with db.engine.connect() as connection:
        acquired = connection.execute(text("SELECT GET_LOCK(:name, 0)"), {"name": lock}).scalar()
        if acquired != 1:
            return {"ok": True, "activity": "busy"}
        try:
            return {"ok": True, "activity": run_tick(app)}
        finally:
            connection.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": lock})


@app.post("/api/login")
def login():
    record = body()
    identifier = str(record.get("email", "")).strip().lower()[:190]
    key = (request.remote_addr, identifier)
    now = monotonic()
    with login_lock:
        if len(login_attempts) > 2000:
            for old in list(login_attempts):
                if login_attempts[old][0] <= now:
                    login_attempts.pop(old)
            if len(login_attempts) > 4000:
                campus.fail("Too many sign-in attempts. Try again later.", 429)
        expiry, attempts = login_attempts.get(key, (now + 300, 0))
        if expiry <= now:
            expiry, attempts = now + 300, 0
        if attempts >= 12:
            campus.fail("Too many sign-in attempts. Try again in five minutes.", 429)
        login_attempts[key] = (expiry, attempts + 1)
    user = db.session.scalar(select(User).filter_by(email=identifier))
    password = str(record.get("password", ""))
    portal = record.get("portal")
    permitted = {"student": ("student",), "teacher": ("teacher",), "operations": ("admin", "scheduler")}
    if not user or len(password) > 128 or not check_password_hash(user.password, password) or user.role not in permitted.get(portal, ()):
        campus.fail("Check your email, password, and selected portal.", 401)
    with login_lock:
        login_attempts.pop(key, None)
    session.clear()
    session.permanent = True
    session["user"] = user.id
    session["csrf"] = secrets.token_urlsafe(32)
    return {"user": user_json(user), "csrf": session["csrf"]}


@app.post("/api/logout")
def logout():
    session.clear()
    return {"ok": True}


@app.get("/api/session")
def session_info():
    csrf = session.setdefault("csrf", secrets.token_urlsafe(32))
    if not g.user:
        return {"user": None, "csrf": csrf}
    terms = db.session.scalars(select(Term).order_by(Term.starts.desc(), Term.id.desc())).all()
    return {"user": user_json(g.user), "terms": [term_json(term) for term in terms], "csrf": csrf,
            "attachment_limit_mb": 3 if serverless else 11,
            "database": db.engine.dialect.name if g.user.role == "admin" else None,
            "today": datetime.now(campus_zone).date().isoformat(), "minute": datetime.now(campus_zone).hour * 60 + datetime.now(campus_zone).minute}


@app.post("/api/account")
@allow()
def account():
    record = body()
    g.user.email_alerts = bool(record.get("email_alerts"))
    g.user.reminder_minutes = campus.integer(record.get("reminder_minutes", 0), "Reminder", 0, 120)
    if record.get("new_password"):
        if not check_password_hash(g.user.password, str(record.get("password", ""))[:128]):
            campus.fail("Your current password is incorrect.")
        g.user.password = campus.password_hash(record["new_password"])
    db.session.commit()
    return {"user": user_json(g.user)}


@app.get("/api/term/<int:term_id>")
@allow()
def term_detail(term_id):
    term = term_by_id(term_id)
    user = g.user
    admin = user.role == "admin"
    operators = user.role in ("admin", "scheduler")
    sections = campus.access_sections(user, term_id)
    roster = db.session.scalars(select(Enrollment).filter_by(term_id=term.id)).all() if admin else []
    people_query = select(User).order_by(User.name)
    if not admin:
        people_query = people_query.where(User.role == "teacher")
    people = [user_json(person) if admin else {"id": person.id, "name": person.name, "role": person.role}
              for person in db.session.scalars(people_query)]
    current = db.session.get(Version, term.current_id) if term.current_id else None
    now = datetime.now(campus_zone)
    today, minute = now.date().isoformat(), now.hour * 60 + now.minute
    in_use = {row["room"] for row in current.entries if today in row["dates"] and row["start"] <= minute < row["end"]} if current else set()
    catalog = defaultdict(list)
    for row in campus.entries(term_id):
        if row.kind == "section" and row.code not in sections and not admin:
            continue
        if row.kind == "staff" and not operators and row.code != str(user.id):
            continue
        catalog[row.kind].append({"code": row.code, **row.data})
    requests = db.session.scalars(select(ChangeRequest).filter_by(term_id=term_id).order_by(ChangeRequest.id.desc())).all()
    return {
        "term": term_json(term), "catalog": catalog, "people": people, "sections": sorted(sections),
        "room_states": {row["code"]: (
            "Outside room hours" if now.weekday() not in row["days"] or not row["opens"] <= minute < row["closes"]
            else "In use" if row["code"] in in_use else "Available now" if current else "Unpublished"
        ) for row in catalog["room"]},
        "enrollments": [{"user_id": item.user_id, "section": item.section} for item in roster],
        "current": version_json(current, True) if current else None,
        "requests": [request_json(item) for item in requests if admin or item.owner_id == user.id
                     or (user.role == "scheduler" and item.section in sections)],
    }


@app.post("/api/terms")
@allow("admin")
def term_create():
    record = body()
    start, end = campus.date_value(record.get("starts")), campus.date_value(record.get("ends"))
    if not 0 <= (end - start).days <= 366:
        campus.fail("A term must span no more than 367 days.")
    holiday_dates = sorted({campus.date_value(item.strip()) for item in map(str, campus.split_values(record.get("holidays"))) if item.strip()})
    if any(not start <= item <= end for item in holiday_dates):
        campus.fail("Holidays must be within the term.")
    term = Term(name=campus.text(record.get("name"), "Term"), starts=start, ends=end,
                holidays=[item.isoformat() for item in holiday_dates],
                travel=campus.integer(record.get("travel", 30), "Campus travel minutes", 0, 180))
    db.session.add(term)
    db.session.flush()
    if record.get("copy"):
        origin = term_by_id(campus.integer(record["copy"], "Previous term", 1, 2147483647))
        for row in campus.entries(origin.id):
            if row.kind != "closure":
                db.session.add(Catalog(term_id=term.id, kind=row.kind, code=row.code, data=row.data))
    campus.revision(term, g.user, "Created academic term")
    db.session.commit()
    return {"term": term_json(term)}, 201


@app.post("/api/users")
@allow("admin")
def user_create():
    user = campus.new_user(body())
    db.session.add(user)
    db.session.commit()
    return {"user": user_json(user)}, 201


@app.post("/api/term/<int:term_id>/catalog/<kind>")
@allow("admin", "scheduler")
def catalog_save(term_id, kind):
    term = term_by_id(term_id)
    if request.files.get("file"):
        records = campus.catalog_csv(request.files["file"].read())
        preview = request.form.get("preview") == "1"
    else:
        records, preview = [body()], False
    for number, record in enumerate(records, start=1):
        try:
            campus.store_catalog(term, kind, record, g.user)
        except HTTPException as error:
            if len(records) > 1:
                campus.fail(f"CSV row {number + 1} — {error.description}", error.code)
            raise
    if preview:
        db.session.rollback()
    else:
        campus.revision(term, g.user, f"Saved {len(records)} {kind} records")
        db.session.commit()
    return {"count": len(records), "preview": preview}


@app.delete("/api/term/<int:term_id>/catalog/<kind>/<code>")
@allow("admin", "scheduler")
def catalog_remove(term_id, kind, code):
    term = term_by_id(term_id)
    row = db.session.scalar(select(Catalog).filter_by(term_id=term_id, kind=kind, code=code))
    if not row:
        abort(404)
    if g.user.role == "scheduler" and (kind != "section" or row.data["department"] != g.user.department):
        abort(403)
    if kind == "room" and any(item.data["room"] == code for item in campus.entries(term_id, "closure")):
        campus.fail("Remove this room’s closure records first.", 409)
    if kind == "section" and (db.session.scalar(select(Enrollment.id).filter_by(term_id=term_id, section=code).limit(1))
                              or db.session.scalar(select(Note.id).filter_by(term_id=term_id, section=code).limit(1))):
        campus.fail("A section with enrollments or materials cannot be removed.", 409)
    db.session.delete(row)
    campus.revision(term, g.user, f"Removed {kind} {code}")
    db.session.commit()
    return {"ok": True}


@app.post("/api/term/<int:term_id>/enrollments")
@allow("admin")
def enrollment_save(term_id):
    term = term_by_id(term_id)
    file = request.files.get("file")
    records = campus.catalog_csv(file.read()) if file else [body()]
    preview = request.form.get("preview") == "1" if file else False
    sections = {row.code for row in campus.entries(term_id, "section")}
    for number, record in enumerate(records, start=1):
        code = campus.text(record.get("section", record.get("code")), "Section", 70)
        user = db.session.get(User, campus.integer(record.get("user_id"), "Student", 1, 2147483647))
        if code not in sections or not user or user.role != "student":
            campus.fail(f"Entry {number} requires an existing section and student account.")
        existing = db.session.scalar(select(Enrollment).filter_by(term_id=term_id, section=code, user_id=user.id))
        if not existing and not record.get("remove"):
            db.session.add(Enrollment(term_id=term_id, section=code, user_id=user.id))
        elif existing and record.get("remove"):
            db.session.delete(existing)
    if preview:
        db.session.rollback()
    else:
        campus.revision(term, g.user, f"Updated {len(records)} enrollments")
        db.session.commit()
    return {"count": len(records), "preview": preview}


@app.get("/api/term/<int:term_id>/versions")
@allow("admin")
def versions(term_id):
    term_by_id(term_id)
    rows = db.session.scalars(select(Version).filter_by(term_id=term_id).order_by(Version.id.desc()).limit(50))
    logs = db.session.scalars(select(Audit).filter_by(term_id=term_id).order_by(Audit.id.desc()).limit(35))
    return {"versions": [version_json(item) for item in rows], "audit": [
        {"action": item.action, "at": item.created.isoformat() + "Z",
         "actor": db.session.get(User, item.actor_id).name} for item in logs]}


@app.get("/api/term/<int:term_id>/version/<int:version_id>")
@allow("admin")
def version_get(term_id, version_id):
    return version_json(draft(term_by_id(term_id), version_id), True)


@app.post("/api/term/<int:term_id>/jobs")
@allow("admin")
def job_create(term_id):
    term = term_by_id(term_id)
    record = body()
    mode = record.get("mode", "generate")
    if mode not in ("generate", "repair", "benchmark", "stress"):
        campus.fail("Select a valid scheduling operation.")
    if not campus.entries(term.id, "room") or not campus.entries(term.id, "section"):
        campus.fail("Add rooms and sections before generating a timetable.")
    if mode in ("repair", "stress") and not term.current_id:
        campus.fail("Publish a timetable before running a repair or stress test.")
    active = db.session.scalar(select(Job.id).where(Job.term_id == term_id, Job.state.in_(["queued", "running"])).limit(1))
    if active:
        campus.fail(f"Run #{active} is already in progress.", 409)
    locked = record.get("locked") or []
    if not isinstance(locked, list) or len(locked) > 5000 or any(not isinstance(key, str) for key in locked):
        campus.fail("Invalid locked classes.")
    prefer = record.get("prefer", "balanced")
    if prefer not in ("balanced", "compact", "capacity"):
        campus.fail("Select a valid scheduling preference.")
    closures = [campus.normalize("closure", record["closure"], term)] if mode == "repair" and record.get("closure") else []
    source_id = record.get("source_id") or term.current_id
    if source_id:
        draft(term, campus.integer(source_id, "Source draft", 1, 2147483647))
    if mode in ("repair", "stress"):
        source_id = term.current_id
    job = Job(term_id=term.id, owner_id=g.user.id, mode=mode, payload={
        "revision": term.revision, "source_id": source_id, "prefer": prefer,
        "locked": locked, "closures": closures, "title": campus.text(record.get("title") or {
            "generate": "Generated timetable", "repair": "Room closure repair",
            "benchmark": "Algorithm comparison", "stress": "Timetable stress test",
        }[mode], "Run name"),
        "limit": campus.integer(record.get("limit") or 15, "Solver time limit", 2, 120),
    })
    db.session.add(job)
    db.session.commit()
    return {"id": job.id, "state": job.state}, 202


@app.get("/api/term/<int:term_id>/jobs/<int:job_id>")
@allow("admin")
def job_status(term_id, job_id):
    job = db.get_or_404(Job, job_id)
    if job.term_id != term_id:
        abort(404)
    return {"id": job.id, "state": job.state, "mode": job.mode, "result": job.result}


@app.post("/api/term/<int:term_id>/jobs/<int:job_id>/cancel")
@allow("admin")
def job_cancel(term_id, job_id):
    db.session.execute(update(Job).where(Job.term_id == term_id, Job.id == job_id,
                       Job.state.in_(["queued", "running"])).values(state="cancelled", touched=utcnow()))
    db.session.commit()
    return {"ok": True}


@app.post("/api/term/<int:term_id>/version/<int:version_id>/move")
@allow("admin")
def version_move(term_id, version_id):
    term = term_by_id(term_id)
    version = draft(term, version_id)
    record = body()
    if version.revision != term.revision:
        campus.fail("Term input changed. Generate a new draft before moving this class.", 409)
    state = snapshot(term, version, version.options)
    key = record.get("key")
    item = next((row for row in version.entries if row["key"] == key), None)
    demand = state["demands"].get(item.get("origin", key) if item else key)
    if not demand:
        abort(404)
    if item and item.get("once"):
        demand = {**demand, "key": key, "origin": item["origin"], "once": item["once"]}
    elif item and set(item["dates"]) != set(scheduler.dates_for(state, item["day"], item["pattern"])):
        campus.fail("This recurring class has date-specific changes. Generate a fresh draft to move the whole series.", 409)
    other = [row for row in version.entries if row["key"] != key]
    if record.get("alternatives"):
        return {"options": [{k: candidate[k] for k in ("room", "day", "start", "cost")}
                            for candidate in scheduler.choices_for(state, other, demand)[:18]]}
    room = campus.text(record.get("room"), "Room", 70)
    day = campus.integer(record.get("day"), "Day", 0, 5)
    start = campus.minute(record.get("start"), "Start")
    option = scheduler.candidate(state, demand, room, day, start)
    if not option:
        campus.fail("This placement fails capacity, equipment, availability, or closure requirements.", 409)
    conflict = next((reason for row in other if (reason := scheduler.blocked_by(state, option, row))), None)
    if conflict:
        campus.fail(conflict, 409)
    updated = Version(term_id=term.id, author_id=g.user.id, revision=term.revision,
                      title=version.title[:106] + " · edited", entries=[*other, option],
                      missing=[row for row in version.missing if row["key"] != key], options=version.options)
    db.session.add(updated)
    db.session.add(Audit(term_id=term.id, actor_id=g.user.id, action=f"Moved {key} to {room}"[:180]))
    db.session.commit()
    return version_json(updated, True)


@app.post("/api/term/<int:term_id>/version/<int:version_id>/swap")
@allow("admin")
def version_swap(term_id, version_id):
    term = term_by_id(term_id)
    version = draft(term, version_id)
    record = body()
    if version.published or version.revision != term.revision:
        campus.fail("Open a current draft to search for a swap.", 409)
    key = str(record.get("key", ""))
    if not any(item["key"] == key for item in version.missing):
        campus.fail("Choose an unassigned class.")
    state = snapshot(term, version, version.options)
    moves = scheduler.swap_chain(state, key, version.entries)
    response = {"moves": safe_entries(moves, g.user)}
    if moves and record.get("save"):
        replaced = {item["key"] for item in moves}
        updated = Version(term_id=term.id, author_id=g.user.id, revision=term.revision,
            title=version.title[:104] + " · swap chain", options=version.options,
            entries=[row for row in version.entries if row["key"] not in replaced] + moves,
            missing=[row for row in version.missing if row["key"] != key])
        db.session.add(updated)
        db.session.add(Audit(term_id=term.id, actor_id=g.user.id, action=f"Saved swap chain for {key}"[:180]))
        db.session.commit()
        response["version"] = version_json(updated, True)
    return response


@app.post("/api/term/<int:term_id>/version/<int:version_id>/fork")
@allow("admin")
def version_fork(term_id, version_id):
    term = term_by_id(term_id)
    source = draft(term, version_id)
    if not source.published or term.revision != source.revision:
        campus.fail("Generate a fresh draft because the campus data or current timetable changed.", 409)
    version = Version(term_id=term.id, author_id=g.user.id, revision=term.revision,
                      title=source.title[:104] + " · working copy", entries=source.entries,
                      missing=[], options={})
    db.session.add(version)
    db.session.commit()
    return version_json(version, True)


@app.post("/api/term/<int:term_id>/version/<int:version_id>/publish")
@allow("admin")
def version_publish(term_id, version_id):
    term = term_by_id(term_id)
    version = draft(term, version_id)
    # Claim the term before validating so only one concurrent publish wins.
    if version.published and term.current_id == version.id:
        return version_json(version, True)
    if version.revision != term.revision:
        campus.fail("Campus data or the published timetable changed. Generate a fresh draft.", 409)
    claimed = db.session.execute(update(Term).where(Term.id == term.id, Term.revision == version.revision)
                                 .values(revision=Term.revision + 1)).rowcount
    if not claimed:
        campus.fail("The term changed during publication. Refresh and try again.", 409)
    old = db.session.get(Version, term.current_id) if term.current_id else None
    issues = scheduler.validate(snapshot(term, version, version.options), version.entries)
    if version.missing or issues or not version.entries:
        return jsonify(error="Resolve the unassigned sessions or conflicts before publishing.",
                       details=issues[:20]), 409
    for index, closure in enumerate(version.options.get("closures", [])):
        db.session.add(Catalog(term_id=term.id, kind="closure",
                       code=f"publish-{version.id}-{index}", data=closure))
    published = Version(term_id=term.id, author_id=g.user.id, revision=term.revision, title=version.title,
                        entries=version.entries, missing=[], options={}, published=utcnow())
    db.session.add(published)
    db.session.flush()
    term.current_id = published.id
    db.session.add(Audit(term_id=term.id, actor_id=g.user.id, action=f"Published timetable #{published.id}"))
    campus.schedule_notices(term, old, published)
    db.session.commit()
    return version_json(published, True)


@app.get("/api/term/<int:term_id>/notes")
@allow()
def notes(term_id):
    term_by_id(term_id)
    permitted = campus.access_sections(g.user, term_id)
    rows = db.session.scalars(select(Note).where(Note.term_id == term_id,
              Note.section.in_(permitted)).order_by(Note.id.desc())).all()
    return {"notes": [{"id": item.id, "section": item.section, "title": item.title, "body": item.body,
                "file": item.file_name, "published": item.published, "own": item.teacher_id == g.user.id,
                "created": item.created.isoformat() + "Z"} for item in rows
                if item.published or item.teacher_id == g.user.id]}


@app.post("/api/term/<int:term_id>/notes")
@allow("teacher")
def note_save(term_id):
    term_by_id(term_id)
    record = request.form
    code = campus.text(record.get("section"), "Section", 70)
    if code not in campus.access_sections(g.user, term_id):
        abort(403)
    note_id = record.get("id")
    if note_id:
        item = db.get_or_404(Note, campus.integer(note_id, "Note", 1, 2147483647))
        if item.term_id != term_id or item.teacher_id != g.user.id or item.section != code:
            abort(403)
    else:
        item = Note(term_id=term_id, teacher_id=g.user.id, section=code)
        db.session.add(item)
    item.title = campus.text(record.get("title"), "Title")
    item.body = campus.text(record.get("body"), "Notes", 15000, True)
    publish = record.get("publish") == "1"
    changed = publish and not item.published
    item.published = publish
    file = request.files.get("file")
    content = None
    old_key = item.file_key
    if file and file.filename:
        name = secure_filename(file.filename)
        extension = Path(name).suffix.lower()
        content = file.read()
        max_bytes = (3 if serverless else 11) * 1024 * 1024
        if len(content) > max_bytes:
            campus.fail(f"Attachments may be up to {max_bytes // (1024 * 1024)} MB.", 413)
        supported = {".pdf": b"%PDF-", ".pptx": b"PK\x03\x04", ".docx": b"PK\x03\x04"}
        if not name or extension not in supported or not content.startswith(supported[extension]):
            campus.fail("Upload a PDF, PPTX, or DOCX file.")
        item.file_key = secrets.token_hex(16) + extension
        item.file_name = name[:190]
    if not item.body and not item.file_key:
        campus.fail("Add notes or an attachment.")
    db.session.flush()
    if content is not None:
        db.session.merge(NoteAttachment(note_id=item.id, content=content))
    if changed:
        key = f"note-{item.id}-{secrets.token_hex(6)}"
        recipients = campus.users_in_section(term_id, code) - {g.user.id}
        for user in db.session.scalars(select(User).where(User.id.in_(recipients), User.role == "student")):
            campus.notice(key, user, f"New materials · {code}", item.title, f"/?term={term_id}#materials")
    db.session.commit()
    if content is not None and old_key and not serverless:
        (upload_dir / old_key).unlink(missing_ok=True)
    return {"id": item.id}


@app.get("/api/files/<int:note_id>")
@allow()
def drive(note_id):
    item = db.get_or_404(Note, note_id)
    if not item.file_key or (item.teacher_id != g.user.id and (
            not item.published or item.section not in campus.access_sections(g.user, item.term_id))):
        abort(404)
    attachment = db.session.get(NoteAttachment, item.id)
    if attachment:
        return send_file(io.BytesIO(attachment.content), as_attachment=True,
                         download_name=item.file_name, mimetype="application/octet-stream")
    if serverless:
        abort(404)
    return send_from_directory(upload_dir, item.file_key, as_attachment=True,
                               download_name=item.file_name, mimetype="application/octet-stream")


@app.get("/api/notices")
@allow()
def notices():
    rows = db.session.scalars(select(Notice).filter_by(user_id=g.user.id).order_by(Notice.id.desc()).limit(100))
    return {"notices": [{"id": item.id, "title": item.title, "body": item.body, "url": item.url,
                         "read": item.read, "created": item.created.isoformat() + "Z"} for item in rows]}


@app.post("/api/notices/read")
@allow()
def notice_read():
    notice_id = body().get("id")
    query = update(Notice).where(Notice.user_id == g.user.id)
    if notice_id:
        query = query.where(Notice.id == campus.integer(notice_id, "Notice", 1, 2147483647))
    db.session.execute(query.values(read=True))
    db.session.commit()
    return {"ok": True}


@app.post("/api/term/<int:term_id>/requests")
@allow("student", "teacher")
def request_create(term_id):
    term_by_id(term_id)
    record = body()
    section = campus.text(record.get("section"), "Section", 70)
    if section not in campus.access_sections(g.user, term_id):
        abort(403)
    kinds = {"teacher": ("Swap request", "Makeup class", "Equipment request", "Availability"),
             "student": ("Timetable conflict", "Room issue")}
    if record.get("kind") not in kinds[g.user.role]:
        campus.fail("Select a request type.")
    item = ChangeRequest(term_id=term_id, owner_id=g.user.id, section=section, kind=record["kind"],
                         body=campus.text(record.get("body"), "Details", 2000))
    db.session.add(item)
    db.session.flush()
    row = db.session.scalar(select(Catalog).filter_by(term_id=term_id, kind="section", code=section))
    for user in db.session.scalars(select(User).where(
            (User.role == "admin") | ((User.role == "scheduler") & (User.department == row.data["department"])))):
        campus.notice(f"request-{item.id}", user, item.kind, f"{g.user.name} · {section}", f"/?term={term_id}#requests")
    db.session.commit()
    return request_json(item), 201


@app.post("/api/term/<int:term_id>/requests/<int:item_id>")
@allow("admin", "scheduler")
def request_resolve(term_id, item_id):
    item = db.get_or_404(ChangeRequest, item_id)
    if item.term_id != term_id or item.section not in campus.access_sections(g.user, term_id):
        abort(403)
    record = body()
    state = record.get("state")
    if state not in ("approved", "declined"):
        campus.fail("Select Approve or Decline.")
    changed = db.session.execute(update(ChangeRequest).where(ChangeRequest.id == item.id, ChangeRequest.state == "open")
        .values(state=state, response=campus.text(record.get("response"), "Reply", 2000))).rowcount
    if not changed:
        campus.fail("This request has already been resolved.", 409)
    campus.notice(f"resolved-{item.id}", db.session.get(User, item.owner_id), f"Request {state}",
                  item.response, f"/?term={term_id}#requests", email=True)
    db.session.commit()
    return request_json(item)


def escape_ics(value):
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


@app.get("/api/term/<int:term_id>/calendar.ics")
@allow()
def calendar_export(term_id):
    term = term_by_id(term_id)
    version = db.session.get(Version, term.current_id) if term.current_id else None
    rows = safe_entries(version.entries, g.user) if version else []
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Interval//Campus timetable//EN", "CALSCALE:GREGORIAN"]
    for row in rows:
        for when in row["dates"]:
            day = date.fromisoformat(when)
            midnight = datetime.combine(day, datetime.min.time(), campus_zone)
            start = (midnight + timedelta(minutes=row["start"])).astimezone(timezone.utc)
            end = (midnight + timedelta(minutes=row["end"])).astimezone(timezone.utc)
            stamp = version.published.strftime("%Y%m%dT%H%M%SZ")
            lines.extend(["BEGIN:VEVENT", f"UID:{row.get('origin', row['key'])}-{when}-{term_id}@interval",
                          f"DTSTAMP:{stamp}", f"DTSTART:{start:%Y%m%dT%H%M%SZ}", f"DTEND:{end:%Y%m%dT%H%M%SZ}",
                          f"SUMMARY:{escape_ics(row['title'] + ' · ' + row['kind'])}",
                          f"LOCATION:{escape_ics(row['room'] + ' · ' + row['building'])}", "END:VEVENT"])
    lines.append("END:VCALENDAR")
    return send_file(io.BytesIO(("\r\n".join(lines) + "\r\n").encode()), mimetype="text/calendar",
                     as_attachment=True, download_name="interval-timetable.ics")


@app.get("/api/term/<int:term_id>/export.csv")
@allow("admin")
def csv_export(term_id):
    term = term_by_id(term_id)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["section", "meeting", "room", "date", "start", "end"])
    version = db.session.get(Version, term.current_id) if term.current_id else None
    if version:
        for row in version.entries:
            for when in row["dates"]:
                writer.writerow([row["section"], row["kind"], row["room"], when,
                                 scheduler.clock(row["start"]), scheduler.clock(row["end"])])
    return send_file(io.BytesIO(output.getvalue().encode()), mimetype="text/csv",
                     as_attachment=True, download_name="interval-timetable.csv")


@app.cli.command("init-db")
def init_db():
    db.create_all()
    click.echo("Database schema ready.")


@app.cli.command("create-admin")
@click.option("--email", prompt=True)
@click.option("--name", prompt=True)
@click.password_option()
def create_admin(email, name, password):
    user = campus.new_user(dict(email=email, name=name, role="admin", password=password))
    db.session.add(user)
    db.session.commit()
    click.echo(f"Created admin {user.email}.")


@app.cli.command("seed-sample")
@click.option("--admin-email", prompt=True)
def sample_command(admin_email):
    actor = db.session.scalar(select(User).filter_by(email=admin_email.lower(), role="admin"))
    if not actor:
        raise click.ClickException("Create an admin account first.")
    term, password = campus.seed_sample(actor)
    click.echo(f"Created {term.name}. Sample accounts use this password: {password}")


@app.cli.command("worker")
@click.option("--once", is_flag=True)
def run_worker(once):
    from .worker import run
    run(app, once)


register_reports(app, allow, body)
