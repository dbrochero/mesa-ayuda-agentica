"""Loop del agente con un proveedor guionado: sin red ni API key."""
from app.agent import run_agent
from app.contracts import AgentDecision
from app.llm import LLMOutputError, LLMResult
from app.tracing import Tracer

PROPUESTA = {'accion': 'responder', 'prioridad': 'baja', 'fuentes': ['cambio-contrasena.md'],
             'respuesta_cliente': 'Hola, la contraseña se cambia desde Perfil > Seguridad.',
             'justificacion': 'La KB cubre la consulta'}


class Guionado:
    name = 'guionado'

    def __init__(self, decisiones):
        self.decisiones = list(decisiones)

    def decide(self, system, user, state):
        d = self.decisiones.pop(0)
        if isinstance(d, Exception):
            raise d
        return LLMResult(AgentDecision.model_validate(d), input_tokens=100, output_tokens=20)


def _ticket(mesa):
    return mesa.store.get_ticket('TCK-1002')


def test_agente_usa_tools_y_termina(mesa):
    prov = Guionado([{'action': 'tool_call', 'tool_name': 'buscar_kb', 'tool_args': {'consulta': 'cambiar contraseña'}},
                     {'action': 'finish', 'propuesta': PROPUESTA}])
    out = run_agent(_ticket(mesa), prov, mesa.registry, mesa.skill, 5, Tracer(None, 't'))
    assert out['propuesta']['accion'] == 'responder' and not out['fallback']
    assert out['observaciones'][0]['resultado']['ok'] and out['uso']['input_tokens'] == 200


def test_tool_no_permitida_y_repetida_se_observan_como_error(mesa):
    llamada = {'action': 'tool_call', 'tool_name': 'consultar_cliente', 'tool_args': {'cliente_id': 'CLI-007'}}
    prov = Guionado([{'action': 'tool_call', 'tool_name': 'borrar_cliente', 'tool_args': {}},
                     llamada, llamada, {'action': 'finish', 'propuesta': PROPUESTA}])
    out = run_agent(_ticket(mesa), prov, mesa.registry, mesa.skill, 5, Tracer(None, 't'))
    oks = [o['resultado']['ok'] for o in out['observaciones']]
    assert oks == [False, True, False]


def test_limite_de_pasos_deriva(mesa):
    prov = Guionado([{'action': 'tool_call', 'tool_name': 'buscar_kb', 'tool_args': {'consulta': f'consulta {i}'}}
                     for i in range(10)])
    out = run_agent(_ticket(mesa), prov, mesa.registry, mesa.skill, 2, Tracer(None, 't'))
    assert out['fallback'] and out['propuesta']['accion'] == 'derivar' and len(out['observaciones']) == 2


def test_falla_del_modelo_deriva_sin_inventar(mesa):
    out = run_agent(_ticket(mesa), Guionado([LLMOutputError('json roto')]), mesa.registry, mesa.skill, 5,
                    Tracer(None, 't'))
    assert out['fallback'] and out['propuesta']['accion'] == 'derivar'
