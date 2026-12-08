
"""Тестирование механизмов безопасности FileEco Analytics."""

from app.services.login_security import LoginRateLimiter


# ==================================================
# Защитные HTTP-заголовки
# ==================================================


def test_security_content_type_header(client):

    response = client.get("/login")

    assert response.headers[
        "X-Content-Type-Options"
    ] == "nosniff"


def test_security_frame_header(client):

    response = client.get("/login")

    assert response.headers[
        "X-Frame-Options"
    ] == "DENY"


def test_security_referrer_header(client):

    response = client.get("/login")

    assert response.headers[
        "Referrer-Policy"
    ] == "strict-origin-when-cross-origin"


def test_security_permissions_header(client):

    response = client.get("/login")

    assert response.headers[
        "Permissions-Policy"
    ] == "camera=(), microphone=(), geolocation=()"


def test_security_headers_on_error(client):

    response = client.get("/nonexistent-security-page")

    assert response.status_code == 404

    assert response.headers[
        "X-Content-Type-Options"
    ] == "nosniff"

    assert response.headers[
        "X-Frame-Options"
    ] == "DENY"


# ==================================================
# Безопасность пользовательских cookies
# ==================================================


def test_session_cookie_configuration(app):

    assert app.config["SESSION_COOKIE_HTTPONLY"] is True

    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"

    assert app.config["SESSION_COOKIE_NAME"] == (
        "fileeco_session"
    )


def test_remember_cookie_configuration(app):

    assert app.config["REMEMBER_COOKIE_HTTPONLY"] is True

    assert app.config["REMEMBER_COOKIE_SAMESITE"] == "Lax"

    assert app.config["REMEMBER_COOKIE_SECURE"] == (
        app.config["SESSION_COOKIE_SECURE"]
    )


def test_session_cookie_attributes(app, client):

    app.config["SESSION_COOKIE_SECURE"] = False

    with client.session_transaction() as session:

        session["security_test"] = True

    cookie = client.get_cookie(
        "fileeco_session"
    )

    assert cookie is not None
    assert cookie.http_only is True
    assert cookie.same_site == "Lax"
    assert cookie.secure is False


def test_secure_session_cookie(app, client):

    app.config["SESSION_COOKIE_SECURE"] = True

    with client.session_transaction() as session:

        session["security_test"] = True

    cookie = client.get_cookie(
        "fileeco_session"
    )

    assert cookie is not None
    assert cookie.secure is True


# ==================================================
# Ограничение попыток авторизации
# ==================================================


def test_login_rate_limit_configuration(app):

    assert app.config["LOGIN_RATE_LIMIT_ENABLED"] is True

    assert app.config[
        "LOGIN_MAX_FAILED_ATTEMPTS"
    ] == 5

    assert app.config[
        "LOGIN_MAX_IP_ATTEMPTS"
    ] == 30

    assert app.config[
        "LOGIN_RATE_LIMIT_WINDOW"
    ] == 900


def test_login_rate_limit_blocks_attempts(app, client):

    app.config["LOGIN_MAX_FAILED_ATTEMPTS"] = 3

    for _ in range(3):

        response = client.post(
            "/login",
            data={
                "username": "existing_user",
                "password": "IncorrectPassword123!",
            },
        )

        assert response.status_code == 200

    response = client.post(
        "/login",
        data={
            "username": "existing_user",
            "password": "IncorrectPassword123!",
        },
    )

    assert response.status_code == 429

    assert int(
        response.headers["Retry-After"]
    ) > 0

    with client.session_transaction() as session:

        assert "_user_id" not in session


def test_login_rate_limit_unknown_user(app, client):

    app.config["LOGIN_MAX_FAILED_ATTEMPTS"] = 2

    for _ in range(2):

        response = client.post(
            "/login",
            data={
                "username": "unknown_security_user",
                "password": "IncorrectPassword123!",
            },
        )

        assert response.status_code == 200

    response = client.post(
        "/login",
        data={
            "username": "unknown_security_user",
            "password": "IncorrectPassword123!",
        },
    )

    assert response.status_code == 429


