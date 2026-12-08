from fastapi import APIRouter

from app.api import (
    auth, projects, structures, standards, processes, plans, templates, documents, exports,
    attachments, audit as audit_router, reviews, migration_jobs, organizations,
    storage as storage_router, ops, product, billing, commerce, ai_governance, assist,
    relations, completeness, quality_records, approvals, ledger, archive,
    archive_catalog, inspection_lot, form_workbench,
)

api_router = APIRouter()
for module in (
    auth, projects, structures, standards, processes, plans, templates, documents, exports,
    attachments, audit_router, reviews, migration_jobs, organizations, storage_router, ops,
    product, billing, commerce, ai_governance, relations, completeness, assist,
    quality_records, approvals, ledger, archive, archive_catalog, inspection_lot,
    form_workbench,
):
    api_router.include_router(module.router)
