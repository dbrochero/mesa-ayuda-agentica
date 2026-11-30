"""Indexación de la KB en Qdrant (modo local) y Retriever con política de suficiencia (C5-C7)."""
from __future__ import annotations
import uuid
from dataclasses import dataclass
from pathlib import Path
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from .embeddings import Embedder

COLLECTION = 'kb_soporte'


@dataclass
class Chunk:
    texto: str
    fuente: str
    titulo: str
    orden: int


def chunk_articulo(path: Path) -> list[Chunk]:
    """Un chunk por párrafo, con el título del artículo adelante para no perder contexto."""
    lineas = path.read_text(encoding='utf-8').strip().splitlines()
    titulo = lineas[0].lstrip('# ').strip()
    parrafos = [l.strip() for l in lineas[1:] if l.strip()]
    return [Chunk(f'{titulo}. {p}', path.name, titulo, i) for i, p in enumerate(parrafos)]


class Retriever:
    def __init__(self, embedder: Embedder, client: QdrantClient, min_score: float):
        self.embedder, self.client, self.min_score = embedder, client, min_score

    @classmethod
    def local(cls, embedder: Embedder, path: Path | None, min_score: float) -> 'Retriever':
        client = QdrantClient(location=':memory:') if path is None else QdrantClient(path=str(path))
        return cls(embedder, client, min_score)

    def indexar(self, kb_dir: Path) -> int:
        chunks = [c for f in sorted(kb_dir.glob('*.md')) for c in chunk_articulo(f)]
        if self.client.collection_exists(COLLECTION):
            self.client.delete_collection(COLLECTION)
        self.client.create_collection(COLLECTION, vectors_config=VectorParams(size=self.embedder.dim,
                                                                                distance=Distance.COSINE))
        vectores = self.embedder.embed([c.texto for c in chunks])
        self.client.upsert(COLLECTION, points=[
            PointStruct(id=str(uuid.uuid5(uuid.NAMESPACE_URL, f'{c.fuente}#{c.orden}')), vector=v,
                        payload={'texto': c.texto, 'fuente': c.fuente, 'titulo': c.titulo, 'orden': c.orden})
            for c, v in zip(chunks, vectores)])
        return len(chunks)

    def buscar(self, consulta: str, limite: int = 3) -> dict:
        vector = self.embedder.embed([consulta])[0]
        hits = self.client.query_points(COLLECTION, query=vector, limit=limite).points
        resultados = [{'fuente': h.payload['fuente'], 'titulo': h.payload['titulo'],
                       'texto': h.payload['texto'], 'score': round(h.score, 3)} for h in hits]
        suficiente = bool(resultados) and resultados[0]['score'] >= self.min_score
        # Abstención (C7): si la mejor evidencia no supera el umbral, la tool lo dice explícitamente.
        return {'suficiente': suficiente, 'umbral': self.min_score,
                'resultados': [r for r in resultados if r['score'] >= self.min_score * 0.8]}
