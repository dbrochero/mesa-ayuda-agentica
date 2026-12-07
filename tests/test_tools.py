import httpx
import pytest
from pydantic import BaseModel
from app.tools.github import GitHubError, GitHubIssues
from app.tools.registry import ToolRegistry, ToolSpec
from app.tools.soporte import clasificar_prioridad


@pytest.mark.parametrize('texto,usuarios,esperada', [
    ('Ningún usuario puede cargar facturas, nos bloquea el cierre', None, 'alta'),
    ('Todas las facturas quedan rechazadas con servicio no disponible', None, 'alta'),
    ('Me sale un error al entrar', None, 'media'),
    ('Tengo un error al exportar', 3, 'alta'),
    ('¿Cómo cambio mi contraseña?', None, 'baja'),
])
def test_clasificar_prioridad(texto, usuarios, esperada):
    assert clasificar_prioridad(texto, usuarios)['prioridad'] == esperada


def test_error_sin_impacto_marca_falta_de_datos():
    assert clasificar_prioridad('Me sale un error')['falta_impacto'] is True


class Args(BaseModel):
    x: int


def _registry():
    reg = ToolRegistry()
    reg.register(ToolSpec('doble', 'duplica', Args, lambda a: a.x * 2))
    reg.register(ToolSpec('rompe', 'falla', Args, lambda a: 1 / 0))
    reg.register(ToolSpec('escribe', 'escritura', Args, lambda a: 'hecho', efecto='escritura'))
    return reg


def test_registry_ejecuta_tool_permitida():
    res = _registry().execute('doble', {'x': 2}, ['doble'])
    assert res['ok'] and res['output'] == 4


@pytest.mark.parametrize('name,args,allowed,fragmento', [
    ('doble', {'x': 2}, [], 'no permitida'),
    ('inexistente', {}, ['inexistente'], 'no permitida'),
    ('doble', {'x': 'abc'}, ['doble'], 'Argumentos inválidos'),
    ('rompe', {'x': 1}, ['rompe'], 'ZeroDivisionError'),
    ('escribe', {'x': 1}, ['escribe'], 'aprobación humana'),
])
def test_registry_devuelve_errores_como_observacion(name, args, allowed, fragmento):
    res = _registry().execute(name, args, allowed)
    assert res['ok'] is False and fragmento in res['error']


def test_github_simulado_crea_y_encuentra_issue(tmp_path):
    gh = GitHubIssues('', '', tmp_path / 'issues.json')
    creado = gh.crear('No se pueden cargar facturas', 'cuerpo del issue', ['soporte'])
    assert creado['simulado'] and creado['numero'] == 1
    assert gh.buscar_abiertos('cargar facturas')[0]['numero'] == 1
    assert gh.buscar_abiertos('cambio de contraseña') == []


def test_github_real_informa_errores_de_la_api(monkeypatch):
    monkeypatch.setattr(httpx, 'request', lambda *a, **k: httpx.Response(401, text='Bad credentials'))
    with pytest.raises(GitHubError, match='401'):
        GitHubIssues('token', 'owner/repo').crear('titulo de prueba', 'cuerpo', ['soporte'])


def test_github_simulado_comenta_en_issue_existente(tmp_path):
    gh = GitHubIssues('', '', tmp_path / 'issues.json')
    creado = gh.crear('No se pueden cargar facturas', 'cuerpo del issue', ['soporte'])
    com = gh.comentar(creado['url'], 'Otro cliente reporta lo mismo')
    assert com['numero'] == 1 and com['simulado']
    with pytest.raises(GitHubError):
        gh.comentar(99, 'no existe')


def test_github_real_usa_la_api_rest_y_descarta_pull_requests(monkeypatch):
    llamadas = []

    def fake(method, url, **kw):
        llamadas.append((method, url, kw))
        if method == 'GET':
            return httpx.Response(200, json=[
                {'number': 7, 'title': 'No se pueden cargar facturas', 'html_url': 'https://github.com/o/r/issues/7',
                 'labels': [{'name': 'soporte'}]},
                {'number': 6, 'title': 'Cargar facturas: idea', 'html_url': 'https://github.com/o/r/issues/6',
                 'labels': [{'name': 'mejora'}]},
                {'number': 8, 'title': 'Cargar facturas más rápido', 'html_url': 'https://github.com/o/r/pull/8',
                 'labels': [{'name': 'soporte'}], 'pull_request': {}}])
        if url.endswith('/comments'):
            return httpx.Response(201, json={'html_url': 'https://github.com/o/r/issues/7#issuecomment-1'})
        return httpx.Response(201, json={'number': 9, 'html_url': 'https://github.com/o/r/issues/9'})

    monkeypatch.setattr(httpx, 'request', fake)
    gh = GitHubIssues('token', 'o/r')
    assert [i['numero'] for i in gh.buscar_abiertos('cargar facturas')] == [7]
    assert llamadas[0][2]['headers']['Authorization'] == 'Bearer token'
    assert gh.crear('Error al cargar facturas', 'cuerpo', ['soporte', 'prioridad-alta']) == \
        {'numero': 9, 'url': 'https://github.com/o/r/issues/9', 'simulado': False}
    assert llamadas[-1][2]['json']['labels'] == ['soporte', 'prioridad-alta']
    assert gh.comentar('https://github.com/o/r/issues/7', 'otro reporte')['url'].endswith('issuecomment-1')
    assert llamadas[-1][1].endswith('/repos/o/r/issues/7/comments')
