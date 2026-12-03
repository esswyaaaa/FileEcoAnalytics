
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFProtect


# Реляционная база данных
db = SQLAlchemy()

# Управление авторизацией
login_manager = LoginManager()

# Управление миграциями
migrate = Migrate()

# Защита от CSRF-атак
csrf = CSRFProtect()


@login_manager.user_loader
def load_user(user_id):
    """Загрузка активного пользователя из SQLite."""

    from app.models import User

    try:
        user_id = int(user_id)
    except (ValueError, TypeError):
        return None

    user = db.session.get(User, user_id)

    if user is None or not user.is_active:
        return None

    return user
