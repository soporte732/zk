#!/usr/bin/env bash
set -euo pipefail

# Autoactualizador de ZKPanel Admin para Proxmox CT (systemd)
# Uso manual: sudo zkpanel-update [--force]
# También ejecutado automáticamente por zkpanel-update.timer y desde la interfaz web.

APP_DIR="/opt/zkpanel"
APP_USER="zkpanel"
FORCE="${1:-}"

if [[ ! -d "${APP_DIR}/.git" ]]; then
  echo "[zkpanel-update] ERROR: ${APP_DIR} no es un repositorio Git."
  exit 1
fi

cd "${APP_DIR}"
git config --system --add safe.directory "${APP_DIR}" >/dev/null 2>&1 || true
git config --global --add safe.directory "${APP_DIR}" >/dev/null 2>&1 || true

BRANCH="$(git -c safe.directory="${APP_DIR}" rev-parse --abbrev-ref HEAD)"
git -c safe.directory="${APP_DIR}" fetch --tags --quiet origin "${BRANCH}"

OLD_VER="$(cat "${APP_DIR}/VERSION" 2>/dev/null || echo '0.0.0')"
LOCAL_REV="$(git rev-parse HEAD)"
REMOTE_REV="$(git rev-parse "origin/${BRANCH}")"

if [[ "${LOCAL_REV}" == "${REMOTE_REV}" && "${FORCE}" != "--force" ]]; then
  echo "[zkpanel-update] Ya estás en la última versión (v${OLD_VER} · ${LOCAL_REV:0:7})."
  exit 0
fi

echo "[zkpanel-update] Actualizando v${OLD_VER} (${LOCAL_REV:0:7}) -> ${REMOTE_REV:0:7} (rama ${BRANCH})..."

# 1. Auto-respaldo rápido de seguridad de la base SQLite antes de actualizar
if [[ -f "${APP_DIR}/data/zkpanel.db" ]]; then
  mkdir -p "${APP_DIR}/data/backups"
  STAMP="$(date +%Y%m%d_%H%M%S)"
  cp "${APP_DIR}/data/zkpanel.db" "${APP_DIR}/data/backups/pre_update_${STAMP}.db"
  # Conservar solo los últimos 10 pre_update backups
  ls -1t "${APP_DIR}/data/backups"/pre_update_*.db 2>/dev/null | tail -n +11 | xargs -r rm -f
fi

# 2. Detectar cambios en requirements.txt o unidad systemd
REQ_CHANGED="$(git diff --name-only "${LOCAL_REV}" "${REMOTE_REV}" -- requirements.txt || true)"
SVC_CHANGED="$(git diff --name-only "${LOCAL_REV}" "${REMOTE_REV}" -- deploy/update.sh deploy/zkpanel.service deploy/zkpanel-update.service deploy/zkpanel-update.timer || true)"

# 3. Aplicar actualización limpia (solo fast-forward; nunca toca .env ni data/)
git pull --ff-only origin "${BRANCH}"

# 4. Actualizar dependencias Python si cambió requirements.txt
if [[ -n "${REQ_CHANGED}" || "${FORCE}" == "--force" ]]; then
  echo "[zkpanel-update] Actualizando librerías Python..."
  "${APP_DIR}/.venv/bin/pip" install -q -r "${APP_DIR}/requirements.txt"
fi

# 5. Actualizar unidades systemd si cambiaron
if [[ -n "${SVC_CHANGED}" ]]; then
  echo "[zkpanel-update] Actualizando servicios systemd..."
  cp "${APP_DIR}/deploy/zkpanel.service" /etc/systemd/system/zkpanel.service
  cp "${APP_DIR}/deploy/zkpanel-update.service" /etc/systemd/system/zkpanel-update.service
  cp "${APP_DIR}/deploy/zkpanel-update.timer" /etc/systemd/system/zkpanel-update.timer
  cp "${APP_DIR}/deploy/update.sh" /usr/local/bin/zkpanel-update
  chmod +x /usr/local/bin/zkpanel-update
  systemctl daemon-reload
fi

chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"
chmod 600 "${APP_DIR}/.env" 2>/dev/null || true

# 6. Reiniciar servicio web
echo "[zkpanel-update] Reiniciando zkpanel.service..."
systemctl restart zkpanel.service

NEW_REV="$(git rev-parse --short HEAD)"
NEW_VER="$(cat "${APP_DIR}/VERSION" 2>/dev/null || echo '0.0.0')"
echo "[zkpanel-update] Actualización completada exitosamente: v${OLD_VER} -> v${NEW_VER} (${NEW_REV})."
