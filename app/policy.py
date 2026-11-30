"""Política por reglas: decide sin LLM siguiendo la skill paso a paso.

Cumple el mismo contrato que el LLM (`AgentDecision`), así el grafo, el HITL, los tests y la
evaluación funcionan sin API key. En la evaluación sirve como línea base contra la que se compara Gemini.
"""
from __future__ import annotations
from .contracts import AgentDecision, IssuePropuesto, PropuestaAccion
from .llm import LLMResult
from .rag.embeddings import normalizar

TEMAS_COMERCIALES = ['descuento', 'bonific', 'precio', 'cuanto cuesta', 'erp', 'sap', 'tango', 'integra', 'api']
FIRMA = '\n\nCualquier otra duda, escribinos.\nEquipo de Soporte'


def _obs(state: dict, tool: str) -> dict | None:
    for o in reversed(state.get('observaciones', [])):
        if o['tool'] == tool and o['resultado'].get('ok'):
            return o['resultado']['output']
    return None


def _ya_llamada(state: dict, tool: str) -> bool:
    return any(o['tool'] == tool for o in state.get('observaciones', []))


class ReglasProvider:
    name = 'reglas'

    def decide(self, system: str, user: str, state: dict) -> LLMResult:
        return LLMResult(self._decidir(state))

    def _decidir(self, state: dict) -> AgentDecision:
        t = state['ticket']
        texto = f"{t['asunto']}. {t['mensaje']}"
        if not _ya_llamada(state, 'consultar_cliente'):
            return AgentDecision(action='tool_call', tool_name='consultar_cliente',
                                 tool_args={'cliente_id': t['cliente_id']}, explanation='Conocer plan e historial')
        if not _ya_llamada(state, 'buscar_kb'):
            return AgentDecision(action='tool_call', tool_name='buscar_kb', tool_args={'consulta': texto},
                                 explanation='Buscar evidencia en la KB')
        if not _ya_llamada(state, 'clasificar_prioridad'):
            return AgentDecision(action='tool_call', tool_name='clasificar_prioridad',
                                 tool_args={'descripcion': texto}, explanation='Calcular prioridad con reglas')
        prio = _obs(state, 'clasificar_prioridad') or {'prioridad': 'media', 'falta_impacto': True}
        if prio['prioridad'] == 'alta' and not _ya_llamada(state, 'buscar_issues'):
            return AgentDecision(action='tool_call', tool_name='buscar_issues', tool_args={'consulta': t['asunto']},
                                 explanation='Evitar issues duplicados antes de escalar')
        return AgentDecision(action='finish', explanation='Evidencia suficiente para proponer',
                             propuesta=self._propuesta(t, texto, prio, state))

    def _propuesta(self, t: dict, texto: str, prio: dict, state: dict) -> PropuestaAccion:
        kb = _obs(state, 'buscar_kb') or {'suficiente': False, 'resultados': []}
        fuentes = list(dict.fromkeys(r['fuente'] for r in kb['resultados']))[:2]
        evidencia = ' '.join(r['texto'].split('. ', 1)[-1] for r in kb['resultados'][:2])
        cliente = _obs(state, 'consultar_cliente') or {}
        nota_cuenta = ''
        if cliente.get('estado_cuenta') in {'deuda', 'suspendida'}:
            nota_cuenta = f" Cuenta con estado '{cliente['estado_cuenta']}'."

        if any(tema in normalizar(texto) for tema in TEMAS_COMERCIALES):
            return PropuestaAccion(
                accion='derivar', prioridad='baja', fuentes=fuentes,
                justificacion='Consulta comercial: la política indica derivar al área comercial.' + nota_cuenta,
                respuesta_cliente=f'Hola, gracias por escribirnos. Tu consulta sobre "{t["asunto"]}" la tiene '
                                  'que responder el área comercial, así que ya se la pasamos y te van a contactar.' + FIRMA)
        if prio['prioridad'] == 'alta':
            similares = (_obs(state, 'buscar_issues') or {}).get('similares', [])
            issue = None if similares else IssuePropuesto(
                titulo=f"[{t['cliente_id']}] {t['asunto']}"[:120], prioridad='alta', etiquetas=['soporte', 'prioridad-alta'],
                cuerpo=(f"**Ticket:** {t['ticket_id']}\n**Cliente:** {cliente.get('empresa', t['cliente_id'])} "
                        f"(plan {cliente.get('plan', '?')})\n**Señales:** {', '.join(prio['senales'])}\n\n"
                        f"**Mensaje del cliente:**\n> {t['mensaje']}\n\n**Fuentes KB:** {', '.join(fuentes) or 'sin evidencia'}"))
            return PropuestaAccion(
                accion='escalar', prioridad='alta', fuentes=fuentes, issue=issue,
                issue_existente=similares[0]['url'] if similares else None,
                justificacion=f"Prioridad alta por: {', '.join(prio['senales'])}." + nota_cuenta,
                respuesta_cliente='Hola, gracias por avisarnos. Entendemos que el problema los está bloqueando. '
                                  'Ya pasamos el caso a nuestro equipo técnico con prioridad alta y te vamos a '
                                  'escribir apenas tengamos novedades.' + FIRMA)
        if kb['suficiente'] and not prio.get('falta_impacto'):
            return PropuestaAccion(
                accion='responder', prioridad=prio['prioridad'], fuentes=fuentes,
                justificacion=f"La KB cubre la consulta ({', '.join(fuentes)})." + nota_cuenta,
                respuesta_cliente=f'Hola, gracias por escribirnos. {evidencia}' + FIRMA)
        if prio['prioridad'] == 'media' or prio.get('falta_impacto'):
            return PropuestaAccion(
                accion='pedir_datos', prioridad='media', fuentes=fuentes,
                justificacion='Falta información para diagnosticar el problema.' + nota_cuenta,
                respuesta_cliente='Hola, gracias por escribirnos. Para ayudarte necesitamos un poco más de '
                                  'información:\n1. ¿Qué estabas haciendo cuando apareció el problema?\n'
                                  '2. ¿Qué mensaje de error ves, exactamente?\n3. ¿Le pasa a otros usuarios '
                                  'de tu empresa?' + FIRMA)
        return PropuestaAccion(
            accion='derivar', prioridad='baja', fuentes=[],
            justificacion='No hay evidencia suficiente en la KB: se deriva a un especialista en vez de inventar.' + nota_cuenta,
            respuesta_cliente='Hola, gracias por escribirnos. Tu consulta la tiene que revisar un especialista, '
                              'así que ya se la pasamos y te va a responder a la brevedad.' + FIRMA)
