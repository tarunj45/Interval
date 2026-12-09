from collections import Counter, defaultdict
from datetime import date, timedelta
from itertools import combinations
from time import monotonic

from ortools.sat.python import cp_model


DAYS = range(6)
STEP = 30


def clock(value):
    return f"{value // 60:02}:{value % 60:02}"


def placements(days, starts, ends):
    for day in days:
        for start in range(starts, ends, STEP):
            yield day, start


def make_snapshot(term, catalog, enrollments, existing, options):
    rooms = {row.code: row.data for row in catalog if row.kind == "room"}
    sections = {row.code: row.data for row in catalog if row.kind == "section"}
    staff = {row.code: row.data for row in catalog if row.kind == "staff"}
    closures = [row.data for row in catalog if row.kind == "closure"]
    for item in options.get("closures", []):
        if item not in closures:
            closures.append(item)
    roster = defaultdict(list)
    for entry in enrollments:
        roster[entry.section].append(entry.user_id)
    demands = {}
    for code, section in sections.items():
        students = sorted(roster[code])
        size = max(section["size"], len(students))
        labs = (size + section["batch"] - 1) // section["batch"]
        for kind, count, duration, batches in (
            ("Lecture", section["lectures"], section["lecture_length"], 1),
            ("Lab", section["labs"], section["lab_length"], labs),
        ):
            for batch in range(batches):
                if kind == "Lab":
                    teacher = (section.get("lab_staff") or [section["teacher"]])
                    teacher = teacher[batch % len(teacher)]
                    start = batch * section["batch"]
                    audience = students[start:start + section["batch"]]
                    capacity = min(section["batch"], size - start)
                else:
                    teacher, audience, capacity = section["teacher"], students, size
                for number in range(count):
                    meeting_type = "LEC" if kind == "Lecture" else "LAB"
                    key = f"{code}:{meeting_type}:{batch + 1}:{number + 1}"
                    group = section["group"]
                    # Model unknown enrollments conservatively as a shared cohort.
                    resources = [f"teacher:{teacher}"]
                    if group:
                        resources.append(f"cohort:{group}")
                    demands[key] = {
                        "key": key, "section": code, "title": section["name"],
                        "kind": kind, "batch": batch + 1 if kind == "Lab" else 0,
                        "teacher": teacher, "size": capacity, "length": duration,
                        "features": section["lab_features"] if kind == "Lab" else section["features"],
                        "pattern": section["pattern"], "audience": audience,
                        "resources": resources,
                        "series": f"{code}:{kind}:{batch}",
                    }
    # A token per pair of audiences captures elective clashes without one
    # occupancy constraint per enrolled student.
    audiences = defaultdict(list)
    reusable = {}
    for item in demands.values():
        identity = (item["section"], item["kind"], item["batch"])
        if identity not in reusable:
            reusable[identity] = item
            for student in item["audience"]:
                audiences[student].append(identity)
    shared = {tuple(sorted(pair)) for groups in audiences.values()
              for pair in combinations(groups, 2)}
    tokens = defaultdict(list)
    for number, (left, right) in enumerate(sorted(shared)):
        token = f"audience:{number}"
        tokens[left].append(token)
        tokens[right].append(token)
    for item in demands.values():
        identity = (item["section"], item["kind"], item["batch"])
        item["resources"] += tokens[identity]
    return {
        "starts": term.starts.isoformat(), "ends": term.ends.isoformat(),
        "holidays": term.holidays, "travel": term.travel,
        "rooms": rooms, "staff": staff, "demands": demands,
        "closures": closures, "existing": existing, "options": options,
    }


def dates_for(snapshot, day, pattern):
    cache = snapshot.setdefault("_dates", {})
    if (day, pattern) in cache:
        return cache[day, pattern]
    first = date.fromisoformat(snapshot["starts"])
    last = date.fromisoformat(snapshot["ends"])
    start = first + timedelta(days=(day - first.weekday()) % 7)
    monday = first - timedelta(days=first.weekday())
    dates = []
    while start <= last:
        week = (start - monday).days // 7
        if (pattern == "weekly" or (week % 2 == 0) == (pattern == "odd")):
            day_code = start.isoformat()
            if day_code not in snapshot["holidays"]:
                dates.append(day_code)
        start += timedelta(days=7)
    cache[day, pattern] = dates
    return dates


