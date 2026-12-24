"""Timezones, access levels, holidays, and access authorizations."""

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.database import (
    db_cursor,
    decode_tz_int,
    door_list_to_mask,
    door_mask_to_list,
    encode_tz_int,
    now_iso,
    rows_to_dicts,
)

router = APIRouter(prefix="/api/access", tags=["access"])

DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]


def rebuild_and_sync_pins(pins: set[str], panel=None, push_to_panel: bool = True) -> Optional[str]:
    """Recompute authorizations from user_access_levels for the given pins and optionally push to panel."""
    if not pins:
        return None

    records_to_push: dict[str, list[dict[str, Any]]] = {}
    with db_cursor() as cur:
        for pin in pins:
            u_row = cur.execute("SELECT is_active FROM users WHERE pin = ?", (pin,)).fetchone()
            is_active = bool(u_row["is_active"]) if u_row else True
            rows = cur.execute(
                """
                SELECT al.timezone_id, al.door_mask
                FROM user_access_levels ual
                JOIN access_levels al ON al.id = ual.level_id
                WHERE ual.pin = ?
                """,
                (pin,),
            ).fetchall()

            merged: dict[int, int] = {}
            for r in rows:
                tz_id = int(r["timezone_id"])
                merged[tz_id] = merged.get(tz_id, 0) | int(r["door_mask"])

            cur.execute("DELETE FROM authorizations WHERE pin = ?", (pin,))
            pin_recs = []
            for tz_id, mask in merged.items():
                if mask > 0:
                    cur.execute(
                        "INSERT INTO authorizations (pin, timezone_id, door_mask) VALUES (?, ?, ?)",
                        (pin, tz_id, mask),
                    )
                    if is_active:
                        pin_recs.append({
                            "Pin": pin,
                            "AuthorizeTimezoneId": tz_id,
                            "AuthorizeDoorId": mask,
                        })
            records_to_push[pin] = pin_recs

    if not push_to_panel or panel is None:
        return None

    errors = []
    for pin, recs in records_to_push.items():
        try:
            try:
                panel.delete_table_record("userauthorize", {"Pin": pin})
            except Exception:
                pass
            if recs:
                panel.set_table_records("userauthorize", recs)
        except Exception as exc:
            errors.append(f"PIN {pin}: {exc}")

    if errors:
        return "Guardado localmente, pero hubo errores al sincronizar al panel: " + "; ".join(errors[:3])
    return None


class AccessLevelUpsert(BaseModel):
    id: Optional[int] = None
    name: str = Field(..., min_length=1, max_length=80)
    timezone_id: int = Field(default=1, ge=1, le=50)
    doors: list[int] = Field(default_factory=lambda: [1, 2, 3, 4])
    description: str = ""
    push_to_panel: bool = True


class AccessLevelAssign(BaseModel):
    pins: list[str] = Field(default_factory=list)
    push_to_panel: bool = True


@router.get("/levels")
def list_access_levels(_user: str = Depends(get_current_user)):
    with db_cursor() as cur:
        levels = rows_to_dicts(
            cur.execute("SELECT * FROM access_levels ORDER BY id").fetchall()
        )
        tz_map = {
            r["timezone_id"]: r["name"]
            for r in cur.execute("SELECT timezone_id, name FROM timezones").fetchall()
        }
        links = rows_to_dicts(
            cur.execute(
                """
                SELECT ual.level_id, ual.pin, COALESCE(u.name, '') AS name
                FROM user_access_levels ual
                LEFT JOIN users u ON u.pin = ual.pin
                ORDER BY CAST(ual.pin AS INTEGER), ual.pin
                """
            ).fetchall()
        )

    users_by_level: dict[int, list[dict[str, str]]] = {}
    for lk in links:
        users_by_level.setdefault(lk["level_id"], []).append({
            "pin": lk["pin"],
            "name": lk["name"],
        })

    for lvl in levels:
        lvl["doors"] = door_mask_to_list(lvl["door_mask"])
        lvl["timezone_name"] = tz_map.get(lvl["timezone_id"], f"Horario #{lvl['timezone_id']}")
        assigned = users_by_level.get(lvl["id"], [])
        lvl["users"] = assigned
        lvl["pins"] = [u["pin"] for u in assigned]
        lvl["user_count"] = len(assigned)

    return {"levels": levels}


