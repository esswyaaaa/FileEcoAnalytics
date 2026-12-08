
"""Тесты прав доступа и аудита FileEco Analytics."""

import json

from uuid import uuid4

import pytest

from app.extensions import db
from app.models import User, AuditLog

from app.services.experiments.constants import (
    ExperimentStatus,
    ExperimentStage,
    OperationType
)

from app.services.experiments.workspace import (
    BenchmarkError
)

from app.services.experiments.repository import (
    ExperimentNotFoundError,
    get_experiment,
    get_experiments_collection,
    get_measurements_collection,
    mark_experiment_running,
    mark_experiment_failed,
    mark_experiment_cancelled
)

from app.services.experiments.service import (
    ExperimentServiceError,
    ExperimentPermissionError,
    ExperimentAuditError,
    get_experiment_user,
    can_view_experiments,
    can_run_experiments,
    can_view_all_experiments,
    can_view_experiment,
    can_cancel_experiment,
    require_view_permission,
    require_run_permission,
    get_user_scope,
    write_experiment_audit,
    get_accessible_experiment,
    get_accessible_experiment_history,
    get_accessible_experiment_overview,
    get_accessible_experiment_measurements,
    register_experiment,
    execute_experiment,
    start_experiment,
    authorize_experiment_cancellation,
    get_experiment_export_data,
    register_experiment_export
)

from app.services.experiments import service as service_module


# ==================================================
# Вспомогательные фикстуры
# ==================================================

@pytest.fixture
def service_context(
    app_context,
    experiment_mongo
):
    """Подготавливает изолированную тестовую среду."""

    return app_context


@pytest.fixture
def owner_experiment(
    service_context,
    owner_id,
    experiment_parameters
):
    """Создаёт эксперимент владельца данных."""

    return register_experiment(
        user_id=owner_id,
        parameters=experiment_parameters,
        title="Эксперимент владельца"
    )


@pytest.fixture
def another_owner_experiment(
    service_context,
    another_owner_id,
    experiment_parameters
):
    """Создаёт эксперимент другого владельца."""

    return register_experiment(
        user_id=another_owner_id,
        parameters=experiment_parameters,
        title="Эксперимент другого владельца"
    )


@pytest.fixture
def completed_owner_experiment(
    owner_experiment,
    owner_id,
    experiment_parameters
):
    """Выполняет эксперимент владельца."""

    return execute_experiment(
        user_id=owner_id,
        experiment_id=owner_experiment["experiment_id"],
        parameters=experiment_parameters
    )


@pytest.fixture
def running_owner_experiment(
    owner_experiment
):
    """Создаёт состояние выполняемого эксперимента."""

    experiment_id = owner_experiment[
        "experiment_id"
    ]

    mark_experiment_running(experiment_id)

    return get_experiment(experiment_id)


# ==================================================
# Вспомогательные функции
# ==================================================

def find_experiment_audit(
    user_id,
    experiment_id,
    action
):
    """Находит запись аудита конкретного эксперимента."""

    records = AuditLog.query.filter_by(
        user_id=user_id,
        entity_type="experiment",
        action=action
    ).all()

    for record in records:

        if not record.details:
            continue

        details = json.loads(record.details)

        if details.get("experiment_id") == experiment_id:

            return record

    return None


def get_role_user(request, fixture_name):
    """Получает пользователя по имени фикстуры."""

    user_id = request.getfixturevalue(
        fixture_name
    )

    return db.session.get(User, user_id)


# ==================================================
# Получение пользователей
# ==================================================

def test_get_active_user(
    service_context,
    owner_id
):

    user = get_experiment_user(owner_id)

    assert user.id == owner_id

    assert user.is_active is True


def test_get_nonexistent_user(
    service_context
):

    with pytest.raises(ExperimentPermissionError):

        get_experiment_user(999999)


def test_inactive_user_rejected(
    service_context,
    inactive_user_id
):

    with pytest.raises(ExperimentPermissionError):

        get_experiment_user(inactive_user_id)


# ==================================================
# Общие права просмотра
# ==================================================

