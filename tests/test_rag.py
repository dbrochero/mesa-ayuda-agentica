from pathlib import Path
import pytest
from app.rag.embeddings import HashingEmbedder
from app.rag.retriever import Retriever, chunk_articulo

KB = Path(__file__).resolve().parents[1] / 'data' / 'kb'


@pytest.fixture(scope='module')
def retriever():
    r = Retriever.local(HashingEmbedder(), None, 0.22)
    r.indexar(KB)
    yield r
    r.client.close()


def test_chunks_conservan_titulo_y_fuente():
    chunks = chunk_articulo(KB / 'cambio-contrasena.md')
    assert chunks and all(c.fuente == 'cambio-contrasena.md' and c.texto.startswith('Cambio de contraseña') for c in chunks)


@pytest.mark.parametrize('consulta,fuente', [
    ('¿Cómo cambio mi contraseña?', 'cambio-contrasena.md'),
    ('no me llega el email de validación', 'email-validacion.md'),
    ('límite del plan alcanzado', 'limite-comprobantes.md'),
])
def test_recupera_el_articulo_correcto(retriever, consulta, fuente):
    out = retriever.buscar(consulta)
    assert out['suficiente'] and out['resultados'][0]['fuente'] == fuente


def test_se_abstiene_sin_evidencia(retriever):
    out = retriever.buscar('receta de empanadas salteñas')
    assert out['suficiente'] is False
