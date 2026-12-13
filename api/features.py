"""Features de monitoreo y ficha estructurada. Las usa la API para producción y referencia."""
from __future__ import annotations

ENTITY_TYPES = ["BIOMARCADOR", "CANCER", "CIRUGIA", "DOSIS", "EDAD",
                "FECHA", "GLEASON", "MEDICAMENTO", "TNM", "TRATAMIENTO"]

FICHA_FIELDS = {
    "EDAD": "edad", "CANCER": "diagnostico", "GLEASON": "gleason", "TNM": "tnm",
    "BIOMARCADOR": "biomarcadores", "MEDICAMENTO": "medicamentos", "TRATAMIENTO": "tratamientos",
    "DOSIS": "dosis", "CIRUGIA": "cirugias", "FECHA": "fechas",
}


def build_ficha(entities: list[dict]) -> dict:
    """Agrupa las entidades por campo de la ficha, sin duplicados y en orden de aparición."""
    ficha: dict[str, list[str]] = {field: [] for field in FICHA_FIELDS.values()}
    for ent in entities:
        field = FICHA_FIELDS.get(ent["entity"])
        if field and ent["text"] not in ficha[field]:
            ficha[field].append(ent["text"])
    return ficha


def compute_features(text: str, entities: list[dict], n_subtokens: int, latency_ms: float) -> dict:
    """Features numéricas que se comparan contra la referencia en Evidently."""
    words = text.split()
    n_words = max(len(words), 1)
    n_chars = max(len(text), 1)
    letters = [c for c in text if c.isalpha()]
    scores = [e["score"] for e in entities]
    feats = {
        "n_chars": len(text),
        "n_words": len(words),
        "digit_ratio": round(sum(c.isdigit() for c in text) / n_chars, 4),
        "upper_ratio": round(sum(c.isupper() for c in letters) / max(len(letters), 1), 4),
        "subtokens_per_word": round(n_subtokens / n_words, 4),
        "n_entities": len(entities),
        "mean_score": round(sum(scores) / len(scores), 4) if scores else None,
        "min_score": round(min(scores), 4) if scores else None,
        "latency_ms": round(latency_ms, 1),
    }
    for etype in ENTITY_TYPES:
        feats[f"ent_{etype}"] = sum(1 for e in entities if e["entity"] == etype)
    return feats