@pytest.mark.parametrize(
    "fixture_name",
    [
        "owner_id",
        "steward_id",
        "admin_id",
        "auditor_id"
    ]
)
def test_roles_can_view_experiments(
    service_context,
    request,
    fixture_name
):

    user = get_role_user(
        request,
        fixture_name
    )

    assert can_view_experiments(user) is True


def test_inactive_user_cannot_view(
    service_context,
    inactive_user_id
):

    user = db.session.get(
        User,
        inactive_user_id
    )

    assert can_view_experiments(user) is False


# ==================================================
# Права запуска экспериментов
# ==================================================

@pytest.mark.parametrize(
    "fixture_name",
    [
        "owner_id",
        "steward_id",
        "admin_id"
    ]
)
def test_roles_can_run_experiments(
    service_context,
    request,
    fixture_name
):

    user = get_role_user(
        request,
        fixture_name
    )

    assert can_run_experiments(user) is True


def test_auditor_cannot_run(
    service_context,
    auditor_id
):

    user = db.session.get(User, auditor_id)

    assert can_run_experiments(user) is False


def test_inactive_user_cannot_run(
    service_context,
    inactive_user_id
):

    user = db.session.get(
        User,
        inactive_user_id
    )

    assert can_run_experiments(user) is False


def test_require_run_permission_for_auditor(
    service_context,
    auditor_id
):

    user = db.session.get(User, auditor_id)

    with pytest.raises(ExperimentPermissionError):

        require_run_permission(user)


def test_require_view_permission_for_inactive_user(
    service_context,
    inactive_user_id
):

    user = db.session.get(
        User,
        inactive_user_id
    )

    with pytest.raises(ExperimentPermissionError):

        require_view_permission(user)


# ==================================================
# Глобальный доступ
# ==================================================

@pytest.mark.parametrize(
    "fixture_name",
    [
        "steward_id",
        "admin_id",
        "auditor_id"
    ]
)
def test_global_read_roles(
    service_context,
    request,
    fixture_name
):

    user = get_role_user(
        request,
        fixture_name
    )

    assert can_view_all_experiments(user) is True

    assert get_user_scope(user) is None


def test_owner_has_limited_scope(
    service_context,
    owner_id
):

    user = db.session.get(User, owner_id)

    assert can_view_all_experiments(user) is False

    assert get_user_scope(user) == owner_id


# ==================================================
# Доступ к отдельным экспериментам
# ==================================================

def test_owner_can_view_own_experiment(
    owner_experiment,
    owner_id
):

    user = db.session.get(User, owner_id)

    assert can_view_experiment(
        user,
        owner_experiment
    ) is True


def test_owner_cannot_view_foreign_experiment(
    another_owner_experiment,
    owner_id
):

    user = db.session.get(User, owner_id)

    assert can_view_experiment(
        user,
        another_owner_experiment
    ) is False


@pytest.mark.parametrize(
    "fixture_name",
    [
        "steward_id",
        "admin_id",
        "auditor_id"
    ]
)
def test_global_roles_can_view_foreign_experiment(
    owner_experiment,
    request,
    fixture_name
):

    user = get_role_user(
        request,
        fixture_name
    )

    assert can_view_experiment(
        user,
        owner_experiment
    ) is True


def test_get_own_experiment(
    owner_experiment,
    owner_id
):

    result = get_accessible_experiment(
        user_id=owner_id,
        experiment_id=owner_experiment["experiment_id"]
    )

    assert result["user_id"] == owner_id


def test_get_foreign_experiment_denied(
    another_owner_experiment,
    owner_id
):

    with pytest.raises(
        (
            ExperimentPermissionError,
            ExperimentNotFoundError
        )
    ):

        get_accessible_experiment(
            user_id=owner_id,
            experiment_id=another_owner_experiment[
                "experiment_id"
            ]
        )


