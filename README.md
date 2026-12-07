# Mesa de Ayuda Agéntica

Trabajo Final Integrador · Certificación Profesional en AI Agent Developer · ITBA.

Agente de soporte de primer nivel para un portal de facturación electrónica. Ante cada ticket decide si
responder con la base de conocimiento, pedir datos, escalar un incidente a GitHub Issues o derivar a una
persona. Ninguna acción se ejecuta sin la aprobación de un humano.

> Estado: **semana 2 de 3**. El recorrido completo funciona desde la interfaz web, la API y la consola, con
> Gemini, Ollama o el modo `reglas`, y se levanta con Docker Compose. Falta la evaluación completa (40 tickets).
> La propuesta completa está en [`docs/propuesta.md`](docs/propuesta.md).

## Ejecutar

### Con Docker (recomendado)

```bash
cp .env.example .env               # funciona sin completar nada (modo reglas y GitHub simulado)
docker compose up --build
```

- Interfaz: <http://localhost:8501>
- API y Swagger: <http://localhost:8000/docs>

El estado (memoria de clientes, checkpoints de LangGraph, índice de la KB y trazas) vive en el volumen
`mesa_var`: una revisión pendiente sigue ahí después de `docker compose restart api` o `docker compose down`.
`docker compose down -v` borra todo y vuelve a los datos de demo.

### Sin Docker

Requiere Python 3.11 o superior.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env

uvicorn app.api:app --reload                  # API en http://localhost:8000/docs
streamlit run ui/streamlit_app.py             # interfaz en http://localhost:8501 (otra terminal)

