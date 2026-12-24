"""Bidirectional synchronization between ZKTeco inBio460 and local SQLite database.

Supports:
- Diff / preview comparing local SQLite vs live inBio460 panel
- Pull (Device -> System) in 'merge' (safe) or 'replace' (exact mirror) mode
- Push (System -> Device) in strict dependency order:
  doors -> timezones -> holidays -> users -> userauthorize -> fingerprints
"""

from __future__ import annotations

import base64
import json
import logging
from typing import Any

from app.database import db_cursor, now_iso, rows_to_dicts
from app.driver.inbio_native import InBioManager

logger = logging.getLogger("zkpanel.sync")


def diff_system_vs_panel(panel: InBioManager) -> dict[str, Any]:
    """Compare local SQLite data against live inBio460 tables without mutating either side."""
    panel_users = {str(u.get("Pin", "")).strip(): u for u in panel.get_table("user") if str(u.get("Pin", "")).strip()}
    panel_tzs = {int(t.get("TimezoneId", 0) or 0): t for t in panel.get_table("timezone") if int(t.get("TimezoneId", 0) or 0) > 0}
    panel_auths_raw = panel.get_table("userauthorize")

    panel_auths: dict[tuple[str, int], int] = {}
    for a in panel_auths_raw:
        pin = str(a.get("Pin", "")).strip()
        tz = int(a.get("AuthorizeTimezoneId", 1) or 1)
        mask = int(a.get("AuthorizeDoorId", 0) or 0)
        if pin and mask > 0:
            panel_auths[(pin, tz)] = panel_auths.get((pin, tz), 0) | mask

    with db_cursor() as cur:
        sys_users = {r["pin"]: dict(r) for r in cur.execute("SELECT * FROM users").fetchall()}
        sys_tzs = {int(r["timezone_id"]): dict(r) for r in cur.execute("SELECT * FROM timezones").fetchall()}
        sys_auths = {
            (r["pin"], int(r["timezone_id"])): int(r["door_mask"])
            for r in cur.execute("SELECT pin, timezone_id, door_mask FROM authorizations").fetchall()
        }

    only_in_system_users = sorted(set(sys_users.keys()) - set(panel_users.keys()))
    only_in_panel_users = sorted(set(panel_users.keys()) - set(sys_users.keys()))
    modified_users = []
    for pin in sorted(set(sys_users.keys()) & set(panel_users.keys())):
        su = sys_users[pin]
        pu = panel_users[pin]
        if (
            (su["name"] or "").strip() != str(pu.get("Name", "") or "").strip()
            or int(su["card_no"] or 0) != int(pu.get("CardNo", 0) or 0)
            or (su["password"] or "").strip() != str(pu.get("Password", "") or "").strip()
        ):
            modified_users.append(pin)

    only_in_system_auths = len(set(sys_auths.keys()) - set(panel_auths.keys()))
    only_in_panel_auths = len(set(panel_auths.keys()) - set(sys_auths.keys()))
    modified_auths = sum(
        1
        for k in (set(sys_auths.keys()) & set(panel_auths.keys()))
        if sys_auths[k] != panel_auths[k]
    )

    return {
        "checked_at": now_iso(),
        "system_counts": {
            "users": len(sys_users),
            "timezones": len(sys_tzs),
            "authorizations": len(sys_auths),
        },
        "panel_counts": {
            "users": len(panel_users),
            "timezones": len(panel_tzs),
            "authorizations": len(panel_auths),
        },
        "users_diff": {
            "only_in_system": only_in_system_users,
            "only_in_panel": only_in_panel_users,
            "modified": modified_users,
        },
        "timezones_diff": {
            "only_in_system": sorted(set(sys_tzs.keys()) - set(panel_tzs.keys())),
            "only_in_panel": sorted(set(panel_tzs.keys()) - set(sys_tzs.keys())),
        },
        "authorizations_diff": {
            "only_in_system": only_in_system_auths,
            "only_in_panel": only_in_panel_auths,
            "modified": modified_auths,
        },
        "in_sync": (
            not only_in_system_users
            and not only_in_panel_users
            and not modified_users
            and only_in_system_auths == 0
            and only_in_panel_auths == 0
            and modified_auths == 0
        ),
    }


