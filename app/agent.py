"""Loop del agente (C9-C10): decidir → ejecutar tool → observar, hasta proponer una acción."""
from __future__ import annotations
import json
import re
from .contracts import AgentDecision, PropuestaAccion
from .llm import DecisionProvider
from .observability import NULA, Observabilidad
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

# Propuestas que la política puede devolver al modelo antes de derivar a una persona.
MAX_RECHAZOS = 3


# Solo frases que afirman cuántos usuarios están AFECTADOS ("afecta a 4 usuarios", "4 usuarios afectados").
# Cifras de la KB como "el plan Pyme permite 5 usuarios" no se controlan.
AFECTADOS = re.compile(r'afecta\w*\s+(?:a\s+)?(?:(?:los|sus)\s+)?(\d+)\s+usuari|(?<!\d)(\d+)\s+usuari\w*\s+afectad',
                       re.IGNORECASE)


def _numero_en_ticket(n, ticket: dict) -> bool:
    texto = f"{ticket.get('asunto', '')} {ticket.get('mensaje', '')}"
    return re.search(rf'(?<!\d){re.escape(str(n))}(?!\d)', texto) is not None


def validar_usuarios_afectados(args: dict, ticket: dict) -> tuple[dict, object]:
    """El LLM puede pasar usuarios_afectados a clasificar_prioridad. Solo se acepta si ese número
    aparece en el texto del ticket; si no (por ejemplo, copiado del campo `usuarios` del cliente), se descarta."""
    n = (args or {}).get('usuarios_afectados')
    if n is None:
        return args, None
    if _numero_en_ticket(n, ticket):
        return args, None
    return {k: v for k, v in args.items() if k != 'usuarios_afectados'}, n


def build_system_prompt(skill: Skill, registry: ToolRegistry) -> str:
    tools = json.dumps(registry.describe(skill.allowed_tools), ensure_ascii=False)
    return '\n\n'.join([ROL, skill.context(), f'TOOLS DISPONIBLES:\n{tools}',
                        FORMATO.format(schema=json.dumps(AgentDecision.model_json_schema(), ensure_ascii=False))])


def build_user_prompt(ticket: dict, observaciones: list[dict], pasos_restantes: int,
                      avisos: list[str] | None = None) -> str:
    partes = [f"TICKET {ticket['ticket_id']} (cliente {ticket['cliente_id']}, de {ticket['remitente']})\n"
              f"Asunto: {ticket['asunto']}\nMensaje: {ticket['mensaje']}"]
    if observaciones:
        partes.append('OBSERVACIONES HASTA AHORA:\n' + '\n'.join(
            json.dumps({'tool': o['tool'], 'args': o['args'], 'resultado': o['resultado']}, ensure_ascii=False)
            for o in observaciones))
    if avisos:
        partes.append('TU PROPUESTA ANTERIOR NO CUMPLIÓ LA POLÍTICA. Corregí esto antes de terminar:\n'
                      + '\n'.join(f'- {a}' for a in avisos))
    partes.append(f'Pasos de tool restantes: {pasos_restantes}. '
                  + ('Ya no quedan pasos: terminá con una propuesta.' if pasos_restantes == 0 else ''))
    return '\n\n'.join(partes)


def _llamadas_ok(observaciones: list[dict], tool: str) -> list[dict]:
    return [o['resultado']['output'] for o in observaciones if o['tool'] == tool and o['resultado'].get('ok')]


def pasos_obligatorios(accion: str) -> list[str]:
    """Pasos de la skill (instructions.md, pasos 2 a 5) que toda propuesta de esa acción tiene que haber hecho.

    Conocer al cliente y buscar en la KB son obligatorios siempre: también para derivar, porque "no hay
    información en la KB" solo se puede afirmar después de buscar. Pedir datos o escalar implica tratar el
    ticket como incidente, así que la prioridad sale de clasificar_prioridad; escalar además exige buscar
    issues duplicados. Es la misma definición que usa la evaluación (evals/evaluar.py, tools_requeridas).
    """
    pasos = ['consultar_cliente', 'buscar_kb']
    if accion in {'escalar', 'pedir_datos'}:
        pasos.append('clasificar_prioridad')
    if accion == 'escalar':
        pasos.append('buscar_issues')
    return pasos