python -m scripts.demo_consola TCK-1001       # el mismo recorrido desde la consola
python -m pytest -q
```

### Recorrido de la demo

1. En **Tickets**, *Procesar* un ticket: la API (`POST /runs`) corre el agente hasta que propone una acción
   y el grafo se detiene en el `interrupt` de revisión humana.
2. En **Revisión** se ve la propuesta: acción, prioridad, justificación, fuentes de la KB, la trayectoria de
   tools y, si escala, el issue que se va a crear.
3. La persona **aprueba**, **edita** la respuesta o el issue y aprueba, o **rechaza**. La UI manda la decisión
   a `POST /runs/{run_id}/decisions` y el grafo **reanuda el mismo run** desde el checkpoint: recién ahí se
   registra la respuesta y se crea el issue (o se comenta en uno abierto que ya cubre el incidente).
4. El mismo `run_id` se puede abrir desde Swagger, desde otra pestaña o después de reiniciar la API.

En **Nuevo ticket** se carga un ticket propio para cualquier cliente de demo.

### Con Gemini

Completar `GEMINI_API_KEY` y `LLM_PROVIDER=gemini` en `.env` (o exportarlas en el entorno). Sin clave, el
proyecto usa la política por reglas: los tests y la demo corren sin credenciales.

```bash
python -m evals.comparar_proveedores reglas gemini   # compara ambos sobre los 10 tickets de demo
```

### GitHub Issues reales

Con `GITHUB_TOKEN` y `GITHUB_REPO` en `.env` el agente trabaja contra la API REST de GitHub:

- `buscar_issues` (tool de lectura, la elige el agente) lista los issues abiertos con la etiqueta `soporte`
  y devuelve los parecidos al incidente, para no duplicar.
- Al aprobar una escalación se **crea** el issue con las etiquetas `soporte` y `prioridad-<alta|media|baja>`.
  Si el agente encontró un issue abierto del mismo incidente, en lugar de duplicarlo se **comenta** en él
  con el ticket y el cliente nuevos.
- Las escrituras solo ocurren en el nodo `ejecutar`, después de la revisión humana.

Sin token los issues se simulan en `var/issues_mock.json` con la misma interfaz. `GET /config` y la barra
lateral de la UI muestran qué modo está activo, y `GET /health/ready` verifica el acceso al repo.

### Monitoreo con Langfuse (opcional)

Con `LANGFUSE_PUBLIC_KEY` y `LANGFUSE_SECRET_KEY` en `.env` (proyecto gratuito en cloud.langfuse.com), cada
ticket queda como una traza: la observación `agente` con cada `decision` del modelo (prompt, JSON, tokens,
latencia), cada tool con sus argumentos y resultado, los rechazos de la `politica`, la `revision_humana`
con un score (aprobar 1, editar 0,5, rechazar 0) y la `ejecutar`. La sesión es el cliente, así se ve el
historial de cada uno, y el tag es el proveedor (`reglas`, `gemini`, `ollama`) para compararlos. Sin claves
no se envía nada y la evaluación sigue usando las trazas JSONL de `var/traces`.

## Evaluación preliminar (tickets de demo)

Los 10 tickets de `data/tickets_demo.json` tienen la acción, prioridad y fuente esperadas en
`evals/esperados_demo.json`. Resultado del 2026-11-30 con `gemini-3.1-flash-lite`:

| Proveedor | Acción | Prioridad | Fuente citada | Fallbacks | Propuestas rechazadas por la política | Tokens/ticket | Latencia LLM/ticket |
|---|---|---|---|---|---|---|---|
| reglas | 8/10 | 8/10 | 7/10 | 0 | 0 | 0 | 0 ms |
| gemini | 10/10 | 10/10 | 7/10 | 0 | 4 | ~7.300 | ~9 s |

- Las reglas fallan en TCK-1003 ("Límite del plan alcanzado") y TCK-1009 (anular una factura): piden datos
  en vez de responder con la KB. Gemini acierta ambos.
- Gemini no cita la KB al derivar consultas comerciales (TCK-1006, 1007 y 1010); la acción igual es correcta.
- **Verificación de la política en código** (`app/agent.py`, `verificar_politica`): en las primeras corridas
  Gemini escalaba sin clasificar la prioridad ni buscar issues duplicados. Ahora una propuesta que salta un
  paso obligatorio o cita una fuente que no salió de `buscar_kb` se devuelve al modelo con el motivo; si
  insiste, se deriva a una persona. En esta corrida corrigió 4 propuestas así.
- Con un modelo local (`LLM_PROVIDER=ollama`, `qwen3:8b` en un Mac M1 de 16 GB) el agente acierta 6/10
  acciones, con 3 derivaciones automáticas: cita artículos sin haberlos buscado y la verificación de la
  política las rechaza. Tarda ~166 s de modelo por ticket. Sirve para desarrollar sin cuota, no para evaluar.
- Gemini en el plan gratuito devuelve 429 por cuota: el cliente reintenta con espera exponencial.

## API

| Método y ruta | Qué hace | Respuestas |
|---|---|---|
| `GET /health/live` · `GET /health/ready` | Proceso vivo · datos, índice de la KB y GitHub listos | 200 · 200/503 |
| `GET /config` | Proveedor de decisión, modo de GitHub y si Langfuse está activo | 200 |
| `GET /clientes` · `GET /tickets` · `GET /tickets/{id}` | Datos de demo, estado de cada ticket e historial del cliente | 200 · 404 |
| `POST /tickets` | Carga un ticket nuevo | 201 · 404 · 422 |
| `POST /runs` | Corre el agente sobre un ticket hasta la revisión humana | 201 · 404 · 422 |
| `GET /runs` · `GET /runs/{run_id}` | Ejecuciones recientes · estado de una (propuesta, trayectoria, resultado) | 200 · 404 |
| `POST /runs/{run_id}/decisions` | Aprobar, editar o rechazar y reanudar el run | 200 · 404 · 409 · 422 |
| `GET /runs/{run_id}/events` · `/events/stream` | Historial de eventos de la traza, en JSON o como replay SSE | 200 · 404 |

`409 Conflict` protege el HITL: un run que ya fue revisado no se puede revisar otra vez, y si la decisión
trae un `propuesta_hash` que no coincide con la propuesta pendiente, se rechaza porque la persona aprobó
otra cosa. La UI siempre manda el hash de la propuesta que mostró. Editar aplica los cambios y ejecuta en
el mismo paso (no genera una versión nueva para volver a aprobar): quien edita es quien aprueba.

La API no tiene autenticación ni cola de trabajos: `POST /runs` espera a que el agente termine (con Gemini,
de 10 a 30 segundos; más si la cuota devuelve 429). Corre en un solo proceso porque SQLite y Qdrant local
no admiten varios escritores; es una demo reproducible, no un despliegue productivo.

## Estructura

| Carpeta | Contenido |
|---|---|
| `app/api.py` | API FastAPI: traduce HTTP a operaciones del servicio y errores a 404/409/422 |
| `ui/streamlit_app.py` | Interfaz para la persona de soporte. Solo habla con la API |
| `app/service.py` | Servicio de aplicación: procesar, revisar y consultar runs; única puerta al agente |
| `app/graph.py` | Grafo LangGraph: contexto → agente → revisión humana (`interrupt`) → ejecución |
| `app/agent.py` | Loop decidir → tool → observar, con límite de pasos y derivación si el modelo falla |
| `app/tracing.py`, `app/observability.py` | Trazas JSONL locales y, opcional, Langfuse |
| `app/llm.py`, `app/policy.py` | Proveedores de decisión: Gemini, Ollama y política por reglas |
| `app/contracts.py` | Contratos Pydantic de decisiones, propuestas, revisión y argumentos de tools |
| `app/tools/` | Registry con allowlist y validación, tools de soporte y cliente de GitHub Issues |
| `app/rag/` | Chunking, embeddings, índice Qdrant local y retriever con umbral de suficiencia |
| `app/memory/` | Memoria persistente en SQLite: clientes, tickets e historial |
| `skills/politica-soporte/` | Skill: procedimiento, prioridades, tono, plantillas y ejemplos |
| `data/` | Base de conocimiento, clientes y tickets ficticios |
| `evals/` | Etiquetas esperadas y comparación de proveedores |
| `tests/` | Tests de tools, RAG, contratos, loop del agente, recorrido completo y API |
| `Dockerfile`, `docker-compose.yml` | Una imagen para API y UI, volumen para el estado y healthcheck |
