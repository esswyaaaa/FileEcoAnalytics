from datetime import datetime, timezone

from app.extensions import db


class EcologyProfile(db.Model):
    """Расчётный профиль экологической оценки."""

    __tablename__ = "ecology_profiles"

    __table_args__ = (
        db.CheckConstraint(
            "storage_rate >= 0",
            name="ck_ecology_profile_storage_rate",
        ),

        db.CheckConstraint(
            "energy_rate >= 0",
            name="ck_ecology_profile_energy_rate",
        ),

        db.CheckConstraint(
            "months >= 1 AND months <= 1200",
            name="ck_ecology_profile_months",
        ),
    )

    id = db.Column(
        db.Integer,
        primary_key=True,
    )

    name = db.Column(
        db.String(150),
        nullable=False,
    )

    description = db.Column(
        db.Text,
        nullable=True,
    )

    storage_rate = db.Column(
        db.Numeric(24, 12),
        nullable=False,
    )

    energy_rate = db.Column(
        db.Numeric(24, 12),
        nullable=False,
    )

    storage_source = db.Column(
        db.Text,
        nullable=False,
    )

    energy_source = db.Column(
        db.Text,
        nullable=False,
    )

    months = db.Column(
        db.Integer,
        nullable=False,
        default=1,
    )

    is_active = db.Column(
        db.Boolean,
        nullable=False,
        default=True,
        index=True,
    )

    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
        index=True,
    )

    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    created_by = db.relationship(
        "User",
        foreign_keys=[created_by_id],
    )

    @property
    def status_title(self):
        """Название состояния профиля."""

        if self.is_active:
            return "Активный"

        return "Неактивный"

    def to_snapshot(self):
        """Создаёт снимок параметров профиля."""

        return {
            "id": self.id,
            "name": self.name,
            "description": self.description or "",

            "storage_rate": format(
                self.storage_rate,
                "f",
            ),

            "energy_rate": format(
                self.energy_rate,
                "f",
            ),

            "storage_source": self.storage_source,
            "energy_source": self.energy_source,
            "months": self.months,
            "currency": "RUB",
            "volume_unit": "GiB",
            "energy_unit": "kWh",
            "storage_rate_unit": "RUB/GiB/month",
            "energy_rate_unit": "kWh/GiB/month",
        }

    def __repr__(self):
        return (
            f"<EcologyProfile "
            f"{self.id}: {self.name}>"
        )