@pytest.mark.parametrize(
    "fixture_name",
    [
        "steward_id",
        "admin_id",
        "auditor_id"
    ]
)
def test_get_foreign_experiment_for_global_roles(
    owner_experiment,
    request,
    fixture_name
):

    user_id = request.getfixturevalue(
        fixture_name
    )

    result = get_accessible_experiment(
        user_id=user_id,
        experiment_id=owner_experiment["experiment_id"]
    )

    assert result["experiment_id"] == (
        owner_experiment["experiment_id"]
    )


def test_get_missing_experiment(
    service_context,
    owner_id
):

    with pytest.raises(ExperimentNotFoundError):

        get_accessible_experiment(
            user_id=owner_id,
            experiment_id=uuid4().hex
        )


def test_inactive_user_cannot_get_experiment(
    owner_experiment,
    inactive_user_id
):

    with pytest.raises(ExperimentPermissionError):

        get_accessible_experiment(
            user_id=inactive_user_id,
            experiment_id=owner_experiment["experiment_id"]
        )


# ==================================================
# Регистрация экспериментов
# ==================================================

@pytest.mark.parametrize(
    "fixture_name",
    [
        "owner_id",
        "steward_id",
        "admin_id"
    ]
)
def test_allowed_roles_can_register_experiment(
    service_context,
    experiment_parameters,
    request,
    fixture_name
):

    user_id = request.getfixturevalue(
        fixture_name
    )

    result = register_experiment(
        user_id=user_id,
        parameters=experiment_parameters,
        title="Проверка прав запуска"
    )

    assert result["user_id"] == user_id

    assert result["status"] == "pending"

    assert result["parameters"] == (
        experiment_parameters.to_dict()
    )


def test_auditor_cannot_register_experiment(
    service_context,
    auditor_id,
    experiment_parameters
):

    with pytest.raises(ExperimentPermissionError):

        register_experiment(
            user_id=auditor_id,
            parameters=experiment_parameters
        )

    assert (
        get_experiments_collection()
        .count_documents({})
    ) == 0


def test_inactive_user_cannot_register_experiment(
    service_context,
    inactive_user_id,
    experiment_parameters
):

    with pytest.raises(ExperimentPermissionError):

        register_experiment(
            user_id=inactive_user_id,
            parameters=experiment_parameters
        )

    assert (
        get_experiments_collection()
        .count_documents({})
    ) == 0


# ==================================================
# Выполнение экспериментов
# ==================================================

def test_owner_can_execute_experiment(
    completed_owner_experiment,
    owner_id
):

    assert completed_owner_experiment[
        "status"
    ] == "completed"

    assert completed_owner_experiment[
        "user_id"
    ] == owner_id

    assert completed_owner_experiment[
        "measurements_count"
    ] == 42


@pytest.mark.parametrize(
    "fixture_name",
    [
        "steward_id",
        "admin_id"
    ]
)
def test_global_run_roles_can_execute_own_experiment(
    service_context,
    experiment_parameters,
    request,
    fixture_name
):

    user_id = request.getfixturevalue(
        fixture_name
    )

    result = start_experiment(
        user_id=user_id,
        parameters=experiment_parameters,
        title="Проверка выполнения"
    )

    assert result["status"] == "completed"

    assert result["user_id"] == user_id

    assert result["measurements_count"] == 42


def test_owner_cannot_execute_foreign_experiment(
    another_owner_experiment,
    owner_id,
    experiment_parameters
):

    experiment_id = another_owner_experiment[
        "experiment_id"
    ]

    with pytest.raises(
        (
            ExperimentPermissionError,
            ExperimentNotFoundError
        )
    ):

        execute_experiment(
            user_id=owner_id,
            experiment_id=experiment_id,
            parameters=experiment_parameters
        )

    assert get_experiment(
        experiment_id
    )["status"] == "pending"


def test_auditor_cannot_execute_experiment(
    owner_experiment,
    auditor_id,
    experiment_parameters
):

    with pytest.raises(ExperimentPermissionError):

        execute_experiment(
            user_id=auditor_id,
            experiment_id=owner_experiment["experiment_id"],
            parameters=experiment_parameters
        )


