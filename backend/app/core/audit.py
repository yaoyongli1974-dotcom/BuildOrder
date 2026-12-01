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
        actor_name=getattr(user, "username", "system") if user else "system",
        action=action,
        target_type=target_type,
        target_id=str(target_id or ""),
        project_id=project_id,
        request_id=get_request_id(),
        result=result,
        summary=summary or {},
        ip=getattr(request.client, "host", "") if request and request.client else "",
    )
    db.add(entry)
    if commit:
        db.commit()
    return entry
