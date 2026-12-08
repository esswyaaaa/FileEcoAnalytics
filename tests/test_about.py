import pytest

from app.services.about import (
    get_about_information,
)


def test_about_project_name():

    result = get_about_information()

    assert result["project"]["name"] == (
        "FileEco Analytics"
    )


def test_about_project_title():

    result = get_about_information()

    assert (
        "количества объектов файловой системы"
        in result["project"]["title"]
    )


def test_about_author_name():

    result = get_about_information()

    assert result["author"]["full_name"] == (
        "Игнатова Светлана Игоревна"
    )


def test_about_author_group():

    result = get_about_information()

    assert result["author"]["group"] == "ИД24-1у"


def test_about_education_information():

    result = get_about_information()

    author = result["author"]

    assert author["university"]

    assert author["faculty"]

    assert author["direction"] == (
        "Прикладная информатика"
    )

    assert author["profile"] == "Инженерия данных"


def test_about_experience():

    result = get_about_information()

    assert result["author"]["experience"]


def test_about_email_configuration(monkeypatch):

    monkeypatch.setenv(
        "PROJECT_AUTHOR_EMAIL",
        "student@example.com",
    )

    result = get_about_information()

    assert result["author"]["email"] == (
        "student@example.com"
    )


def test_about_missing_email(monkeypatch):

    monkeypatch.delenv(
        "PROJECT_AUTHOR_EMAIL",
        raising=False,
    )

    result = get_about_information()

    assert result["author"]["email"] == ""


def test_about_start_date(monkeypatch):

    monkeypatch.setenv(
        "PROJECT_STARTED_AT",
        "01.12.2026",
    )

    result = get_about_information()

    assert result["project"]["started_at"] == (
        "01.12.2026"
    )


def test_about_completion_date(monkeypatch):

    monkeypatch.setenv(
        "PROJECT_COMPLETED_AT",
        "15.12.2026",
    )

    result = get_about_information()

    assert result["project"]["completed_at"] == (
        "15.12.2026"
    )


def test_about_project_completed(monkeypatch):

    monkeypatch.delenv(
        "PROJECT_COMPLETED_AT",
        raising=False,
    )

    result = get_about_information()

    assert result["project"]["completed_at"] == (
        "14.12.2026"
    )

    assert result["project"]["status"] == (
        "Разработка завершена"
    )

def test_about_technologies():

    result = get_about_information()

    names = {
        item["name"]
        for item in result["technologies"]
    }

    assert {
        "Python",
        "Flask",
        "SQLite",
        "MongoDB",
        "SQLAlchemy",
        "JavaScript",
        "Pytest",
    }.issubset(names)


def test_about_features():

    result = get_about_information()

    assert len(result["features"]) == 8

    for feature in result["features"]:

        assert feature["title"]

        assert feature["description"]

        assert feature["icon"]


def test_about_repository():

    result = get_about_information()

    assert result["project"]["repository"] == (
        "https://github.com/"
        "esswyaaaa/FileEcoAnalytics"
    )


def test_about_requires_login(client):

    response = client.get(
        "/about",
        follow_redirects=False,
    )

    assert response.status_code == 302

    assert "login" in response.headers["Location"]


@pytest.mark.parametrize(
    "role_fixture",
    [
        "owner_id",
        "steward_id",
        "admin_id",
        "auditor_id",
    ],
)
def test_about_available_for_all_roles(
    request,
    client,
    login_as,
    role_fixture,
):

    user_id = request.getfixturevalue(
        role_fixture
    )

    login_as(user_id)

    response = client.get("/about")

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "Об авторе" in html

    assert "FileEco Analytics" in html

    assert "Игнатова Светлана Игоревна" in html

    assert "ИД24-1у" in html

    assert "Использованные технологии" in html

    assert "Функциональные возможности" in html


def test_about_email_display(
    client,
    login_as,
    admin_id,
    monkeypatch,
):

    monkeypatch.setenv(
        "PROJECT_AUTHOR_EMAIL",
        "student@example.com",
    )

    login_as(admin_id)

    response = client.get("/about")

    assert response.status_code == 200

    assert (
        "mailto:student@example.com"
        in response.get_data(as_text=True)
    )


def test_about_escapes_configuration(
    client,
    login_as,
    admin_id,
    monkeypatch,
):

    monkeypatch.setenv(
        "PROJECT_STARTED_AT",
        "<script>alert(1)</script>",
    )

    login_as(admin_id)

    response = client.get("/about")

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "<script>alert(1)</script>" not in html

    assert "&lt;script&gt;" in html


def test_about_stylesheet(client):

    response = client.get(
        "/static/css/about.css"
    )

    assert response.status_code == 200

    assert ".about-page" in response.get_data(
        as_text=True
    )


def test_about_repository_link(
    client,
    login_as,
    admin_id,
):

    login_as(admin_id)

    response = client.get("/about")

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert 'rel="noopener noreferrer"' in html

    assert (
        "github.com/esswyaaaa/FileEcoAnalytics"
        in html
    )