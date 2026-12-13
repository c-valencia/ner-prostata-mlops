# Bitácora de implementación · Taller 3 MLOps

**Proyecto:** Extractor de entidades clínicas (NER) en notas de cáncer de próstata
**Equipo de trabajo:** portátil del grupo (Windows 11)
**Guía de referencia:** `guia_tecnica_taller3_mlops.md`

Esta bitácora registra lo que se ejecutó, en qué orden y qué resultó. También interpreta los resultados y anota dónde la implementación se apartó de la guía y por qué. Las capturas se guardan aparte, en `docs/capturas/`; el lugar de cada una está marcado con 📷.

| Fase | Estado | Fecha |
|---|---|---|
| 0. Diagnóstico e instalación | ✅ Completa | 12-dic-2026 |
| 1. Entrenamiento del modelo | ✅ Completa (F1 test 0,967) | 12-dic-2026 |
| 2. Aplicación en local con Podman | ✅ Completa | 13-dic-2026 |
| 3. Infraestructura en AWS Emulator | ✅ Completa (19 recursos, ciclo up/destroy/up) | 13-dic-2026 |
| 4. Cuenta AWS | ✅ Completa (usuario `taller3-deployer`, región us-east-2) | 13-dic-2026 |
| 5. Despliegue en AWS | ✅ Completa (API + UI en ECS Express, smoke test 6/6, monitoreo) | 13-dic-2026 |

---

## Cambios respecto a la guía técnica

| Tema | Guía original | Implementación real | Motivo |
|---|---|---|---|
| Motor de contenedores | Docker Desktop + Docker Compose | **Podman** (`podman machine` sobre WSL2) | Decisión del grupo |
| Levantar API + UI en local | `docker compose up` | `scripts/local-up.ps1` y `local-down.ps1` | Script propio con `podman build` y `podman run`, sin depender de un proveedor de compose |
| Bucket S3 en el emulador | Pulumi lo creaba | Se crea con `aws s3 mb` y Pulumi lo referencia (solo stack `local`) | La API S3 Control no llega al emulador (ver 3.5) |
| Región de AWS | us-east-1 | **us-east-2 (Ohio)** | La cuenta es del nuevo esquema por proyectos; su SCP bloquea S3/ECR/ECS en us-east-1 (ver 5.2) |
| Imágenes para AWS | Pulumi las construía con `pulumi-docker-build` | `scripts/build-push.ps1` con Podman publica en ECR y deja la referencia `repo@sha256:…` en la configuración de Pulumi | `pulumi-docker-build` necesita el demonio de Docker. Así la infraestructura queda desacoplada de la herramienta de build. |
| Python | 3.11 | **3.13** (ya instalado en el equipo) | El pipeline se había validado también con 3.13; las imágenes de contenedor siguen usando 3.11 internamente |
| Lote de entrenamiento | 16 | **8 por paso × 2 de acumulación** (lote efectivo 16) | La GTX 1650 tiene 4 GB de VRAM |
| Entidades en la API | Span tal como lo devuelve el pipeline | Se extiende a la palabra completa (`_expand_to_words`) | Corrige entidades cortadas en la puntuación, como `3+4` o `ng/dl` (ver fase 1) |

---

## Fase 0 · Diagnóstico e instalación

### 0.1 Diagnóstico del equipo

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\fase0-diagnostico.ps1
```

El script consulta el sistema operativo, la RAM, la CPU, el espacio en disco, la GPU (con `nvidia-smi`) y las herramientas instaladas. `-ExecutionPolicy Bypass` permite ejecutar el script sin cambiar la política global de PowerShell.

**Resultado:**

| Recurso | Valor | Lectura |
|---|---|---|
| Sistema | Windows 11 Home 10.0.26300 | Compatible con WSL2 y Podman |
| RAM | 29,9 GB | Suficiente para entrenar y correr contenedores a la vez |
| CPU | AMD Ryzen 5 3550H (4 núcleos / 8 hilos) | Adecuada; es el cuello de botella al construir imágenes |
| Disco | C: 72 GB libres (SSD NVMe) · D: 764 GB libres (HDD SATA) | El proyecto está en D:, un disco mecánico; eso influye en los tiempos de guardado |
| GPU | NVIDIA GeForce GTX 1650, 4 GB, compute capability 7.5, driver 555.97 | Sirve para BETO base con ajustes; el driver era antiguo para CUDA 12.8 |
| Python | 3.13.14 | Se usa tal cual |
| Faltantes | Git, AWS CLI, Pulumi, Docker/Podman, WSL | Se instalan en 0.2 |

📷 `00_diagnostico.png`: salida del script de diagnóstico.

### 0.2 Driver NVIDIA

Se instaló el **NVIDIA Studio Driver 621.47** (1-dic-2026), con instalación personalizada y la opción *instalación limpia*.

- **Por qué:** las ruedas de PyTorch compiladas para CUDA 12.8 (`cu128`) requieren driver 570 o superior, y el equipo tenía 555.97.
- **Por qué Studio:** es la misma versión que Game Ready, pero de la rama orientada a estabilidad en trabajo de cómputo y creación.

### 0.3 Herramientas (PowerShell como administrador)

```powershell
winget install -e --id Git.Git
winget install -e --id Amazon.AWSCLI
winget install -e --id Pulumi.Pulumi
winget install -e --id RedHat.Podman
wsl --install --no-distribution
```

| Comando | Qué instala | Para qué se usa en el taller |
|---|---|---|
| `Git.Git` | Control de versiones | Repositorio del grupo |
| `Amazon.AWSCLI` | CLI de AWS v2 | Verificar recursos en el emulador y en AWS, autenticar Podman contra ECR, leer logs |
| `Pulumi.Pulumi` | CLI de Pulumi | Infraestructura como código en Python |
| `RedHat.Podman` | Motor de contenedores sin demonio | Construir y correr la API, la UI y el AWS Emulator |
| `wsl --install --no-distribution` | Subsistema de Windows para Linux (WSL2), sin instalar ninguna distribución | Podman en Windows corre los contenedores dentro de una máquina virtual WSL2 |

Después se reinició el equipo una sola vez, para aplicar el driver y WSL juntos.

### 0.4 Máquina de Podman

```powershell
podman machine init --cpus 4 --memory 8192 --disk-size 60
podman machine start
```

- **`init`** crea la máquina virtual Linux donde corren los contenedores. Se le asignaron 4 CPU, 8 GB de RAM (de 30 disponibles) y 60 GB de disco.
- **`start`** la enciende. En la verificación respondió `already running`, es decir, ya estaba activa.
- La máquina se detiene al apagar el equipo. Antes de cada sesión hay que revisar con `podman machine list` y, si hace falta, ejecutar `podman machine start`.

### 0.5 Entorno de entrenamiento

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\fase1-entorno.ps1
```

