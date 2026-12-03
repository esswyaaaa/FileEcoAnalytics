
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFProtect


# Расширения Flask
db = SQLAlchemy()
login_manager = LoginManager()
migrate = Migrate()
csrf = CSRFProtect()


# Настройки авторизации
login_manager.login_view = "auth.login"

login_manager.login_message = (
    "Для доступа к системе необходимо войти в аккаунт."
)

login_manager.login_message_category = "warning"

login_manager.session_protection = "strong"


@login_manager.user_loader
def load_user(user_id):
    """Загрузка пользователя из базы данных."""

    from app.models import User

    try:
        user_id = int(user_id)

    except (ValueError, TypeError):
        return None

    user = db.session.get(User, user_id)

    if user is None or not user.is_active:
        return None

    return user
