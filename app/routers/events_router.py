"""Event history, CSV export, and real-time Server-Sent Events (SSE) stream."""

import asyncio
import csv
import io
import json
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from app.auth import get_current_user
from app.database import db_cursor, rows_to_dicts

router = APIRouter(prefix="/api/events", tags=["events"])


def _build_event_query(
    q: Optional[str], door_id: Optional[int], date_from: Optional[str], date_to: Optional[str]
) -> tuple[str, list]:
    clauses = []
    params = []
    if q:
        like = f"%{q.strip()}%"
        clauses.append("(pin LIKE ? OR user_name LIKE ? OR card_no LIKE ? OR event_label LIKE ?)")
        params.extend([like, like, like, like])
    if door_id is not None and door_id > 0:
        clauses.append("door_id = ?")
        params.append(door_id)
    if date_from:
        clauses.append("event_time >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("event_time <= ?")
        params.append(date_to + " 23:59:59" if len(date_to) == 10 else date_to)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


@router.get("")
def list_events(
    q: Optional[str] = Query(default=None),
    door_id: Optional[int] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    _user: str = Depends(get_current_user),
):
    where, params = _build_event_query(q, door_id, date_from, date_to)
    with db_cursor() as cur:
        total = cur.execute(f"SELECT COUNT(*) FROM events{where}", params).fetchone()[0]
        rows = rows_to_dicts(
            cur.execute(
                f"SELECT * FROM events{where} ORDER BY id DESC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        )
    return {"events": rows, "total": total, "limit": limit, "offset": offset}


@router.get("/export.csv")
def export_events_csv(
    q: Optional[str] = Query(default=None),
    door_id: Optional[int] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    _user: str = Depends(get_current_user),
):
    where, params = _build_event_query(q, door_id, date_from, date_to)
    with db_cursor() as cur:
        rows = rows_to_dicts(
            cur.execute(f"SELECT * FROM events{where} ORDER BY id DESC LIMIT 10000", params).fetchall()
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "ID", "Fecha/Hora", "PIN", "Usuario", "Tarjeta", "Puerta",
        "Evento", "Verificación", "Dirección",
    ])
    for r in rows:
        writer.writerow([
            r["id"], r["event_time"], r["pin"], r["user_name"], r["card_no"],
            r["door_id"], r["event_label"], r["verify_label"], r["direction_label"],
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=zkpanel_eventos.csv"},
    )


@router.get("/stream")
async def stream_events(request: Request, _user: str = Depends(get_current_user)):
    """Server-Sent Events stream for real-time door states and access events."""
    poller = request.app.state.poller
    queue = poller.subscribe()

    async def event_generator():
        try:
            yield f"data: {json.dumps({'type': 'connected'})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            poller.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