def test_completed_experiment_cannot_execute_again(
    completed_owner_experiment,
    owner_id,
    experiment_parameters
):

    with pytest.raises(BenchmarkError):

        execute_experiment(
            user_id=owner_id,
            experiment_id=completed_owner_experiment[
                "experiment_id"
            ],
            parameters=experiment_parameters
        )


def test_changed_parameters_rejected(
    owner_experiment,
    owner_id,
    experiment_parameters
):

    from dataclasses import replace

    changed_parameters = replace(
        experiment_parameters,
        seed=2027
    )

    experiment_id = owner_experiment[
        "experiment_id"
    ]

    with pytest.raises(BenchmarkError):

        execute_experiment(
            user_id=owner_id,
            experiment_id=experiment_id,
            parameters=changed_parameters
        )

    assert get_experiment(
        experiment_id
    )["status"] == "pending"


# ==================================================
# Права отмены
# ==================================================

def test_owner_can_cancel_own_pending_experiment(
    owner_experiment,
    owner_id
):

    user = db.session.get(User, owner_id)

    assert can_cancel_experiment(
        user,
        owner_experiment
    ) is True


def test_owner_can_cancel_own_running_experiment(
    running_owner_experiment,
    owner_id
):

    user = db.session.get(User, owner_id)

    assert can_cancel_experiment(
        user,
        running_owner_experiment
    ) is True


def test_owner_cannot_cancel_foreign_experiment(
    another_owner_experiment,
    owner_id
):

    user = db.session.get(User, owner_id)

    assert can_cancel_experiment(
        user,
        another_owner_experiment
    ) is False


def test_steward_cannot_cancel_foreign_experiment(
    owner_experiment,
    steward_id
):

    user = db.session.get(User, steward_id)

    assert can_cancel_experiment(
        user,
        owner_experiment
    ) is False


def test_steward_can_cancel_own_experiment(
    service_context,
    steward_id,
    experiment_parameters
):

    experiment = register_experiment(
        user_id=steward_id,
        parameters=experiment_parameters
    )

    user = db.session.get(User, steward_id)

    assert can_cancel_experiment(
        user,
        experiment
    ) is True


def test_admin_can_cancel_foreign_experiment(
    owner_experiment,
    admin_id
):

    user = db.session.get(User, admin_id)

    assert can_cancel_experiment(
        user,
        owner_experiment
    ) is True


def test_auditor_cannot_cancel_experiment(
    owner_experiment,
    auditor_id
):

    user = db.session.get(User, auditor_id)

    assert can_cancel_experiment(
        user,
        owner_experiment
    ) is False


def test_inactive_user_cannot_cancel_experiment(
    owner_experiment,
    inactive_user_id
):

    user = db.session.get(
        User,
        inactive_user_id
    )

    assert can_cancel_experiment(
        user,
        owner_experiment
    ) is False


def test_completed_experiment_cannot_be_cancelled(
    completed_owner_experiment,
    owner_id
):

    user = db.session.get(User, owner_id)

    assert can_cancel_experiment(
        user,
        completed_owner_experiment
    ) is False


def test_failed_experiment_cannot_be_cancelled(
    owner_experiment,
    owner_id
):

    experiment_id = owner_experiment[
        "experiment_id"
    ]

    mark_experiment_failed(
        experiment_id,
        "Тестовая ошибка"
    )

    experiment = get_experiment(experiment_id)

    user = db.session.get(User, owner_id)

    assert can_cancel_experiment(
        user,
        experiment
    ) is False


def test_cancelled_experiment_cannot_be_cancelled_again(
    owner_experiment,
    owner_id
):

    experiment_id = owner_experiment[
        "experiment_id"
    ]

    mark_experiment_cancelled(experiment_id)

    experiment = get_experiment(experiment_id)

    user = db.session.get(User, owner_id)

    assert can_cancel_experiment(
        user,
        experiment
    ) is False


def test_experiment_cannot_be_cancelled_during_saving(
    running_owner_experiment,
    owner_id
):

    experiment = dict(
        running_owner_experiment
    )

    experiment["progress"] = {
        **experiment["progress"],
        "stage": ExperimentStage.SAVING.value
    }

    user = db.session.get(User, owner_id)

    assert can_cancel_experiment(
        user,
        experiment
    ) is False


