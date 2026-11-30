# Propuesta TFI: Mesa de Ayuda Agéntica

Certificación Profesional en AI Agent Developer, ITBA. Entrega: 20 de diciembre de 2026.

## 1. Nombre e integrantes

- **Proyecto:** Mesa de Ayuda Agéntica para un portal de facturación (nombre de trabajo; se puede cambiar).
- **Integrantes:** Damian Brochero *(completar o confirmar)*.

## 2. Problema

Una empresa que ofrece un portal de facturación a pymes recibe tickets de soporte por email. Muchos son preguntas que ya están respondidas en la base de conocimiento (cambiar contraseña, email de validación). Otros son incidentes que hay que priorizar y escalar al equipo técnico (no se pueden cargar facturas y eso bloquea el cierre mensual). Hoy una persona lee cada ticket, busca la respuesta, decide la prioridad y, si hace falta, abre un issue para desarrollo. Es repetitivo, lento y la priorización depende de quién atienda.

## 3. Usuario

El agente de soporte de primer nivel. El sistema no responde solo: **propone** una acción con evidencia y la persona la aprueba, la edita o la rechaza.

## 4. Qué hace el sistema

Ante un ticket nuevo, el agente decide qué hacer y en qué orden:

| Situación del ticket | Decisión esperada del agente |
|---|---|
| Pregunta cubierta por la base de conocimiento | Buscar en la KB y redactar una respuesta con fuentes |
| Faltan datos (navegador, usuario afectado, impacto) | Redactar un pedido de información puntual |
| Incidente con impacto alto o que afecta a varios usuarios | Clasificar prioridad, consultar el historial del cliente y proponer crear un issue |
| La KB no tiene evidencia suficiente | Abstenerse de inventar y derivar a una persona |

**Recorrido principal de la demo:** llega un ticket → el agente consulta al cliente y la KB → clasifica prioridad → propone respuesta + issue → la persona aprueba o edita → se crea el issue en GitHub y la respuesta queda registrada → la próxima vez, el agente recuerda el historial de ese cliente.

### Alcance

- **Incluye:** tickets de texto en español, una KB de ~15 artículos ficticios, clientes y tickets ficticios en SQLite, creación real de issues en GitHub.
- **No incluye:** envío real de emails (la respuesta se guarda como "enviada" en la base), adjuntos, autenticación de usuarios, multi-idioma.

## 5. Arquitectura

**Agente único con LangGraph** (enfoque A de la guía). La guía no premia agregar agentes por complejidad, y un solo agente con buenas tools resuelve el caso. Se justifica en el README.

```
Ticket ──► cargar_contexto ──► agente (loop decidir → tool → observar, máx. 5 pasos)
              (memoria)                 │
                                        ▼
                               proponer_acción (respuesta / pedido de datos / issue / derivar)
                                        │
                                        ▼
                               revisión humana  ◄── interrupt(): aprobar / editar / rechazar
                                        │
                                        ▼
                               ejecutar (crear issue, registrar respuesta) ──► guardar memoria
```

### Componentes y cómo cubren los 8 requisitos

| Requisito del TFI | Implementación |
|---|---|
| 1. Capacidad agéntica | El LLM devuelve un `AgentDecision` (tool_call o finish) validado con Pydantic. Tools en un registry con allowlist, validación de argumentos y manejo de errores (reintento o abstención). |
| 2. Skill reutilizable | `skills/politica-soporte/` con el formato del curso (`skill.yaml`, instrucciones, ejemplos, recursos): prioridades, criterios de escalamiento, tono y plantillas de respuesta. |
| 3. Estado y memoria | Estado del grafo con `SqliteSaver` (checkpoints que sobreviven a reinicios) + base SQLite con clientes, tickets e historial de interacciones. |
| 4. Human-in-the-Loop | `interrupt()` antes de crear un issue o registrar una respuesta. La persona aprueba, edita el texto o rechaza. |
| 5. Integración externa | GitHub Issues vía API REST (token en `.env`). Modo simulado si no hay token, para que el corrector pueda correrlo igual. |
| 6. Interfaz | API FastAPI + interfaz Streamlit: bandeja de tickets, traza de decisiones del agente y panel de aprobación. |
| 7. Reproducible | `README.md`, `.env.example`, `requirements.txt`, `docker-compose.yml` (app + Qdrant), datos de demo incluidos y script de carga. |
| 8. Evidencia de calidad | Tests con pytest de cada tool y del recorrido completo (LLM simulado). Dataset de 40 tickets etiquetados, script de evaluación y trazas en JSONL. |

