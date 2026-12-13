import os
import sys
from pathlib import Path

os.environ["NER_FAKE"] = "1"
os.environ["API_KEY"] = "test-key"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

import app as api  # noqa: E402
from features import build_ficha, compute_features  # noqa: E402

api.API_KEY = "test-key"
TEXT = "Paciente de 72 años con adenocarcinoma Gleason score 3+4 , cT1cN0M0 ."


def test_health():
    with TestClient(api.app) as client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"


def test_predict_requires_key():
    with TestClient(api.app) as client:
        assert client.post("/predict", json={"text": TEXT}).status_code == 401


def test_predict_returns_entities_and_features():
    with TestClient(api.app) as client:
        r = client.post("/predict", json={"text": TEXT}, headers={"X-API-Key": "test-key"})
        body = r.json()
        assert r.status_code == 200
        labels = {e["entity"] for e in body["entities"]}
        assert {"EDAD", "GLEASON"} <= labels
        assert body["ficha"]["edad"] == ["72 años"]
        assert body["features"]["ent_GLEASON"] == 1


def test_rejects_empty_text():
    with TestClient(api.app) as client:
        r = client.post("/predict", json={"text": ""}, headers={"X-API-Key": "test-key"})
        assert r.status_code == 422


def test_feedback():
    with TestClient(api.app) as client:
        r = client.post("/feedback", headers={"X-API-Key": "test-key"},
                        json={"text": TEXT, "entity_text": "cT1cN0M0", "correct_label": "TNM"})
        assert r.status_code == 201


def test_features_and_ficha():
    ents = [{"entity": "EDAD", "text": "72 años", "score": 0.9, "start": 12, "end": 19},
            {"entity": "EDAD", "text": "72 años", "score": 0.8, "start": 40, "end": 47}]
    f = compute_features(TEXT, ents, n_subtokens=20, latency_ms=12.3)
    assert f["n_entities"] == 2 and f["ent_EDAD"] == 2 and f["min_score"] == 0.8
    assert build_ficha(ents)["edad"] == ["72 años"]


def test_expand_to_words():
    text = "Gleason score 3+4 , PSA en 9,9 ng/dl ."
    raw = [{"entity_group": "GLEASON", "score": 0.99, "start": 0, "end": 15},
           {"entity_group": "BIOMARCADOR", "score": 0.97, "start": 20, "end": 33}]
    ents = api._expand_to_words(text, raw)
    assert [e["text"] for e in ents] == ["Gleason score 3+4", "PSA en 9,9 ng/dl"]
