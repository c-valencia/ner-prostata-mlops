"""Publica artifacts/model.tar.gz en S3 bajo una clave inmutable por versión.

Uso: python scripts/publish_model.py --bucket <bucket> --version v1
"""
import argparse
import json
import sys
import tarfile
from pathlib import Path

import boto3
from botocore.exceptions import ClientError


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--bucket", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--prefix", default="ner-prostata")
    p.add_argument("--archive", default="artifacts/model.tar.gz")
    p.add_argument("--force", action="store_true", help="sobrescribir una versión existente")
    a = p.parse_args()

    archive = Path(a.archive)
    with tarfile.open(archive) as tar:
        card = json.load(tar.extractfile("model_card.json"))
    if card.get("version") != a.version:
        sys.exit(f"model_card.json dice versión {card.get('version')!r} y pediste {a.version!r}: revisa MODEL_VERSION")

    key = f"models/{a.prefix}/{a.version}/model.tar.gz"
    s3 = boto3.client("s3")
    try:
        s3.head_object(Bucket=a.bucket, Key=key)
        if not a.force:
            sys.exit(f"s3://{a.bucket}/{key} ya existe; las versiones son inmutables (usa --force solo si sabes lo que haces)")
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in ("404", "NoSuchKey", "NotFound"):
            raise
    s3.upload_file(str(archive), a.bucket, key,
                   ExtraArgs={"Metadata": {"test-f1": str(card.get("test_f1")), "mlflow-run": card.get("mlflow_run_id", "")}})
    print(f"publicado s3://{a.bucket}/{key}  (F1 test {card.get('test_f1')}, {archive.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