def test_login_rate_limit_by_ip(app, client):

    app.config["LOGIN_MAX_IP_ATTEMPTS"] = 3

    for index in range(3):

        response = client.post(
            "/login",
            data={
                "username": f"unknown_user_{index}",
                "password": "IncorrectPassword123!",
            },
        )

        assert response.status_code == 200

    response = client.post(
        "/login",
        data={
            "username": "another_unknown_user",
            "password": "IncorrectPassword123!",
        },
    )

    assert response.status_code == 429


def test_login_rate_limit_ip_isolation(app, client):

    app.config["LOGIN_MAX_FAILED_ATTEMPTS"] = 1

    data = {
        "username": "existing_user",
        "password": "IncorrectPassword123!",
    }

    first_response = client.post(
        "/login",
        data=data,
        environ_overrides={
            "REMOTE_ADDR": "192.0.2.10",
        },
    )

    assert first_response.status_code == 200

    blocked_response = client.post(
        "/login",
        data=data,
        environ_overrides={
            "REMOTE_ADDR": "192.0.2.10",
        },
    )

    assert blocked_response.status_code == 429

    another_response = client.post(
        "/login",
        data=data,
        environ_overrides={
            "REMOTE_ADDR": "192.0.2.20",
        },
    )

    assert another_response.status_code == 200


def test_login_rate_limit_can_be_disabled(app, client):

    app.config["LOGIN_RATE_LIMIT_ENABLED"] = False

    app.config["LOGIN_MAX_FAILED_ATTEMPTS"] = 1

    for _ in range(3):

        response = client.post(
            "/login",
            data={
                "username": "unknown_user",
                "password": "IncorrectPassword123!",
            },
        )

        assert response.status_code == 200


def test_login_rate_limit_expiration(monkeypatch):

    current_time = [1000.0]

    monkeypatch.setattr(
        "app.services.login_security.monotonic",
        lambda: current_time[0],
    )

    limiter = LoginRateLimiter()

    parameters = {
        "ip_address": "192.0.2.10",
        "username": "test_user",
        "account_limit": 1,
        "ip_limit": 30,
        "window": 900,
    }

    retry_after, attempt = (
        limiter.check_and_record(**parameters)
    )

    assert retry_after == 0
    assert attempt is not None

    retry_after, attempt = (
        limiter.check_and_record(**parameters)
    )

    assert retry_after == 900
    assert attempt is None

    current_time[0] += 901

    retry_after, attempt = (
        limiter.check_and_record(**parameters)
    )

    assert retry_after == 0
    assert attempt is not None


def test_login_rate_limit_success_reset():

    limiter = LoginRateLimiter()

    parameters = {
        "ip_address": "192.0.2.10",
        "username": "test_user",
        "account_limit": 2,
        "ip_limit": 30,
        "window": 900,
    }

    limiter.check_and_record(**parameters)

    retry_after, attempt = (
        limiter.check_and_record(**parameters)
    )

    assert retry_after == 0

    limiter.clear_success(
        ip_address="192.0.2.10",
        username="test_user",
        attempt=attempt,
    )

    retry_after, attempt = (
        limiter.check_and_record(**parameters)
    )

    assert retry_after == 0
    assert attempt is not None


# ==================================================
# Защита от CSRF
# ==================================================


def test_csrf_login_without_token(app, client):

    app.config["WTF_CSRF_ENABLED"] = True

    response = client.post(
        "/login",
        data={
            "username": "existing_user",
            "password": "IncorrectPassword123!",
        },
    )

    assert response.status_code == 400


def test_csrf_login_invalid_token(app, client):

    app.config["WTF_CSRF_ENABLED"] = True

    response = client.post(
        "/login",
        data={
            "username": "existing_user",
            "password": "IncorrectPassword123!",
            "csrf_token": "invalid-token",
        },
    )

    assert response.status_code == 400


def test_csrf_registration_without_token(app, client):

    app.config["WTF_CSRF_ENABLED"] = True

    response = client.post(
        "/register",
        data={},
    )

    assert response.status_code == 400


def test_csrf_logout_without_token(
    app,
    client,
    login_as,
    owner_id,
):

    login_as(owner_id)

    app.config["WTF_CSRF_ENABLED"] = True

    response = client.post("/logout")

    assert response.status_code == 400

    with client.session_transaction() as session:

        assert "_user_id" in session
