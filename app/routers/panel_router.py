"""Panel status, bidirectional sync (Pull/Push/Diff), backup & restore, updates, time sync, and reboot."""

import json
import os
import subprocess
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.auth import get_current_user
from app.config import BASE_DIR
from app.database import db_cursor
from app.version import get_version
from app.services.backup_service import (
    create_backup,
    delete_backup,
    list_backups,
    resolve_backup_file,
    restore_backup_doc,
    validate_backup_doc,
)
from app.services.sync_service import (
    diff_system_vs_panel,
    pull_all_from_panel,
    push_all_to_panel,
)

router = APIRouter(prefix="/api/panel", tags=["panel"])


class PullRequest(BaseModel):
    mode: Literal["merge", "replace"] = "merge"


class PushRequest(BaseModel):
    include_doors: bool = True
    include_timezones: bool = True
    include_holidays: bool = True
    include_users: bool = True
    include_authorizations: bool = True
    include_fingerprints: bool = False


class CreateBackupRequest(BaseModel):
    source: Literal["device", "system"] = "device"
    label: str = ""


class RestoreServerBackupRequest(BaseModel):
    push_to_device: bool = False


class UploadRestoreRequest(BaseModel):
    backup_doc: dict[str, Any]
    push_to_device: bool = False
    dry_run: bool = False


@router.get("/status")
def panel_status(request: Request, _user: str = Depends(get_current_user)):
    panel = request.app.state.panel
    status_info = panel.get_status()
    with db_cursor() as cur:
        users_cnt = cur.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        fp_cnt = cur.execute("SELECT COUNT(*) FROM fingerprints").fetchone()[0]
        tz_cnt = cur.execute("SELECT COUNT(*) FROM timezones").fetchone()[0]
        lvl_cnt = cur.execute("SELECT COUNT(*) FROM access_levels").fetchone()[0]
        auth_cnt = cur.execute("SELECT COUNT(*) FROM authorizations").fetchone()[0]
        events_cnt = cur.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    status_info["app_version"] = get_version()
    status_info["db_stats"] = {
        "users": users_cnt,
        "fingerprints": fp_cnt,
        "timezones": tz_cnt,
        "access_levels": lvl_cnt,
        "authorizations": auth_cnt,
        "events": events_cnt,
    }
    return status_info


@router.get("/sync/diff")
def sync_diff(request: Request, _user: str = Depends(get_current_user)):
    try:
        return diff_system_vs_panel(request.app.state.panel)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error al comparar con el panel: {exc}")


@router.post("/sync/pull")
def sync_pull(
    body: PullRequest,
    request: Request,
    _user: str = Depends(get_current_user),
):
    try:
        return pull_all_from_panel(request.app.state.panel, mode=body.mode)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error al traer datos del panel: {exc}")


