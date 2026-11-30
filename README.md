# Mesa de Ayuda Agéntica

Trabajo Final Integrador · Certificación Profesional en AI Agent Developer · ITBA.

Agente de soporte de primer nivel para un portal de facturación electrónica. Ante cada ticket decide si
responder con la base de conocimiento, pedir datos, escalar un incidente a GitHub Issues o derivar a una
persona. Ninguna acción se ejecuta sin la aprobación de un humano.

> Estado: **semana 1 de 3**. El recorrido principal funciona en consola con el modo `reglas`.
> Faltan la conexión con Gemini, la API, la interfaz, Docker y la evaluación.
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

## Estructura

| Carpeta | Contenido |
|---|---|
| `app/graph.py` | Grafo LangGraph: contexto → agente → revisión humana (`interrupt`) → ejecución |
| `app/agent.py` | Loop decidir → tool → observar, con límite de pasos y derivación si el modelo falla |
| `app/llm.py`, `app/policy.py` | Proveedores de decisión: Gemini, Ollama y política por reglas |
| `app/contracts.py` | Contratos Pydantic de decisiones, propuestas, revisión y argumentos de tools |
| `app/tools/` | Registry con allowlist y validación, tools de soporte y cliente de GitHub Issues |
| `app/rag/` | Chunking, embeddings, índice Qdrant local y retriever con umbral de suficiencia |
| `app/memory/` | Memoria persistente en SQLite: clientes, tickets e historial |
| `skills/politica-soporte/` | Skill: procedimiento, prioridades, tono, plantillas y ejemplos |
| `data/` | Base de conocimiento, clientes y tickets ficticios |
| `tests/` | Tests de tools, RAG, contratos, loop del agente y recorrido completo |