El script hace cinco cosas:
1. Verifica Python 3.13 y que el driver NVIDIA sea 570 o superior.
2. Crea el entorno virtual `.venv-train`.
3. Instala PyTorch con CUDA 12.8 desde `https://download.pytorch.org/whl/cu128`.
4. Instala `requirements-train.txt` (transformers, datasets, accelerate, seqeval, MLflow 2.x, JupyterLab) y registra el kernel de Jupyter `ner-train`.
5. Verifica que la GPU funcione con una multiplicación de matrices en CUDA.

**Resultado:**
```text
torch 2.11.0+cu128 | cuda True | NVIDIA GeForce GTX 1650
transformers 4.57.6 | mlflow 2.22.5
VRAM GB 4.3
prueba matmul OK torch.Size([1024, 1024])
```

**Interpretación:** PyTorch detecta la GPU (`cuda True`) y la puede usar. Las versiones coinciden con las que se usaron al validar el notebook.

📷 `01_entorno_verificacion.png`

---

## Fase 1 · Entrenamiento del modelo

### 1.1 Ajuste del notebook a 4 GB de VRAM

En `notebooks/01_entrenamiento_ner_prostata.ipynb` (celdas 1 y 8):

```python
BATCH_SIZE = 8                  # oraciones por paso en la GPU
GRAD_ACCUM = 2                  # se acumulan 2 pasos antes de actualizar pesos -> lote efectivo 16
GRADIENT_CHECKPOINTING = False  # reserva por si hay "CUDA out of memory"
```

La acumulación de gradiente reproduce un lote de 16, el mejor de BETO en el taller de PLN, ocupando la memoria de un lote de 8. El entrenamiento usa además `fp16` (media precisión), que reduce la memoria de las activaciones.

### 1.2 Ejecución

```powershell
.\.venv-train\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks\01_entrenamiento_ner_prostata.ipynb --output 01_entrenamiento_ner_prostata_ejecutado.ipynb --ExecutePreprocessor.timeout=-1 --ExecutePreprocessor.kernel_name=ner-train
```

| Parte | Significado |
|---|---|
| `nbconvert --to notebook --execute` | Ejecuta todas las celdas sin abrir Jupyter y guarda una copia con las salidas |
| `--output …_ejecutado.ipynb` | El notebook original queda intacto; el ejecutado es la evidencia |
| `--ExecutePreprocessor.timeout=-1` | Sin límite de tiempo por celda; el entrenamiento dura más de una hora |
| `--ExecutePreprocessor.kernel_name=ner-train` | Usa el kernel del entorno `.venv-train` |

**Advertencias que aparecieron y no afectan el resultado:**
- `Proactor event loop does not implement add_reader…`: detalle de cómo Jupyter se comunica con el kernel en Windows; se resuelve solo.
- `Kernel is running over TCP without encryption`: el kernel y nbconvert se comunican por un puerto local del mismo equipo; no sale nada a la red.
- `Xet Storage is enabled… hf_xet not installed`: Hugging Face descargó BETO por HTTP normal en lugar de su protocolo optimizado.
- `Some weights … are newly initialized: classifier.bias, classifier.weight`: es lo esperado. BETO trae el cuerpo preentrenado, y la capa de clasificación de las 21 etiquetas BIO se crea nueva y se entrena en el fine-tuning.
- `early stopping required metric_for_best_model, but did not find eval_f1`: sale en la celda 9, cuando se evalúa con prefijos `val_` y `test_`. Ocurre después del entrenamiento, así que no afectó al early stopping.

📷 `02_nbconvert_inicio.png`

### 1.3 Validación de datos (celdas 3 y 4)

| Partición | Oraciones | Tokens |
|---|---|---|
| train | 3.106 | 67.934 |
| validation | 929 | 16.803 |
| test | 991 | 20.862 |

Se detectaron y corrigieron a `O` **2 etiquetas inválidas**, ambas sobre el token `.`:

| Archivo | Línea | Etiqueta inválida |
|---|---|---|
| `validation_cleaned.bio` | 1401 | `,` |
| `testing_cleaned.bio` | 17566 | `0` |

La validación evita que una etiqueta mal escrita rompa el entrenamiento o cree una clase fantasma. Las correcciones quedaron registradas en MLflow (`data_quality/label_fixes.json`) como evidencia de calidad de datos.

**Distribución de entidades (menciones B-):**

| Entidad | Train | Validación | Test |
|---|---|---|---|
| FECHA | 1.262 | 319 | 401 |
| CANCER | 1.207 | 296 | 364 |
| TRATAMIENTO | 1.130 | 158 | 250 |
| BIOMARCADOR | 895 | 197 | 207 |
| DOSIS | 785 | 107 | 188 |
| GLEASON | 598 | 148 | 160 |
| MEDICAMENTO | 483 | 91 | 164 |
| TNM | 355 | 89 | 93 |
| CIRUGIA | 254 | 73 | 65 |
| EDAD | 246 | 67 | 80 |

Las clases están desbalanceadas: FECHA tiene 5 veces más ejemplos que CIRUGIA o EDAD. Eso anticipa que las clases con menos ejemplos y escritura más variable serán las más difíciles.

### 1.4 Curva de entrenamiento

El avance se siguió leyendo `artifacts/runs/…/checkpoint-*/trainer_state.json`, que el Trainer guarda al final de cada época.

| Época | F1 validación | Pérdida validación |
|---|---|---|
| 1 | 0,8515 | 0,1104 |
| 2 | 0,9459 | 0,0374 |
| 3 | 0,9702 | 0,0199 |
| 4 | 0,9763 | 0,0205 |
| 5 | 0,9735 | 0,0219 |
| 6 | 0,9776 | 0,0221 |
| **7** | **0,9792** | 0,0203 |
| 8 | 0,9786 | 0,0218 |

**Interpretación:**
- La mayor ganancia ocurre en las tres primeras épocas, cuando el clasificador nuevo aprende las 21 etiquetas.
- De la época 4 en adelante el F1 oscila alrededor de 0,976–0,979, una meseta.
- La pérdida de validación sube levemente desde la época 3 mientras el F1 sigue estable: es un inicio de sobreajuste suave. Por eso se selecciona el modelo por F1 y no por la pérdida.
- El early stopping (paciencia de 2 épocas) **no** se activó: la caída de la época 5 se recuperó en la 6 y la 7. El entrenamiento corrió las 8 épocas.
- Con `load_best_model_at_end`, el modelo final es el de la **época 7** (`checkpoint-1365`), no el de la última.
- Durante el entrenamiento la GPU trabajó al 97 % de uso, con 3,7 de 4,0 GB de VRAM y unos 70 °C. La CPU llegó a unos 87 °C. Todo dentro de rango para un portátil.

📷 `03_gpu_administrador_tareas.png`

**Tiempos:**

