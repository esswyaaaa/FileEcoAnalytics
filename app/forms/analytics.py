from flask_wtf import FlaskForm

from wtforms import (
    IntegerField,
    HiddenField,
    SelectField,
    TextAreaField,
    BooleanField,
    SubmitField
)

from wtforms.fields.choices import SelectChoice

from wtforms.validators import (
    DataRequired,
    InputRequired,
    NumberRange,
    Length,
    Regexp,
    Optional
)

from app.services.dark_data import (
    DEFAULT_INACTIVITY_DAYS,
    MIN_INACTIVITY_DAYS,
    MAX_INACTIVITY_DAYS
)


class AnalyticsBaseForm(FlaskForm):
    """Базовая форма аналитического модуля."""

    def set_unique_ids(self, namespace):
        """Назначение уникальных HTML-идентификаторов."""

        for field in self:

            field.id = f"{namespace}_{field.short_name}"

            field.label.field_id = field.id

        return self


class AnalysisForm(AnalyticsBaseForm):
    """Форма запуска комплексного анализа."""

    inactivity_days = IntegerField(
        "Период неактивности, дней",

        default=DEFAULT_INACTIVITY_DAYS,

        validators=[
            InputRequired(
                message="Укажите период неактивности."
            ),

            NumberRange(
                min=MIN_INACTIVITY_DAYS,

                max=MAX_INACTIVITY_DAYS,

                message=(
                    f"Период должен составлять от "
                    f"{MIN_INACTIVITY_DAYS} до "
                    f"{MAX_INACTIVITY_DAYS} дней."
                )
            ),
        ]
    )

    submit = SubmitField(
        "Запустить анализ"
    )


class DuplicateConfirmationForm(AnalyticsBaseForm):
    """Форма принятия решения по дубликатам."""

    group_signature = HiddenField(
        "Идентификатор группы",

        validators=[
            DataRequired(
                message="Не указана группа дубликатов."
            ),

            Regexp(
                r"^[0-9a-f]{64}$",

                message=(
                    "Некорректный идентификатор "
                    "группы дубликатов."
                )
            ),
        ]
    )

    status = SelectField(
        "Решение",

        choices=[
            SelectChoice(
                value="confirmed",

                label="Подтвердить дубликаты"
            ),

            SelectChoice(
                value="rejected",

                label="Отклонить группу"
            ),
        ],

        validators=[
            DataRequired(
                message="Выберите решение."
            ),
        ]
    )

    comment = TextAreaField(
        "Комментарий дата-стюарда",

        filters=[
            lambda value: (
                value.strip()
                if value
                else ""
            )
        ],

        validators=[
            Optional(),

            Length(
                max=2000,

                message=(
                    "Комментарий не должен "
                    "превышать 2000 символов."
                )
            ),
        ]
    )

    confirm = BooleanField(
        "Я проверил группу и подтверждаю своё решение",

        validators=[
            DataRequired(
                message=(
                    "Необходимо подтвердить решение."
                )
            )
        ]
    )

    submit = SubmitField(
        "Сохранить решение"
    )