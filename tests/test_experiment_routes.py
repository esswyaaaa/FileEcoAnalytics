
"""Тесты маршрутов и форм исследовательского модуля."""

from uuid import uuid4

import pytest

from werkzeug.datastructures import MultiDict

from app.forms.experiments import ExperimentForm

from app.routes import experiments as routes_module

from app.services.experiments.constants import (
    DEFAULT_OPERATIONS
)

from app.services.experiments.repository import (
    get_experiment,
    get_experiments_collection
)

from app.services.experiments.service import (
    register_experiment,
    ExperimentPermissionError
)

from app.services.experiments.workspace import (
    BenchmarkBusyError
)


BASE_URL = "/experiments"


# ==================================================
# Вспомогательные фикстуры
# ==================================================

@pytest.fixture
def valid_form_data():

    return {
        "title": "Тестовое исследование",
        "file_counts": "10, 20",
        "file_size_kib": "1",
        "repetitions": "3",
        "operations": [
            operation.value
            for operation in DEFAULT_OPERATIONS
        ],
        "seed": "2026"
    }


@pytest.fixture
def owner_client(
    client,
    login_as,
    owner_id,
    experiment_mongo
):

    login_as(owner_id)

    return client


@pytest.fixture
def pending_experiment(
    app_context,
    experiment_mongo,
    owner_id,
    experiment_parameters
):

    return register_experiment(
        user_id=owner_id,
        parameters=experiment_parameters,
        title="Эксперимент для проверки маршрутов"
    )


@pytest.fixture
def foreign_experiment(
    app_context,
    experiment_mongo,
    another_owner_id,
    experiment_parameters
):

    return register_experiment(
        user_id=another_owner_id,
        parameters=experiment_parameters,
        title="Чужой закрытый эксперимент"
    )


# ==================================================
# Проверка форм
# ==================================================

def validate_form(app, data):

    with app.test_request_context(
        f"{BASE_URL}/run",
        method="POST",
        data=MultiDict(data)
    ):

        form = ExperimentForm()

        return form.validate(), form


def test_valid_experiment_form(
    app,
    valid_form_data
):

    valid, form = validate_form(
        app,
        valid_form_data
    )

    assert valid, form.errors

    assert form.parameters is not None

    assert form.parameters.file_counts == (
        10, 20
    )

    assert form.parameters.file_size_bytes == 1024

    assert form.parameters.repetitions == 3

    assert form.parameters.seed == 2026

    assert form.parameters.total_measurements == 42


@pytest.mark.parametrize(
    "file_counts",
    [
        "10,20",
        "10;20",
        "10 20",
        "20,10"
    ]
)
def test_supported_file_count_formats(
    app,
    valid_form_data,
    file_counts
):

    valid_form_data["file_counts"] = file_counts

    valid, form = validate_form(
        app,
        valid_form_data
    )

    assert valid, form.errors

    assert form.parameters.file_counts == (
        10, 20
    )


@pytest.mark.parametrize(
    "file_counts",
    [
        "",
        "10",
        "10,10",
        "0,20",
        "-10,20",
        "9,20",
        "10,1001",
        "10.5,20",
        "abc,20",
        "10,20,30,40,50,60,70,80,90,100,110"
    ]
)
def test_invalid_file_counts(
    app,
    valid_form_data,
    file_counts
):

    valid_form_data["file_counts"] = file_counts

    valid, form = validate_form(
        app,
        valid_form_data
    )

    assert valid is False

    assert form.file_counts.errors


@pytest.mark.parametrize(
    "file_size",
    [
        "",
        "0",
        "-1",
        "1025",
        "abc",
        "1.5"
    ]
)
def test_invalid_file_size(
    app,
    valid_form_data,
    file_size
):

    valid_form_data["file_size_kib"] = file_size

    valid, form = validate_form(
        app,
        valid_form_data
    )

    assert valid is False

    assert form.file_size_kib.errors


@pytest.mark.parametrize(
    "repetitions",
    [
        "",
        "0",
        "-1",
        "2",
        "21",
        "abc"
    ]
)
def test_invalid_repetitions(
    app,
    valid_form_data,
    repetitions
):

    valid_form_data["repetitions"] = repetitions

    valid, form = validate_form(
        app,
        valid_form_data
    )

    assert valid is False

    assert form.repetitions.errors


