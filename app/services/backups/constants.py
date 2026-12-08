from enum import StrEnum


class BackupType(StrEnum):
    FULL = "full"
    INCREMENTAL = "incremental"


class BackupStatus(StrEnum):
    CREATING = "creating"
    COMPLETED = "completed"
    FAILED = "failed"
    CORRUPTED = "corrupted"
    MISSING = "missing"


class BackupFileOperation(StrEnum):
    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"


BACKUP_READ_ROLES = (
    "admin",
    "auditor",
)

BACKUP_MANAGEMENT_ROLES = (
    "admin",
)

MAX_TITLE_LENGTH = 150
MAX_DESCRIPTION_LENGTH = 2000

BUFFER_SIZE = 1024 * 1024

MAX_CHAIN_LENGTH = 100

ARCHIVE_FORMAT = "zip"