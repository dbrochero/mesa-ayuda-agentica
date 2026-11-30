"""Proveedores de embeddings detrás de una misma interfaz (C3, C5).

- `local`: hashing de términos normalizados. Determinístico, sin red ni API key.
  Sirve para tests y para que el corrector pueda ejecutar el proyecto sin credenciales.
- `gemini`: embeddings semánticos de Gemini, para la versión evaluada.
"""
from __future__ import annotations
import hashlib
import math
import re
import unicodedata
from typing import Protocol

STOPWORDS = set('''a al como con de del desde el en es esta este hay la las lo los me mi mis no nos o
para pero por que se si sin su sus un una y ya le les mas muy cuando donde hace hacer puedo puede
tengo tiene son ser fue hola buenas gracias'''.split())


class Embedder(Protocol):
    dim: int
    def embed(self, texts: list[str]) -> list[list[float]]: ...


def normalizar(texto: str) -> str:
    plano = unicodedata.normalize('NFKD', texto.lower())
    return ''.join(c for c in plano if not unicodedata.combining(c))


def terminos(texto: str) -> list[str]:
    # Stemming mínimo: los primeros 6 caracteres agrupan "facturas", "facturar", "facturación".
    palabras = [p[:6] for p in re.findall(r'[a-z0-9]+', normalizar(texto)) if p not in STOPWORDS and len(p) > 2]
    return palabras + [f'{a}_{b}' for a, b in zip(palabras, palabras[1:])]


class HashingEmbedder:
    def __init__(self, dim: int = 768):
        self.dim = dim

    def _vector(self, texto: str) -> list[float]:
        vec = [0.0] * self.dim
        for term in terminos(texto):
            h = int(hashlib.md5(term.encode()).hexdigest(), 16)
            vec[h % self.dim] += 1.0 if '_' not in term else 0.5
        norma = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norma for v in vec]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]


class GeminiEmbedder:
    def __init__(self, api_key: str, model: str, dim: int = 768):
        from google import genai
        from google.genai import types
        self._client = genai.Client(api_key=api_key)
        self._config = types.EmbedContentConfig(output_dimensionality=dim)
        self.model, self.dim = model, dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        resp = self._client.models.embed_content(model=self.model, contents=texts, config=self._config)
        return [e.values for e in resp.embeddings]


def get_embedder(settings) -> Embedder:
    if settings.embeddings_provider == 'gemini':
        if not settings.gemini_api_key:
            raise RuntimeError('EMBEDDINGS_PROVIDER=gemini requiere GEMINI_API_KEY')
        return GeminiEmbedder(settings.gemini_api_key, settings.gemini_embedding_model)
    return HashingEmbedder()