def pull_all_from_panel(panel: InBioManager, mode: str = "merge") -> dict[str, Any]:
    """Read doors, users, authorizations, timezones, and holidays from inBio460 into SQLite.

    mode:
      - 'merge': upsert from panel, keeping local metadata (departments, notes, custom level names, fingerprints)
      - 'replace': exact mirror of panel tables (removes local users not present on the panel)
    """
    ts = now_iso()
    summary: dict[str, Any] = {
        "direction": "device_to_system",
        "mode": mode,
        "synced_at": ts,
        "counts": {},
        "warnings": [],
    }

    # 1. Door settings
    try:
        doors = panel.get_door_settings()
        with db_cursor() as cur:
            for d in doors:
                cur.execute(
                    """
                    INSERT INTO doors (
                        door_id, name, sensor_type, lock_drive_time, door_alarm_timeout,
                        verify_type, valid_tz, keep_open_tz, close_and_lock
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(door_id) DO UPDATE SET
                        sensor_type=excluded.sensor_type,
                        lock_drive_time=excluded.lock_drive_time,
                        door_alarm_timeout=excluded.door_alarm_timeout,
                        verify_type=excluded.verify_type,
                        valid_tz=excluded.valid_tz,
                        keep_open_tz=excluded.keep_open_tz,
                        close_and_lock=excluded.close_and_lock
                    """,
                    (
                        d["door_id"],
                        f"Puerta {d['door_id']}",
                        d["sensor_type"],
                        d["lock_drive_time"],
                        d["door_alarm_timeout"],
                        d["verify_type"],
                        d["valid_tz"],
                        d["keep_open_tz"],
                        d["close_and_lock"],
                    ),
                )
        summary["counts"]["doors"] = len(doors)
    except Exception as exc:
        summary["warnings"].append(f"Puertas: {exc}")

    # 2. Users
    try:
        users = panel.get_table("user")
        panel_pins = set()
        with db_cursor() as cur:
            for u in users:
                pin = str(u.get("Pin", "")).strip()
                if not pin:
                    continue
                panel_pins.add(pin)
                cur.execute(
                    """
                    INSERT INTO users (
                        pin, uid, name, card_no, password, group_id,
                        start_time, end_time, super_authorize, synced_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(pin) DO UPDATE SET
                        uid=excluded.uid,
                        name=CASE WHEN excluded.name != '' THEN excluded.name ELSE users.name END,
                        card_no=excluded.card_no,
                        password=excluded.password,
                        group_id=excluded.group_id,
                        start_time=excluded.start_time,
                        end_time=excluded.end_time,
                        super_authorize=excluded.super_authorize,
                        synced_at=excluded.synced_at
                    """,
                    (
                        pin,
                        int(u.get("UID", 0) or 0),
                        str(u.get("Name", "") or "").strip(),
                        int(u.get("CardNo", 0) or 0),
                        str(u.get("Password", "") or "").strip(),
                        int(u.get("Group", 0) or 0),
                        int(u.get("StartTime", 0) or 0),
                        int(u.get("EndTime", 0) or 0),
                        int(u.get("SuperAuthorize", 0) or 0),
                        ts,
                    ),
                )
            if mode == "replace" and panel_pins:
                placeholders = ",".join("?" for _ in panel_pins)
                cur.execute(f"DELETE FROM users WHERE pin NOT IN ({placeholders})", tuple(panel_pins))
        summary["counts"]["users"] = len(panel_pins)
    except Exception as exc:
        summary["warnings"].append(f"Usuarios: {exc}")

    # 3. User authorizations + auto-populate Access Levels from existing panel rules
    try:
        auths = panel.get_table("userauthorize")
        with db_cursor() as cur:
            cur.execute("DELETE FROM authorizations")
            cur.execute("DELETE FROM user_access_levels")
            if mode == "replace":
                cur.execute("DELETE FROM access_levels")

            merged: dict[tuple[str, int], int] = {}
            for a in auths:
                pin = str(a.get("Pin", "")).strip()
                if not pin:
                    continue
                tz_id = int(a.get("AuthorizeTimezoneId", 1) or 1)
                mask = int(a.get("AuthorizeDoorId", 0) or 0)
                if mask <= 0:
                    continue
                key = (pin, tz_id)
                merged[key] = merged.get(key, 0) | mask

            existing_levels = {
                (row["timezone_id"], row["door_mask"]): row["id"]
                for row in cur.execute("SELECT id, timezone_id, door_mask FROM access_levels").fetchall()
            }

            for (pin, tz_id), mask in merged.items():
                cur.execute(
                    """
                    INSERT OR REPLACE INTO authorizations (pin, timezone_id, door_mask)
                    VALUES (?, ?, ?)
                    """,
                    (pin, tz_id, mask),
                )
                lvl_key = (tz_id, mask)
                level_id = existing_levels.get(lvl_key)
                if level_id is None:
                    doors_str = ",".join(
                        f"P{d}" for d in range(1, 5) if mask & (1 << (d - 1))
                    )
                    auto_name = (
                        "Acceso Total 24/7"
                        if tz_id == 1 and mask == 15
                        else f"Nivel {doors_str} · Horario #{tz_id}"
                    )
                    cur.execute(
                        """
                        INSERT OR IGNORE INTO access_levels (name, timezone_id, door_mask, description, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (auto_name, tz_id, mask, "Importado automáticamente del inBio460", ts),
                    )
                    row = cur.execute(
                        "SELECT id FROM access_levels WHERE timezone_id = ? AND door_mask = ? LIMIT 1",
                        (tz_id, mask),
                    ).fetchone()
                    if row:
                        level_id = row["id"]
                        existing_levels[lvl_key] = level_id

                if level_id is not None:
                    cur.execute(
                        "INSERT OR IGNORE INTO user_access_levels (pin, level_id) VALUES (?, ?)",
                        (pin, level_id),
                    )
        summary["counts"]["authorizations"] = len(merged)
        summary["counts"]["access_levels"] = len(existing_levels)
    except Exception as exc:
        summary["warnings"].append(f"Autorizaciones: {exc}")

    # 4. Timezones
    try:
        tzs = panel.get_table("timezone")
        with db_cursor() as cur:
            if mode == "replace":
                cur.execute("DELETE FROM timezones")
            for tz in tzs:
                tz_id = int(tz.get("TimezoneId", 0) or 0)
                if tz_id <= 0:
                    continue
                schedule = {k: int(v or 0) for k, v in tz.items() if k != "TimezoneId"}
                default_name = "24/7 (Acceso Total)" if tz_id == 1 else f"Horario #{tz_id}"
                cur.execute(
                    """
                    INSERT INTO timezones (timezone_id, name, schedule_json, synced_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(timezone_id) DO UPDATE SET
                        schedule_json=excluded.schedule_json,
                        synced_at=excluded.synced_at
                    """,
                    (tz_id, default_name, json.dumps(schedule), ts),
                )
        summary["counts"]["timezones"] = len(tzs)
    except Exception as exc:
        summary["warnings"].append(f"Horarios: {exc}")

    # 5. Holidays
    try:
        hols = panel.get_table("holiday")
        with db_cursor() as cur:
            cur.execute("DELETE FROM holidays")
            for h in hols:
                h_date = int(h.get("Holiday", 0) or 0)
                if h_date <= 0:
                    continue
                cur.execute(
                    """
                    INSERT OR REPLACE INTO holidays (holiday_date, holiday_type, loop_yearly, name)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        h_date,
                        int(h.get("HolidayType", 1) or 1),
                        int(h.get("Loop", 1) or 1),
                        f"Festivo {h_date}",
                    ),
                )
        summary["counts"]["holidays"] = len(hols)
    except Exception as exc:
        summary["warnings"].append(f"Festivos: {exc}")

    return summary


