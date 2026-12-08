import json

from decimal import Decimal

import pytest

from app.services.ecology import (
    EcologyCalculationError,
    validate_decimal,
    validate_integer,
    validate_bytes,
    validate_months,
    validate_coefficients,
    bytes_to_gib,
    calculate_percentage,
    calculate_storage_metrics,
    calculate_data_distribution,
    calculate_file_distribution,
    calculate_ecology_report,
    calculate_optimization_scenario,
    serialize_report,
)


GIB = 1024 ** 3


# ============================================================
# Проверка входных параметров
# ============================================================


class TestValidation:

    @pytest.mark.parametrize(
        "value",
        [
            0,
            1,
            "2.5",
            Decimal("0.00001"),
        ],
    )
    def test_valid_decimal(self, value):

        assert validate_decimal(
            value,
            "Test",
        ) == Decimal(str(value))

    @pytest.mark.parametrize(
        "value",
        [
            -1,
            "-0.1",
            None,
            "",
            "abc",
            "NaN",
            "Infinity",
            "-Infinity",
            True,
            False,
            "1e100",
        ],
    )
    def test_invalid_decimal(self, value):

        with pytest.raises(EcologyCalculationError):
            validate_decimal(value, "Test")

    @pytest.mark.parametrize(
        "value",
        [0, 1, 100, "25", Decimal("12")],
    )
    def test_valid_integer(self, value):

        assert validate_integer(
            value,
            "Test",
        ) == int(value)

    @pytest.mark.parametrize(
        "value",
        [1.5, "2.5", True, None, -1],
    )
    def test_invalid_integer(self, value):

        with pytest.raises(EcologyCalculationError):
            validate_integer(value, "Test")

    @pytest.mark.parametrize(
        "value",
        [
            -1,
            1.5,
            "2.25",
            None,
            True,
            2 ** 63,
        ],
    )
    def test_invalid_bytes(self, value):

        with pytest.raises(EcologyCalculationError):
            validate_bytes(value)

    @pytest.mark.parametrize(
        "value",
        [
            0,
            1,
            GIB,
            2 ** 63 - 1,
        ],
    )
    def test_valid_bytes(self, value):

        assert validate_bytes(value) == value

    @pytest.mark.parametrize(
        "value",
        [
            0,
            -1,
            1.5,
            1201,
            None,
            True,
        ],
    )
    def test_invalid_months(self, value):

        with pytest.raises(EcologyCalculationError):
            validate_months(value)

    @pytest.mark.parametrize(
        "value",
        [1, 6, 12, 1200],
    )
    def test_valid_months(self, value):

        assert validate_months(value) == value

    def test_valid_coefficients(self):

        result = validate_coefficients(
            storage_rate="3",
            energy_rate="0.02",
            months=12,
        )

        assert result["storage_rate"] == Decimal("3")
        assert result["energy_rate"] == Decimal("0.02")
        assert result["months"] == 12

    @pytest.mark.parametrize(
        "storage_rate, energy_rate, months",
        [
            (-1, 1, 1),
            (1, -1, 1),
            (1, 1, 0),
            ("NaN", 1, 1),
            (1, "Infinity", 1),
            (1, 1, 1201),
        ],
    )
    def test_invalid_coefficients(
        self,
        storage_rate,
        energy_rate,
        months,
    ):

        with pytest.raises(EcologyCalculationError):

            validate_coefficients(
                storage_rate=storage_rate,
                energy_rate=energy_rate,
                months=months,
            )


# ============================================================
# Преобразование единиц измерения
# ============================================================