MOTIVO_PASO = {
    'consultar_cliente': 'Consultá al cliente del ticket con consultar_cliente (plan, estado de cuenta, historial).',
    'buscar_kb': 'Buscá evidencia con buscar_kb antes de proponer; sin buscar no podés afirmar que la KB no lo cubre.',
    'clasificar_prioridad': 'Calculá la prioridad con clasificar_prioridad (no la inventes).',
    'buscar_issues': 'Antes de proponer un issue, buscá duplicados con buscar_issues.',
}


def verificar_politica(propuesta: PropuestaAccion, observaciones: list[dict],
                       ticket: dict | None = None) -> list[str]:
    """Pasos obligatorios de la skill que el sistema verifica en código, no solo en el prompt.

    Un LLM puede saltarse pasos: en la evaluación de 40 tickets Gemini acertaba la acción pero solo hacía el
    53% de los pasos obligatorios, y en un caso derivó diciendo que la KB no tenía información sin haberla
    consultado. Si falta un paso, la propuesta se devuelve al modelo con todos los motivos juntos, para que
    haga los pasos y vuelva a proponer.
    """
    faltan = []
    for tool in pasos_obligatorios(propuesta.accion):
        hechas = _llamadas_ok(observaciones, tool)
        if tool == 'consultar_cliente' and ticket is not None:
            hechas = [o for o in observaciones if o['tool'] == tool and o['resultado'].get('ok')
                      and o['args'].get('cliente_id') == ticket['cliente_id']]
        if not hechas:
            faltan.append(f'Para {propuesta.accion}: ' + MOTIVO_PASO[tool])
    if propuesta.fuentes:
        vistas = {r['fuente'] for out in _llamadas_ok(observaciones, 'buscar_kb') for r in out.get('resultados', [])}
        inventadas = [f for f in propuesta.fuentes if f not in vistas]
        if inventadas:
            faltan.append(f'Citaste fuentes que no salieron de buscar_kb: {inventadas}. Citá solo artículos observados.')
    if ticket is not None:
        textos = [propuesta.respuesta_cliente] + ([propuesta.issue.titulo, propuesta.issue.cuerpo] if propuesta.issue else [])
        cifras = sorted({n for t in textos for m in AFECTADOS.findall(t) for n in m
                         if n and not _numero_en_ticket(n, ticket)})
        if cifras:
            faltan.append(f'Mencionás {", ".join(cifras)} usuarios afectados, pero el ticket no lo dice. El campo '
                          '`usuarios` del cliente es el total de la cuenta, no los afectados: sacá esa cifra.')
    return faltan


def propuesta_de_respaldo(motivo: str) -> PropuestaAccion:
    """Si el modelo falla o se queda sin pasos, el sistema no inventa: deriva a una persona."""
    return PropuestaAccion(accion='derivar', prioridad='media', fuentes=[],
                           justificacion=f'Derivación automática: {motivo}'[:800],
                           respuesta_cliente='Hola, gracias por escribirnos. Tu consulta la va a revisar una '
                                             'persona del equipo y te responde a la brevedad.\n\nEquipo de Soporte')


def run_agent(ticket: dict, provider: DecisionProvider, registry: ToolRegistry, skill: Skill,
              max_steps: int, tracer: Tracer, obs: Observabilidad = NULA) -> dict:
    with obs.atributos_traza(tracer.run_id, ticket, provider.name), \
            obs.observar('agente', tracer.run_id, tipo='agent', input=ticket,
                         metadata={'proveedor': provider.name, 'skill': skill.name}) as raiz:
        out = _loop(ticket, provider, registry, skill, max_steps, tracer, obs)
        raiz.update(output=out['propuesta'], metadata={'uso': out['uso'], 'fallback': out['fallback']},
                    level='WARNING' if out['fallback'] else 'DEFAULT')
        return out


