from enum import StrEnum


class DataCategory(StrEnum):
    """Категории объектов данных."""

    DOCUMENTS = "documents"
    SPREADSHEETS = "spreadsheets"
    PRESENTATIONS = "presentations"
    IMAGES = "images"
    AUDIO = "audio"
    VIDEO = "video"
    ARCHIVES = "archives"
    SOURCE_CODE = "source_code"
    DATABASES = "databases"
    STRUCTURED_DATA = "structured_data"
    LOGS = "logs"
    TEMPORARY = "temporary"
    BACKUPS = "backups"
    EXECUTABLES = "executables"
    OTHER = "other"


CATEGORY_TITLES = {
    DataCategory.DOCUMENTS: "Документы",
    DataCategory.SPREADSHEETS: "Таблицы",
    DataCategory.PRESENTATIONS: "Презентации",
    DataCategory.IMAGES: "Изображения",
    DataCategory.AUDIO: "Аудиозаписи",
    DataCategory.VIDEO: "Видеозаписи",
    DataCategory.ARCHIVES: "Архивы",
    DataCategory.SOURCE_CODE: "Программный код",
    DataCategory.DATABASES: "Базы данных",
    DataCategory.STRUCTURED_DATA: "Структурированные данные",
    DataCategory.LOGS: "Журналы",
    DataCategory.TEMPORARY: "Временные файлы",
    DataCategory.BACKUPS: "Резервные копии",
    DataCategory.EXECUTABLES: "Исполняемые файлы",
    DataCategory.OTHER: "Прочие файлы",
}


CATEGORY_EXTENSIONS = {
    DataCategory.DOCUMENTS: frozenset({
        ".txt", ".pdf", ".doc", ".docx",
        ".odt", ".rtf", ".md", ".tex",
        ".epub", ".fb2",
    }),

    DataCategory.SPREADSHEETS: frozenset({
        ".xls", ".xlsx", ".xlsm",
        ".csv", ".tsv", ".ods",
    }),

    DataCategory.PRESENTATIONS: frozenset({
        ".ppt", ".pptx", ".odp",
        ".pps", ".ppsx",
    }),

    DataCategory.IMAGES: frozenset({
        ".jpg", ".jpeg", ".png", ".gif",
        ".bmp", ".svg", ".webp", ".ico",
        ".tiff", ".tif", ".heic", ".raw",
        ".psd",
    }),

    DataCategory.AUDIO: frozenset({
        ".mp3", ".wav", ".flac", ".aac",
        ".ogg", ".m4a", ".wma", ".opus",
    }),

    DataCategory.VIDEO: frozenset({
        ".mp4", ".avi", ".mkv", ".mov",
        ".wmv", ".webm", ".mpeg", ".mpg",
        ".m4v",
    }),

    DataCategory.ARCHIVES: frozenset({
        ".zip", ".rar", ".7z", ".tar",
        ".gz", ".bz2", ".xz", ".tgz",
        ".tar.gz", ".tar.bz2", ".tar.xz",
    }),

    DataCategory.SOURCE_CODE: frozenset({
        ".py", ".pyw", ".js", ".jsx",
        ".ts", ".tsx", ".html", ".htm",
        ".css", ".scss", ".sass",
        ".java", ".c", ".cpp", ".h",
        ".hpp", ".cs", ".php", ".rb",
        ".go", ".rs", ".kt", ".swift",
        ".sh", ".bat", ".cmd", ".ps1",
        ".ipynb",
    }),

    DataCategory.DATABASES: frozenset({
        ".db", ".sqlite", ".sqlite3",
        ".sql", ".mdb", ".accdb",
        ".dbf",
    }),

    DataCategory.STRUCTURED_DATA: frozenset({
        ".json", ".jsonl", ".xml",
        ".yaml", ".yml", ".toml",
        ".parquet", ".avro",
    }),

    DataCategory.LOGS: frozenset({
        ".log", ".trace",
    }),

    DataCategory.TEMPORARY: frozenset({
        ".tmp", ".temp", ".cache",
        ".part", ".crdownload",
        ".swp", ".swo",
    }),

    DataCategory.BACKUPS: frozenset({
        ".bak", ".backup", ".old",
        ".bkp",
    }),

    DataCategory.EXECUTABLES: frozenset({
        ".exe", ".msi", ".dll",
        ".com", ".sys", ".scr",
        ".bin", ".apk",
    }),

    DataCategory.OTHER: frozenset(),
}


class LifecycleAction(StrEnum):
    """Доступные действия с файлами."""

    ARCHIVE = "archive"
    DELETE = "delete"


class LifecycleStatus(StrEnum):
    """Статусы запросов жизненного цикла."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    RECONCILIATION_REQUIRED = "reconciliation_required"


class RequestOrigin(StrEnum):
    """Источники создания запросов."""

    MANUAL = "manual"
    RECOMMENDATION = "recommendation"
    RETENTION = "retention"


class RetentionAction(StrEnum):
    """Действия при истечении срока хранения."""

    ARCHIVE = "archive"
    REVIEW = "review"


class RetentionDateBasis(StrEnum):
    """Дата, используемая для расчёта срока хранения."""

    CREATED_AT = "created_at"
    MODIFIED_AT = "modified_at"
    ACCESSED_AT = "accessed_at"


ACTIVE_REQUEST_STATUSES = (
    LifecycleStatus.PENDING,
    LifecycleStatus.APPROVED,
    LifecycleStatus.EXECUTING,
    LifecycleStatus.RECONCILIATION_REQUIRED,
)


TERMINAL_REQUEST_STATUSES = (
    LifecycleStatus.COMPLETED,
    LifecycleStatus.REJECTED,
    LifecycleStatus.CANCELLED,
    LifecycleStatus.FAILED,
)


READ_ROLES = (
    "owner",
    "steward",
    "admin",
    "auditor",
)


GLOBAL_READ_ROLES = (
    "steward",
    "admin",
    "auditor",
)


REQUEST_ROLES = (
    "owner",
    "steward",
    "admin",
)


POLICY_MANAGEMENT_ROLES = (
    "steward",
)


APPROVAL_ROLES = (
    "steward",
)


EXECUTION_ROLES = (
    "admin",
)


MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 36500

MAX_POLICY_NAME_LENGTH = 150
MAX_DESCRIPTION_LENGTH = 2000
MAX_REASON_LENGTH = 2000
MAX_COMMENT_LENGTH = 2000

ARCHIVE_FORMAT = "zip"

BYTES_PER_KIB = 1024
BYTES_PER_MIB = 1024 ** 2
BYTES_PER_GIB = 1024 ** 3