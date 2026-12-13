# Fase 1 - Entorno de entrenamiento (.venv-train). Uso (desde la raiz del repo):
#   powershell -ExecutionPolicy Bypass -File .\scripts\fase1-entorno.ps1
$ErrorActionPreference = "Continue"
Set-Location (Split-Path $PSScriptRoot -Parent)

# Python 3.13 (ya instalado; el notebook se valido con 3.13). Las imagenes de contenedor usan 3.11 por su cuenta.
py -3.13 --version 2>$null
if ($LASTEXITCODE -ne 0) { throw "No se encontro Python 3.13 (py -3.13)." }

# Driver NVIDIA: las ruedas cu128 de PyTorch necesitan driver >= 570
$drv = (& nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>$null | Select-Object -First 1)
if ($drv -and [double]($drv.Split('.')[0]) -lt 570) {
    throw "Driver NVIDIA $drv es antiguo. Actualicelo (GeForce Game Ready para GTX 1650, Windows 11) desde https://www.nvidia.com/es-la/drivers/ , reinicie y vuelva a correr este script."
}

if (-not (Test-Path .venv-train)) { py -3.13 -m venv .venv-train }
$py = ".\.venv-train\Scripts\python.exe"
& $py -m pip install --upgrade pip --quiet

# Elegir la rueda de PyTorch segun la GPU: cu128 para GPUs desde Turing (RTX 20xx en adelante, incluye RTX 50xx), cu126 para anteriores
$cap = (& nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>$null | Select-Object -First 1)
if ($cap) {
    $index = "cu128"
    Write-Host "GPU con compute capability $cap -> PyTorch $index" -ForegroundColor Cyan
    & $py -m pip install torch --index-url "https://download.pytorch.org/whl/$index"
} else {
    Write-Host "No se detecto GPU NVIDIA: se instala PyTorch para CPU (entrenar sera lento; use el otro PC o Colab)" -ForegroundColor Yellow
    & $py -m pip install torch --index-url "https://download.pytorch.org/whl/cpu"
}

& $py -m pip install -r requirements-train.txt
if ($LASTEXITCODE -ne 0) { throw "Fallo la instalacion de requirements-train.txt" }
& $py -m ipykernel install --user --name ner-train --display-name "Python (ner-train)"

Write-Host "`n=== Verificacion ===" -ForegroundColor Cyan
& $py -c "import torch, transformers, datasets, mlflow, seqeval; print('torch', torch.__version__, '| cuda', torch.cuda.is_available(), '|', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'); print('transformers', transformers.__version__, '| mlflow', mlflow.__version__); import torch as t; print('VRAM GB', round(t.cuda.get_device_properties(0).total_memory/1e9,1) if t.cuda.is_available() else 0); x=t.randn(1024,1024,device='cuda' if t.cuda.is_available() else 'cpu'); print('prueba matmul OK', (x@x).shape)"
Write-Host "`nListo. Copie la seccion de Verificacion y peguela en el chat."
