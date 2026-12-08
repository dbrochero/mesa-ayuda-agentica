# Arquitectura

Complemento de la sección 6 del [README](../README.md). Describe el grafo, el loop del agente, los contratos,
el estado y la traza tal como están implementados.

## Capas

`ui/streamlit_app.py` (Streamlit) → `app/api.py` (FastAPI) → `app/service.py` (`MesaAyuda`, única puerta al
agente) → `app/graph.py` (grafo LangGraph). La consola (`scripts/demo_consola.py`) y la evaluación
(`evals/evaluar.py`) usan el mismo servicio. Con Docker Compose, la API y la UI son dos contenedores de la
misma imagen y el estado vive en la carpeta `var/` del host, montada en `/app/var`.

## Grafo

```mermaid
flowchart LR
    S((inicio)) --> A[cargar_contexto]
    A --> B[agente]
    B --> C[revision<br/>interrupt]
    C -->|Command resume| D[ejecutar]
    D --> E((fin))
```

| Nodo | Archivo | Entrada → salida | Efectos |
|---|---|---|---|
| `cargar_contexto` | `app/graph.py` | `ticket_id` → `ticket` validado como `Ticket` | Lee SQLite |
| `agente` | `app/agent.py` | `ticket` → `propuesta`, `observaciones`, `uso`, `fallback` | Solo tools de lectura |
| `revision` | `app/graph.py` | `propuesta` → `revision` (`RevisionHumana`) | Ninguno antes del `interrupt()`: al reanudar, el nodo se vuelve a ejecutar desde el principio |
| `ejecutar` | `app/graph.py` | `propuesta` + `revision` → `resultado` | Si se aprobó y la acción es `escalar`, crea el issue en GitHub o comenta en el issue abierto que ya cubre el incidente; registra la interacción en SQLite |

El estado del grafo (`EstadoTicket`) se guarda en checkpoints `SqliteSaver` con `thread_id = run_id`. Una
ejecución que quedó esperando revisión se puede retomar después de reiniciar la aplicación
(`tests/test_recorrido.py::test_revision_pendiente_sobrevive_un_reinicio`).

## Loop del agente

```mermaid
sequenceDiagram
    participant G as Grafo
    participant A as Loop (agent.py)
    participant M as Proveedor (Gemini / Ollama / reglas)
    participant R as ToolRegistry
    participant P as verificar_politica

    G->>A: ticket
    loop hasta 5 tools (+1 decisión final y hasta 3 propuestas rechazadas)
        A->>M: prompt de sistema (rol + skill + tools + esquema) y observaciones
        M-->>A: AgentDecision (JSON validado)
        alt tool_call
            A->>R: execute(tool, args, allowlist de la skill)
            R-->>A: {ok, output | error, latency_ms}
        else finish
            A->>P: propuesta + observaciones
            alt cumple
                P-->>A: []
                A-->>G: propuesta
            else no cumple
                P-->>A: motivos
                Note over A,M: la propuesta vuelve al modelo con los motivos
            end
        end
    end
    Note over A: error del modelo, sin pasos o insiste en lo mismo → derivar a una persona
```

Manejo de errores:

| Situación | Qué pasa |
|---|---|
| El modelo devuelve JSON inválido o que rompe el contrato | Se le pide de nuevo (2 intentos); si sigue, derivación automática |
| Cuota agotada (429) o error 5xx de Gemini | Reintento con espera exponencial (2, 4 y 8 s) |
| Tool inexistente, no permitida por la skill, o de escritura | El registry devuelve `ok: false` y el agente lo observa |
| Argumentos inválidos | Validación Pydantic en el registry, el error se observa |
| La tool lanza una excepción | Se convierte en observación con el error |
| Misma tool con los mismos argumentos | No se ejecuta; se observa el aviso |
| La propuesta saltea un paso obligatorio de la skill o cita una fuente no observada | `verificar_politica` la devuelve al modelo con todos los motivos juntos; si repite lo mismo o se queda sin pasos, derivación automática |

Pasos obligatorios que exige `verificar_politica` (`pasos_obligatorios` en `app/agent.py`, la misma
definición que usa la evaluación):

