"""Prueba de humo del despliegue: health, predicción, feedback, UI y registro en S3.

Uso: python scripts/smoke_test.py --api-url <url> --ui-url <url> --api-key <key> [--bucket <bucket>]
"""
import argparse
import sys
import time

import requests

NOTE = ("Paciente de 72 años con biopsia de próstata del 15/11/2018 : adenocarcinoma acinar de próstata "
        "Gleason score 3+4 , cT1cN0M0 , PSA en 9,9 ng/dl . Plan : inicio de goserelina y bicalutamida .")


def check(name, ok, detail=""):
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")
    return ok


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--api-url", required=True)
    p.add_argument("--ui-url")
    p.add_argument("--api-key", required=True)
    p.add_argument("--bucket")
    a = p.parse_args()
    api = a.api_url.rstrip("/")
    results = []

    h = requests.get(f"{api}/health", timeout=15)
    results.append(check("GET /health", h.ok and h.json().get("status") == "ok", h.text))

    r = requests.post(f"{api}/predict", json={"text": NOTE}, timeout=10)
    results.append(check("sin API key -> 401", r.status_code == 401))

    t0 = time.time()
    r = requests.post(f"{api}/predict", json={"text": NOTE}, headers={"X-API-Key": a.api_key}, timeout=60)
    body = r.json() if r.ok else {}
    labels = sorted({e["entity"] for e in body.get("entities", [])})
    results.append(check("POST /predict", r.ok and len(labels) >= 4,
                         f"{(time.time() - t0) * 1000:.0f} ms · entidades: {labels}"))

    f = requests.post(f"{api}/feedback", headers={"X-API-Key": a.api_key}, timeout=15,
                      json={"request_id": body.get("request_id"), "text": NOTE,
                            "entity_text": "cT1cN0M0", "correct_label": "TNM", "comment": "smoke test"})
    results.append(check("POST /feedback", f.status_code == 201))

    if a.ui_url:
        u = requests.get(f"{a.ui_url.rstrip('/')}/_stcore/health", timeout=15)
        results.append(check("UI Streamlit", u.ok, u.text))

    if a.bucket:
        import boto3
        time.sleep(3)
        n = boto3.client("s3").list_objects_v2(Bucket=a.bucket, Prefix="predictions/").get("KeyCount", 0)
        results.append(check("predicciones en S3", n > 0, f"{n} objetos"))

    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
