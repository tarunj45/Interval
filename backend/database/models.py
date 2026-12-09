from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects.mysql import LONGBLOB


db = SQLAlchemy()


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(190), nullable=False, unique=True)
    name = db.Column(db.String(120), nullable=False)
    password = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(16), nullable=False)
    email_alerts = db.Column(db.Boolean, nullable=False, default=False)
    reminder_minutes = db.Column(db.Integer, nullable=False, default=0)
    department = db.Column(db.String(100), nullable=False, default="")


class Term(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    starts = db.Column(db.Date, nullable=False)
    ends = db.Column(db.Date, nullable=False)
    revision = db.Column(db.Integer, nullable=False, default=0)
    current_id = db.Column(db.Integer)
    holidays = db.Column(db.JSON, nullable=False, default=list)
    travel = db.Column(db.Integer, nullable=False, default=30)


class Catalog(db.Model):
    __table_args__ = (UniqueConstraint("term_id", "kind", "code"),)
    id = db.Column(db.Integer, primary_key=True)
    term_id = db.Column(db.Integer, db.ForeignKey("term.id"), nullable=False, index=True)
    kind = db.Column(db.String(12), nullable=False)
    code = db.Column(db.String(70), nullable=False)
    data = db.Column(db.JSON, nullable=False)


class Enrollment(db.Model):
    __table_args__ = (UniqueConstraint("term_id", "section", "user_id"),)
    id = db.Column(db.Integer, primary_key=True)
    term_id = db.Column(db.Integer, db.ForeignKey("term.id"), nullable=False, index=True)
    section = db.Column(db.String(70), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)


class ElectiveInterest(db.Model):
    __table_args__ = (UniqueConstraint("term_id", "user_id", "section"),)
    id = db.Column(db.Integer, primary_key=True)
    term_id = db.Column(db.Integer, db.ForeignKey("term.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    section = db.Column(db.String(70), nullable=False)


class Version(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    term_id = db.Column(db.Integer, db.ForeignKey("term.id"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    revision = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(120), nullable=False)
    entries = db.Column(db.JSON, nullable=False)
    options = db.Column(db.JSON, nullable=False, default=dict)
    missing = db.Column(db.JSON, nullable=False, default=list)
    created = db.Column(db.DateTime, nullable=False, default=utcnow)
    published = db.Column(db.DateTime)


class Job(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    term_id = db.Column(db.Integer, db.ForeignKey("term.id"), nullable=False, index=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    state = db.Column(db.String(16), nullable=False, default="queued", index=True)
    mode = db.Column(db.String(16), nullable=False)
    payload = db.Column(db.JSON, nullable=False)
    result = db.Column(db.JSON)
    touched = db.Column(db.DateTime, nullable=False, default=utcnow)


class Note(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    term_id = db.Column(db.Integer, db.ForeignKey("term.id"), nullable=False, index=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    section = db.Column(db.String(70), nullable=False)
    title = db.Column(db.String(120), nullable=False)
    body = db.Column(db.Text, nullable=False, default="")
    file_key = db.Column(db.String(60))
    file_name = db.Column(db.String(190))
    published = db.Column(db.Boolean, nullable=False, default=False)
    created = db.Column(db.DateTime, nullable=False, default=utcnow)


class NoteAttachment(db.Model):
    note_id = db.Column(db.Integer, db.ForeignKey("note.id", ondelete="CASCADE"), primary_key=True)
    content = db.Column(db.LargeBinary().with_variant(LONGBLOB(), "mysql", "mariadb"), nullable=False)


class Notice(db.Model):
    __table_args__ = (UniqueConstraint("event_key", "user_id"),)
    id = db.Column(db.Integer, primary_key=True)
    event_key = db.Column(db.String(150), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    body = db.Column(db.Text, nullable=False)
    url = db.Column(db.String(250), nullable=False, default="/")
    read = db.Column(db.Boolean, nullable=False, default=False)
    created = db.Column(db.DateTime, nullable=False, default=utcnow)


class Delivery(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    notice_id = db.Column(db.Integer, db.ForeignKey("notice.id"), nullable=False, unique=True)
    state = db.Column(db.String(16), nullable=False, default="queued", index=True)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    available = db.Column(db.DateTime, nullable=False, default=utcnow)
    touched = db.Column(db.DateTime, nullable=False, default=utcnow)


class ChangeRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    term_id = db.Column(db.Integer, db.ForeignKey("term.id"), nullable=False, index=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    section = db.Column(db.String(70), nullable=False)
    kind = db.Column(db.String(30), nullable=False)
    body = db.Column(db.Text, nullable=False)
    state = db.Column(db.String(20), nullable=False, default="open")
    response = db.Column(db.Text, nullable=False, default="")
    created = db.Column(db.DateTime, nullable=False, default=utcnow)


class Audit(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    term_id = db.Column(db.Integer, db.ForeignKey("term.id"), nullable=False, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    action = db.Column(db.String(180), nullable=False)
    created = db.Column(db.DateTime, nullable=False, default=utcnow)
