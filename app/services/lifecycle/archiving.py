import hashlib
import io
import os
import shutil
import zipfile

from pathlib import Path, PureWindowsPath
from dataclasses import dataclass

from flask import current_app
from sqlalchemy import update, select

from app.extensions import db

from app.utils.encryption import (
    EncryptionError,
    encrypt_bytes,
)

from app.utils.file_encryption import (
    ENCRYPTED_FILE_MAGIC,
    MAX_ENCRYPTION_FILE_BYTES,
    write_new_file,
)

from app.utils.protected_archive import (
    open_protected_archive,
)

from app.models import (
    ArchivedObject,
    LifecycleRequest,
    FileObject,
)

from app.services.lifecycle.constants import (
    LifecycleAction,
    LifecycleStatus,
    EXECUTION_ROLES,
    ARCHIVE_FORMAT,
)

from app.services.lifecycle.requests import (
    LifecycleRequestError,
    LifecyclePermissionError,
    LifecycleConflictError,
    get_lifecycle_user,
    get_lifecycle_request,
    add_request_audit,
    utc_now,
)

from app.services.lifecycle.decisions import (
    validate_request_before_approval,
)

from app.services.lifecycle.filesystem import (
    BUFFER_SIZE,
    PROJECT_ROOT,
    DATA_SOURCES_ROOT,
    validate_directory,
    validate_regular_file,
    validate_relative_path,
    ensure_inside_directory,
    create_safe_directory,
    calculate_file_fingerprint,
    validate_physical_file,
    ensure_file_unchanged,
)
from tempfile import TemporaryFile
from app.utils.stream_encryption import encrypt_stream


class LifecycleArchiveError(LifecycleRequestError):
    """Ошибка архивирования объекта данных."""


@dataclass(frozen=True)
class ArchiveResult:
    """Результат создания и проверки архива."""

    archive_path: Path
    archive_relative_path: str
    member_name: str
    archive_size_bytes: int
    archive_checksum: str
    original_size_bytes: int
    original_checksum: str


def get_archive_root():
    """Получение безопасного корня архивов."""

    root = Path(
        os.path.abspath(
            current_app.config.get(
                "ARCHIVE_DIR",
                PROJECT_ROOT / "archives"
            )
        )
    )

    protected_directories = (
        DATA_SOURCES_ROOT,
        PROJECT_ROOT / "app",
        Path(current_app.instance_path),
        Path(
            current_app.config.get(
                "BACKUP_DIR",
                PROJECT_ROOT / "backups"
            )
        ),
        Path(
            current_app.config.get(
                "BENCHMARK_DIR",
                PROJECT_ROOT / "benchmark_data"
            )
        ),
    )

    if root == Path(root.anchor):
        raise LifecycleArchiveError(
            "Корень диска нельзя использовать "
            "для хранения архивов."
        )

    if root == PROJECT_ROOT:
        raise LifecycleArchiveError(
            "Корень проекта нельзя использовать "
            "как архивное хранилище."
        )

    for directory in protected_directories:

        directory = Path(
            os.path.abspath(directory)
        )

        if (
            root == directory
            or root.is_relative_to(directory)
            or directory.is_relative_to(root)
        ):
            raise LifecycleArchiveError(
                "Каталог архивов пересекается "
                "с защищённой директорией."
            )

    validate_directory(root.parent)

    try:

        root.mkdir(exist_ok=True)

    except OSError as error:

        raise LifecycleArchiveError(
            "Не удалось создать "
            "архивное хранилище."
        ) from error

    return validate_directory(root)


def require_execution_permission(user):
    """Проверка полномочий администратора."""

    if (
        user is None
        or not user.is_active
        or not user.has_role(*EXECUTION_ROLES)
    ):
        raise LifecyclePermissionError(
            "Выполнять архивирование "
            "может только администратор."
        )