@router.post("/sync/push")
def sync_push(
    body: PushRequest,
    request: Request,
    _user: str = Depends(get_current_user),
):
    try:
        return push_all_to_panel(
            request.app.state.panel,
            include_doors=body.include_doors,
            include_timezones=body.include_timezones,
            include_holidays=body.include_holidays,
            include_users=body.include_users,
            include_authorizations=body.include_authorizations,
            include_fingerprints=body.include_fingerprints,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error al enviar datos al panel: {exc}")


@router.post("/sync-all")
def sync_all(request: Request, _user: str = Depends(get_current_user)):
    """Backward-compatible shortcut for Pull (Device -> System, merge mode)."""
    try:
        return pull_all_from_panel(request.app.state.panel, mode="merge")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error al sincronizar con el panel: {exc}")


@router.get("/backups")
def get_backups(_user: str = Depends(get_current_user)):
    return {"backups": list_backups()}


@router.post("/backups")
def post_backup(
    body: CreateBackupRequest,
    request: Request,
    _user: str = Depends(get_current_user),
):
    try:
        return create_backup(request.app.state.panel, source=body.source, label=body.label)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error al generar respaldo: {exc}")


@router.get("/backups/{filename}/download")
def download_backup(filename: str, _user: str = Depends(get_current_user)):
    try:
        path = resolve_backup_file(filename)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return FileResponse(
        path=str(path),
        media_type="application/json",
        filename=path.name,
    )


@router.delete("/backups/{filename}")
def remove_backup(filename: str, _user: str = Depends(get_current_user)):
    try:
        delete_backup(filename)
        return {"ok": True, "filename": filename}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/backups/{filename}/restore")
def restore_server_backup(
    filename: str,
    body: RestoreServerBackupRequest,
    request: Request,
    _user: str = Depends(get_current_user),
):
    try:
        path = resolve_backup_file(filename)
        doc = json.loads(path.read_text(encoding="utf-8"))
        return restore_backup_doc(doc, request.app.state.panel, push_to_device=body.push_to_device)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error al restaurar respaldo: {exc}")


@router.post("/backups/upload-restore")
def upload_and_restore(
    body: UploadRestoreRequest,
    request: Request,
    _user: str = Depends(get_current_user),
):
    try:
        if body.dry_run:
            return validate_backup_doc(body.backup_doc)
        return restore_backup_doc(
            body.backup_doc,
            request.app.state.panel,
            push_to_device=body.push_to_device,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error al restaurar archivo: {exc}")


@router.post("/sync-time")
def sync_time(request: Request, _user: str = Depends(get_current_user)):
    panel = request.app.state.panel
    try:
        synced_dt = panel.sync_datetime()
        return {"ok": True, "datetime": synced_dt}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error al sincronizar fecha/hora: {exc}")


@router.post("/reboot")
def reboot_panel(request: Request, _user: str = Depends(get_current_user)):
    panel = request.app.state.panel
    try:
        panel.reboot()
        return {"ok": True, "message": "Comando de reinicio enviado al panel inBio460"}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error al reiniciar panel: {exc}")


def _run_git(args: list[str], timeout: int = 12) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if res.returncode != 0:
        raise RuntimeError((res.stderr or res.stdout or "Error de git").strip())
    return res.stdout.strip()


@router.get("/update/check")
def check_system_update(_user: str = Depends(get_current_user)):
    local_version = get_version()
    git_dir = BASE_DIR / ".git"
    if not git_dir.exists():
        return {
            "git_enabled": False,
            "local_version": local_version,
            "message": "Instalación sin repositorio Git. Clona desde GitHub para habilitar el autoactualizador.",
        }
    try:
        branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"])
        local_rev = _run_git(["rev-parse", "--short", "HEAD"])
        local_msg = _run_git(["log", "-1", "--pretty=%s"])
        timer_active = False
        if os.name != "nt":
            try:
                t_res = subprocess.run(
                    ["systemctl", "is-active", "zkpanel-update.timer"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                timer_active = t_res.stdout.strip() == "active"
            except Exception:
                timer_active = False

        try:
            _run_git(["fetch", "--tags", "--quiet", "origin", branch], timeout=15)
            remote_rev = _run_git(["rev-parse", "--short", f"origin/{branch}"])
            behind_count = int(_run_git(["rev-list", "--count", f"HEAD..origin/{branch}"]) or "0")
            remote_msg = _run_git(["log", "-1", "--pretty=%s", f"origin/{branch}"])
            try:
                remote_version = _run_git(["show", f"origin/{branch}:VERSION"]).strip() or local_version
            except Exception:
                remote_version = local_version
            try:
                latest_tag = _run_git(["describe", "--tags", "--abbrev=0", f"origin/{branch}"])
            except Exception:
                latest_tag = f"v{remote_version}"
            pending_raw = _run_git(["log", "--pretty=%h %s", "-n", "10", f"HEAD..origin/{branch}"])
            pending_commits = [ln for ln in pending_raw.splitlines() if ln.strip()]
            remote_ok = True
            remote_err = None
        except Exception as exc:
            # Fallback 100% solo-lectura con git ls-remote si .git está en modo read-only
            try:
                full_local = _run_git(["rev-parse", "HEAD"])
                ls_out = _run_git(["ls-remote", "origin", f"refs/heads/{branch}"], timeout=15)
                remote_full = ls_out.split()[0] if ls_out else full_local
                remote_rev = remote_full[:7]
                behind_count = 1 if remote_full != full_local else 0
                remote_version = local_version
                latest_tag = f"v{local_version}"
                remote_msg = "Nueva versión disponible en GitHub" if behind_count else local_msg
                pending_commits = []
                remote_ok = True
                remote_err = None
            except Exception:
                remote_rev = local_rev
                remote_version = local_version
                latest_tag = f"v{local_version}"
                behind_count = 0
                remote_msg = ""
                pending_commits = []
                remote_ok = False
                remote_err = str(exc)

        return {
            "git_enabled": True,
            "branch": branch,
            "local_version": local_version,
            "remote_version": remote_version,
            "latest_tag": latest_tag,
            "local_rev": local_rev,
            "local_message": local_msg,
            "remote_ok": remote_ok,
            "remote_error": remote_err,
            "remote_rev": remote_rev,
            "remote_message": remote_msg,
            "behind_count": behind_count,
            "pending_commits": pending_commits,
            "update_available": behind_count > 0,
            "auto_update_timer_active": timer_active,
            "can_apply_from_web": os.name != "nt" and Path("/usr/local/bin/zkpanel-update").exists(),
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error al verificar actualizaciones: {exc}")


@router.post("/update/apply")
def apply_system_update(_user: str = Depends(get_current_user)):
    updater = Path("/usr/local/bin/zkpanel-update")
    if os.name == "nt" or not updater.exists():
        raise HTTPException(
            status_code=400,
            detail="La actualización automática desde la web solo aplica dentro del CT Linux con zkpanel-update instalado.",
        )
    # Run detached with a 1s delay so this HTTP response returns cleanly before systemd restarts the app
    subprocess.Popen(
        ["bash", "-c", "sleep 1 && sudo -n /usr/local/bin/zkpanel-update"],
        start_new_session=True,
    )
    return {
        "ok": True,
        "message": "Actualización iniciada. El servicio se reiniciará automáticamente en unos segundos.",
    }
