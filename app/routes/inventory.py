
from datetime import datetime, timedelta

from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    flash,
    request,
    abort,
    current_app
)

from flask_login import (
    login_required,
    current_user
)

from sqlalchemy import (
    select,
    func,
    or_
)

from sqlalchemy.exc import (
    IntegrityError,
    SQLAlchemyError
)

from pymongo.errors import PyMongoError

from app.extensions import db

from app.models import (
    DataSource,
    FileObject,
    AuditLog
)

from app.forms.inventory import (
    DataSourceForm,
    InventoryScanForm
)

from app.services.inventory import (
    InventoryError,
    get_sources_root,
    resolve_source_path,
    inventory_source
)

from app.mongo import get_mongo_db

from app.utils.datetime_utils import (
    moscow_to_utc
)


inventory_bp = Blueprint(
    "inventory",
    __name__,
    url_prefix="/inventory"
)


def can_manage_sources():
    """Право подключения источников."""

    return current_user.has_role(
        "owner",
        "steward",
        "admin"
    )


def can_scan_source(source):
    """Право запуска инвентаризации."""

    if current_user.has_role("steward", "admin"):
        return True

    return (
        current_user.has_role("owner")
        and source.owner_id == current_user.id
    )


def can_manage_objects(source):
    """Право добавления, изменения и удаления объектов."""

    if not source.is_active:
        return False

    if current_user.has_role("steward", "admin"):
        return True

    return (
        current_user.has_role("owner")
        and source.owner_id == current_user.id
    )


def get_accessible_source(source_id):
    """Получение источника с проверкой доступа."""

    source = db.session.get(
        DataSource,
        source_id
    )

    if source is None:
        abort(404)

    if current_user.has_role(
        "admin",
        "steward",
        "auditor"
    ):
        return source

    if (
        current_user.has_role("owner")
        and source.owner_id == current_user.id
    ):
        return source

    abort(403)


@inventory_bp.route("/")
@login_required
def index():
    """Список доступных источников данных."""

    statement = select(DataSource)

    if not current_user.has_role(
        "admin",
        "steward",
        "auditor"
    ):
        statement = statement.where(
            DataSource.owner_id == current_user.id
        )

    statement = statement.order_by(
        DataSource.created_at.desc()
    )

    sources = db.session.scalars(
        statement
    ).all()

    return render_template(
        "inventory/index.html",
        sources=sources,
        can_manage=can_manage_sources()
    )


@inventory_bp.route(
    "/add",
    methods=["GET", "POST"]
)
@login_required
def add_source():
    """Подключение нового источника."""

    if not can_manage_sources():
        abort(403)

    form = DataSourceForm()

    if form.validate_on_submit():

        try:
            source_path = resolve_source_path(
                form.relative_path.data
            )

            root = get_sources_root()

            relative_path = (
                source_path.relative_to(root)
                .as_posix()
            )

            existing_sources = db.session.scalars(
                select(DataSource)
            ).all()

            for existing in existing_sources:

                existing_path = (
                    root / existing.relative_path
                ).resolve()

                if (
                    source_path == existing_path
                    or source_path.is_relative_to(
                        existing_path
                    )
                    or existing_path.is_relative_to(
                        source_path
                    )
                ):
                    form.relative_path.errors.append(
                        "Каталог уже подключён или "
                        "пересекается с другим источником."
                    )

                    return render_template(
                        "inventory/add_source.html",
                        form=form
                    )

            source = DataSource(
                name=form.name.data,
                relative_path=relative_path,
                description=form.description.data,
                owner_id=current_user.id,
                is_active=True
            )

            db.session.add(source)
            db.session.flush()

            audit = AuditLog(
                user_id=current_user.id,
                action="source_create",
                entity_type="data_source",
                entity_id=source.id,

                details=(
                    f"Подключён источник: "
                    f"{source.name}"
                ),

                status="success"
            )

            db.session.add(audit)
            db.session.commit()

        except InventoryError as error:

            db.session.rollback()

            form.relative_path.errors.append(
                str(error)
            )

            return render_template(
                "inventory/add_source.html",
                form=form
            )

        except IntegrityError:

            db.session.rollback()

            flash(
                "Источник уже существует.",
                "danger"
            )

            return render_template(
                "inventory/add_source.html",
                form=form
            )

        except (SQLAlchemyError, OSError):

            db.session.rollback()

            current_app.logger.exception(
                "Ошибка подключения источника."
            )

            flash(
                "Не удалось подключить источник.",
                "danger"
            )

            return render_template(
                "inventory/add_source.html",
                form=form
            )

        flash(
            "Источник успешно подключён.",
            "success"
        )

        return redirect(
            url_for(
                "inventory.source",
                source_id=source.id
            )
        )

    return render_template(
        "inventory/add_source.html",
        form=form
    )


