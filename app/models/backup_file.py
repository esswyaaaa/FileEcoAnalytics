from app.extensions import db


class BackupFile(db.Model):
    """Запись о файле в резервной копии."""

    __tablename__ = "backup_files"

    __table_args__ = (
        db.UniqueConstraint(
            "backup_id",
            "relative_path",
            name="uq_backup_file_path"
        ),
        db.CheckConstraint(
            "operation IN ('added', 'modified', 'deleted')",
            name="ck_backup_file_operation"
        ),
        db.CheckConstraint(
            "size_bytes >= 0",
            name="ck_backup_file_size"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)

    backup_id = db.Column(
        db.Integer,
        db.ForeignKey("backups.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    relative_path = db.Column(
        db.String(2048),
        nullable=False
    )

    name = db.Column(
        db.String(255),
        nullable=False
    )

    operation = db.Column(
        db.String(20),
        nullable=False
    )

    size_bytes = db.Column(
        db.BigInteger,
        default=0,
        nullable=False
    )

    checksum = db.Column(
        db.String(64),
        nullable=True
    )

    modified_ns = db.Column(
        db.BigInteger,
        nullable=True
    )

    backup = db.relationship(
        "Backup",
        back_populates="files"
    )

    @property
    def operation_title(self):
        return {
            "added": "Добавлен",
            "modified": "Изменён",
            "deleted": "Удалён"
        }.get(self.operation, self.operation)

    def __repr__(self):
        return f"<BackupFile {self.id}: {self.relative_path}>"