| Métrica | Valor |
|---|---|
| Duración del entrenamiento | 3.802 s (≈ 63 min) |
| Velocidad | 6,5 oraciones/s · 0,41 pasos/s |
| Por época | ≈ 8 min |
| Proceso completo (con descarga de BETO, test, empaquetado y MLflow) | 17:09 → 18:21 (≈ 72 min) |

Hubo tres razones para la duración:
1. La GTX 1650 no tiene núcleos tensor, así que el fp16 casi no la acelera.
2. Cada checkpoint (~1,3 GB con el estado del optimizador) se escribe en un disco mecánico (D:).
3. El early stopping no cortó antes porque el modelo siguió mejorando.

Como referencia, una RTX 5060 Ti lo haría en una fracción del tiempo.

### 1.5 Evaluación en test

| Métrica | Valor |
|---|---|
| **F1 test** | **0,9671** |
| Precisión test | 0,9657 |
| Recall test | 0,9686 |
| Exactitud por token | 0,9939 |
| F1 validación (mejor época) | 0,9792 |
| Compuerta de calidad (F1 test ≥ 0,95) | ✅ **passed** |
| Taller de PLN, BETO (referencia) | 0,966 |

**F1 por entidad en test (de menor a mayor):**

| Entidad | Precisión | Recall | F1 | Soporte |
|---|---|---|---|---|
| CIRUGIA | 0,908 | 0,908 | **0,908** | 65 |
| DOSIS | 0,911 | 0,926 | 0,919 | 189 |
| GLEASON | 0,914 | 0,925 | 0,919 | 160 |
| CANCER | 0,956 | 0,964 | 0,960 | 364 |
| TRATAMIENTO | 0,968 | 0,972 | 0,970 | 250 |
| BIOMARCADOR | 0,985 | 0,976 | 0,981 | 208 |
| EDAD | 0,976 | 1,000 | 0,988 | 80 |
| MEDICAMENTO | 0,994 | 0,994 | 0,994 | 164 |
| TNM | 0,989 | 1,000 | 0,995 | 93 |
| FECHA | 1,000 | 0,990 | 0,995 | 401 |

**Interpretación:**
- **Generalización:** la diferencia entre validación (0,979) y test (0,967) es de 1,2 puntos. Es una brecha normal; no indica sobreajuste fuerte.
- **Frente al taller de PLN:** el resultado iguala el mejor BETO (0,966), ahora con un pipeline reproducible, versionado y con compuerta de calidad.
- **Entidades fuertes** (FECHA, TNM, MEDICAMENTO, EDAD): tienen patrones de forma muy regulares, como fechas, códigos `cT1cN0M0`, nombres de fármacos o "NN años".
- **Entidades débiles:**
  - CIRUGIA tiene pocos ejemplos (254 en train, 65 en test), así que cada error pesa mucho en su F1.
  - DOSIS y GLEASON se escriben de muchas formas (`7800cgy`, `ciclo 1`, `3+4`, `3 + 4`, `Gleason score 7`).
  - Estas tres son las candidatas para recolectar más correcciones con el botón de feedback y vigilar en el monitoreo.
- **Precisión y recall:** están equilibrados en todas las clases, así que el modelo no tiende a inventar entidades ni a omitirlas de forma sistemática.

📷 `04_metricas_test.png`: tabla por entidad en el notebook ejecutado o en MLflow.

### 1.6 Artefactos y registro en MLflow

| Artefacto | Detalle |
|---|---|
| `artifacts/model/` | Pesos (437 MB, `model.safetensors`), tokenizer y `model_card.json` |
| `artifacts/model.tar.gz` | 406 MB; es lo que se publica en S3 |
| `artifacts/reference_texts.jsonl` | 991 notas de test en texto plano |
| `notebooks/01_entrenamiento_ner_prostata_ejecutado.ipynb` | Evidencia completa; ninguna celda con error |
| MLflow run | `bb6186ad92644c6494c00f05b8b7a5eb`, estado `FINISHED`, tag `quality_gate=passed` |
| Model Registry | `ner-prostata-beto` versión 1, alias **`champion`** |

Para consultar el experimento:

```powershell
.\.venv-train\Scripts\python.exe -m mlflow ui --backend-store-uri sqlite:///mlflow.db --port 5000
# http://localhost:5000 → experimento "ner-prostata" · Models → "ner-prostata-beto"
```

📷 `05_mlflow_run.png` · `06_mlflow_registry_champion.png`

### 1.7 Prueba de inferencia y corrección de spans

La celda 13 probó una nota de ejemplo. Encontró las 10 entidades con confianza de 0,98–0,999, pero dos salieron recortadas:

| Entidad | Salida del pipeline | Esperado |
|---|---|---|
| GLEASON | `Gleason score 3` | `Gleason score 3+4` |
| BIOMARCADOR | `PSA en 9,9 ng` | `PSA en 9,9 ng/dl` |

**Causa:** el dataset BIO etiqueta palabras separadas por espacio, donde `3+4` y `ng/dl` son una sola palabra. El tokenizer de BETO, en cambio, separa la puntuación (`3`, `+`, `4`), y la estrategia de agregación `first` dejaba por fuera la parte final.

**Solución:** en la API (`api/app.py`), la función `_expand_to_words` extiende cada entidad hasta los espacios vecinos y une partes contiguas del mismo tipo. Se agregó la prueba `test_expand_to_words`. No requiere reentrenar: es un ajuste del posprocesamiento.

---

## Fase 2 · Aplicación en local (Podman)

### 2.1 Entorno de operación y pruebas

```powershell
py -3.13 -m venv .venv-ops
.\.venv-ops\Scripts\python.exe -m pip install -r requirements-ops.txt
$env:NER_FAKE = "1"; .\.venv-ops\Scripts\python.exe -m pytest -q api/tests; Remove-Item Env:NER_FAKE
```

- **`.venv-ops`** es un entorno liviano, sin PyTorch, para pruebas, publicación del modelo, smoke test y monitoreo (Evidently).
- **`NER_FAKE=1`** hace que la API use un modelo simulado con expresiones regulares. Así las pruebas corren en segundos, sin GPU y sin el modelo de 400 MB.

**Resultado:** `7 passed`. Las pruebas cubren:
- El health check.
- El rechazo sin API key (401).
- La predicción con entidades, ficha y features.
- El rechazo de texto vacío (422).
- El feedback.
- El cálculo de features.
- El ajuste de spans a palabras completas.

La advertencia `StarletteDeprecationWarning` anuncia un cambio futuro en la librería de pruebas y no afecta.

📷 `07_pytest.png`