def _loop(ticket: dict, provider: DecisionProvider, registry: ToolRegistry, skill: Skill,
          max_steps: int, tracer: Tracer, obs: Observabilidad) -> dict:
    system = build_system_prompt(skill, registry)
    observaciones: list[dict] = []
    uso = {'input_tokens': 0, 'output_tokens': 0, 'llm_calls': 0, 'llm_latency_ms': 0, 'propuestas_rechazadas': 0}
    tracer.emit('agent_started', ticket_id=ticket['ticket_id'], provider=provider.name)

    avisos: list[str] = []
    # Un paso de tool por iteración, +1 para la decisión final y hasta MAX_RECHAZOS propuestas rechazadas.
    for paso in range(max_steps + 1 + MAX_RECHAZOS):
        restantes = max_steps - len(observaciones)
        state = {'ticket': ticket, 'observaciones': observaciones}
        prompt = build_user_prompt(ticket, observaciones, restantes, avisos)
        try:
            with obs.observar('decision', tipo='generation', input=prompt,
                              model=getattr(provider, 'model', provider.name), metadata={'paso': paso}) as gen:
                res = provider.decide(system, prompt, state)
                gen.update(output=res.decision.model_dump(exclude_none=True),
                           usage_details={'input': res.input_tokens, 'output': res.output_tokens},
                           metadata={'paso': paso, 'intentos': res.intentos})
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
            faltan = verificar_politica(d.propuesta, observaciones, ticket)
            if not faltan:
                return _fin(d.propuesta, observaciones, uso, tracer)
            tracer.emit('policy_check_failed', paso=paso, accion=d.propuesta.accion, motivos=faltan)
            with obs.observar('politica', tipo='guardrail', input=d.propuesta.model_dump(exclude_none=True)) as g:
                g.update(output={'rechazada': True, 'motivos': faltan}, level='WARNING')
            uso['propuestas_rechazadas'] += 1
            if restantes <= 0 or faltan == avisos:
                return _fin(propuesta_de_respaldo('la propuesta no cumple la política: ' + ' '.join(faltan)),
                            observaciones, uso, tracer, fallback=True)
            avisos = faltan
            continue
        avisos = []
        if restantes <= 0:
            tracer.emit('max_steps_reached', pasos=len(observaciones))
            return _fin(propuesta_de_respaldo('se alcanzó el máximo de pasos'), observaciones, uso, tracer,
                        fallback=True)
        if d.tool_name == 'clasificar_prioridad':
            d.tool_args, descartado = validar_usuarios_afectados(d.tool_args, ticket)
            if descartado is not None:
                tracer.emit('arg_descartado', paso=paso, tool=d.tool_name, arg='usuarios_afectados',
                            valor=descartado, motivo='el número no aparece en el ticket')
        if any(o['tool'] == d.tool_name and o['args'] == d.tool_args for o in observaciones):
            resultado = {'ok': False, 'error': 'Llamada repetida con los mismos argumentos: usá lo ya observado'}
        else:
            with obs.observar(d.tool_name or 'tool', tipo='tool', input=d.tool_args) as herramienta:
                resultado = registry.execute(d.tool_name, d.tool_args, skill.allowed_tools)
                herramienta.update(output=resultado, level='DEFAULT' if resultado['ok'] else 'ERROR')
        tracer.emit('tool_result', paso=paso, tool=d.tool_name, ok=resultado['ok'],
                    error=resultado.get('error'), latency_ms=resultado.get('latency_ms'))
        observaciones.append({'tool': d.tool_name, 'args': d.tool_args, 'resultado': resultado})

    return _fin(propuesta_de_respaldo('se alcanzó el máximo de pasos'), observaciones, uso, tracer, fallback=True)


def _fin(propuesta: PropuestaAccion, observaciones: list[dict], uso: dict, tracer: Tracer,
         fallback: bool = False) -> dict:
    tracer.emit('agent_finished', accion=propuesta.accion, prioridad=propuesta.prioridad, fallback=fallback,
                tools=[o['tool'] for o in observaciones], **uso)
    return {'propuesta': propuesta.model_dump(), 'observaciones': observaciones, 'uso': uso, 'fallback': fallback}
