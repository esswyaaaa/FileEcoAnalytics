
from datetime import datetime, timezone

from app.extensions import db


class FileVersion(db.Model):
    """История версий содержимого файла."""

    __tablename__ = "file_versions"

    __table_args__ = (
        db.UniqueConstraint(
            "file_object_id",
            "version_number",
            name="uq_file_version_number"
        ),
        db.CheckConstraint(
            "version_number >= 1",
            name="ck_file_version_number"
        ),
        db.CheckConstraint(
            "size_bytes >= 0",
            name="ck_file_version_size"
        ),
    )

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    file_object_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "file_objects.id",
            name="fk_file_version_object",
            ondelete="SET NULL"
        ),
        nullable=True,
        index=True
    )

    source_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "data_sources.id",
            name="fk_file_version_source"
        ),
        nullable=False,
        index=True
    )

    version_number = db.Column(
        db.Integer,
        nullable=False
    )

    name = db.Column(
        db.String(255),
        nullable=False
    )

    relative_path = db.Column(
        db.String(2048),
        nullable=False
    )

    extension = db.Column(
        db.String(255),
        nullable=True
    )

    size_bytes = db.Column(
        db.BigInteger,
        nullable=False
    )

    checksum = db.Column(
        db.String(64),
        nullable=False,
        index=True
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
        nullable=True
    )

    detected_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True
    )

    detected_by_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "users.id",
            name="fk_file_version_user"
        ),
        nullable=True,
        index=True
    )

    file_object = db.relationship(
        "FileObject",
        backref=db.backref(
            "versions",
            order_by="FileVersion.version_number",
            passive_deletes=True
        )
    )

    source = db.relationship(
        "DataSource",
        backref="file_versions"
    )

    detected_by = db.relationship(
        "User",
        foreign_keys=[detected_by_id]
    )

    @property
    def size_kb(self):
        return self.size_bytes / 1024

    @property
    def size_mb(self):
        return self.size_bytes / (1024 ** 2)

    def __repr__(self):
        return (
            f"<FileVersion {self.id}: "
            f"{self.name}, v{self.version_number}>"
        )
