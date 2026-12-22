#!/usr/bin/env bash
set -euo pipefail

# Instalador automático para Contenedor LXC (CT) en Proxmox (Debian 12 / Ubuntu 24.04)
#
# Uso 1 (desde una copia local):
#   sudo bash deploy/install-proxmox-ct.sh
#
# Uso 2 (directo desde GitHub):
#   curl -fsSL https://raw.githubusercontent.com/<USUARIO>/<REPO>/main/deploy/install-proxmox-ct.sh | sudo bash -s -- https://github.com/<USUARIO>/<REPO>.git

APP_DIR="/opt/zkpanel"
APP_USER="zkpanel"
REPO_URL="${1:-}"
BRANCH="${2:-main}"

if [[ $EUID -ne 0 ]]; then
  echo "Ejecuta este script como root (sudo bash install-proxmox-ct.sh [REPO_URL])"
  exit 1
fi

echo "==> [1/7] Instalando dependencias del sistema (Git, Python 3, venv, sqlite3, sudo)..."
apt-get update -qq
apt-get install -y -qq git python3 python3-venv python3-pip sqlite3 rsync sudo curl

echo "==> [2/7] Creando usuario de sistema '${APP_USER}'..."
id -u "${APP_USER}" &>/dev/null || useradd --system --home-dir "${APP_DIR}" --shell /usr/sbin/nologin "${APP_USER}"

echo "==> [3/7] Instalando código en ${APP_DIR}..."
if [[ -n "${REPO_URL}" ]]; then
  if [[ -d "${APP_DIR}/.git" ]]; then
    echo "    Repositorio ya existe en ${APP_DIR}, actualizando..."
    git -C "${APP_DIR}" fetch origin "${BRANCH}"
    git -C "${APP_DIR}" pull --ff-only origin "${BRANCH}"
  else
    mkdir -p "$(dirname "${APP_DIR}")"
    git clone --branch "${BRANCH}" "${REPO_URL}" "${APP_DIR}"
  fi
else
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  mkdir -p "${APP_DIR}"
  rsync -a --exclude '.venv' --exclude 'data' --exclude '__pycache__' --exclude '.env' "${SCRIPT_DIR}/" "${APP_DIR}/"
fi

mkdir -p "${APP_DIR}/data/backups"

if [[ ! -f "${APP_DIR}/.env" ]]; then
  cp "${APP_DIR}/.env.example" "${APP_DIR}/.env"
  SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=${SECRET}|" "${APP_DIR}/.env"
  echo "    Creado ${APP_DIR}/.env con SECRET_KEY aleatoria."
fi

echo "==> [4/7] Creando entorno virtual Python e instalando librerías..."
python3 -m venv "${APP_DIR}/.venv"
"${APP_DIR}/.venv/bin/pip" install --upgrade -q pip
"${APP_DIR}/.venv/bin/pip" install -q -r "${APP_DIR}/requirements.txt"

echo "==> [5/7] Instalando comando 'zkpanel-update' y permiso acotado para actualización web..."
cp "${APP_DIR}/deploy/update.sh" /usr/local/bin/zkpanel-update
chmod +x /usr/local/bin/zkpanel-update
cat >/etc/sudoers.d/zkpanel-update <<EOF
${APP_USER} ALL=(root) NOPASSWD: /usr/local/bin/zkpanel-update
EOF
chmod 440 /etc/sudoers.d/zkpanel-update

echo "==> [6/7] Ajustando permisos..."
chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"
chmod 600 "${APP_DIR}/.env"

echo "==> [7/7] Instalando y arrancando servicios systemd (app + autoactualizador)..."
cp "${APP_DIR}/deploy/zkpanel.service" /etc/systemd/system/zkpanel.service
cp "${APP_DIR}/deploy/zkpanel-update.service" /etc/systemd/system/zkpanel-update.service
cp "${APP_DIR}/deploy/zkpanel-update.timer" /etc/systemd/system/zkpanel-update.timer
systemctl daemon-reload
systemctl enable --now zkpanel.service
systemctl enable --now zkpanel-update.timer

IP=$(hostname -I | awk '{print $1}')
echo ""
echo "================================================================"
echo " ZKPanel Admin instalado y corriendo en Proxmox CT!"
echo " URL:              http://${IP}:8000"
echo " Usuario inicial:  admin (contraseña en ${APP_DIR}/.env)"
echo " Autoactualizador: ACTIVO (cada 15 min via systemd timer)"
echo " Actualizar ahora: sudo zkpanel-update"
echo " Logs app:         journalctl -u zkpanel -f"
echo " Logs updater:     journalctl -u zkpanel-update -f"
echo "================================================================"
