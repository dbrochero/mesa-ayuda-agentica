"""Servicio de aplicación (C14): la única puerta al agente para la API, los scripts y los tests.

La API traduce HTTP a estas operaciones y la UI solo habla con la API. Las reglas del HITL (qué se puede
revisar, cuándo y sobre qué propuesta) viven acá y en el grafo, no en ningún cliente.
"""
from __future__ import annotations
import hashlib
import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass, field
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from .config import Settings, settings as default_settings
from .contracts import RevisionHumana, Ticket
from .graph import build_graph
from .llm import DecisionProvider, get_provider
from .memory.store import Store
from .observability import Observabilidad
from .rag.embeddings import get_embedder
from .rag.retriever import Retriever
from .skills import load_skill
from .tools.github import GitHubIssues
from .tools.soporte import Deps, build_registry


class RunNoEncontrado(KeyError):
    """No existe una ejecución con ese run_id (HTTP 404)."""


class ConflictoRevision(ValueError):
    """La revisión no corresponde al estado actual de la ejecución (HTTP 409)."""


def huella_propuesta(propuesta: dict | None) -> str | None:
    """Hash estable de la propuesta: prueba que la persona aprobó exactamente lo que vio."""
    if propuesta is None:
        return None
    return hashlib.sha256(json.dumps(propuesta, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


@dataclass
class MesaAyuda:
    settings: Settings
    store: Store
    retriever: Retriever
    github: GitHubIssues
    provider: DecisionProvider
    persistente: bool = True
    obs: Observabilidad = field(default_factory=Observabilidad)

    def __post_init__(self):
        self.skill = load_skill('politica-soporte')
        self.registry = build_registry(Deps(self.store, self.retriever, self.github))
        if self.persistente:
            self.settings.checkpoints_path.parent.mkdir(parents=True, exist_ok=True)
            checkpointer = SqliteSaver(sqlite3.connect(self.settings.checkpoints_path, check_same_thread=False))
        else:
            checkpointer = InMemorySaver()
        self.graph = build_graph(self, checkpointer)
        # SQLite, Qdrant local y el grafo se usan desde un solo proceso: serializamos las operaciones.
        self._lock = threading.RLock()

    @classmethod
    def crear(cls, settings: Settings = default_settings, provider: DecisionProvider | None = None,
              reindexar: bool = False) -> 'MesaAyuda':
        store = Store(settings.db_path)
        store.seed(settings.data_dir)
        retriever = Retriever.local(get_embedder(settings), settings.qdrant_path, settings.min_score_kb)
        if reindexar or not retriever.client.collection_exists('kb_soporte'):
            retriever.indexar(settings.data_dir / 'kb')
        github = GitHubIssues(settings.github_token, settings.github_repo, settings.db_path.parent / 'issues_mock.json')
        return cls(settings, store, retriever, github, provider or get_provider(settings),
                   obs=Observabilidad.desde_settings(settings))

    def _config(self, run_id: str) -> dict:
        return {'configurable': {'thread_id': run_id}}

    def procesar(self, ticket_id: str) -> dict:
        """Corre el agente hasta la revisión humana y devuelve la propuesta pendiente."""
        if self.store.get_ticket(ticket_id) is None:
            raise KeyError(f'No existe el ticket {ticket_id}')
        run_id = f'{ticket_id}-{uuid.uuid4().hex[:8]}'
        with self._lock:
            try:
                self.graph.invoke({'run_id': run_id, 'ticket_id': ticket_id}, self._config(run_id))
            finally:
                self.obs.flush()
            return self.estado(run_id)

    def revisar(self, run_id: str, revision: RevisionHumana | dict, propuesta_hash: str | None = None) -> dict:
        """Aplica aprobar, editar o rechazar y reanuda el mismo run desde el interrupt.

        Si se pasa propuesta_hash y no coincide con la propuesta pendiente, la revisión es de otra
        versión y se rechaza con ConflictoRevision.
        """
        rev = RevisionHumana.model_validate(revision)
        with self._lock:
            actual = self.estado(run_id)
            if not actual['pendiente_revision']:
                raise ConflictoRevision(f'La ejecución {run_id} no está esperando revisión')
            if propuesta_hash and propuesta_hash != actual['propuesta_hash']:
                raise ConflictoRevision('La revisión corresponde a otra versión de la propuesta')
            try:
                self.graph.invoke(Command(resume=rev.model_dump()), self._config(run_id))
            finally:
                self.obs.flush()
            return self.estado(run_id)

    def estado(self, run_id: str) -> dict:
        with self._lock:
            snap = self.graph.get_state(self._config(run_id))
        if not snap.values:
            raise RunNoEncontrado(f'No existe la ejecución {run_id}')
        v = snap.values
        pendiente = 'revision' in snap.next
        if pendiente:
            status = 'esperando_revision'
        elif v.get('resultado'):
            status = 'rechazado' if v['resultado']['estado'] == 'rechazado' else 'completado'
        else:
            status = 'en_curso'
        return {'run_id': run_id, 'ticket_id': v.get('ticket_id'), 'status': status, 'pendiente_revision': pendiente,
                'ticket': v.get('ticket'), 'propuesta': v.get('propuesta'),
                'propuesta_hash': huella_propuesta(v.get('propuesta')), 'observaciones': v.get('observaciones', []),
                'uso': v.get('uso'), 'fallback': v.get('fallback'), 'revision': v.get('revision'),
                'resultado': v.get('resultado'), 'actualizado_en': snap.created_at}

    # --- consultas para la API y la UI ---
    def eventos(self, run_id: str) -> list[dict]:
        """Historial de hechos de la ejecución, leído de su traza JSONL."""
        path = self.settings.traces_dir / f'{run_id}.jsonl'
        if not path.exists():
            self.estado(run_id)  # 404 si el run no existe
            return []
        return [json.loads(l) for l in path.read_text(encoding='utf-8').splitlines() if l.strip()]

    def listar_runs(self, limite: int = 20, ticket_id: str | None = None) -> list[dict]:
        """Ejecuciones recientes, de la más nueva a la más vieja (una traza por run)."""
        trazas = sorted(self.settings.traces_dir.glob('*.jsonl'), key=lambda p: p.stat().st_mtime, reverse=True)
        runs = []
        for path in trazas:
            run_id = path.stem
            if ticket_id and not run_id.startswith(f'{ticket_id}-'):
                continue
            try:
                st = self.estado(run_id)
            except RunNoEncontrado:
                continue
            p = st['propuesta'] or {}
            runs.append({'run_id': run_id, 'ticket_id': st['ticket_id'], 'status': st['status'],
                         'accion': p.get('accion'), 'prioridad': p.get('prioridad'),
                         'actualizado_en': st['actualizado_en']})
            if len(runs) >= limite:
                break
        return runs

    def nuevo_ticket(self, cliente_id: str, remitente: str, asunto: str, mensaje: str) -> dict:
        if self.store.get_cliente(cliente_id) is None:
            raise KeyError(f'No existe el cliente {cliente_id}')
        with self._lock:
            ultimo = max((int(t['ticket_id'][4:]) for t in self.store.list_tickets()), default=1000)
            ticket = Ticket(ticket_id=f'TCK-{ultimo + 1:04d}', cliente_id=cliente_id, remitente=remitente,
                            asunto=asunto, mensaje=mensaje).model_dump()
            self.store.add_ticket(ticket)
        return self.store.get_ticket(ticket['ticket_id'])

    def configuracion(self) -> dict:
        return {'proveedor': self.provider.name, 'github': self.github.info(), 'langfuse': self.obs.activa,
                'embeddings': self.settings.embeddings_provider, 'max_pasos': self.settings.max_steps}

    def preparado(self) -> dict:
        """Chequeos de /health/ready: datos cargados, índice de la KB y acceso a GitHub."""
        checks = {'tickets': len(self.store.list_tickets()) > 0,
                  'kb_indexada': self.retriever.client.collection_exists('kb_soporte'),
                  'github': self.github.verificar()['ok']}
        return {'ok': all(checks.values()), 'checks': checks}
