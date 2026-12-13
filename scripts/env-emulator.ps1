# Uso:  . .\scripts\env-emulator.ps1      (con el punto inicial, para que aplique a la sesión actual)
$port = 9297
$dir  = "$env:USERPROFILE\.aws\emulator\$port"
Remove-Item Env:AWS_PROFILE, Env:AWS_ACCESS_KEY_ID, Env:AWS_SECRET_ACCESS_KEY, Env:AWS_SESSION_TOKEN -ErrorAction SilentlyContinue
$env:AWS_ENDPOINT_URL            = "https://127.0.0.1:$port"
$env:AWS_SHARED_CREDENTIALS_FILE = "$dir\emulator_credentials"
$env:AWS_CONFIG_FILE             = "$dir\config"
$env:AWS_CA_BUNDLE               = "$dir\ca.pem"
$env:AWS_EC2_METADATA_DISABLED   = "true"
$env:AWS_DISABLE_HOST_PREFIX_INJECTION = "true"   # la CLI no antepone prefijos al host (data-127.0.0.1)
$env:AWS_REGION                  = "us-east-1"
$env:AWS_DEFAULT_REGION          = "us-east-1"
Write-Host "Apuntando al AWS Emulator en $env:AWS_ENDPOINT_URL" -ForegroundColor Green
aws sts get-caller-identity   # debe mostrar la cuenta 000000000000
