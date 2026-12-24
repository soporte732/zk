# Changelog — ZKPanel Admin (ZKTeco inBio460)

## v1.2.0 (2026-12-24)
- **Usuarios Activos / Inactivos**: columna de estado, filtro **Todos / Activos / Inactivos** con contadores en vivo y botón rápido **Activar / Desactivar**.
- Al desactivar un usuario se conservan sus datos, huellas y niveles en SQLite mientras se revocan sus permisos `userauthorize` en el inBio460; al reactivarlo se restauran automáticamente.
- Migración automática de esquema SQLite (`is_active`) sin pérdida de datos.

## v1.1.0 (2026-12-24)
- **Nuevo diseño en Modo Claro** como tema predeterminado (tarjetas elevadas, contraste limpio y selector rápido Claro/Oscuro).
- **Versionado semántico** (`VERSION` + tags Git) visible en la barra lateral, pantalla de inicio y API.
- **Autoactualizador de versiones mejorado**: compara versión local vs versión remota en GitHub, muestra historial de cambios pendientes, aviso automático en la barra superior y estado del temporizador `systemd`.

## v1.0.0 (2026-12-22)
- Lanzamiento inicial para ZKTeco inBio460 (driver TCP nativo en Python, sin Wine ni DLLs).
- Monitoreo en tiempo real (`RTLog` vía SSE), control de 4 puertas y 4 salidas auxiliares, renombrado de puertas en toda la interfaz.
- Gestión de usuarios, huellas (`templatev10`), Niveles de Acceso con filtro de Activos/No activos, y Horarios semanales visuales de 24h.
- Sincronización bidireccional (Diff / Pull / Push) y sistema de Respaldo y Restauración JSON con SHA-256.
- Instalador automático desde el shell de Proxmox VE (`deploy/create-proxmox-ct.sh`) y migrador de datos.