### Tools

| Tool | Qué hace | Efecto |
|---|---|---|
| `buscar_kb` | RAG sobre la KB con Qdrant, con umbral de suficiencia y abstención (clases 5 a 7) | Lectura |
| `consultar_cliente` | Plan, estado de cuenta y tickets anteriores del cliente en SQLite | Lectura |
| `clasificar_prioridad` | Reglas explícitas de la skill (alta / media / baja), no inventadas por el LLM | Cálculo |
| `buscar_issues` | Busca en GitHub si ya existe un issue abierto parecido, para no duplicar | Lectura externa |
| `crear_issue` | Crea el issue en GitHub con título, prioridad y resumen | **Escritura externa, requiere aprobación** |
| `registrar_respuesta` | Guarda la respuesta al cliente y cierra o actualiza el ticket | **Escritura, requiere aprobación** |

Las tools de escritura nunca las ejecuta el LLM directamente: el agente las propone y solo corren después de la aprobación humana.

### Stack

Python 3.11, LangGraph, Pydantic, Gemini (`gemini-3.1-flash-lite`, el del curso) con opción de Ollama, Qdrant, SQLite, FastAPI, Streamlit, pytest, Docker Compose.

## 6. Evaluación

- **Dataset:** 40 tickets ficticios con la acción esperada, la prioridad esperada y el artículo de KB que debería citar.
- **Métricas:** acierto de acción (task success), acierto en selección de tools, acierto de prioridad, abstención correcta cuando no hay evidencia, pasos por ticket, latencia y costo en tokens.
- **Trazabilidad:** cada ejecución guarda un JSONL con decisiones, tools llamadas, argumentos, resultados y tiempos.

## 7. Estructura del repositorio

```
mesa-ayuda-agentica/
├── README.md
├── .env.example
├── requirements.txt
├── docker-compose.yml
├── app/
│   ├── graph.py          # grafo LangGraph, nodos, interrupt
│   ├── agent.py          # loop decidir → tool → observar
│   ├── contracts.py      # modelos Pydantic
│   ├── llm.py            # proveedor Gemini / Ollama
│   ├── tools/            # una tool por archivo + registry
│   ├── memory/           # SQLite: clientes, tickets, historial
│   ├── rag/              # chunking, Qdrant, retriever
│   └── api.py            # FastAPI
├── ui/streamlit_app.py
├── skills/politica-soporte/
├── data/                 # KB, clientes y tickets de demo
├── tests/
├── evals/                # dataset, script y resultados
└── docs/arquitectura.md
```

## 8. Plan de trabajo

| Semana | Fechas | Entregable |
|---|---|---|
| 1 | 1 al 6/12 | Repo, datos de demo, RAG sobre la KB, tools de lectura, loop del agente funcionando en consola |
| 2 | 7 al 13/12 | Skill, memoria en SQLite, HITL con interrupt, integración con GitHub, API y Streamlit |
| 3 | 14 al 20/12 | Tests, dataset y evaluación, Docker, README completo, diagrama, video de demo y tag `v1.0-tfi` |

## 9. Riesgos y mitigación

| Riesgo | Mitigación |
|---|---|
| El LLM elige mal la tool o inventa | Salida estructurada validada, allowlist de tools, máximo de pasos, abstención explícita |
| Falla la API de Gemini el día de la demo | Ollama como alternativa y video de respaldo |
| El corrector no tiene token de GitHub | Modo simulado de GitHub activado por defecto si no hay token |
| No llegar con el tiempo | Recorrido principal primero; extras (Ollama, buscar_issues) solo si sobra tiempo |

## 10. Relación con el material del curso

El laboratorio de la clase 12 (`langgraph_agent`) usa este mismo caso de soporte como ejemplo, y en su README declara límites que este proyecto resuelve:

| Límite del laboratorio | Cómo lo resuelve el TFI |
|---|---|
| Búsqueda léxica sobre Markdown | RAG vectorial con Qdrant (clases 5 a 7) |
| Email simulado, sin sistemas externos | Creación real de issues en GitHub |
| `InMemorySaver` que se pierde al reiniciar | `SqliteSaver` + memoria de clientes persistente |
| Sin evaluación sistemática | Dataset de 40 casos, métricas y trazas |

El código se escribe desde cero siguiendo las convenciones del curso (contratos Pydantic, registry de tools, formato de skills), no se copia el laboratorio.
