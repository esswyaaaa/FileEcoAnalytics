
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFProtect


# Реляционная база данных
db = SQLAlchemy()

# Управление авторизацией пользователей
login_manager = LoginManager()

# Управление миграциями базы данных
migrate = Migrate()

# Защита от CSRF-атак
csrf = CSRFProtect()


@login_manager.user_loader
def load_user(user_id):
    """
    Временный обработчик загрузки пользователя.

    Будет заменён после создания модели User
    и реализации модуля авторизации.
    """
    return None
