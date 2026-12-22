#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# ZKPanel Admin (inBio460) — Instalador automático de CT desde Proxmox VE (PVE)
#
# Ejecutar directamente en el shell del host Proxmox VE (como root):
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/soporte732/zk/main/deploy/create-proxmox-ct.sh)"
# ==============================================================================

REPO_URL="${REPO_URL:-https://github.com/soporte732/zk.git}"
BRANCH="${BRANCH:-main}"

if ! command -v pct >/dev/null 2>&1 || ! command -v pvesh >/dev/null 2>&1; then
  echo "ERROR: Este script debe ejecutarse en el shell del host Proxmox VE (PVE), no dentro de un CT."
  exit 1
fi

echo "=================================================================="
echo "  ZKPanel Admin (ZKTeco inBio460) — Creador automático de CT PVE"
echo "=================================================================="
echo ""

# 1. Detectar valores por defecto inteligentes
DEFAULT_CTID="$(pvesh get /cluster/nextid 2>/dev/null || echo 120)"
DEFAULT_HOSTNAME="zkpanel"
DEFAULT_BRIDGE="vmbr0"
DEFAULT_PANEL_IP="192.168.0.201"
DEFAULT_PORT="8000"
DEFAULT_CORES="1"
DEFAULT_RAM="512"
DEFAULT_DISK="4"

# Detectar storages disponibles
TPL_STORAGE="$(pvesm status -content vztmpl 2>/dev/null | awk 'NR>1 && $3=="active" {print $1; exit}')"
TPL_STORAGE="${TPL_STORAGE:-local}"

ROOTFS_STORAGE="$(pvesm status -content rootdir 2>/dev/null | awk 'NR>1 && $3=="active" {print $1; exit}')"
ROOTFS_STORAGE="${ROOTFS_STORAGE:-local-lvm}"

read -rp "ID del CT [${DEFAULT_CTID}]: " CTID
CTID="${CTID:-$DEFAULT_CTID}"

read -rp "Hostname del CT [${DEFAULT_HOSTNAME}]: " HOSTNAME
HOSTNAME="${HOSTNAME:-$DEFAULT_HOSTNAME}"

read -rp "Bridge de red [${DEFAULT_BRIDGE}]: " BRIDGE
BRIDGE="${BRIDGE:-$DEFAULT_BRIDGE}"

read -rp "IP del CT (escribe 'dhcp' o IP/CIDR ej. 192.168.0.210/24) [dhcp]: " CT_NET_IP
CT_NET_IP="${CT_NET_IP:-dhcp}"

NET_CFG="name=eth0,bridge=${BRIDGE},ip=${CT_NET_IP}"
if [[ "${CT_NET_IP}" != "dhcp" ]]; then
  read -rp "Gateway de red (ej. 192.168.0.1): " CT_GW
  if [[ -n "${CT_GW}" ]]; then
    NET_CFG="${NET_CFG},gw=${CT_GW}"
  fi
fi

read -rp "VLAN tag (deja vacío si no usas VLAN): " VLAN_TAG
if [[ -n "${VLAN_TAG}" ]]; then
  NET_CFG="${NET_CFG},tag=${VLAN_TAG}"
fi

read -rp "Storage para plantilla LXC [${TPL_STORAGE}]: " IN_TPL_ST
TPL_STORAGE="${IN_TPL_ST:-$TPL_STORAGE}"

read -rp "Storage para disco del CT [${ROOTFS_STORAGE}]: " IN_ROOT_ST
ROOTFS_STORAGE="${IN_ROOT_ST:-$ROOTFS_STORAGE}"

read -rp "IP del panel ZKTeco inBio460 [${DEFAULT_PANEL_IP}]: " PANEL_IP
PANEL_IP="${PANEL_IP:-$DEFAULT_PANEL_IP}"

read -rp "Puerto web de ZKPanel [${DEFAULT_PORT}]: " APP_PORT
APP_PORT="${APP_PORT:-$DEFAULT_PORT}"

echo ""
echo "Resumen de creación:"
echo "  CTID:       ${CTID} (${HOSTNAME})"
echo "  Recursos:   ${DEFAULT_CORES} vCPU | ${DEFAULT_RAM} MB RAM | ${DEFAULT_DISK} GB disco"
echo "  Red:        ${NET_CFG}"
echo "  Storages:   plantilla=${TPL_STORAGE}, disco=${ROOTFS_STORAGE}"
echo "  Panel ZK:   ${PANEL_IP}:4370 | Web: puerto ${APP_PORT}"
echo "  Repo:       ${REPO_URL} (${BRANCH})"
echo ""
read -rp "¿Continuar y crear el CT? [S/n]: " CONFIRM
CONFIRM="${CONFIRM:-S}"
if [[ ! "${CONFIRM}" =~ ^[SsYy]$ ]]; then
  echo "Cancelado."
  exit 0
