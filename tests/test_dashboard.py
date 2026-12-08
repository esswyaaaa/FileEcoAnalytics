from datetime import datetime, timedelta, timezone

import pytest

from app.extensions import db

from app.models import (
    User,
    DataSource,
    FileObject,
)

from app.services.dashboard import (
    get_dashboard,
    get_dashboard_sources,
    format_bytes,
    format_integer,
    percentage,
)


@pytest.fixture
def dashboard_data(app, owner_id, another_owner_id):

    with app.app_context():

        first = DataSource(
            name="Dashboard source A",
            relative_path="dashboard_test_a",
            owner_id=owner_id,
            is_active=True,
        )

        second = DataSource(
            name="Dashboard source B",
            relative_path="dashboard_test_b",
            owner_id=another_owner_id,
            is_active=True,
        )

        inactive = DataSource(
            name="Inactive source",
            relative_path="dashboard_test_inactive",
            owner_id=owner_id,
            is_active=False,
        )

        db.session.add_all([
            first,
            second,
            inactive,
        ])

        db.session.flush()

        now = datetime.now(timezone.utc)

        def create_file(
            source,
            name,
            size,
            checksum,
            age=0,
            present=True,
            origin="automatic",
        ):

            return FileObject(
                source_id=source.id,
                name=name,
                relative_path=name,
                object_type="file",
                extension=".txt",
                size_bytes=size,
                checksum=checksum,
                created_at=now,
                modified_at=now,
                accessed_at=now - timedelta(days=age),
                scanned_at=now,
                is_present=present,
                origin=origin,
            )

        db.session.add_all([

            create_file(
                first,
                "first.txt",
                1024,
                "a" * 64,
            ),

            create_file(
                first,
                "duplicate.txt",
                1024,
                "a" * 64,
                age=120,
            ),

            create_file(
                second,
                "second.txt",
                2048,
                "b" * 64,
            ),

            create_file(
                first,
                "missing.txt",
                4096,
                "c" * 64,
                present=False,
            ),

            create_file(
                first,
                "manual.txt",
                8192,
                "d" * 64,
                origin="manual",
            ),

            create_file(
                inactive,
                "inactive.txt",
                16384,
                "e" * 64,
            ),

        ])

        db.session.commit()

        return {
            "first": first.id,
            "second": second.id,
            "inactive": inactive.id,
        }


@pytest.mark.parametrize(
    "value, expected",
    [
        (0, "0 Б"),
        (1, "1 Б"),
        (1023, "1023 Б"),
        (1024, "1,00 КиБ"),
        (1048576, "1,00 МиБ"),
        (1073741824, "1,00 ГиБ"),
    ],
)
def test_format_bytes(value, expected):

    assert format_bytes(value) == expected


def test_format_integer():

    assert format_integer(1000000) == "1 000 000"


@pytest.mark.parametrize(
    "value, total, expected",
    [
        (0, 0, 0.0),
        (1, 4, 25.0),
        (2, 4, 50.0),
        (4, 4, 100.0),
    ],
)
def test_percentage(value, total, expected):

    assert percentage(value, total) == expected


def test_admin_all_sources(
    app,
    admin_id,
    dashboard_data,
):

    with app.app_context():

        user = db.session.get(User, admin_id)

        result = get_dashboard(user)

        assert result["inventory"]["sources"] == 2

        assert result["inventory"]["files"] == 3

        assert result["inventory"]["total_bytes"] == 4096


def test_selected_source(
    app,
    admin_id,
    dashboard_data,
):

    with app.app_context():

        user = db.session.get(User, admin_id)

        result = get_dashboard(
            user,
            dashboard_data["first"],
        )

        assert result["inventory"]["sources"] == 1

        assert result["inventory"]["files"] == 2

        assert result["inventory"]["total_bytes"] == 2048

        assert result["selected_source_id"] == (
            dashboard_data["first"]
        )

        assert len(result["sources"]) == 2


def test_second_source(
    app,
    admin_id,
    dashboard_data,
):

    with app.app_context():

        user = db.session.get(User, admin_id)

        result = get_dashboard(
            user,
            dashboard_data["second"],
        )

        assert result["inventory"]["files"] == 1

        assert result["inventory"]["total_bytes"] == 2048

        assert result["redundancy"]["duplicate_groups"] == 0

        assert result["redundancy"]["dark_files"] == 0


def test_owner_scope(
    app,
    owner_id,
    dashboard_data,
):

    with app.app_context():

        user = db.session.get(User, owner_id)

        result = get_dashboard(user)

        assert result["inventory"]["sources"] == 1

        assert result["inventory"]["files"] == 2

        assert result["ecology"] is None

        assert result["backups"] is None

        assert result["activity"] is None


def test_owner_cannot_select_other_source(
    app,
    owner_id,
    dashboard_data,
):

    with app.app_context():

        user = db.session.get(User, owner_id)

        with pytest.raises(PermissionError):

            get_dashboard(
                user,
                dashboard_data["second"],
            )


