# Fase 3 - Arranca el AWS Emulator en Podman y copia sus credenciales/certificado a Windows.
# El estado del emulador vive en un volumen de Podman (no en una carpeta de Windows), porque las
# carpetas montadas desde Windows no permiten cambiar permisos ("Operation not permitted").
# Uso: powershell -ExecutionPolicy Bypass -File .\scripts\emulator-up.ps1
param([int]$Port = 9297)
$ErrorActionPreference = "Continue"
Set-Location (Split-Path $PSScriptRoot -Parent)

podman image exists aws-emulator
if ($LASTEXITCODE -ne 0) { podman build -t aws-emulator .\emulator; if ($LASTEXITCODE -ne 0) { throw "Fallo el build del emulador" } }

podman volume exists aws-emulator-data
if ($LASTEXITCODE -ne 0) { podman volume create aws-emulator-data | Out-Null }
podman rm -f aws-emulator 2>$null | Out-Null

# :U hace que Podman asigne el volumen al usuario del contenedor (uid 1000)
podman run -d --name aws-emulator --memory=2g -p "127.0.0.1:${Port}:${Port}" `
  -v "aws-emulator-data:/home/emulator/.aws/emulator:U" `
  aws-emulator -p $Port --telemetry off | Out-Null
if ($LASTEXITCODE -ne 0) { throw "No arranco el contenedor del emulador" }

Write-Host "Esperando a que el emulador genere credenciales y certificado..." -ForegroundColor Cyan
$ok = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep 2
    if ((podman ps --filter name=aws-emulator --format "{{.Names}}") -ne "aws-emulator") { break }
    podman exec aws-emulator test -f "/home/emulator/.aws/emulator/$Port/ca.pem" 2>$null
    if ($LASTEXITCODE -eq 0) { $ok = $true; break }
}
if (-not $ok) {
    Write-Host "El emulador no quedo listo. Ultimas lineas del log:" -ForegroundColor Red
    podman logs --tail 30 aws-emulator
    throw "Revise el log anterior"
}

$dest = "$env:USERPROFILE\.aws\emulator"
New-Item -ItemType Directory -Force $dest | Out-Null
podman cp "aws-emulator:/home/emulator/.aws/emulator/$Port" $dest
Write-Host "`nArchivos copiados a $dest\$Port :" -ForegroundColor Green
Get-ChildItem "$dest\$Port" | Select-Object Name, Length | Format-Table -AutoSize
podman logs --tail 5 aws-emulator
Write-Host "Emulador corriendo en https://127.0.0.1:$Port  |  logs: podman logs -f aws-emulator  |  detener: podman stop aws-emulator" -ForegroundColor Green
Write-Host "Siguiente: . .\scripts\env-emulator.ps1"