class TestConversions:

    @pytest.mark.parametrize(
        "size_bytes, expected",
        [
            (0, Decimal("0")),
            (GIB, Decimal("1")),
            (GIB // 2, Decimal("0.5")),
            (100 * GIB, Decimal("100")),
        ],
    )
    def test_bytes_to_gib(
        self,
        size_bytes,
        expected,
    ):

        assert bytes_to_gib(size_bytes) == expected

    @pytest.mark.parametrize(
        "part, total, expected",
        [
            (0, 0, 0),
            (0, 100, 0),
            (20, 100, 20),
            (25, 100, 25),
            (100, 100, 100),
        ],
    )
    def test_percentage(
        self,
        part,
        total,
        expected,
    ):

        assert calculate_percentage(
            part,
            total,
        ) == expected

    def test_percentage_exceeds_total(self):

        with pytest.raises(EcologyCalculationError):
            calculate_percentage(101, 100)

    def test_percentage_negative_part(self):

        with pytest.raises(EcologyCalculationError):
            calculate_percentage(-1, 100)

    def test_percentage_negative_total(self):

        with pytest.raises(EcologyCalculationError):
            calculate_percentage(0, -100)


# ============================================================
# Стоимость хранения и энергопотребление
# ============================================================


class TestStorageMetrics:

    def test_monthly_metrics(self):

        result = calculate_storage_metrics(
            size_bytes=100 * GIB,
            storage_rate="3",
            energy_rate="0.02",
            months=1,
        )

        assert result["size_gib"] == 100
        assert result["storage_cost"] == 300
        assert result["energy_kwh"] == 2

    def test_annual_metrics(self):

        result = calculate_storage_metrics(
            size_bytes=100 * GIB,
            storage_rate="3",
            energy_rate="0.02",
            months=12,
        )

        assert result["storage_cost"] == 3600
        assert result["energy_kwh"] == 24
        assert result["monthly_cost"] == 300
        assert result["monthly_energy_kwh"] == 2

    def test_empty_source(self):

        result = calculate_storage_metrics(
            size_bytes=0,
            storage_rate="3",
            energy_rate="0.02",
        )

        assert result["storage_cost"] == 0
        assert result["energy_kwh"] == 0

    def test_zero_coefficients(self):

        result = calculate_storage_metrics(
            size_bytes=100 * GIB,
            storage_rate=0,
            energy_rate=0,
        )

        assert result["storage_cost"] == 0
        assert result["energy_kwh"] == 0

    def test_fractional_volume(self):

        result = calculate_storage_metrics(
            size_bytes=GIB // 2,
            storage_rate="3",
            energy_rate="0.02",
        )

        assert result["storage_cost"] == Decimal("1.5")
        assert result["energy_kwh"] == Decimal("0.01")

    def test_small_file(self):

        result = calculate_storage_metrics(
            size_bytes=1,
            storage_rate="3",
            energy_rate="0.02",
        )

        assert result["storage_cost"] > 0
        assert result["energy_kwh"] > 0

    def test_large_volume(self):

        result = calculate_storage_metrics(
            size_bytes=1024 * GIB,
            storage_rate="3",
            energy_rate="0.02",
        )

        assert result["size_gib"] == 1024
        assert result["storage_cost"] == 3072
        assert result["energy_kwh"] == Decimal("20.48")

    @pytest.mark.parametrize(
        "storage_rate, energy_rate",
        [
            (-1, 1),
            (1, -1),
            ("NaN", 1),
            (1, "Infinity"),
        ],
    )
    def test_invalid_rates(
        self,
        storage_rate,
        energy_rate,
    ):

        with pytest.raises(EcologyCalculationError):

            calculate_storage_metrics(
                size_bytes=GIB,
                storage_rate=storage_rate,
                energy_rate=energy_rate,
            )


# ============================================================
# Распределение объёма данных
# ============================================================


class TestDistribution:

    def test_without_overlap(self):

        result = calculate_data_distribution(
            total_bytes=100,
            redundant_bytes=20,
            outdated_bytes=10,
        )

        assert result["optimization_bytes"] == 30
        assert result["remaining_bytes"] == 70
        assert result["optimization_percent"] == 30

    def test_with_overlap(self):

        result = calculate_data_distribution(
            total_bytes=100,
            redundant_bytes=20,
            outdated_bytes=15,
            overlap_bytes=5,
        )

        assert result["optimization_bytes"] == 30
        assert result["remaining_bytes"] == 70
        assert result["redundant_only_bytes"] == 15
        assert result["outdated_only_bytes"] == 10
        assert result["overlap_bytes"] == 5

    def test_full_overlap(self):

        result = calculate_data_distribution(
            total_bytes=100,
            redundant_bytes=30,
            outdated_bytes=30,
            overlap_bytes=30,
        )

        assert result["optimization_bytes"] == 30
        assert result["redundant_only_bytes"] == 0
        assert result["outdated_only_bytes"] == 0

    def test_empty_distribution(self):

        result = calculate_data_distribution(
            total_bytes=0,
            redundant_bytes=0,
            outdated_bytes=0,
        )

        assert result["optimization_bytes"] == 0
        assert result["optimization_percent"] == 0

    def test_all_data_is_candidate(self):

        result = calculate_data_distribution(
            total_bytes=100,
            redundant_bytes=100,
            outdated_bytes=0,
        )

        assert result["optimization_percent"] == 100
        assert result["remaining_bytes"] == 0

    def test_no_candidates(self):

        result = calculate_data_distribution(
            total_bytes=100,
            redundant_bytes=0,
            outdated_bytes=0,
        )

        assert result["optimization_bytes"] == 0
        assert result["remaining_bytes"] == 100
        assert result["remaining_percent"] == 100

    def test_distribution_balance(self):

        result = calculate_data_distribution(
            total_bytes=100,
            redundant_bytes=20,
            outdated_bytes=15,
            overlap_bytes=5,
        )

        total = (
            result["remaining_bytes"]
            + result["redundant_only_bytes"]
            + result["outdated_only_bytes"]
            + result["overlap_bytes"]
        )

        assert total == result["total_bytes"]

    @pytest.mark.parametrize(
        "total, redundant, outdated, overlap",
        [
            (100, 101, 0, 0),
            (100, 0, 101, 0),
            (100, 20, 10, 11),
            (100, 70, 50, 0),
            (100, -1, 10, 0),
            (100, 20, 10, -1),
            (0, 1, 0, 0),
        ],
    )
    def test_invalid_distribution(
        self,
        total,
        redundant,
        outdated,
        overlap,
    ):

        with pytest.raises(EcologyCalculationError):

            calculate_data_distribution(
                total_bytes=total,
                redundant_bytes=redundant,
                outdated_bytes=outdated,
                overlap_bytes=overlap,
            )


# ============================================================
# Исключение двойного учёта файлов
# ============================================================


class TestFileDistribution:

    def test_unique_file_accounting(self):

        files = {
            1: 50,
            2: 20,
            3: 10,
            4: 20,
        }

        result = calculate_file_distribution(
            files=files,
            redundant_ids=[2, 3],
            outdated_ids=[3, 4],
        )

        assert result["total_files"] == 4
        assert result["total_bytes"] == 100
        assert result["redundant_files"] == 2
        assert result["outdated_files"] == 2
        assert result["overlap_files"] == 1
        assert result["overlap_bytes"] == 10
        assert result["optimization_files"] == 3
        assert result["optimization_bytes"] == 50
        assert result["remaining_bytes"] == 50

    def test_duplicate_identifiers(self):

        result = calculate_file_distribution(
            files={1: 100},
            redundant_ids=[1, 1, 1],
            outdated_ids=[],
        )

        assert result["optimization_files"] == 1
        assert result["optimization_bytes"] == 100

    def test_zero_byte_files(self):

        result = calculate_file_distribution(
            files={1: 0, 2: 100},
            redundant_ids=[1],
            outdated_ids=[],
        )

        assert result["optimization_files"] == 1
        assert result["optimization_bytes"] == 0

    def test_unknown_file_identifier(self):

        with pytest.raises(EcologyCalculationError):

            calculate_file_distribution(
                files={1: 100},
                redundant_ids=[2],
                outdated_ids=[],
            )

    def test_unknown_outdated_identifier(self):

        with pytest.raises(EcologyCalculationError):

            calculate_file_distribution(
                files={1: 100},
                redundant_ids=[],
                outdated_ids=[2],
            )

    def test_invalid_file_size(self):

        with pytest.raises(EcologyCalculationError):

            calculate_file_distribution(
                files={1: -100},
                redundant_ids=[],
                outdated_ids=[],
            )

    def test_empty_file_collection(self):

        result = calculate_file_distribution(
            files={},
            redundant_ids=[],
            outdated_ids=[],
        )

        assert result["total_files"] == 0
        assert result["total_bytes"] == 0

    def test_invalid_file_collection(self):

        with pytest.raises(EcologyCalculationError):

            calculate_file_distribution(
                files=[100, 200],
                redundant_ids=[],
                outdated_ids=[],
            )

    def test_invalid_identifiers(self):

        with pytest.raises(EcologyCalculationError):

            calculate_file_distribution(
                files={1: 100},
                redundant_ids=None,
                outdated_ids=[],
            )

    def test_file_count_balance(self):

        result = calculate_file_distribution(
            files={
                1: 100,
                2: 200,
                3: 300,
                4: 400,
            },
            redundant_ids=[1, 2],
            outdated_ids=[2, 3],
        )

        assert (
            result["remaining_files"]
            + result["optimization_files"]
        ) == result["total_files"]

        assert (
            result["redundant_only_files"]
            + result["outdated_only_files"]
            + result["overlap_files"]
        ) == result["optimization_files"]


# ============================================================
# Формирование экологических отчётов
# ============================================================


class TestEcologyReport:

    def test_complete_report(self):

        result = calculate_ecology_report(
            total_bytes=100 * GIB,
            redundant_bytes=20 * GIB,
            outdated_bytes=15 * GIB,
            overlap_bytes=5 * GIB,
            storage_rate=3,
            energy_rate="0.02",
            months=12,
        )

        metrics = result["metrics"]

        assert metrics["total"]["storage_cost"] == 3600
        assert metrics["total"]["energy_kwh"] == 24

        assert (
            metrics["optimization"]["storage_cost"]
        ) == 1080

        assert (
            metrics["optimization"]["energy_kwh"]
        ) == Decimal("7.2")

        assert (
            metrics["remaining"]["storage_cost"]
        ) == 2520

        assert (
            metrics["remaining"]["energy_kwh"]
        ) == Decimal("16.8")

    def test_exclusive_categories(self):

        result = calculate_ecology_report(
            total_bytes=100 * GIB,
            redundant_bytes=20 * GIB,
            outdated_bytes=15 * GIB,
            overlap_bytes=5 * GIB,
            storage_rate=3,
            energy_rate="0.02",
        )

        metrics = result["metrics"]

        categories = [
            "remaining",
            "redundant_only",
            "outdated_only",
            "overlap",
        ]

        total_cost = sum(
            metrics[category]["storage_cost"]
            for category in categories
        )

        total_energy = sum(
            metrics[category]["energy_kwh"]
            for category in categories
        )

        assert total_cost == metrics["total"]["storage_cost"]

        assert total_energy == metrics["total"]["energy_kwh"]

    def test_report_serialization(self):

        result = calculate_ecology_report(
            total_bytes=100 * GIB,
            redundant_bytes=20 * GIB,
            outdated_bytes=0,
            storage_rate=3,
            energy_rate="0.02",
        )

        serialized = serialize_report(result)

        encoded = json.dumps(serialized)
        decoded = json.loads(encoded)

        assert Decimal(
            decoded["metrics"]["total"]["storage_cost"]
        ) == 300

    def test_empty_report(self):

        result = calculate_ecology_report(
            total_bytes=0,
            redundant_bytes=0,
            outdated_bytes=0,
            storage_rate=3,
            energy_rate="0.02",
        )

        for metrics in result["metrics"].values():

            assert metrics["storage_cost"] == 0
            assert metrics["energy_kwh"] == 0

    def test_report_coefficients(self):

        result = calculate_ecology_report(
            total_bytes=100 * GIB,
            redundant_bytes=20 * GIB,
            outdated_bytes=0,
            storage_rate="2.5",
            energy_rate="0.01",
            months=6,
        )

        coefficients = result["coefficients"]

        assert coefficients["storage_rate"] == Decimal("2.5")

        assert coefficients["energy_rate"] == Decimal("0.01")

        assert coefficients["months"] == 6


# ============================================================
# Сценарии оптимизации
# ============================================================


class TestOptimizationScenario:

    def test_delete_only(self):

        result = calculate_optimization_scenario(
            total_bytes=100 * GIB,
            delete_bytes=20 * GIB,
            archive_bytes=0,
            archive_ratio="0.5",
            storage_rate=3,
            energy_rate="0.02",
        )

        assert result["saved_bytes"] == 20 * GIB
        assert result["remaining_bytes"] == 80 * GIB
        assert result["saved_storage_cost"] == 60

        assert result["saved_energy_kwh"] == Decimal("0.4")

    def test_archive_only(self):

        result = calculate_optimization_scenario(
            total_bytes=100 * GIB,
            delete_bytes=0,
            archive_bytes=20 * GIB,
            archive_ratio="0.5",
            storage_rate=3,
            energy_rate="0.02",
        )

        assert result["compressed_bytes"] == 10 * GIB
        assert result["saved_bytes"] == 10 * GIB
        assert result["remaining_bytes"] == 90 * GIB

    def test_combined_scenario(self):

        result = calculate_optimization_scenario(
            total_bytes=100 * GIB,
            delete_bytes=20 * GIB,
            archive_bytes=10 * GIB,
            archive_ratio="0.5",
            storage_rate=3,
            energy_rate="0.02",
            months=12,
        )

        assert result["saved_bytes"] == 25 * GIB
        assert result["remaining_bytes"] == 75 * GIB
        assert result["saved_percent"] == 25
        assert result["saved_storage_cost"] == 900
        assert result["saved_energy_kwh"] == 6

    def test_archive_without_compression(self):

        result = calculate_optimization_scenario(
            total_bytes=100,
            delete_bytes=0,
            archive_bytes=50,
            archive_ratio=1,
            storage_rate=3,
            energy_rate="0.02",
        )

        assert result["saved_bytes"] == 0
        assert result["remaining_bytes"] == 100

    def test_archive_rounding(self):

        result = calculate_optimization_scenario(
            total_bytes=10,
            delete_bytes=0,
            archive_bytes=3,
            archive_ratio="0.5",
            storage_rate=3,
            energy_rate="0.02",
        )

        assert result["compressed_bytes"] == 2
        assert result["saved_bytes"] == 1

    def test_empty_scenario(self):

        result = calculate_optimization_scenario(
            total_bytes=0,
            delete_bytes=0,
            archive_bytes=0,
            archive_ratio="0.5",
            storage_rate=3,
            energy_rate="0.02",
        )

        assert result["saved_bytes"] == 0
        assert result["remaining_bytes"] == 0
        assert result["saved_percent"] == 0

    def test_no_optimization(self):

        result = calculate_optimization_scenario(
            total_bytes=100 * GIB,
            delete_bytes=0,
            archive_bytes=0,
            archive_ratio="0.5",
            storage_rate=3,
            energy_rate="0.02",
        )

        assert result["saved_bytes"] == 0
        assert result["saved_storage_cost"] == 0
        assert result["saved_energy_kwh"] == 0

        assert result["before"] == result["after"]

    def test_full_deletion_scenario(self):

        result = calculate_optimization_scenario(
            total_bytes=100 * GIB,
            delete_bytes=100 * GIB,
            archive_bytes=0,
            archive_ratio="0.5",
            storage_rate=3,
            energy_rate="0.02",
        )

        assert result["remaining_bytes"] == 0
        assert result["saved_percent"] == 100
        assert result["saved_storage_cost"] == 300

    def test_scenario_balance(self):

        result = calculate_optimization_scenario(
            total_bytes=100 * GIB,
            delete_bytes=20 * GIB,
            archive_bytes=10 * GIB,
            archive_ratio="0.5",
            storage_rate=3,
            energy_rate="0.02",
        )

        assert (
            result["remaining_bytes"]
            + result["saved_bytes"]
        ) == result["total_bytes"]

        assert (
            result["after"]["storage_cost"]
            + result["savings"]["storage_cost"]
        ) == result["before"]["storage_cost"]

        assert (
            result["after"]["energy_kwh"]
            + result["savings"]["energy_kwh"]
        ) == result["before"]["energy_kwh"]

    @pytest.mark.parametrize(
        "ratio",
        [
            -1,
            0,
            1.1,
            "NaN",
            "Infinity",
        ],
    )
    def test_invalid_archive_ratio(
        self,
        ratio,
    ):

        with pytest.raises(EcologyCalculationError):

            calculate_optimization_scenario(
                total_bytes=100,
                delete_bytes=10,
                archive_bytes=10,
                archive_ratio=ratio,
                storage_rate=3,
                energy_rate="0.02",
            )

    def test_optimization_exceeds_total(self):

        with pytest.raises(EcologyCalculationError):

            calculate_optimization_scenario(
                total_bytes=100,
                delete_bytes=70,
                archive_bytes=50,
                archive_ratio="0.5",
                storage_rate=3,
                energy_rate="0.02",
            )


# ============================================================
# Сериализация результатов
# ============================================================


class TestSerialization:

    def test_nested_decimal_values(self):

        result = serialize_report({
            "rate": Decimal("0.000012345678"),

            "values": [
                Decimal("1.25"),
                Decimal("2.50"),
            ],

            "nested": {
                "energy": Decimal("0.01"),
            },
        })

        assert result["rate"] == "0.000012345678"

        assert result["values"] == [
            "1.25",
            "2.50",
        ]

        assert result["nested"]["energy"] == "0.01"

    def test_standard_values(self):

        value = {
            "id": 1,
            "active": True,
            "name": "Test",
            "description": None,
        }

        assert serialize_report(value) == value

    def test_tuple_serialization(self):

        value = (
            Decimal("1.25"),
            Decimal("2.5"),
        )

        assert serialize_report(value) == [
            "1.25",
            "2.5",
        ]

    def test_empty_dictionary(self):

        assert serialize_report({}) == {}

    def test_empty_list(self):

        assert serialize_report([]) == []

    def test_decimal_precision(self):

        value = Decimal("0.000000000123456789")

        result = serialize_report(value)

        assert Decimal(result) == value


# ============================================================
# Модели базы данных
# ============================================================


class TestEcologyModels:

    def test_profile_snapshot(self, app):

        from app.extensions import db
        from app.models import User

        from app.models.ecology_profile import (
            EcologyProfile,
        )

        with app.app_context():

            user = User.query.first()

            profile = EcologyProfile(
                name="Test profile",
                storage_rate=Decimal("3"),
                energy_rate=Decimal("0.02"),
                storage_source="Test coefficient",
                energy_source="Test coefficient",
                months=12,
                created_by_id=user.id,
            )

            db.session.add(profile)
            db.session.commit()

            snapshot = profile.to_snapshot()

            assert snapshot["name"] == "Test profile"

            assert Decimal(
                snapshot["storage_rate"]
            ) == Decimal("3")

            assert Decimal(
                snapshot["energy_rate"]
            ) == Decimal("0.02")

            assert snapshot["months"] == 12
            assert snapshot["currency"] == "RUB"
            assert profile.is_active is True

    def test_profile_status(self, app):

        from app.extensions import db
        from app.models import User

        from app.models.ecology_profile import (
            EcologyProfile,
        )

        with app.app_context():

            user = User.query.first()

            profile = EcologyProfile(
                name="Status profile",
                storage_rate=Decimal("3"),
                energy_rate=Decimal("0.02"),
                storage_source="Test source",
                energy_source="Test source",
                months=1,
                created_by_id=user.id,
            )

            db.session.add(profile)
            db.session.commit()

            assert profile.status_title == "Активный"

            profile.is_active = False

            db.session.commit()

            assert profile.status_title == "Неактивный"

    def test_report_history(self, app):

        from app.extensions import db
        from app.models import User

        from app.models.ecology_profile import (
            EcologyProfile,
        )

        from app.models.ecology_report import (
            EcologyReport,
        )

        with app.app_context():

            user = User.query.first()

            profile = EcologyProfile(
                name="History profile",
                storage_rate=Decimal("3"),
                energy_rate=Decimal("0.02"),
                storage_source="Test coefficient",
                energy_source="Test coefficient",
                months=1,
                created_by_id=user.id,
            )

            db.session.add(profile)
            db.session.commit()

            result = calculate_ecology_report(
                total_bytes=100 * GIB,
                redundant_bytes=20 * GIB,
                outdated_bytes=0,
                storage_rate=profile.storage_rate,
                energy_rate=profile.energy_rate,
            )

            report = EcologyReport(
                profile_id=profile.id,
                source_name="Test source",
                title="Test report",
                total_files=100,
                total_bytes=100 * GIB,
                optimization_bytes=20 * GIB,
                profile_snapshot=profile.to_snapshot(),
                result_data=serialize_report(result),
                created_by_id=user.id,
            )

            db.session.add(report)
            db.session.commit()

            report_id = report.id

            profile.storage_rate = Decimal("10")

            db.session.commit()

            saved_report = db.session.get(
                EcologyReport,
                report_id,
            )

            assert Decimal(
                saved_report.profile_snapshot["storage_rate"]
            ) == Decimal("3")

            assert Decimal(
                saved_report.result_data[
                    "metrics"
                ]["total"]["storage_cost"]
            ) == Decimal("300")

            assert saved_report.optimization_percent == 20

            assert saved_report.remaining_bytes == 80 * GIB

    def test_empty_report_properties(self, app):

        from app.models.ecology_report import (
            EcologyReport,
        )

        with app.app_context():

            report = EcologyReport(
                total_files=0,
                total_bytes=0,
                optimization_bytes=0,
            )

            assert report.optimization_percent == 0.0
            assert report.remaining_bytes == 0

    def test_profile_snapshot_sources(self, app):

        from app.extensions import db
        from app.models import User

        from app.models.ecology_profile import (
            EcologyProfile,
        )

        with app.app_context():

            user = User.query.first()

            profile = EcologyProfile(
                name="Sources profile",
                storage_rate=Decimal("3"),
                energy_rate=Decimal("0.02"),
                storage_source="Storage reference",
                energy_source="Energy reference",
                months=6,
                created_by_id=user.id,
            )

            db.session.add(profile)
            db.session.commit()

            snapshot = profile.to_snapshot()

            assert (
                snapshot["storage_source"]
                == "Storage reference"
            )

            assert (
                snapshot["energy_source"]
                == "Energy reference"
            )

            assert (
                snapshot["storage_rate_unit"]
                == "RUB/GiB/month"
            )

            assert (
                snapshot["energy_rate_unit"]
                == "kWh/GiB/month"
            )