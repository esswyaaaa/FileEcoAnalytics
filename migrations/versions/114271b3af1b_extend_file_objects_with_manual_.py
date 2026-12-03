
"""Extend file objects with manual management metadata

Revision ID: 114271b3af1b
Revises: 0d3ef3a52b3f
Create Date: 2026-12-03 17:56:49.698336

"""

from alembic import op
import sqlalchemy as sa


# Идентификаторы миграции

revision = "114271b3af1b"
down_revision = "0d3ef3a52b3f"
branch_labels = None
depends_on = None


def upgrade():
    """Расширение таблицы объектов файловой системы."""

    with op.batch_alter_table(
        "file_objects",
        schema=None
    ) as batch_op:

        # Добавление новых полей

        batch_op.add_column(
            sa.Column(
                "origin",
                sa.String(length=20),
                server_default="automatic",
                nullable=False
            )
        )

        batch_op.add_column(
            sa.Column(
                "description",
                sa.Text(),
                nullable=True
            )
        )

        batch_op.add_column(
            sa.Column(
                "created_by_id",
                sa.Integer(),
                nullable=True
            )
        )

        batch_op.add_column(
            sa.Column(
                "updated_by_id",
                sa.Integer(),
                nullable=True
            )
        )

        batch_op.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(),
                nullable=True
            )
        )

        # Разрешение пустой даты сканирования

        batch_op.alter_column(
            "scanned_at",
            existing_type=sa.DateTime(),
            nullable=True
        )

        # Создание индексов

        batch_op.create_index(
            "ix_file_objects_created_by_id",
            ["created_by_id"],
            unique=False
        )

        batch_op.create_index(
            "ix_file_objects_origin",
            ["origin"],
            unique=False
        )

        batch_op.create_index(
            "ix_file_objects_updated_by_id",
            ["updated_by_id"],
            unique=False
        )

        # Создание именованных внешних ключей

        batch_op.create_foreign_key(
            "fk_file_objects_created_by_id",
            "users",
            ["created_by_id"],
            ["id"]
        )

        batch_op.create_foreign_key(
            "fk_file_objects_updated_by_id",
            "users",
            ["updated_by_id"],
            ["id"]
        )

        # Ограничение происхождения записи

        batch_op.create_check_constraint(
            "ck_file_object_origin",
            "origin IN ('automatic', 'manual')"
        )


def downgrade():
    """Возврат к предыдущей структуре таблицы."""

    # Заполняем пустые даты перед восстановлением
    # ограничения NOT NULL.

    op.execute(
        sa.text(
            """
            UPDATE file_objects
            SET scanned_at = COALESCE(
                updated_at,
                created_at,
                CURRENT_TIMESTAMP
            )
            WHERE scanned_at IS NULL
            """
        )
    )

    with op.batch_alter_table(
        "file_objects",
        schema=None
    ) as batch_op:

        # Удаление ограничений

        batch_op.drop_constraint(
            "ck_file_object_origin",
            type_="check"
        )

        batch_op.drop_constraint(
            "fk_file_objects_updated_by_id",
            type_="foreignkey"
        )

        batch_op.drop_constraint(
            "fk_file_objects_created_by_id",
            type_="foreignkey"
        )

        # Удаление индексов

        batch_op.drop_index(
            "ix_file_objects_updated_by_id"
        )

        batch_op.drop_index(
            "ix_file_objects_origin"
        )

        batch_op.drop_index(
            "ix_file_objects_created_by_id"
        )

        # Восстановление обязательной даты сканирования

        batch_op.alter_column(
            "scanned_at",
            existing_type=sa.DateTime(),
            nullable=False
        )

        # Удаление добавленных полей

        batch_op.drop_column("updated_at")
        batch_op.drop_column("updated_by_id")
        batch_op.drop_column("created_by_id")
        batch_op.drop_column("description")
        batch_op.drop_column("origin")