def push_all_to_panel(
    panel: InBioManager,
    include_doors: bool = True,
    include_timezones: bool = True,
    include_holidays: bool = True,
    include_users: bool = True,
    include_authorizations: bool = True,
    include_fingerprints: bool = False,
) -> dict[str, Any]:
    """Push local SQLite configuration to the inBio460 in safe dependency order."""
    ts = now_iso()
    summary: dict[str, Any] = {
        "direction": "system_to_device",
        "synced_at": ts,
        "pushed": {},
        "warnings": [],
    }

    with db_cursor() as cur:
        doors = rows_to_dicts(cur.execute("SELECT * FROM doors ORDER BY door_id").fetchall())
        tzs = rows_to_dicts(cur.execute("SELECT * FROM timezones ORDER BY timezone_id").fetchall())
        hols = rows_to_dicts(cur.execute("SELECT * FROM holidays ORDER BY holiday_date").fetchall())
        users = rows_to_dicts(cur.execute("SELECT * FROM users ORDER BY CAST(pin AS INTEGER), pin").fetchall())
        auths = rows_to_dicts(cur.execute("SELECT * FROM authorizations ORDER BY pin, timezone_id").fetchall())
        fps = rows_to_dicts(cur.execute("SELECT * FROM fingerprints ORDER BY pin, finger_id").fetchall())

    # 1. Door parameters
    if include_doors:
        ok = 0
        for d in doors:
            try:
                panel.update_door_settings(
                    d["door_id"],
                    {
                        "sensor_type": d["sensor_type"],
                        "lock_drive_time": d["lock_drive_time"],
                        "door_alarm_timeout": d["door_alarm_timeout"],
                        "verify_type": d["verify_type"],
                        "valid_tz": d["valid_tz"],
                        "keep_open_tz": d["keep_open_tz"],
                        "close_and_lock": d["close_and_lock"],
                    },
                )
                ok += 1
            except Exception as exc:
                summary["warnings"].append(f"Puerta {d['door_id']}: {exc}")
        summary["pushed"]["doors"] = ok

    # 2. Timezones
    if include_timezones:
        ok = 0
        for tz in tzs:
            try:
                sched = json.loads(tz["schedule_json"])
                panel.set_table_records("timezone", [{"TimezoneId": tz["timezone_id"], **sched}])
                ok += 1
            except Exception as exc:
                summary["warnings"].append(f"Horario #{tz['timezone_id']}: {exc}")
        summary["pushed"]["timezones"] = ok

    # 3. Holidays
    if include_holidays:
        ok = 0
        for h in hols:
            try:
                panel.set_table_records(
                    "holiday",
                    [{
                        "Holiday": h["holiday_date"],
                        "HolidayType": h["holiday_type"],
                        "Loop": h["loop_yearly"],
                    }],
                )
                ok += 1
            except Exception as exc:
                summary["warnings"].append(f"Festivo {h['holiday_date']}: {exc}")
        summary["pushed"]["holidays"] = ok

    # 4. Users
    if include_users:
        ok = 0
        for u in users:
            try:
                panel.set_table_records(
                    "user",
                    [{
                        "UID": u["uid"],
                        "CardNo": u["card_no"],
                        "Pin": u["pin"],
                        "Password": u["password"] or "",
                        "Group": u["group_id"],
                        "StartTime": u["start_time"],
                        "EndTime": u["end_time"],
                        "Name": u["name"] or "",
                        "SuperAuthorize": u["super_authorize"],
                    }],
                )
                ok += 1
            except Exception as exc:
                summary["warnings"].append(f"Usuario PIN {u['pin']}: {exc}")
        summary["pushed"]["users"] = ok

    # 5. Authorizations (from Access Levels + direct rules — only for active users)
    if include_authorizations:
        ok = 0
        active_pins = {u["pin"] for u in users if int(u.get("is_active", 1)) == 1}
        for a in auths:
            if a["pin"] not in active_pins:
                continue
            try:
                panel.set_table_records(
                    "userauthorize",
                    [{
                        "Pin": a["pin"],
                        "AuthorizeTimezoneId": a["timezone_id"],
                        "AuthorizeDoorId": a["door_mask"],
                    }],
                )
                ok += 1
            except Exception as exc:
                summary["warnings"].append(f"Permiso PIN {a['pin']} H#{a['timezone_id']}: {exc}")
        summary["pushed"]["authorizations"] = ok

    # 6. Fingerprints (optional)
    if include_fingerprints and fps:
        ok = 0
        uid_map = {u["pin"]: u["uid"] for u in users}
        for f in fps:
            try:
                raw = base64.b64decode(f["template_b64"])
                panel.set_table_records(
                    "templatev10",
                    [{
                        "Size": len(raw),
                        "UID": uid_map.get(f["pin"], 0),
                        "Pin": f["pin"],
                        "FingerID": f["finger_id"],
                        "Valid": f["valid"],
                        "Template": raw,
                        "Resverd": 0,
                        "EndTag": 0,
                    }],
                )
                ok += 1
            except Exception as exc:
                summary["warnings"].append(f"Huella PIN {f['pin']} dedo {f['finger_id']}: {exc}")
        summary["pushed"]["fingerprints"] = ok

    return summary
