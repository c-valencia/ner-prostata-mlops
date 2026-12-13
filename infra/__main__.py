"""Infraestructura del Taller 3 (Pulumi + Python).

Crea: bucket S3 (modelos, predicciones, feedback), repositorios ECR,
roles IAM, log groups y dos servicios ECS Express Mode (API + UI) que comparten un ALB HTTPS.

Stacks:
  local -> AWS Emulator (emulator=true): valida la IaC sin costo; usa una imagen de marcador.
  aws   -> cuenta real: usa las imágenes publicadas con Podman (apiImage / uiImage).
"""
import json
import os

import pulumi
import pulumi_aws as aws

cfg = pulumi.Config()
prefix = cfg.get("prefix") or "ner-prostata"
emulator = cfg.get_bool("emulator") or False
deploy_services = cfg.get_bool("deployServices")
deploy_services = True if deploy_services is None else deploy_services
model_version = cfg.get("modelVersion") or "v1"
api_key = cfg.require_secret("apiKey")
api_cpu, api_memory = cfg.get("apiCpu") or "1024", cfg.get("apiMemory") or "3072"
max_tasks = cfg.get_int("maxTasks") or 2
tags = {"project": prefix, "course": "taller3-mlops", "stack": pulumi.get_stack()}

# ---------------------------------------------------------------- proveedor
provider_opts = None
if emulator:
    endpoint = cfg.get("emulatorEndpoint") or "https://127.0.0.1:9297"
    services = ["s3", "ecr", "ecs", "iam", "sts", "logs", "ec2", "elbv2",
                "cloudwatch", "appautoscaling", "acm", "route53"]
    emulator_provider = aws.Provider(
        "emulator",
        region="us-east-1",
        endpoints=[{name: endpoint for name in services}],
        s3_use_path_style=True,                 # el emulador no resuelve bucket.s3.amazonaws.com
        skip_credentials_validation=True,
        skip_metadata_api_check=True,
        skip_region_validation=True,
        custom_ca_bundle=os.environ.get("AWS_CA_BUNDLE"),
        shared_credentials_files=[os.environ["AWS_SHARED_CREDENTIALS_FILE"]]
        if os.environ.get("AWS_SHARED_CREDENTIALS_FILE") else None,
    )
    provider_opts = pulumi.ResourceOptions(provider=emulator_provider)


def opts(**kwargs) -> pulumi.ResourceOptions:
    """ResourceOptions que incluyen el proveedor del emulador cuando aplica."""
    return pulumi.ResourceOptions.merge(provider_opts, pulumi.ResourceOptions(**kwargs))


def trust(service: str) -> str:
    return json.dumps({"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": service}, "Action": "sts:AssumeRole"}]})


# ---------------------------------------------------------------- S3
if emulator:
    # El proveedor de AWS lee las etiquetas del bucket con S3 Control, que antepone el ID de cuenta al
    # host (000000000000.127.0.0.1) y por eso nunca llega al emulador. En el stack local el bucket se
    # crea con la CLI (aws s3 mb) y aquí solo se referencia por nombre.
    bucket_name = pulumi.Output.from_input(cfg.get("emulatorBucket") or f"{prefix}-local")
    bucket_arn = bucket_name.apply(lambda n: f"arn:aws:s3:::{n}")
else:
    bucket = aws.s3.Bucket("artifacts", bucket_prefix=f"{prefix}-", force_destroy=True, tags=tags, opts=opts())
    bucket_name, bucket_arn = bucket.bucket, bucket.arn
aws.s3.BucketPublicAccessBlock("artifacts-private", bucket=bucket_name,
                               block_public_acls=True, block_public_policy=True,
                               ignore_public_acls=True, restrict_public_buckets=True, opts=opts())

# El modelo NO lo sube Pulumi: scripts/publish_model.py lo publica en una clave inmutable por versión
# (models/<prefix>/<version>/model.tar.gz). Así un rollback es solo cambiar modelVersion.
model_key = f"models/{prefix}/{model_version}/model.tar.gz"
model_uri = pulumi.Output.concat("s3://", bucket_name, "/", model_key)

# ---------------------------------------------------------------- ECR
# Las imágenes se construyen y publican con Podman (scripts/build-push.ps1), que deja en la
# configuración del stack la referencia inmutable (repo@sha256:...) en apiImage / uiImage.
placeholder = "public.ecr.aws/nginx/nginx:latest"
images = {}
for name in ("api", "ui"):
    repo = aws.ecr.Repository(f"{name}-repo", name=f"{prefix}-{name}", force_delete=True,
                              image_tag_mutability="MUTABLE",
                              image_scanning_configuration={"scan_on_push": True}, tags=tags, opts=opts())
    aws.ecr.LifecyclePolicy(f"{name}-lifecycle", repository=repo.name, opts=opts(), policy=json.dumps({
        "rules": [{"rulePriority": 1, "description": "conservar las 5 imágenes más recientes",
                   "selection": {"tagStatus": "any", "countType": "imageCountMoreThan", "countNumber": 5},
                   "action": {"type": "expire"}}]}))
    images[name] = cfg.get(f"{name}Image") or placeholder
    if deploy_services and not emulator and images[name] == placeholder:
        raise ValueError(f"Falta {name}Image: ejecute scripts/build-push.ps1 antes de desplegar los servicios")
    pulumi.export(f"{name}_repository", repo.repository_url)

