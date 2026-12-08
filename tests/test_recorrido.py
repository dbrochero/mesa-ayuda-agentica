"""Recorrido principal completo con el grafo real, checkpoints en SQLite y HITL."""
import json
import pytest
from app.service import MesaAyuda


def test_escalar_aprobado_crea_issue_y_guarda_memoria(mesa):
    st = mesa.procesar('TCK-1001')
    assert st['pendiente_revision'] and st['propuesta']['accion'] == 'escalar'
    assert mesa.store.get_ticket('TCK-1001')['estado'] == 'abierto'  # nada se ejecuta antes de aprobar

    final = mesa.revisar(st['run_id'], {'decision': 'aprobar'})
    assert final['resultado']['issue']['simulado'] is True
    assert mesa.store.get_ticket('TCK-1001')['estado'] == 'escalado'
    assert mesa.store.historial('CLI-001')[0]['issue_url'] == final['resultado']['issue']['url']


def test_segundo_incidente_igual_reusa_el_issue_abierto(mesa):
    mesa.revisar(mesa.procesar('TCK-1001')['run_id'], {'decision': 'aprobar'})
    st = mesa.procesar('TCK-1001')
    assert st['propuesta']['issue'] is None and st['propuesta']['issue_existente']
    final = mesa.revisar(st['run_id'], {'decision': 'aprobar'})
    issue = final['resultado']['issue']
    assert issue['existente'] and issue['comentario']  # se suma como comentario, no se duplica
    issues = json.loads((mesa.settings.db_path.parent / 'issues_mock.json').read_text(encoding='utf-8'))
    assert len(issues) == 1 and len(issues[0]['comments']) == 1


def test_rechazo_no_ejecuta_nada(mesa):
    st = mesa.procesar('TCK-1001')
    final = mesa.revisar(st['run_id'], {'decision': 'rechazar', 'comentario': 'Ya lo resolvimos por teléfono'})
    assert final['resultado'] == {'estado': 'rechazado', 'respuesta_enviada': None, 'issue': None}
    assert not (mesa.settings.db_path.parent / 'issues_mock.json').exists()


def test_edicion_humana_reemplaza_la_respuesta(mesa):
    st = mesa.procesar('TCK-1002')
    final = mesa.revisar(st['run_id'], {'decision': 'editar', 'respuesta_editada': 'Texto revisado por la persona.'})
    assert final['resultado']['respuesta_enviada'] == 'Texto revisado por la persona.'


def test_no_se_puede_revisar_dos_veces(mesa):
    st = mesa.procesar('TCK-1002')
    mesa.revisar(st['run_id'], {'decision': 'aprobar'})
    with pytest.raises(ValueError):
        mesa.revisar(st['run_id'], {'decision': 'aprobar'})


def test_revision_pendiente_sobrevive_un_reinicio(test_settings):
    m1 = MesaAyuda.crear(test_settings)
    run_id = m1.procesar('TCK-1002')['run_id']
    m1.retriever.client.close()
    m2 = MesaAyuda.crear(test_settings)  # nueva instancia, mismos archivos
    assert m2.estado(run_id)['pendiente_revision']
    assert m2.revisar(run_id, {'decision': 'aprobar'})['resultado']['estado'] == 'ejecutado'
    m2.retriever.client.close()


def test_la_traza_registra_decisiones_tools_y_revision(mesa):
    st = mesa.procesar('TCK-1002')
    mesa.revisar(st['run_id'], {'decision': 'aprobar'})
    traza = mesa.settings.traces_dir / f"{st['run_id']}.jsonl"
    eventos = [json.loads(l)['event'] for l in traza.read_text(encoding='utf-8').splitlines()]
    for e in ['agent_decision', 'tool_result', 'agent_finished', 'human_review', 'run_finished']:
        assert e in eventos
