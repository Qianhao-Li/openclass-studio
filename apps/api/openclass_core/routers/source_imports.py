"""Scope-checked admission and recovery for source imports."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from openclass_core.models import UserView
from openclass_core.studio_dependencies import current_user
from openclass_core.services.google_sources.presentation import public_source
from openclass_core.services.source_import_receipts import ImportReceipts, digest
from openclass_core.services.source_ingestion_service import source_ingestion_service
from openclass_core.services.source_package_access import require_source_package

router = APIRouter()
HEADERS = {"Cache-Control": "private, no-store"}


def receipts(request: Request, owner, package_id):
    return ImportReceipts(owner, package_id, session=request.path_params.get("learning_session_id", ""))


def response(ticket):
    return JSONResponse(ticket, status_code=202 if ticket["state"] in {"queued", "running"} else 200,
                        headers=HEADERS)


def linked(ticket, owner, package_id):
    source_id = ticket.get("source_id")
    if source_id:
        source = source_ingestion_service.store.get_source(
            owner_user_id=owner, package_id=package_id, source_id=source_id)
        if source is None:
            return {**ticket, "state": "removed"}
        ticket = {**ticket, "source": public_source(source_ingestion_service._attach_job(source)).model_dump(mode="json")}
    return ticket


@router.get("/api/packages/{package_id}/source-imports")
def pending(package_id: str, request: Request, before: float = 1e15, user: UserView = Depends(current_user), before_id: str = ""):
    require_source_package(user.id, package_id)
    return JSONResponse(receipts(request, user.id, package_id).pending(before, before_id), headers=HEADERS)


@router.get("/api/packages/{package_id}/source-imports/{request_id}")
def lookup(package_id: str, request_id: str, request: Request, user: UserView = Depends(current_user)):
    require_source_package(user.id, package_id)
    return response(linked(receipts(request, user.id, package_id).get(request_id), user.id, package_id))


class Control(BaseModel):
    attempt: int = Field(gt=0)


@router.post("/api/packages/{package_id}/source-imports/{request_id}/cancel")
def cancel(package_id: str, request_id: str, request: Request, control: Control, user: UserView = Depends(current_user)):
    require_source_package(user.id, package_id)
    return response(receipts(request, user.id, package_id).cancel(request_id, control.attempt))


def accept_link(ledger, request_id, retry_attempt, *, service, manager, owner, package, uri, title, model, connection):
    ticket, fresh = ledger.reserve(request_id, "link", [uri, title, connection,
        model.model_dump(mode="json") if model else None], retry_attempt=retry_attempt)
    if fresh:
        def work():
            current = require_source_package(owner, package.id)
            source, process = service.submit_url_import(
                owner_user_id=owner, package=current, source_uri=uri, title=title,
                catalog_model=model, connection_id=connection, request_id=digest([ledger.scope, request_id]),
            )
            if process:
                manager.submit(owner_user_id=owner, package_id=current.id, source_id=source.id)
            return {"source_id": source.id}
        ledger.dispatch(ticket, work)
    return response(linked(ticket, owner, package.id))


def accept_file(ledger, request_id, retry_attempt, content_hash, *, service, manager, **payload):
    model = payload["catalog_model"]
    owner, package = payload["owner_user_id"], payload["package"]
    ticket, fresh = ledger.reserve(request_id, "file", [content_hash, payload["file_name"],
        payload["mime_type"], payload["title"], model.model_dump(mode="json") if model else None],
        retry_attempt=retry_attempt)
    if fresh:
        def work():
            queued = service.queue_file_source(**payload)
            if queued.status == "queued":
                manager.submit(owner_user_id=owner, package_id=queued.package_id, source_id=queued.id)
            return {"source_id": queued.id}
        ledger.run(ticket, work)
        ticket = ledger.get(request_id)
    return response(linked(ticket, owner, package.id))


@router.get("/api/packages/{package_id}/source-library-revision")
def library_revision(package_id: str, user: UserView = Depends(current_user)):
    require_source_package(user.id, package_id)
    stamp = source_ingestion_service.store.library_revision(user.id)
    return JSONResponse({"revision": stamp}, headers=HEADERS)


class StatusBatch(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)


@router.post("/api/packages/{package_id}/source-imports/status")
def status_batch(package_id: str, payload: StatusBatch, user: UserView = Depends(current_user)):
    require_source_package(user.id, package_id)
    sources = source_ingestion_service.list_sources(
        owner_user_id=user.id, package_id=package_id, ids=payload.ids,
    )
    return JSONResponse([public_source(row).model_dump(mode="json") for row in sources], headers=HEADERS)
