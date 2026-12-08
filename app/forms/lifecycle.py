"""Формы управления жизненным циклом данных."""

from flask_wtf import FlaskForm

from wtforms import (
    StringField,
    TextAreaField,
    IntegerField,
    SelectField,
    BooleanField,
    SubmitField,
    DateField,
)

from wtforms.validators import (
    InputRequired,
    DataRequired,
    Optional,
    Length,
    NumberRange,
    ValidationError,
)

from app.services.lifecycle.constants import (
    DataCategory,
    CATEGORY_TITLES,
    LifecycleAction,
    LifecycleStatus,
    RequestOrigin,
    RetentionAction,
    RetentionDateBasis,
    MIN_RETENTION_DAYS,
    MAX_RETENTION_DAYS,
    MAX_POLICY_NAME_LENGTH,
    MAX_DESCRIPTION_LENGTH,
    MAX_REASON_LENGTH,
    MAX_COMMENT_LENGTH,
)

from app.services.lifecycle.expiration import (
    ExpirationStatus,
    EXPIRATION_STATUS_TITLES,
)

from app.services.lifecycle.automation import (
    DEFAULT_BATCH_LIMIT,
    MAX_BATCH_LIMIT,
)


# ==================================================
# Вспомогательные функции
# ==================================================

def strip_text(value):
    """Удаление пробелов по краям строки."""

    if isinstance(value, str):
        return value.strip()

    return value


CATEGORY_CHOICES = [
    (
        category.value,
        CATEGORY_TITLES[category]
    )

    for category in DataCategory
]


ACTION_CHOICES = [
    (
        LifecycleAction.ARCHIVE.value,
        "Архивирование"
    ),

    (
        LifecycleAction.DELETE.value,
        "Удаление"
    ),
]


STATUS_CHOICES = [
    (
        LifecycleStatus.PENDING.value,
        "Ожидает подтверждения"
    ),

    (
        LifecycleStatus.APPROVED.value,
        "Подтверждён"
    ),

    (
        LifecycleStatus.REJECTED.value,
        "Отклонён"
    ),

    (
        LifecycleStatus.CANCELLED.value,
        "Отменён"
    ),

    (
        LifecycleStatus.EXECUTING.value,
        "Выполняется"
    ),

    (
        LifecycleStatus.COMPLETED.value,
        "Завершён"
    ),

    (
        LifecycleStatus.FAILED.value,
        "Ошибка выполнения"
    ),

    (
        LifecycleStatus.RECONCILIATION_REQUIRED.value,
        "Требуется проверка"
    ),
]


ORIGIN_CHOICES = [
    (
        RequestOrigin.MANUAL.value,
        "Ручной запрос"
    ),

    (
        RequestOrigin.RECOMMENDATION.value,
        "Рекомендация аналитики"
    ),

    (
        RequestOrigin.RETENTION.value,
        "Правило хранения"
    ),
]


DATE_BASIS_CHOICES = [
    (
        RetentionDateBasis.CREATED_AT.value,
        "Дата создания"
    ),

    (
        RetentionDateBasis.MODIFIED_AT.value,
        "Дата последнего изменения"
    ),

    (
        RetentionDateBasis.ACCESSED_AT.value,
        "Дата последнего обращения"
    ),
]


RETENTION_ACTION_CHOICES = [
    (
        RetentionAction.ARCHIVE.value,
        "Архивирование"
    ),

    (
        RetentionAction.REVIEW.value,
        "Ручное рассмотрение"
    ),
]


ARCHIVE_STATUS_CHOICES = [
    ("staged", "Подготовлен"),

    ("archived", "Архивирован"),

    ("restored", "Восстановлен"),

    ("missing", "Архив отсутствует"),

    ("corrupted", "Архив повреждён"),

    (
        "reconciliation_required",
        "Требуется проверка"
    ),
]


# ==================================================
# Форма правила хранения
# ==================================================

