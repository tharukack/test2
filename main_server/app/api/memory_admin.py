from __future__ import annotations

import hmac
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Header, HTTPException, Request, Response, status

from app.core.config import Config
from app.db.pool import get_pool
from app.services.memory_service import (
    block_patient_for_deletion,
    confirm_patient_deleted,
    internal_client_allowed,
    memory_service,
    request_turn_deletion,
)


router = APIRouter(prefix="/internal/memory", tags=["internal-memory"])
config = Config()


def _authorize(request: Request, authorization: Optional[str]) -> None:
    expected = config.MEMORY_INTERNAL_API_KEY
    supplied = ""
    if authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer":
            supplied = value.strip()
    if not expected or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    client_host = request.client.host if request.client else None
    if not internal_client_allowed(client_host, config.MEMORY_INTERNAL_ALLOWED_CIDRS):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Network not allowed")


async def _state(patient_id: str) -> Optional[dict[str, Any]]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT patient_id, bank_id, status, enrollment_end_date, retention_until,
                   deletion_requested_at, deleted_at
            FROM memory_patient_state WHERE patient_id=$1
            """,
            patient_id,
        )
    return dict(row) if row else None


async def _cancel_patient_operations(patient_id: str, bank_id: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        operation_ids = await conn.fetch(
            "SELECT operation_id FROM memory_outbox WHERE patient_id=$1",
            patient_id,
        )
    for operation in operation_ids:
        try:
            await memory_service.cancel_operation(bank_id, str(operation["operation_id"]))
        except Exception:
            # Completed/unknown operations are harmless; deleting the bank is authoritative.
            pass


def _safe_memories(payload: Any) -> list[dict[str, Any]]:
    if hasattr(payload, "to_dict"):
        payload = payload.to_dict()
    elif hasattr(payload, "model_dump"):
        payload = payload.model_dump()
    if isinstance(payload, dict):
        values = payload.get("items") or payload.get("memories") or payload.get("results") or []
    elif isinstance(payload, list):
        values = payload
    else:
        values = []
    output = []
    for item in values:
        if hasattr(item, "to_dict"):
            item = item.to_dict()
        if not isinstance(item, dict):
            continue
        output.append({
            "memory_id": item.get("id") or item.get("memory_id"),
            "fact": item.get("text") or item.get("content") or item.get("fact"),
            "event_time": item.get("timestamp") or item.get("event_time") or item.get("event_date"),
            "type": item.get("type") or item.get("memory_type"),
            "provenance": item.get("metadata") if isinstance(item.get("metadata"), dict) else {},
        })
    return output


@router.get("/patients/{patient_id}")
async def get_patient_memories(
    patient_id: str,
    request: Request,
    authorization: Optional[str] = Header(default=None),
):
    _authorize(request, authorization)
    state_row = await _state(patient_id)
    if state_row is None:
        raise HTTPException(status_code=404, detail="Memory patient not found")
    if state_row["status"] in ("deletion_pending", "deleted"):
        return {"status": state_row["status"], "memories": []}
    payload = await memory_service.list_memories(state_row["bank_id"])
    return {"status": state_row["status"], "memories": _safe_memories(payload)}


@router.delete("/patients/{patient_id}/turns/{turn_id}")
async def delete_patient_turn_memory(
    patient_id: str,
    turn_id: uuid.UUID,
    request: Request,
    authorization: Optional[str] = Header(default=None),
):
    _authorize(request, authorization)
    row = await request_turn_deletion(patient_id, turn_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Memory turn not found")
    try:
        try:
            await memory_service.cancel_operation(row["bank_id"], str(row["operation_id"]))
        except Exception:
            pass
        await memory_service.delete_document(row["bank_id"], row["document_id"])
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE memory_outbox SET status='cancelled', updated_at=NOW() WHERE turn_id=$1",
                turn_id,
            )
        return Response(status_code=204)
    except Exception:
        return Response(status_code=202)


@router.delete("/patients/{patient_id}")
async def delete_patient_memory(
    patient_id: str,
    request: Request,
    authorization: Optional[str] = Header(default=None),
):
    _authorize(request, authorization)
    row = await block_patient_for_deletion(patient_id)
    if row is None:
        raise HTTPException(status_code=503, detail="Memory bank secret is not configured")
    try:
        await _cancel_patient_operations(patient_id, row["bank_id"])
        await memory_service.delete_bank(row["bank_id"])
        await confirm_patient_deleted(patient_id)
        return Response(status_code=204)
    except Exception:
        # Logical access is already blocked. The dispatcher retries physical deletion.
        return Response(status_code=202)
