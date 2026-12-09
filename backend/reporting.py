from collections import Counter, defaultdict
from itertools import combinations

from flask import abort
from sqlalchemy import select

from . import campus
from .database.models import Catalog, ElectiveInterest, Term, Version, db


def register(app, allow, body):
    @app.route("/api/term/<int:term_id>/electives", methods=["GET", "POST"])
    @allow("student")
    def electives(term_id):
        from flask import g, request

        term = db.get_or_404(Term, term_id)
        sections = {row.code: row.data for row in campus.entries(term.id, "section")}
        interests = db.session.scalars(select(ElectiveInterest).filter_by(term_id=term_id, user_id=g.user.id)).all()
        previous = {row.section: row for row in interests}
        if request.method == "POST":
            values = body().get("sections", [])
            if not isinstance(values, list) or len(values) > 12 or any(not isinstance(code, str) or code not in sections for code in values):
                campus.fail("Select up to 12 sections from this term.")
            chosen = set(values)
            for code in previous.keys() - chosen:
                db.session.delete(previous[code])
            for code in chosen - previous.keys():
                db.session.add(ElectiveInterest(term_id=term_id, user_id=g.user.id, section=code))
            db.session.commit()
        else:
            chosen = set(previous) & sections.keys()
        required = campus.access_sections(g.user, term.id)
        version = db.session.get(Version, term.current_id) if term.current_id else None
        rows = version.entries if version else []
        conflicts = combination_conflicts(rows, chosen | required, required, g.user.id)
        return {
            "sections": [{"code": code, "name": row["name"], "department": row["department"]}
                         for code, row in sorted(sections.items()) if code not in required],
            "chosen": sorted(chosen - required), "has_timetable": version is not None,
            "conflicts": [{"first": first, "second": second, "date": when,
                           "first_name": sections.get(first, {}).get("name", first),
                           "second_name": sections.get(second, {}).get("name", second)}
                          for (first, second), when in sorted(conflicts.items())],
        }

    @app.get("/api/term/<int:term_id>/insights")
    @allow("admin")
    def insights(term_id):
        term = db.get_or_404(Term, term_id)
        version = db.session.get(Version, term.current_id) if term.current_id else None
        if not version:
            return {"available": False, "groups": [], "rooms": [], "electives": []}
        rooms = {row.code: row.data for row in campus.entries(term.id, "room")}
        sections = {row.code: row.data for row in campus.entries(term.id, "section")}
        by_cohort = defaultdict(list)
        usage = defaultdict(lambda: [0, 0, 0])
        for row in version.entries:
            occurrences = len(row["dates"])
            minutes = (row["end"] - row["start"]) * occurrences
            use = usage[row["room"]]
            use[0] += occurrences
            use[1] += minutes
            use[2] += minutes * row["size"]
            group = sections.get(row["section"], {}).get("group")
            if group:
                for when in row["dates"]:
                    by_cohort[group, when].append(row)
        health = defaultdict(Counter)
        for (group, _), sessions in by_cohort.items():
            sessions.sort(key=lambda row: row["start"])
            metrics = health[group]
            metrics["days"] += 1
            metrics["early"] += sessions[0]["start"] < 540
            metrics["late"] += max(row["end"] for row in sessions) > 1020
            for first, second in zip(sessions, sessions[1:]):
                metrics["gap"] += second["start"] - first["end"] >= 90
                metrics["travel"] += first["campus"] != second["campus"]
        intents = defaultdict(set)
        for item in db.session.scalars(select(ElectiveInterest).filter_by(term_id=term.id)):
            intents[item.user_id].add(item.section)
        elective_demand = Counter()
        for selected in intents.values():
            elective_demand.update(combination_conflicts(version.entries, selected).keys())
        return {
            "available": True,
            "groups": [{"group": group, **{key: counts[key] for key in ("days", "early", "late", "gap", "travel")}}
                       for group, counts in sorted(health.items())],
            "rooms": [{"room": code, "occurrences": use[0], "hours": round(use[1] / 60, 1),
                       "seat_fit": round(use[2] * 100 / (rooms[code]["capacity"] * use[1])) if code in rooms and use[1] else None}
                      for code, use in sorted(usage.items())],
            "electives": [{"first": first, "second": second, "demand": demand}
                          for (first, second), demand in elective_demand.most_common(30)],
        }

    @app.post("/api/term/<int:term_id>/capacity")
    @allow("admin")
    def capacity(term_id):
        term = db.get_or_404(Term, term_id)
        record = body()
        code = campus.text(record.get("section"), "Section", 70)
        section = db.session.scalar(select(Catalog).filter_by(term_id=term.id, kind="section", code=code))
        if not section:
            abort(404)
        expected = campus.integer(record.get("size"), "Expected enrollment", 1, 10000)
        data = section.data
        rooms = campus.entries(term_id, "room")
        eligible = {
            label: [row.code for row in rooms if row.data["capacity"] >= size and set(equipment).issubset(row.data["features"])]
            for label, size, equipment in (
                ("lecture_rooms", expected, data["features"]),
                ("lab_rooms", min(data["batch"], expected), data["lab_features"]),
            )
        }
        batches = (expected + data["batch"] - 1) // data["batch"] if data["labs"] else 0
        previous = (data["size"] + data["batch"] - 1) // data["batch"] if data["labs"] else 0
        return {**eligible, "section": code, "expected": expected, "old_batches": previous,
                "new_batches": batches, "lab_meetings": (batches - previous) * data["labs"],
                "has_lectures": bool(data["lectures"])}


def combination_conflicts(rows, selected, required=(), user_id=None):
    by_section = defaultdict(list)
    for row in rows:
        if row["section"] in selected and (row["section"] not in required or user_id in row["audience"]):
            by_section[row["section"]].append(row)
    found = {}
    for first, second in combinations(sorted(by_section), 2):
        if first in required and second in required:
            continue
        for one in by_section[first]:
            for two in by_section[second]:
                overlap = one["start"] < two["end"] and two["start"] < one["end"]
                dates = set(one["dates"]).intersection(two["dates"]) if overlap else set()
                if dates:
                    existing = found.get((first, second))
                    found[first, second] = min(min(dates), existing) if existing else min(dates)
    return found
