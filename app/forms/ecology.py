from decimal import Decimal

from flask_wtf import FlaskForm

from wtforms import (
    StringField,
    TextAreaField,
    DecimalField,
    IntegerField,
    SelectField,
    SubmitField,
)

from wtforms.validators import (
    InputRequired,
    DataRequired,
    Length,
    NumberRange,
    Optional,
    ValidationError,
)

from app.services.dark_data import (
    validate_inactivity_days,
)

from app.services.analytics import AnalyticsError


def validate_finite_decimal(form, field):

    value = field.data

    if value is None or not value.is_finite():

        raise ValidationError(
            "Введите конечное числовое значение."
        )


def validate_rate_precision(form, field):

    if field.data is None:
        return

    if not field.data.is_finite():
        return

    precision = Decimal("0.000000000001")

    if field.data != field.data.quantize(precision):

        raise ValidationError(
            "Допускается не более 12 знаков "
            "после запятой."
        )


def validate_days(form, field):

    try:
        validate_inactivity_days(field.data)

    except AnalyticsError as error:
        raise ValidationError(str(error)) from error


class EcologyProfileForm(FlaskForm):

    name = StringField(
        "Название профиля",
        validators=[
            DataRequired(),
            Length(max=150),
        ],
    )

    description = TextAreaField(
        "Описание",
        validators=[
            Optional(),
            Length(max=2000),
        ],
    )

    storage_rate = DecimalField(
        "Удельная стоимость хранения",
        places=None,
        validators=[
            InputRequired(),
            validate_finite_decimal,
            NumberRange(
                min=0,
                max=1000000000,
            ),
            validate_rate_precision,
        ],
    )

    storage_source = TextAreaField(
        "Источник значения стоимости",
        validators=[
            DataRequired(),
            Length(max=4000),
        ],
    )

    energy_rate = DecimalField(
        "Удельное энергопотребление",
        places=None,
        validators=[
            InputRequired(),
            validate_finite_decimal,
            NumberRange(
                min=0,
                max=1000000000,
            ),
            validate_rate_precision,
        ],
    )

    energy_source = TextAreaField(
        "Источник значения энергопотребления",
        validators=[
            DataRequired(),
            Length(max=4000),
        ],
    )

    months = IntegerField(
        "Период расчёта, месяцев",
        default=1,
        validators=[
            InputRequired(),
            NumberRange(
                min=1,
                max=1200,
            ),
        ],
    )

    submit = SubmitField(
        "Сохранить профиль"
    )

    def get_profile_data(self):

        return {
            "name": self.name.data,

            "description": (
                self.description.data
            ),

            "storage_rate": (
                self.storage_rate.data
            ),

            "storage_source": (
                self.storage_source.data
            ),

            "energy_rate": (
                self.energy_rate.data
            ),

            "energy_source": (
                self.energy_source.data
            ),

            "months": self.months.data,
        }


class EcologyCalculationForm(FlaskForm):

    source_id = SelectField(
        "Источник данных",
        coerce=int,
        validators=[InputRequired()],
    )

    profile_id = SelectField(
        "Расчётный профиль",
        coerce=int,
        validators=[InputRequired()],
    )

    title = StringField(
        "Название отчёта",
        validators=[
            DataRequired(),
            Length(max=150),
        ],
        default="Оценка эффективности хранения",
    )

    description = TextAreaField(
        "Описание отчёта",
        validators=[
            Optional(),
            Length(max=2000),
        ],
    )

    inactivity_days = IntegerField(
        "Период неактивности, дней",
        default=90,
        validators=[
            InputRequired(),
            validate_days,
        ],
    )

    archive_ratio = DecimalField(
        "Остаточный объём после сжатия, %",
        places=None,
        default=Decimal("50"),
        validators=[
            InputRequired(),
            validate_finite_decimal,
            NumberRange(
                min=Decimal("0.0001"),
                max=Decimal("100"),
            ),
        ],
    )

    submit = SubmitField(
        "Выполнить расчёт"
    )

    def set_choices(
        self,
        sources,
        profiles,
    ):

        self.source_id.choices = [
            (source.id, source.name)
            for source in sources
        ]

        self.profile_id.choices = [
            (profile.id, profile.name)
            for profile in profiles
        ]


class EcologyToggleForm(FlaskForm):

    submit = SubmitField(
        "Изменить состояние"
    )