@router.post("/levels")
def upsert_access_level(
    body: AccessLevelUpsert,
    request: Request,
    _user: str = Depends(get_current_user),
):
    door_mask = door_list_to_mask(body.doors)
    if door_mask <= 0:
        raise HTTPException(status_code=400, detail="Selecciona al menos una puerta (1–4)")

    affected_pins: set[str] = set()
    with db_cursor() as cur:
        if body.id:
            existing = cur.execute(
                "SELECT id FROM access_levels WHERE id = ?", (body.id,)
            ).fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail="Nivel de acceso no encontrado")
            cur.execute(
                """
                UPDATE access_levels
                SET name = ?, timezone_id = ?, door_mask = ?, description = ?
                WHERE id = ?
                """,
                (body.name.strip(), body.timezone_id, door_mask, body.description.strip(), body.id),
            )
            level_id = body.id
            affected_pins = {
                r["pin"]
                for r in cur.execute(
                    "SELECT pin FROM user_access_levels WHERE level_id = ?", (level_id,)
                ).fetchall()
            }
        else:
            try:
                cur.execute(
                    """
                    INSERT INTO access_levels (name, timezone_id, door_mask, description, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        body.name.strip(),
                        body.timezone_id,
                        door_mask,
                        body.description.strip(),
                        now_iso(),
                    ),
                )
                level_id = cur.lastrowid
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Ya existe un nivel con ese nombre ({exc})")

    warning = rebuild_and_sync_pins(affected_pins, request.app.state.panel, body.push_to_panel)
    return {"ok": True, "id": level_id, "affected_users": len(affected_pins), "warning": warning}


@router.post("/levels/{level_id}/assign")
def assign_users_to_level(
    level_id: int,
    body: AccessLevelAssign,
    request: Request,
    _user: str = Depends(get_current_user),
):
    new_pins = {str(p).strip() for p in body.pins if str(p).strip()}
    with db_cursor() as cur:
        lvl = cur.execute("SELECT id FROM access_levels WHERE id = ?", (level_id,)).fetchone()
        if not lvl:
            raise HTTPException(status_code=404, detail="Nivel de acceso no encontrado")
        old_pins = {
            r["pin"]
            for r in cur.execute(
                "SELECT pin FROM user_access_levels WHERE level_id = ?", (level_id,)
            ).fetchall()
        }
        cur.execute("DELETE FROM user_access_levels WHERE level_id = ?", (level_id,))
        for pin in new_pins:
            cur.execute(
                "INSERT OR IGNORE INTO user_access_levels (pin, level_id) VALUES (?, ?)",
                (pin, level_id),
            )

    affected = old_pins | new_pins
    warning = rebuild_and_sync_pins(affected, request.app.state.panel, body.push_to_panel)
    return {"ok": True, "level_id": level_id, "assigned_count": len(new_pins), "warning": warning}


@router.delete("/levels/{level_id}")
def delete_access_level(
    level_id: int,
    request: Request,
    _user: str = Depends(get_current_user),
):
    with db_cursor() as cur:
        lvl = cur.execute("SELECT id FROM access_levels WHERE id = ?", (level_id,)).fetchone()
        if not lvl:
            raise HTTPException(status_code=404, detail="Nivel de acceso no encontrado")
        affected = {
            r["pin"]
            for r in cur.execute(
                "SELECT pin FROM user_access_levels WHERE level_id = ?", (level_id,)
            ).fetchall()
        }
        cur.execute("DELETE FROM access_levels WHERE id = ?", (level_id,))

    warning = rebuild_and_sync_pins(affected, request.app.state.panel, True)
    return {"ok": True, "id": level_id, "affected_users": len(affected), "warning": warning}


class DaySlot(BaseModel):
    start: str = "00:00"
    end: str = "23:59"
    enabled: bool = True


class TimezoneUpsert(BaseModel):
    timezone_id: int = Field(..., ge=1, le=50)
    name: str = ""
    days: dict[str, list[DaySlot]]
    push_to_panel: bool = True


@router.get("/timezones")
def list_timezones(_user: str = Depends(get_current_user)):
    with db_cursor() as cur:
        rows = rows_to_dicts(cur.execute("SELECT * FROM timezones ORDER BY timezone_id").fetchall())

    result = []
    for r in rows:
        raw_sched = json.loads(r["schedule_json"])
        decoded_days: dict[str, list[dict[str, Any]]] = {}
        for d in DAYS:
            decoded_days[d] = [
                decode_tz_int(raw_sched.get(f"{d}Time{slot}", 0)) for slot in (1, 2, 3)
            ]
        result.append({
            "timezone_id": r["timezone_id"],
            "name": r["name"],
            "days": decoded_days,
            "synced_at": r["synced_at"],
        })
    return {"timezones": result}


@router.post("/timezones")
def upsert_timezone(
    body: TimezoneUpsert,
    request: Request,
    _user: str = Depends(get_current_user),
):
    raw_sched: dict[str, int] = {}
    for d in DAYS:
        slots = body.days.get(d, [])
        for idx in range(3):
            if idx < len(slots):
                s = slots[idx]
                raw_sched[f"{d}Time{idx + 1}"] = encode_tz_int(s.start, s.end, s.enabled)
            else:
                raw_sched[f"{d}Time{idx + 1}"] = 0
    for h in (1, 2, 3):
        for slot in (1, 2, 3):
            raw_sched[f"Hol{h}Time{slot}"] = 0

    ts = now_iso()
    tz_name = body.name.strip() or f"Horario #{body.timezone_id}"
    with db_cursor() as cur:
        cur.execute(
            """
            INSERT INTO timezones (timezone_id, name, schedule_json, synced_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(timezone_id) DO UPDATE SET
                name=excluded.name,
                schedule_json=excluded.schedule_json,
                synced_at=excluded.synced_at
            """,
            (body.timezone_id, tz_name, json.dumps(raw_sched), ts),
        )

    panel_warning = None
    if body.push_to_panel:
        try:
            record = {"TimezoneId": body.timezone_id, **raw_sched}
            request.app.state.panel.set_table_records("timezone", [record])
        except Exception as exc:
            panel_warning = f"Horario guardado en BD local, pero al enviar al panel falló: {exc}"

    return {"ok": True, "timezone_id": body.timezone_id, "warning": panel_warning}


@router.get("/holidays")
def list_holidays(_user: str = Depends(get_current_user)):
    with db_cursor() as cur:
        rows = rows_to_dicts(cur.execute("SELECT * FROM holidays ORDER BY holiday_date").fetchall())
    return {"holidays": rows}
