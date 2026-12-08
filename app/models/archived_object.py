from datetime import datetime, timezone

from app.extensions import db


class ArchivedObject(db.Model):
    """Сведения об архивированном объекте данных."""

    __tablename__ = "archived_objects"

    __table_args__ = (
        db.UniqueConstraint(
            "request_id",
            name="uq_archived_object_request"
        ),
        db.UniqueConstraint(
            "archive_relative_path",
            name="uq_archived_object_path"
        ),
        db.CheckConstraint(
            "original_size_bytes >= 0",
            name="ck_archived_object_original_size"
        ),
        db.CheckConstraint(
            "archive_size_bytes >= 0",
            name="ck_archived_object_archive_size"
        ),
        db.CheckConstraint(
            "length(original_checksum) = 64",
            name="ck_archived_object_original_checksum"
        ),
        db.CheckConstraint(
            "length(archive_checksum) = 64",
            name="ck_archived_object_archive_checksum"
        ),
        db.CheckConstraint(
            "archive_format IN ('zip')",
            name="ck_archived_object_format"
        ),
        db.CheckConstraint(
            "status IN ("
            "'staged', 'archived', 'restored', "
            "'missing', 'corrupted', "
            "'reconciliation_required'"
            ")",
            name="ck_archived_object_status"
        ),
        db.CheckConstraint(
            "status != 'archived' OR "
            "(verified_at IS NOT NULL AND "
            "original_removed_at IS NOT NULL)",
            name="ck_archived_object_verified"
        ),
    )

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    request_id = db.Column(
        db.Integer,
        db.ForeignKey("lifecycle_requests.id"),
        nullable=False,
        index=True
    )

    file_object_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "file_objects.id",
            ondelete="SET NULL"
        ),
        nullable=True,
        index=True
    )

    source_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "data_sources.id",
            ondelete="SET NULL"
        ),
        nullable=True,
        index=True
    )

    source_owner_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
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

    # Исходный объект

    original_name = db.Column(
        db.String(255),
        nullable=False
    )

    original_relative_path = db.Column(
        db.String(2048),
        nullable=False
    )

    original_size_bytes = db.Column(
        db.BigInteger,
        nullable=False
    )

    original_checksum = db.Column(
        db.String(64),
        nullable=False,
        index=True
    )

    original_modified_at = db.Column(
        db.DateTime,
        nullable=True
    )

    # Архивная копия

    archive_relative_path = db.Column(
        db.String(2048),
        nullable=False
    )

    archive_member_name = db.Column(
        db.String(2048),
        nullable=False
    )

    archive_format = db.Column(
        db.String(20),
        default="zip",
        nullable=False
    )

    archive_size_bytes = db.Column(
        db.BigInteger,
        nullable=False
    )

    archive_checksum = db.Column(
        db.String(64),
        nullable=False
    )

    status = db.Column(
        db.String(30),
        default="staged",
        nullable=False,
        index=True
    )

    archived_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
        index=True
    )

    archived_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True
    )

    verified_at = db.Column(
        db.DateTime,
        nullable=True
    )

    original_removed_at = db.Column(
        db.DateTime,
        nullable=True
    )

    restored_at = db.Column(
        db.DateTime,
        nullable=True
    )

    restored_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True
    )

    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Связи

    request = db.relationship(
        "LifecycleRequest",
        backref=db.backref(
            "archived_object",
            uselist=False
        )
    )

    file_object = db.relationship(
        "FileObject",
        backref="archived_copies"
    )

    source = db.relationship(
        "DataSource",
        backref="archived_objects"
    )

    source_owner = db.relationship(
        "User",
        foreign_keys=[source_owner_id]
    )

    archived_by = db.relationship(
        "User",
        foreign_keys=[archived_by_id]
    )

    restored_by = db.relationship(
        "User",
        foreign_keys=[restored_by_id]
    )

    # Вычисляемые свойства

    @property
    def status_title(self):
        titles = {
            "staged": "Подготовлен",
            "archived": "Архивирован",
            "restored": "Восстановлен",
            "missing": "Архив отсутствует",
            "corrupted": "Архив повреждён",
            "reconciliation_required": (
                "Требуется проверка"
            ),
        }

        return titles.get(
            self.status,
            "Неизвестный статус"
        )

    @property
    def is_archived(self):
        return self.status == "archived"

    @property
    def is_verified(self):
        return self.verified_at is not None

    @property
    def size_difference_bytes(self):
        return (
            self.original_size_bytes
            - self.archive_size_bytes
        )

    @property
    def compression_ratio(self):
        if self.original_size_bytes == 0:
            return None

        return (
            self.archive_size_bytes
            / self.original_size_bytes
        )

    @property
    def compression_percent(self):
        ratio = self.compression_ratio

        if ratio is None:
            return None

        return (1 - ratio) * 100

    @property
    def original_size_mb(self):
        return self.original_size_bytes / (1024 ** 2)

    @property
    def archive_size_mb(self):
        return self.archive_size_bytes / (1024 ** 2)

    def __repr__(self):
        return (
            f"<ArchivedObject {self.id}: "
            f"{self.original_name}>"
        )