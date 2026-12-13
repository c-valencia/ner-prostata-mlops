# Espera a que la API y la UI desplegadas en ECS Express respondan sanas (reemplaza el waiter de Pulumi).
# Uso (desde la raiz del repo): powershell -ExecutionPolicy Bypass -File .\scripts\wait-healthy.ps1
param([int]$TimeoutMin = 15)
$ErrorActionPreference = "Continue"
Set-Location (Split-Path $PSScriptRoot -Parent)
$api = pulumi -C infra stack output api_url
$ui  = pulumi -C infra stack output ui_url
if (-not $api -or -not $ui) { throw "Faltan api_url / ui_url en el stack. Ejecute 'pulumi -C infra refresh --yes' y revise la consola de ECS." }
Write-Host "API: $api`nUI:  $ui" -ForegroundColor Cyan
$deadline = (Get-Date).AddMinutes($TimeoutMin)
$apiOk = $false; $uiOk = $false; $apiStreak = 0; $uiStreak = 0; $need = 3   # 3 respuestas sanas seguidas
while ((Get-Date) -lt $deadline -and -not ($apiOk -and $uiOk)) {
    try { $h = Invoke-RestMethod "$api/health" -TimeoutSec 10; if ($h.status -eq "ok") { $apiStreak++ } else { $apiStreak = 0 } } catch { $apiStreak = 0 }
    try { $u = Invoke-WebRequest "$ui/_stcore/health" -UseBasicParsing -TimeoutSec 10; if ($u.StatusCode -eq 200) { $uiStreak++ } else { $uiStreak = 0 } } catch { $uiStreak = 0 }
    $apiOk = $apiStreak -ge $need; $uiOk = $uiStreak -ge $need
    Write-Host ("{0:HH:mm:ss}  API {1}  |  UI {2}" -f (Get-Date), $(if ($apiOk) {"OK"} else {"esperando ($apiStreak/$need)"}), $(if ($uiOk) {"OK"} else {"esperando ($uiStreak/$need)"}))
    if (-not ($apiOk -and $uiOk)) { Start-Sleep 15 }
}
if ($apiOk -and $uiOk) {
    try { Invoke-RestMethod "$api/health" | ConvertTo-Json } catch {}
    Write-Host "Servicios sanos. UI: $ui" -ForegroundColor Green
} else {
    Write-Host "Tiempo agotado. Revise: aws logs tail /ecs/ner-prostata-api --since 20m" -ForegroundColor Red
}