# ==================================================
# Авторизация отмены
# ==================================================

def test_authorize_owner_cancellation(
    owner_experiment,
    owner_id
):

    authorize_experiment_cancellation(
        user_id=owner_id,
        experiment_id=owner_experiment["experiment_id"]
    )


def test_authorize_admin_cancellation(
    owner_experiment,
    admin_id
):

    authorize_experiment_cancellation(
        user_id=admin_id,
        experiment_id=owner_experiment["experiment_id"]
    )


def test_deny_auditor_cancellation(
    owner_experiment,
    auditor_id
):

    with pytest.raises(ExperimentPermissionError):

        authorize_experiment_cancellation(
            user_id=auditor_id,
            experiment_id=owner_experiment["experiment_id"]
        )


def test_deny_foreign_owner_cancellation(
    another_owner_experiment,
    owner_id
):

    with pytest.raises(
        (
            ExperimentPermissionError,
            ExperimentNotFoundError
        )
    ):

        authorize_experiment_cancellation(
            user_id=owner_id,
            experiment_id=another_owner_experiment[
                "experiment_id"
            ]
        )


def test_authorization_does_not_change_status(
    owner_experiment,
    owner_id
):

    experiment_id = owner_experiment[
        "experiment_id"
    ]

    authorize_experiment_cancellation(
        user_id=owner_id,
        experiment_id=experiment_id
    )

    assert get_experiment(
        experiment_id
    )["status"] == "pending"


# ==================================================
# Фактическая отмена выполнения
# ==================================================

def test_cancel_experiment_execution(
    owner_experiment,
    owner_id,
    experiment_parameters
):

    result = execute_experiment(
        user_id=owner_id,
        experiment_id=owner_experiment["experiment_id"],
        parameters=experiment_parameters,
        cancel_callback=lambda: True
    )

    assert result["status"] == "cancelled"

    assert result["measurements_saved"] is False

    assert result["measurements_count"] == 0


def test_cancelled_experiment_has_no_measurements(
    owner_experiment,
    owner_id,
    experiment_parameters
):

    experiment_id = owner_experiment[
        "experiment_id"
    ]

    execute_experiment(
        user_id=owner_id,
        experiment_id=experiment_id,
        parameters=experiment_parameters,
        cancel_callback=lambda: True
    )

    count = (
        get_measurements_collection()
        .count_documents({
            "experiment_id": experiment_id
        })
    )

    assert count == 0


# ==================================================
# История экспериментов
# ==================================================

def test_owner_history_contains_only_own_experiments(
    owner_experiment,
    another_owner_experiment,
    owner_id
):

    history = get_accessible_experiment_history(
        user_id=owner_id
    )

    assert history["total"] == 1

    assert history["items"][0][
        "user_id"
    ] == owner_id


@pytest.mark.parametrize(
    "fixture_name",
    [
        "steward_id",
        "admin_id",
        "auditor_id"
    ]
)
def test_global_roles_history(
    owner_experiment,
    another_owner_experiment,
    request,
    fixture_name
):

    user_id = request.getfixturevalue(
        fixture_name
    )

    history = get_accessible_experiment_history(
        user_id=user_id
    )

    assert history["total"] == 2


def test_history_filter_by_status(
    owner_experiment,
    owner_id
):

    history = get_accessible_experiment_history(
        user_id=owner_id,
        status=ExperimentStatus.PENDING
    )

    assert history["total"] == 1

    assert history["items"][0][
        "status"
    ] == "pending"


def test_inactive_user_history_denied(
    service_context,
    inactive_user_id
):

    with pytest.raises(ExperimentPermissionError):

        get_accessible_experiment_history(
            user_id=inactive_user_id
        )


# ==================================================
# Сводные показатели
# ==================================================

def test_owner_overview_is_scoped(
    owner_experiment,
    another_owner_experiment,
    owner_id
):

    overview = get_accessible_experiment_overview(
        user_id=owner_id
    )

    assert overview["total_experiments"] == 1