@pytest.mark.parametrize(
    "seed",
    [
        "",
        "-1",
        "4294967296",
        "abc"
    ]
)
def test_invalid_seed(
    app,
    valid_form_data,
    seed
):

    valid_form_data["seed"] = seed

    valid, form = validate_form(
        app,
        valid_form_data
    )

    assert valid is False

    assert form.seed.errors


@pytest.mark.parametrize(
    "seed",
    ["0", "4294967295"]
)
def test_valid_seed_boundaries(
    app,
    valid_form_data,
    seed
):

    valid_form_data["seed"] = seed

    valid, form = validate_form(
        app,
        valid_form_data
    )

    assert valid, form.errors

    assert form.parameters.seed == int(seed)


def test_empty_operations_rejected(
    app,
    valid_form_data
):

    valid_form_data["operations"] = []

    valid, form = validate_form(
        app,
        valid_form_data
    )

    assert valid is False

    assert form.operations.errors


def test_unknown_operation_rejected(
    app,
    valid_form_data
):

    valid_form_data["operations"] = [
        "read",
        "unknown"
    ]

    valid, form = validate_form(
        app,
        valid_form_data
    )

    assert valid is False

    assert form.operations.errors


def test_single_operation_allowed(
    app,
    valid_form_data
):

    valid_form_data["operations"] = ["read"]

    valid, form = validate_form(
        app,
        valid_form_data
    )

    assert valid, form.errors

    assert form.parameters.total_measurements == 6


def test_long_title_rejected(
    app,
    valid_form_data
):

    valid_form_data["title"] = "a" * 201

    valid, form = validate_form(
        app,
        valid_form_data
    )

    assert valid is False

    assert form.title.errors


# ==================================================
# Защита от неавторизованных пользователей
# ==================================================

@pytest.mark.parametrize(
    "suffix",
    [
        "/",
        "/history",
        f"/{'a' * 32}",
        f"/{'a' * 32}/progress",
        f"/{'a' * 32}/export/json"
    ]
)
def test_anonymous_get_requires_login(
    client,
    suffix
):

    response = client.get(
        BASE_URL + suffix
    )

    assert response.status_code == 302

    assert "login" in response.headers["Location"]


def test_anonymous_run_requires_login(
    client,
    valid_form_data
):

    response = client.post(
        f"{BASE_URL}/run",
        data=valid_form_data
    )

    assert response.status_code == 302

    assert "login" in response.headers["Location"]


def test_anonymous_cancel_requires_login(
    client
):

    response = client.post(
        f"{BASE_URL}/{uuid4().hex}/cancel"
    )

    assert response.status_code == 302

    assert "login" in response.headers["Location"]


# ==================================================
# Главная страница исследовательского модуля
# ==================================================

@pytest.mark.parametrize(
    "role_fixture",
    [
        "owner_id",
        "steward_id",
        "admin_id",
        "auditor_id"
    ]
)
def test_roles_can_open_experiment_index(
    client,
    login_as,
    experiment_mongo,
    request,
    role_fixture
):

    user_id = request.getfixturevalue(
        role_fixture
    )

    login_as(user_id)

    response = client.get(
        f"{BASE_URL}/"
    )

    assert response.status_code == 200


