"""Loop del agente (C9-C10): decidir → ejecutar tool → observar, hasta proponer una acción."""
from __future__ import annotations
import json
from .contracts import AgentDecision, PropuestaAccion
from .llm import DecisionProvider
from .skills import Skill
from .tools.registry import ToolRegistry
from .tracing import Tracer

ROL = """Sos el agente de primer nivel de la mesa de ayuda de un portal de facturación electrónica para pymes.
Tu trabajo es analizar un ticket, investigar con las tools permitidas y proponer UNA acción final.
La propuesta la revisa una persona antes de que se ejecute: no digas que ya enviaste, escalaste o resolviste nada."""

FORMATO = """Respondé SIEMPRE con un único objeto JSON con este esquema (AgentDecision):
{schema}
- Para usar una tool: {{"action": "tool_call", "tool_name": "...", "tool_args": {{...}}, "explanation": "..."}}
- Para terminar: {{"action": "finish", "explanation": "...", "propuesta": {{...PropuestaAccion...}}}}
Usá solo las tools listadas. No repitas una tool con los mismos argumentos."""


def build_system_prompt(skill: Skill, registry: ToolRegistry) -> str:
    tools = json.dumps(registry.describe(skill.allowed_tools), ensure_ascii=False)
    return '\n\n'.join([ROL, skill.context(), f'TOOLS DISPONIBLES:\n{tools}',
                        FORMATO.format(schema=json.dumps(AgentDecision.model_json_schema(), ensure_ascii=False))])


def build_user_prompt(ticket: dict, observaciones: list[dict], pasos_restantes: int) -> str:
    partes = [f"TICKET {ticket['ticket_id']} (cliente {ticket['cliente_id']}, de {ticket['remitente']})\n"
              f"Asunto: {ticket['asunto']}\nMensaje: {ticket['mensaje']}"]
    if observaciones:
        partes.append('OBSERVACIONES HASTA AHORA:\n' + '\n'.join(
            json.dumps({'tool': o['tool'], 'args': o['args'], 'resultado': o['resultado']}, ensure_ascii=False)
            for o in observaciones))
    partes.append(f'Pasos de tool restantes: {pasos_restantes}. '
                  + ('Ya no quedan pasos: terminá con una propuesta.' if pasos_restantes == 0 else ''))
    return '\n\n'.join(partes)


def propuesta_de_respaldo(motivo: str) -> PropuestaAccion:
    """Si el modelo falla o se queda sin pasos, el sistema no inventa: deriva a una persona."""
    return PropuestaAccion(accion='derivar', prioridad='media', fuentes=[],
                           justificacion=f'Derivación automática: {motivo}'[:800],
                           respuesta_cliente='Hola, gracias por escribirnos. Tu consulta la va a revisar una '
                                             'persona del equipo y te responde a la brevedad.\n\nEquipo de Soporte')


def run_agent(ticket: dict, provider: DecisionProvider, registry: ToolRegistry, skill: Skill,
              max_steps: int, tracer: Tracer) -> dict:
    system = build_system_prompt(skill, registry)
    observaciones: list[dict] = []
    uso = {'input_tokens': 0, 'output_tokens': 0, 'llm_calls': 0, 'llm_latency_ms': 0}
    tracer.emit('agent_started', ticket_id=ticket['ticket_id'], provider=provider.name)

    # Un paso de tool por iteración; +1 para la decisión final.
    for paso in range(max_steps + 1):
        restantes = max_steps - len(observaciones)
        state = {'ticket': ticket, 'observaciones': observaciones}
        try:
            res = provider.decide(system, build_user_prompt(ticket, observaciones, restantes), state)
        except Exception as exc:  # incluye LLMOutputError y fallas de red
            tracer.emit('llm_error', paso=paso, error=str(exc)[:500])
            return _fin(propuesta_de_respaldo(f'error del modelo ({type(exc).__name__})'), observaciones, uso,
                        tracer, fallback=True)
        uso['input_tokens'] += res.input_tokens
        uso['output_tokens'] += res.output_tokens
        uso['llm_calls'] += 1
        uso['llm_latency_ms'] += res.latency_ms
        d = res.decision
        tracer.emit('agent_decision', paso=paso, action=d.action, tool=d.tool_name, args=d.tool_args,
                    explanation=d.explanation, intentos=res.intentos)

        if d.action == 'finish':
            return _fin(d.propuesta, observaciones, uso, tracer)
        if restantes <= 0:
            tracer.emit('max_steps_reached', pasos=len(observaciones))
            return _fin(propuesta_de_respaldo('se alcanzó el máximo de pasos'), observaciones, uso, tracer,
                        fallback=True)
        if any(o['tool'] == d.tool_name and o['args'] == d.tool_args for o in observaciones):
            resultado = {'ok': False, 'error': 'Llamada repetida con los mismos argumentos: usá lo ya observado'}
        else:
            resultado = registry.execute(d.tool_name, d.tool_args, skill.allowed_tools)
        tracer.emit('tool_result', paso=paso, tool=d.tool_name, ok=resultado['ok'],
                    error=resultado.get('error'), latency_ms=resultado.get('latency_ms'))
        observaciones.append({'tool': d.tool_name, 'args': d.tool_args, 'resultado': resultado})

    return _fin(propuesta_de_respaldo('se alcanzó el máximo de pasos'), observaciones, uso, tracer, fallback=True)


def _fin(propuesta: PropuestaAccion, observaciones: list[dict], uso: dict, tracer: Tracer,
         fallback: bool = False) -> dict:
    tracer.emit('agent_finished', accion=propuesta.accion, prioridad=propuesta.prioridad, fallback=fallback,
                tools=[o['tool'] for o in observaciones], **uso)
    return {'propuesta': propuesta.model_dump(), 'observaciones': observaciones, 'uso': uso, 'fallback': fallback}
