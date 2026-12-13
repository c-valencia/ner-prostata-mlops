# Fase 2 - Levanta API + UI en local con Podman (reemplaza docker compose).
# Uso: powershell -ExecutionPolicy Bypass -File .\scripts\local-up.ps1     -> UI en http://localhost:8501
param([string]$ApiKey = "dev-key")
$ErrorActionPreference = "Continue"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
if (-not (Test-Path "artifacts\model\config.json")) { throw "No existe artifacts\model: ejecute primero el notebook (fase 1)" }
New-Item -ItemType Directory -Force logs | Out-Null

podman network exists ner-net; if ($LASTEXITCODE -ne 0) { podman network create ner-net | Out-Null }
podman rm -f ner-api ner-ui 2>$null | Out-Null

podman build -t ner-api .\api; if ($LASTEXITCODE -ne 0) { throw "Fallo el build de la API" }
podman build -t ner-ui .\ui;   if ($LASTEXITCODE -ne 0) { throw "Fallo el build de la UI" }

podman run -d --name ner-api --network ner-net -p 8000:8000 `
  -e MODEL_DIR=/models/current -e API_KEY=$ApiKey -e LOG_DIR=/logs `
  -v "${root}\artifacts\model:/models/current:ro" -v "${root}\logs:/logs" ner-api
podman run -d --name ner-ui --network ner-net -p 8501:8501 `
  -e API_URL=http://ner-api:8000 -e API_KEY=$ApiKey ner-ui

Write-Host "Esperando a que la API cargue el modelo..." -ForegroundColor Cyan
for ($i = 0; $i -lt 30; $i++) {
    try { $h = Invoke-RestMethod http://localhost:8000/health -TimeoutSec 3; if ($h.status -eq "ok") { break } } catch {}
    Start-Sleep 3
}
Invoke-RestMethod http://localhost:8000/health | ConvertTo-Json
Write-Host "UI: http://localhost:8501   |   logs: podman logs -f ner-api   |   detener: .\scripts\local-down.ps1" -ForegroundColor Green
