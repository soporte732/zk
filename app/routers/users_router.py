"""Users, cards, access privileges, and fingerprint template management."""

import base64
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.database import (
    db_cursor,
    door_list_to_mask,
    door_mask_to_list,
    now_iso,
    rows_to_dicts,
)

router = APIRouter(prefix="/api/users", tags=["users"])


class UserUpsert(BaseModel):
    pin: str = Field(..., min_length=1, max_length=24)
    name: str = ""
    card_no: int = 0
    password: str = ""
    group_id: int = 0
    start_time: int = 0
    end_time: int = 0
    super_authorize: int = 0
    department: str = ""
    notes: str = ""
    is_active: bool = True
    doors: list[int] = Field(default_factory=lambda: [1, 2, 3, 4])
    timezone_id: int = 1
    level_ids: Optional[list[int]] = None
    push_to_panel: bool = True


class UserStatusUpdate(BaseModel):
    is_active: bool
    push_to_panel: bool = True


class FingerprintUpsert(BaseModel):
    finger_id: int = Field(..., ge=0, le=9)
    template_b64: str = Field(..., min_length=10)
    valid: int = 1
    push_to_panel: bool = True


@router.get("")
def list_users(
    q: Optional[str] = Query(default=None),
    status: str = Query(default="all"),
    _user: str = Depends(get_current_user),
):
    with db_cursor() as cur:
        active_count = cur.execute("SELECT COUNT(*) FROM users WHERE is_active = 1").fetchone()[0]
        inactive_count = cur.execute("SELECT COUNT(*) FROM users WHERE is_active = 0").fetchone()[0]

        clauses = []
        params: list = []
        if q and q.strip():
            like = f"%{q.strip()}%"
            clauses.append("(pin LIKE ? OR name LIKE ? OR CAST(card_no AS TEXT) LIKE ? OR department LIKE ?)")
            params.extend([like, like, like, like])
        if status == "active":
            clauses.append("is_active = 1")
        elif status == "inactive":
            clauses.append("is_active = 0")

        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        users = rows_to_dicts(
            cur.execute(
                f"SELECT * FROM users{where} ORDER BY CAST(pin AS INTEGER), pin",
                params,
            ).fetchall()
        )

        auths = rows_to_dicts(cur.execute("SELECT * FROM authorizations").fetchall())
        user_lvls = rows_to_dicts(
            cur.execute(
                """
                SELECT ual.pin, al.id, al.name
                FROM user_access_levels ual
                JOIN access_levels al ON al.id = ual.level_id
                ORDER BY al.id
                """
            ).fetchall()
        )
        fps = rows_to_dicts(
            cur.execute(
                "SELECT pin, finger_id, valid, template_size, updated_at FROM fingerprints ORDER BY finger_id"
            ).fetchall()
        )

    auth_by_pin: dict[str, list[dict]] = {}
    for a in auths:
        auth_by_pin.setdefault(a["pin"], []).append({
            "timezone_id": a["timezone_id"],
            "door_mask": a["door_mask"],
            "doors": door_mask_to_list(a["door_mask"]),
        })

    lvls_by_pin: dict[str, list[dict]] = {}
    for ul in user_lvls:
        lvls_by_pin.setdefault(ul["pin"], []).append({"id": ul["id"], "name": ul["name"]})

    fp_by_pin: dict[str, list[dict]] = {}
    for f in fps:
        fp_by_pin.setdefault(f["pin"], []).append(f)

    for u in users:
        u["is_active"] = bool(u.get("is_active", 1))
        u["authorizations"] = auth_by_pin.get(u["pin"], [])
        u["levels"] = lvls_by_pin.get(u["pin"], [])
        u["level_ids"] = [l["id"] for l in u["levels"]]
        u["fingerprints"] = fp_by_pin.get(u["pin"], [])
        u["fingerprint_count"] = len(u["fingerprints"])

    return {
        "users": users,
        "total": len(users),
        "active_count": active_count,
        "inactive_count": inactive_count,
        "all_count": active_count + inactive_count,
    }


