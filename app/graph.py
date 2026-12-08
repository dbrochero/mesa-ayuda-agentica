"""Grafo LangGraph (C11): contexto → agente → revisión humana (interrupt) → ejecución.

Los checkpoints se guardan en SQLite, así una revisión pendiente sobrevive a un reinicio de la app.
"""
from __future__ import annotations
from typing import Any, TypedDict
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from .agent import run_agent
from .contracts import IssuePropuesto, PropuestaAccion, RevisionHumana, Ticket
from .tools.github import GitHubError
from .tracing import Tracer


class EstadoTicket(TypedDict, total=False):
    run_id: str
    ticket_id: str
    ticket: dict
    propuesta: dict
    observaciones: list[dict]
    uso: dict
    fallback: bool
    revision: dict
    resultado: dict


def build_graph(svc, checkpointer):
    tracer = lambda state: Tracer(svc.settings.traces_dir, state['run_id'])

    def cargar_contexto(state: EstadoTicket) -> dict:
        ticket = svc.store.get_ticket(state['ticket_id'])
        if ticket is None:
            raise ValueError(f"Ticket inexistente: {state['ticket_id']}")
        ticket = Ticket.model_validate(ticket).model_dump()
        tracer(state).emit('node', nodo='cargar_contexto', ticket_id=ticket['ticket_id'])
        return {'ticket': ticket}

    def agente(state: EstadoTicket) -> dict:
        out = run_agent(state['ticket'], svc.provider, svc.registry, svc.skill, svc.settings.max_steps, tracer(state),
                        svc.obs)
        return out

    def revision(state: EstadoTicket) -> dict:
        # Nota C11: al reanudar, este nodo se vuelve a ejecutar desde el principio.
        # Por eso no tiene efectos secundarios antes de interrupt().
        respuesta: Any = interrupt({'tipo': 'revision_humana', 'ticket_id': state['ticket_id'],
                                    'propuesta': state['propuesta'], 'opciones': ['aprobar', 'editar', 'rechazar']})
        decision = RevisionHumana.model_validate(respuesta)
        tracer(state).emit('human_review', decision=decision.decision, revisor=decision.revisor)
        with svc.obs.observar('revision_humana', state['run_id'], input=state['propuesta'],
                              output=decision.model_dump(exclude_none=True)):
            svc.obs.puntuar_revision(state['run_id'], decision.decision, decision.comentario)
        return {'revision': decision.model_dump()}

    def ejecutar(state: EstadoTicket) -> dict:
        t = tracer(state)
        propuesta = PropuestaAccion.model_validate(state['propuesta'])
        rev = RevisionHumana.model_validate(state['revision'])
        ticket = state['ticket']
        if rev.decision == 'rechazar':
            resultado = {'estado': 'rechazado', 'respuesta_enviada': None, 'issue': None}
        else:
            respuesta = rev.respuesta_editada or propuesta.respuesta_cliente
            issue_info = None
            if propuesta.accion == 'escalar':
                issue: IssuePropuesto | None = rev.issue_editado or propuesta.issue
                if issue is not None:
                    try:
                        # `soporte` es la etiqueta que usa buscar_issues para encontrarlo después.
                        etiquetas = list(dict.fromkeys([*issue.etiquetas, 'soporte', f'prioridad-{issue.prioridad}']))
                        issue_info = svc.github.crear(issue.titulo, issue.cuerpo, etiquetas)
                        t.emit('external_call', sistema='github', ok=True, operacion='crear', **issue_info)
                    except GitHubError as exc:
                        t.emit('external_call', sistema='github', ok=False, operacion='crear', error=str(exc))
                        issue_info = {'error': str(exc)}
                elif propuesta.issue_existente:
                    # Otro cliente con el mismo incidente: se suma como comentario en el issue abierto.
                    texto = (f"Nuevo reporte del mismo incidente: {ticket['ticket_id']} ({ticket['cliente_id']}).\n\n"
                             f"> {ticket['asunto']}\n\nPrioridad estimada: {propuesta.prioridad}.")
                    try:
                        comentario = svc.github.comentar(propuesta.issue_existente, texto)
                        t.emit('external_call', sistema='github', ok=True, operacion='comentar', **comentario)
                        issue_info = {'url': propuesta.issue_existente, 'existente': True,
                                      'comentario': comentario['url'], 'simulado': comentario['simulado']}
                    except GitHubError as exc:
                        t.emit('external_call', sistema='github', ok=False, operacion='comentar', error=str(exc))
                        issue_info = {'url': propuesta.issue_existente, 'existente': True, 'error': str(exc)}
            resultado = {'estado': 'ejecutado', 'respuesta_enviada': respuesta, 'issue': issue_info}
        svc.store.registrar_interaccion(
            ticket_id=ticket['ticket_id'], cliente_id=ticket['cliente_id'], accion=propuesta.accion,
            prioridad=propuesta.prioridad, decision_humana=rev.decision, respuesta=resultado['respuesta_enviada'],
            issue_url=(resultado['issue'] or {}).get('url'),
            detalle={'run_id': state['run_id'], 'justificacion': propuesta.justificacion, 'comentario': rev.comentario})
        t.emit('run_finished', **resultado)
        with svc.obs.observar('ejecutar', state['run_id'], input={'accion': propuesta.accion}, output=resultado):
            pass
        return {'resultado': resultado}

    g = StateGraph(EstadoTicket)
    for nombre, fn in [('cargar_contexto', cargar_contexto), ('agente', agente),
                       ('revision', revision), ('ejecutar', ejecutar)]:
        g.add_node(nombre, fn)
    g.add_edge(START, 'cargar_contexto')
    g.add_edge('cargar_contexto', 'agente')
    g.add_edge('agente', 'revision')
    g.add_edge('revision', 'ejecutar')
    g.add_edge('ejecutar', END)
    return g.compile(checkpointer=checkpointer)
