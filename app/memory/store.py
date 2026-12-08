"""Memoria persistente en SQLite: clientes, tickets e historial de interacciones (C10-C11).

El estado de cada ejecución del grafo vive aparte, en los checkpoints de LangGraph.
Esta base guarda lo que tiene que sobrevivir entre tickets: quién es el cliente y qué pasó antes.
"""
from __future__ import annotations
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS clientes (
    cliente_id TEXT PRIMARY KEY, empresa TEXT, email_dominio TEXT, plan TEXT,
    estado_cuenta TEXT, usuarios INTEGER, comprobantes_mes INTEGER);
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT PRIMARY KEY, cliente_id TEXT REFERENCES clientes(cliente_id),
    remitente TEXT, asunto TEXT, mensaje TEXT,
    estado TEXT DEFAULT 'abierto', creado_en TEXT);
CREATE TABLE IF NOT EXISTS interacciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id TEXT, cliente_id TEXT,
    accion TEXT, prioridad TEXT, decision_humana TEXT, respuesta TEXT,
    issue_url TEXT, detalle_json TEXT, creado_en TEXT);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def seed(self, data_dir: Path) -> None:
        """Carga clientes y tickets de demo. Es idempotente."""
        clientes = json.loads((data_dir / 'clientes.json').read_text(encoding='utf-8'))
        tickets = json.loads((data_dir / 'tickets_demo.json').read_text(encoding='utf-8'))
        with self._conn() as conn:
            conn.executemany(
                'INSERT OR IGNORE INTO clientes VALUES (:cliente_id,:empresa,:email_dominio,:plan,'
                ':estado_cuenta,:usuarios,:comprobantes_mes)', clientes)
            conn.executemany(
                "INSERT OR IGNORE INTO tickets (ticket_id,cliente_id,remitente,asunto,mensaje,creado_en) "
                "VALUES (:ticket_id,:cliente_id,:remitente,:asunto,:mensaje,'" + _now() + "')", tickets)

    def get_cliente(self, cliente_id: str) -> dict | None:
        with self._conn() as conn:
            row = conn.execute('SELECT * FROM clientes WHERE cliente_id=?', (cliente_id,)).fetchone()
        return dict(row) if row else None

    def list_clientes(self) -> list[dict]:
        with self._conn() as conn:
            return [dict(r) for r in conn.execute('SELECT * FROM clientes ORDER BY cliente_id')]

    def get_ticket(self, ticket_id: str) -> dict | None:
        with self._conn() as conn:
            row = conn.execute('SELECT * FROM tickets WHERE ticket_id=?', (ticket_id,)).fetchone()
        return dict(row) if row else None

    def list_tickets(self, estado: str | None = None) -> list[dict]:
        query, params = 'SELECT * FROM tickets', ()
        if estado:
            query, params = query + ' WHERE estado=?', (estado,)
        with self._conn() as conn:
            return [dict(r) for r in conn.execute(query + ' ORDER BY ticket_id', params)]

    def add_ticket(self, ticket: dict) -> None:
        with self._conn() as conn:
            conn.execute('INSERT INTO tickets (ticket_id,cliente_id,remitente,asunto,mensaje,creado_en) '
                         'VALUES (?,?,?,?,?,?)', (ticket['ticket_id'], ticket['cliente_id'], ticket['remitente'],
                                                  ticket['asunto'], ticket['mensaje'], _now()))

    def historial(self, cliente_id: str, limite: int = 5) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                'SELECT ticket_id, accion, prioridad, decision_humana, issue_url, creado_en '
                'FROM interacciones WHERE cliente_id=? ORDER BY id DESC LIMIT ?', (cliente_id, limite))
            return [dict(r) for r in rows]

    def registrar_interaccion(self, *, ticket_id: str, cliente_id: str, accion: str, prioridad: str,
                              decision_humana: str, respuesta: str | None, issue_url: str | None,
                              detalle: dict) -> None:
        nuevo_estado = {'rechazar': 'abierto', 'pedir_datos': 'esperando_cliente',
                        'escalar': 'escalado', 'derivar': 'derivado'}
        estado = nuevo_estado.get(decision_humana) or nuevo_estado.get(accion, 'resuelto')
        with self._conn() as conn:
            conn.execute(
                'INSERT INTO interacciones (ticket_id,cliente_id,accion,prioridad,decision_humana,respuesta,'
                'issue_url,detalle_json,creado_en) VALUES (?,?,?,?,?,?,?,?,?)',
                (ticket_id, cliente_id, accion, prioridad, decision_humana, respuesta, issue_url,
                 json.dumps(detalle, ensure_ascii=False), _now()))
            conn.execute('UPDATE tickets SET estado=? WHERE ticket_id=?', (estado, ticket_id))