# ---------------------------------------------------------------- logs
log_groups = {n: aws.cloudwatch.LogGroup(f"{n}-logs", name=f"/ecs/{prefix}-{n}", retention_in_days=7,
                                          tags=tags, opts=opts()) for n in ("api", "ui")}

# ---------------------------------------------------------------- IAM
execution_role = aws.iam.Role("execution-role", name=f"{prefix}-execution",
                              assume_role_policy=trust("ecs-tasks.amazonaws.com"), tags=tags, opts=opts())
exec_attach = aws.iam.RolePolicyAttachment(
    "execution-policy", role=execution_role.name, opts=opts(),
    policy_arn="arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy")

infrastructure_role = aws.iam.Role("infrastructure-role", name=f"{prefix}-express-infra",
                                   assume_role_policy=trust("ecs.amazonaws.com"), tags=tags, opts=opts())
infra_attach = aws.iam.RolePolicyAttachment(
    "infrastructure-policy", role=infrastructure_role.name, opts=opts(),
    policy_arn="arn:aws:iam::aws:policy/service-role/AmazonECSInfrastructureRoleforExpressGatewayServices")

api_task_role = aws.iam.Role("api-task-role", name=f"{prefix}-api-task",
                             assume_role_policy=trust("ecs-tasks.amazonaws.com"), tags=tags, opts=opts())
aws.iam.RolePolicy("api-task-s3", role=api_task_role.id, opts=opts(),
                   policy=bucket_arn.apply(lambda arn: json.dumps({"Version": "2012-10-17", "Statement": [
                       {"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": f"{arn}/models/*"},
                       {"Effect": "Allow", "Action": ["s3:PutObject"],
                        "Resource": [f"{arn}/predictions/*", f"{arn}/feedback/*"]}]})))

pulumi.export("bucket", bucket_name)
pulumi.export("model_uri", model_uri)

# ---------------------------------------------------------------- ECS Express Mode
if deploy_services:
    cluster = aws.ecs.Cluster("cluster", name=prefix, tags=tags, opts=opts())
    deps = [exec_attach, infra_attach]

    def endpoint_of(paths) -> str:
        """URL pública del servicio a partir de ingress_paths."""
        if not paths:
            return ""
        first = paths[0]
        url = first.get("endpoint") if isinstance(first, dict) else getattr(first, "endpoint", "")
        return url if (not url or url.startswith("http")) else f"https://{url}"

    api_service = aws.ecs.ExpressGatewayService(
        "api",
        service_name=f"{prefix}-api",
        cluster=cluster.name,
        execution_role_arn=execution_role.arn,
        infrastructure_role_arn=infrastructure_role.arn,
        task_role_arn=api_task_role.arn,
        cpu=api_cpu,
        memory=api_memory,
        health_check_path="/health",
        primary_container={
            "image": images["api"],
            "container_port": 8000,
            "environments": [
                {"name": "MODEL_S3_URI", "value": model_uri},
                {"name": "DATA_BUCKET", "value": bucket_name},
                {"name": "API_KEY", "value": api_key},
            ],
            "aws_logs_configurations": [{"log_group": log_groups["api"].name, "log_stream_prefix": "api"}],
        },
        scaling_targets=[{"min_task_count": 1, "max_task_count": max_tasks,
                          "auto_scaling_metric": "AVERAGE_CPU", "auto_scaling_target_value": 70}],
        wait_for_steady_state=False,   # el waiter del proveedor falla (ListServiceDeployments); la salud se verifica con scripts/wait-healthy.ps1
        tags=tags,
        opts=opts(depends_on=deps),
    )
    api_url = api_service.ingress_paths.apply(endpoint_of)

    ui_service = aws.ecs.ExpressGatewayService(
        "ui",
        service_name=f"{prefix}-ui",
        cluster=cluster.name,
        execution_role_arn=execution_role.arn,
        infrastructure_role_arn=infrastructure_role.arn,
        cpu="256",
        memory="512",
        health_check_path="/_stcore/health",
        primary_container={
            "image": images["ui"],
            "container_port": 8501,
            "environments": [{"name": "API_URL", "value": api_url},
                             {"name": "API_KEY", "value": api_key}],
            "aws_logs_configurations": [{"log_group": log_groups["ui"].name, "log_stream_prefix": "ui"}],
        },
        scaling_targets=[{"min_task_count": 1, "max_task_count": 1,
                          "auto_scaling_metric": "AVERAGE_CPU", "auto_scaling_target_value": 70}],
        wait_for_steady_state=False,   # el waiter del proveedor falla (ListServiceDeployments); la salud se verifica con scripts/wait-healthy.ps1
        tags=tags,
        opts=opts(depends_on=[exec_attach, infra_attach]),
    )
    pulumi.export("api_url", api_url)
    pulumi.export("ui_url", ui_service.ingress_paths.apply(endpoint_of))
    pulumi.export("api_service_arn", api_service.service_arn)
