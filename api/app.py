"""API de inferencia NER para notas clínicas de próstata (FastAPI)."""
from __future__ import annotations

import json
import logging
import os
import re
import tarfile
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from features import build_ficha, compute_features

MODEL_DIR = Path(os.getenv("MODEL_DIR", "/tmp/model"))
MODEL_S3_URI = os.getenv("MODEL_S3_URI", "")          # s3://bucket/models/.../model.tar.gz
DATA_BUCKET = os.getenv("DATA_BUCKET", "")            # predicciones y feedback
LOG_DIR = os.getenv("LOG_DIR", "")                    # alternativa local a S3 (docker compose)
API_KEY = os.getenv("API_KEY", "")
LOG_TEXT = os.getenv("LOG_TEXT", "false").lower() == "true"
FAKE_MODEL = os.getenv("NER_FAKE", "0") == "1"        # solo para pruebas unitarias
MAX_CHARS = 5000

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("ner-api")
state: dict = {}


# ---------- carga del modelo ----------
def _download_from_s3(uri: str, target: Path) -> None:
    import boto3
    bucket, key = uri.removeprefix("s3://").split("/", 1)
    target.mkdir(parents=True, exist_ok=True)
    archive = target.parent / "model.tar.gz"
    boto3.client("s3").download_file(bucket, key, str(archive))
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(target, filter="data")
    archive.unlink(missing_ok=True)


class _FakeNER:
    """Modelo de juguete para pruebas: marca 'Gleason x+y' y 'NN años'."""
    patterns = [("GLEASON", r"Gleason(?: score)? \d\+\d"), ("EDAD", r"\d{2} años")]

    def __call__(self, text):
        out = []
        for label, pat in self.patterns:
            for m in re.finditer(pat, text, flags=re.I):
                out.append({"entity_group": label, "score": 0.99, "start": m.start(), "end": m.end()})
        return sorted(out, key=lambda e: e["start"])


def load_model() -> None:
    if FAKE_MODEL:
        state.update(ner=_FakeNER(), tokenizer=None, card={"name": "fake", "version": "test"})
        return
    from transformers import AutoModelForTokenClassification, AutoTokenizer, pipeline
    if MODEL_S3_URI and not (MODEL_DIR / "config.json").exists():
        t0 = time.time()
        _download_from_s3(MODEL_S3_URI, MODEL_DIR)
        log.info(json.dumps({"event": "model_downloaded", "seconds": round(time.time() - t0, 1)}))
    tokenizer = AutoTokenizer.from_pretrained(MODEL_DIR, model_max_length=512)
    model = AutoModelForTokenClassification.from_pretrained(MODEL_DIR)
    ner = pipeline("token-classification", model=model, tokenizer=tokenizer,
                   aggregation_strategy="first", stride=64, device=-1)
    card_path = MODEL_DIR / "model_card.json"
    card = json.loads(card_path.read_text(encoding="utf-8")) if card_path.exists() else {}
    state.update(ner=ner, tokenizer=tokenizer, card=card)
    log.info(json.dumps({"event": "model_loaded", "version": card.get("version")}))


@asynccontextmanager
async def lifespan(_: FastAPI):
    load_model()
    yield


app = FastAPI(title="NER próstata", version="1.0", lifespan=lifespan)


# ---------- esquemas ----------
class PredictRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_CHARS)


class Entity(BaseModel):
    entity: str
    text: str
    start: int
    end: int
    score: float


class FeedbackRequest(BaseModel):
    request_id: str | None = None
    text: str = Field(..., max_length=MAX_CHARS)
    entity_text: str
    predicted_label: str | None = None
    correct_label: str          # p. ej. "GLEASON" o "NO_ES_ENTIDAD"
    comment: str | None = None


# ---------- utilidades ----------
def _check_key(x_api_key: str | None) -> None:
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="API key inválida")


