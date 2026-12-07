# Mesa de Ayuda Agéntica

<!--
  Marcadores pendientes: buscar "PENDIENTE(" en este archivo.
  - PENDIENTE(ui-docker): comandos de la API FastAPI, la interfaz Streamlit y Docker Compose.
  - PENDIENTE(eval-40): resultados del dataset de 40 tickets.
  - PENDIENTE(entrega): link del video, tag v1.0-tfi.
  Completarlos cuando se integren esas ramas y borrar este comentario.
-->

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
| Interfaz | Consola · API FastAPI · Streamlit _(ver [Ejecución](#10-ejecución))_ |
| Video de demo | _PENDIENTE(entrega): link al video de 3 a 5 minutos_ |
| Versión entregada | tag `v1.0-tfi` _(PENDIENTE(entrega))_ |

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

```mermaid
flowchart TD
    subgraph Interfaces
        CLI[Consola<br/>scripts/demo_consola.py]
        API[API FastAPI]
        UI[Streamlit]
    end
    CLI & API & UI --> SVC[MesaAyuda<br/>app/service.py]
    SVC --> G

    subgraph G[Grafo LangGraph · app/graph.py]
        N1[cargar_contexto] --> N2[agente<br/>loop decidir → tool → observar]
        N2 --> N3{{revision<br/>interrupt: aprobar / editar / rechazar}}
        N3 --> N4[ejecutar]
    end

    N2 <--> LLM[Proveedor de decisión<br/>Gemini · Ollama · reglas]
    N2 --> SK[Skill politica-soporte<br/>instrucciones, prioridades, plantillas, ejemplos]
    N2 --> POL[verificar_politica<br/>pasos obligatorios en código]
    N2 --> REG[ToolRegistry<br/>allowlist + validación Pydantic]

    REG --> T1[buscar_kb] --> QD[(Qdrant local<br/>KB vectorizada)]
    REG --> T2[consultar_cliente] --> DB[(SQLite<br/>clientes, tickets, historial)]
    REG --> T3[clasificar_prioridad<br/>reglas de la skill]
    REG --> T4[buscar_issues] --> GH[GitHub Issues API]

    N4 -->|solo si se aprobó| GH
    N4 --> DB
    G -.checkpoints.-> CK[(SQLite<br/>SqliteSaver)]
    N2 -.eventos.-> TR[Trazas JSONL<br/>var/traces · Langfuse opcional]
```

| Pieza | Dónde | Qué hace |
|---|---|---|
| **LLM** | `app/llm.py`, `app/policy.py` | Devuelve en cada paso un `AgentDecision` en JSON: llamar a una tool o terminar con una `PropuestaAccion`. Proveedores intercambiables: Gemini, Ollama y una política por reglas sin LLM (línea base y modo sin credenciales). |
| **Loop del agente** | `app/agent.py` | Hasta 5 llamadas a tools. Valida cada salida con Pydantic, devuelve los errores de las tools como observaciones, evita llamadas repetidas y, si el modelo falla o se queda sin pasos, deriva a una persona en vez de inventar. |
| **Tools** | `app/tools/` | `buscar_kb`, `consultar_cliente`, `clasificar_prioridad`, `buscar_issues` (lectura). El registry solo ejecuta tools permitidas por la skill y rechaza las de escritura: crear el issue y registrar la respuesta ocurren en el nodo `ejecutar`, después del HITL. |
| **Skill** | `skills/politica-soporte/` | Formato del curso: `skill.yaml` (tools permitidas, esquema de salida), procedimiento, criterios de prioridad, plantillas de respuesta y ejemplos. Se inyecta en el prompt de sistema. |
| **Verificación de política** | `app/agent.py` (`verificar_politica`) | Controla en código los pasos que la skill exige: para escalar hay que haber llamado a `clasificar_prioridad` y `buscar_issues`, y solo se pueden citar artículos que devolvió `buscar_kb`. Si no se cumplen, la propuesta vuelve al modelo con el motivo. |
| **RAG** | `app/rag/` | Chunking por párrafo de los artículos Markdown (con el título adelante), Qdrant local y umbral de suficiencia: si ningún fragmento supera el umbral, la tool informa que no hay evidencia. |
| **Estado y memoria** | `app/graph.py`, `app/memory/store.py` | Estado de cada ejecución en checkpoints `SqliteSaver` (una revisión pendiente sobrevive a un reinicio). Memoria entre tickets en SQLite: clientes, tickets e interacciones con la decisión humana. |
| **HITL** | `app/graph.py` (nodo `revision`) | `interrupt()` pausa el grafo con la propuesta. Se reanuda con `Command(resume=...)` validado como `RevisionHumana`: aprobar, editar (respuesta y/o issue) o rechazar. |
| **Integración externa** | `app/tools/github.py` | GitHub Issues por API REST: búsqueda de duplicados y creación del issue aprobado. Sin `GITHUB_TOKEN` usa un mock en `var/issues_mock.json`. |
| **Trazabilidad** | `app/tracing.py`, `app/observability.py` | Un JSONL por ejecución con cada decisión, tool, rechazo de política, revisión humana y llamada externa. Opcionalmente, la misma traza en Langfuse. |

## 7. Decisiones técnicas

| Decisión | Alternativas consideradas | Por qué |
|---|---|---|
| **Agente único** con LangGraph | Multiagente (supervisor + especialistas) | Un ticket se resuelve con una secuencia corta de consultas sobre el mismo contexto. Separar en agentes agregaría delegación y consolidación sin mejorar el resultado, y la guía no valora complejidad agregada. |
| **Gemini `gemini-3.1-flash-lite`** | Modelos más grandes, Ollama local | Es el modelo del curso, barato y rápido, y en la evaluación acertó 10/10 acciones. Ollama (`qwen3:8b`) queda como alternativa sin cuota para desarrollar. La política por reglas permite correr todo sin credenciales y sirve de línea base. |
| **Salida JSON validada** en lugar de function calling nativo | Tool calling del SDK | El mismo contrato `AgentDecision` funciona con los tres proveedores, se valida con Pydantic y es fácil de trazar y testear con un proveedor simulado. |
| **RAG con Qdrant** | Búsqueda léxica, pasar toda la KB en el prompt | Las consultas de los clientes no usan las palabras de los artículos. El umbral de suficiencia permite abstenerse en vez de inventar. Los embeddings por defecto son locales (hashing) para que el proyecto corra sin claves; con `EMBEDDINGS_PROVIDER=gemini` se usan `gemini-embedding-001`. |
| **Prioridad calculada por una tool de reglas** | Que la decida el LLM | La prioridad define si se abre un issue. Con reglas explícitas (`resources/prioridades.md`) es auditable y consistente entre corridas. |
| **Verificación de política en código** | Confiar solo en el prompt | En las primeras corridas Gemini escalaba sin buscar duplicados ni clasificar la prioridad. Verificarlo en código corrigió 4 propuestas en la evaluación. |
| **SQLite** para memoria y checkpoints | Postgres, Redis, `InMemorySaver` | Sin servicios extra, persiste entre reinicios, alcanza para el volumen de una mesa de ayuda de demo. |
| **HITL antes de toda escritura** | Ejecutar automáticamente lo de prioridad baja | Responder a un cliente o abrir un issue tiene efectos externos. Las tools de escritura no están al alcance del LLM: solo corren en `ejecutar` y solo si la persona aprobó o editó. |
| **GitHub Issues** como integración | Jira, email real | API simple y gratuita, aporta valor real (escalar y evitar duplicados) y tiene modo simulado para que el corrector lo pruebe sin token. |

## 8. Instalación

Requiere Python 3.11 o superior y git. Docker es opcional _(ver [Ejecución](#10-ejecución))_.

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
| `GITHUB_TOKEN`, `GITHUB_REPO` | _(vacías)_ | Token con permiso de issues y repo `owner/nombre` donde se crean. Si falta alguno, se simula en `var/issues_mock.json`. |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`, `LANGFUSE_ENVIRONMENT` | _(vacías)_ | Monitoreo opcional en Langfuse. |
| `AGENT_MAX_STEPS` | `5` | Máximo de llamadas a tools por ticket. |

<!-- PENDIENTE(ui-docker): agregar acá las variables nuevas de la API o la UI (puerto, URL de la API), si las hay. -->

## 10. Ejecución

**Consola (disponible hoy)**: recorrido completo de un ticket con aprobación interactiva.

```bash
python -m scripts.demo_consola TCK-1001
```

**API e interfaz web**

> **PENDIENTE(ui-docker)**: completar con los comandos exactos cuando se integre la rama de la interfaz.
>
> ```bash
> # API FastAPI (Swagger en http://localhost:8000/docs)
> uvicorn <módulo>:app --reload
> # Interfaz Streamlit (http://localhost:8501)
> streamlit run <archivo>
> ```

**Docker Compose**

> **PENDIENTE(ui-docker)**: completar cuando se integre `docker-compose.yml`.
>
> ```bash
> cp .env.example .env
> docker compose up --build
> # API: http://localhost:8000/docs · UI: http://localhost:8501
> ```

**Tests**

```bash
python -m pytest -q
```

## 11. Uso

### Recorrido principal: incidente que se escala

El ticket `TCK-1001` ("No podemos cargar facturas") describe 4 usuarios bloqueados en pleno cierre mensual.

```bash
python -m scripts.demo_consola TCK-1001
```

1. **Entrada**: el grafo carga el ticket y el cliente desde SQLite.
2. **Decisión del agente y tools**: el agente llama a `consultar_cliente`, `buscar_kb` (encuentra
   `carga-facturas.md`), `clasificar_prioridad` (alta: bloquea y afecta a varios usuarios) y `buscar_issues`
   (no hay un issue abierto parecido).
3. **Resultado**: propone `escalar` con prioridad alta, una respuesta al cliente que cita el artículo y un
   issue con título, cuerpo y etiquetas.
4. **Intervención humana**: la consola pregunta `¿Aprobar (a), editar (e) o rechazar (r)?`.
5. **Respuesta final**: si se aprueba, se crea el issue (en GitHub o en el mock) y la interacción queda en el
   historial del cliente. Con `r` no se ejecuta nada y queda registrado el rechazo.

Para ver la memoria entre tickets, volver a correr un ticket del mismo cliente: `consultar_cliente` ahora
devuelve la interacción anterior en `historial`.

### Otros casos para probar

| Ticket | Qué muestra |
|---|---|
| `TCK-1002` Cambiar contraseña | `responder` con la KB, prioridad baja |
| `TCK-1005` Error | `pedir_datos`: el ticket no dice qué falla ni a quién |
| `TCK-1007` Descuento | `derivar`: consulta comercial, el agente no promete nada |

<!-- PENDIENTE(ui-docker): agregar el mismo recorrido desde la UI (capturas) y un ejemplo con curl contra la API. -->

### Traza de una ejecución

Cada ejecución deja `var/traces/<run_id>.jsonl` con un evento por línea: `agent_started`, `agent_decision`
(paso, tool, argumentos, explicación), `tool_result` (ok, error, latencia), `policy_check_failed`,
`human_review`, `external_call` y `run_finished`.

## 12. Evaluación

### Tests automáticos

45 tests con pytest (`python -m pytest -q`), sin red ni credenciales:

| Archivo | Qué prueba |
|---|---|
| `tests/test_tools.py` | Cada tool: KB, cliente, reglas de prioridad, GitHub mock; allowlist y bloqueo de escritura en el registry |
| `tests/test_rag.py` | Chunking, indexación, umbral de suficiencia y abstención |
| `tests/test_contracts.py` | Contratos Pydantic de decisiones, propuestas y revisión humana |
| `tests/test_llm.py` | Validación del JSON del modelo, reintento si rompe el contrato, reintento ante cuota agotada (429), caída a reglas sin clave |
| `tests/test_agent.py` | Loop del agente: límite de pasos, llamadas repetidas, verificación de política, fallback |
| `tests/test_recorrido.py` | Recorrido completo ticket → agente → interrupt → aprobar / editar / rechazar → issue e historial; reuso de un issue abierto; revisión pendiente que sobrevive a un reinicio |
| `tests/test_observability.py` | Trazas y envío opcional a Langfuse |

### Evaluación del agente

**Dataset**: cada ticket tiene la acción, la prioridad y el artículo de KB esperados (`evals/`).
**Métricas**: acierto de acción (task success), de prioridad y de fuente citada; derivaciones automáticas
(fallback); propuestas rechazadas por la verificación de política; tokens y latencia del modelo por ticket.
El detalle de cada corrida queda en `var/evals/` y las trazas en `var/traces/evals/`.

```bash
python -m evals.comparar_proveedores reglas gemini   # gemini requiere GEMINI_API_KEY
```

**Resultado preliminar (10 tickets de demo, 2026-11-30, `gemini-3.1-flash-lite`)**

| Proveedor | Acción | Prioridad | Fuente citada | Fallbacks | Rechazadas por la política | Tokens/ticket | Latencia LLM/ticket |
|---|---|---|---|---|---|---|---|
| reglas | 8/10 | 8/10 | 7/10 | 0 | 0 | 0 | 0 ms |
| gemini | 10/10 | 10/10 | 7/10 | 0 | 4 | ~7.300 | ~9 s |

- Las reglas fallan en `TCK-1003` (límite del plan) y `TCK-1009` (anular una factura): piden datos en vez de
  responder con la KB. Gemini acierta ambos.
- Gemini no cita la KB al derivar consultas comerciales (`TCK-1006`, `1007`, `1010`); la acción igual es correcta.
- La verificación de política corrigió 4 propuestas de Gemini que escalaban sin clasificar la prioridad o sin
  buscar duplicados.
- Con Ollama (`qwen3:8b`, Mac M1 de 16 GB) el agente acierta 6/10 acciones, con 3 derivaciones automáticas: el modelo cita artículos sin haberlos buscado; la verificación las
  rechaza y el agente deriva. Sirve para desarrollar sin cuota, no para producción.

**Resultado final (40 tickets)**

> **PENDIENTE(eval-40)**: completar cuando se integre el dataset ampliado.
>
> - Comando: `python -m evals.<script> ...`
> - Composición del dataset: cuántos tickets por acción esperada y cuántos casos difíciles (sin evidencia,
>   ambiguos, duplicados).
> - Tabla por proveedor con las mismas métricas, más selección de tools y pasos por ticket.
> - Link al reporte en `evals/resultados/`.
> - Análisis de los errores más frecuentes.

## 13. Limitaciones

**Fuera de alcance**

- No se envían emails reales: la respuesta aprobada se guarda como enviada en la base.
- Sin adjuntos, sin autenticación de usuarios ni roles, solo tickets en español.
- La KB, los clientes y los tickets son ficticios y chicos (14 artículos, 8 clientes).

**Limitaciones conocidas**

- La evaluación usa pocos casos y etiquetas hechas por el autor; los resultados indican tendencia, no
  precisión estadística.
- Los embeddings locales (hashing) son léxicos: con sinónimos que no están en la KB pueden no superar el
  umbral. Los embeddings de Gemini lo mejoran, pero requieren clave.
- La prioridad se calcula con reglas por palabras clave: un ticket que describe un bloqueo con otras palabras
  puede quedar en prioridad media.
- Gemini en el plan gratuito devuelve 429 por cuota; el cliente reintenta con espera exponencial, lo que
  puede sumar segundos por ticket.
- La búsqueda de duplicados compara títulos por similitud simple, no por significado.
- La memoria entre sesiones es por cliente (historial de interacciones); el agente no aprende de las
  ediciones humanas.

---

Propuesta original del proyecto: [`docs/propuesta.md`](docs/propuesta.md).
