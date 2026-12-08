
"""Журналирование пакетного архивирования."""

import json

from flask import current_app
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models import AuditLog


AUDIT_ACTION = "lifecycle_automatic_archive"


def save_automatic_archive_audit(result):
    """Сохранение итогов фактического архивирования."""

    if result["dry_run"]:
        return None

    details = {
        key: value
        for key, value in result.items()
        if key not in {"results", "audit_saved"}
    }

    details["request_results"] = [
        {
            "request_id": item["request_id"],
            "status": item["status"],
            "archive_id": item.get("archive_id"),
        }
        for item in result["results"]
    ]

    if (
        result["status"] in {
            "interrupted",
            "completed_with_errors",
        }
        or result["failed_candidates"]
        or result["reconciliation_required"]
    ):
        status = "failed"

    elif result["skipped_candidates"]:
        status = "warning"

    else:
        status = "success"

    try:
        audit = AuditLog(
            user_id=result["user_id"],
            action=AUDIT_ACTION,
            entity_type="retention_automation",
            entity_id=result["source_id"],
            details=json.dumps(
                details,
                ensure_ascii=False,
                default=str,
            ),
            status=status,
        )

        db.session.add(audit)
        db.session.commit()

        return True

    except SQLAlchemyError:
        db.session.rollback()

        current_app.logger.exception(
            "Не удалось сохранить итоги "
            "автоматического архивирования."
        )

        return False