### 2.2 Levantar API + UI

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\local-up.ps1
```

El script hace cuatro cosas:
1. Verifica que exista `artifacts/model`.
2. Crea la red `ner-net` para que la UI encuentre a la API por su nombre.
3. Construye las imágenes `ner-api` (Python 3.11 con PyTorch para CPU) y `ner-ui` (Streamlit).
4. Arranca los dos contenedores y espera a que `/health` responda `ok`.

El modelo se monta en la API como volumen de solo lectura (`artifacts/model` → `/models/current`). Los registros de predicciones van a `logs/`.

**Resultado:**
```json
{ "status": "ok", "model": "ner-prostata-beto", "model_version": "v1", "test_f1": 0.9671 }
```

La imagen corre la misma API que se desplegará en AWS y carga el modelo correcto. La UI queda en http://localhost:8501.

📷 `08_local_up_health.png` · `09_ui_entidades.png` (nota resaltada, ficha y tabla de confianza)

### 2.3 Prueba de humo

```powershell
.\.venv-ops\Scripts\python.exe scripts\smoke_test.py --api-url http://localhost:8000 --ui-url http://localhost:8501 --api-key dev-key
```

```text
[OK] GET /health {"status":"ok","model":"ner-prostata-beto","model_version":"v1","test_f1":0.9671}
[OK] sin API key -> 401
[OK] POST /predict 3350 ms · entidades: ['BIOMARCADOR', 'CANCER', 'EDAD', 'FECHA', 'GLEASON', 'MEDICAMENTO', 'TNM']
[OK] POST /feedback
[OK] UI Streamlit ok
```

**Interpretación:**
- 5 de 5 verificaciones superadas: servicio sano, seguridad por API key activa, extracción de 7 tipos de entidad en la nota de prueba, registro de correcciones y UI disponible.
- Los **3.350 ms** corresponden a la primera predicción, que incluye calentar el modelo en memoria. Las siguientes rondan los 200 ms (ver 2.4).

📷 `10_smoke_test_local.png`

### 2.4 Referencia para el monitoreo

```powershell
.\.venv-ops\Scripts\python.exe monitoring\simulate_traffic.py --api-url http://localhost:8000 --api-key dev-key --out monitoring\reference.csv
```

Envía las 991 notas de test a la API y guarda las features de cada respuesta. Usar la **misma API** para la referencia y para producción garantiza que Evidently compare features calculadas de forma idéntica.

**Resultado:** `991 ok, 0 errores`.

| Feature | Media | Mediana | p95 | Lectura |
|---|---|---|---|---|
| Latencia (CPU, local) | 239 ms | 203 ms | 472 ms | Adecuada para uso interactivo; el p95 corresponde a las notas más largas |
| Palabras por nota | 21 | 17 | 54 | Notas cortas, en su mayoría fragmentos |
| Entidades por nota | 2,0 | 1 | 6 | Muchas notas tienen 0–1 entidades; pocas son densas |
| Confianza media | 0,99 | 1,00 | — | El modelo está muy seguro en datos del mismo origen; una caída en producción sería señal de drift |
| Subtokens por palabra | 1,62 | 1,57 | 2,43 | Línea base del vocabulario; si sube, hay palabras nuevas o mal escritas (drift de datos) |

Al terminar, los registros de esta corrida se movieron a `logs/referencia_local_20261213`, para que no se cuenten como tráfico de producción en el monitoreo.

📷 `11_referencia_monitoreo.png`

---

## Fase 3 · Infraestructura como código en AWS Emulator

**Objetivo:** validar el programa de Pulumi sin costo, contra un emulador local de las APIs de AWS, antes de desplegar en la cuenta real.

### 3.1 Imagen del emulador

```powershell
podman build -t aws-emulator .\emulator
```

La imagen se basa en Amazon Linux 2023 mínimo e instala el RPM oficial del emulador.

Durante el build apareció `warning: /tmp/aws-emulator.rpm: Header V4 RSA/SHA512 Signature, key ID d940f624: NOKEY`. No es un error. El RPM viene firmado por AWS, pero la imagen mínima no tiene importada la llave pública para verificar la firma. La instalación continúa normalmente.

### 3.2 Problema al arrancar: permisos en carpetas de Windows

**Primer intento:**
```powershell
podman run --rm --name aws-emulator --memory=2g -p 127.0.0.1:9297:9297 -v "$env:USERPROFILE\.aws\emulator:/home/emulator/.aws/emulator" aws-emulator -p 9297 --telemetry off
```
```text
emulator serve failed: server I/O error: Operation not permitted (os error 1)
```

**Error.** El emulador guarda sus credenciales y su certificado en la carpeta montada y les ajusta permisos de Linux (lectura solo para el dueño). Las carpetas de Windows que Podman monta dentro de su máquina virtual WSL no permiten cambiar permisos, así que el arranque falla.

**Solución.** El estado del emulador se guarda en un volumen de Podman (`aws-emulator-data`), que es un disco Linux real dentro de la máquina virtual. Una vez generados, los archivos se copian a Windows con `podman cp`. Todo quedó automatizado en `scripts/emulator-up.ps1`:

```powershell
Get-ChildItem -Recurse -Include *.ps1 | Unblock-File       # quita la marca "descargado de Internet" del .zip
powershell -ExecutionPolicy Bypass -File .\scripts\emulator-up.ps1
```

| Paso del script | Detalle |
|---|---|
| Volumen | `podman volume create aws-emulator-data` |
| Arranque | `podman run -d … -v aws-emulator-data:/home/emulator/.aws/emulator:U`; el sufijo `:U` asigna el volumen al usuario del contenedor (uid 1000) |
| Espera | Revisa cada 2 s si ya existe `ca.pem` y, si el contenedor muere, imprime su log |
| Copia | `podman cp` a `%USERPROFILE%\.aws\emulator\9297\` |

**Resultado:**

| Archivo | Uso |
|---|---|
| `ca.pem` | Certificado HTTPS del emulador; la CLI y Pulumi confían en él mediante `AWS_CA_BUNDLE` |
| `emulator_credentials` | Llaves de acceso de prueba (cuenta `000000000000`) |
| `config` | Configuración de la CLI con rutas internas del contenedor; no se usa en Windows |
| `truststore.p12` | Certificado en formato Java; no se usa |

El log muestra `WARN … listens on 0.0.0.0`. No es un riesgo: dentro del contenedor el emulador escucha en todas sus interfaces, pero el puerto se publica solo en `127.0.0.1` (`-p 127.0.0.1:9297:9297`), así que no es alcanzable desde la red.

📷 `12_emulador_arranque.png`

### 3.3 Apuntar la sesión al emulador y verificar

```powershell
. .\scripts\env-emulator.ps1
curl.exe --cacert "$env:AWS_CA_BUNDLE" https://127.0.0.1:9297/__admin/health
aws s3 mb s3://prueba-emulador
aws s3 ls
```

El script define en la sesión `AWS_ENDPOINT_URL`, `AWS_SHARED_CREDENTIALS_FILE`, `AWS_CA_BUNDLE`, `AWS_DISABLE_HOST_PREFIX_INJECTION` y la región. También quita cualquier credencial real, para que ninguna petición llegue a AWS por error.

| Verificación | Resultado | Significado |
|---|---|---|
| `sts get-caller-identity` | Cuenta `000000000000`, `arn:aws:iam::000000000000:user/emulator` | La CLI está autenticada contra el emulador, no contra AWS |
| `/__admin/health` | `ok` | Servidor sano |
| `s3 mb` + `s3 ls` | Bucket `prueba-emulador` creado y listado | La API de S3 responde de punta a punta con HTTPS verificado |

📷 `13_emulador_verificacion.png`

### 3.4 Pulumi: stack `local`

```powershell
pulumi login --local
$env:PULUMI_CONFIG_PASSPHRASE = "<frase del grupo>"
cd infra
pulumi stack init local
pulumi config set aws:region us-east-1
pulumi config set emulator true
pulumi config set modelVersion v1
pulumi config set --secret apiKey dev-key
pulumi install
pulumi preview
```

| Comando | Qué hace |
|---|---|
| `pulumi login --local` | Guarda el estado de la infraestructura en archivos locales (`%USERPROFILE%\.pulumi`), sin cuenta en Pulumi Cloud |
| `PULUMI_CONFIG_PASSPHRASE` | Frase con la que se cifran los secretos del stack, como la API key |
| `stack init local` | Crea el ambiente `local`; el de AWS será otro stack con el mismo código |
| `config set emulator true` | Hace que todos los recursos usen un proveedor de AWS apuntado a `https://127.0.0.1:9297` |
| `config set --secret apiKey` | Guarda la API key cifrada en `Pulumi.local.yaml` |
| `pulumi install` | Crea `infra\venv`, instala `pulumi 3.280` y `pulumi-aws 7.56` y descarga el plugin del proveedor de AWS (187 MB) |
| `pulumi preview` | Plan sin ejecutar: **19 recursos** por crear |

