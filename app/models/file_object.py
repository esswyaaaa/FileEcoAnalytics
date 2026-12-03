
from datetime import datetime, timezone

from app.extensions import db


class FileObject(db.Model):
    """Объект файловой системы."""

    __tablename__ = "file_objects"

    __table_args__ = (
        db.UniqueConstraint(
            "source_id",
            "relative_path",
            name="uq_file_object_source_path"
        ),
        db.CheckConstraint(
            "size_bytes >= 0",
            name="ck_file_object_size"
        ),
        db.CheckConstraint(
            "object_type IN ('file', 'directory')",
            name="ck_file_object_type"
        ),
    )

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    source_id = db.Column(
        db.Integer,
        db.ForeignKey("data_sources.id"),
        nullable=False,
        index=True
    )

    name = db.Column(
        db.String(255),
        nullable=False,
        index=True
    )

    relative_path = db.Column(
        db.String(2048),
        nullable=False
    )

    object_type = db.Column(
        db.String(20),
        nullable=False,
        index=True
    )

    extension = db.Column(
        db.String(255),
        nullable=True,
        index=True
    )

    size_bytes = db.Column(
        db.BigInteger,
        default=0,
        nullable=False
    )

    owner_name = db.Column(
        db.String(255),
        nullable=True
    )

    created_at = db.Column(
        db.DateTime,
        nullable=True
    )

    modified_at = db.Column(
        db.DateTime,
        nullable=True
    )

    accessed_at = db.Column(
        db.DateTime,
        nullable=True,
        index=True
    )

    checksum = db.Column(
        db.String(64),
        nullable=True,
        index=True
    )

    scanned_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    is_present = db.Column(
        db.Boolean,
        default=True,
        nullable=False
    )

    source = db.relationship(
        "DataSource",
        back_populates="objects"
    )

    @property
    def size_kb(self):
        return self.size_bytes / 1024

    @property
    def size_mb(self):
        return self.size_bytes / (1024 ** 2)

    @property
    def is_file(self):
        return self.object_type == "file"

    @property
    def is_directory(self):
        return self.object_type == "directory"

    def __repr__(self):
        return f"<FileObject {self.id}: {self.name}>"
