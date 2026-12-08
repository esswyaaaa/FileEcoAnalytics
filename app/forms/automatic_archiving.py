
"""Формы управления автоматическим архивированием."""

from flask_wtf import FlaskForm

from wtforms import (
    SelectField,
    IntegerField,
    BooleanField,
    SubmitField,
)

from wtforms.validators import (
    InputRequired,
    NumberRange,
)


class AutomaticArchivingForm(FlaskForm):
    """Параметры пакетного исполнения запросов."""

    source_id = SelectField(
        "Источник данных",
        coerce=int,
        default=0,
        validators=[
            InputRequired(),
        ],
    )

    batch_limit = IntegerField(
        "Максимальное количество запросов",
        default=100,
        validators=[
            InputRequired(
                message="Укажите размер пакета."
            ),
            NumberRange(
                min=1,
                max=1000,
                message=(
                    "Допустимый размер пакета: "
                    "от 1 до 1000 запросов."
                ),
            ),
        ],
    )

    confirmed = BooleanField(
        "Подтверждаю физическое архивирование "
        "согласованных запросов."
    )

    preview = SubmitField(
        "Предварительная проверка"
    )

    execute = SubmitField(
        "Архивировать"
    )

    def set_source_choices(self, sources):
        """Заполнение списка доступных источников."""

        self.source_id.choices = [
            (0, "Все источники данных")
        ] + [
            (source.id, source.name)
            for source in sources
        ]

    def get_source_id(self):
        """Получение выбранного источника."""

        return self.source_id.data or None

    def validate(self, extra_validators=None):
        """Дополнительная проверка операции."""

        valid = super().validate(
            extra_validators=extra_validators
        )

        if not valid:
            return False

        selected_actions = sum([
            bool(self.preview.data),
            bool(self.execute.data),
        ])

        if selected_actions != 1:

            self.preview.errors.append(
                "Выберите одну операцию."
            )

            return False

        if (
            self.execute.data
            and not self.confirmed.data
        ):

            self.confirmed.errors.append(
                "Подтвердите выполнение архивирования."
            )

            return False

        return True
