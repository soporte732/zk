"""Full device & system backup and restore service (versioned JSON + SHA-256)."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.config import settings
from app.database import db_cursor, now_iso, rows_to_dicts
from app.driver.inbio_native import InBioManager
from app.services.sync_service import pull_all_from_panel, push_all_to_panel

logger = logging.getLogger("zkpanel.backup")

BACKUP_DIR = settings.DATA_DIR / "backups"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_FORMAT_VERSION = 1

EXTRA_PANEL_TABLES = ["firstcard", "multimcard", "inoutfun", "losscard", "antipassback"]


def _compute_sha256(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def create_backup(
    panel: InBioManager,
    source: str = "device",
    label: str = "",
) -> dict[str, Any]:
    """Generate a complete backup JSON file stored in data/backups/.

    source:
      - 'device': pulls fresh live data from inBio460 first, captures all panel parameters
                  and auxiliary tables, plus local metadata (access levels, door names, fingerprints)
      - 'system': snapshots the current local SQLite state without querying the panel
    """
    warnings: list[str] = []
    panel_meta: dict[str, Any] = {
        "host": panel.host,
        "port": panel.port,
        "serial_number": "unknown",
        "firmware_version": "unknown",
        "params": {},
    }
    extra_tables: dict[str, list[dict[str, Any]]] = {}

    if source == "device":
        try:
            st = panel.get_status()
            panel_meta["serial_number"] = st.get("serial_number", "unknown")
            panel_meta["firmware_version"] = st.get("firmware_version", "unknown")
            panel_meta["params"] = st.get("params", {})
        except Exception as exc:
            warnings.append(f"Parámetros del panel: {exc}")

        pull_res = pull_all_from_panel(panel, mode="merge")
        warnings.extend(pull_res.get("warnings", []))

        for tbl in EXTRA_PANEL_TABLES:
            try:
                extra_tables[tbl] = panel.get_table(tbl)
            except Exception as exc:
                warnings.append(f"Tabla {tbl}: {exc}")

    with db_cursor() as cur:
        doors = rows_to_dicts(cur.execute("SELECT * FROM doors ORDER BY door_id").fetchall())
        users = rows_to_dicts(cur.execute("SELECT * FROM users ORDER BY CAST(pin AS INTEGER), pin").fetchall())
        fingerprints = rows_to_dicts(cur.execute("SELECT * FROM fingerprints ORDER BY pin, finger_id").fetchall())
        timezones = rows_to_dicts(cur.execute("SELECT * FROM timezones ORDER BY timezone_id").fetchall())
        holidays = rows_to_dicts(cur.execute("SELECT * FROM holidays ORDER BY holiday_date").fetchall())
        access_levels = rows_to_dicts(cur.execute("SELECT * FROM access_levels ORDER BY id").fetchall())
        user_access_levels = rows_to_dicts(cur.execute("SELECT * FROM user_access_levels ORDER BY pin, level_id").fetchall())
        authorizations = rows_to_dicts(cur.execute("SELECT * FROM authorizations ORDER BY pin, timezone_id").fetchall())

    data_section = {
        "panel": panel_meta,
        "doors": doors,
        "users": users,
        "fingerprints": fingerprints,
        "timezones": timezones,
        "holidays": holidays,
        "access_levels": access_levels,
        "user_access_levels": user_access_levels,
        "authorizations": authorizations,
        "extra_panel_tables": extra_tables,
    }

    backup_doc = {
        "format_version": BACKUP_FORMAT_VERSION,
        "created_at": now_iso(),
        "source": source,
        "label": label.strip() or ("Respaldo completo del inBio460" if source == "device" else "Respaldo del sistema local"),
        "sha256": _compute_sha256(data_section),
        "counts": {
            "doors": len(doors),
            "users": len(users),
            "fingerprints": len(fingerprints),
            "timezones": len(timezones),
            "holidays": len(holidays),
            "access_levels": len(access_levels),
            "authorizations": len(authorizations),
        },
        "warnings": warnings,
        "data": data_section,
    }

    sn_safe = "".join(c for c in str(panel_meta["serial_number"]) if c.isalnum() or c in ("-", "_")) or "inbio460"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"zkpanel_backup_{sn_safe}_{stamp}.json"
    filepath = BACKUP_DIR / filename
    filepath.write_text(json.dumps(backup_doc, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "filename": filename,
        "size_bytes": filepath.stat().st_size,
        "created_at": backup_doc["created_at"],
        "source": source,
        "label": backup_doc["label"],
        "serial_number": panel_meta["serial_number"],
        "sha256": backup_doc["sha256"],
        "counts": backup_doc["counts"],
        "warnings": warnings,
    }


def list_backups() -> list[dict[str, Any]]:
    items = []
    for p in sorted(BACKUP_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            items.append({
                "filename": p.name,
                "size_bytes": p.stat().st_size,
                "created_at": doc.get("created_at", ""),
                "source": doc.get("source", ""),
                "label": doc.get("label", p.name),
                "serial_number": doc.get("data", {}).get("panel", {}).get("serial_number", "—"),
                "counts": doc.get("counts", {}),
                "sha256": doc.get("sha256", ""),
            })
        except Exception:
            continue
    return items


def resolve_backup_file(filename: str) -> Path:
    # Prevent path traversal
    safe_name = Path(filename).name
    target = (BACKUP_DIR / safe_name).resolve()
    if target.parent != BACKUP_DIR.resolve() or not target.exists():
        raise FileNotFoundError(f"Respaldo '{safe_name}' no encontrado")
    return target


def delete_backup(filename: str) -> None:
    target = resolve_backup_file(filename)
    target.unlink()


def validate_backup_doc(doc: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(doc, dict) or "data" not in doc:
        raise ValueError("Archivo de respaldo inválido: falta sección 'data'")
    data_section = doc["data"]
    expected_sha = doc.get("sha256")
    checksum_ok = True
    if expected_sha:
        checksum_ok = _compute_sha256(data_section) == expected_sha
    return {
        "valid": True,
        "checksum_ok": checksum_ok,
        "created_at": doc.get("created_at", ""),
        "label": doc.get("label", ""),
        "serial_number": data_section.get("panel", {}).get("serial_number", "—"),
        "counts": {
            "doors": len(data_section.get("doors", [])),
            "users": len(data_section.get("users", [])),
            "fingerprints": len(data_section.get("fingerprints", [])),
            "timezones": len(data_section.get("timezones", [])),
            "holidays": len(data_section.get("holidays", [])),
            "access_levels": len(data_section.get("access_levels", [])),
            "authorizations": len(data_section.get("authorizations", [])),
        },
    }


def restore_backup_doc(
    doc: dict[str, Any],
    panel: InBioManager,
    push_to_device: bool = False,
    create_safety_backup: bool = True,
) -> dict[str, Any]:
    """Restore a backup document into SQLite and optionally push it to the inBio460."""
    validation = validate_backup_doc(doc)
    data = doc["data"]

    safety_file: Optional[str] = None
    if create_safety_backup:
        try:
            safety = create_backup(panel, source="system", label="Auto-respaldo previo a restauración")
            safety_file = safety["filename"]
        except Exception as exc:
            logger.warning("No se pudo crear auto-respaldo previo: %s", exc)

    with db_cursor() as cur:
        # Clear operational tables (preserve admin_users & events history!)
        cur.execute("DELETE FROM user_access_levels")
        cur.execute("DELETE FROM access_levels")
        cur.execute("DELETE FROM authorizations")
        cur.execute("DELETE FROM fingerprints")
        cur.execute("DELETE FROM users")
        cur.execute("DELETE FROM timezones")
        cur.execute("DELETE FROM holidays")

        for d in data.get("doors", []):
            cur.execute(
                """
                INSERT INTO doors (
                    door_id, name, sensor_type, lock_drive_time, door_alarm_timeout,
                    verify_type, valid_tz, keep_open_tz, close_and_lock
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(door_id) DO UPDATE SET
                    name=excluded.name,
                    sensor_type=excluded.sensor_type,
                    lock_drive_time=excluded.lock_drive_time,
                    door_alarm_timeout=excluded.door_alarm_timeout,
                    verify_type=excluded.verify_type,
                    valid_tz=excluded.valid_tz,
                    keep_open_tz=excluded.keep_open_tz,
                    close_and_lock=excluded.close_and_lock
                """,
                (
                    d["door_id"], d.get("name", f"Puerta {d['door_id']}"),
                    d.get("sensor_type", 1), d.get("lock_drive_time", 5),
                    d.get("door_alarm_timeout", 15), d.get("verify_type", 0),
                    d.get("valid_tz", 1), d.get("keep_open_tz", 0),
                    d.get("close_and_lock", 0),
                ),
            )

        for tz in data.get("timezones", []):
            cur.execute(
                "INSERT OR REPLACE INTO timezones (timezone_id, name, schedule_json, synced_at) VALUES (?, ?, ?, ?)",
                (tz["timezone_id"], tz.get("name", ""), tz["schedule_json"], tz.get("synced_at", now_iso())),
            )

        for h in data.get("holidays", []):
            cur.execute(
                "INSERT OR REPLACE INTO holidays (holiday_date, holiday_type, loop_yearly, name) VALUES (?, ?, ?, ?)",
                (h["holiday_date"], h.get("holiday_type", 1), h.get("loop_yearly", 1), h.get("name", "")),
            )

        for u in data.get("users", []):
            cur.execute(
                """
                INSERT OR REPLACE INTO users (
                    pin, uid, name, card_no, password, group_id,
                    start_time, end_time, super_authorize, department, notes, is_active, synced_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(u["pin"]), u.get("uid", 0), u.get("name", ""),
                    u.get("card_no", 0), u.get("password", ""), u.get("group_id", 0),
                    u.get("start_time", 0), u.get("end_time", 0), u.get("super_authorize", 0),
                    u.get("department", ""), u.get("notes", ""), int(u.get("is_active", 1)),
                    u.get("synced_at", now_iso()),
                ),
            )

        for f in data.get("fingerprints", []):
            cur.execute(
                """
                INSERT OR REPLACE INTO fingerprints (
                    pin, finger_id, valid, template_b64, template_size, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(f["pin"]), f["finger_id"], f.get("valid", 1),
                    f["template_b64"], f.get("template_size", 0), f.get("updated_at", now_iso()),
                ),
            )

        for al in data.get("access_levels", []):
            cur.execute(
                """
                INSERT OR REPLACE INTO access_levels (id, name, timezone_id, door_mask, description, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    al["id"], al["name"], al["timezone_id"], al["door_mask"],
                    al.get("description", ""), al.get("created_at", now_iso()),
                ),
            )

        for ual in data.get("user_access_levels", []):
            cur.execute(
                "INSERT OR IGNORE INTO user_access_levels (pin, level_id) VALUES (?, ?)",
                (str(ual["pin"]), ual["level_id"]),
            )

        for a in data.get("authorizations", []):
            cur.execute(
                "INSERT OR REPLACE INTO authorizations (pin, timezone_id, door_mask) VALUES (?, ?, ?)",
                (str(a["pin"]), a["timezone_id"], a["door_mask"]),
            )

    push_result = None
    if push_to_device:
        push_result = push_all_to_panel(
            panel,
            include_doors=True,
            include_timezones=True,
            include_holidays=True,
            include_users=True,
            include_authorizations=True,
            include_fingerprints=bool(data.get("fingerprints")),
        )

    return {
        "ok": True,
        "restored_at": now_iso(),
        "checksum_ok": validation["checksum_ok"],
        "safety_backup": safety_file,
        "restored_counts": validation["counts"],
        "pushed_to_device": push_to_device,
        "push_result": push_result,
    }
