"""Envía notas a la API para construir la referencia o simular tráfico de producción.

Ejemplos:
  # Referencia (set de test, sin alteraciones) contra la API local
  python monitoring/simulate_traffic.py --api-url http://localhost:8000 --out monitoring/reference.csv
  # Tráfico con drift contra la API desplegada (queda registrado en S3)
  python monitoring/simulate_traffic.py --api-url $env:API_URL --n 150 --drift abbrev
"""
import argparse
import json
import os
import random
import re

import pandas as pd
import requests

ABBREV = {"paciente": "pcte", "adenocarcinoma": "adenoca", "próstata": "prost", "radioterapia": "rt",
          "tratamiento": "tto", "diagnóstico": "dx", "biopsia": "bx", "antecedentes": "ant"}


def perturb(text: str, mode: str, rng: random.Random) -> str:
    if mode == "lower":
        return text.lower()
    if mode == "abbrev":
        return " ".join(ABBREV.get(w.lower(), w) for w in text.split())
    if mode == "typos":
        def typo(w):
            if len(w) > 4 and rng.random() < 0.3:
                i = rng.randrange(1, len(w) - 1)
                return w[:i] + w[i + 1] + w[i] + w[i + 2:]
            return w
        return " ".join(typo(w) for w in text.split())
    if mode == "upper":
        return text.upper()
    if mode == "nodigits":
        return re.sub(r"\d", "#", text)
    return text


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--api-url", default=os.getenv("API_URL", "http://localhost:8000"))
    p.add_argument("--api-key", default=os.getenv("API_KEY", "dev-key"))
    p.add_argument("--input", default="artifacts/reference_texts.jsonl")
    p.add_argument("--n", type=int, default=0, help="0 = todas las notas")
    p.add_argument("--drift", default="none", choices=["none", "lower", "abbrev", "typos", "upper", "nodigits"])
    p.add_argument("--out", help="CSV de features (para la referencia)")
    p.add_argument("--seed", type=int, default=7)
    a = p.parse_args()

    url = a.api_url.rstrip("/")
    url = url if url.startswith("http") else f"https://{url}"
    rng = random.Random(a.seed)
    texts = [json.loads(line)["text"] for line in open(a.input, encoding="utf-8")]
    if a.n:
        texts = rng.sample(texts, min(a.n, len(texts)))

    rows, errors = [], 0
    session = requests.Session()
    for i, t in enumerate(texts, 1):
        r = session.post(f"{url}/predict", json={"text": perturb(t, a.drift, rng)},
                         headers={"X-API-Key": a.api_key}, timeout=60)
        if r.ok:
            rows.append(r.json()["features"])
        else:
            errors += 1
        if i % 50 == 0:
            print(f"{i}/{len(texts)} enviadas")
    print(f"listo: {len(rows)} ok, {errors} errores, drift={a.drift}")
    if a.out:
        pd.DataFrame(rows).to_csv(a.out, index=False)
        print("referencia guardada en", a.out)


if __name__ == "__main__":
    main()