def validate_archive_request(lifecycle_request):
    """Проверка параметров запроса."""

    if lifecycle_request.action != (
        LifecycleAction.ARCHIVE.value
    ):
        raise LifecycleArchiveError(
            "Запрос не предназначен "
            "для архивирования."
        )

    if lifecycle_request.status != (
        LifecycleStatus.APPROVED.value
    ):
        raise LifecycleConflictError(
            "Запрос должен быть подтверждён."
        )

    if (
        lifecycle_request.approved_by_id is None
        or lifecycle_request.approved_at is None
    ):
        raise LifecycleConflictError(
            "Отсутствует подтверждение запроса."
        )

    if lifecycle_request.archived_object is not None:
        raise LifecycleConflictError(
            "Для запроса уже существует "
            "архивная запись."
        )


def check_archive_space(
    archive_root,
    original_size_bytes
):
    """Проверка свободного места."""

    try:

        free_bytes = shutil.disk_usage(
            archive_root
        ).free

    except OSError as error:

        raise LifecycleArchiveError(
            "Не удалось определить "
            "свободное место."
        ) from error

    # Запас учитывает возможное увеличение
    # размера несжимаемых данных и служебные
    # структуры ZIP.

    reserve_bytes = 16 * 1024 * 1024

    required_bytes = (
        original_size_bytes * 2 + original_size_bytes // 50
        + reserve_bytes
    )

    if free_bytes < required_bytes:
        raise LifecycleArchiveError(
            "Недостаточно свободного места "
            "для создания архивной копии."
        )


def build_archive_path(
    archive_root,
    lifecycle_request
):
    """Формирование уникального пути архива."""

    if (
        lifecycle_request.source_id is None
        or lifecycle_request.source_id <= 0
        or lifecycle_request.id is None
        or lifecycle_request.id <= 0
    ):
        raise LifecycleArchiveError(
            "Некорректные идентификаторы "
            "архивируемого объекта."
        )

    relative_directory = (
        Path(f"source_{lifecycle_request.source_id}")
        / f"request_{lifecycle_request.id}"
    )

    archive_directory = create_safe_directory(
        archive_root,
        relative_directory
    )

    archive_path = ensure_inside_directory(
        archive_directory / "archive.zip.enc",
        archive_root
    )

    legacy_path = archive_directory / "archive.zip"

    if (
        os.path.lexists(archive_path)
        or os.path.lexists(legacy_path)
    ):
        raise LifecycleConflictError(
            "Архив для данного запроса "
            "уже существует. Перезапись запрещена."
        )

    return archive_path


def build_archive_member_name(lifecycle_request):
    """Безопасное имя объекта внутри ZIP."""

    relative_path = validate_relative_path(
        lifecycle_request.relative_path
    )

    return relative_path.as_posix()


def verify_zip_archive(
    archive_path,
    member_name,
    expected_size,
    expected_checksum
):
    """Проверка структуры и содержимого ZIP."""

    validate_regular_file(archive_path)

    checksum = hashlib.sha256()

    total_bytes = 0

    try:

        with open_protected_archive(
            archive_path
        ) as archive:

            members = archive.infolist()

            if len(members) != 1:
                raise LifecycleArchiveError(
                    "Архив должен содержать "
                    "ровно один исходный файл."
                )

            member = members[0]

            if (
                member.filename != member_name
                or member.is_dir()
            ):
                raise LifecycleArchiveError(
                    "Содержимое архива "
                    "не соответствует запросу."
                )

            if member.file_size != expected_size:
                raise LifecycleArchiveError(
                    "Размер архивированного файла "
                    "не соответствует оригиналу."
                )

            with archive.open(member, "r") as file:

                while True:

                    chunk = file.read(
                        BUFFER_SIZE
                    )

                    if not chunk:
                        break

                    total_bytes += len(chunk)

                    if total_bytes > expected_size:
                        raise LifecycleArchiveError(
                            "Обнаружено превышение "
                            "ожидаемого размера."
                        )

                    checksum.update(chunk)

    except (
        OSError,
        RuntimeError,
        zipfile.BadZipFile,
        NotImplementedError,
    ) as error:

        raise LifecycleArchiveError(
            "Архив повреждён или недоступен."
        ) from error

    if total_bytes != expected_size:
        raise LifecycleArchiveError(
            "Размер содержимого архива "
            "не совпадает с оригиналом."
        )

    if checksum.hexdigest() != (
        expected_checksum.lower()
    ):
        raise LifecycleArchiveError(
            "Контрольная сумма содержимого "
            "архива не совпадает с оригиналом."
        )

    return True


