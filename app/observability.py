"""Observabilidad con Langfuse (opcional).

Si están LANGFUSE_PUBLIC_KEY y LANGFUSE_SECRET_KEY, cada ejecución queda como una traza en Langfuse:

    ticket TCK-1001            (traza, id derivado del run_id)
    ├── agente                 (agent)  entrada: ticket · salida: propuesta
    │   ├── decision           (generation) prompt, JSON del modelo, tokens, latencia
    │   ├── consultar_cliente  (tool)  args y resultado
    │   ├── politica           (guardrail) propuesta rechazada y motivos
    │   └── ...
    ├── revision_humana        (span) + score `revision_humana` (aprobar 1 · editar 0.5 · rechazar 0)
    └── ejecutar               (span) resultado, issue creado

La revisión humana llega en otra invocación del grafo (después del interrupt), por eso el id de la
traza se deriva del run_id: todas las partes de una ejecución caen en la misma traza.

Sin claves todo es no-op: el proyecto corre igual, y las trazas JSONL de `tracing.py` siguen siendo
la fuente de la evaluación. Langfuse suma la vista navegable, tokens y latencias por paso.
"""
from __future__ import annotations
import logging
from contextlib import contextmanager, nullcontext
from typing import Any, Iterator

log = logging.getLogger(__name__)

PUNTAJE_REVISION = {'aprobar': 1.0, 'editar': 0.5, 'rechazar': 0.0}


class _Nada:
    """Observación no-op con la misma interfaz mínima que una de Langfuse."""
    def update(self, **_: Any) -> '_Nada':
        return self


class Observabilidad:
    def __init__(self, client=None):
        self.client = client

    @classmethod
    def desde_settings(cls, settings) -> 'Observabilidad':
        if not (settings.langfuse_public_key and settings.langfuse_secret_key):
            return cls()
        try:
            from langfuse import Langfuse
        except ImportError:
            log.warning('Hay claves de Langfuse pero el paquete langfuse no está instalado')
            return cls()
        return cls(Langfuse(public_key=settings.langfuse_public_key, secret_key=settings.langfuse_secret_key,
                            base_url=settings.langfuse_host, environment=settings.langfuse_environment))

    @property
    def activa(self) -> bool:
        return self.client is not None

    def trace_id(self, run_id: str) -> str | None:
        return self.client.create_trace_id(seed=run_id) if self.client else None

    @contextmanager
    def observar(self, nombre: str, run_id: str | None = None, tipo: str = 'span', **kwargs) -> Iterator[Any]:
        """Abre una observación. Con run_id se cuelga de la traza de esa ejecución; si no, de la actual."""
        if not self.client:
            yield _Nada()
            return
        extra = {'trace_context': {'trace_id': self.trace_id(run_id)}} if run_id else {}
        with self.client.start_as_current_observation(name=nombre, as_type=tipo, **extra, **kwargs) as obs:
            yield obs

    def atributos_traza(self, run_id: str, ticket: dict, proveedor: str):
        """Nombre, sesión (cliente) y tags de la traza, propagados a todas las observaciones hijas."""
        if not self.client:
            return nullcontext()
        from langfuse import propagate_attributes
        return propagate_attributes(trace_name=f"ticket {ticket['ticket_id']}", session_id=ticket['cliente_id'],
                                    tags=[proveedor], metadata={'run_id': run_id, 'ticket_id': ticket['ticket_id']})

    def puntuar_revision(self, run_id: str, decision: str, comentario: str = '') -> None:
        if self.client:
            self.client.create_score(name='revision_humana', value=PUNTAJE_REVISION[decision],
                                     trace_id=self.trace_id(run_id), comment=comentario or decision)

    def flush(self) -> None:
        if self.client:
            self.client.flush()


NULA = Observabilidad()