def test_inactive_source_rejected(
    app,
    admin_id,
    dashboard_data,
):

    with app.app_context():

        user = db.session.get(User, admin_id)

        with pytest.raises(PermissionError):

            get_dashboard(
                user,
                dashboard_data["inactive"],
            )


def test_missing_source_rejected(
    app,
    admin_id,
):

    with app.app_context():

        user = db.session.get(User, admin_id)

        with pytest.raises(PermissionError):

            get_dashboard(user, 999999)


def test_source_choices(
    app,
    owner_id,
    dashboard_data,
):

    with app.app_context():

        user = db.session.get(User, owner_id)

        sources = get_dashboard_sources(user)

        assert len(sources) == 1

        assert sources[0]["id"] == (
            dashboard_data["first"]
        )


def test_duplicate_statistics(
    app,
    admin_id,
    dashboard_data,
):

    with app.app_context():

        user = db.session.get(User, admin_id)

        result = get_dashboard(
            user,
            dashboard_data["first"],
        )

        red = result["redundancy"]

        assert red["duplicate_groups"] == 1

        assert red["duplicate_files"] == 1

        assert red["redundant_bytes"] == 1024

        assert red["redundant_percent"] == 50.0


def test_dark_data_statistics(
    app,
    admin_id,
    dashboard_data,
):

    with app.app_context():

        user = db.session.get(User, admin_id)

        result = get_dashboard(
            user,
            dashboard_data["first"],
        )

        red = result["redundancy"]

        assert red["dark_files"] == 1

        assert red["dark_bytes"] == 1024

        assert red["dark_percent"] == 50.0


def test_extension_distribution(
    app,
    admin_id,
    dashboard_data,
):

    with app.app_context():

        user = db.session.get(User, admin_id)

        result = get_dashboard(
            user,
            dashboard_data["first"],
        )

        extensions = result["extensions"]

        assert len(extensions) == 1

        assert extensions[0]["label"] == "TXT"

        assert extensions[0]["count"] == 2

        assert extensions[0]["bytes"] == 2048


def test_size_distribution(
    app,
    admin_id,
    dashboard_data,
):

    with app.app_context():

        user = db.session.get(User, admin_id)

        result = get_dashboard(user)

        sizes = result["sizes"]

        assert len(sizes) == 6

        assert sizes[0]["count"] == 0

        assert sizes[1]["count"] == 3

        assert sum(
            item["count"]
            for item in sizes
        ) == 3


def test_empty_dashboard(
    app,
    admin_id,
):

    with app.app_context():

        user = db.session.get(User, admin_id)

        result = get_dashboard(user)

        assert result["inventory"]["files"] == 0

        assert result["inventory"]["total_bytes"] == 0

        assert result["redundancy"]["dark_percent"] == 0

        assert result["extensions"] == []


@pytest.mark.parametrize(
    "role_fixture",
    [
        "admin_id",
        "auditor_id",
        "steward_id",
    ],
)
def test_global_source_visibility(
    app,
    request,
    role_fixture,
    dashboard_data,
):

    user_id = request.getfixturevalue(
        role_fixture
    )

    with app.app_context():

        user = db.session.get(User, user_id)

        result = get_dashboard(user)

        assert result["inventory"]["sources"] == 2

        assert result["inventory"]["files"] == 3

        if role_fixture == "steward_id":

            assert result["ecology"] is None

            assert result["backups"] is None

            assert result["activity"] is None

        else:

            assert result["ecology"] is not None

            assert result["backups"] is not None

            assert result["activity"] is not None


def test_dashboard_requires_login(client):

    response = client.get("/")

    assert response.status_code == 302


def test_dashboard_page(
    client,
    login_as,
    admin_id,
    dashboard_data,
):

    login_as(admin_id)

    response = client.get("/")

    assert response.status_code == 200

    assert "dashboard-source" in (
        response.get_data(as_text=True)
    )


def test_dashboard_selected_source_page(
    client,
    login_as,
    admin_id,
    dashboard_data,
):

    login_as(admin_id)

    response = client.get(
        "/",
        query_string={
            "source_id": dashboard_data["first"],
        },
    )

    assert response.status_code == 200

    assert "Dashboard source A" in (
        response.get_data(as_text=True)
    )


def test_dashboard_forbidden_source(
    client,
    login_as,
    owner_id,
    dashboard_data,
):

    login_as(owner_id)

    response = client.get(
        "/",
        query_string={
            "source_id": dashboard_data["second"],
        },
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    "source_id",
    [
        "abc",
        "-1",
        "0",
        "1.5",
        "1 OR 1=1",
        "999999999999999999999999999",
    ],
)
def test_invalid_source_parameter(
    client,
    login_as,
    admin_id,
    source_id,
):

    login_as(admin_id)

    response = client.get(
        "/",
        query_string={
            "source_id": source_id,
        },
    )

    assert response.status_code == 400