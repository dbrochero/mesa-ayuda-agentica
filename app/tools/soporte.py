"""Tools del dominio. Las de lectura las usa el agente; las de escritura solo corren tras el HITL."""
from __future__ import annotations
from dataclasses import dataclass
from ..contracts import BuscarIssuesArgs, BuscarKbArgs, ClasificarPrioridadArgs, ConsultarClienteArgs
from ..memory.store import Store
from ..rag.embeddings import normalizar
from ..rag.retriever import Retriever
from .github import GitHubIssues
from .registry import ToolRegistry, ToolSpec

# Señales de resources/prioridades.md. FUERTES alcanzan solas; ALCANCE necesita además un síntoma de error.
SENALES_FUERTES = ['bloquea', 'servicio no disponible', 'caido', 'error 500', 'no carga']
SENALES_ALCANCE = ['ningun', 'nadie', 'todos', 'todas', 'varios', 'urgente', 'cierre']
SENALES_ERROR = ['error', 'falla', 'no funciona', 'no puedo', 'no podemos', 'rechaz', 'girando', 'no anda', 'no me deja']


def clasificar_prioridad(descripcion: str, usuarios_afectados: int | None = None) -> dict:
    """Reglas explícitas de resources/prioridades.md. El LLM no inventa la prioridad."""
    texto = normalizar(descripcion)
    fuertes = [s for s in SENALES_FUERTES if s in texto]
    alcance = [s for s in SENALES_ALCANCE if s in texto]
    error = [s for s in SENALES_ERROR if s in texto]
    if usuarios_afectados and usuarios_afectados > 1:
        alcance.append(f'{usuarios_afectados} usuarios afectados')
    if fuertes or (alcance and error):
        return {'prioridad': 'alta', 'senales': fuertes + alcance + error, 'falta_impacto': False}
    if error:
        return {'prioridad': 'media', 'senales': error, 'falta_impacto': not alcance}
    return {'prioridad': 'baja', 'senales': alcance, 'falta_impacto': False}


@dataclass
class Deps:
    store: Store
    retriever: Retriever
    github: GitHubIssues


def build_registry(deps: Deps) -> ToolRegistry:
    def consultar_cliente(args: ConsultarClienteArgs) -> dict:
        cliente = deps.store.get_cliente(args.cliente_id)
        if cliente is None:
            return {'encontrado': False, 'cliente_id': args.cliente_id}
        return {'encontrado': True, **cliente, 'historial': deps.store.historial(args.cliente_id)}

    reg = ToolRegistry()
    reg.register(ToolSpec('buscar_kb', 'Busca evidencia en la base de conocimiento. Devuelve fragmentos con '
                          'fuente y score, y si la evidencia es suficiente para responder.', BuscarKbArgs,
                          lambda a: deps.retriever.buscar(a.consulta, a.limite)))
    reg.register(ToolSpec('consultar_cliente', 'Devuelve plan, estado de cuenta, usuarios e historial '
                          'de tickets anteriores del cliente.', ConsultarClienteArgs, consultar_cliente))
    reg.register(ToolSpec('clasificar_prioridad', 'Calcula la prioridad del incidente (alta/media/baja) con las '
                          'reglas de la política de soporte.', ClasificarPrioridadArgs,
                          lambda a: clasificar_prioridad(a.descripcion, a.usuarios_afectados)))
    reg.register(ToolSpec('buscar_issues', 'Busca issues abiertos parecidos en GitHub para no duplicar.',
                          BuscarIssuesArgs, lambda a: {'similares': deps.github.buscar_abiertos(a.consulta)}))
    return reg
