ADMINISTRATION_ROLES = ("admin",)

AUDIT_READ_ROLES = (
    "admin",
    "auditor",
)

AVAILABLE_ROLES = (
    "owner",
    "steward",
    "admin",
    "auditor",
)

PAGE_SIZE = 20

MAX_EXPORT_ROWS = 10000

MIN_PASSWORD_LENGTH = 12

MAX_PASSWORD_LENGTH = 128

ROLE_PERMISSIONS = {
    "owner": (
        "Управление собственными данными",
        "Инвентаризация собственных источников",
        "Анализ собственных данных",
        "Проведение экспериментов",
        "Работа с запросами жизненного цикла",
    ),
    "steward": (
        "Каталогизация данных",
        "Управление метаданными",
        "Контроль качества данных",
        "Подтверждение обнаруженных дубликатов",
        "Согласование операций жизненного цикла",
    ),
    "admin": (
        "Управление пользователями",
        "Назначение и изменение ролей",
        "Управление резервным копированием",
        "Восстановление данных",
        "Мониторинг стоимости хранения",
        "Мониторинг энергопотребления",
        "Исполнение согласованных операций",
        "Просмотр общего журнала аудита",
    ),
    "auditor": (
        "Просмотр журналов доступа и изменений",
        "Просмотр результатов исследований",
        "Просмотр экологических отчётов",
        "Просмотр резервных копий",
        "Экспорт журнала аудита",
    ),
}

ACTION_TITLES = {
    "user_create": "Создание пользователя",
    "user_update": "Редактирование пользователя",
    "user_role_change": "Изменение роли",
    "user_activate": "Активация пользователя",
    "user_deactivate": "Блокировка пользователя",
    "user_password_reset": "Смена пароля администратором",
    "auth_register": "Регистрация",
    "auth_login": "Вход в систему",
    "auth_login_failed": "Неудачная попытка входа",
    "auth_logout": "Выход из системы",
    "audit_export": "Экспорт журнала аудита",
    "backup_create": "Создание резервной копии",
    "backup_verify": "Проверка резервной копии",
    "backup_restore": "Восстановление данных",
}

STATUS_TITLES = {
    "success": "Успешно",
    "failed": "Ошибка",
    "failure": "Ошибка",
    "error": "Ошибка",
    "denied": "Отказано",
    "warning": "Предупреждение",
    "pending": "Ожидает выполнения",
}

ENTITY_TITLES = {
    "user": "Пользователь",
    "role": "Роль",
    "auth": "Авторизация",
    "audit_log": "Журнал аудита",
    "data_source": "Источник данных",
    "file_object": "Файловый объект",
    "backup": "Резервная копия",
    "backup_restore": "Восстановление",
    "experiment": "Эксперимент",
    "ecology_profile": "Экологический профиль",
    "ecology_report": "Экологический отчёт",
    "retention_policy": "Правило хранения",
    "lifecycle_request": "Запрос жизненного цикла",
}

# Titles for operations from other application modules.

ACTION_TITLES.update({
    "source_create": "Создание источника данных",
    "source_update": "Редактирование источника данных",
    "source_delete": "Удаление источника данных",
    "inventory_scan": "Инвентаризация файловой системы",
    "object_create": "Создание файлового объекта",
    "object_update": "Редактирование файлового объекта",
    "object_delete": "Удаление файлового объекта",
    "file_object_create": "Создание файлового объекта",
    "file_object_update": "Редактирование файлового объекта",
    "file_object_delete": "Удаление файлового объекта",
    "comprehensive_analysis": "Комплексный анализ данных",
    "duplicate_analysis": "Анализ дубликатов",
    "duplicate_confirm": "Подтверждение дубликатов",
    "version_analysis": "Анализ версий файлов",
    "dark_data_analysis": "Анализ неактуальных данных",
    "experiment_create": "Создание эксперимента",
    "experiment_run": "Проведение эксперимента",
    "experiment_complete": "Завершение эксперимента",
    "experiment_export": "Экспорт результатов эксперимента",
    "retention_policy_create": "Создание правила хранения",
    "retention_policy_update": "Изменение правила хранения",
    "retention_policy_activate": "Активация правила хранения",
    "retention_policy_deactivate": "Отключение правила хранения",
    "retention_policy_toggle": "Изменение статуса правила хранения",
    "retention_check": "Проверка сроков хранения",
    "lifecycle_request_create": "Создание запроса жизненного цикла",
    "lifecycle_request_confirm": "Подтверждение запроса",
    "lifecycle_request_reject": "Отклонение запроса",
    "lifecycle_request_cancel": "Отмена запроса",
    "lifecycle_archive": "Архивирование данных",
    "lifecycle_delete": "Удаление данных",
    "automatic_archive": "Автоматическое архивирование",
    "ecology_profile_create": "Создание экологического профиля",
    "ecology_profile_update": "Изменение экологического профиля",
    "ecology_profile_toggle": "Изменение статуса экологического профиля",
    "ecology_report_create": "Расчёт стоимости и энергопотребления",
})

ENTITY_TITLES.update({
    "archive": "Архив",
    "experiment_run": "Результат эксперимента",
    "duplicate_group": "Группа дубликатов",
    "file_version": "Версия файла",
    "analytics": "Аналитический отчёт",
})
