import os
import smtplib
from collections import Counter
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from time import sleep

from sqlalchemy import select, update

from . import campus
from . import scheduler
from .database.models import Delivery, Job, Notice, Term, User, Version, db, utcnow


def execute_job(job_id):
    from .app import snapshot

    job = db.session.get(Job, job_id)
    term = db.session.get(Term, job.term_id)
    payload = job.payload
    if term.revision != payload["revision"]:
        raise ValueError("Term data changed before this run began. Start a new run.")
    previous = db.session.get(Version, payload["source_id"]) if payload["source_id"] else None
    mode = job.mode
    options = dict(payload, mode=mode)
    state = snapshot(term, previous, options)
    revision = term.revision
    db.session.rollback()
    if mode == "stress":
        rows = previous.entries
        busiest = Counter(row["room"] for row in rows)
        scenarios = []
        today = datetime.now(timezone.utc).date().isoformat()
        for room, _ in busiest.most_common(8):
            dates = sorted(day for row in rows if row["room"] == room for day in row["dates"] if day >= today)
            if not dates:
                continue
            day = dates[0]
            extra = {"room": room, "from": day, "through": day}
            repair = {**state, "closures": [*state["closures"], extra], "options": {"mode": "repair"}}
            _, impacted = scheduler.fixed_and_demands(repair)
            result = scheduler.solve(repair, "greedy")
            scenarios.append({"room": room, "date": day, "affected": len(impacted),
                              "unassigned": len(result["missing"])})
        result = {"scenarios": scenarios}
        entries = None
    else:
        plan = scheduler.solve(state, "cp-sat")
        entries = plan.pop("entries")
        result = plan
        if mode == "benchmark":
            greedy = scheduler.solve(state, "greedy")
            result["baseline"] = {"solver": "greedy", "seconds": greedy["seconds"], "cost": greedy["cost"],
                                  "assigned": len(greedy["entries"]), "unassigned": len(greedy["missing"])}
            result["assigned"] = len(entries)
    changed = db.session.execute(update(Job).where(Job.id == job_id, Job.state == "running")
                                 .values(state="done", touched=utcnow())).rowcount
    if not changed:
        db.session.rollback()
        return
    if entries is not None:
        plan = Version(term_id=job.term_id, author_id=job.owner_id, revision=revision,
                       title=payload["title"], entries=entries, missing=result["missing"],
                       options={"closures": payload["closures"]})
        db.session.add(plan)
        db.session.flush()
        result["version_id"] = plan.id
        result["assigned"] = len(entries)
    job.result = result
    campus.notice(f"job-{job.id}", db.session.get(User, job.owner_id), "Scheduling run completed",
                  payload["title"], f"/?term={job.term_id}#review")
    db.session.commit()


def run_one(app):
    expired = utcnow() - timedelta(minutes=20)
    db.session.execute(update(Job).where(Job.state == "running", Job.touched < expired).values(state="queued"))
    job_id = db.session.scalar(select(Job.id).where(Job.state == "queued").order_by(Job.id).limit(1))
    if not job_id:
        db.session.commit()
        return False
    claimed = db.session.execute(update(Job).where(Job.id == job_id, Job.state == "queued")
                                 .values(state="running", touched=utcnow())).rowcount
    db.session.commit()
    if not claimed:
        return False
    try:
        execute_job(job_id)
    except Exception as exc:
        db.session.rollback()
        app.logger.exception("Scheduling job %s failed", job_id)
        message = str(exc) if isinstance(exc, ValueError) else "The scheduling worker encountered an error."
        db.session.execute(update(Job).where(Job.id == job_id, Job.state == "running")
                           .values(state="failed", result={"error": message}, touched=utcnow()))
        db.session.commit()
    return True


def reminder_cycle():
    from .app import campus_zone

    current = datetime.now(campus_zone)
    terms = db.session.scalars(select(Term).where(Term.current_id.is_not(None),
                                 Term.starts <= (current + timedelta(hours=2)).date(), Term.ends >= current.date())).all()
    subscribers = {item.id: item for item in db.session.scalars(select(User).where(User.reminder_minutes > 0))}
    if not subscribers:
        return
    for term in terms:
        version = db.session.get(Version, term.current_id)
        for item in version.entries:
            users = {item["teacher"], *item["audience"]} & subscribers.keys()
            if not users:
                continue
            for when in {current.date(), (current + timedelta(hours=2)).date()}:
                day = when.isoformat()
                if day not in item["dates"]:
                    continue
                start = datetime.combine(when, datetime.min.time(), campus_zone) + timedelta(minutes=item["start"])
                for user_id in sorted(users):
                    user = subscribers[user_id]
                    if not 0 < (start - current).total_seconds() <= user.reminder_minutes * 60:
                        continue
                    key = f"reminder-{term.id}-{item['key']}-{day}"
                    if not db.session.scalar(select(Notice.id).filter_by(event_key=key, user_id=user_id)):
                        campus.notice(key, user, f"Upcoming · {item['title']}",
                            f"{scheduler.clock(item['start'])} · {item['room']} · {item['building']}",
                            f"/?term={term.id}#board", email=False)
    db.session.commit()


def send_pending(limit=15):
    if not os.environ.get("SMTP_HOST"):
        return
    now = utcnow()
    db.session.execute(update(Delivery).where(Delivery.state == "sending", Delivery.touched < now - timedelta(minutes=10))
                       .values(state="queued"))
    pending = list(db.session.scalars(select(Delivery.id).where(Delivery.state == "queued",
                                     Delivery.available <= now).order_by(Delivery.id).limit(limit)))
    db.session.commit()
    for item_id in pending:
        claimed = db.session.execute(update(Delivery).where(Delivery.id == item_id, Delivery.state == "queued")
                                     .values(state="sending", touched=now)).rowcount
        db.session.commit()
        if not claimed:
            continue
        item = db.session.get(Delivery, item_id)
        notice = db.session.get(Notice, item.notice_id)
        person = db.session.get(User, notice.user_id)
        if not person.email_alerts:
            item.state = "skipped"
            db.session.commit()
            continue
        message = EmailMessage()
        message["Subject"] = notice.title
        message["From"] = os.environ.get("SMTP_FROM") or "interval@localhost"
        message["To"] = person.email
        message["Message-ID"] = f"<interval-notice-{notice.id}@{message['From'].addresses[0].domain}>"
        message.set_content(f"{notice.body}\n\n{os.environ.get('APP_ORIGIN', '').rstrip('/')}{notice.url}")
        try:
            with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT") or "587"), timeout=12) as sender:
                sender.starttls()
                if os.environ.get("SMTP_USER"):
                    sender.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
                sender.send_message(message)
            item.state = "sent"
        except (OSError, smtplib.SMTPException):
            item.attempts += 1
            item.state = "failed" if item.attempts >= 5 else "queued"
            item.available = utcnow() + timedelta(minutes=2 ** item.attempts)
        item.touched = utcnow()
        db.session.commit()


def run_tick(app):
    if run_one(app):
        return "schedule"
    reminder_cycle()
    send_pending(limit=3)
    return "maintenance"


def run(app, once=False):
    while True:
        try:
            worked = run_one(app)
            reminder_cycle()
            send_pending()
        except Exception:
            db.session.rollback()
            app.logger.exception("Worker loop failed")
            if once:
                raise
            worked = False
        finally:
            db.session.remove()
        if once:
            return
        if not worked:
            sleep(3)