📷 `14_pulumi_preview.png`

### 3.5 Problema al crear: el bucket S3 y la API S3 Control

**Primer `pulumi up`:** se crearon 13 recursos y falló el bucket:
```text
listing tags for S3 (Simple Storage) Bucket (...): operation error S3 Control: ListTagsForResource,
... Get "https://000000000000.127.0.0.1:9297/v20180820/tags/...": dial tcp: lookup 000000000000.127.0.0.1: no such host
```

**Error.** El proveedor de AWS de Pulumi consulta las etiquetas del bucket con la API S3 Control, que siempre antepone el ID de cuenta al nombre del servidor (`000000000000.127.0.0.1`). Ese host no existe, así que la petición nunca llega al emulador. La documentación del emulador lo reconoce como limitación: no se puede desactivar.

**Solución.** En el stack local, el bucket se crea con la CLI (`aws s3 mb s3://ner-prostata-local`) y Pulumi solo lo referencia por su nombre, mediante una condición en `infra/__main__.py` cuando `emulator=true`. En el stack de AWS, Pulumi crea y administra el bucket normalmente. Además se agregó `AWS_DISABLE_HOST_PREFIX_INJECTION=true` a `env-emulator.ps1`, como recomienda la documentación del emulador para la CLI.

```powershell
aws s3 mb s3://ner-prostata-local
pulumi up --yes
```

**Resultado:** se crearon los 5 recursos faltantes y Pulumi eliminó el bucket que había quedado a medio crear. Stack completo:

| Grupo | Recursos |
|---|---|
| Almacenamiento | Bloqueo de acceso público sobre `ner-prostata-local` |
| Imágenes | 2 repositorios ECR (`ner-prostata-api`, `ner-prostata-ui`) + política de ciclo de vida (conservar 5 imágenes) |
| Logs | `/ecs/ner-prostata-api`, `/ecs/ner-prostata-ui` (retención de 7 días) |
| IAM | Rol de ejecución, rol de infraestructura de Express Mode y rol de tarea de la API, con sus políticas |
| Cómputo | Cluster `ner-prostata` + 2 servicios **ECS Express Mode** |

**Lectura de las salidas:**
- `api_url` y `ui_url` quedaron vacías. Es lo esperado: el emulador registra los servicios pero no ejecuta contenedores ni crea un balanceador real, así que no hay URL. En AWS sí se generan.
- Los repositorios ECR aparecen como `…localhost:42641/…`, el registro simulado del emulador.
- `model_uri` usa la ruta versionada `models/ner-prostata/v1/model.tar.gz`.
- La respuesta de `delete-express-gateway-service` (3.6) confirma que el servicio se registró con la configuración declarada: 1 vCPU / 3 GB, health check `/health`, puerto 8000, logs, variables de entorno y autoescalado de 1 a 2 tareas al 70 % de CPU.

📷 `15_pulumi_up_local.png`

### 3.6 Problema al destruir: borrado de servicios ECS Express

**`pulumi destroy`:**
```text
aws:ecs:ExpressGatewayService (ui): couldn't find resource (21 retries)
```

**Error.** Tras pedir el borrado, el proveedor de Pulumi consulta el servicio varias veces hasta verlo en estado `INACTIVE`, como ocurre en AWS. El emulador lo retira de inmediato y responde que no existe. El proveedor no interpreta esa respuesta como borrado exitoso y falla tras 21 reintentos (unos 3 minutos).

**Solución.** Se verificó con la CLI que el servicio ya no existía, se borró el de la API directamente y se retiraron ambos del estado de Pulumi. Después se completó el ciclo.

```powershell
aws ecs list-services --cluster ner-prostata                       # serviceArns: [] -> ui ya no existe
aws ecs delete-express-gateway-service --service-arn arn:aws:ecs:us-east-1:000000000000:service/ner-prostata/ner-prostata-api
pulumi state delete "urn:pulumi:local::ner-prostata-infra::aws:ecs/expressGatewayService:ExpressGatewayService::ui" --yes
pulumi state delete "urn:pulumi:local::ner-prostata-infra::aws:ecs/expressGatewayService:ExpressGatewayService::api" --yes
pulumi destroy --yes        # 16 recursos eliminados en 2 s
pulumi up --yes             # 18 recursos creados en 14 s
```

`pulumi state delete` solo quita el recurso del registro de Pulumi; no toca el emulador ni AWS. Es una diferencia de comportamiento del emulador y no debería ocurrir en AWS, donde el servicio pasa por `DRAINING` e `INACTIVE` antes de desaparecer.

📷 `16_pulumi_destroy_up.png`

### 3.7 Conclusión de la fase

- El programa de Pulumi se aprovisionó, destruyó y recreó por completo contra el emulador, sin costo. Eso demuestra que la infraestructura es **reproducible**.
- Los dos problemas encontrados son limitaciones conocidas del emulador (S3 Control y la espera de `INACTIVE`) y no defectos del código. Se resolvieron sin afectar el stack de AWS.
- **Observación de seguridad para el informe:** la descripción del servicio muestra la variable `API_KEY` en texto plano dentro de la configuración del contenedor. Para el taller es aceptable. En producción se recomienda guardarla en AWS Secrets Manager y referenciarla como secreto del contenedor.

