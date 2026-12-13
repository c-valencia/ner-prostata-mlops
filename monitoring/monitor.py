"""Reporte de drift con Evidently: referencia (set de test) vs. predicciones de producción.

Ejemplos:
  python monitoring/monitor.py --current-dir logs/predictions          # docker compose local
  python monitoring/monitor.py --current-s3 s3://<bucket>/predictions/ # despliegue en AWS
"""
import argparse
import json
from pathlib import Path

import pandas as pd
from evidently import Report
from evidently.presets import DataDriftPreset

FEATURES = ["n_words", "n_chars", "digit_ratio", "upper_ratio", "subtokens_per_word",
            "n_entities", "mean_score", "min_score",
            "ent_BIOMARCADOR", "ent_CANCER", "ent_CIRUGIA", "ent_DOSIS", "ent_EDAD",
            "ent_FECHA", "ent_GLEASON", "ent_MEDICAMENTO", "ent_TNM", "ent_TRATAMIENTO"]


def load_dir(path: str) -> pd.DataFrame:
    records = [json.loads(f.read_text(encoding="utf-8")) for f in Path(path).rglob("*.json")]
    return pd.DataFrame([r["features"] for r in records])


def load_s3(uri: str, limit: int) -> pd.DataFrame:
    import boto3
    bucket, prefix = uri.removeprefix("s3://").split("/", 1)
    s3 = boto3.client("s3")
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        keys += [(o["LastModified"], o["Key"]) for o in page.get("Contents", [])]
    keys = [k for _, k in sorted(keys, reverse=True)[:limit]]       # las más recientes
    rows = [json.loads(s3.get_object(Bucket=bucket, Key=k)["Body"].read())["features"] for k in keys]
    return pd.DataFrame(rows)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--reference", default="monitoring/reference.csv")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--current-dir")
    src.add_argument("--current-s3")
    src.add_argument("--current-csv")
    p.add_argument("--limit", type=int, default=500)
    p.add_argument("--out", default="monitoring/drift_report.html")
    a = p.parse_args()

    ref = pd.read_csv(a.reference)[FEATURES]
    if a.current_dir:
        cur = load_dir(a.current_dir)
    elif a.current_s3:
        cur = load_s3(a.current_s3, a.limit)
    else:
        cur = pd.read_csv(a.current_csv)
    cur = cur[FEATURES]
    print(f"referencia={len(ref)} filas · producción={len(cur)} filas")

    snapshot = Report([DataDriftPreset()]).run(current_data=cur, reference_data=ref)
    snapshot.save_html(a.out)

    summary = snapshot.dict()
    for m in summary.get("metrics", []):
        name = str(m.get("metric_name", ""))
        if name.startswith("DriftedColumnsCount"):
            v = m["value"]
            print(f"columnas con drift: {v['count']:.0f} ({v['share']:.0%})")
    print("reporte:", a.out)


if __name__ == "__main__":
    main()