def _persist(prefix: str, record: dict) -> None:
    """Guarda el registro en S3 (producción) o en LOG_DIR (local). Nunca rompe la petición."""
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    name = f"{record.get('request_id', uuid.uuid4().hex)}.json"
    body = json.dumps(record, ensure_ascii=False)
    try:
        if DATA_BUCKET:
            import boto3
            boto3.client("s3").put_object(Bucket=DATA_BUCKET, Key=f"{prefix}/dt={day}/{name}",
                                          Body=body.encode("utf-8"), ContentType="application/json")
        elif LOG_DIR:
            folder = Path(LOG_DIR) / prefix / f"dt={day}"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(body, encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        log.warning(json.dumps({"event": "persist_error", "prefix": prefix, "error": str(exc)}))


def _expand_to_words(text: str, raw: list[dict]) -> list[dict]:
    """Ajusta cada entidad a palabras completas separadas por espacios.

    El dataset BIO etiqueta tokens separados por espacio ("3+4", "ng/dl"), pero el tokenizer
    parte la puntuación y la predicción puede quedar cortada ("Gleason score 3"). Se extiende
    el span hasta los espacios vecinos y se fusionan entidades contiguas del mismo tipo.
    """
    out: list[dict] = []
    for e in sorted(raw, key=lambda x: x["start"]):
        start, end = int(e["start"]), int(e["end"])
        while start > 0 and not text[start - 1].isspace():
            start -= 1
        while end < len(text) and not text[end].isspace():
            end += 1
        ent = {"entity": e["entity_group"], "start": start, "end": end, "score": float(e["score"])}
        if out and ent["start"] <= out[-1]["end"]:
            prev = out[-1]
            if prev["entity"] == ent["entity"] or ent["start"] < prev["end"]:
                prev["end"] = max(prev["end"], ent["end"])
                prev["score"] = min(prev["score"], ent["score"])
                continue
        out.append(ent)
    for ent in out:
        ent["text"] = text[ent["start"]:ent["end"]]
        ent["score"] = round(ent["score"], 4)
    return [{k: ent[k] for k in ("entity", "text", "start", "end", "score")} for ent in out]


# ---------- endpoints ----------
@app.get("/health")
def health():
    card = state.get("card", {})
    return {"status": "ok" if "ner" in state else "loading",
            "model": card.get("name"), "model_version": card.get("version"), "test_f1": card.get("test_f1")}


@app.post("/predict")
def predict(req: PredictRequest, background: BackgroundTasks, x_api_key: str | None = Header(default=None)):
    _check_key(x_api_key)
    t0 = time.perf_counter()
    raw = state["ner"](req.text)
    entities = _expand_to_words(req.text, raw)
    tok = state.get("tokenizer")
    n_sub = len(tok(req.text, add_special_tokens=False)["input_ids"]) if tok else len(req.text.split())
    latency_ms = (time.perf_counter() - t0) * 1000
    features = compute_features(req.text, entities, n_sub, latency_ms)
    request_id = uuid.uuid4().hex
    response = {
        "request_id": request_id,
        "model_version": state["card"].get("version"),
        "entities": entities,
        "ficha": build_ficha(entities),
        "features": features,
    }
    record = {"request_id": request_id, "ts": datetime.now(timezone.utc).isoformat(),
              "model_version": response["model_version"], "features": features,
              "entities": [{k: e[k] for k in ("entity", "score")} for e in entities]}
    if LOG_TEXT:
        record["text"] = req.text
    log.info(json.dumps({"event": "prediction", "request_id": request_id,
                         "model_version": record["model_version"], **features}))
    background.add_task(_persist, "predictions", record)
    return response


@app.post("/feedback", status_code=201)
def feedback(req: FeedbackRequest, background: BackgroundTasks, x_api_key: str | None = Header(default=None)):
    _check_key(x_api_key)
    record = {"request_id": req.request_id or uuid.uuid4().hex,
              "ts": datetime.now(timezone.utc).isoformat(),
              "model_version": state.get("card", {}).get("version"), **req.model_dump()}
    background.add_task(_persist, "feedback", record)
    return {"stored": True, "request_id": record["request_id"]}