---

## Fase 4 · Cuenta de AWS y credenciales

### 4.1 Tipo de cuenta

La cuenta `072842666407` se creó con el **nuevo esquema de AWS por proyectos** (proyecto "Sunrise Sprint"). Este esquema tiene tres consecuencias para el taller:

| Característica | Valor | Implicación |
|---|---|---|
| Plan | Gratuito, **USD 120 en créditos**, 144 días restantes (al 13-dic-2026) | Suficiente; el despliegue completo cuesta unos USD 4–6 |
| Organización | La cuenta pertenece a una organización de AWS administrada por AWS | Se aplican **SCP** (políticas de control de servicios) que IAM no puede saltarse |
| Región del proyecto | **us-east-2 (Ohio)** | Los servicios regionales (S3, ECR, ECS, ELB) solo funcionan en esa región (ver 5.2) |

El menú y la configuración de la consola son distintos a los de una cuenta clásica: hay *Proyectos*, *Equipo* y *Perfil*, y la identidad de inicio de sesión es un **ID de creador de AWS**.

> **Pendiente de seguridad:** el MFA (doble factor) del ID de creador de AWS no se activó durante la sesión de trabajo. Se activa en *Perfil → Administrar perfil → Seguridad → Registrar dispositivo*.

### 4.2 Usuario de despliegue

En la consola: **IAM → Usuarios de IAM → Crear persona**.

| Campo | Valor | Motivo |
|---|---|---|
| Nombre | `taller3-deployer` | Usuario dedicado al despliegue; no se usa la identidad principal de la cuenta |
| Permisos | Política administrada **AdministratorAccess** (adjunta directamente) | Pulumi crea recursos de IAM, S3, ECR, ECS, ELB y CloudWatch |
| Acceso a la consola | **None** | El usuario solo trabaja por CLI; no puede iniciar sesión en la web |
| Clave de acceso | Caso de uso *Interfaz de línea de comandos (CLI)* | Llaves para AWS CLI, Pulumi, Podman (login a ECR) y boto3 |

📷 `17_iam_usuario.png` · `18_iam_clave_acceso.png`

El `.csv` con las llaves se guardó fuera del proyecto. **Al terminar el taller la clave debe desactivarse o eliminarse.**

### 4.3 Configurar la CLI

```powershell
# limpiar variables del emulador si la terminal venía de la fase 3
Remove-Item Env:AWS_ENDPOINT_URL, Env:AWS_SHARED_CREDENTIALS_FILE, Env:AWS_CONFIG_FILE, Env:AWS_CA_BUNDLE, Env:AWS_DISABLE_HOST_PREFIX_INJECTION, Env:AWS_EC2_METADATA_DISABLED -ErrorAction SilentlyContinue
aws configure --profile taller3        # Access Key ID, Secret, región, formato json
. .\scripts\env-aws.ps1
```

- **Por qué limpiar primero:** si la terminal seguía apuntando al emulador, `AWS_SHARED_CREDENTIALS_FILE` hubiera hecho que las llaves reales se guardaran en el archivo de credenciales del emulador.
- **El `.csv` no se lee directamente:** sus dos valores se pegan en `aws configure`, que los guarda en `%USERPROFILE%\.aws\credentials` bajo el perfil `taller3`.
- **Pregunta nueva de la CLI:** `Configure AWS skills and the AWS MCP server for your AI coding agent(s)?` se respondió **`never`**. No se necesita para el taller, y habría dado a herramientas adicionales acceso a la cuenta con permisos de administrador.

**Resultado:**
```json
{ "UserId": "AIDA…", "Account": "072842666407", "Arn": "arn:aws:iam::072842666407:user/taller3-deployer" }
```
La CLI quedó autenticada contra la cuenta real con el usuario de despliegue.

---

## Fase 5 · Despliegue en AWS

### 5.1 Stack `aws` (base, sin servicios)

```powershell
cd infra
$env:PULUMI_CONFIG_PASSPHRASE = "<frase del grupo>"
pulumi stack init aws
pulumi config set aws:region us-east-2
pulumi config set modelVersion v1
pulumi config set --secret apiKey ([guid]::NewGuid().ToString("N"))
pulumi config set deployServices false
pulumi preview
pulumi up --yes
```

- Es el mismo código del stack `local`, pero sin `emulator=true`: aquí Pulumi sí crea y administra el bucket S3.
- La `apiKey` se genera al azar y queda cifrada en `Pulumi.aws.yaml`; se lee con `pulumi config get apiKey`.
- `deployServices false` crea primero la base. Los servicios (que son los que cuestan por hora) se levantan al final, cuando ya existen la imagen y el modelo.

### 5.2 Problema: SCP de la organización bloquea us-east-1

**Primer `pulumi up` (con `aws:region us-east-1`):** se crearon los roles IAM y los grupos de logs, y fallaron el bucket y los repositorios ECR:
```text
User: arn:aws:iam::072842666407:user/taller3-deployer is not authorized to perform: s3:CreateBucket ...
with an explicit deny in a service control policy: arn:aws:organizations::712666835030:policy/o-i7cdvn2phv/service_control_policy/p-yd98eoj3
```

**Error.** La cuenta es del nuevo esquema por proyectos, que aplica una SCP administrada por AWS. En us-east-1 esa política solo permite servicios globales (IAM, CloudWatch Logs, STS, Organizations, Route 53, entre otros) y niega S3, ECR, ECS y EC2. La SCP está por encima de IAM, así que `AdministratorAccess` no la supera. El plan gratuito sí permite ECS, ECR, Elastic Load Balancing y S3, pero en la región propia del proyecto.

**Diagnóstico.**
- El error trae un identificador para la consola (*authorization details*). Esa vista pide "activar características avanzadas", que no se activaron porque es irreversible y quita el límite de gasto del proyecto.
- La versión instalada de la CLI no trae `get-request-authorization-details`.
- La causa se confirmó en la documentación de AWS sobre las políticas administradas para proyectos, y la región se leyó en la configuración del proyecto: **us-east-2**.

**Solución.**
```powershell
pulumi destroy --yes                       # elimina lo creado en us-east-1
pulumi config set aws:region us-east-2
pulumi up --yes
```
Además, `scripts/env-aws.ps1` y `scripts/build-push.ps1` se cambiaron a us-east-2. El código de la infraestructura no cambió.

**Resultado:** 15 recursos creados sin errores.

| Salida | Valor |
|---|---|
| `bucket` | `ner-prostata-3b890b2dd3232568e46f73c2f9` (sufijo aleatorio para que el nombre sea único en todo AWS) |
| `api_repository` | `072842666407.dkr.ecr.us-east-2.amazonaws.com/ner-prostata-api` |
| `ui_repository` | `072842666407.dkr.ecr.us-east-2.amazonaws.com/ner-prostata-ui` |
| `model_uri` | `s3://ner-prostata-3b890b2dd3232568e46f73c2f9/models/ner-prostata/v1/model.tar.gz` |

