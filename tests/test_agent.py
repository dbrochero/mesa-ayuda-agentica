"""Loop del agente con un proveedor guionado: sin red ni API key."""
from app.agent import pasos_obligatorios, run_agent, verificar_politica
from app.contracts import PropuestaAccion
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


CLIENTE = {'action': 'tool_call', 'tool_name': 'consultar_cliente', 'tool_args': {'cliente_id': 'CLI-007'}}
KB = {'action': 'tool_call', 'tool_name': 'buscar_kb', 'tool_args': {'consulta': 'cambiar contraseña'}}


def test_agente_usa_tools_y_termina(mesa):
    prov = Guionado([CLIENTE, KB, {'action': 'finish', 'propuesta': PROPUESTA}])
    out = run_agent(_ticket(mesa), prov, mesa.registry, mesa.skill, 5, Tracer(None, 't'))
    assert out['propuesta']['accion'] == 'responder' and not out['fallback']
    assert all(o['resultado']['ok'] for o in out['observaciones']) and out['uso']['input_tokens'] == 300
    assert out['uso']['propuestas_rechazadas'] == 0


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
    prov = Guionado([{'action': 'finish', 'propuesta': ESCALAR}, CLIENTE, KB,
                     {'action': 'tool_call', 'tool_name': 'clasificar_prioridad',
                      'tool_args': {'descripcion': 'Ningún usuario puede cargar facturas, bloquea el cierre'}},
                     {'action': 'tool_call', 'tool_name': 'buscar_issues', 'tool_args': {'consulta': 'cargar facturas'}},
                     {'action': 'finish', 'propuesta': ESCALAR}])
    out = run_agent(_ticket(mesa), prov, mesa.registry, mesa.skill, 5, Tracer(None, 't'))
    assert out['propuesta']['accion'] == 'escalar' and not out['fallback']
    assert out['uso']['propuestas_rechazadas'] == 1
    assert [o['tool'] for o in out['observaciones']] == ['consultar_cliente', 'buscar_kb', 'clasificar_prioridad',
                                                          'buscar_issues']


def test_fuente_no_observada_se_rechaza_y_si_insiste_deriva(mesa):
    inventada = {**PROPUESTA, 'fuentes': ['articulo-inexistente.md']}
    prov = Guionado([CLIENTE, KB, {'action': 'finish', 'propuesta': inventada}, {'action': 'finish', 'propuesta': inventada}])
    tracer = Tracer(None, 't')
    out = run_agent(_ticket(mesa), prov, mesa.registry, mesa.skill, 5, tracer)
    assert out['fallback'] and out['propuesta']['accion'] == 'derivar'
    assert [e['event'] for e in tracer.events].count('policy_check_failed') == 2


DERIVAR = {'accion': 'derivar', 'prioridad': 'baja', 'fuentes': [],
           'respuesta_cliente': 'Hola, tu consulta la revisa un especialista.',
           'justificacion': 'No hay información en la KB sobre bajas'}
PEDIR = {'accion': 'pedir_datos', 'prioridad': 'media', 'fuentes': [],
         'respuesta_cliente': 'Hola, ¿qué mensaje de error ves?', 'justificacion': 'Falta el síntoma'}


def test_pasos_obligatorios_por_accion():
    assert pasos_obligatorios('responder') == ['consultar_cliente', 'buscar_kb']
    assert pasos_obligatorios('derivar') == ['consultar_cliente', 'buscar_kb']
    assert pasos_obligatorios('pedir_datos') == ['consultar_cliente', 'buscar_kb', 'clasificar_prioridad']
    assert pasos_obligatorios('escalar') == ['consultar_cliente', 'buscar_kb', 'clasificar_prioridad', 'buscar_issues']


def test_politica_informa_todos_los_pasos_faltantes_juntos():
    faltan = verificar_politica(PropuestaAccion.model_validate(ESCALAR), [], {'cliente_id': 'CLI-007'})
    assert len(faltan) == 4
    for tool in ['consultar_cliente', 'buscar_kb', 'clasificar_prioridad', 'buscar_issues']:
        assert any(tool in f for f in faltan)


def test_derivar_sin_buscar_en_kb_se_rechaza(mesa):
    """El caso de TCK-2008: derivar diciendo que la KB no cubre el tema sin haberla consultado."""
    prov = Guionado([CLIENTE, {'action': 'finish', 'propuesta': DERIVAR}, KB, {'action': 'finish', 'propuesta': DERIVAR}])
    tracer = Tracer(None, 't')
    out = run_agent(_ticket(mesa), prov, mesa.registry, mesa.skill, 5, tracer)
    assert not out['fallback'] and out['uso']['propuestas_rechazadas'] == 1
    rechazo = next(e for e in tracer.events if e['event'] == 'policy_check_failed')
    assert any('buscar_kb' in m for m in rechazo['motivos'])
    assert [o['tool'] for o in out['observaciones']] == ['consultar_cliente', 'buscar_kb']


def test_pedir_datos_exige_clasificar_prioridad(mesa):
    clasificar = {'action': 'tool_call', 'tool_name': 'clasificar_prioridad', 'tool_args': {'descripcion': 'Me sale un error en el portal'}}
    prov = Guionado([CLIENTE, KB, {'action': 'finish', 'propuesta': PEDIR}, clasificar,
                     {'action': 'finish', 'propuesta': PEDIR}])
    out = run_agent(_ticket(mesa), prov, mesa.registry, mesa.skill, 5, Tracer(None, 't'))
    assert out['propuesta']['accion'] == 'pedir_datos' and not out['fallback']
    assert out['uso']['propuestas_rechazadas'] == 1


