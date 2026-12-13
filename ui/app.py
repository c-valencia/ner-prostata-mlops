"""Interfaz Streamlit del extractor de entidades clínicas (próstata)."""
import html
import json
import os

import pandas as pd
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
if not API_URL.startswith("http"):
    API_URL = f"https://{API_URL}"
API_KEY = os.getenv("API_KEY", "")
HEADERS = {"X-API-Key": API_KEY} if API_KEY else {}

COLORS = {"EDAD": "#fde68a", "CANCER": "#fca5a5", "GLEASON": "#f9a8d4", "BIOMARCADOR": "#a5f3fc",
          "TNM": "#c4b5fd", "FECHA": "#bbf7d0", "TRATAMIENTO": "#fdba74", "DOSIS": "#bfdbfe",
          "MEDICAMENTO": "#d9f99d", "CIRUGIA": "#e9d5ff"}
EXAMPLES = {
    "Biopsia y estadificación": "BIOPSIA DE PROSTATA 15/11/2018 : lóbulo derecho , adenocarcinoma Gleason score 3+4 3 + 4 , cT1cN0M0 .",
    "Plan de hormonoterapia": "Paciente de 72 años . plan : se ordena inicio de goserelina y bicalutamida , ordeno ciclo 1 ( 29/11/2023 ) .",
    "Radioterapia completada": "Paciente a teleconsulta ( agosto 29 de 2022 ) completo tratamiento con radioterapia imrt a pelvis ptv 7800cgy ( 5600cgy - 2200cgy ) .",
}
FICHA_LABELS = {"edad": "Edad", "diagnostico": "Diagnóstico", "gleason": "Gleason", "tnm": "TNM",
                "biomarcadores": "Biomarcadores", "medicamentos": "Medicamentos", "tratamientos": "Tratamientos",
                "dosis": "Dosis", "cirugias": "Cirugías", "fechas": "Fechas"}

st.set_page_config(page_title="NER próstata", page_icon="🩺", layout="wide")


@st.cache_data(ttl=30)
def get_health():
    try:
        return requests.get(f"{API_URL}/health", timeout=5).json()
    except requests.RequestException as exc:
        return {"status": f"sin conexión ({exc.__class__.__name__})"}


def highlight(text: str, entities: list[dict]) -> str:
    out, pos = [], 0
    for e in sorted(entities, key=lambda x: x["start"]):
        if e["start"] < pos:
            continue
        out.append(html.escape(text[pos:e["start"]]))
        color = COLORS.get(e["entity"], "#e5e7eb")
        out.append(f'<span style="background:{color};color:#1f1e1c;padding:2px 6px;border-radius:5px">'
                   f'{html.escape(text[e["start"]:e["end"]])}'
                   f'<small style="font-size:10px;font-weight:700;margin-left:4px;opacity:.7">{e["entity"]}</small></span>')
        pos = e["end"]
    out.append(html.escape(text[pos:]))
    return f'<div style="line-height:2.2;font-size:15px">{"".join(out)}</div>'


# ---------- barra lateral ----------
with st.sidebar:
    st.subheader("Servicio")
    h = get_health()
    st.write(f"**Estado API:** {h.get('status')}")
    st.write(f"**Modelo:** {h.get('model')} {h.get('model_version') or ''}")
    if h.get("test_f1"):
        st.write(f"**F1 test:** {h['test_f1']:.3f}")
    st.subheader("Ejemplos")
    for name, txt in EXAMPLES.items():
        if st.button(name, width="stretch"):
            st.session_state["text"] = txt
    st.subheader("Leyenda")
    st.markdown(" ".join(f'<span style="background:{c};color:#1f1e1c;padding:1px 6px;border-radius:4px;font-size:11px">{k}</span>'
                         for k, c in COLORS.items()), unsafe_allow_html=True)

# ---------- panel principal ----------
st.title("Extractor de entidades clínicas · próstata")
text = st.text_area("Nota clínica", key="text", height=140,
                    placeholder="Pega aquí una nota clínica anonimizada…")

if st.button("Extraer entidades", type="primary", disabled=not text.strip()):
    try:
        r = requests.post(f"{API_URL}/predict", json={"text": text}, headers=HEADERS, timeout=60)
        r.raise_for_status()
        st.session_state["result"] = {"text": text, **r.json()}
    except requests.RequestException as exc:
        st.error(f"No fue posible consultar la API: {exc}")

res = st.session_state.get("result")
if res:
    st.markdown(highlight(res["text"], res["entities"]), unsafe_allow_html=True)
    st.caption(f"Modelo {res['model_version']} · {res['features']['latency_ms']} ms · "
               f"{res['features']['n_entities']} entidades")

    st.subheader("Ficha del paciente")
    filled = [(FICHA_LABELS[k], ", ".join(v)) for k, v in res["ficha"].items() if v]
    cols = st.columns(4)
    for i, (label, value) in enumerate(filled):
        cols[i % 4].metric(label, value)

    st.subheader("Entidades")
    df = pd.DataFrame(res["entities"])
    if not df.empty:
        st.dataframe(df[["entity", "text", "score"]].rename(columns={"entity": "Entidad", "text": "Texto", "score": "Confianza"}),
                     width="stretch", hide_index=True,
                     column_config={"Confianza": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.2f")})

        with st.expander("Reportar corrección"):
            with st.form("feedback"):
                idx = st.selectbox("Entidad", range(len(df)), format_func=lambda i: f"{df.iloc[i]['text']} ({df.iloc[i]['entity']})")
                correct = st.selectbox("Etiqueta correcta", list(COLORS) + ["NO_ES_ENTIDAD"])
                comment = st.text_input("Comentario (opcional)")
                if st.form_submit_button("Enviar corrección"):
                    payload = {"request_id": res["request_id"], "text": res["text"],
                               "entity_text": df.iloc[idx]["text"], "predicted_label": df.iloc[idx]["entity"],
                               "correct_label": correct, "comment": comment or None}
                    fr = requests.post(f"{API_URL}/feedback", json=payload, headers=HEADERS, timeout=15)
                    st.success("Corrección guardada para el próximo reentrenamiento") if fr.ok else st.error(fr.text)

    st.download_button("Descargar JSON", json.dumps(res, ensure_ascii=False, indent=2),
                       file_name=f"ner_{res['request_id']}.json", mime="application/json")