def create_verified_archive(
    lifecycle_request,
    source_path,
    source_fingerprint
):
    """Создание ZIP с проверкой целостности."""

    archive_root = get_archive_root()

    check_archive_space(
        archive_root,
        source_fingerprint.size_bytes
    )

    archive_path = build_archive_path(
        archive_root,
        lifecycle_request
    )

    member_name = build_archive_member_name(
        lifecycle_request
    )

    ensure_file_unchanged(
        source_path,
        source_fingerprint
    )

    try:

        with TemporaryFile(mode="w+b", dir=archive_path.parent) as output:

            with zipfile.ZipFile(
                output,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
                compresslevel=6,
                allowZip64=True
            ) as archive:

                with source_path.open("rb") as source:

                    with archive.open(
                        member_name,
                        mode="w",
                        force_zip64=True
                    ) as destination:

                        total_bytes = 0

                        while True:

                            chunk = source.read(
                                BUFFER_SIZE
                            )

                            if not chunk:
                                break

                            total_bytes += len(chunk)

                            if (
                                total_bytes
                                > source_fingerprint.size_bytes
                            ):
                                raise EncryptionError(
                                    "Исходный файл изменился."
                                )

                            destination.write(chunk)

            output.seek(0)

            created = False

            try:
                with archive_path.open("xb") as encrypted:
                    created = True
                    encrypt_stream(output, encrypted)
                    encrypted.flush()
                    os.fsync(encrypted.fileno())

            except Exception:
                if created:
                    archive_path.unlink(missing_ok=True)
                raise

        ensure_file_unchanged(
            source_path,
            source_fingerprint
        )

        verify_zip_archive(
            archive_path=archive_path,
            member_name=member_name,
            expected_size=(
                source_fingerprint.size_bytes
            ),
            expected_checksum=(
                source_fingerprint.checksum
            )
        )

        archive_fingerprint = (
            calculate_file_fingerprint(
                archive_path
            )
        )

    except (
        OSError,
        RuntimeError,
        zipfile.BadZipFile,
    ) as error:

        # Не удаляем исходный файл.
        # Незавершённый архив сохраняется
        # для последующей проверки.

        raise LifecycleArchiveError(
            "Не удалось создать "
            "или проверить ZIP-архив."
        ) from error

    return ArchiveResult(
        archive_path=archive_path,

        archive_relative_path=(
            archive_path.relative_to(
                archive_root
            ).as_posix()
        ),

        member_name=member_name,

        archive_size_bytes=(
            archive_fingerprint.size_bytes
        ),

        archive_checksum=(
            archive_fingerprint.checksum
        ),

        original_size_bytes=(
            source_fingerprint.size_bytes
        ),

        original_checksum=(
            source_fingerprint.checksum
        )
    )


def begin_archive_execution(
    lifecycle_request,
    user_id
):
    """Атомарный переход к исполнению."""

    request_id = lifecycle_request.id

    try:

        statement = (
            update(LifecycleRequest)
            .where(
                LifecycleRequest.id
                == request_id,

                LifecycleRequest.status
                == LifecycleStatus.APPROVED.value,

                LifecycleRequest.action
                == LifecycleAction.ARCHIVE.value,

                LifecycleRequest.approved_by_id
                .is_not(None),

                LifecycleRequest.approved_at
                .is_not(None)
            )
            .values(
                status=(
                    LifecycleStatus.EXECUTING.value
                ),

                executed_by_id=user_id,

                execution_started_at=utc_now(),

                updated_at=utc_now(),

                error_message=None
            )
            .execution_options(
                synchronize_session=False
            )
        )

        result = db.session.execute(
            statement
        )

        if result.rowcount != 1:
            raise LifecycleConflictError(
                "Запрос уже изменён "
                "другим пользователем."
            )

        db.session.refresh(
            lifecycle_request
        )

        add_request_audit(
            lifecycle_request=lifecycle_request,
            user_id=user_id,
            action="lifecycle_archive_start",
            status="success"
        )

        db.session.commit()

    except Exception:

        db.session.rollback()

        raise

    return lifecycle_request