def test_consultar_otro_cliente_no_cumple_el_paso():
    obs = [{'tool': 'consultar_cliente', 'args': {'cliente_id': 'CLI-001'},
            'resultado': {'ok': True, 'output': {'cliente_id': 'CLI-001'}}},
           {'tool': 'buscar_kb', 'args': {'consulta': 'x'}, 'resultado': {'ok': True, 'output': {'resultados': []}}}]
    faltan = verificar_politica(PropuestaAccion.model_validate(DERIVAR), obs, {'cliente_id': 'CLI-007'})
    assert len(faltan) == 1 and 'consultar_cliente' in faltan[0]


def test_si_no_hace_el_paso_y_repite_la_propuesta_deriva(mesa):
    prov = Guionado([{'action': 'finish', 'propuesta': PROPUESTA}, {'action': 'finish', 'propuesta': PROPUESTA}])
    out = run_agent(_ticket(mesa), prov, mesa.registry, mesa.skill, 5, Tracer(None, 't'))
    assert out['fallback'] and out['propuesta']['accion'] == 'derivar'
    assert out['uso']['propuestas_rechazadas'] == 2


def test_usuarios_afectados_solo_si_el_numero_esta_en_el_ticket(mesa):
    """TCK-1008 (CLI-001, que tiene 4 usuarios) no dice cuántos usuarios afecta: el 4 se descarta."""
    llamada = {'action': 'tool_call', 'tool_name': 'clasificar_prioridad',
               'tool_args': {'descripcion': 'No le llega el email de validación a un usuario nuevo',
                             'usuarios_afectados': 4}}
    out = run_agent(mesa.store.get_ticket('TCK-1008'), Guionado([CLIENTE_001, KB, llamada, {'action': 'finish', 'propuesta': PROPUESTA}]),
                    mesa.registry, mesa.skill, 5, Tracer(None, 't'))
    obs = next(o for o in out['observaciones'] if o['tool'] == 'clasificar_prioridad')
    assert 'usuarios_afectados' not in obs['args']
    assert not any('usuarios afectados' in s for s in obs['resultado']['output']['senales'])


def test_usuarios_afectados_del_texto_se_respeta(mesa):
    """TCK-1001 dice 'ninguno de los 4 usuarios': el 4 se mantiene como señal de alcance."""
    llamada = {'action': 'tool_call', 'tool_name': 'clasificar_prioridad',
               'tool_args': {'descripcion': 'Ningún usuario puede cargar facturas, bloquea el cierre',
                             'usuarios_afectados': 4}}
    out = run_agent(mesa.store.get_ticket('TCK-1001'), Guionado([CLIENTE_001, KB, llamada, {'action': 'finish', 'propuesta': PROPUESTA}]),
                    mesa.registry, mesa.skill, 5, Tracer(None, 't'))
    obs = next(o for o in out['observaciones'] if o['tool'] == 'clasificar_prioridad')
    assert obs['args']['usuarios_afectados'] == 4
    assert '4 usuarios afectados' in obs['resultado']['output']['senales']


CLIENTE_001 = {'action': 'tool_call', 'tool_name': 'consultar_cliente', 'tool_args': {'cliente_id': 'CLI-001'}}


ESCALAR_CON_CIFRA = {**ESCALAR, 'issue': {**ESCALAR['issue'],
                                          'cuerpo': 'Error 500 y lentitud en el portal. Afecta a 4 usuarios.'}}


def test_cifra_de_usuarios_inventada_en_el_issue_se_devuelve_al_modelo(mesa):
    """TCK-1008 no dice cuántos usuarios afecta: un issue con 'Afecta a 4 usuarios' se rechaza."""
    pasos = [CLIENTE_001, KB, {'action': 'tool_call', 'tool_name': 'clasificar_prioridad',
              'tool_args': {'descripcion': 'No le llega el email de validación, error 500'}},
             {'action': 'tool_call', 'tool_name': 'buscar_issues', 'tool_args': {'consulta': 'email validación'}}]
    prov = Guionado(pasos + [{'action': 'finish', 'propuesta': ESCALAR_CON_CIFRA},
                             {'action': 'finish', 'propuesta': ESCALAR}])
    out = run_agent(mesa.store.get_ticket('TCK-1008'), prov, mesa.registry, mesa.skill, 5, Tracer(None, 't'))
    assert out['uso']['propuestas_rechazadas'] == 1 and not out['fallback']
    assert '4 usuarios' not in out['propuesta']['issue']['cuerpo']


def test_cifra_de_usuarios_que_dice_el_ticket_se_acepta(mesa):
    pasos = [CLIENTE_001, KB, {'action': 'tool_call', 'tool_name': 'clasificar_prioridad',
              'tool_args': {'descripcion': 'Ningún usuario puede cargar facturas, bloquea el cierre'}},
             {'action': 'tool_call', 'tool_name': 'buscar_issues', 'tool_args': {'consulta': 'cargar facturas'}}]
    prov = Guionado(pasos + [{'action': 'finish', 'propuesta': ESCALAR_CON_CIFRA}])
    out = run_agent(mesa.store.get_ticket('TCK-1001'), prov, mesa.registry, mesa.skill, 5, Tracer(None, 't'))
    assert out['uso']['propuestas_rechazadas'] == 0 and not out['fallback']
