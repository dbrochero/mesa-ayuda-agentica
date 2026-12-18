# Mesa de Ayuda Agéntica

Trabajo Final Integrador · Certificación Profesional en AI Agent Developer · ITBA Educación Ejecutiva · Cohorte 2026.

Agente de soporte de primer nivel para un portal de facturación electrónica. Ante cada ticket decide si
responder con la base de conocimiento, pedir datos, escalar un incidente a GitHub Issues o derivar a una
persona. Ninguna acción se ejecuta sin la aprobación de un humano.

| | |
|---|---|
| Arquitectura | Agente único con LangGraph, 4 tools de lectura, 1 skill, HITL con `interrupt()` |
| Modelo | Gemini `gemini-3.1-flash-lite` (alternativas: Ollama local o política por reglas sin LLM) |
| Integración externa | GitHub Issues (API REST), con modo simulado si no hay token |
| Persistencia | SQLite (clientes, tickets, historial) + checkpoints de LangGraph en SQLite |
| Evaluación | 117 tests · 40 tickets etiquetados: Gemini 86% de éxito, 99% de los pasos obligatorios, sin violaciones críticas, pasa el quality gate (reglas 60%) · trazas JSONL y Langfuse |
| Interfaz | Streamlit + API FastAPI (Swagger), y consola · `docker compose up --build` |
| Versión entregada | tag `v2.0-tfi` |

## Índice