@inventory_bp.route("/<int:source_id>")
@login_required
def source(source_id):
    """Просмотр метаданных источника."""

    source = get_accessible_source(source_id)

    scan_form = InventoryScanForm()

    # Получение параметров поиска и фильтрации.

    search = request.args.get(
        "search", ""
    ).strip()[:255]

    object_type = request.args.get(
        "type", ""
    )

    extension = request.args.get(
        "extension", ""
    ).strip().lower()[:255]

    presence = request.args.get(
        "presence", "present"
    )

    origin = request.args.get(
        "origin", "all"
    )

    sort_by = request.args.get(
        "sort", "name"
    )

    order = request.args.get(
        "order", "asc"
    )

    min_size = request.args.get(
        "min_size", type=int
    )

    max_size = request.args.get(
        "max_size", type=int
    )

    accessed_before = request.args.get(
        "accessed_before", ""
    )

    page = max(
        1,
        request.args.get("page", 1, type=int)
    )

    # Проверка допустимых значений фильтров.

    if presence not in (
        "present",
        "missing",
        "unconfirmed",
        "all"
    ):
        presence = "present"

    if origin not in (
        "automatic",
        "manual",
        "all"
    ):
        origin = "all"

    if order not in ("asc", "desc"):
        order = "asc"

    # Формирование основного запроса.

    statement = select(FileObject).where(
        FileObject.source_id == source_id
    )

    # Фильтрация по происхождению записи.

    if origin in ("automatic", "manual"):

        statement = statement.where(
            FileObject.origin == origin
        )

    # Фильтрация по состоянию объекта.

    if presence == "missing":

        statement = statement.where(
            FileObject.origin == "automatic",
            FileObject.is_present.is_(False)
        )

    elif presence == "unconfirmed":

        statement = statement.where(
            FileObject.origin == "manual"
        )

    elif presence == "present":

        statement = statement.where(
            FileObject.origin == "automatic",
            FileObject.is_present.is_(True)
        )

    # Поиск по метаданным и описанию.

    if search:

        statement = statement.where(
            or_(
                FileObject.name.contains(
                    search, autoescape=True
                ),

                FileObject.relative_path.contains(
                    search, autoescape=True
                ),

                FileObject.owner_name.contains(
                    search, autoescape=True
                ),

                FileObject.checksum.contains(
                    search, autoescape=True
                ),

                FileObject.description.contains(
                    search, autoescape=True
                )
            )
        )

    # Фильтрация по типу объекта.

    if object_type in ("file", "directory"):

        statement = statement.where(
            FileObject.object_type == object_type
        )

    # Фильтрация по расширению.

    if extension:

        if not extension.startswith("."):
            extension = "." + extension

        statement = statement.where(
            FileObject.extension == extension
        )

    # Проверка диапазона размеров.

    max_sqlite_integer = 9223372036854775807

    if (
        min_size is not None
        and not 0 <= min_size <= max_sqlite_integer
    ) or (
        max_size is not None
        and not 0 <= max_size <= max_sqlite_integer
    ) or (
        min_size is not None
        and max_size is not None
        and min_size > max_size
    ):
        flash(
            "Укажите корректный диапазон размеров.",
            "warning"
        )

        min_size = None
        max_size = None

    if min_size is not None:

        statement = statement.where(
            FileObject.size_bytes >= min_size
        )

    if max_size is not None:

        statement = statement.where(
            FileObject.size_bytes <= max_size
        )

    # Фильтрация по дате последнего обращения.

    if accessed_before:

        try:
            local_date_limit = datetime.strptime(
                accessed_before,
                "%Y-%m-%d"
            ) + timedelta(days=1)

            date_limit = moscow_to_utc(
                local_date_limit
            ).replace(tzinfo=None)

            statement = statement.where(
                FileObject.accessed_at < date_limit
            )

        except (ValueError, OverflowError):

            flash(
                "Укажите корректную дату обращения.",
                "warning"
            )

    # Сортировка объектов.

    allowed_sort_fields = {
        "name": FileObject.name,
        "type": FileObject.object_type,
        "size": FileObject.size_bytes,
        "created": FileObject.created_at,
        "modified": FileObject.modified_at,
        "accessed": FileObject.accessed_at,
        "scanned": FileObject.scanned_at,
        "owner": FileObject.owner_name,
        "origin": FileObject.origin,
        "updated": FileObject.updated_at,
    }

    if sort_by not in allowed_sort_fields:
        sort_by = "name"

    sort_column = allowed_sort_fields[sort_by]

    if order == "desc":

        statement = statement.order_by(
            sort_column.desc()
        )

    else:

        statement = statement.order_by(
            sort_column.asc()
        )

    statement = statement.order_by(
        FileObject.id.asc()
    )

    # Постраничный вывод.

    page = min(
        page,
        max_sqlite_integer // 25
    )

    pagination = db.paginate(
        statement,
        page=page,
        per_page=25,
        error_out=False
    )

    # Статистика реальных объектов.
    # Ручные записи не включаются в расчёты.

    present_filter = (
        FileObject.source_id == source_id,
        FileObject.origin == "automatic",
        FileObject.is_present.is_(True)
    )

    files_count = db.session.scalar(
        select(func.count(FileObject.id))
        .where(
            *present_filter,
            FileObject.object_type == "file"
        )
    )

    directories_count = db.session.scalar(
        select(func.count(FileObject.id))
        .where(
            *present_filter,
            FileObject.object_type == "directory"
        )
    )

    total_size = db.session.scalar(
        select(
            func.coalesce(
                func.sum(FileObject.size_bytes),
                0
            )
        ).where(
            *present_filter,
            FileObject.object_type == "file"
        )
    )

    # Количество отсутствующих реальных объектов.

    missing_count = db.session.scalar(
        select(func.count(FileObject.id))
        .where(
            FileObject.source_id == source_id,
            FileObject.origin == "automatic",
            FileObject.is_present.is_(False)
        )
    )

    # Количество ручных неподтверждённых записей.

    manual_count = db.session.scalar(
        select(func.count(FileObject.id))
        .where(
            FileObject.source_id == source_id,
            FileObject.origin == "manual"
        )
    )

    statistics = {
        "files_count": files_count,

        "directories_count": directories_count,

        "objects_count": (
            files_count + directories_count
        ),

        "total_size_bytes": total_size,

        "missing_count": missing_count,

        "manual_count": manual_count,

        "catalog_count": (
            files_count
            + directories_count
            + missing_count
            + manual_count
        ),
    }

    # Получение истории инвентаризации из MongoDB.

    snapshots = []
    history_available = True

    try:
        mongo_db = get_mongo_db()

        snapshots = list(
            mongo_db.inventory_snapshots
            .find({"source_id": source_id})
            .sort("scanned_at", -1)
            .limit(10)
        )

    except PyMongoError:

        history_available = False

        current_app.logger.warning(
            "История инвентаризации недоступна."
        )

    # Сохранение параметров фильтрации.

    filters = {
        "search": search,
        "type": object_type,
        "extension": extension,
        "presence": presence,
        "origin": origin,
        "sort": sort_by,
        "order": order,
        "min_size": min_size,
        "max_size": max_size,
        "accessed_before": accessed_before
    }

    return render_template(
        "inventory/source.html",

        source=source,

        objects=pagination.items,

        pagination=pagination,

        statistics=statistics,

        snapshots=snapshots,

        history_available=history_available,

        filters=filters,

        scan_form=scan_form,

        can_scan=can_scan_source(source),

        can_manage_objects=can_manage_objects(source)
    )


