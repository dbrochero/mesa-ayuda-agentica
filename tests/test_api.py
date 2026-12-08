"""La API expone el mismo run a cualquier cliente y traduce las reglas del HITL a códigos HTTP (C14)."""
import pytest
from fastapi.testclient import TestClient
from app.api import create_app
from app.service import MesaAyuda


@pytest.fixture
def client(mesa):
    with TestClient(create_app(mesa)) as c:
        yield c


def test_salud_y_configuracion(client):
    assert client.get('/health/live').json() == {'status': 'ok'}
    ready = client.get('/health/ready')
    assert ready.status_code == 200 and ready.json()['checks']['kb_indexada']
    cfg = client.get('/config').json()
    assert cfg['proveedor'] == 'reglas' and cfg['github']['modo'] == 'simulado'


def test_listar_tickets_y_clientes(client):
    assert any(t['ticket_id'] == 'TCK-1001' for t in client.get('/tickets').json())
    assert client.get('/clientes').json()[0]['cliente_id'] == 'CLI-001'
    assert client.get('/tickets/TCK-9999').status_code == 404


def test_recorrido_completo_por_http(client):
    r = client.post('/runs', json={'ticket_id': 'TCK-1001'})
    assert r.status_code == 201
    run = r.json()
    assert run['status'] == 'esperando_revision' and run['propuesta']['accion'] == 'escalar'

    # Otro cliente consulta el mismo run por su id
    assert client.get(f"/runs/{run['run_id']}").json()['propuesta_hash'] == run['propuesta_hash']

    final = client.post(f"/runs/{run['run_id']}/decisions",
                        json={'decision': 'aprobar', 'propuesta_hash': run['propuesta_hash']})
    assert final.status_code == 200
    assert final.json()['status'] == 'completado' and final.json()['resultado']['issue']['simulado']
    assert client.get('/tickets/TCK-1001').json()['estado'] == 'escalado'

    eventos = [e['event'] for e in client.get(f"/runs/{run['run_id']}/events").json()]
    assert 'human_review' in eventos and eventos[-1] == 'run_finished'
    sse = client.get(f"/runs/{run['run_id']}/events/stream")
    assert sse.headers['content-type'].startswith('text/event-stream') and 'event: run_finished' in sse.text
    assert client.get('/runs').json()[0]['run_id'] == run['run_id']


def test_errores_del_contrato(client):
    assert client.post('/runs', json={'ticket_id': 'abc'}).status_code == 422
    assert client.post('/runs', json={'ticket_id': 'TCK-9999'}).status_code == 404
    assert client.get('/runs/TCK-1001-noexiste').status_code == 404
    run = client.post('/runs', json={'ticket_id': 'TCK-1002'}).json()
    url = f"/runs/{run['run_id']}/decisions"
    assert client.post(url, json={'decision': 'editar'}).status_code == 422  # editar sin cambios
    assert client.post(url, json={'decision': 'aprobar', 'propuesta_hash': 'otra'}).status_code == 409
    assert client.post(url, json={'decision': 'rechazar', 'comentario': 'no'}).json()['status'] == 'rechazado'
    assert client.post(url, json={'decision': 'aprobar'}).status_code == 409  # ya revisado


def test_edicion_desde_la_api(client):
    run = client.post('/runs', json={'ticket_id': 'TCK-1002'}).json()
    final = client.post(f"/runs/{run['run_id']}/decisions",
                        json={'decision': 'editar', 'respuesta_editada': 'Respuesta corregida por la persona.'})
    assert final.json()['resultado']['respuesta_enviada'] == 'Respuesta corregida por la persona.'


def test_crear_ticket_nuevo_y_procesarlo(client):
    r = client.post('/tickets', json={'cliente_id': 'CLI-002', 'remitente': 'x@estudiorios.example',
                                      'asunto': 'Cambiar contraseña', 'mensaje': '¿Cómo cambio mi contraseña?'})
    assert r.status_code == 201
    nuevo = r.json()['ticket_id']
    assert nuevo == 'TCK-1011'
    assert client.post('/runs', json={'ticket_id': nuevo}).json()['status'] == 'esperando_revision'
    assert client.post('/tickets', json={'cliente_id': 'CLI-999', 'remitente': 'x@y.z', 'asunto': 'a',
                                         'mensaje': 'hola'}).status_code == 404


def test_el_run_sobrevive_un_reinicio_de_la_api(test_settings):
    with TestClient(create_app(MesaAyuda.crear(test_settings))) as c1:
        run_id = c1.post('/runs', json={'ticket_id': 'TCK-1002'}).json()['run_id']
    with TestClient(create_app(MesaAyuda.crear(test_settings))) as c2:  # proceso nuevo, mismos archivos
        assert c2.get(f'/runs/{run_id}').json()['status'] == 'esperando_revision'
        assert c2.post(f'/runs/{run_id}/decisions', json={'decision': 'aprobar'}).json()['status'] == 'completado'
