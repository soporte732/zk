"""Door control, live state, auxiliary outputs, and door configuration endpoints."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.database import db_cursor, rows_to_dicts

router = APIRouter(prefix="/api/doors", tags=["doors"])


class OpenDoorRequest(BaseModel):
    duration: int = Field(default=5, ge=0, le=255)


class NormalOpenRequest(BaseModel):
    enable: bool


class DoorSettingsUpdate(BaseModel):
    name: Optional[str] = None
    sensor_type: Optional[int] = Field(default=None, ge=0, le=2)
    lock_drive_time: Optional[int] = Field(default=None, ge=0, le=255)
    door_alarm_timeout: Optional[int] = Field(default=None, ge=0, le=255)
    verify_type: Optional[int] = None
    valid_tz: Optional[int] = None
    keep_open_tz: Optional[int] = None
    close_and_lock: Optional[int] = None


@router.get("")
def list_doors(request: Request, _user: str = Depends(get_current_user)):
    panel = request.app.state.panel
    with db_cursor() as cur:
        doors = rows_to_dicts(cur.execute("SELECT * FROM doors ORDER BY door_id").fetchall())
    for d in doors:
        d["live_state"] = panel._door_states.get(d["door_id"], {})
    return {"doors": doors}


@router.post("/{door_id}/open")
def open_door(
    door_id: int,
    body: OpenDoorRequest,
    request: Request,
    _user: str = Depends(get_current_user),
):
    if door_id not in (1, 2, 3, 4):
        raise HTTPException(status_code=400, detail="door_id debe estar entre 1 y 4")
    try:
        request.app.state.panel.open_door(door_id, body.duration)
        return {"ok": True, "door_id": door_id, "duration": body.duration}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error al abrir puerta {door_id}: {exc}")


@router.post("/{door_id}/normal-open")
def normal_open_door(
    door_id: int,
    body: NormalOpenRequest,
    request: Request,
    _user: str = Depends(get_current_user),
):
    if door_id not in (1, 2, 3, 4):
        raise HTTPException(status_code=400, detail="door_id debe estar entre 1 y 4")
    try:
        request.app.state.panel.set_normal_open(door_id, body.enable)
        return {"ok": True, "door_id": door_id, "normal_open": body.enable}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error cambiando modo Normal Abierto: {exc}")


@router.post("/cancel-alarm")
def cancel_alarm(request: Request, _user: str = Depends(get_current_user)):
    try:
        request.app.state.panel.cancel_alarm()
        return {"ok": True, "message": "Alarma cancelada"}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error al cancelar alarma: {exc}")


@router.post("/aux/{aux_id}")
def trigger_aux(
    aux_id: int,
    body: OpenDoorRequest,
    request: Request,
    _user: str = Depends(get_current_user),
):
    if aux_id not in (1, 2, 3, 4):
        raise HTTPException(status_code=400, detail="aux_id debe estar entre 1 y 4")
    try:
        request.app.state.panel.control_aux_output(aux_id, body.duration)
        return {"ok": True, "aux_id": aux_id, "duration": body.duration}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error en salida auxiliar {aux_id}: {exc}")


@router.put("/{door_id}/settings")
def update_door(
    door_id: int,
    body: DoorSettingsUpdate,
    request: Request,
    _user: str = Depends(get_current_user),
):
    if door_id not in (1, 2, 3, 4):
        raise HTTPException(status_code=400, detail="door_id debe estar entre 1 y 4")

    panel_fields = body.model_dump(exclude={"name"}, exclude_none=True)
    panel_warning = None
    if panel_fields:
        try:
            request.app.state.panel.update_door_settings(door_id, panel_fields)
        except Exception as exc:
            panel_warning = f"Guardado localmente, pero el panel reportó: {exc}"

    with db_cursor() as cur:
        updates = body.model_dump(exclude_none=True)
        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
            cur.execute(
                f"UPDATE doors SET {set_clause} WHERE door_id = ?",
                (*updates.values(), door_id),
            )
        row = cur.execute("SELECT * FROM doors WHERE door_id = ?", (door_id,)).fetchone()

    return {"ok": True, "door": dict(row), "warning": panel_warning}