@pytest.mark.parametrize(
    "fixture_name",
    [
        "steward_id",
        "admin_id",
        "auditor_id"
    ]
)
def test_global_roles_overview(
    owner_experiment,
    another_owner_experiment,
    request,
    fixture_name
):

    user_id = request.getfixturevalue(
        fixture_name
    )

    overview = get_accessible_experiment_overview(
        user_id=user_id
    )

    assert overview["total_experiments"] == 2


def test_completed_experiment_overview(
    completed_owner_experiment,
    owner_id
):

    overview = get_accessible_experiment_overview(
        user_id=owner_id
    )

    assert overview["completed_experiments"] == 1

    assert overview["total_measurements"] == 42


# ==================================================
# Доступ к исходным измерениям
# ==================================================

def test_owner_can_read_own_measurements(
    completed_owner_experiment,
    owner_id
):

    measurements = (
        get_accessible_experiment_measurements(
            user_id=owner_id,
            experiment_id=completed_owner_experiment[
                "experiment_id"
            ]
        )
    )

    assert len(measurements) == 42


def test_foreign_owner_cannot_read_measurements(
    completed_owner_experiment,
    another_owner_id
):

    with pytest.raises(
        (
            ExperimentPermissionError,
            ExperimentNotFoundError
        )
    ):

        get_accessible_experiment_measurements(
            user_id=another_owner_id,
            experiment_id=completed_owner_experiment[
                "experiment_id"
            ]
        )


@pytest.mark.parametrize(
    "fixture_name",
    [
        "steward_id",
        "admin_id",
        "auditor_id"
    ]
)
def test_global_roles_can_read_measurements(
    completed_owner_experiment,
    request,
    fixture_name
):

    user_id = request.getfixturevalue(
        fixture_name
    )

    measurements = (
        get_accessible_experiment_measurements(
            user_id=user_id,
            experiment_id=completed_owner_experiment[
                "experiment_id"
            ]
        )
    )

    assert len(measurements) == 42


def test_measurements_filter(
    completed_owner_experiment,
    owner_id
):

    measurements = (
        get_accessible_experiment_measurements(
            user_id=owner_id,
            experiment_id=completed_owner_experiment[
                "experiment_id"
            ],
            operation=OperationType.READ,
            file_count=10
        )
    )

    assert len(measurements) == 3

    assert all(
        item["operation"] == "read"
        and item["file_count"] == 10
        for item in measurements
    )


# ==================================================
# Права экспорта
# ==================================================

@pytest.mark.parametrize(
    "fixture_name",
    [
        "owner_id",
        "steward_id",
        "admin_id",
        "auditor_id"
    ]
)
def test_allowed_roles_can_get_export_data(
    completed_owner_experiment,
    request,
    fixture_name
):

    user_id = request.getfixturevalue(
        fixture_name
    )

    data = get_experiment_export_data(
        user_id=user_id,
        experiment_id=completed_owner_experiment[
            "experiment_id"
        ]
    )

    assert data["experiment"][
        "status"
    ] == "completed"

    assert len(data["measurements"]) == 42


def test_foreign_owner_export_denied(
    completed_owner_experiment,
    another_owner_id
):

    with pytest.raises(
        (
            ExperimentPermissionError,
            ExperimentNotFoundError
        )
    ):

        get_experiment_export_data(
            user_id=another_owner_id,
            experiment_id=completed_owner_experiment[
                "experiment_id"
            ]
        )


def test_pending_experiment_export_denied(
    owner_experiment,
    owner_id
):

    with pytest.raises(BenchmarkError):

        get_experiment_export_data(
            user_id=owner_id,
            experiment_id=owner_experiment["experiment_id"]
        )


def test_invalid_export_format_rejected(
    completed_owner_experiment,
    owner_id
):

    with pytest.raises(BenchmarkError):

        register_experiment_export(
            user_id=owner_id,
            experiment_id=completed_owner_experiment[
                "experiment_id"
            ],
            export_format="invalid"
        )


# ==================================================
# Журнал аудита
# ==================================================