| Acción propuesta | Pasos que tienen que estar observados |
|---|---|
| `responder`, `derivar` | `consultar_cliente` (del cliente del ticket) y `buscar_kb` |
| `pedir_datos` | Los anteriores y `clasificar_prioridad` |
| `escalar` | Los anteriores y `buscar_issues` |
| Se agotan los pasos | Derivación automática a una persona |
| Propuesta que no cumple la política | Se devuelve con los motivos; si insiste o no quedan pasos, derivación |

## Contratos (`app/contracts.py`)

- `AgentDecision`: `action` (`tool_call` | `finish`), `tool_name`, `tool_args`, `explanation`, `propuesta`.
- `PropuestaAccion`: `accion` (`responder` | `pedir_datos` | `escalar` | `derivar`), `prioridad`,
  `respuesta_cliente`, `justificacion`, `fuentes`, `issue` o `issue_existente`. Reglas: escalar exige un issue
  (nuevo o existente), solo escalar puede llevar issue, responder exige al menos una fuente.
- `RevisionHumana`: `decision` (`aprobar` | `editar` | `rechazar`), `respuesta_editada`, `issue_editado`,
  `comentario`, `revisor`. Editar exige algún cambio.
- Argumentos de cada tool: `BuscarKbArgs`, `ConsultarClienteArgs`, `ClasificarPrioridadArgs`, `BuscarIssuesArgs`.

## Tools

| Tool | Fuente | Salida |
|---|---|---|
| `buscar_kb` | Qdrant local sobre `data/kb/*.md` | Fragmentos con fuente y score, y si la evidencia es suficiente según `KB_MIN_SCORE` |
| `consultar_cliente` | SQLite | Plan, estado de cuenta, usuarios, comprobantes del mes e historial de interacciones |
| `clasificar_prioridad` | Reglas de `skills/politica-soporte/resources/prioridades.md` | Prioridad, señales encontradas y si falta información de impacto |
| `buscar_issues` | GitHub Issues (o mock) | Issues abiertos con título parecido |

Las acciones con efecto (crear el issue y registrar la respuesta) no son tools del LLM: las ejecuta el nodo
`ejecutar` solo después de la revisión humana.

## Skill `politica-soporte`

```
skills/politica-soporte/
├── skill.yaml          # nombre, versión, tools permitidas, esquema de salida
├── instructions.md     # procedimiento paso a paso
├── examples.json       # ejemplos de ticket → acción, prioridad y fuente
└── resources/
    ├── prioridades.md  # criterios alta / media / baja
    └── plantillas.md   # tono y plantillas de respuesta
```

`app/skills.py` la carga (con allowlist de skills y control de rutas) y `skill.allowed_tools` es la allowlist
que el registry aplica en cada llamada.

## Memoria

| Qué | Dónde | Dura |
|---|---|---|
| Estado de una ejecución (propuesta, observaciones, revisión) | `var/checkpoints.db` (`SqliteSaver`) | Hasta que se borra `var/` |
| Clientes, tickets e interacciones con la decisión humana | `var/mesa_ayuda.db` | Entre tickets y reinicios |
| Índice vectorial de la KB | `var/qdrant/` | Se reconstruye si falta |
| Issues simulados | `var/issues_mock.json` | Solo en modo simulado |

## Traza

`var/traces/<run_id>.jsonl`, un evento por línea con `ts` y `run_id`:

| Evento | Datos |
|---|---|
| `node` | nodo del grafo |
| `agent_started` | ticket, proveedor |
| `agent_decision` | paso, acción, tool, argumentos, explicación, intentos |
| `tool_result` | tool, ok, error, latencia |
| `policy_check_failed` | acción propuesta y motivos |
| `llm_error`, `max_steps_reached` | causa de una derivación automática |
| `agent_finished` | acción, prioridad, fallback, tools usadas, tokens, llamadas y latencia del modelo |
| `human_review` | decisión y revisor |
| `external_call` | sistema (`github`), ok, número y URL del issue o error |
| `run_finished` | estado, respuesta enviada, issue |

Con claves de Langfuse, la misma ejecución se envía como una traza con observaciones `agente`, `decision`
(generación con tokens), cada tool, `politica`, `revision_humana` (con score) y `ejecutar`.