class RetentionPolicyForm(FlaskForm):
    """Создание и редактирование правила хранения."""

    name = StringField(
        "Название правила",

        filters=[strip_text],

        validators=[
            DataRequired(
                message="Укажите название правила."
            ),

            Length(
                max=MAX_POLICY_NAME_LENGTH,

                message="Название слишком длинное."
            )
        ],

        render_kw={
            "placeholder": (
                "Например, хранение документов"
            )
        }
    )

    category = SelectField(
        "Категория данных",

        choices=CATEGORY_CHOICES,

        validators=[
            InputRequired(
                message="Выберите категорию данных."
            )
        ]
    )

    description = TextAreaField(
        "Описание правила",

        filters=[strip_text],

        validators=[
            Optional(),

            Length(
                max=MAX_DESCRIPTION_LENGTH
            )
        ],

        render_kw={
            "rows": 4,

            "placeholder": (
                "Назначение и особенности правила"
            )
        }
    )

    retention_days = IntegerField(
        "Срок хранения, дней",

        default=365,

        validators=[
            InputRequired(
                message="Укажите срок хранения."
            ),

            NumberRange(
                min=MIN_RETENTION_DAYS,

                max=MAX_RETENTION_DAYS,

                message=(
                    f"Срок хранения должен быть "
                    f"от {MIN_RETENTION_DAYS} "
                    f"до {MAX_RETENTION_DAYS} дней."
                )
            )
        ],

        render_kw={
            "min": MIN_RETENTION_DAYS,

            "max": MAX_RETENTION_DAYS
        }
    )

    date_basis = SelectField(
        "Начало отсчёта срока",

        choices=DATE_BASIS_CHOICES,

        default=(
            RetentionDateBasis.MODIFIED_AT.value
        ),

        validators=[
            InputRequired()
        ]
    )

    expiration_action = SelectField(
        "Действие после истечения срока",

        choices=RETENTION_ACTION_CHOICES,

        default=RetentionAction.REVIEW.value,

        validators=[
            InputRequired()
        ]
    )

    automatic_archive = BooleanField(
        "Автоматически формировать запросы "
        "на архивирование",

        default=False
    )

    is_active = BooleanField(
        "Правило активно",

        default=True
    )

    submit = SubmitField(
        "Сохранить правило"
    )

    def validate_automatic_archive(self, field):
        """Проверка совместимости настроек."""

        if (
            field.data

            and self.expiration_action.data
            != RetentionAction.ARCHIVE.value
        ):

            raise ValidationError(
                "Автоматическое архивирование "
                "доступно только при выборе "
                "действия «Архивирование»."
            )

    def build_policy_data(self):
        """Подготовка параметров для сервиса."""

        return {
            "name": self.name.data,

            "category": self.category.data,

            "description": (
                self.description.data or None
            ),

            "retention_days": (
                self.retention_days.data
            ),

            "date_basis": self.date_basis.data,

            "expiration_action": (
                self.expiration_action.data
            ),

            "automatic_archive": (
                bool(self.automatic_archive.data)
            ),

            "is_active": bool(
                self.is_active.data
            ),
        }


# ==================================================
# Активация и отключение правила
# ==================================================

class RetentionPolicyStateForm(FlaskForm):
    """Изменение состояния правила хранения."""

    is_active = SelectField(
        "Состояние правила",

        choices=[
            ("1", "Активировать"),

            ("0", "Отключить"),
        ],

        validators=[
            InputRequired()
        ]
    )

    submit = SubmitField(
        "Изменить состояние"
    )

    def get_active_state(self):

        return self.is_active.data == "1"


# ==================================================
# Создание запроса жизненного цикла
# ==================================================

class LifecycleRequestForm(FlaskForm):
    """Создание запроса на архивирование или удаление."""

    file_object_id = SelectField(
        "Файл",

        coerce=int,

        choices=[],

        validators=[
            InputRequired(
                message="Выберите файл."
            ),

            NumberRange(
                min=1,

                message="Выберите доступный файл."
            )
        ]
    )

    action = SelectField(
        "Действие",

        choices=ACTION_CHOICES,

        default=LifecycleAction.ARCHIVE.value,

        validators=[
            InputRequired(
                message="Выберите действие."
            )
        ]
    )

    reason = TextAreaField(
        "Причина создания запроса",

        filters=[strip_text],

        validators=[
            DataRequired(
                message="Укажите причину запроса."
            ),

            Length(
                max=MAX_REASON_LENGTH,

                message="Описание причины слишком длинное."
            )
        ],

        render_kw={
            "rows": 5,

            "placeholder": (
                "Обоснуйте необходимость "
                "архивирования или удаления файла"
            )
        }
    )

    confirm_delete = BooleanField(
        "Я понимаю, что после согласования "
        "и исполнения запроса файл может быть "
        "удалён без возможности восстановления."
    )

    submit = SubmitField(
        "Создать запрос"
    )

    def set_file_choices(self, file_objects):
        """Установка списка доступных файлов."""

        self.file_object_id.choices = [
            (0, "Выберите файл")
        ] + [
            (
                file_object.id,

                (
                    f"{file_object.source.name} / "
                    f"{file_object.relative_path}"
                )
            )

            for file_object in file_objects
        ]

    def validate_confirm_delete(self, field):

        if (
            self.action.data
            == LifecycleAction.DELETE.value

            and not field.data
        ):

            raise ValidationError(
                "Подтвердите понимание "
                "последствий удаления."
            )

    def build_request_data(self):
        """Подготовка параметров ручного запроса."""

        return {
            "file_object_id": (
                self.file_object_id.data
            ),

            "action": self.action.data,

            "reason": self.reason.data,
        }


