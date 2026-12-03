from flask_wtf import FlaskForm

from wtforms import (
    StringField,
    TextAreaField,
    SelectField,
    IntegerField,
    DateTimeLocalField,
    BooleanField,
    SubmitField
)

from wtforms.fields.choices import SelectChoice

from wtforms.validators import (
    DataRequired,
    InputRequired,
    Optional,
    Length,
    NumberRange,
    Regexp
)

from app.utils.datetime_utils import (
    moscow_to_utc
)


def strip_value(value):
    """Удаление лишних пробелов."""

    if isinstance(value, str):
        return value.strip()

    return value


class ObjectForm(FlaskForm):
    """Форма ручного добавления и редактирования."""

    relative_path = StringField(
        "Относительный путь",
        filters=[strip_value],
        validators=[
            DataRequired(
                message="Укажите относительный путь."
            ),
            Length(
                max=2048,
                message="Путь слишком длинный."
            )
        ]
    )

    object_type = SelectField(
        "Тип объекта",
        choices=[
            SelectChoice(
                value="file",
                label="Файл"
            ),
            SelectChoice(
                value="directory",
                label="Каталог"
            )
        ],
        validators=[
            DataRequired(
                message="Выберите тип объекта."
            )
        ]
    )

    size_bytes = IntegerField(
        "Размер в байтах",
        default=0,
        validators=[
            InputRequired(
                message="Укажите размер объекта."
            ),
            NumberRange(
                min=0,
                max=9223372036854775807,
                message="Указан недопустимый размер."
            )
        ]
    )

    owner_name = StringField(
        "Владелец объекта",
        filters=[strip_value],
        validators=[
            Optional(),
            Length(
                max=255,
                message="Имя владельца слишком длинное."
            )
        ]
    )

    created_at = DateTimeLocalField(
        "Дата создания (МСК)",
        format="%Y-%m-%dT%H:%M",
        validators=[
            Optional()
        ]
    )

    modified_at = DateTimeLocalField(
        "Дата изменения (МСК)",
        format="%Y-%m-%dT%H:%M",
        validators=[
            Optional()
        ]
    )

    accessed_at = DateTimeLocalField(
        "Дата последнего обращения (МСК)",
        format="%Y-%m-%dT%H:%M",
        validators=[
            Optional()
        ]
    )

    checksum = StringField(
        "Контрольная сумма SHA-256",
        filters=[strip_value],
        validators=[
            Optional(),
            Regexp(
                r"^[0-9a-fA-F]{64}$",
                message=(
                    "Контрольная сумма должна содержать "
                    "64 шестнадцатеричных символа."
                )
            )
        ]
    )

    description = TextAreaField(
        "Описание объекта",
        filters=[strip_value],
        validators=[
            Optional(),
            Length(
                max=2000,
                message=(
                    "Описание не должно превышать "
                    "2000 символов."
                )
            )
        ]
    )

    submit = SubmitField(
        "Сохранить объект"
    )

    def validate(self, extra_validators=None):
        """Проверка формы и допустимости преобразования дат."""

        is_valid = super().validate(
            extra_validators=extra_validators
        )

        for field in (
            self.created_at,
            self.modified_at,
            self.accessed_at
        ):

            if field.data is not None:

                try:
                    moscow_to_utc(field.data)

                except (ValueError, OverflowError):

                    field.errors.append(
                        "Указана недопустимая дата."
                    )

                    is_valid = False

        return is_valid

    def get_object_data(self):
        """Получение метаданных с преобразованием дат в UTC."""

        return {
            "relative_path": self.relative_path.data,
            "object_type": self.object_type.data,
            "size_bytes": self.size_bytes.data,
            "owner_name": self.owner_name.data,

            "created_at": moscow_to_utc(
                self.created_at.data
            ),

            "modified_at": moscow_to_utc(
                self.modified_at.data
            ),

            "accessed_at": moscow_to_utc(
                self.accessed_at.data
            ),

            "checksum": self.checksum.data,
            "description": self.description.data,
        }


class AutomaticObjectEditForm(FlaskForm):
    """Редактирование автоматической записи."""

    description = TextAreaField(
        "Описание объекта",
        filters=[strip_value],
        validators=[
            Optional(),
            Length(
                max=2000,
                message=(
                    "Описание не должно превышать "
                    "2000 символов."
                )
            )
        ]
    )

    submit = SubmitField(
        "Сохранить изменения"
    )

    def get_object_data(self):
        """Получение редактируемых данных."""

        return {
            "description": self.description.data
        }


class DeleteObjectForm(FlaskForm):
    """Форма подтверждения удаления записи."""

    confirm = BooleanField(
        "Подтверждаю удаление записи из базы данных",
        validators=[
            DataRequired(
                message="Подтвердите удаление записи."
            )
        ]
    )

    submit = SubmitField(
        "Удалить запись"
    )