def test_direct_audit_record_creation(
    service_context,
    owner_id
):

    experiment_id = uuid4().hex

    write_experiment_audit(
        user_id=owner_id,
        action="experiment_test",
        experiment_id=experiment_id,
        details={
            "message": "Проверка аудита"
        },
        status="success"
    )

    record = find_experiment_audit(
        user_id=owner_id,
        experiment_id=experiment_id,
        action="experiment_test"
    )

    assert record is not None

    assert record.user_id == owner_id

    assert record.entity_type == "experiment"

    assert record.status == "success"

    assert record.created_at is not None


def test_audit_details_serialization(
    service_context,
    owner_id
):

    experiment_id = uuid4().hex

    write_experiment_audit(
        user_id=owner_id,
        action="experiment_test",
        experiment_id=experiment_id,
        details={
            "file_count": 10,
            "message": "Русский текст"
        }
    )

    record = find_experiment_audit(
        user_id=owner_id,
        experiment_id=experiment_id,
        action="experiment_test"
    )

    details = json.loads(record.details)

    assert details["experiment_id"] == experiment_id

    assert details["data"]["file_count"] == 10

    assert details["data"]["message"] == (
        "Русский текст"
    )


def test_experiment_creation_audited(
    owner_experiment,
    owner_id
):

    record = find_experiment_audit(
        user_id=owner_id,
        experiment_id=owner_experiment["experiment_id"],
        action="experiment_create"
    )

    assert record is not None

    assert record.status == "success"


def test_experiment_start_audited(
    completed_owner_experiment,
    owner_id
):

    record = find_experiment_audit(
        user_id=owner_id,
        experiment_id=completed_owner_experiment[
            "experiment_id"
        ],
        action="experiment_start"
    )

    assert record is not None

    assert record.status == "success"


def test_experiment_completion_audited(
    completed_owner_experiment,
    owner_id
):

    record = find_experiment_audit(
        user_id=owner_id,
        experiment_id=completed_owner_experiment[
            "experiment_id"
        ],
        action="experiment_complete"
    )

    assert record is not None

    assert record.status == "success"


def test_completed_experiment_audit_flag(
    completed_owner_experiment
):

    assert completed_owner_experiment[
        "audit_saved"
    ] is True


@pytest.mark.parametrize(
    "export_format",
    ["csv", "json"]
)
def test_experiment_export_audited(
    completed_owner_experiment,
    owner_id,
    export_format
):

    experiment_id = completed_owner_experiment[
        "experiment_id"
    ]

    register_experiment_export(
        user_id=owner_id,
        experiment_id=experiment_id,
        export_format=export_format
    )

    records = AuditLog.query.filter_by(
        user_id=owner_id,
        entity_type="experiment"
    ).all()

    export_records = []

    for record in records:

        if "export" not in record.action:
            continue

        if not record.details:
            continue

        details = json.loads(record.details)

        if details.get("experiment_id") == experiment_id:

            export_records.append(record)

    assert export_records

    assert any(
        record.status == "success"
        for record in export_records
    )


def test_auditor_export_is_audited(
    completed_owner_experiment,
    auditor_id
):

    register_experiment_export(
        user_id=auditor_id,
        experiment_id=completed_owner_experiment[
            "experiment_id"
        ],
        export_format="json"
    )

    records = AuditLog.query.filter_by(
        user_id=auditor_id,
        entity_type="experiment"
    ).all()

    assert any(
        "export" in record.action
        for record in records
    )


# ==================================================
# Ошибки выполнения и аудит
# ==================================================

def test_experiment_failure_is_saved(
    owner_experiment,
    owner_id,
    experiment_parameters,
    monkeypatch
):

    def failing_runner(*args, **kwargs):

        raise ExperimentServiceError(
            "Simulated experiment failure"
        )

    monkeypatch.setattr(
        service_module,
        "run_experiment",
        failing_runner
    )

    experiment_id = owner_experiment[
        "experiment_id"
    ]

    with pytest.raises(BenchmarkError):

        execute_experiment(
            user_id=owner_id,
            experiment_id=experiment_id,
            parameters=experiment_parameters
        )

    experiment = get_experiment(experiment_id)

    assert experiment["status"] == "failed"

    assert experiment["measurements_saved"] is False

    assert experiment["measurements_count"] == 0