📷 `19_scp_explicit_deny.png` · `20_pulumi_up_base_aws.png`

### 5.3 Imágenes en ECR con Podman

```powershell
cd ..
powershell -ExecutionPolicy Bypass -File .\scripts\build-push.ps1 -Tag v1
```

El script:
1. Verifica que la sesión esté en la cuenta real (no `000000000000`).
2. Autentica Podman en ECR (`aws ecr get-login-password | podman login`).
3. Construye `api` y `ui` para `linux/amd64`, reutilizando las capas del build local.
4. Las sube a ECR.
5. Guarda en el stack la referencia **por digest**.

**Resultado:**
```text
apiImage = 072842666407.dkr.ecr.us-east-2.amazonaws.com/ner-prostata-api@sha256:790b2980…6ae1165
uiImage  = 072842666407.dkr.ecr.us-east-2.amazonaws.com/ner-prostata-ui@sha256:0b2f0626…dcf8299
```

Se usa el **digest** (`@sha256:…`) y no el tag `v1` porque el digest identifica una imagen exacta e inmutable. Si alguien vuelve a subir otra imagen con el mismo tag, el servicio sigue usando la imagen probada. Eso da trazabilidad: cada despliegue queda ligado a una imagen concreta.

📷 `21_build_push_ecr.png` · `22_ecr_consola.png`

### 5.4 Modelo en S3

```powershell
.\.venv-ops\Scripts\python.exe scripts\publish_model.py --bucket (pulumi -C infra stack output bucket) --version v1 --archive artifacts\model.tar.gz
aws s3 ls "s3://$(pulumi -C infra stack output bucket)/models/" --recursive --human-readable
```

```text
publicado s3://ner-prostata-3b890b2dd3232568e46f73c2f9/models/ner-prostata/v1/model.tar.gz  (F1 test 0.9671, 406 MB)
2026-12-13 11:41:06  387.3 MiB models/ner-prostata/v1/model.tar.gz
```

Antes de subir, el script hace tres cosas:
- Verifica que `model_card.json` dentro del archivo diga `v1`.
- Rechaza sobrescribir una versión que ya exista. Las versiones son inmutables: un cambio de modelo es siempre una versión nueva.
- Guarda como metadatos del objeto el F1 de test y el run de MLflow, de modo que el artefacto en S3 se puede rastrear hasta su entrenamiento.

Los 406 MB (decimales) que reporta el script y los 387,3 MiB (binarios) que muestra `aws s3 ls` son el mismo tamaño en dos unidades distintas.

📷 `23_modelo_s3.png`

### 5.5 Estimación de costo para la ventana de uso

Ventana: domingo 13-dic ~11:45 → lunes 14-dic 22:00 (≈ 34 h con los servicios encendidos).

| Componente | Por hora (aprox.) |
|---|---|
| API Fargate 1 vCPU / 3 GB | USD 0,054 |
| UI Fargate 0,25 vCPU / 0,5 GB | USD 0,012 |
| ALB compartido (base + ~1 LCU) | USD 0,03 |
| IPs públicas (~4) | USD 0,02 |
| **Total** | **≈ USD 0,12/h** |

**Estimado para 34 h: ≈ USD 4.** En el peor caso, si la API escala a 2 tareas todo el tiempo, ≈ USD 6. S3, ECR y los logs suman centavos. Todo se cubre con los créditos (USD 120).

Al terminar se apaga con `pulumi config set deployServices false; pulumi up --yes`. Encendido, cuesta unos USD 2,90 por día.

### 5.6 Servicios ECS Express Mode

```powershell
cd infra
pulumi config set deployServices true
pulumi preview          # + cluster, + api, + ui
pulumi up --yes
```

**Error 1: el waiter del proveedor.** AWS creó el servicio de la API, pero Pulumi marcó la creación como fallida:
```text
operation error ECS: ListServiceDeployments ... InvalidParameterException: Before and After time filter must be within the last 3 months.
```
Con `wait_for_steady_state`, el proveedor espera a que el servicio quede estable consultando `ListServiceDeployments`, y arma esa consulta con un filtro de fechas inválido. Es un defecto del proveedor de Pulumi para Express Mode (funcionalidad reciente), no del código ni de AWS.

**Solución 1.** Se puso `wait_for_steady_state=False` en ambos servicios (`infra/__main__.py`). La salud se verifica con un script propio, `scripts/wait-healthy.ps1`, que consulta `/health` de la API y `/_stcore/health` de la UI y exige 3 respuestas sanas seguidas.

**Error 2: el servicio existía fuera del estado.** Como el primer intento quedó marcado como fallido, la API existía en AWS pero no en el estado de Pulumi:
```text
Express Gateway Service ner-prostata-api already exists in cluster ner-prostata
```

**Solución 2.** En lugar de borrar el servicio y esperar a que AWS lo eliminara, se incorporó al estado con su ARN:
```powershell
pulumi import aws:ecs/expressGatewayService:ExpressGatewayService api arn:aws:ecs:us-east-2:072842666407:service/ner-prostata/ner-prostata-api --generate-code=false --yes
pulumi up --yes          # ~ api actualizada, + ui creada
```

**Resultado:**

| Salida | Valor |
|---|---|
| `api_url` | `https://ne-c1a1ad9073894b6494e383b45760db55.ecs.us-east-2.on.aws` |
| `ui_url` | `https://ne-1ecce7a657ad4da490f7cb4e73ab4461.ecs.us-east-2.on.aws` |
| `api_service_arn` | `arn:aws:ecs:us-east-2:072842666407:service/ner-prostata/ner-prostata-api` |

Express Mode creó de forma automática las tareas Fargate, un balanceador compartido con HTTPS, el certificado y las URL públicas. Nada de eso se configuró a mano.

📷 `24_pulumi_up_servicios.png` · `25_ecs_consola_servicios.png`

