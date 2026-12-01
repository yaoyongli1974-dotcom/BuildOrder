from fastapi import APIRouter

from app.api import auth, projects, structures, templates, documents, exports, attachments, audit as audit_router

api_router = APIRouter()
for module in (auth, projects, structures, templates, documents, exports, attachments, audit_router):
    api_router.include_router(module.router)
