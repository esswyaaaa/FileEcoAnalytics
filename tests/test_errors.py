
from unittest.mock import patch

import pytest

from flask import abort
from sqlalchemy.exc import SQLAlchemyError


@pytest.mark.parametrize(
    "code",
    [400, 403, 404, 405, 413, 500, 503]
)
def test_http_errors(app, client, code):
    """Проверка централизованных обработчиков ошибок."""

    app.add_url_rule(
        "/test-error",
        "test_error",
        lambda: abort(code)
    )

    response = client.get("/test-error")

    assert response.status_code == code
    assert "Что можно сделать?" in (
        response.get_data(as_text=True)
    )


def test_logout_method(client):
    """Запрет выхода через GET-запрос."""

    response = client.get("/logout")

    assert response.status_code == 405


def test_database_failure(app, client):
    """Имитация сбоя загрузки пользователя."""

    with patch.object(
        app.login_manager,
        "_load_user",
        side_effect=SQLAlchemyError(
            "Simulated database failure"
        )
    ) as loader:

        response = client.get("/")

        assert response.status_code == 500

        html = response.get_data(as_text=True)

        assert "Внутренняя ошибка сервера" in html
        assert "Simulated database failure" not in html
        assert loader.call_count == 1

    assert client.get("/login").status_code == 200
