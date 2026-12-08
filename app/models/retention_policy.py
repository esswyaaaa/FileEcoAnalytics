from datetime import datetime, timezone

from app.extensions import db


class RetentionPolicy(db.Model):
    """Правило хранения объектов данных."""

    __tablename__ = "retention_policies"

    __table_args__ = (
        db.UniqueConstraint(
            "category",
            name="uq_retention_policy_category"
        ),
        db.CheckConstraint(
            "retention_days BETWEEN 1 AND 36500",
            name="ck_retention_policy_days"
        ),
        db.CheckConstraint(
            "expiration_action IN ('archive', 'review')",
            name="ck_retention_policy_action"
        ),
        db.CheckConstraint(
            "date_basis IN ('created_at', "
            "'modified_at', 'accessed_at')",
            name="ck_retention_policy_date_basis"
        ),
        db.CheckConstraint(
            "automatic_archive = 0 OR "
            "expiration_action = 'archive'",
            name="ck_retention_policy_automatic"
        ),
    )

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    name = db.Column(
        db.String(150),
        nullable=False
    )

    category = db.Column(
        db.String(50),
        nullable=False,
        index=True
    )

    description = db.Column(
        db.Text,
        nullable=True
    )

    retention_days = db.Column(
        db.Integer,
        nullable=False
    )

    date_basis = db.Column(
        db.String(30),
        default="modified_at",
        nullable=False
    )

    expiration_action = db.Column(
        db.String(20),
        default="review",
        nullable=False
    )

    automatic_archive = db.Column(
        db.Boolean,
        default=False,
        nullable=False
    )

    is_active = db.Column(
        db.Boolean,
        default=True,
        nullable=False,
        index=True
    )

    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
        index=True
    )

    updated_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True
    )

    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    created_by = db.relationship(
        "User",
        foreign_keys=[created_by_id]
    )

    updated_by = db.relationship(
        "User",
        foreign_keys=[updated_by_id]
    )

    @property
    def expiration_action_title(self):
        titles = {
            "archive": "Архивирование",
            "review": "Ручное рассмотрение",
        }

        return titles.get(
            self.expiration_action,
            "Неизвестное действие"
        )

    @property
    def date_basis_title(self):
        titles = {
            "created_at": "Дата создания",
            "modified_at": "Дата изменения",
            "accessed_at": "Дата последнего доступа",
        }

        return titles.get(
            self.date_basis,
            "Неизвестная дата"
        )

    @property
    def status_title(self):
        if self.is_active:
            return "Активно"

        return "Отключено"

    def __repr__(self):
        return (
            f"<RetentionPolicy {self.id}: "
            f"{self.category}>"
        )