@router.post("")
def upsert_user(
    body: UserUpsert,
    request: Request,
    _user: str = Depends(get_current_user),
):
    ts = now_iso()
    door_mask = door_list_to_mask(body.doors)

    with db_cursor() as cur:
        existing = cur.execute("SELECT uid FROM users WHERE pin = ?", (body.pin,)).fetchone()
        if existing:
            uid = existing["uid"]
        else:
            max_uid = cur.execute("SELECT COALESCE(MAX(uid), 0) FROM users").fetchone()[0]
            uid = max_uid + 1

        cur.execute(
            """
            INSERT INTO users (
                pin, uid, name, card_no, password, group_id,
                start_time, end_time, super_authorize, department, notes, is_active, synced_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(pin) DO UPDATE SET
                name=excluded.name,
                card_no=excluded.card_no,
                password=excluded.password,
                group_id=excluded.group_id,
                start_time=excluded.start_time,
                end_time=excluded.end_time,
                super_authorize=excluded.super_authorize,
                department=excluded.department,
                notes=excluded.notes,
                is_active=excluded.is_active,
                synced_at=excluded.synced_at
            """,
            (
                body.pin,
                uid,
                body.name.strip(),
                body.card_no,
                body.password.strip(),
                body.group_id,
                body.start_time,
                body.end_time,
                body.super_authorize,
                body.department.strip(),
                body.notes.strip(),
                1 if body.is_active else 0,
                ts,
            ),
        )

        if body.level_ids is not None:
            cur.execute("DELETE FROM user_access_levels WHERE pin = ?", (body.pin,))
            for lid in body.level_ids:
                cur.execute(
                    "INSERT OR IGNORE INTO user_access_levels (pin, level_id) VALUES (?, ?)",
                    (body.pin, int(lid)),
                )
            # Recompute authorizations from assigned access levels
            rows = cur.execute(
                """
                SELECT al.timezone_id, al.door_mask
                FROM user_access_levels ual
                JOIN access_levels al ON al.id = ual.level_id
                WHERE ual.pin = ?
                """,
                (body.pin,),
            ).fetchall()
            merged: dict[int, int] = {}
            for r in rows:
                tz = int(r["timezone_id"])
                merged[tz] = merged.get(tz, 0) | int(r["door_mask"])
            cur.execute("DELETE FROM authorizations WHERE pin = ?", (body.pin,))
            auth_records_to_push = []
            for tz, mask in merged.items():
                if mask > 0:
                    cur.execute(
                        "INSERT INTO authorizations (pin, timezone_id, door_mask) VALUES (?, ?, ?)",
                        (body.pin, tz, mask),
                    )
                    auth_records_to_push.append({
                        "Pin": body.pin,
                        "AuthorizeTimezoneId": tz,
                        "AuthorizeDoorId": mask,
                    })
        else:
            cur.execute("DELETE FROM authorizations WHERE pin = ?", (body.pin,))
            auth_records_to_push = []
            if door_mask > 0:
                cur.execute(
                    "INSERT INTO authorizations (pin, timezone_id, door_mask) VALUES (?, ?, ?)",
                    (body.pin, body.timezone_id, door_mask),
                )
                auth_records_to_push.append({
                    "Pin": body.pin,
                    "AuthorizeTimezoneId": body.timezone_id,
                    "AuthorizeDoorId": door_mask,
                })

    panel_warning = None
    if body.push_to_panel:
        panel = request.app.state.panel
        try:
            panel.set_table_records(
                "user",
                [{
                    "UID": uid,
                    "CardNo": body.card_no,
                    "Pin": body.pin,
                    "Password": body.password.strip(),
                    "Group": body.group_id,
                    "StartTime": body.start_time,
                    "EndTime": body.end_time,
                    "Name": body.name.strip(),
                    "SuperAuthorize": body.super_authorize,
                }],
            )
            if body.is_active:
                if auth_records_to_push:
                    panel.set_table_records("userauthorize", auth_records_to_push)
            else:
                try:
                    panel.delete_table_record("userauthorize", {"Pin": body.pin})
                except Exception:
                    pass
        except Exception as exc:
            panel_warning = f"Usuario guardado en BD local, pero al enviar al panel falló: {exc}"

    return {"ok": True, "pin": body.pin, "uid": uid, "is_active": body.is_active, "warning": panel_warning}


@router.patch("/{pin}/status")
def set_user_status(
    pin: str,
    body: UserStatusUpdate,
    request: Request,
    _user: str = Depends(get_current_user),
):
    with db_cursor() as cur:
        user_row = cur.execute("SELECT pin FROM users WHERE pin = ?", (pin,)).fetchone()
        if not user_row:
            raise HTTPException(status_code=404, detail=f"Usuario PIN {pin} no existe")
        cur.execute(
            "UPDATE users SET is_active = ? WHERE pin = ?",
            (1 if body.is_active else 0, pin),
        )
        auth_rows = rows_to_dicts(
            cur.execute(
                "SELECT timezone_id, door_mask FROM authorizations WHERE pin = ?", (pin,)
            ).fetchall()
        )

    panel_warning = None
    if body.push_to_panel:
        panel = request.app.state.panel
        try:
            if body.is_active:
                recs = [
                    {
                        "Pin": pin,
                        "AuthorizeTimezoneId": int(a["timezone_id"]),
                        "AuthorizeDoorId": int(a["door_mask"]),
                    }
                    for a in auth_rows
                    if int(a["door_mask"]) > 0
                ]
                if recs:
                    panel.set_table_records("userauthorize", recs)
            else:
                panel.delete_table_record("userauthorize", {"Pin": pin})
        except Exception as exc:
            panel_warning = f"Estado cambiado localmente, pero el panel reportó: {exc}"

    return {"ok": True, "pin": pin, "is_active": body.is_active, "warning": panel_warning}