def test_experiment_index_contains_form(
    owner_client
):

    response = owner_client.get(
        f"{BASE_URL}/"
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert 'name="file_counts"' in html

    assert 'name="repetitions"' in html

    assert 'name="file_size_kib"' in html


# ==================================================
# Запуск эксперимента
# ==================================================

@pytest.mark.parametrize(
    "role_fixture",
    [
        "owner_id",
        "steward_id",
        "admin_id"
    ]
)
def test_allowed_roles_can_submit_experiment(
    client,
    login_as,
    experiment_mongo,
    valid_form_data,
    monkeypatch,
    request,
    role_fixture
):

    user_id = request.getfixturevalue(
        role_fixture
    )

    login_as(user_id)

    captured = {}

    def fake_start(
        user_id,
        parameters,
        title=None
    ):

        captured["user_id"] = user_id

        captured["parameters"] = parameters

        return register_experiment(
            user_id=user_id,
            parameters=parameters,
            title=title
        )

    monkeypatch.setattr(
        routes_module,
        "start_background_experiment",
        fake_start
    )

    response = client.post(
        f"{BASE_URL}/run",
        data=valid_form_data
    )

    assert response.status_code == 302

    assert captured["user_id"] == user_id

    assert captured[
        "parameters"
    ].total_measurements == 42

    experiment_id = (
        response.headers["Location"]
        .rstrip("/")
        .split("/")[-1]
    )

    with client.application.app_context():

        experiment = get_experiment(
            experiment_id
        )

        assert experiment["user_id"] == user_id

        assert experiment["status"] == "pending"


def test_auditor_cannot_start_experiment(
    client,
    login_as,
    auditor_id,
    experiment_mongo,
    valid_form_data
):

    login_as(auditor_id)

    response = client.post(
        f"{BASE_URL}/run",
        data=valid_form_data
    )

    assert response.status_code == 403

    assert (
        experiment_mongo["experiments"]
        .count_documents({})
    ) == 0


def test_invalid_form_does_not_start_experiment(
    owner_client,
    experiment_mongo,
    valid_form_data
):

    valid_form_data["file_counts"] = "invalid"

    response = owner_client.post(
        f"{BASE_URL}/run",
        data=valid_form_data
    )

    assert response.status_code == 400

    assert (
        experiment_mongo["experiments"]
        .count_documents({})
    ) == 0


def test_busy_experiment_workspace(
    owner_client,
    valid_form_data,
    monkeypatch
):

    def fake_start(*args, **kwargs):

        raise BenchmarkBusyError(
            "Другой эксперимент уже выполняется."
        )

    monkeypatch.setattr(
        routes_module,
        "start_background_experiment",
        fake_start
    )

    response = owner_client.post(
        f"{BASE_URL}/run",
        data=valid_form_data
    )

    assert response.status_code == 400


def test_run_does_not_allow_get(
    owner_client
):

    response = owner_client.get(
        f"{BASE_URL}/run"
    )

    # Динамический маршрут результата также может
    # перехватить строку "run".
    assert response.status_code in (404, 405)


# ==================================================
# История экспериментов
# ==================================================

def test_owner_can_open_history(
    owner_client
):

    response = owner_client.get(
        f"{BASE_URL}/history"
    )

    assert response.status_code == 200


def test_owner_history_hides_foreign_experiment(
    owner_client,
    pending_experiment,
    foreign_experiment
):

    response = owner_client.get(
        f"{BASE_URL}/history"
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert pending_experiment["title"] in html

    assert foreign_experiment["title"] not in html


@pytest.mark.parametrize(
    "role_fixture",
    [
        "steward_id",
        "admin_id",
        "auditor_id"
    ]
)
def test_global_roles_can_view_history(
    client,
    login_as,
    pending_experiment,
    foreign_experiment,
    request,
    role_fixture
):

    login_as(
        request.getfixturevalue(role_fixture)
    )

    response = client.get(
        f"{BASE_URL}/history"
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert pending_experiment["title"] in html

    assert foreign_experiment["title"] in html


def test_history_status_filter(
    owner_client,
    pending_experiment
):

    response = owner_client.get(
        f"{BASE_URL}/history?status=pending"
    )

    assert response.status_code == 200

    assert pending_experiment["title"] in (
        response.get_data(as_text=True)
    )


def test_invalid_history_status(
    owner_client
):

    response = owner_client.get(
        f"{BASE_URL}/history?status=invalid"
    )

    assert response.status_code == 400


def test_history_page_outside_range(
    owner_client
):

    response = owner_client.get(
        f"{BASE_URL}/history?page=999"
    )

    assert response.status_code == 302


# ==================================================
# Страница результатов
# ==================================================

def test_owner_can_open_own_experiment(
    owner_client,
    pending_experiment
):

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    response = owner_client.get(
        f"{BASE_URL}/{experiment_id}"
    )

    assert response.status_code == 200


def test_owner_cannot_open_foreign_experiment(
    owner_client,
    foreign_experiment
):

    experiment_id = foreign_experiment[
        "experiment_id"
    ]

    response = owner_client.get(
        f"{BASE_URL}/{experiment_id}"
    )

    assert response.status_code in (403, 404)


@pytest.mark.parametrize(
    "role_fixture",
    [
        "steward_id",
        "admin_id",
        "auditor_id"
    ]
)
def test_global_roles_can_open_foreign_experiment(
    client,
    login_as,
    pending_experiment,
    request,
    role_fixture
):

    login_as(
        request.getfixturevalue(role_fixture)
    )

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    response = client.get(
        f"{BASE_URL}/{experiment_id}"
    )

    assert response.status_code == 200


def test_completed_experiment_page(
    owner_client,
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = owner_client.get(
        f"{BASE_URL}/{experiment_id}"
    )

    assert response.status_code == 200


def test_nonexistent_experiment(
    owner_client
):

    response = owner_client.get(
        f"{BASE_URL}/{uuid4().hex}"
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    "experiment_id",
    [
        "invalid",
        "123",
        "a" * 31,
        "a" * 33,
        "g" * 32
    ]
)
def test_invalid_experiment_identifier(
    owner_client,
    experiment_id
):

    response = owner_client.get(
        f"{BASE_URL}/{experiment_id}"
    )

    assert response.status_code == 404


# ==================================================
# API прогресса
# ==================================================

def test_pending_experiment_progress(
    owner_client,
    pending_experiment
):

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    response = owner_client.get(
        f"{BASE_URL}/{experiment_id}/progress"
    )

    assert response.status_code == 200

    assert response.is_json

    data = response.get_json()

    assert data["experiment_id"] == experiment_id

    assert data["status"] == "pending"

    assert data["finished"] is False

    assert data["progress"]["percent"] == 0

    assert data["progress"][
        "total_measurements"
    ] == 42


def test_completed_experiment_progress(
    owner_client,
    saved_experiment
):

    experiment_id = saved_experiment[
        "experiment_id"
    ]

    response = owner_client.get(
        f"{BASE_URL}/{experiment_id}/progress"
    )

    assert response.status_code == 200

    data = response.get_json()

    assert data["status"] == "completed"

    assert data["finished"] is True

    assert data["progress"]["percent"] == 100

    assert data["can_cancel"] is False


def test_progress_cache_disabled(
    owner_client,
    pending_experiment
):

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    response = owner_client.get(
        f"{BASE_URL}/{experiment_id}/progress"
    )

    assert "no-store" in response.headers.get(
        "Cache-Control",
        ""
    )


def test_foreign_progress_denied(
    owner_client,
    foreign_experiment
):

    experiment_id = foreign_experiment[
        "experiment_id"
    ]

    response = owner_client.get(
        f"{BASE_URL}/{experiment_id}/progress"
    )

    assert response.status_code in (403, 404)


# ==================================================
# Отмена эксперимента
# ==================================================

def test_cancel_request(
    owner_client,
    owner_id,
    pending_experiment,
    monkeypatch
):

    captured = {}

    def fake_cancel(
        user_id,
        experiment_id
    ):

        captured["user_id"] = user_id

        captured["experiment_id"] = experiment_id

        return True

    monkeypatch.setattr(
        routes_module,
        "request_experiment_cancellation",
        fake_cancel
    )

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    response = owner_client.post(
        f"{BASE_URL}/{experiment_id}/cancel"
    )

    assert response.status_code == 302

    assert captured["user_id"] == owner_id

    assert captured[
        "experiment_id"
    ] == experiment_id


def test_auditor_cannot_cancel(
    client,
    login_as,
    auditor_id,
    pending_experiment
):

    login_as(auditor_id)

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    response = client.post(
        f"{BASE_URL}/{experiment_id}/cancel"
    )

    assert response.status_code == 403


def test_cancel_permission_error(
    owner_client,
    pending_experiment,
    monkeypatch
):

    def denied_cancel(*args, **kwargs):

        raise ExperimentPermissionError(
            "Доступ запрещён."
        )

    monkeypatch.setattr(
        routes_module,
        "request_experiment_cancellation",
        denied_cancel
    )

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    response = owner_client.post(
        f"{BASE_URL}/{experiment_id}/cancel"
    )

    assert response.status_code == 403


def test_cancel_requires_post(
    owner_client,
    pending_experiment
):

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    response = owner_client.get(
        f"{BASE_URL}/{experiment_id}/cancel"
    )

    assert response.status_code == 405


# ==================================================
# Защита CSRF
# ==================================================

def test_run_requires_csrf_when_enabled(
    app,
    owner_client,
    valid_form_data,
    monkeypatch
):

    monkeypatch.setitem(
        app.config,
        "WTF_CSRF_ENABLED",
        True
    )

    response = owner_client.post(
        f"{BASE_URL}/run",
        data=valid_form_data
    )

    assert response.status_code == 400


def test_cancel_requires_csrf_when_enabled(
    app,
    owner_client,
    pending_experiment,
    monkeypatch
):

    monkeypatch.setitem(
        app.config,
        "WTF_CSRF_ENABLED",
        True
    )

    experiment_id = pending_experiment[
        "experiment_id"
    ]

    response = owner_client.post(
        f"{BASE_URL}/{experiment_id}/cancel"
    )

    assert response.status_code == 400


