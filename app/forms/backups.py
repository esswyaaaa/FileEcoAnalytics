from flask_wtf import FlaskForm

from wtforms import (
    StringField,
    TextAreaField,
    SelectField,
    BooleanField,
    SubmitField,
)

from wtforms.validators import (
    DataRequired,
    InputRequired,
    Length,
    Optional,
)


class BackupCreateForm(FlaskForm):
    """Форма создания резервной копии."""

    source_id = SelectField(
        "Источник данных",
        coerce=int,
        validators=[
            InputRequired(
                message="Выберите источник данных."
            )
        ]
    )

    title = StringField(
        "Название резервной копии",
        validators=[
            DataRequired(
                message="Введите название."
            ),
            Length(
                max=150,
                message="Максимальная длина — 150 символов."
            )
        ]
    )

    backup_type = SelectField(
        "Тип резервного копирования",
        choices=[
            ("full", "Полное копирование"),
            ("incremental", "Инкрементальное копирование"),
        ],
        default="full",
        validators=[DataRequired()]
    )

    description = TextAreaField(
        "Описание",
        validators=[
            Optional(),
            Length(
                max=2000,
                message="Максимальная длина — 2000 символов."
            )
        ]
    )

    confirmed = BooleanField(
        "Подтверждаю создание резервной копии",
        validators=[
            DataRequired(
                message="Подтвердите операцию."
            )
        ]
    )

    submit = SubmitField(
        "Создать резервную копию"
    )

    def set_source_choices(self, sources):
        self.source_id.choices = [
            (source.id, source.name)
            for source in sources
        ]


class BackupVerifyForm(FlaskForm):
    """Форма проверки целостности."""

    submit = SubmitField(
        "Проверить целостность"
    )


class BackupRestoreForm(FlaskForm):
    """Форма подтверждения восстановления."""

    confirmed = BooleanField(
        "Подтверждаю восстановление данных "
        "в отдельный каталог",
        validators=[
            DataRequired(
                message="Подтвердите восстановление."
            )
        ]
    )

    submit = SubmitField(
        "Восстановить данные"
    )


class BackupFilterForm(FlaskForm):
    """Фильтрация реестра резервных копий."""

    class Meta:
        csrf = False

    search = StringField(
        "Поиск",
        validators=[
            Optional(),
            Length(max=150)
        ]
    )

    source_id = SelectField(
        "Источник данных",
        coerce=int,
        default=0
    )

    backup_type = SelectField(
        "Тип копии",
        choices=[
            ("", "Все типы"),
            ("full", "Полные"),
            ("incremental", "Инкрементальные"),
        ],
        default=""
    )

    status = SelectField(
        "Статус",
        choices=[
            ("", "Все статусы"),
            ("creating", "Создаётся"),
            ("completed", "Завершена"),
            ("failed", "Ошибка"),
            ("corrupted", "Повреждена"),
            ("missing", "Отсутствует"),
        ],
        default=""
    )

    submit = SubmitField("Применить")

    def set_source_choices(self, sources):
        self.source_id.choices = [
            (0, "Все источники"),
            *[
                (source.id, source.name)
                for source in sources
            ]
        ]