@inventory_bp.route(
    "/<int:source_id>/scan",
    methods=["POST"]
)
@login_required
def scan(source_id):
    """Запуск инвентаризации источника."""

    source = get_accessible_source(source_id)

    if not can_scan_source(source):
        abort(403)

    form = InventoryScanForm()

    if not form.validate_on_submit():
        abort(400)

    try:
        result = inventory_source(
            source_id=source_id,
            user_id=current_user.id
        )

        flash(
            f"Инвентаризация завершена. "
            f"Объектов: {result['objects_count']}. "
            f"Новых: {result['new_objects']}. "
            f"Изменённых: {result['updated_objects']}. "
            f"Отсутствующих: {result['missing_objects']}.",
            "success"
        )

        if result["confirmed_objects"]:

            flash(
                f"Подтверждено ручных записей: "
                f"{result['confirmed_objects']}.",
                "success"
            )

        if result["skipped_count"]:

            flash(
                f"Пропущено объектов: "
                f"{result['skipped_count']}.",
                "warning"
            )

        if result["unknown_owners_count"]:

            flash(
                "Для некоторых объектов не удалось "
                "определить владельца.",
                "warning"
            )

        if not result["snapshot_saved"]:

            flash(
                "Метаданные сохранены, но история "
                "инвентаризации временно недоступна.",
                "warning"
            )

    except InventoryError as error:

        db.session.rollback()

        flash(
            str(error),
            "danger"
        )

    except (SQLAlchemyError, OSError):

        db.session.rollback()

        current_app.logger.exception(
            "Ошибка инвентаризации."
        )

        flash(
            "Не удалось выполнить инвентаризацию. "
            "Повторите попытку позднее.",
            "danger"
        )

    return redirect(
        url_for(
            "inventory.source",
            source_id=source_id
        )
    )