fi

# 2. Verificar o descargar plantilla Debian 12
echo ""
echo "==> [1/5] Buscando plantilla Debian 12 en '${TPL_STORAGE}'..."
pveam update >/dev/null
TEMPLATE_NAME="$(pveam list "${TPL_STORAGE}" 2>/dev/null | awk '/debian-12-standard/ {print $1; exit}')"

if [[ -z "${TEMPLATE_NAME}" ]]; then
  AVAIL_TPL="$(pveam available --section system | awk '/debian-12-standard/ {print $2; exit}')"
  if [[ -z "${AVAIL_TPL}" ]]; then
    echo "ERROR: No se encontró la plantilla debian-12-standard en pveam."
    exit 1
  fi
  echo "    Descargando ${AVAIL_TPL} en ${TPL_STORAGE}..."
  pveam download "${TPL_STORAGE}" "${AVAIL_TPL}"
  TEMPLATE_NAME="${TPL_STORAGE}:vztmpl/${AVAIL_TPL}"
else
  echo "    Plantilla encontrada: ${TEMPLATE_NAME}"
fi

# 3. Crear y arrancar el CT
echo "==> [2/5] Creando CT ${CTID} (${HOSTNAME})..."
pct create "${CTID}" "${TEMPLATE_NAME}" \
  --hostname "${HOSTNAME}" \
  --cores "${DEFAULT_CORES}" \
  --memory "${DEFAULT_RAM}" \
  --swap 256 \
  --rootfs "${ROOTFS_STORAGE}:${DEFAULT_DISK}" \
  --net0 "${NET_CFG}" \
  --unprivileged 1 \
  --features nesting=1 \
  --onboot 1 \
  --start 1

echo "==> [3/5] Esperando red dentro del CT ${CTID}..."
CT_IP=""
for _ in $(seq 1 25); do
  CT_IP="$(pct exec "${CTID}" -- hostname -I 2>/dev/null | awk '{print $1}' || true)"
  if [[ -n "${CT_IP}" ]]; then
    break
  fi
  sleep 1
done

if [[ -z "${CT_IP}" ]]; then
  echo "ADVERTENCIA: No se detectó IP aún en el CT ${CTID}. Verifica red/DHCP."
fi

# 4. Clonar repo e instalar ZKPanel + systemd + autoactualizador
echo "==> [4/5] Clonando ${REPO_URL} e instalando ZKPanel Admin dentro del CT ${CTID}..."
pct exec "${CTID}" -- bash -c "
  set -euo pipefail
  apt-get update -qq
  apt-get install -y -qq git curl ca-certificates
  git clone --branch '${BRANCH}' '${REPO_URL}' /opt/zkpanel
  cd /opt/zkpanel
  bash deploy/install-proxmox-ct.sh
"

# 5. Configurar PANEL_IP y PORT en .env y reiniciar servicio
echo "==> [5/5] Aplicando PANEL_IP=${PANEL_IP} y PORT=${APP_PORT} en /opt/zkpanel/.env..."
pct exec "${CTID}" -- bash -c "
  sed -i 's|^PANEL_IP=.*|PANEL_IP=${PANEL_IP}|' /opt/zkpanel/.env
  sed -i 's|^PORT=.*|PORT=${APP_PORT}|' /opt/zkpanel/.env
  systemctl restart zkpanel.service
"

CT_IP="$(pct exec "${CTID}" -- hostname -I 2>/dev/null | awk '{print $1}' || echo '<IP-DEL-CT>')"
echo ""
echo "=================================================================="
echo "  ✅ CT ${CTID} (${HOSTNAME}) creado y ZKPanel Admin en línea!"
echo "  URL Web:          http://${CT_IP}:${APP_PORT}"
echo "  Usuario inicial:  admin / admin123 (cámbialo en Panel y Ajustes)"
echo "  Panel inBio460:   ${PANEL_IP}:4370"
echo "  Autoactualizador: ACTIVO cada 15 min desde soporte732/zk"
echo "  Consola del CT:   pct enter ${CTID}"
echo "  Logs en vivo:     pct exec ${CTID} -- journalctl -u zkpanel -f"
echo "=================================================================="