def fixed_and_demands(snapshot):
    options = snapshot["options"]
    existing = {item["key"]: item for item in snapshot["existing"]}
    if options.get("mode") == "repair":
        fixed, repair = [], []
        for row in existing.values():
            original_key = row.get("origin", row["key"])
            demand = snapshot["demands"].get(original_key)
            if not demand:
                continue
            affected = {
                day for closure in snapshot["closures"]
                if closure["room"] == row["room"] or closure.get("teacher") == row["teacher"]
                for day in row["dates"]
                if closure["from"] <= day <= closure["through"]
            }
            keep = sorted(set(row["dates"]) - affected)
            if keep:
                fixed.append({**row, "dates": keep})
            for day in sorted(affected):
                repair.append({
                    **demand, "key": f"{original_key}@{day}", "origin": original_key,
                    "once": day, "original": row,
                })
        return fixed, repair
    locked = set(options.get("locked", []))
    return (
        [existing[key] for key in sorted(locked & existing.keys() & snapshot["demands"].keys())],
        [item for key, item in snapshot["demands"].items() if key not in locked or key not in existing],
    )


def eligible_rooms(snapshot, demand):
    return [(code, room) for code, room in sorted(snapshot["rooms"].items())
            if room["capacity"] >= demand["size"]
            and set(demand["features"]).issubset(room["features"])]