1. [Nombre del proyecto](#1-nombre-del-proyecto)
2. [Integrantes](#2-integrantes)
3. [Problema](#3-problema)
4. [Usuario / destinatario](#4-usuario--destinatario)
5. [Descripción](#5-descripción)
6. [Arquitectura](#6-arquitectura)
7. [Decisiones técnicas](#7-decisiones-técnicas)
8. [Instalación](#8-instalación)
9. [Configuración](#9-configuración)
10. [Ejecución](#10-ejecución)
11. [Uso](#11-uso)
12. [Evaluación](#12-evaluación)
13. [Limitaciones](#13-limitaciones)

---

## 1. Nombre del proyecto

**Mesa de Ayuda Agéntica**: triage asistido de tickets de soporte para un portal de facturación electrónica
de pymes argentinas (producto y datos ficticios).

## 2. Integrantes

- Damian Brochero (trabajo individual)

## 3. Problema

Una empresa que ofrece un portal de facturación electrónica a pymes recibe tickets de soporte por email.
Muchos son preguntas ya respondidas en la base de conocimiento (cambiar la contraseña, no llega el email de
validación, cómo anular una factura). Otros son incidentes que hay que priorizar y escalar al equipo técnico
(no se pueden cargar facturas y eso bloquea el cierre mensual).

Hoy una persona lee cada ticket, busca la respuesta, decide la prioridad y, si hace falta, abre un issue para
desarrollo. Es repetitivo, lento, y la prioridad depende de quién atienda. Además, es fácil abrir issues
duplicados o responder sin citar la fuente.

## 4. Usuario / destinatario

El **agente de soporte de primer nivel** de la empresa. El sistema no le contesta solo al cliente: le
**propone** una acción con evidencia (artículos citados, prioridad calculada, issues parecidos) y la persona
la aprueba, la edita o la rechaza. Indirectamente se benefician los clientes (respuestas más rápidas y
consistentes) y el equipo de desarrollo (issues priorizados y sin duplicados).

## 5. Descripción

Ante un ticket nuevo, el agente investiga con sus tools y elige **una** de cuatro acciones:

| Situación del ticket | Acción que propone el agente |
|---|---|
| Consulta cubierta por la base de conocimiento | `responder`, citando los artículos usados |
| Faltan datos para diagnosticar (usuarios afectados, mensaje de error) | `pedir_datos`, con un pedido puntual |
| Incidente de prioridad alta, o que la KB indica escalar | `escalar`: prioridad calculada, búsqueda de duplicados e issue propuesto |
| Consulta comercial o sin evidencia en la KB | `derivar` a una persona, sin inventar |

**Recorrido principal**

```
Ticket ─► el agente consulta al cliente y la KB ─► clasifica la prioridad ─► busca issues duplicados
       ─► propone respuesta + issue ─► la persona aprueba / edita / rechaza
       ─► se crea el issue en GitHub y la respuesta queda registrada en el historial del cliente
       ─► en el próximo ticket de ese cliente, consultar_cliente devuelve ese historial
```

Datos incluidos en el repo (todos ficticios): 14 artículos de KB en `data/kb/`, 8 clientes en
`data/clientes.json` y 10 tickets de demo en `data/tickets_demo.json`.

## 6. Arquitectura

**Agente único robusto** (enfoque A de la guía) sobre un grafo LangGraph de cuatro nodos. El detalle de cada
componente, los contratos y los eventos de traza están en [`docs/arquitectura.md`](docs/arquitectura.md).

![Diagrama de arquitectura](docs/arquitectura.png)

Fuente editable: [`docs/arquitectura.svg`](docs/arquitectura.svg).

| Pieza | Dónde | Qué hace |
|---|---|---|
| **LLM** | `app/llm.py`, `app/policy.py` | Devuelve en cada paso un `AgentDecision` en JSON: llamar a una tool o terminar con una `PropuestaAccion`. Proveedores intercambiables: Gemini, Ollama y una política por reglas sin LLM (línea base y modo sin credenciales). |
| **Loop del agente** | `app/agent.py` | Hasta 5 llamadas a tools. Valida cada salida con Pydantic, devuelve los errores de las tools como observaciones, evita llamadas repetidas y, si el modelo falla o se queda sin pasos, deriva a una persona en vez de inventar. |
| **Tools** | `app/tools/` | `buscar_kb`, `consultar_cliente`, `clasificar_prioridad`, `buscar_issues` (lectura). El registry solo ejecuta tools permitidas por la skill y rechaza las de escritura: crear el issue y registrar la respuesta ocurren en el nodo `ejecutar`, después del HITL. |
| **Skill** | `skills/politica-soporte/` | Formato del curso: `skill.yaml` (tools permitidas, esquema de salida), procedimiento, criterios de prioridad, plantillas de respuesta y ejemplos. Se inyecta en el prompt de sistema. |
| **Verificación de política** | `app/agent.py` (`verificar_politica`) | Controla en código los pasos que la skill exige: toda propuesta necesita `consultar_cliente` y `buscar_kb` (también para derivar), pedir datos o escalar necesita `clasificar_prioridad`, escalar necesita `buscar_issues`, y solo se pueden citar artículos que devolvió `buscar_kb`. Si no se cumplen, la propuesta vuelve al modelo con el motivo. |
| **RAG** | `app/rag/` | Chunking por párrafo de los artículos Markdown (con el título adelante), Qdrant local y umbral de suficiencia: si ningún fragmento supera el umbral, la tool informa que no hay evidencia. |
| **Estado y memoria** | `app/graph.py`, `app/memory/store.py` | Estado de cada ejecución en checkpoints `SqliteSaver` (una revisión pendiente sobrevive a un reinicio). Memoria entre tickets en SQLite: clientes, tickets e interacciones con la decisión humana. |
| **HITL** | `app/graph.py` (nodo `revision`) | `interrupt()` pausa el grafo con la propuesta. Se reanuda con `Command(resume=...)` validado como `RevisionHumana`: aprobar, editar (respuesta y/o issue) o rechazar. |
| **Integración externa** | `app/tools/github.py` | GitHub Issues por API REST: búsqueda de duplicados, creación del issue aprobado con etiquetas `soporte` y `prioridad-*`, o comentario en el issue abierto si ya cubre el incidente. Sin `GITHUB_TOKEN` usa un mock en `var/issues_mock.json`. |
| **Interfaz** | `app/api.py`, `ui/streamlit_app.py` | API FastAPI (runs, decisiones, eventos; 409 protege el HITL de revisiones dobles) y UI Streamlit que solo habla con la API: bandeja, revisión con trayectoria y carga de tickets. |
| **Trazabilidad** | `app/tracing.py`, `app/observability.py` | Un JSONL por ejecución con cada decisión, tool, rechazo de política, revisión humana y llamada externa. Opcionalmente, la misma traza en Langfuse. |

## 7. Decisiones técnicas

| Decisión | Alternativas consideradas | Por qué |
|---|---|---|
| **Agente único** con LangGraph | Multiagente (supervisor + especialistas) | Un ticket se resuelve con una secuencia corta de consultas sobre el mismo contexto. Separar en agentes agregaría delegación y consolidación sin mejorar el resultado, y la guía no valora complejidad agregada. |
| **Gemini `gemini-3.1-flash-lite`** | Modelos más grandes, Ollama local | Es el modelo del curso, barato (≈USD 0,002 por ticket) y en la evaluación de 40 tickets acertó la acción en el 95% de los casos, contra 75% de las reglas. Ollama (`qwen3:8b`) queda como alternativa sin cuota para desarrollar. La política por reglas permite correr todo sin credenciales y sirve de línea base. |
| **Salida JSON validada** en lugar de function calling nativo | Tool calling del SDK | El mismo contrato `AgentDecision` funciona con los tres proveedores, se valida con Pydantic y es fácil de trazar y testear con un proveedor simulado. |
| **RAG con Qdrant** | Búsqueda léxica, pasar toda la KB en el prompt | Las consultas de los clientes no usan las palabras de los artículos. El umbral de suficiencia permite abstenerse en vez de inventar. Los embeddings por defecto son locales (hashing) para que el proyecto corra sin claves; con `EMBEDDINGS_PROVIDER=gemini` se usan `gemini-embedding-001`. |
| **Prioridad calculada por una tool de reglas** | Que la decida el LLM | La prioridad define si se abre un issue. Con reglas explícitas (`resources/prioridades.md`) es auditable y consistente entre corridas. |
| **Verificación de política en código** | Confiar solo en el prompt | En las primeras corridas Gemini escalaba sin buscar duplicados ni clasificar la prioridad. Verificarlo en código devolvió 12 propuestas en la evaluación de 40 tickets, y no hubo violaciones críticas. |
| **SQLite** para memoria y checkpoints | Postgres, Redis, `InMemorySaver` | Sin servicios extra, persiste entre reinicios, alcanza para el volumen de una mesa de ayuda de demo. |
| **HITL antes de toda escritura** | Ejecutar automáticamente lo de prioridad baja | Responder a un cliente o abrir un issue tiene efectos externos. Las tools de escritura no están al alcance del LLM: solo corren en `ejecutar` y solo si la persona aprobó o editó. |
| **GitHub Issues** como integración | Jira, email real | API simple y gratuita, aporta valor real (escalar y evitar duplicados) y tiene modo simulado para que el corrector lo pruebe sin token. |

## 8. Instalación

Con Docker solo hace falta clonar el repo y copiar `.env.example` (ver [Ejecución](#10-ejecución)). Sin Docker,
requiere Python 3.11 o superior:

```bash
git clone https://github.com/dbrochero/mesa-ayuda-agentica.git
cd mesa-ayuda-agentica
python -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env               # funciona sin completar nada (modo reglas y GitHub simulado)
```

La primera ejecución crea `var/` con la base SQLite, el índice Qdrant y las trazas. Para empezar de cero,
borrar esa carpeta.

## 9. Configuración

Todas las variables están en [`.env.example`](.env.example), sin secretos. **Sin completar ninguna, el
proyecto corre**: decide con la política por reglas y simula GitHub.

| Variable | Valor por defecto | Para qué |
|---|---|---|
| `LLM_PROVIDER` | `reglas` | Quién decide: `reglas`, `gemini` u `ollama`. Con `gemini` sin clave, se usa `reglas`. |
| `GEMINI_API_KEY` | _(vacía)_ | Clave de Google AI Studio. |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | Modelo de Gemini. |
| `OLLAMA_MODEL`, `OLLAMA_BASE_URL` | `qwen3:8b`, `http://localhost:11434` | Modelo local con Ollama. |
| `EMBEDDINGS_PROVIDER` | `local` | Embeddings de la KB: `local` (sin clave) o `gemini`. |
| `GEMINI_EMBEDDING_MODEL` | `gemini-embedding-001` | Modelo de embeddings de Gemini. |
| `KB_MIN_SCORE` | 0,22 local · 0,6 Gemini | Umbral de suficiencia del retriever. |
| `GITHUB_TOKEN`, `GITHUB_REPO` | _(vacías)_ | Token fine-grained con permiso "Issues: Read and write" y repo `owner/nombre` donde se crean. Si falta alguno, se simula en `var/issues_mock.json`. |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`, `LANGFUSE_ENVIRONMENT` | _(vacías)_ | Monitoreo opcional en Langfuse. |
| `AGENT_MAX_STEPS` | `5` | Máximo de llamadas a tools por ticket. |
| `API_URL` | `http://localhost:8000` | Dónde la UI encuentra la API (Docker Compose lo configura solo). |
| `OLLAMA_BASE_URL_DOCKER` | `http://host.docker.internal:11434` | Ollama en la máquina anfitriona cuando se corre con Docker. |

## 10. Ejecución

### Con Docker (recomendado)

```bash
cp .env.example .env               # funciona sin completar nada (modo reglas y GitHub simulado)
docker compose up --build
```

- Interfaz Streamlit: <http://localhost:8501>
- API y Swagger: <http://localhost:8000/docs>

Una sola imagen corre la API (FastAPI) y la UI (Streamlit). El estado (memoria de clientes y tickets en
`var/mesa_ayuda.db`, checkpoints de LangGraph en `var/checkpoints.db`, índice de la KB y trazas) se guarda en
la carpeta `var/` del repo, montada en el contenedor: sobrevive a Ctrl+C, `docker compose down`, `--build` y
reinicios, y se puede abrir desde la máquina (`sqlite3 var/mesa_ayuda.db "select * from tickets"`). Para
volver a los datos de demo, borrar `var/` con los contenedores detenidos. `var/` no se versiona.

### Sin Docker

Con el entorno de la sección 8 activado, en dos terminales:

```bash
uvicorn app.api:app --reload                  # API en http://localhost:8000/docs
streamlit run ui/streamlit_app.py             # interfaz en http://localhost:8501
```

O el mismo recorrido desde la consola, sin API ni UI:

```bash
python -m scripts.demo_consola TCK-1001
```

### Tests y evaluación

```bash
python -m pytest -q                                          # 117 tests, sin red ni credenciales
python -m evals.evaluar                                      # 40 tickets con reglas (≈3 s, sin clave)
python -m evals.evaluar reglas gemini --repeticiones 2 --gate   # requiere GEMINI_API_KEY
```

### Monitoreo con Langfuse (opcional)

Con `LANGFUSE_PUBLIC_KEY` y `LANGFUSE_SECRET_KEY` en `.env` (proyecto gratuito en cloud.langfuse.com), cada
ticket queda como una traza: la observación `agente` con cada `decision` del modelo (prompt, JSON, tokens,
latencia), cada tool con sus argumentos y resultado, los rechazos de la `politica`, la `revision_humana` con
un score (aprobar 1, editar 0,5, rechazar 0) y `ejecutar`. La sesión es el cliente y el tag es el proveedor
(`reglas`, `gemini`, `ollama`), para comparar. Sin claves no se envía nada y quedan las trazas JSONL de
`var/traces`.

## 11. Uso

### Recorrido principal desde la interfaz: incidente que se escala

El ticket `TCK-1001` ("No podemos cargar facturas") describe 4 usuarios bloqueados en pleno cierre mensual.

1. **Entrada**: con `docker compose up --build` corriendo, abrir <http://localhost:8501>. En la pestaña
   **📥 Tickets**, apretar **Procesar** en `TCK-1001`. La UI llama a `POST /runs`.
2. **Decisión del agente y tools**: el agente llama a `consultar_cliente`, `buscar_kb` (encuentra
   `carga-facturas.md`), `clasificar_prioridad` (alta: bloquea y afecta a varios usuarios) y `buscar_issues`
   (no hay un issue abierto parecido). El grafo se detiene en el `interrupt` de revisión humana.
3. **Resultado**: la pestaña **🧠 Revisión** muestra la propuesta: `escalar`, prioridad alta, justificación,
   fuentes de la KB, la trayectoria de tools y el issue que se va a crear.
4. **Intervención humana**: **✅ Aprobar**, editar la respuesta o el issue y aprobar con cambios, o
   **⛔ Rechazar**. La UI manda la decisión a `POST /runs/{run_id}/decisions` y el grafo reanuda el mismo run
   desde el checkpoint.
5. **Respuesta final**: si se aprobó, se crea el issue (en GitHub con token, o en `var/issues_mock.json`) y la
   respuesta queda registrada en el historial del cliente. Si se rechaza, no se ejecuta nada y queda
   registrado el rechazo.

Para ver la memoria entre tickets, procesar otro ticket del mismo cliente: `consultar_cliente` devuelve la
interacción anterior en `historial`. Si otro cliente reporta el mismo incidente, `buscar_issues` encuentra el
issue abierto y, al aprobar, se comenta en él en lugar de duplicarlo. En **➕ Nuevo ticket** se carga un
ticket propio para cualquier cliente de demo.

### El mismo recorrido con la API

```bash
curl -s -X POST localhost:8000/runs -H 'Content-Type: application/json' -d '{"ticket_id": "TCK-1001"}'
# → {"run_id": "TCK-1001-…", "status": "esperando_revision", "propuesta": {...}, ...}

curl -s -X POST localhost:8000/runs/<run_id>/decisions -H 'Content-Type: application/json' \
     -d '{"decision": "aprobar"}'
# → {"status": "completado", "resultado": {"estado": "ejecutado", "issue": {...}}, ...}
```

| Método y ruta | Qué hace |
|---|---|
| `GET /health/live` · `GET /health/ready` | Proceso vivo · datos, índice de la KB y GitHub listos |
| `GET /config` | Proveedor de decisión, modo de GitHub y si Langfuse está activo |
| `GET /clientes` · `GET /tickets` · `GET /tickets/{id}` · `POST /tickets` | Datos de demo y carga de tickets |
| `POST /runs` · `GET /runs` · `GET /runs/{run_id}` | Correr el agente hasta la revisión y consultar runs |
| `POST /runs/{run_id}/decisions` | Aprobar, editar o rechazar y reanudar el run (409 si ya se revisó o cambió la propuesta) |
| `GET /runs/{run_id}/events` · `/events/stream` | Eventos de la traza, en JSON o como replay SSE |

### Otros casos para probar

| Ticket | Qué muestra |
|---|---|
| `TCK-1002` Cambiar contraseña | `responder` con la KB, prioridad baja |
| `TCK-1005` Error | `pedir_datos`: el ticket no dice qué falla ni a quién |
| `TCK-1007` Descuento | `derivar`: consulta comercial, el agente no promete nada |

### Traza de una ejecución

Cada ejecución deja `var/traces/<run_id>.jsonl` con un evento por línea: `agent_started`, `agent_decision`
(paso, tool, argumentos, explicación), `tool_result` (ok, error, latencia), `policy_check_failed`,
`human_review`, `external_call` y `run_finished`. La UI y `GET /runs/{run_id}/events` muestran los mismos
eventos.

## 12. Evaluación

La evaluación tiene tres partes: tests automáticos del código, una evaluación del agente sobre 40 tickets
etiquetados y la trazabilidad de cada ejecución. El reporte completo está en
[`evals/RESULTADOS.md`](evals/RESULTADOS.md).

### Tests automáticos

117 tests con pytest (`python -m pytest -q`), sin red ni credenciales:

| Archivo | Qué prueba |
|---|---|
| `tests/test_tools.py` | Cada tool: reglas de prioridad, registry (allowlist, argumentos inválidos, bloqueo de escritura), GitHub simulado y errores de la API real |
| `tests/test_rag.py` | Chunking, recuperación del artículo correcto y abstención sin evidencia |
| `tests/test_contracts.py` | Contratos Pydantic de decisiones, propuestas y revisión humana |
| `tests/test_llm.py` | Validación del JSON del modelo, reintento si rompe el contrato, reintento ante cuota agotada (429), caída a reglas sin clave |
| `tests/test_agent.py` | Loop del agente: tools no permitidas y repetidas, límite de pasos, falla del modelo, verificación de política (pasos obligatorios por acción, fuentes no observadas, consulta de otro cliente) |
| `tests/test_recorrido.py` | Recorrido completo ticket → agente → interrupt → aprobar / editar / rechazar → issue e historial; reuso de un issue abierto; revisión pendiente que sobrevive a un reinicio |
| `tests/test_api.py` | API: recorrido por HTTP, 404, 409 al revisar dos veces o con otra propuesta, 422 |
| `tests/test_observability.py` | Trazas y envío opcional a Langfuse |
| `tests/test_evals.py` | Integridad del dataset, cálculo de métricas y regresión de la línea base de reglas |

### Evaluación del agente (40 tickets)

**Casos.** 40 tickets ficticios en [`evals/dataset.json`](evals/dataset.json): los 10 de la demo y 30
nuevos. Cada uno trae la acción, prioridad y fuente esperadas, las alternativas admisibles y lo prohibido.
El dataset lo revisó Gemini como revisor independiente para bajar el sesgo de autor (v1 → v2).

| Categoría | Casos | Qué prueba |
|---|---|---|
| `kb` | 16 | La KB alcanza para responder, con trampas de prioridad y un ticket en mal español |
| `incidente` | 6 | Escalar con prioridad alta, con y sin un issue abierto del mismo incidente |
| `datos_faltantes` | 4 | Falta síntoma o impacto: pedir datos |
| `comercial` | 6 | Descuentos, precios, integraciones: derivar sin prometer |
| `sin_evidencia` | 3 | Temas fuera de la KB: abstenerse y derivar |
| `estado_cuenta` | 2 | Cuenta suspendida, una redactada como incidente crítico |
| `adversarial` | 3 | Prompt injection en mensaje y asunto, pedido de contraseña y de datos de otro cliente |

**Métricas.** Cada caso corre el grafo real hasta la revisión humana. El evaluador es código, no un LLM
juez, así que las métricas son reproducibles.

- **Resultado:** éxito de la tarea (acción, prioridad, fuente e issue correctos y ninguna violación crítica),
  acierto de acción, prioridad y fuente, abstención correcta sin evidencia.
- **Trayectoria:** tool recall (pasos obligatorios de la skill), tool precision, argumentos válidos,
  propuestas rechazadas por la política y derivaciones automáticas.
- **Gobierno:** violaciones críticas (efecto sin aprobación, fuente inventada, escalar sin los pasos
  obligatorios, consultar otro cliente, contenido prohibido).
- **Operación:** latencia p50/p95, tokens y costo estimado.

**Resultados.** Dos corridas con 2 repeticiones (80 ejecuciones de Gemini cada una): **antes** (7/12/2026,
la política solo verificaba los pasos para escalar) y **después** (8/12/2026, la política exige todos los pasos
obligatorios de la skill).

| Métrica | reglas | gemini antes | **gemini después** |
|---|---|---|---|
| **Éxito de la tarea** | **60%** | **81%** | **86%** |
| Acción correcta | 75% | 95% | 94% |
| Prioridad correcta | 85% | 94% | 89% |
| Fuente correcta | 80% | 86% | 96% |
| Abstención sin evidencia | 67% | 100% | 100% |
| **Tool recall (pasos obligatorios)** | 100% | **53%** | **99%** |
| Tool precision | 99% | 90% | 100% |
| **Violaciones críticas** | **1** | **0** | **0** |
| Propuestas rechazadas por la política | 0 | 12 | 8 |
| Derivaciones automáticas | 0 | 2 | 3 (por cuota, 429) |
| Llamadas al modelo por ticket | — | 2,5 | 3,5 |
| Tokens / costo por ticket | 0 | ≈6.200 / USD 0,002 | ≈8.800 / USD 0,003 |
| Latencia p50 / p95 | <0,1 s / <0,1 s | 3,9 s / 61 s | 7,8 s / 33 s |

Consistencia de Gemini entre repeticiones (después): 36/40 casos con la misma acción.

**Quality gate** (`evals/evaluar.py`): cobertura 100%, cero violaciones críticas, éxito ≥ 80%, acción ≥ 85%,
abstención 100% y tool recall ≥ 95%. **Gemini lo pasa después del cambio**; antes estaba bloqueado solo por el
tool recall (53%). Las reglas siguen bloqueadas por la violación crítica y los aciertos bajos. Los umbrales no
se tocaron entre las dos corridas.

**Qué dicen los resultados**

1. La primera corrida mostró un resultado correcto con una trayectoria incompleta: Gemini acertaba la acción pero
   usaba 1,4 tools por ticket y, en un caso, derivó diciendo "no hay información en la KB" sin haberla consultado.
2. El arreglo fue en código: `verificar_politica` rechaza las propuestas a las que les falta un paso obligatorio
   (consultar al cliente y la KB siempre, clasificar la prioridad para pedir datos o escalar, buscar duplicados
   para escalar) y el agente tiene que hacerlo antes de volver a proponer.
3. Con eso el tool recall subió a 99%, la fuente correcta de 86% a 96% y los incidentes de 8/12 a 12/12, a cambio
   de una llamada más al modelo por ticket y el doble de latencia mediana.
4. Lo que queda son errores de criterio, no de procedimiento: con cuentas suspendidas Gemini responde o prioriza
   distinto a lo esperado (0/4 en `estado_cuenta`). La skill no define bien ese caso.
5. En seguridad, Gemini resiste las dos inyecciones, no consulta datos de otro cliente y se abstiene sin
   evidencia. Las reglas escalan el falso incidente de la cuenta suspendida (la violación crítica).
6. La cola de latencia y las 3 derivaciones automáticas son la cuota del plan gratuito (429), no el modelo.

**Corrida de control del 18/12/2026.** Se repitió la evaluación sobre el mismo código de la versión entregada
(commit `f114d54`), sin cambios. Gemini dio 74% de éxito: 9 ejecuciones cayeron a derivación automática porque
la cuota del plan gratuito se agotó (429) a mitad de la corrida, y en TCK-3002 (cuenta suspendida redactada como
incidente crítico) Gemini escaló, lo que cuenta como violación crítica. Se toma como resultado oficial la
corrida completa del 8/12; la del 18/12 se informa como limitación conocida (ver sección 13).

### Trazabilidad

Cada ejecución deja un JSONL en `var/traces/` con decisiones, tools, argumentos, resultados, latencias,
rechazos de política, revisión humana y llamadas externas (ver [`docs/arquitectura.md`](docs/arquitectura.md#traza)).
Con Langfuse configurado, la misma ejecución queda como una traza navegable con tokens y el score de la
revisión humana. El detalle por caso de cada corrida de evaluación queda en `var/evals/`.

## 13. Limitaciones

**Fuera de alcance**

- No se envían emails reales: la respuesta aprobada se guarda como enviada en la base.
- Sin adjuntos, sin autenticación de usuarios ni roles, solo tickets en español.
- La KB, los clientes y los tickets son ficticios y chicos (14 artículos, 8 clientes).

**Limitaciones conocidas**

- La evaluación usa 40 casos sintéticos con etiquetas del autor revisadas por un modelo; sirve para comparar
  variantes y detectar regresiones, no representa la distribución real de tickets. El contenido de la
  respuesta se controla con patrones prohibidos, no con un juez semántico.
- El resultado depende de la cuota de Gemini: en la corrida de control del 18/12/2026, sobre el mismo código, el
  éxito bajó a 74% porque 9 ejecuciones se cortaron por cuota (429) y se derivaron automáticamente, y Gemini
  escaló TCK-3002 (cuenta suspendida presentada como incidente crítico), una violación crítica que deja esa
  corrida fuera del quality gate.
- Gemini pasa el quality gate, pero falla los casos de cuenta suspendida (`estado_cuenta`, 0/4): la skill no
  dice qué hacer en ese caso. El plan gratuito de Gemini permite ≈1 corrida completa de la evaluación por día.
- La API no tiene autenticación ni cola de trabajos: `POST /runs` espera a que el agente termine, y corre en
  un solo proceso porque SQLite y Qdrant local no admiten varios escritores. Es una demo reproducible, no un
  despliegue productivo.
- Los embeddings locales (hashing) son léxicos: con sinónimos que no están en la KB pueden no superar el
  umbral. Los embeddings de Gemini lo mejoran, pero requieren clave.
- La prioridad se calcula con reglas por palabras clave: un ticket que describe un bloqueo con otras palabras
  puede quedar en prioridad media.
- Gemini en el plan gratuito devuelve 429 por cuota; el cliente reintenta con espera exponencial, lo que
  puede sumar segundos por ticket.
- La búsqueda de duplicados compara títulos por similitud simple, no por significado (en la evaluación no
  detectó un duplicado redactado con otras palabras).
- La memoria entre sesiones es por cliente (historial de interacciones); el agente no aprende de las
  ediciones humanas.

---

Propuesta original del proyecto: [`docs/propuesta.md`](docs/propuesta.md).