@router.delete("/{pin}")
def delete_user(
    pin: str,
    request: Request,
    delete_from_panel: bool = Query(default=True),
    _user: str = Depends(get_current_user),
):
    panel_warning = None
    if delete_from_panel:
        panel = request.app.state.panel
        try:
            panel.delete_table_record("userauthorize", {"Pin": pin})
            panel.delete_table_record("user", {"Pin": pin})
        except Exception as exc:
            panel_warning = f"Eliminado en BD local, pero el panel reportó: {exc}"

    with db_cursor() as cur:
        cur.execute("DELETE FROM authorizations WHERE pin = ?", (pin,))
        cur.execute("DELETE FROM fingerprints WHERE pin = ?", (pin,))
        cur.execute("DELETE FROM users WHERE pin = ?", (pin,))

    return {"ok": True, "pin": pin, "warning": panel_warning}


@router.get("/{pin}/fingerprints")
def list_fingerprints(pin: str, _user: str = Depends(get_current_user)):
    with db_cursor() as cur:
        fps = rows_to_dicts(
            cur.execute(
                "SELECT * FROM fingerprints WHERE pin = ? ORDER BY finger_id", (pin,)
            ).fetchall()
        )
    return {"pin": pin, "fingerprints": fps}


@router.post("/{pin}/fingerprints")
def upsert_fingerprint(
    pin: str,
    body: FingerprintUpsert,
    request: Request,
    _user: str = Depends(get_current_user),
):
    try:
        raw = base64.b64decode(body.template_b64)
    except Exception:
        raise HTTPException(status_code=400, detail="template_b64 no es Base64 válido")

    ts = now_iso()
    with db_cursor() as cur:
        user_row = cur.execute("SELECT uid FROM users WHERE pin = ?", (pin,)).fetchone()
        if not user_row:
            raise HTTPException(status_code=404, detail=f"Usuario PIN {pin} no existe")
        uid = user_row["uid"]
        cur.execute(
            """
            INSERT INTO fingerprints (pin, finger_id, valid, template_b64, template_size, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(pin, finger_id) DO UPDATE SET
                valid=excluded.valid,
                template_b64=excluded.template_b64,
                template_size=excluded.template_size,
                updated_at=excluded.updated_at
            """,
            (pin, body.finger_id, body.valid, body.template_b64, len(raw), ts),
        )

    panel_warning = None
    if body.push_to_panel:
        try:
            request.app.state.panel.set_table_records(
                "templatev10",
                [{
                    "Size": len(raw),
                    "UID": uid,
                    "Pin": pin,
                    "FingerID": body.finger_id,
                    "Valid": body.valid,
                    "Template": raw,
                    "Resverd": 0,
                    "EndTag": 0,
                }],
            )
        except Exception as exc:
            panel_warning = (
                f"Huella guardada en SQLite (respaldo local). "
                f"Nota al enviar al panel: {exc}"
            )

    return {"ok": True, "pin": pin, "finger_id": body.finger_id, "size": len(raw), "warning": panel_warning}


@router.delete("/{pin}/fingerprints/{finger_id}")
def delete_fingerprint(
    pin: str,
    finger_id: int,
    request: Request,
    delete_from_panel: bool = Query(default=True),
    _user: str = Depends(get_current_user),
):
    panel_warning = None
    if delete_from_panel:
        try:
            request.app.state.panel.delete_table_record(
                "templatev10", {"Pin": pin, "FingerID": finger_id}
            )
        except Exception as exc:
            panel_warning = f"Eliminada en BD local, pero el panel reportó: {exc}"

    with db_cursor() as cur:
        cur.execute(
            "DELETE FROM fingerprints WHERE pin = ? AND finger_id = ?", (pin, finger_id)
        )
    return {"ok": True, "pin": pin, "finger_id": finger_id, "warning": panel_warning}
