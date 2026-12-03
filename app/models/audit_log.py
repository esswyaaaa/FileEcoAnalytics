
from datetime import datetime, timezone

from app.extensions import db


class AuditLog(db.Model):
    """Журнал действий пользователей системы."""

    __tablename__ = "audit_logs"

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
        index=True
    )

    action = db.Column(
        db.String(100),
        nullable=False,
        index=True
    )

    entity_type = db.Column(
        db.String(100),
        nullable=True
    )

    entity_id = db.Column(
        db.Integer,
        nullable=True
    )

    details = db.Column(
        db.Text,
        nullable=True
    )

    status = db.Column(
        db.String(20),
        default="success",
        nullable=False
    )

    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True
    )

    user = db.relationship(
        "User",
        backref="audit_logs"
    )

    def __repr__(self):
        return f"<AuditLog {self.id}: {self.action}>"
