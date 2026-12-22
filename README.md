# ZKPanel Admin — Reemplazo Web de ZKAccess 3.5 para ZKTeco inBio460

Administrador web liviano en **Python 100% nativo** (sin Wine ni `plcommpro.dll`) diseñado para correr como servicio `systemd` dentro de un **Contenedor LXC (CT) en Proxmox** y administrar paneles **ZKTeco inBio460** (y serie C3).

## Características
- **Conexión TCP nativa** al inBio460 (`puerto 4370`) con sesión única thread-safe y reconexión automática.
- **Monitoreo en tiempo real (RTLog vía SSE)**: eventos de tarjeta, huella, botón de salida, sensores de puerta y alarmas en vivo, persistidos automáticamente en **SQLite**.
- **Control de 4 puertas + 4 salidas auxiliares**: apertura remota (pulso configurable), modo *Normal Abierto*, cancelar alarma y configuración de parámetros de puerta (`Drivertime`, `SensorType`, `Detectortime`).
- **Gestión de usuarios, tarjetas y huellas (`templatev10`)**: alta, edición, baja, permisos por puerta/horario y respaldo/gestión de templates biométricos Base64.
- **Editor visual de horarios (`timezone`)** y exportación de reportes a **CSV**.
- **Seguridad web**: inicio de sesión de administrador con contraseñas cifradas (PBKDF2-SHA256) y tokens firmados.

## Requisitos recomendados del CT en Proxmox
- **Plantilla**: Debian 12 (Bookworm) o Ubuntu 24.04 LTS
- **Recursos**: 1 vCPU, 512 MB RAM, 4 GB disco
- **Red**: Misma VLAN/subred o enrutamiento hacia el inBio460 (`192.168.0.201:4370` TCP)

## Instalación en 1 comando desde el Shell de Proxmox VE (PVE)

Abre el **Shell de tu host Proxmox VE (PVE)** como `root` y ejecuta:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/soporte732/zk/main/deploy/create-proxmox-ct.sh)"
```

Este script crea automáticamente el **CT Debian 12**, descarga la plantilla si no existe, configura red (DHCP o IP fija), clona `soporte732/zk`, instala `zkpanel.service` y activa el **autoactualizador** cada 15 minutos.

### Instalación manual dentro de un CT existente (Debian 12 / Ubuntu 24.04)

1. Dentro del CT (como `root`), ejecuta:
   ```bash
   apt update && apt install -y git && git clone https://github.com/soporte732/zk.git /opt/zkpanel && cd /opt/zkpanel && bash deploy/install-proxmox-ct.sh
   ```
2. Edita `/opt/zkpanel/.env` si necesitas cambiar `PANEL_IP`, `PORT` o `ADMIN_PASSWORD`, y reinicia:
   ```bash
   sudo systemctl restart zkpanel
   ```
3. Abre en tu navegador: `http://<IP-DEL-CT>:8000` (usuario inicial `admin` / `admin123`).

### Autoactualizador continuo
- El instalador activa **`zkpanel-update.timer`**, que revisa GitHub cada **15 minutos**, hace un respaldo automático de `data/zkpanel.db`, aplica `git pull --ff-only` y reinicia `zkpanel.service` sin tocar tus datos ni `.env`.
- También puedes actualizar manualmente en cualquier momento:
  - Desde la web: **⚙️ Panel y Ajustes → Actualizaciones del Sistema**
  - Desde SSH en el CT: `sudo zkpanel-update`

### Migrar datos cargados en Windows hacia el CT
- **Opción A (migración completa por SSH)**: desde PowerShell en tu PC Windows:
  ```powershell
  .\deploy\migrate-data-to-ct.ps1 -CtHost root@<IP-DEL-CT>
  ```
- **Opción B (desde el navegador)**: en tu PC Windows ve a **🔄 Sincronizar y Respaldos → Crear Respaldo → Descargar `.json`**, y en el CT usa **Restaurar desde Archivo (.json)**.

## Ejecución local de prueba (Windows / Linux)

```bash
python -m venv .venv
# Windows:
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000
```

## Nota sobre Huellas Biométricas (`templatev10`)
- Las huellas ya enroladas en tu **inBio460** permanecen intactas y funcionando normalmente con tus lectores RS485 (FR1200/FR1500).
- Desde **Usuarios y Huellas → Huellas**, puedes guardar, respaldar, asignar o eliminar templates `templatev10` en formato Base64 por `PIN` y `FingerID` (0–9).
- Para enrolar huellas nuevas desde un lector USB de escritorio (ej. ZK4500/ZK9500) conectado a tu PC Windows, basta con capturar el template Base64 y pegarlo en la ficha del usuario (o migrar tus templates existentes).
