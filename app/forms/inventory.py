
from flask_wtf import FlaskForm

from wtforms import (
    StringField,
    TextAreaField,
    SubmitField
)

from wtforms.validators import (
    DataRequired,
    Length,
    Optional
)


class DataSourceForm(FlaskForm):
    """Форма подключения источника данных."""

    name = StringField(
        "Название источника",
        filters=[
            lambda value: value.strip()
            if value else value
        ],
        validators=[
            DataRequired(
                message="Введите название источника."
            ),
            Length(
                min=2,
                max=150,
                message=(
                    "Название должно содержать "
                    "от 2 до 150 символов."
                )
            )
        ]
    )

    relative_path = StringField(
        "Путь к каталогу",
        filters=[
            lambda value: value.strip()
            if value else value
        ],
        validators=[
            DataRequired(
                message="Укажите путь к каталогу."
            ),
            Length(
                max=1024,
                message="Слишком длинный путь."
            )
        ]
    )

    description = TextAreaField(
        "Описание",
        filters=[
            lambda value: value.strip()
            if value else value
        ],
        validators=[
            Optional(),
            Length(
                max=2000,
                message=(
                    "Описание должно содержать "
                    "не более 2000 символов."
                )
            )
        ]
    )

    submit = SubmitField(
        "Подключить источник"
    )


class InventoryScanForm(FlaskForm):
    """Форма запуска инвентаризации."""

    submit = SubmitField(
        "Запустить инвентаризацию"
    )
