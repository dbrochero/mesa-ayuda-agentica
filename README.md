# Mesa de Ayuda Agéntica

Trabajo Final Integrador · Certificación Profesional en AI Agent Developer · ITBA.

Agente de soporte de primer nivel para un portal de facturación electrónica. Ante cada ticket decide si
responder con la base de conocimiento, pedir datos, escalar un incidente a GitHub Issues o derivar a una
persona. Ninguna acción se ejecuta sin la aprobación de un humano.

> Estado: **semana 1 de 3**. El recorrido principal funciona en consola con Gemini o con el modo `reglas`.
> Faltan la API, la interfaz, Docker y la evaluación completa (40 tickets).
> La propuesta completa está en [`docs/propuesta.md`](docs/propuesta.md).

## Ejecutar

Requiere Python 3.11 o superior.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env               # funciona sin completar nada (modo reglas y GitHub simulado)

python -m scripts.demo_consola TCK-1001   # recorrido completo: ticket → agente → aprobación → issue
python -m pytest -q
```

### Con Gemini

Completar `GEMINI_API_KEY` y `LLM_PROVIDER=gemini` en `.env` (o exportarlas en el entorno). Sin clave, el
proyecto usa la política por reglas: los tests y la demo corren sin credenciales.

```bash
python -m evals.comparar_proveedores reglas gemini   # compara ambos sobre los 10 tickets de demo
```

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

## Estructura

| Carpeta | Contenido |
|---|---|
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
| `tests/` | Tests de tools, RAG, contratos, loop del agente y recorrido completo |