# ==================================================
# Подтверждение запроса
# ==================================================

class LifecycleApproveForm(FlaskForm):
    """Согласование запроса дата-стюардом."""

    comment = TextAreaField(
        "Комментарий к решению",

        filters=[strip_text],

        validators=[
            Optional(),

            Length(
                max=MAX_COMMENT_LENGTH
            )
        ],

        render_kw={
            "rows": 3,

            "placeholder": (
                "Дополнительное обоснование решения"
            )
        }
    )

    confirmed = BooleanField(
        "Подтверждаю обоснованность операции",

        validators=[
            DataRequired(
                message="Подтвердите своё решение."
            )
        ]
    )

    submit = SubmitField(
        "Подтвердить запрос"
    )


# ==================================================
# Отклонение запроса
# ==================================================

class LifecycleRejectForm(FlaskForm):
    """Отклонение запроса дата-стюардом."""

    comment = TextAreaField(
        "Причина отклонения",

        filters=[strip_text],

        validators=[
            DataRequired(
                message="Укажите причину отклонения."
            ),

            Length(
                max=MAX_COMMENT_LENGTH
            )
        ],

        render_kw={
            "rows": 3,

            "placeholder": (
                "Почему операция не может быть согласована"
            )
        }
    )

    submit = SubmitField(
        "Отклонить запрос"
    )


# ==================================================
# Отмена запроса
# ==================================================

class LifecycleCancelForm(FlaskForm):
    """Отмена запроса до начала исполнения."""

    reason = TextAreaField(
        "Причина отмены",

        filters=[strip_text],

        validators=[
            DataRequired(
                message="Укажите причину отмены."
            ),

            Length(
                max=MAX_REASON_LENGTH
            )
        ],

        render_kw={
            "rows": 3,

            "placeholder": (
                "Обоснуйте отмену запроса"
            )
        }
    )

    submit = SubmitField(
        "Отменить запрос"
    )


# ==================================================
# Исполнение запроса
# ==================================================

class LifecycleExecuteForm(FlaskForm):
    """Подтверждение физической операции."""

    confirmed = BooleanField(
        "Подтверждаю выполнение физической операции "
        "с файлом",

        validators=[
            DataRequired(
                message="Подтвердите выполнение операции."
            )
        ]
    )

    confirmation_text = StringField(
        "Контрольное подтверждение",

        filters=[strip_text],

        validators=[
            Optional(),

            Length(max=30)
        ],

        render_kw={
            "autocomplete": "off"
        }
    )

    submit = SubmitField(
        "Выполнить операцию"
    )

    def __init__(
        self,
        *args,
        expected_action=None,
        **kwargs
    ):

        super().__init__(
            *args,
            **kwargs
        )

        self.expected_action = expected_action

    def validate_confirmation_text(self, field):

        if self.expected_action not in (
            LifecycleAction.ARCHIVE.value,

            LifecycleAction.DELETE.value,
        ):

            raise ValidationError(
                "Не удалось определить тип операции."
            )

        if self.expected_action == (
            LifecycleAction.DELETE.value
        ):

            if field.data != "УДАЛИТЬ":

                raise ValidationError(
                    "Для подтверждения введите "
                    "слово УДАЛИТЬ."
                )


# ==================================================
# Автоматическое применение правил
# ==================================================

class RetentionAutomationForm(FlaskForm):
    """Настройка пакетной обработки файлов."""

    source_id = SelectField(
        "Источник данных",

        coerce=int,

        choices=[
            (0, "Все доступные источники")
        ],

        default=0,

        validators=[
            InputRequired()
        ]
    )

    batch_limit = IntegerField(
        "Максимальное количество кандидатов",

        default=DEFAULT_BATCH_LIMIT,

        validators=[
            InputRequired(
                message="Укажите размер пакета."
            ),

            NumberRange(
                min=1,

                max=MAX_BATCH_LIMIT,

                message=(
                    f"Размер пакета должен быть "
                    f"от 1 до {MAX_BATCH_LIMIT}."
                )
            )
        ],

        render_kw={
            "min": 1,

            "max": MAX_BATCH_LIMIT
        }
    )

    preview = SubmitField(
        "Предварительный просмотр"
    )

    submit = SubmitField(
        "Сформировать запросы"
    )

    def set_source_choices(self, sources):

        self.source_id.choices = [
            (0, "Все доступные источники")
        ] + [
            (
                source.id,

                source.name
            )

            for source in sources
        ]

    def get_source_id(self):

        return self.source_id.data or None

    def validate(self, extra_validators=None):

        valid = super().validate(
            extra_validators=extra_validators
        )

        if bool(self.preview.data) == bool(
            self.submit.data
        ):

            self.submit.errors.append(
                "Выберите один режим запуска."
            )

            return False

        return valid


