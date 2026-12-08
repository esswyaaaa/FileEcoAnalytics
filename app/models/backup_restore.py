from datetime import datetime, timezone

from app.extensions import db


class BackupRestore(db.Model):
    """Результат восстановления резервной копии."""

    __tablename__ = "backup_restores"

    __table_args__ = (
        db.CheckConstraint(
            "status IN ('restoring', 'completed', 'failed')",
            name="ck_backup_restore_status"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)

    backup_id = db.Column(
        db.Integer,
        db.ForeignKey("backups.id"),
        nullable=False,
        index=True
    )

    restored_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False
    )

    target_relative_path = db.Column(
        db.String(2048),
        unique=True,
        nullable=True
    )

    status = db.Column(
        db.String(20),
        default="restoring",
        nullable=False,
        index=True
    )

    restored_files = db.Column(
        db.Integer,
        default=0,
        nullable=False
    )

    verified_files = db.Column(
        db.Integer,
        default=0,
        nullable=False
    )

    restored_size_bytes = db.Column(
        db.BigInteger,
        default=0,
        nullable=False
    )

    started_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    completed_at = db.Column(
        db.DateTime,
        nullable=True
    )

    duration_seconds = db.Column(
        db.Float,
        nullable=True
    )

    error_message = db.Column(
        db.Text,
        nullable=True
    )

    backup = db.relationship(
        "Backup",
        back_populates="restores"
    )

    restored_by = db.relationship(
        "User",
        foreign_keys=[restored_by_id]
    )

    @property
    def status_title(self):
        return {
            "restoring": "Восстанавливается",
            "completed": "Завершено",
            "failed": "Ошибка"
        }.get(self.status, self.status)

    @property
    def is_verified(self):
        return (
            self.status == "completed"
            and self.restored_files == self.verified_files
        )

    def __repr__(self):
        return f"<BackupRestore {self.id}: {self.status}>"