def save_staged_archive(
    lifecycle_request,
    archive_result,
    user_id
):
    """Сохранение проверенного архива до удаления."""

    try:

        if lifecycle_request.status != (
            LifecycleStatus.EXECUTING.value
        ):
            raise LifecycleConflictError(
                "Запрос больше не исполняется."
            )

        archived_object = ArchivedObject(

            request_id=lifecycle_request.id,

            file_object_id=(
                lifecycle_request.file_object_id
            ),

            source_id=lifecycle_request.source_id,

            source_owner_id=(
                lifecycle_request.source_owner_id
            ),

            source_name=(
                lifecycle_request.source_name
            ),

            source_relative_path=(
                lifecycle_request.source_relative_path
            ),

            original_name=(
                lifecycle_request.file_name
            ),

            original_relative_path=(
                lifecycle_request.relative_path
            ),

            original_size_bytes=(
                archive_result.original_size_bytes
            ),

            original_checksum=(
                archive_result.original_checksum
            ),

            original_modified_at=(
                lifecycle_request.file_modified_at
            ),

            archive_relative_path=(
                archive_result.archive_relative_path
            ),

            archive_member_name=(
                archive_result.member_name
            ),

            archive_format=ARCHIVE_FORMAT,

            archive_size_bytes=(
                archive_result.archive_size_bytes
            ),

            archive_checksum=(
                archive_result.archive_checksum
            ),

            status="staged",

            archived_by_id=user_id,

            archived_at=utc_now(),

            verified_at=utc_now()
        )

        db.session.add(
            archived_object
        )

        db.session.flush()

        add_request_audit(
            lifecycle_request=lifecycle_request,

            user_id=user_id,

            action="lifecycle_archive_verified",

            status="success",

            extra_details={
                "archive_id": archived_object.id,

                "archive_relative_path": (
                    archived_object.archive_relative_path
                ),

                "original_size_bytes": (
                    archived_object.original_size_bytes
                ),

                "archive_size_bytes": (
                    archived_object.archive_size_bytes
                ),

                "archive_checksum": (
                    archived_object.archive_checksum
                ),
            }
        )

        db.session.commit()

    except Exception:

        db.session.rollback()

        raise

    return archived_object


def verify_staged_archive(archived_object):
    """Повторная проверка сохранённой копии."""

    if archived_object.status != "staged":
        raise LifecycleConflictError(
            "Архив не находится "
            "в подготовленном состоянии."
        )

    if archived_object.verified_at is None:
        raise LifecycleArchiveError(
            "Архив не прошёл проверку."
        )

    archive_root = get_archive_root()

    relative_path = validate_relative_path(
        archived_object.archive_relative_path
    )

    archive_path = ensure_inside_directory(
        archive_root / relative_path,
        archive_root
    )

    fingerprint = calculate_file_fingerprint(
        archive_path
    )

    if (
        fingerprint.checksum
        != archived_object.archive_checksum

        or fingerprint.size_bytes
        != archived_object.archive_size_bytes
    ):
        raise LifecycleConflictError(
            "Архив изменился после "
            "первоначальной проверки."
        )

    verify_zip_archive(
        archive_path=archive_path,

        member_name=(
            archived_object.archive_member_name
        ),

        expected_size=(
            archived_object.original_size_bytes
        ),

        expected_checksum=(
            archived_object.original_checksum
        )
    )

    return archive_path


