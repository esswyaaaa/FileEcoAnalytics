
from flask_wtf import FlaskForm

from wtforms import (
    StringField,
    PasswordField,
    SubmitField
)

from wtforms.validators import (
    DataRequired,
    Length,
    Email,
    EqualTo,
    ValidationError
)


class RegistrationForm(FlaskForm):
    """Форма регистрации пользователя."""

    full_name = StringField(
        "Полное имя",
        filters=[lambda value: value.strip() if value else value],
        validators=[
            DataRequired(
                message="Введите полное имя."
            ),
            Length(
                min=1,
                max=150,
                message="Имя должно содержать до 150 символов."
            )
        ]
    )

    username = StringField(
        "Логин",
        filters=[
            lambda value: value.strip().lower() if value else value
        ],
        validators=[
            DataRequired(
                message="Введите логин."
            ),
            Length(
                min=3,
                max=80,
                message="Логин должен содержать от 3 до 80 символов."
            )
        ]
    )

    email = StringField(
        "Электронная почта",
        filters=[
            lambda value: value.strip().lower() if value else value
        ],
        validators=[
            DataRequired(
                message="Введите электронную почту."
            ),
            Email(
                message="Введите корректный email."
            ),
            Length(
                max=254,
                message="Email должен содержать до 254 символов."
            )
        ]
    )

    password = PasswordField(
        "Пароль",
        validators=[
            DataRequired(
                message="Введите пароль."
            ),
            Length(
                min=12,
                max=128,
                message="Пароль должен содержать от 12 до 128 символов."
            )
        ]
    )

    confirm_password = PasswordField(
        "Подтверждение пароля",
        validators=[
            DataRequired(
                message="Повторите пароль."
            ),
            EqualTo(
                "password",
                message="Пароли не совпадают."
            )
        ]
    )

    submit = SubmitField("Зарегистрироваться")

    def validate_username(self, field):
        """Проверка допустимых символов логина."""

        if not field.data:
            return

        if not all(
            char.isalnum() or char in "_-."
            for char in field.data
        ):
            raise ValidationError(
                "Логин может содержать только буквы, "
                "цифры, точки, дефисы и подчёркивания."
            )


class LoginForm(FlaskForm):
    """Форма входа в систему."""

    username = StringField(
        "Логин",
        filters=[
            lambda value: value.strip().lower() if value else value
        ],
        validators=[
            DataRequired(
                message="Введите логин."
            ),
            Length(
                max=80,
                message="Некорректная длина логина."
            )
        ]
    )

    password = PasswordField(
        "Пароль",
        validators=[
            DataRequired(
                message="Введите пароль."
            ),
            Length(
                max=128,
                message="Некорректная длина пароля."
            )
        ]
    )

    submit = SubmitField("Войти")


class LogoutForm(FlaskForm):
    """Защищённая форма выхода из системы."""

    submit = SubmitField("Выйти")
