# Construye las imagenes de API y UI con Podman, las publica en ECR y deja la referencia
# inmutable (repo@sha256:...) en la configuracion del stack de Pulumi (apiImage / uiImage).
# Requisitos: . .\scripts\env-aws.ps1 ; $env:PULUMI_CONFIG_PASSPHRASE ; stack 'aws' seleccionado
#             y repositorios ECR creados (primer pulumi up con deployServices=false).
# Uso:        powershell -ExecutionPolicy Bypass -File .\scripts\build-push.ps1 [-Tag v1]
param([string]$Tag = "")
$ErrorActionPreference = "Continue"
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not $Tag) { $Tag = Get-Date -Format "yyyyMMdd-HHmm" }
$region = if ($env:AWS_REGION) { $env:AWS_REGION } else { "us-east-2" }

$account = aws sts get-caller-identity --query Account --output text
if ($LASTEXITCODE -ne 0 -or $account -eq "000000000000") { throw "Apunte a la cuenta real primero: . .\scripts\env-aws.ps1" }
$registry = "$account.dkr.ecr.$region.amazonaws.com"

aws ecr get-login-password --region $region | podman login --username AWS --password-stdin $registry
if ($LASTEXITCODE -ne 0) { throw "No fue posible autenticarse en ECR con Podman" }

foreach ($name in "api", "ui") {
    $repo = "$registry/ner-prostata-$name"
    Write-Host "`n=== $name : build ===" -ForegroundColor Cyan
    podman build --platform linux/amd64 -t "${repo}:$Tag" ".\$name"
    if ($LASTEXITCODE -ne 0) { throw "Fallo el build de $name" }
    Write-Host "=== $name : push ===" -ForegroundColor Cyan
    $digestFile = Join-Path $env:TEMP "ner-digest-$name.txt"
    podman push --digestfile $digestFile "${repo}:$Tag"
    if ($LASTEXITCODE -ne 0) { throw "Fallo el push de $name" }
    $ref = "$repo@" + (Get-Content $digestFile -Raw).Trim()
    Push-Location infra
    pulumi config set "${name}Image" $ref
    Pop-Location
    Write-Host "$name -> $ref" -ForegroundColor Green
}
Write-Host "`nImagenes publicadas. Siguiente: cd infra; pulumi up"
