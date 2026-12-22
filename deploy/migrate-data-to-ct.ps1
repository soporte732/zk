<#
.SYNOPSIS
    Migra la base de datos SQLite (data/zkpanel.db) y respaldos (data/backups/)
    desde esta PC Windows hacia tu CT de Proxmox sin perder datos.

.EXAMPLE
    .\deploy\migrate-data-to-ct.ps1 -CtHost root@192.168.0.150
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$CtHost,

    [string]$RemoteDir = "/opt/zkpanel"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$LocalDataDir = Join-Path $ProjectRoot "data"
$LocalDb = Join-Path $LocalDataDir "zkpanel.db"

if (-not (Test-Path $LocalDb)) {
    Write-Error "No se encontró $LocalDb. Asegúrate de haber iniciado la app al menos una vez."
    exit 1
}

Write-Host "==> [1/4] Deteniendo zkpanel.service y respaldando BD actual en $CtHost..." -ForegroundColor Cyan
ssh $CtHost "systemctl stop zkpanel.service || true; mkdir -p $RemoteDir/data/backups; if [ -f $RemoteDir/data/zkpanel.db ]; then cp $RemoteDir/data/zkpanel.db $RemoteDir/data/backups/pre_migrate_`$(date +%Y%m%d_%H%M%S).db; fi"

Write-Host "==> [2/4] Subiendo data/zkpanel.db..." -ForegroundColor Cyan
scp $LocalDb "${CtHost}:${RemoteDir}/data/zkpanel.db"

$LocalBackups = Join-Path $LocalDataDir "backups"
if (Test-Path $LocalBackups) {
    $JsonFiles = Get-ChildItem -Path $LocalBackups -Filter "*.json"
    if ($JsonFiles.Count -gt 0) {
        Write-Host "==> [3/4] Subiendo $($JsonFiles.Count) respaldo(s) JSON..." -ForegroundColor Cyan
        scp "$LocalBackups\*.json" "${CtHost}:${RemoteDir}/data/backups/"
    }
}

Write-Host "==> [4/4] Ajustando permisos y reiniciando zkpanel.service..." -ForegroundColor Cyan
ssh $CtHost "rm -f $RemoteDir/data/zkpanel.db-wal $RemoteDir/data/zkpanel.db-shm; chown -R zkpanel:zkpanel $RemoteDir/data; systemctl start zkpanel.service; systemctl is-active zkpanel.service"

Write-Host "`nMigración completada exitosamente hacia $CtHost!" -ForegroundColor Green
