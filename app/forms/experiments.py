
"""Формы исследовательского модуля."""

import re

from flask import current_app

from flask_wtf import FlaskForm

from wtforms import (
    StringField,
    IntegerField,
    SelectMultipleField,
    SubmitField,
    widgets
)

from wtforms.validators import (
    InputRequired,
    Optional,
    Length,
    NumberRange,
    ValidationError
)

from app.services.experiments.constants import (
    OperationType,
    OPERATION_LABELS,
    KIB
)

from app.services.experiments.generator import (
    DEFAULT_RANDOM_SEED,
    MIN_RANDOM_SEED,
    MAX_RANDOM_SEED
)

from app.services.experiments.runner import (
    ExperimentParameters,
    validate_experiment_parameters
)

from app.services.experiments.workspace import (
    BenchmarkError
)


# ==================================================
# Список операций с чекбоксами
# ==================================================

class MultiCheckboxField(SelectMultipleField):
    """Поле множественного выбора."""

    widget = widgets.ListWidget(
        prefix_label=False
    )

    option_widget = widgets.CheckboxInput()


# ==================================================
# Форма настройки эксперимента
# ==================================================

class ExperimentForm(FlaskForm):
    """Настройка параметров файлового исследования."""

    title = StringField(
        "Название эксперимента",

        validators=[
            Optional(),
            Length(max=200)
        ],

        default=(
            "Исследование производительности "
            "файловой системы"
        )
    )

    file_counts = StringField(
        "Количество файлов",

        validators=[
            InputRequired(
                message="Укажите количество файлов."
            ),

            Length(max=150)
        ]
    )

    file_size_kib = IntegerField(
        "Размер одного файла, КиБ",

        validators=[
            InputRequired(
                message="Укажите размер файла."
            ),

            NumberRange(min=1)
        ]
    )

    repetitions = IntegerField(
        "Количество повторений",

        validators=[
            InputRequired(
                message="Укажите количество повторений."
            )
        ]
    )

    operations = MultiCheckboxField(
        "Исследуемые операции",

        choices=[
            (
                operation.value,
                OPERATION_LABELS[operation]
            )

            for operation in OperationType
        ],

        validators=[
            InputRequired(
                message="Выберите файловые операции."
            )
        ]
    )

    seed = IntegerField(
        "Начальное значение генератора",

        default=DEFAULT_RANDOM_SEED,

        validators=[
            InputRequired(),

            NumberRange(
                min=MIN_RANDOM_SEED,

                max=MAX_RANDOM_SEED
            )
        ]
    )

    submit = SubmitField(
        "Запустить эксперимент"
    )

    def __init__(self, *args, **kwargs):

        super().__init__(*args, **kwargs)

        config = current_app.config

        self.parameters = None

        if not self.is_submitted():

            self.file_counts.data = ", ".join(
                str(value)

                for value in config[
                    "BENCHMARK_DEFAULT_FILE_COUNTS"
                ]
            )

            self.file_size_kib.data = (
                config[
                    "BENCHMARK_DEFAULT_FILE_SIZE"
                ] // KIB
            )

            self.repetitions.data = config[
                "BENCHMARK_DEFAULT_REPETITIONS"
            ]

            self.operations.data = [
                operation.value

                for operation in OperationType
            ]

    def parse_file_counts(self):
        """Преобразование строки в набор размеров."""

        value = self.file_counts.data or ""

        parts = re.split(
            r"[,;\s]+",
            value.strip()
        )

        if not parts or any(
            not re.fullmatch(r"[0-9]+", part)

            for part in parts
        ):

            raise ValidationError(
                "Укажите целые числа через запятую."
            )

        counts = tuple(
            int(part)
            for part in parts
        )

        if len(set(counts)) != len(counts):

            raise ValidationError(
                "Количество файлов не должно повторяться."
            )

        if len(counts) < 2:

            raise ValidationError(
                "Для сравнительного исследования "
                "укажите минимум два размера набора."
            )

        return tuple(sorted(counts))

    def validate_file_counts(self, field):

        counts = self.parse_file_counts()

        config = current_app.config

        if len(counts) > config[
            "BENCHMARK_MAX_DATASETS"
        ]:

            raise ValidationError(
                "Слишком много экспериментальных наборов."
            )

        minimum = config[
            "BENCHMARK_MIN_FILE_COUNT"
        ]

        maximum = config[
            "BENCHMARK_MAX_FILE_COUNT"
        ]

        if any(
            not minimum <= count <= maximum

            for count in counts
        ):

            raise ValidationError(
                f"Количество файлов должно быть "
                f"от {minimum} до {maximum}."
            )

    def validate_file_size_kib(self, field):

        if field.data is None:
            return

        size_bytes = field.data * KIB

        config = current_app.config

        minimum = config[
            "BENCHMARK_MIN_FILE_SIZE"
        ]

        maximum = config[
            "BENCHMARK_MAX_FILE_SIZE"
        ]

        if not minimum <= size_bytes <= maximum:

            raise ValidationError(
                f"Размер файла должен быть от "
                f"{minimum // KIB} до "
                f"{maximum // KIB} КиБ."
            )

    def validate_repetitions(self, field):

        if field.data is None:
            return

        config = current_app.config

        minimum = config[
            "BENCHMARK_MIN_REPETITIONS"
        ]

        maximum = config[
            "BENCHMARK_MAX_REPETITIONS"
        ]

        if not minimum <= field.data <= maximum:

            raise ValidationError(
                f"Количество повторений должно быть "
                f"от {minimum} до {maximum}."
            )

    def build_parameters(self):
        """Формирование параметров исследования."""

        return ExperimentParameters(
            file_counts=self.parse_file_counts(),

            file_size_bytes=(
                self.file_size_kib.data * KIB
            ),

            repetitions=self.repetitions.data,

            operations=tuple(
                OperationType(value)

                for value in self.operations.data
            ),

            seed=self.seed.data
        )

    def validate(self, extra_validators=None):

        self.parameters = None

        if not super().validate(
            extra_validators=extra_validators
        ):

            return False

        try:

            parameters = self.build_parameters()

            self.parameters = (
                validate_experiment_parameters(
                    parameters
                )
            )

        except (
            BenchmarkError,
            ValidationError,
            ValueError
        ) as error:

            self.file_counts.errors.append(
                str(error)
            )

            return False

        return True


# ==================================================
# Форма отмены эксперимента
# ==================================================

class ExperimentCancelForm(FlaskForm):
    """Подтверждённый запрос отмены."""

    submit = SubmitField(
        "Отменить эксперимент"
    )
