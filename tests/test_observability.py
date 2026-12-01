"""Langfuse sin red: las observaciones se exportan a memoria y se verifica la forma de la traza."""
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from app.observability import NULA, Observabilidad


def test_sin_claves_es_no_op(test_settings):
    obs = Observabilidad.desde_settings(test_settings)
    assert not obs.activa and obs.trace_id('x') is None
    with obs.observar('algo', 'run') as o:
        o.update(output=1)
    obs.puntuar_revision('run', 'aprobar')


@pytest.fixture
def exportadas(mesa, monkeypatch):
    from langfuse import Langfuse
    exporter = InMemorySpanExporter()
    client = Langfuse(public_key='pk-test', secret_key='sk-test', base_url='http://localhost:9',
                      span_exporter=exporter, flush_at=1)
    scores = []
    monkeypatch.setattr(client, 'create_score', lambda **kw: scores.append(kw))
    mesa.obs = Observabilidad(client)
    yield mesa, exporter, scores
    mesa.obs = NULA
    client.shutdown()


def test_una_ejecucion_completa_queda_en_una_sola_traza(exportadas):
    mesa, exporter, scores = exportadas
    st = mesa.procesar('TCK-1001')
    mesa.revisar(st['run_id'], {'decision': 'aprobar'})
    spans = exporter.get_finished_spans()
    nombres = [s.name for s in spans]
    for esperado in ['agente', 'decision', 'consultar_cliente', 'buscar_kb', 'clasificar_prioridad',
                     'buscar_issues', 'revision_humana', 'ejecutar']:
        assert esperado in nombres
    assert len({s.context.trace_id for s in spans}) == 1
    tid = format(spans[0].context.trace_id, '032x')
    assert tid == mesa.obs.trace_id(st['run_id'])
    assert scores == [{'name': 'revision_humana', 'value': 1.0, 'trace_id': tid, 'comment': 'aprobar'}]
    agente = next(s for s in spans if s.name == 'agente')
    tool = next(s for s in spans if s.name == 'consultar_cliente')
    assert tool.parent.span_id == agente.context.span_id