def update_parent_directory_sizes(
    file_object
):
    """Обновление размеров родительских каталогов."""

    file_path = PureWindowsPath(
        file_object.relative_path
    )

    parent_paths = {
        parent
        for parent in file_path.parents
        if parent != PureWindowsPath(".")
    }

    if not parent_paths:
        return

    directories = db.session.scalars(
        select(FileObject).where(

            FileObject.source_id
            == file_object.source_id,

            FileObject.object_type
            == "directory",

            FileObject.origin
            == "automatic",

            FileObject.is_present.is_(True)
        )
    ).all()

    for directory in directories:

        directory_path = PureWindowsPath(
            directory.relative_path
        )

        if directory_path in parent_paths:

            if directory.size_bytes < (
                file_object.size_bytes
            ):
                raise LifecycleConflictError(
                    "Размер каталога не согласован "
                    "с метаданными файла."
                )

            directory.size_bytes -= (
                file_object.size_bytes
            )


def finalize_archive_execution(
    lifecycle_request,
    archived_object,
    user_id
):
    """Завершение архивирования в SQLite."""

    try:

        if lifecycle_request.status != (
            LifecycleStatus.EXECUTING.value
        ):
            raise LifecycleConflictError(
                "Состояние запроса изменилось."
            )

        if archived_object.status != "staged":
            raise LifecycleConflictError(
                "Некорректное состояние архива."
            )

        file_object = db.session.get(
            FileObject,
            lifecycle_request.file_object_id
        )

        if file_object is None:
            raise LifecycleConflictError(
                "Запись исходного объекта "
                "отсутствует."
            )

        if not file_object.is_present:
            raise LifecycleConflictError(
                "Состояние объекта инвентаризации "
                "уже изменилось."
            )

        if (
            file_object.checksum
            != lifecycle_request.checksum

            or file_object.size_bytes
            != lifecycle_request.size_bytes

            or file_object.relative_path
            != lifecycle_request.relative_path
        ):
            raise LifecycleConflictError(
                "Метаданные исходного объекта "
                "изменились."
            )

        completed_at = utc_now()

        update_parent_directory_sizes(
            file_object
        )

        # История файла сохраняется.
        # Удаляется только физический экземпляр.

        file_object.is_present = False

        archived_object.status = "archived"

        archived_object.original_removed_at = (
            completed_at
        )

        archived_object.updated_at = (
            completed_at
        )

        lifecycle_request.status = (
            LifecycleStatus.COMPLETED.value
        )

        lifecycle_request.executed_at = (
            completed_at
        )

        lifecycle_request.updated_at = (
            completed_at
        )

        lifecycle_request.error_message = None

        lifecycle_request.result_message = (
            "Файл успешно архивирован. "
            "Целостность архивной копии проверена. "
            "Исходный экземпляр удалён."
        )

        add_request_audit(
            lifecycle_request=lifecycle_request,

            user_id=user_id,

            action="lifecycle_archive_complete",

            status="success",

            extra_details={
                "archive_id": archived_object.id,

                "original_size_bytes": (
                    archived_object.original_size_bytes
                ),

                "archive_size_bytes": (
                    archived_object.archive_size_bytes
                ),

                "size_difference_bytes": (
                    archived_object.size_difference_bytes
                ),

                "compression_percent": (
                    archived_object.compression_percent
                ),

                "archive_relative_path": (
                    archived_object.archive_relative_path
                ),
            }
        )

        db.session.commit()

    except Exception:

        db.session.rollback()

        raise

    return archived_object


