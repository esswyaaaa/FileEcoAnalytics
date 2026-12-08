from datetime import datetime, timezone

from sqlalchemy import text

from app.extensions import db


class LifecycleRequest(db.Model):
    """Запрос на архивирование или удаление файла."""

    __tablename__ = "lifecycle_requests"

    __table_args__ = (
        db.CheckConstraint(
            "action IN ('archive', 'delete')",
            name="ck_lifecycle_request_action"
        ),
        db.CheckConstraint(
            "status IN ("
            "'pending', 'approved', 'rejected', "
            "'cancelled', 'executing', 'completed', "
            "'failed', 'reconciliation_required'"
            ")",
            name="ck_lifecycle_request_status"
        ),
        db.CheckConstraint(
            "origin IN ('manual', 'recommendation', "
            "'retention')",
            name="ck_lifecycle_request_origin"
        ),
        db.CheckConstraint(
            "size_bytes >= 0",
            name="ck_lifecycle_request_size"
        ),
        db.CheckConstraint(
            "length(checksum) = 64",
            name="ck_lifecycle_request_checksum"
        ),
        db.CheckConstraint(
            "action != 'delete' OR "
            "status NOT IN ("
            "'approved', 'executing', 'completed', "
            "'reconciliation_required'"
            ") OR approved_by_id IS NOT NULL",
            name="ck_lifecycle_delete_approval"
        ),
        db.CheckConstraint(
            "origin != 'retention' OR action = 'archive'",
            name="ck_lifecycle_retention_action"
        ),
        db.Index(
            "uq_lifecycle_active_object",
            "file_object_id",
            unique=True,
            sqlite_where=text(
                "file_object_id IS NOT NULL AND "
                "status IN ("
                "'pending', 'approved', 'executing', "
                "'reconciliation_required'"
                ")"
            )
        ),
    )

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    # Связь с объектом инвентаризации

    file_object_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "file_objects.id",
            ondelete="SET NULL"
        ),
        nullable=True,
        index=True
    )

    source_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "data_sources.id",
            ondelete="SET NULL"
        ),
        nullable=True,
        index=True
    )

    policy_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "retention_policies.id",
            ondelete="SET NULL"
        ),
        nullable=True,
        index=True
    )

    # Снимок исходных метаданных

    source_name = db.Column(
        db.String(150),
        nullable=False
    )

    source_relative_path = db.Column(
        db.String(1024),
        nullable=False
    )

    source_owner_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
        index=True
    )

    file_name = db.Column(
        db.String(255),
        nullable=False
    )

    relative_path = db.Column(
        db.String(2048),
        nullable=False
    )

    category = db.Column(
        db.String(50),
        nullable=False
    )

    size_bytes = db.Column(
        db.BigInteger,
        nullable=False
    )

    checksum = db.Column(
        db.String(64),
        nullable=False
    )

    file_modified_at = db.Column(
        db.DateTime,
        nullable=True
    )

    # Параметры запроса

    action = db.Column(
        db.String(20),
        nullable=False,
        index=True
    )

    origin = db.Column(
        db.String(30),
        default="manual",
        nullable=False,
        index=True
    )

    status = db.Column(
        db.String(30),
        default="pending",
        nullable=False,
        index=True
    )

    reason = db.Column(
        db.Text,
        nullable=False
    )

    analysis_id = db.Column(
        db.String(32),
        nullable=True,
        index=True
    )

    policy_snapshot = db.Column(
        db.Text,
        nullable=True
    )

    # Создание запроса

    requested_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
        index=True
    )

    requested_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True
    )

    # Согласование запроса

    approved_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
        index=True
    )

    approved_at = db.Column(
        db.DateTime,
        nullable=True
    )

    decision_comment = db.Column(
        db.Text,
        nullable=True
    )

    rejected_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True
    )

    rejected_at = db.Column(
        db.DateTime,
        nullable=True
    )

    # Отмена запроса

    cancelled_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True
    )

    cancelled_at = db.Column(
        db.DateTime,
        nullable=True
    )

    cancellation_reason = db.Column(
        db.Text,
        nullable=True
    )

    # Исполнение запроса

    executed_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
        index=True
    )

    execution_started_at = db.Column(
        db.DateTime,
        nullable=True
    )

    executed_at = db.Column(
        db.DateTime,
        nullable=True
    )

    result_message = db.Column(
        db.Text,
        nullable=True
    )

    error_message = db.Column(
        db.Text,
        nullable=True
    )

    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Связи с таблицами

    file_object = db.relationship(
        "FileObject",
        backref="lifecycle_requests"
    )

    source = db.relationship(
        "DataSource",
        backref="lifecycle_requests"
    )

    policy = db.relationship(
        "RetentionPolicy",
        backref="lifecycle_requests"
    )

    source_owner = db.relationship(
        "User",
        foreign_keys=[source_owner_id]
    )

    requested_by = db.relationship(
        "User",
        foreign_keys=[requested_by_id]
    )

    approved_by = db.relationship(
        "User",
        foreign_keys=[approved_by_id]
    )

    rejected_by = db.relationship(
        "User",
        foreign_keys=[rejected_by_id]
    )

    cancelled_by = db.relationship(
        "User",
        foreign_keys=[cancelled_by_id]
    )

    executed_by = db.relationship(
        "User",
        foreign_keys=[executed_by_id]
    )

    # Вычисляемые свойства

    @property
    def action_title(self):
        titles = {
            "archive": "Архивирование",
            "delete": "Удаление",
        }

        return titles.get(
            self.action,
            "Неизвестное действие"
        )

    @property
    def status_title(self):
        titles = {
            "pending": "Ожидает подтверждения",
            "approved": "Подтверждён",
            "rejected": "Отклонён",
            "cancelled": "Отменён",
            "executing": "Выполняется",
            "completed": "Завершён",
            "failed": "Ошибка выполнения",
            "reconciliation_required": (
                "Требуется проверка"
            ),
        }

        return titles.get(
            self.status,
            "Неизвестный статус"
        )

    @property
    def origin_title(self):
        titles = {
            "manual": "Ручной запрос",
            "recommendation": "Рекомендация аналитики",
            "retention": "Правило хранения",
        }

        return titles.get(
            self.origin,
            "Неизвестный источник"
        )

    @property
    def is_pending(self):
        return self.status == "pending"

    @property
    def is_approved(self):
        return self.status == "approved"

    @property
    def is_completed(self):
        return self.status == "completed"

    @property
    def is_active(self):
        return self.status in (
            "pending",
            "approved",
            "executing",
            "reconciliation_required"
        )

    @property
    def is_terminal(self):
        return self.status in (
            "completed",
            "rejected",
            "cancelled",
            "failed"
        )

    @property
    def size_kb(self):
        return self.size_bytes / 1024

    @property
    def size_mb(self):
        return self.size_bytes / (1024 ** 2)

    def __repr__(self):
        return (
            f"<LifecycleRequest {self.id}: "
            f"{self.action}, {self.status}>"
        )