### 5.7 Verificación de salud

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\wait-healthy.ps1
```

**Primera corrida:** la API respondió `ok` una vez y luego **503**. La actualización de la API tras el `import` lanzó un nuevo despliegue; mientras la tarea anterior se apagaba y la nueva descargaba la imagen y el modelo, el balanceador no tenía destino sano. Esa respuesta `ok` venía de la tarea anterior. A raíz de esto, el script pasó a exigir 3 respuestas sanas consecutivas.

**Segunda corrida:**
```text
11:52:47  API esperando (0/3)  |  UI esperando (1/3)
11:53:17  API esperando (1/3)  |  UI OK
11:53:48  API OK  |  UI OK
{ "status": "ok", "model": "ner-prostata-beto", "model_version": "v1", "test_f1": 0.9671 }
```
La tarea Fargate descargó el modelo v1 desde S3 al arrancar y lo sirve correctamente.

### 5.8 Prueba de humo en AWS

```powershell
$key = pulumi -C infra config get apiKey
.\.venv-ops\Scripts\python.exe scripts\smoke_test.py --api-url (pulumi -C infra stack output api_url) --ui-url (pulumi -C infra stack output ui_url) --api-key $key --bucket (pulumi -C infra stack output bucket)
```
```text
[OK] GET /health {"status":"ok","model":"ner-prostata-beto","model_version":"v1","test_f1":0.9671}
[OK] sin API key -> 401
[OK] POST /predict 781 ms · entidades: ['BIOMARCADOR', 'CANCER', 'EDAD', 'FECHA', 'GLEASON', 'MEDICAMENTO', 'TNM']
[OK] POST /feedback
[OK] UI Streamlit ok
[OK] predicciones en S3 1 objetos
```

**6 de 6 verificaciones.** Frente a la prueba local se agrega la escritura de predicciones en S3, que confirma el permiso del rol de la tarea (`api-task-s3`). Los 781 ms incluyen la latencia de red Colombia → Ohio (~100–150 ms) y el calentamiento de la primera petición.

📷 `26_smoke_test_aws.png` · `27_ui_aws.png` (interfaz en la URL pública)

### 5.9 Monitoreo con Evidently

```powershell
$api = pulumi -C infra stack output api_url
$bucket = pulumi -C infra stack output bucket
# A) tráfico normal
.\.venv-ops\Scripts\python.exe monitoring\simulate_traffic.py --api-url $api --api-key $key --n 100 --drift none
.\.venv-ops\Scripts\python.exe monitoring\monitor.py --reference monitoring\reference.csv --current-s3 "s3://$bucket/predictions/" --limit 100 --out monitoring\drift_report_normal.html
# B) tráfico con drift inducido (abreviaturas clínicas)
.\.venv-ops\Scripts\python.exe monitoring\simulate_traffic.py --api-url $api --api-key $key --n 150 --drift abbrev
.\.venv-ops\Scripts\python.exe monitoring\monitor.py --reference monitoring\reference.csv --current-s3 "s3://$bucket/predictions/" --limit 150 --out monitoring\drift_report_drift.html
```

Las predicciones se leen desde S3, donde las escribió la API en AWS, y se comparan con la referencia construida en la fase 2 con la misma API.

Los valores se extrajeron de los propios reportes HTML (`monitoring/drift_report_normal.html` y `monitoring/drift_report_drift.html`).

**Cómo leer los reportes:**
- **Pruebas:** Evidently usa Kolmogorov–Smirnov (K-S) para las features numéricas y chi-cuadrado para los conteos de entidades, que toman pocos valores y se tratan como categorías.
- **Drift Score:** es el p-valor de la prueba; una columna tiene drift cuando es **menor a 0,05**.
- **Umbral del conjunto:** se declara drift del conjunto (*Dataset Drift*) si cambia más del 50 % de las columnas.

**Resumen:**

| | Reporte A: tráfico normal (100 notas) | Reporte B: abreviaturas (150 notas) |
|---|---|---|
| Columnas con drift | **0 de 18 (0 %)** | **2 de 18 (11,1 %)** |
| Dataset Drift | No detectado | No detectado (11 % < 50 %) |
| Columnas con drift | — | `mean_score` (p = 0,0029) y `min_score` (p = 0,0043) |

**p-valores por columna (de menor a mayor en B):**

| Columna | A: normal | B: abreviaturas | Lectura |
|---|---|---|---|
| `mean_score` (confianza media) | 0,462 | **0,0029 ⚠️** | La confianza del modelo **bajó** con las abreviaturas |
| `min_score` (confianza mínima) | 0,223 | **0,0043 ⚠️** | Aparecen entidades reconocidas con menos seguridad |
| `upper_ratio` | 0,388 | 0,080 | Se acerca al umbral; las abreviaturas cambian algo la proporción de mayúsculas |
| `ent_DOSIS` | 0,972 | 0,095 | Se acerca al umbral; cambia el conteo de DOSIS reconocidas |
| `ent_TRATAMIENTO` | 0,073 | 0,270 | Sin drift en ambos |
| `n_entities` | 0,510 | 0,388 | Sin drift: se siguen encontrando cantidades similares de entidades |
| `subtokens_per_word` | 0,9997 | 0,409 | Baja pero sin drift |
| `n_chars` | 0,977 | 0,539 | Sin drift |
| `n_words`, `digit_ratio` | 0,858 · 0,997 | 0,970 · 0,988 | Sin cambio; las abreviaturas no agregan palabras ni dígitos |
| Resto de `ent_*` | 0,34–0,93 | 0,69–0,94 | Sin drift |

📷 `28_drift_report_normal.png` · `29_drift_report_abreviaturas.png`

**Interpretación:**
1. **Reporte A (control).** Ninguna columna cambió (p-valores entre 0,07 y 0,9997). El tráfico de producción en AWS viene de la misma distribución que la referencia, y la API desplegada se comporta igual que la local: mismas features, misma confianza.
2. **Reporte B (drift inducido).** Las abreviaturas (`pcte`, `adenoca`, `rt`, `bx`, `dx`, `tto`, `prost`) afectan solo a unas pocas palabras por nota. Por eso las features de la **entrada** (longitud, dígitos, subtokens por palabra) casi no cambian estadísticamente. En cambio, las señales del **modelo**, `mean_score` y `min_score`, sí muestran drift significativo: el modelo encuentra entidades de forma parecida, pero **con menos seguridad** porque ve vocabulario que no estuvo en el entrenamiento.
3. **Conclusión para MLOps.** La **confianza del modelo es el indicador más sensible** de degradación. Detecta el cambio aunque la distribución de la entrada parezca estable y aunque el criterio global de Evidently (50 % de columnas) no declare *Dataset Drift*. En operación conviene alertar por columnas clave, como una caída de `mean_score` con p < 0,05, y no solo por el umbral del conjunto. Con esa alerta se activaría el ciclo de reentrenamiento: revisar las correcciones de `feedback/` en S3, reentrenar como v2, publicar y desplegar con `modelVersion v2` (guía, sección 2.12).

---

## Operación y cierre

| Acción | Comando | Cuándo |
|---|---|---|
| Apagar servicios (conserva S3 y ECR) | `cd infra; pulumi config set deployServices false; pulumi up --yes` | Lunes 14-dic después de las 22:00 |
| Volver a encender | `pulumi config set deployServices true; pulumi up --yes` y luego `scripts\wait-healthy.ps1` | Si se necesita otra demostración |
| Borrar todo | `pulumi destroy --yes` | Al cerrar el taller |
| Seguridad | Desactivar o eliminar la clave de acceso de `taller3-deployer` en IAM y activar MFA en el ID de creador de AWS | Al cerrar el taller |
