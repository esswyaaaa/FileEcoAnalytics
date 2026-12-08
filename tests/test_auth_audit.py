
from sqlalchemy import select

from app.extensions import db
from app.models import User, AuditLog


PASSWORD = "AuditTestPassword2026!"


def get_events(app, action):

    with app.app_context():

        events = db.session.scalars(
            select(AuditLog)
            .where(AuditLog.action == action)
            .order_by(AuditLog.id)
        ).all()

        return [
            {
                "user_id": event.user_id,
                "entity_type": event.entity_type,
                "entity_id": event.entity_id,
                "details": event.details,
                "status": event.status,
            }
            for event in events
        ]


def register_user(client):

    return client.post(
        "/register",
        data={
            "username": "audit_test_user",
            "email": "audit_test@example.com",
            "full_name": "Проверка аудита",
            "password": PASSWORD,
            "confirm_password": PASSWORD,
        }
    )


def login_user(client, password=PASSWORD):

    return client.post(
        "/login",
        data={
            "username": "audit_test_user",
            "password": password,
        }
    )


def test_registration_creates_audit_event(app, client):

    response = register_user(client)

    assert response.status_code == 302

    events = get_events(app, "auth_register")

    assert len(events) == 1
    assert events[0]["status"] == "success"
    assert events[0]["entity_type"] == "user"

    with app.app_context():

        user = db.session.scalar(
            select(User).where(
                User.username == "audit_test_user"
            )
        )

        assert user is not None
        assert user.has_role("owner")
        assert events[0]["user_id"] == user.id
        assert events[0]["entity_id"] == user.id


def test_successful_login_creates_audit_event(app, client):

    register_user(client)

    response = login_user(client)

    assert response.status_code == 302

    events = get_events(app, "auth_login")

    assert len(events) == 1
    assert events[0]["status"] == "success"
    assert events[0]["user_id"] is not None

    with client.session_transaction() as session:

        assert "_user_id" in session


def test_wrong_password_creates_failed_event(app, client):

    register_user(client)

    response = login_user(
        client,
        password="IncorrectPassword2026!"
    )

    assert response.status_code == 200

    events = get_events(app, "auth_login_failed")

    assert len(events) == 1
    assert events[0]["status"] == "failed"
    assert events[0]["user_id"] is None

    assert get_events(app, "auth_login") == []

    with client.session_transaction() as session:

        assert "_user_id" not in session


def test_unknown_user_creates_failed_event(app, client):

    response = client.post(
        "/login",
        data={
            "username": "unknown_audit_user",
            "password": PASSWORD,
        }
    )

    assert response.status_code == 200

    events = get_events(app, "auth_login_failed")

    assert len(events) == 1
    assert events[0]["user_id"] is None
    assert events[0]["status"] == "failed"


def test_blocked_user_creates_failed_event(app, client):

    register_user(client)

    with app.app_context():

        user = db.session.scalar(
            select(User).where(
                User.username == "audit_test_user"
            )
        )

        user.is_active = False

        db.session.commit()

    response = login_user(client)

    assert response.status_code == 200

    events = get_events(app, "auth_login_failed")

    assert len(events) == 1
    assert events[0]["status"] == "failed"
    assert get_events(app, "auth_login") == []

    with client.session_transaction() as session:

        assert "_user_id" not in session


def test_logout_creates_audit_event(app, client):

    register_user(client)
    login_user(client)

    response = client.post("/logout")

    assert response.status_code == 302

    events = get_events(app, "auth_logout")

    assert len(events) == 1
    assert events[0]["status"] == "success"
    assert events[0]["user_id"] is not None

    with client.session_transaction() as session:

        assert "_user_id" not in session


def test_logout_get_is_not_allowed(app, client):

    register_user(client)
    login_user(client)

    response = client.get("/logout")

    assert response.status_code == 405

    assert get_events(app, "auth_logout") == []


def test_anonymous_logout_creates_no_event(app, client):

    response = client.post("/logout")

    assert response.status_code == 302

    assert get_events(app, "auth_logout") == []


def test_duplicate_registration_creates_no_extra_event(
    app,
    client
):

    register_user(client)
    register_user(client)

    events = get_events(app, "auth_register")

    assert len(events) == 1


def test_audit_does_not_store_passwords(app, client):

    register_user(client)

    wrong_password = "SecretWrongPassword2026!"

    login_user(
        client,
        password=wrong_password
    )

    login_user(client)

    client.post("/logout")

    with app.app_context():

        user = db.session.scalar(
            select(User).where(
                User.username == "audit_test_user"
            )
        )

        events = db.session.scalars(
            select(AuditLog)
        ).all()

        assert len(events) >= 4

        for event in events:

            details = event.details or ""

            assert PASSWORD not in details
            assert wrong_password not in details
            assert user.password_hash not in details