# ==================================================
# Базовая форма фильтрации
# ==================================================

class LifecycleFilterForm(FlaskForm):
    """Базовая форма GET-фильтров."""

    class Meta:

        csrf = False

    search = StringField(
        "Поиск",

        filters=[strip_text],

        validators=[
            Optional(),

            Length(max=200)
        ],

        render_kw={
            "placeholder": "Поиск..."
        }
    )

    source_id = SelectField(
        "Источник данных",

        coerce=int,

        choices=[
            (0, "Все источники")
        ],

        default=0
    )

    submit = SubmitField(
        "Применить фильтры"
    )

    def set_source_choices(self, sources):

        self.source_id.choices = [
            (0, "Все источники")
        ] + [
            (
                source.id,

                source.name
            )

            for source in sources
        ]

    def get_source_id(self):

        return self.source_id.data or None


# ==================================================
# Фильтрация сроков хранения
# ==================================================

class ExpirationFilterForm(LifecycleFilterForm):
    """Фильтры отчёта о сроках хранения."""

    category = SelectField(
        "Категория",

        choices=[
            ("", "Все категории")
        ] + CATEGORY_CHOICES,

        default=""
    )

    status = SelectField(
        "Состояние срока хранения",

        choices=[
            ("", "Все состояния")
        ] + [
            (
                status.value,

                EXPIRATION_STATUS_TITLES[
                    status
                ]
            )

            for status in ExpirationStatus
        ],

        default=""
    )

    warning_days = IntegerField(
        "Предупреждать за, дней",

        default=30,

        validators=[
            InputRequired(),

            NumberRange(
                min=0,

                max=3650
            )
        ]
    )


# ==================================================
# Фильтрация запросов
# ==================================================

class LifecycleRequestFilterForm(
    LifecycleFilterForm
):
    """Фильтры реестра запросов."""

    action = SelectField(
        "Действие",

        choices=[
            ("", "Все действия")
        ] + ACTION_CHOICES,

        default=""
    )

    status = SelectField(
        "Статус",

        choices=[
            ("", "Все статусы")
        ] + STATUS_CHOICES,

        default=""
    )

    origin = SelectField(
        "Основание запроса",

        choices=[
            ("", "Все основания")
        ] + ORIGIN_CHOICES,

        default=""
    )


# ==================================================
# Фильтрация архивных объектов
# ==================================================

class ArchiveFilterForm(LifecycleFilterForm):
    """Фильтры реестра архивов."""

    status = SelectField(
        "Состояние архива",

        choices=[
            ("", "Все состояния")
        ] + ARCHIVE_STATUS_CHOICES,

        default=""
    )


# ==================================================
# Фильтрация журнала операций
# ==================================================

class LifecycleAuditFilterForm(FlaskForm):
    """Фильтры журнала жизненного цикла."""

    class Meta:

        csrf = False

    search = StringField(
        "Поиск",

        filters=[strip_text],

        validators=[
            Optional(),

            Length(max=200)
        ],

        render_kw={
            "placeholder": (
                "Действие, пользователь, подробности"
            )
        }
    )

    action = SelectField(
        "Действие",

        choices=[
            ("", "Все действия")
        ],

        default=""
    )

    status = SelectField(
        "Результат",

        choices=[
            ("", "Все результаты"),

            ("success", "Успешно"),

            ("failed", "Ошибка"),

            ("denied", "Доступ запрещён"),

            ("warning", "Предупреждение"),
        ],

        default=""
    )

    date_from = DateField(
        "Дата начала",

        format="%Y-%m-%d",

        validators=[
            Optional()
        ]
    )

    date_to = DateField(
        "Дата окончания",

        format="%Y-%m-%d",

        validators=[
            Optional()
        ]
    )

    submit = SubmitField(
        "Применить фильтры"
    )

    def set_action_choices(self, actions):

        self.action.choices = [
            ("", "Все действия")
        ] + [
            (
                item["value"],

                item["label"]
            )

            for item in actions
        ]

    def validate_date_to(self, field):

        if (
            self.date_from.data is not None

            and field.data is not None

            and field.data < self.date_from.data
        ):

            raise ValidationError(
                "Дата окончания не может быть "
                "раньше даты начала."
            )