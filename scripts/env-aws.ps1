# Uso:  . .\scripts\env-aws.ps1   (vuelve a la cuenta real con el perfil 'taller3')
Remove-Item Env:AWS_ENDPOINT_URL, Env:AWS_SHARED_CREDENTIALS_FILE, Env:AWS_CONFIG_FILE, Env:AWS_CA_BUNDLE, Env:AWS_DISABLE_HOST_PREFIX_INJECTION, Env:AWS_EC2_METADATA_DISABLED -ErrorAction SilentlyContinue
$env:AWS_PROFILE        = "taller3"
# us-east-2 = region del proyecto "Sunrise Sprint": la SCP de proyectos bloquea S3/ECR/ECS en us-east-1
$env:AWS_REGION         = "us-east-2"
$env:AWS_DEFAULT_REGION = "us-east-2"
Write-Host "Apuntando a la cuenta AWS real (perfil taller3)" -ForegroundColor Yellow
aws sts get-caller-identity   # debe mostrar el ID de su cuenta, NO 000000000000
