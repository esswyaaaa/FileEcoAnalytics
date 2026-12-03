
from datetime import datetime, timezone

from flask_login import UserMixin
from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

from app.extensions import db


class User(UserMixin, db.Model):
    """Модель пользователя системы."""

    __tablename__ = "users"

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    username = db.Column(
        db.String(80),
        unique=True,
        nullable=False
    )

    email = db.Column(
        db.String(254),
        unique=True,
        nullable=False
    )

    password_hash = db.Column(
        db.String(255),
        nullable=False
    )

    full_name = db.Column(
        db.String(150),
        nullable=False
    )

    role_id = db.Column(
        db.Integer,
        db.ForeignKey("roles.id"),
        nullable=False
    )

    is_active = db.Column(
        db.Boolean,
        default=True,
        nullable=False
    )

    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    last_login_at = db.Column(
        db.DateTime,
        nullable=True
    )

    role = db.relationship(
        "Role",
        back_populates="users"
    )

    def set_password(self, password):
        """Хеширование пароля с солью."""

        self.password_hash = generate_password_hash(
            password,
            method="scrypt",
            salt_length=16
        )

    def check_password(self, password):
        """Проверка введённого пароля."""

        return check_password_hash(
            self.password_hash,
            password
        )

    def has_role(self, *role_names):
        """Проверка принадлежности к указанным ролям."""

        return (
            self.role is not None
            and self.role.name in role_names
        )

    def __repr__(self):
        return f"<User {self.id}>"
