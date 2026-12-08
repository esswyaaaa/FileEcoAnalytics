from flask_wtf import FlaskForm

from wtforms import (
    StringField,
    PasswordField,
    SelectField,
    BooleanField,
    DateField,
    SubmitField,
)

from wtforms.validators import (
    DataRequired,
    InputRequired,
    Optional,
    Length,
    Email,
    EqualTo,
    ValidationError,
)

from app.services.administration.audit import (
    action_title,
    status_title,
    entity_title,
)


def strip_value(value):

    return value.strip() if value else value


def normalize_value(value):

    return value.strip().lower() if value else value


class UserEditForm(FlaskForm):

    username = StringField(
        "Логин",
        render_kw={"autocomplete": "off"},
        filters=[normalize_value],
        validators=[
            DataRequired(),
            Length(min=3, max=80),
        ],
    )

    full_name = StringField(
        "Полное имя",
        render_kw={"autocomplete": "off"},
        filters=[strip_value],
        validators=[
            DataRequired(),
            Length(max=150),
        ],
    )

    email = StringField(
        "Электронная почта",
        render_kw={"autocomplete": "off"},
        filters=[normalize_value],
        validators=[
            DataRequired(),
            Email(),
            Length(max=254),
        ],
    )

    role_id = SelectField(
        "Роль пользователя",
        coerce=int,
        validators=[
            InputRequired(),
        ],
    )

    submit = SubmitField(
        "Сохранить изменения"
    )

    def set_role_choices(self, roles):

        self.role_id.choices = [
            (role.id, role.title)
            for role in roles
        ]

    def validate_username(self, field):

        if not field.data:

            return

        if not all(
            char.isalnum() or char in "_-."
            for char in field.data
        ):

            raise ValidationError(
                "Логин содержит "
                "недопустимые символы."
            )


class UserCreateForm(UserEditForm):

    password = PasswordField(
        "Пароль",
        render_kw={"autocomplete": "new-password"},
        validators=[
            DataRequired(),
            Length(min=12, max=128),
        ],
    )

    confirm_password = PasswordField(
        "Подтверждение пароля",
        render_kw={"autocomplete": "new-password"},
        validators=[
            DataRequired(),
            EqualTo(
                "password",
                message="Пароли не совпадают.",
            ),
        ],
    )

    submit = SubmitField(
        "Создать пользователя"
    )


class UserStatusForm(FlaskForm):

    status = SelectField(
        "Новый статус",
        choices=[
            ("active", "Активен"),
            ("inactive", "Заблокирован"),
        ],
        validators=[
            DataRequired(),
        ],
    )

    confirmed = BooleanField(
        "Подтверждаю изменение статуса",
        validators=[
            DataRequired(
                message="Подтвердите операцию."
            ),
        ],
    )

    submit = SubmitField(
        "Изменить статус"
    )


class PasswordResetForm(FlaskForm):

    administrator_password = PasswordField(
        "Текущий пароль администратора",
        render_kw={"autocomplete": "current-password"},
        validators=[
            DataRequired(),
            Length(max=128),
        ],
    )

    password = PasswordField(
        "Новый пароль пользователя",
        render_kw={"autocomplete": "new-password"},
        validators=[
            DataRequired(),
            Length(min=12, max=128),
        ],
    )

    confirm_password = PasswordField(
        "Подтверждение нового пароля",
        render_kw={"autocomplete": "new-password"},
        validators=[
            DataRequired(),
            EqualTo(
                "password",
                message="Пароли не совпадают.",
            ),
        ],
    )

    submit = SubmitField(
        "Изменить пароль"
    )


class UserFilterForm(FlaskForm):

    class Meta:

        csrf = False

    search = StringField(
        "Поиск",
        filters=[strip_value],
        validators=[
            Optional(),
            Length(max=150),
        ],
    )

    role_id = SelectField(
        "Роль",
        coerce=int,
        default=0,
    )

    status = SelectField(
        "Статус",
        choices=[
            ("", "Все статусы"),
            ("active", "Активные"),
            ("inactive", "Заблокированные"),
        ],
     default='')

    sort = SelectField(
        "Сортировка",
        choices=[
            ("newest", "Сначала новые"),
            ("oldest", "Сначала старые"),
            ("username", "По логину"),
            ("name", "По имени"),
            ("last_login", "По последнему входу"),
        ],
     default='newest')

    submit = SubmitField(
        "Применить"
    )

    def set_role_choices(self, roles):

        self.role_id.choices = [
            (0, "Все роли"),
            *[
                (role.id, role.title)
                for role in roles
            ],
        ]


class AuditFilterForm(FlaskForm):

    class Meta:

        csrf = False

    search = StringField(
        "Поиск",
        filters=[strip_value],
        validators=[
            Optional(),
            Length(max=150),
        ],
    )

    user_id = SelectField(
        "Пользователь",
        coerce=int,
        default=0,
    )

    action = SelectField(
        "Операция"
    , default='')

    status = SelectField(
        "Статус"
    , default='')

    entity_type = SelectField(
        "Тип объекта"
    , default='')

    date_from = DateField(
        "Дата с",
        validators=[Optional()],
    )

    date_to = DateField(
        "Дата по",
        validators=[Optional()],
    )

    sort = SelectField(
        "Сортировка",
        choices=[
            ("newest", "Сначала новые"),
            ("oldest", "Сначала старые"),
        ],
     default='newest')

    submit = SubmitField(
        "Применить"
    )

    def set_choices(self, choices):

        self.user_id.choices = [
            (0, "Все пользователи"),
            *[
                (user_id, username)
                for user_id, username
                in choices["users"]
            ],
        ]

        self.action.choices = [
            ("", "Все операции"),
            *[
                (value, action_title(value))
                for value in choices["actions"]
            ],
        ]

        self.status.choices = [
            ("", "Все статусы"),
            *[
                (value, status_title(value))
                for value in choices["statuses"]
            ],
        ]

        self.entity_type.choices = [
            ("", "Все объекты"),
            *[
                (value, entity_title(value))
                for value in choices["entities"]
            ],
        ]


class AuditExportForm(FlaskForm):

    submit = SubmitField(
        "Экспорт CSV"
    )