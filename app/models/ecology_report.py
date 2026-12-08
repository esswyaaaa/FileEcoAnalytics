from datetime import datetime, timezone

from app.extensions import db


class EcologyReport(db.Model):
    """Сохранённый результат экологической оценки."""

    __tablename__ = "ecology_reports"

    __table_args__ = (
        db.CheckConstraint(
            "total_files >= 0",
            name="ck_ecology_report_total_files",
        ),

        db.CheckConstraint(
            "total_bytes >= 0",
            name="ck_ecology_report_total_bytes",
        ),

        db.CheckConstraint(
            "optimization_bytes >= 0",
            name="ck_ecology_report_optimization_bytes",
        ),

        db.CheckConstraint(
            "optimization_bytes <= total_bytes",
            name="ck_ecology_report_optimization_limit",
        ),
    )

    id = db.Column(
        db.Integer,
        primary_key=True,
    )

    profile_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "ecology_profiles.id",
            ondelete="SET NULL",
        ),
        nullable=True,
        index=True,
    )

    source_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "data_sources.id",
            ondelete="SET NULL",
        ),
        nullable=True,
        index=True,
    )

    source_name = db.Column(
        db.String(150),
        nullable=False,
    )

    title = db.Column(
        db.String(150),
        nullable=False,
    )

    description = db.Column(
        db.Text,
        nullable=True,
    )

    total_files = db.Column(
        db.Integer,
        nullable=False,
        default=0,
    )

    total_bytes = db.Column(
        db.BigInteger,
        nullable=False,
        default=0,
    )

    optimization_bytes = db.Column(
        db.BigInteger,
        nullable=False,
        default=0,
    )

    profile_snapshot = db.Column(
        db.JSON,
        nullable=False,
    )

    result_data = db.Column(
        db.JSON,
        nullable=False,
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
        index=True,
        default=lambda: datetime.now(timezone.utc),
    )

    profile = db.relationship(
        "EcologyProfile",
        foreign_keys=[profile_id],
    )

    source = db.relationship(
        "DataSource",
        foreign_keys=[source_id],
    )

    created_by = db.relationship(
        "User",
        foreign_keys=[created_by_id],
    )

    @property
    def optimization_percent(self):
        """Доля кандидатов на оптимизацию."""

        if self.total_bytes == 0:
            return 0.0

        return (
            self.optimization_bytes
            / self.total_bytes
            * 100
        )

    @property
    def remaining_bytes(self):
        """Объём вне категорий оптимизации."""

        return (
            self.total_bytes
            - self.optimization_bytes
        )

    def __repr__(self):
        return (
            f"<EcologyReport "
            f"{self.id}: {self.title}>"
        )