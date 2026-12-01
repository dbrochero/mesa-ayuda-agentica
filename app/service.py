"""Fachada que usan la API, la UI, los scripts y los tests."""
from __future__ import annotations
import sqlite3
import uuid
from dataclasses import dataclass, field
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from .config import Settings, settings as default_settings
from .contracts import RevisionHumana
from .graph import build_graph
from .llm import DecisionProvider, get_provider
from .memory.store import Store
from .observability import Observabilidad
from .rag.embeddings import get_embedder
from .rag.retriever import Retriever
from .skills import load_skill
from .tools.github import GitHubIssues
from .tools.soporte import Deps, build_registry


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
        run_id = f'{ticket_id}-{uuid.uuid4().hex[:8]}'
        try:
            self.graph.invoke({'run_id': run_id, 'ticket_id': ticket_id}, self._config(run_id))
        finally:
            self.obs.flush()
        return self.estado(run_id)

    def revisar(self, run_id: str, revision: RevisionHumana | dict) -> dict:
        rev = RevisionHumana.model_validate(revision)
        if not self.estado(run_id)['pendiente_revision']:
            raise ValueError(f'La ejecución {run_id} no está esperando revisión')
        try:
            self.graph.invoke(Command(resume=rev.model_dump()), self._config(run_id))
        finally:
            self.obs.flush()
        return self.estado(run_id)

    def estado(self, run_id: str) -> dict:
        snap = self.graph.get_state(self._config(run_id))
        if not snap.values:
            raise KeyError(f'No existe la ejecución {run_id}')
        v = snap.values
        return {'run_id': run_id, 'ticket_id': v.get('ticket_id'), 'pendiente_revision': 'revision' in snap.next,
                'propuesta': v.get('propuesta'), 'observaciones': v.get('observaciones', []),
                'uso': v.get('uso'), 'fallback': v.get('fallback'), 'resultado': v.get('resultado')}
