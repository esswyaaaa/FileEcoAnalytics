from datetime import datetime, timezone

from app.extensions import db


class Backup(db.Model):
    """Резервная копия источника данных."""

    __tablename__ = "backups"

    __table_args__ = (
        db.CheckConstraint(
            "backup_type IN ('full', 'incremental')",
            name="ck_backup_type"
        ),
        db.CheckConstraint(
            "status IN ('creating', 'completed', "
            "'failed', 'corrupted', 'missing')",
            name="ck_backup_status"
        ),
        db.CheckConstraint(
            "original_size_bytes >= 0 AND archive_size_bytes >= 0",
            name="ck_backup_sizes"
        ),
        db.CheckConstraint(
            "(backup_type = 'full' AND parent_id IS NULL) OR "
            "(backup_type = 'incremental' AND parent_id IS NOT NULL)",
            name="ck_backup_parent"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)

    source_id = db.Column(
        db.Integer,
        db.ForeignKey("data_sources.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    source_name = db.Column(
        db.String(150),
        nullable=False
    )

    source_relative_path = db.Column(
        db.String(1024),
        nullable=False
    )

    parent_id = db.Column(
        db.Integer,
        db.ForeignKey("backups.id"),
        nullable=True,
        index=True
    )

    title = db.Column(
        db.String(150),
        nullable=False
    )

    description = db.Column(
        db.Text,
        nullable=True
    )

    backup_type = db.Column(
        db.String(20),
        nullable=False,
        index=True
    )

    status = db.Column(
        db.String(20),
        default="creating",
        nullable=False,
        index=True
    )

    archive_relative_path = db.Column(
        db.String(2048),
        unique=True,
        nullable=True
    )

    archive_checksum = db.Column(
        db.String(64),
        nullable=True
    )

    total_files = db.Column(
        db.Integer,
        default=0,
        nullable=False
    )

    copied_files = db.Column(
        db.Integer,
        default=0,
        nullable=False
    )

    deleted_files = db.Column(
        db.Integer,
        default=0,
        nullable=False
    )

    original_size_bytes = db.Column(
        db.BigInteger,
        default=0,
        nullable=False
    )

    archive_size_bytes = db.Column(
        db.BigInteger,
        default=0,
        nullable=False
    )

    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False
    )

    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True
    )

    completed_at = db.Column(
        db.DateTime,
        nullable=True
    )

    verified_at = db.Column(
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

    source = db.relationship("DataSource")

    created_by = db.relationship(
        "User",
        foreign_keys=[created_by_id]
    )

    parent = db.relationship(
        "Backup",
        remote_side=[id],
        backref="incremental_backups"
    )

    files = db.relationship(
        "BackupFile",
        back_populates="backup",
        cascade="all, delete-orphan"
    )

    restores = db.relationship(
        "BackupRestore",
        back_populates="backup"
    )

    @property
    def type_title(self):
        return {
            "full": "Полная",
            "incremental": "Инкрементальная"
        }.get(self.backup_type, self.backup_type)

    @property
    def status_title(self):
        return {
            "creating": "Создаётся",
            "completed": "Завершена",
            "failed": "Ошибка",
            "corrupted": "Повреждена",
            "missing": "Отсутствует"
        }.get(self.status, self.status)

    @property
    def is_verified(self):
        return (
            self.status == "completed"
            and self.verified_at is not None
        )

    @property
    def is_full(self):
        return self.backup_type == "full"

    @property
    def is_incremental(self):
        return self.backup_type == "incremental"

    def __repr__(self):
        return f"<Backup {self.id}: {self.title}>"