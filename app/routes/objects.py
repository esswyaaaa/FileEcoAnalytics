from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    flash,
    abort,
    current_app,
    request
)

from flask_login import (
    login_required,
    current_user
)

from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db

from app.models import FileObject

from app.forms.objects import (
    ObjectForm,
    AutomaticObjectEditForm,
    DeleteObjectForm
)

from app.services.objects import (
    ObjectManagementError,
    create_object,
    update_object,
    delete_object
)

from app.routes.inventory import (
    get_accessible_source,
    can_manage_objects
)

from app.utils.datetime_utils import (
    to_moscow_time
)


objects_bp = Blueprint(
    "objects",
    __name__,
    url_prefix="/inventory"
)


def get_manageable_source(source_id):
    """Получение источника с правом изменения."""

    source = get_accessible_source(source_id)

    if not can_manage_objects(source):
        abort(403)

    return source


def get_manageable_object(object_id):
    """Получение объекта с проверкой прав."""

    file_object = db.session.get(
        FileObject,
        object_id
    )

    if file_object is None:
        abort(404)

    source = get_manageable_source(
        file_object.source_id
    )

    return file_object, source


@objects_bp.route(
    "/<int:source_id>/objects/add",
    methods=["GET", "POST"]
)
@login_required
def add(source_id):
    """Добавление объекта вручную."""

    source = get_manageable_source(
        source_id
    )

    form = ObjectForm()

    if form.validate_on_submit():

        try:
            file_object = create_object(
                source_id=source.id,
                user_id=current_user.id,
                data=form.get_object_data()
            )

        except ObjectManagementError as error:

            db.session.rollback()

            flash(
                str(error),
                "danger"
            )

        except SQLAlchemyError:

            db.session.rollback()

            current_app.logger.exception(
                "Ошибка добавления объекта."
            )

            flash(
                "Не удалось добавить объект. "
                "Повторите попытку позднее.",
                "danger"
            )

        else:

            flash(
                f"Объект «{file_object.name}» "
                f"успешно добавлен.",
                "success"
            )

            return redirect(
                url_for(
                    "inventory.source",
                    source_id=source_id,
                    presence="unconfirmed"
                )
            )

    return render_template(
        "inventory/add_object.html",
        source=source,
        form=form
    )


@objects_bp.route(
    "/objects/<int:object_id>/edit",
    methods=["GET", "POST"]
)
@login_required
def edit(object_id):
    """Редактирование метаданных объекта."""

    file_object, source = get_manageable_object(
        object_id
    )

    if file_object.is_automatic:

        form = AutomaticObjectEditForm(
            obj=file_object
        )

    else:

        form = ObjectForm(
            obj=file_object
        )

        # Преобразование сохранённых дат в МСК
        # только при открытии формы.

        if request.method == "GET":

            form.created_at.data = to_moscow_time(
                file_object.created_at
            )

            form.modified_at.data = to_moscow_time(
                file_object.modified_at
            )

            form.accessed_at.data = to_moscow_time(
                file_object.accessed_at
            )

    if form.validate_on_submit():

        try:

            object_data = form.get_object_data()

            # Сохранение исходной точности даты,
            # если пользователь её не изменял.

            if file_object.is_manual:

                for field_name in (
                    "created_at",
                    "modified_at",
                    "accessed_at"
                ):

                    original_value = getattr(
                        file_object,
                        field_name
                    )

                    local_value = to_moscow_time(
                        original_value
                    )

                    submitted_value = getattr(
                        form,
                        field_name
                    ).data

                    if (
                        local_value is not None
                        and submitted_value is not None
                        and local_value.strftime(
                            "%Y-%m-%dT%H:%M"
                        ) == submitted_value.strftime(
                            "%Y-%m-%dT%H:%M"
                        )
                    ):

                        object_data[field_name] = (
                            original_value
                        )

            updated_object = update_object(
                object_id=file_object.id,
                user_id=current_user.id,
                data=object_data
            )

        except ObjectManagementError as error:

            db.session.rollback()

            flash(
                str(error),
                "danger"
            )

        except SQLAlchemyError:

            db.session.rollback()

            current_app.logger.exception(
                "Ошибка редактирования объекта."
            )

            flash(
                "Не удалось сохранить изменения. "
                "Повторите попытку позднее.",
                "danger"
            )

        else:

            flash(
                f"Изменения объекта "
                f"«{updated_object.name}» сохранены.",
                "success"
            )

            if updated_object.is_manual:
                presence = "unconfirmed"

            elif updated_object.is_present:
                presence = "present"

            else:
                presence = "missing"

            return redirect(
                url_for(
                    "inventory.source",
                    source_id=source.id,
                    presence=presence
                )
            )

    return render_template(
        "inventory/edit_object.html",
        source=source,
        file_object=file_object,
        form=form
    )


@objects_bp.route(
    "/objects/<int:object_id>/delete",
    methods=["GET", "POST"]
)
@login_required
def delete(object_id):
    """Удаление записи после подтверждения."""

    file_object, source = get_manageable_object(
        object_id
    )

    form = DeleteObjectForm()

    if form.validate_on_submit():

        object_name = file_object.name

        try:
            source_id = delete_object(
                object_id=file_object.id,
                user_id=current_user.id
            )

        except ObjectManagementError as error:

            db.session.rollback()

            flash(
                str(error),
                "danger"
            )

        except SQLAlchemyError:

            db.session.rollback()

            current_app.logger.exception(
                "Ошибка удаления объекта."
            )

            flash(
                "Не удалось удалить запись. "
                "Повторите попытку позднее.",
                "danger"
            )

        else:

            flash(
                f"Запись «{object_name}» "
                f"удалена из базы данных.",
                "success"
            )

            return redirect(
                url_for(
                    "inventory.source",
                    source_id=source_id,
                    presence="all"
                )
            )

    return render_template(
        "inventory/delete_object.html",
        source=source,
        file_object=file_object,
        form=form
    )