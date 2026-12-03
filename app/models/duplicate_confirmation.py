
from datetime import datetime, timezone

from app.extensions import db


class DuplicateConfirmation(db.Model):
    """Решение дата-стюарда по группе дубликатов."""

    __tablename__ = "duplicate_confirmations"

    __table_args__ = (
        db.UniqueConstraint(
            "source_id",
            "group_signature",
            name="uq_duplicate_confirmation_group"
        ),
        db.CheckConstraint(
            "size_bytes >= 0",
            name="ck_duplicate_confirmation_size"
        ),
        db.CheckConstraint(
            "files_count >= 2",
            name="ck_duplicate_confirmation_count"
        ),
        db.CheckConstraint(
            "status IN ('confirmed', 'rejected')",
            name="ck_duplicate_confirmation_status"
        ),
    )

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    source_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "data_sources.id",
            name="fk_duplicate_confirmation_source"
        ),
        nullable=False,
        index=True
    )

    checksum = db.Column(
        db.String(64),
        nullable=False,
        index=True
    )

    size_bytes = db.Column(
        db.BigInteger,
        nullable=False
    )

    files_count = db.Column(
        db.Integer,
        nullable=False
    )

    group_signature = db.Column(
        db.String(64),
        nullable=False,
        index=True
    )

    status = db.Column(
        db.String(20),
        nullable=False,
        index=True
    )

    comment = db.Column(
        db.Text,
        nullable=True
    )

    confirmed_by_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "users.id",
            name="fk_duplicate_confirmation_user"
        ),
        nullable=False,
        index=True
    )

    confirmed_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True
    )

    source = db.relationship(
        "DataSource",
        backref="duplicate_confirmations"
    )

    confirmed_by = db.relationship(
        "User",
        foreign_keys=[confirmed_by_id]
    )

    @property
    def is_confirmed(self):
        return self.status == "confirmed"

    @property
    def is_rejected(self):
        return self.status == "rejected"

    @property
    def status_title(self):
        titles = {
            "confirmed": "Подтверждена",
            "rejected": "Отклонена",
        }

        return titles.get(
            self.status,
            "Неизвестный статус"
        )

    @property
    def redundant_size_bytes(self):
        return (
            self.files_count - 1
        ) * self.size_bytes

    def __repr__(self):
        return (
            f"<DuplicateConfirmation {self.id}: "
            f"{self.status}>"
        )
