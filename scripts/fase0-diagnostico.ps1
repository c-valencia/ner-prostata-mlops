# Fase 0 - Diagnostico del equipo. Uso (desde la raiz del repo):
#   powershell -ExecutionPolicy Bypass -File .\scripts\fase0-diagnostico.ps1
$ErrorActionPreference = "SilentlyContinue"
function Show($name, $cmd) {
    $out = & $cmd 2>&1 | Select-Object -First 1
    if ($LASTEXITCODE -eq 0 -and $out) { Write-Host ("[OK]    {0,-16} {1}" -f $name, $out) -ForegroundColor Green }
    else { Write-Host ("[FALTA] {0,-16}" -f $name) -ForegroundColor Yellow }
}
Write-Host "=== Sistema ==="
$os = Get-CimInstance Win32_OperatingSystem
$cs = Get-CimInstance Win32_ComputerSystem
"Windows:  {0} {1}" -f $os.Caption, $os.Version
"RAM:      {0:N1} GB" -f ($cs.TotalPhysicalMemory / 1GB)
"CPU:      {0}" -f (Get-CimInstance Win32_Processor | Select-Object -First 1).Name
Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Used -ne $null } | ForEach-Object { "Disco {0}:  {1:N0} GB libres" -f $_.Name, ($_.Free / 1GB) }
Write-Host "`n=== GPU ==="
$smi = & nvidia-smi --query-gpu=name,memory.total,driver_version,compute_cap --format=csv,noheader 2>&1
if ($LASTEXITCODE -eq 0) { "GPU:      $smi" } else { Write-Host "nvidia-smi no disponible (sin GPU NVIDIA o sin driver)" -ForegroundColor Yellow }
Write-Host "`n=== Herramientas ==="
Show "py launcher" { py --list }
Show "python 3.11" { py -3.11 --version }
Show "python (PATH)" { python --version }
Show "git" { git --version }
Show "aws cli" { aws --version }
Show "pulumi" { pulumi version }
Show "docker" { docker version --format "{{.Server.Version}}" }
Show "docker buildx" { docker buildx version }
Show "wsl" { wsl --status }
Write-Host "`nPythons instalados:"; py --list 2>&1
Write-Host "`nCopie TODA esta salida y peguela en el chat."
