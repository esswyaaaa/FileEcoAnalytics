from decimal import Decimal

import pytest

from app.extensions import db

from app.models import (
    EcologyProfile,
    EcologyReport,
    AuditLog,
)

from app.services.ecology.service import (
    EcologyPermissionError,
    EcologyNotFoundError,
    EcologyValidationError,
    create_profile,
    update_profile,
    toggle_profile,
    get_profile,
    get_profiles,
    get_report,
    get_ecology_overview,
    collect_storage_data,
)


PROFILE_DATA = {
    "name": "Test ecology profile",

    "description": "Integration test",

    "storage_rate": Decimal("3"),

    "energy_rate": Decimal("0.02"),

    "storage_source": "Conditional test value",

    "energy_source": "Conditional test value",

    "months": 12,
}


@pytest.fixture
def profile_id(app, admin_id):

    with app.app_context():

        profile = create_profile(
            user_id=admin_id,
            **PROFILE_DATA,
        )

        return profile.id


class TestProfileService:

    def test_create_profile(
        self,
        app,
        admin_id,
    ):

        with app.app_context():

            profile = create_profile(
                user_id=admin_id,
                **PROFILE_DATA,
            )

            assert profile.id is not None

            assert profile.name == (
                PROFILE_DATA["name"]
            )

            assert profile.is_active is True

    def test_create_audit(
        self,
        app,
        admin_id,
        profile_id,
    ):

        with app.app_context():

            audit = AuditLog.query.filter_by(
                action="ecology_profile_create",
                entity_id=profile_id,
                user_id=admin_id,
            ).first()

            assert audit is not None
            assert audit.status == "success"

    def test_update_profile(
        self,
        app,
        admin_id,
        profile_id,
    ):

        with app.app_context():

            data = {
                **PROFILE_DATA,
                "name": "Updated profile",
                "storage_rate": Decimal("5"),
            }

            profile = update_profile(
                profile_id=profile_id,
                user_id=admin_id,
                **data,
            )

            assert profile.name == "Updated profile"
            assert profile.storage_rate == 5

    def test_toggle_profile(
        self,
        app,
        admin_id,
        profile_id,
    ):

        with app.app_context():

            profile = toggle_profile(
                profile_id,
                admin_id,
            )

            assert profile.is_active is False

            profile = toggle_profile(
                profile_id,
                admin_id,
            )

            assert profile.is_active is True

    def test_active_profiles(
        self,
        app,
        admin_id,
        profile_id,
    ):

        with app.app_context():

            toggle_profile(
                profile_id,
                admin_id,
            )

            profiles = get_profiles(
                admin_id,
                active_only=True,
            )

            assert profile_id not in [
                profile.id
                for profile in profiles
            ]

    def test_missing_profile(
        self,
        app,
        admin_id,
    ):

        with app.app_context():

            with pytest.raises(
                EcologyNotFoundError
            ):

                get_profile(
                    999999,
                    admin_id,
                )

    @pytest.mark.parametrize(
        "field,value",
        [
            ("name", ""),
            ("name", " " * 10),
            ("name", "x" * 151),
            ("storage_source", ""),
            ("energy_source", ""),
            ("description", "x" * 2001),
            (
                "storage_rate",
                Decimal("0.0000000000001"),
            ),
        ],
    )
    def test_invalid_profile(
        self,
        app,
        admin_id,
        field,
        value,
    ):

        with app.app_context():

            data = {
                **PROFILE_DATA,
                field: value,
            }

            with pytest.raises(
                EcologyValidationError
            ):

                create_profile(
                    user_id=admin_id,
                    **data,
                )


