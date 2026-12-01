from typing import Any, Optional

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.context import get_request_id
from app.models.audit import AuditLog


def record_audit(
    db: Session,
    request: Optional[Request],
    action: str,
    target_type: str = "",
    target_id: str = "",
    project_id: Optional[str] = None,
    summary: Optional[dict[str, Any]] = None,
    result: str = "success",
    commit: bool = False,
) -> AuditLog:
    """记录审计事件。绝不记录密码、Token 等敏感凭证。"""
    user = getattr(request.state, "user", None) if request else None
    entry = AuditLog(
        actor_id=getattr(user, "id", None),
        actor_name=str(getattr(user, "username", "system") if user else "system")[:150],
        action=str(action)[:100],
        target_type=str(target_type or "")[:100],
        target_id=str(target_id or "")[:150],
        project_id=project_id,
        request_id=str(get_request_id() or "-")[:128],
        result=result,
        summary=summary or {},
        ip=str(getattr(request.client, "host", "") if request and request.client else "")[:64],
    )
    db.add(entry)
    if commit:
        db.commit()
    return entry
