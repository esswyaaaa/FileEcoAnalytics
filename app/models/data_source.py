
from datetime import datetime, timezone

from app.extensions import db


class DataSource(db.Model):
    """Источник данных файловой системы."""

    __tablename__ = "data_sources"

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    name = db.Column(
        db.String(150),
        nullable=False
    )

    relative_path = db.Column(
        db.String(1024),
        unique=True,
        nullable=False
    )

    description = db.Column(
        db.Text,
        nullable=True
    )

    owner_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
        index=True
    )

    is_active = db.Column(
        db.Boolean,
        default=True,
        nullable=False
    )

    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    last_scan_at = db.Column(
        db.DateTime,
        nullable=True
    )

    owner = db.relationship(
        "User",
        backref="data_sources"
    )

    objects = db.relationship(
        "FileObject",
        back_populates="source",
        cascade="all, delete-orphan"
    )

    def __repr__(self):
        return f"<DataSource {self.id}: {self.name}>"