def record_archive_failure(
    request_id,
    user_id,
    reconciliation_required=False
):
    """Сохранение сведений об ошибке архивирования."""

    db.session.rollback()

    try:

        lifecycle_request = db.session.get(
            LifecycleRequest,
            request_id
        )

        if lifecycle_request is None:
            return

        if lifecycle_request.status == (
            LifecycleStatus.COMPLETED.value
        ):
            return

        if lifecycle_request.status != (
            LifecycleStatus.EXECUTING.value
        ):
            return

        archived_object = (
            lifecycle_request.archived_object
        )

        if (
            reconciliation_required
            or archived_object is not None
        ):

            lifecycle_request.status = (
                LifecycleStatus
                .RECONCILIATION_REQUIRED.value
            )

            lifecycle_request.error_message = (
                "Архивирование прервано. "
                "Необходимо проверить состояние "
                "исходного файла и архивной копии."
            )

            if archived_object is not None:

                archived_object.status = (
                    "reconciliation_required"
                )

                archived_object.updated_at = (
                    utc_now()
                )

        else:

            lifecycle_request.status = (
                LifecycleStatus.FAILED.value
            )

            lifecycle_request.error_message = (
                "Архивирование не завершено. "
                "Удаление исходного файла "
                "не выполнялось."
            )

        lifecycle_request.updated_at = utc_now()

        add_request_audit(
            lifecycle_request=lifecycle_request,

            user_id=user_id,

            action="lifecycle_archive_failed",

            status="failed",

            extra_details={
                "reconciliation_required": (
                    lifecycle_request.status
                    == LifecycleStatus
                    .RECONCILIATION_REQUIRED.value
                ),
            }
        )

        db.session.commit()

    except Exception:

        db.session.rollback()

        current_app.logger.exception(
            "Не удалось сохранить состояние "
            "прерванного архивирования."
        )


def execute_archive_request(
    user_id,
    request_id
):
    """Полное исполнение запроса архивирования."""

    user = get_lifecycle_user(
        user_id
    )

    require_execution_permission(
        user
    )

    lifecycle_request = get_lifecycle_request(
        user_id=user.id,
        request_id=request_id
    )

    validate_archive_request(
        lifecycle_request
    )

    # Проверяем метаданные и актуальность
    # основания запроса.

    validate_request_before_approval(
        lifecycle_request=lifecycle_request,
        user=user
    )

    source_path, source_fingerprint = (
        validate_physical_file(
            lifecycle_request
        )
    )

    # Резервируем запрос за текущим исполнителем.

    begin_archive_execution(
        lifecycle_request=lifecycle_request,
        user_id=user_id
    )

    archive_creation_started = False

    removal_started = False

    try:

        archive_creation_started = True

        # Создаём архив и проверяем содержимое.

        archive_result = create_verified_archive(
            lifecycle_request=lifecycle_request,

            source_path=source_path,

            source_fingerprint=source_fingerprint
        )

        # Сохраняем сведения об архиве
        # до удаления исходного файла.

        archived_object = save_staged_archive(
            lifecycle_request=lifecycle_request,

            archive_result=archive_result,

            user_id=user_id
        )

        # Повторно проверяем архивную копию.

        verify_staged_archive(
            archived_object
        )

        # Повторно проверяем актуальность
        # основания и исходных метаданных.

        validate_request_before_approval(
            lifecycle_request=lifecycle_request,
            user=user
        )

        # Последняя проверка физического файла.

        ensure_file_unchanged(
            source_path,
            source_fingerprint
        )

        # Только теперь допускается удаление
        # исходного экземпляра.

        removal_started = True

        source_path.unlink()

        if os.path.lexists(source_path):
            raise LifecycleConflictError(
                "После удаления обнаружен "
                "объект по исходному пути."
            )

        # Обновляем каталог, реестр архивов
        # и журнал аудита.

        return finalize_archive_execution(
            lifecycle_request=lifecycle_request,

            archived_object=archived_object,

            user_id=user_id
        )

    except Exception as error:

        current_app.logger.exception(
            "Ошибка архивирования запроса %s.",
            request_id
        )

        record_archive_failure(
            request_id=request_id,

            user_id=user_id,

            reconciliation_required=(
                archive_creation_started
                or removal_started
            )
        )

        if isinstance(
            error,
            LifecycleRequestError
        ):
            raise

        raise LifecycleArchiveError(
            "Не удалось завершить архивирование. "
            "Проверьте состояние запроса."
        ) from error