def test_failed_experiment_has_audit_record(
    owner_experiment,
    owner_id,
    experiment_parameters,
    monkeypatch
):

    def failing_runner(*args, **kwargs):

        raise ExperimentServiceError(
            "Simulated experiment failure"
        )

    monkeypatch.setattr(
        service_module,
        "run_experiment",
        failing_runner
    )

    experiment_id = owner_experiment[
        "experiment_id"
    ]

    with pytest.raises(BenchmarkError):

        execute_experiment(
            user_id=owner_id,
            experiment_id=experiment_id,
            parameters=experiment_parameters
        )

    records = AuditLog.query.filter_by(
        user_id=owner_id,
        entity_type="experiment"
    ).all()

    failure_records = []

    for record in records:

        if not record.details:
            continue

        details = json.loads(record.details)

        if (
            details.get("experiment_id") == experiment_id
            and record.status != "success"
        ):

            failure_records.append(record)

    assert failure_records


def test_cancelled_experiment_is_audited(
    owner_experiment,
    owner_id,
    experiment_parameters
):

    experiment_id = owner_experiment[
        "experiment_id"
    ]

    execute_experiment(
        user_id=owner_id,
        experiment_id=experiment_id,
        parameters=experiment_parameters,
        cancel_callback=lambda: True
    )

    records = AuditLog.query.filter_by(
        user_id=owner_id,
        entity_type="experiment"
    ).all()

    cancellation_records = []

    for record in records:

        if not record.details:
            continue

        details = json.loads(record.details)

        if (
            details.get("experiment_id") == experiment_id
            and "cancel" in record.action
        ):

            cancellation_records.append(record)

    assert cancellation_records


def test_registration_audit_failure(
    service_context,
    owner_id,
    experiment_parameters,
    monkeypatch
):

    def failing_audit(*args, **kwargs):

        raise ExperimentAuditError(
            "Simulated audit failure"
        )

    monkeypatch.setattr(
        service_module,
        "write_experiment_audit",
        failing_audit
    )

    with pytest.raises(BenchmarkError):

        register_experiment(
            user_id=owner_id,
            parameters=experiment_parameters
        )

    documents = list(
        get_experiments_collection().find({
            "user_id": owner_id
        })
    )

    assert len(documents) == 1

    assert documents[0]["status"] == "failed"

    assert documents[0]["measurements_saved"] is False


# ==================================================
# Изоляция данных пользователей
# ==================================================

def test_denied_access_does_not_modify_experiment(
    another_owner_experiment,
    owner_id
):

    experiment_id = another_owner_experiment[
        "experiment_id"
    ]

    before = get_experiment(experiment_id)

    with pytest.raises(
        (
            ExperimentPermissionError,
            ExperimentNotFoundError
        )
    ):

        get_accessible_experiment(
            user_id=owner_id,
            experiment_id=experiment_id
        )

    after = get_experiment(experiment_id)

    assert before == after


def test_auditor_read_does_not_modify_experiment(
    completed_owner_experiment,
    auditor_id
):

    experiment_id = completed_owner_experiment[
        "experiment_id"
    ]

    before = get_experiment(experiment_id)

    get_accessible_experiment(
        user_id=auditor_id,
        experiment_id=experiment_id
    )

    get_accessible_experiment_measurements(
        user_id=auditor_id,
        experiment_id=experiment_id
    )

    after = get_experiment(experiment_id)

    assert before == after


def test_user_experiments_remain_separate(
    owner_experiment,
    another_owner_experiment,
    owner_id,
    another_owner_id
):

    first_history = get_accessible_experiment_history(
        user_id=owner_id
    )

    second_history = get_accessible_experiment_history(
        user_id=another_owner_id
    )

    first_ids = {
        item["experiment_id"]
        for item in first_history["items"]
    }

    second_ids = {
        item["experiment_id"]
        for item in second_history["items"]
    }

    assert first_ids.isdisjoint(second_ids)
