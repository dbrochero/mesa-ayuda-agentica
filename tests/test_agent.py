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


ESCALAR = {'accion': 'escalar', 'prioridad': 'alta', 'fuentes': [],
           'respuesta_cliente': 'Hola, ya pasamos el caso al equipo técnico con prioridad alta.',
           'justificacion': 'Bloquea la facturación',
           'issue': {'titulo': 'No se pueden cargar facturas', 'prioridad': 'alta',
                     'cuerpo': 'Ningún usuario puede cargar facturas desde ayer.'}}


def test_escalar_sin_pasos_obligatorios_se_devuelve_al_modelo(mesa):
    prov = Guionado([{'action': 'finish', 'propuesta': ESCALAR},
                     {'action': 'tool_call', 'tool_name': 'clasificar_prioridad',
                      'tool_args': {'descripcion': 'Ningún usuario puede cargar facturas, bloquea el cierre'}},
                     {'action': 'tool_call', 'tool_name': 'buscar_issues', 'tool_args': {'consulta': 'cargar facturas'}},
                     {'action': 'finish', 'propuesta': ESCALAR}])
    out = run_agent(_ticket(mesa), prov, mesa.registry, mesa.skill, 5, Tracer(None, 't'))
    assert out['propuesta']['accion'] == 'escalar' and not out['fallback']
    assert out['uso']['propuestas_rechazadas'] == 1
    assert [o['tool'] for o in out['observaciones']] == ['clasificar_prioridad', 'buscar_issues']


def test_fuente_no_observada_se_rechaza_y_si_insiste_deriva(mesa):
    inventada = {**PROPUESTA, 'fuentes': ['articulo-inexistente.md']}
    prov = Guionado([{'action': 'tool_call', 'tool_name': 'buscar_kb', 'tool_args': {'consulta': 'cambiar contraseña'}},
                     {'action': 'finish', 'propuesta': inventada}, {'action': 'finish', 'propuesta': inventada}])
    tracer = Tracer(None, 't')
    out = run_agent(_ticket(mesa), prov, mesa.registry, mesa.skill, 5, tracer)
    assert out['fallback'] and out['propuesta']['accion'] == 'derivar'
    assert [e['event'] for e in tracer.events].count('policy_check_failed') == 2
