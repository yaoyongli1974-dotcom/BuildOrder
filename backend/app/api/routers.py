from fastapi import APIRouter

from app.api import (
    auth, projects, structures, templates, documents, exports, attachments,
    audit as audit_router, reviews, migration_jobs, organizations,
    storage as storage_router, ops, product, billing, commerce, ai_governance,
)

api_router = APIRouter()
for module in (
    auth, projects, structures, templates, documents, exports, attachments,
    audit_router, reviews, migration_jobs, organizations, storage_router, ops,
    product, billing, commerce, ai_governance,
):
    api_router.include_router(module.router)