def candidate(snapshot, demand, code, day, start):
    room = snapshot["rooms"].get(code)
    staff = snapshot["staff"].get(str(demand["teacher"]), {})
    end = start + demand["length"]
    if not room or room["capacity"] < demand["size"] or set(demand["features"]) - set(room["features"]):
        return None
    if day not in room["days"] or not room["opens"] <= start < end <= room["closes"]:
        return None
    if staff and (day not in staff["days"] or not staff["opens"] <= start < end <= staff["closes"]):
        return None
    date_keys = dates_for(snapshot, day, demand["pattern"])
    if demand.get("once"):
        when = demand["once"]
        date_keys = [when] if date.fromisoformat(when).weekday() == day and when not in snapshot["holidays"] else []
    if not date_keys:
        return None
    if any((closure["room"] == code or closure.get("teacher") == demand["teacher"])
           and any(closure["from"] <= when <= closure["through"] for when in date_keys)
           for closure in snapshot["closures"]):
        return None
    original = demand.get("original")
    cost = min(8, (room["capacity"] - demand["size"]) // 10)
    cost += 4 if start < 540 or end > 990 else 0
    if original:
        cost += (abs(start - original["start"]) // STEP) * 3
        cost += 10 if original["campus"] != room["campus"] else 0
    preferred = snapshot["options"].get("prefer", "balanced")
    if preferred == "compact":
        cost += max(0, (start - 600) // STEP)
    elif preferred == "capacity":
        cost += (room["capacity"] - demand["size"]) // 5
    return {
        **demand, "room": code, "room_name": room["name"], "building": room["building"],
        "campus": room["campus"], "day": day, "start": start, "end": end,
        "dates": date_keys, "cost": cost,
    }


def blocked_by(snapshot, item, other):
    if not set(item["dates"]).intersection(other["dates"]):
        return None
    overlap = item["start"] < other["end"] and other["start"] < item["end"]
    shared = set(item["resources"]).intersection(other["resources"])
    if overlap and item["room"] == other["room"]:
        return f"Room is booked by {other['title']}"
    if overlap and shared:
        subject = "Instructor" if any(key.startswith("teacher:") for key in shared) else "Student group"
        return f"{subject} overlaps with {other['title']}"
    if shared and item["campus"] != other["campus"]:
        gap = max(item["start"] - other["end"], other["start"] - item["end"])
        if gap < snapshot["travel"]:
            return f"Insufficient campus travel time after or before {other['title']}"
    if item["series"] == other["series"] and not item.get("once") and not other.get("once"):
        return f"{item['kind']} meetings in the same series must use different days"
    return None


def validate(snapshot, entries):
    issues = []
    groups = defaultdict(list)
    demand_dates = defaultdict(set)
    for item in entries:
        key = item.get("origin", item["key"])
        demand = snapshot["demands"].get(key)
        if not demand:
            issues.append(f"{key} no longer exists in this term")
            continue
        possible = candidate({**snapshot, "closures": []}, demand, item["room"], item["day"], item["start"])
        if (not possible or possible["campus"] != item["campus"] or possible["end"] != item["end"]
                or possible["resources"] != item["resources"] or possible["teacher"] != item["teacher"]
                or possible["audience"] != item["audience"]):
            issues.append(f"{key} has outdated data or does not fit its room and time")
            continue
        if not item["dates"] or not set(item["dates"]).issubset(possible["dates"]):
            if not item.get("once") or item["dates"] != [item["once"]]:
                issues.append(f"{key} has invalid meeting dates")
                continue
        if any((closure["room"] == item["room"] or closure.get("teacher") == item["teacher"])
               and any(closure["from"] <= when <= closure["through"] for when in item["dates"])
               for closure in snapshot["closures"]):
            issues.append(f"{key} overlaps a closure or absence")
        if demand_dates[key].intersection(item["dates"]):
            issues.append(f"{key} is assigned more than once on the same date")
        demand_dates[key].update(item["dates"])
        peers = {}
        for when in item["dates"]:
            for resource in [f"room:{item['room']}", *item["resources"]]:
                for other in groups[when, resource]:
                    peers[other["key"]] = other
                groups[when, resource].append(item)
        for other in peers.values():
            problem = blocked_by(snapshot, item, other)
            if problem:
                issues.append(f"{key}: {problem}")
    for key in snapshot["demands"]:
        if not demand_dates[key]:
            issues.append(f"{key} is unassigned")
    for key, dates in demand_dates.items():
        key_entries = [entry for entry in entries if entry.get("origin", entry["key"]) == key]
        regular = next((entry for entry in key_entries if not entry.get("once")), None)
        if regular:
            expected = set(dates_for(snapshot, regular["day"], snapshot["demands"][key]["pattern"]))
            if expected != dates:
                issues.append(f"{key} has missing or unexpected occurrences")
    series_days = set()
    for item in entries:
        if not item.get("once"):
            series_day = item["series"], item["day"]
            if series_day in series_days:
                issues.append(f"{item['key']} repeats its series on the same day")
            series_days.add(series_day)
    return list(dict.fromkeys(issues))


def choices_for(snapshot, fixed, demand, shortlist=False):
    alternatives = []
    rooms = eligible_rooms(snapshot, demand)
    if shortlist:
        rooms = sorted(rooms, key=lambda pair: (pair[1]["capacity"], pair[0]))[:12]
    near = defaultdict(list)
    shared = set(demand["resources"])
    for other in fixed:
        if shared.intersection(other["resources"]) or other["series"] == demand["series"]:
            near[None].append(other)
        else:
            near[other["room"]].append(other)
    for code, room in rooms:
        nearby = [*near[None], *near[code]]
        for day, start in placements(room["days"], room["opens"], room["closes"]):
            choice = candidate(snapshot, demand, code, day, start)
            if choice and not any(blocked_by(snapshot, choice, other) for other in nearby):
                alternatives.append(choice)
    alternatives.sort(key=lambda item: (item["cost"], item["day"], item["start"], item["room"]))
    if not shortlist:
        return alternatives
    by_time = Counter()
    filtered = []
    for item in alternatives:
        when = item["day"], item["start"]
        if by_time[when] < 2:
            filtered.append(item)
            by_time[when] += 1
    return filtered[:144]


def greedy_placements(snapshot, fixed, options):
    taken = defaultdict(list)
    chosen = list(fixed)

    def tokens(item):
        return [f"room:{item['room']}", f"series:{item['series']}", *item["resources"]]

    for item in fixed:
        for token in tokens(item):
            taken[token].append(item)
    for key in sorted(options, key=lambda item: (len(options[item]), item)):
        for candidate in options[key]:
            resources = tokens(candidate)
            peers = {other["key"]: other for token in resources for other in taken[token]}
            if not any(blocked_by(snapshot, candidate, other) for other in peers.values()):
                chosen.append(candidate)
                for token in resources:
                    taken[token].append(candidate)
                break
    return chosen


def solve(snapshot, mode):
    start_time = monotonic()
    fixed, demands = fixed_and_demands(snapshot)
    shortlist = len(demands) > 150
    options = {item["key"]: choices_for(snapshot, fixed, item, shortlist=shortlist) for item in demands}
    baseline = greedy_placements(snapshot, fixed, options)
    reasons = {
        item["key"]: (
            "No room meets capacity and equipment requirements"
            if not eligible_rooms(snapshot, item)
            else "No slot meets availability and fixed placement requirements"
        )
        for item in demands if not options[item["key"]]
    }
    if mode == "greedy":
        chosen = baseline
        status = "greedy"
    else:
        model = cp_model.CpModel()
        active = []
        occupancy = defaultdict(set)
        travel = defaultdict(lambda: defaultdict(set))
        intercampus = snapshot["travel"] and len({room["campus"] for room in snapshot["rooms"].values()}) > 1
        series = defaultdict(set)
        objective = []
        all_cost = sum(max((item["cost"] for item in rows), default=0) for rows in options.values())
        missed_weight = all_cost + 1
        baseline_by_key = {item["key"]: item for item in baseline}
        hinted = set()
        for key, rows in options.items():
            variables = []
            for row in rows:
                index = len(active)
                variable = model.new_bool_var(str(index))
                active.append((variable, row))
                variables.append(variable)
                on = row is baseline_by_key.get(key)
                model.add_hint(variable, int(on))
                if on:
                    hinted.add(index)
                objective.append(row["cost"] * variable)
                if not row.get("once"):
                    series[row["series"], row["day"]].add(index)
                for when in row["dates"]:
                    for minute in range(row["start"], row["end"], STEP):
                        occupancy[f"room:{row['room']}", when, minute].add(index)
                        for resource in row["resources"]:
                            occupancy[resource, when, minute].add(index)
                    if intercampus:
                        for resource in row["resources"]:
                            for minute in range(row["start"], row["end"] + snapshot["travel"], STEP):
                                travel[resource, when, minute][row["campus"]].add(index)
            missing = model.new_bool_var(f"missing_{key}")
            model.add_exactly_one([*variables, missing])
            model.add_hint(missing, int(key not in baseline_by_key))
            objective.append(missed_weight * missing)
        groups = {frozenset(group) for group in [*occupancy.values(), *series.values()] if len(group) > 1}
        for group in groups:
            model.add_at_most_one(active[index][0] for index in group)
        campus_conflicts = {
            frozenset(frozenset(group) for group in campus_groups.values())
            for campus_groups in travel.values() if len(campus_groups) > 1
        }
        presence = {}
        for conflict in campus_conflicts:
            variables = []
            for group in conflict:
                if len(group) == 1:
                    variables.append(active[next(iter(group))][0])
                    continue
                if group not in presence:
                    indicator = model.new_bool_var(f"campus_{len(presence)}")
                    model.add_max_equality(indicator, [active[index][0] for index in group])
                    model.add_hint(indicator, int(not hinted.isdisjoint(group)))
                    presence[group] = indicator
                variables.append(presence[group])
            model.add_at_most_one(variables)
        model.minimize(sum(objective))
        baseline_cost = sum(row["cost"] for row in baseline if row["key"] in options)
        model.add(sum(objective) <= baseline_cost + missed_weight * (len(demands) + len(fixed) - len(baseline)))
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = snapshot["options"].get("limit", 15)
        solver.parameters.num_search_workers = 4
        if len(active) > 3000:
            solver.parameters.cp_model_presolve = False
            solver.parameters.cp_model_probing_level = 0
        result = solver.solve(model)
        status = solver.status_name(result).lower()
        chosen = list(fixed)
        if result in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            chosen += [row for variable, row in active if solver.value(variable)]
        elif result == cp_model.UNKNOWN and baseline:
            chosen = baseline
            status = "unknown · greedy fallback"
    selected = {row["key"] for row in chosen}
    missing = [{"key": item["key"], "name": item["title"],
                "reason": reasons.get(item["key"], "Unassigned in this result. Try relaxing availability or adding a room.")}
               for item in demands if item["key"] not in selected]
    clean = [{key: value for key, value in row.items() if key != "original"} for row in chosen]
    return {
        "entries": sorted(clean, key=lambda row: (row["day"], row["start"], row["room"])),
        "missing": missing, "solver": status, "seconds": round(monotonic() - start_time, 2),
        "cost": sum(row["cost"] for row in chosen), "candidates": sum(map(len, options.values())),
        "shortlist": shortlist,
    }


def swap_chain(snapshot, key, entries, locked=()):
    demand = snapshot["demands"].get(key)
    if not demand:
        return []
    search_budget = 600
    tried = 0
    movements = {}

    def placements_for(item):
        if item["key"] not in movements:
            movements[item["key"]] = choices_for(snapshot, [], item)
        return movements[item["key"]]

    def place(item, occupied, depth, protected, original=None):
        nonlocal tried
        candidates = placements_for(item)
        if original:
            candidates = sorted(candidates, key=lambda row: (
                row["day"] != original["day"], abs(row["start"] - original["start"]), row["cost"],
            ))
        for choice in candidates[:120]:
            tried += 1
            if tried > search_budget:
                return None
            conflicts = [peer for peer in occupied if blocked_by(snapshot, choice, peer)]
            if not conflicts:
                return [*occupied, choice], [choice]
            if len(conflicts) != 1 or depth == 0:
                continue
            bumped = conflicts[0]
            if bumped["key"] in protected or bumped.get("once") or bumped["key"] not in snapshot["demands"]:
                continue
            moving = snapshot["demands"][bumped["key"]]
            remaining = [row for row in occupied if row["key"] != bumped["key"]]
            result = place(moving, [*remaining, choice], depth - 1, protected | {choice["key"]}, bumped)
            if result:
                placed, moves = result
                return placed, [choice, *moves]
        return None

    for depth in range(3):
        found = place(demand, entries, depth, set(locked))
        if found:
            return found[1]
    return []