class TestPermissions:

    def test_auditor_can_read(
        self,
        app,
        auditor_id,
        profile_id,
    ):

        with app.app_context():

            profile = get_profile(
                profile_id,
                auditor_id,
            )

            assert profile.id == profile_id

    @pytest.mark.parametrize(
        "fixture_name",
        [
            "auditor_id",
            "owner_id",
            "steward_id",
            "inactive_user_id",
        ],
    )
    def test_cannot_create_profile(
        self,
        app,
        request,
        fixture_name,
    ):

        user_id = request.getfixturevalue(
            fixture_name
        )

        with app.app_context():

            with pytest.raises(
                EcologyPermissionError
            ):

                create_profile(
                    user_id=user_id,
                    **PROFILE_DATA,
                )

    def test_auditor_cannot_toggle(
        self,
        app,
        auditor_id,
        profile_id,
    ):

        with app.app_context():

            with pytest.raises(
                EcologyPermissionError
            ):

                toggle_profile(
                    profile_id,
                    auditor_id,
                )

    def test_auditor_cannot_update(
        self,
        app,
        auditor_id,
        profile_id,
    ):

        with app.app_context():

            with pytest.raises(
                EcologyPermissionError
            ):

                update_profile(
                    profile_id=profile_id,
                    user_id=auditor_id,
                    **PROFILE_DATA,
                )

    def test_owner_cannot_read(
        self,
        app,
        owner_id,
        profile_id,
    ):

        with app.app_context():

            with pytest.raises(
                EcologyPermissionError
            ):

                get_profile(
                    profile_id,
                    owner_id,
                )

    def test_auditor_cannot_run_analysis(
        self,
        app,
        auditor_id,
    ):

        with app.app_context():

            with pytest.raises(
                EcologyPermissionError
            ):

                collect_storage_data(
                    source_id=1,
                    user_id=auditor_id,
                )


class TestOverview:

    def test_empty_overview(
        self,
        app,
        admin_id,
    ):

        with app.app_context():

            result = get_ecology_overview(
                admin_id
            )

            assert result["total_profiles"] == 0
            assert result["total_reports"] == 0

    def test_overview_with_profile(
        self,
        app,
        admin_id,
        profile_id,
    ):

        with app.app_context():

            result = get_ecology_overview(
                admin_id
            )

            assert result["total_profiles"] == 1
            assert result["active_profiles"] == 1

    def test_missing_report(
        self,
        app,
        admin_id,
    ):

        with app.app_context():

            with pytest.raises(
                EcologyNotFoundError
            ):

                get_report(
                    999999,
                    admin_id,
                )


class TestEcologyRoutes:

    def test_guest_redirect(
        self,
        client,
    ):

        response = client.get(
            "/ecology/"
        )

        assert response.status_code == 302

    def test_admin_overview(
        self,
        client,
        admin_id,
        login_as,
    ):

        login_as(admin_id)

        response = client.get(
            "/ecology/"
        )

        assert response.status_code == 200

    def test_admin_profiles(
        self,
        client,
        admin_id,
        login_as,
    ):

        login_as(admin_id)

        response = client.get(
            "/ecology/profiles"
        )

        assert response.status_code == 200

    def test_admin_calculate(
        self,
        client,
        admin_id,
        login_as,
    ):

        login_as(admin_id)

        response = client.get(
            "/ecology/calculate"
        )

        assert response.status_code == 200

    def test_admin_history(
        self,
        client,
        admin_id,
        login_as,
    ):

        login_as(admin_id)

        response = client.get(
            "/ecology/history"
        )

        assert response.status_code == 200

    def test_admin_profile_form(
        self,
        client,
        admin_id,
        login_as,
    ):

        login_as(admin_id)

        response = client.get(
            "/ecology/profiles/create"
        )

        assert response.status_code == 200

    def test_auditor_overview(
        self,
        client,
        auditor_id,
        login_as,
    ):

        login_as(auditor_id)

        response = client.get(
            "/ecology/"
        )

        assert response.status_code == 200

    def test_auditor_create_forbidden(
        self,
        client,
        auditor_id,
        login_as,
    ):

        login_as(auditor_id)

        response = client.get(
            "/ecology/profiles/create"
        )

        assert response.status_code == 403

    def test_auditor_calculate_forbidden(
        self,
        client,
        auditor_id,
        login_as,
    ):

        login_as(auditor_id)

        response = client.get(
            "/ecology/calculate"
        )

        assert response.status_code == 403

    def test_owner_forbidden(
        self,
        client,
        owner_id,
        login_as,
    ):

        login_as(owner_id)

        response = client.get(
            "/ecology/"
        )

        assert response.status_code == 403

    def test_steward_forbidden(
        self,
        client,
        steward_id,
        login_as,
    ):

        login_as(steward_id)

        response = client.get(
            "/ecology/"
        )

        assert response.status_code == 403

    def test_missing_report(
        self,
        client,
        admin_id,
        login_as,
    ):

        login_as(admin_id)

        response = client.get(
            "/ecology/reports/999999"
        )

        assert response.status_code == 404