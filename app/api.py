"""API HTTP (C14): publica el servicio del agente para Swagger, Streamlit u otro cliente.

Cada ruta valida la entrada con Pydantic, llama a una operación de `MesaAyuda` y traduce sus errores a
códigos HTTP. Ninguna ruta implementa lógica del agente ni del HITL: eso vive en el servicio y el grafo.

    uvicorn app.api:app --reload      →  http://localhost:8000/docs
"""
from __future__ import annotations
import json
from contextlib import asynccontextmanager
from typing import Any, Iterator, Literal
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from .contracts import IssuePropuesto, RevisionHumana
from .service import ConflictoRevision, MesaAyuda, RunNoEncontrado

DESCRIPCION = """
Agente de soporte de primer nivel para un portal de facturación electrónica.

Recorrido: `POST /runs` corre el agente sobre un ticket hasta que propone una acción y queda
**esperando revisión**. `POST /runs/{run_id}/decisions` aplica aprobar, editar o rechazar y **reanuda
el mismo run** desde el checkpoint: recién ahí se envía la respuesta o se crea el issue en GitHub.
`GET /runs/{run_id}` devuelve el estado desde cualquier cliente, también después de un reinicio.
"""


# --- contratos HTTP ---
class NuevoRun(BaseModel):
    ticket_id: str = Field(pattern=r'^TCK-\d{4}$', examples=['TCK-1001'])


class NuevoTicket(BaseModel):
    cliente_id: str = Field(pattern=r'^CLI-\d{3}$', examples=['CLI-001'])
    remitente: str = Field(min_length=3, max_length=200, examples=['maria.gomez@andesdistri.example'])
    asunto: str = Field(min_length=1, max_length=200, examples=['No puedo emitir notas de crédito'])
    mensaje: str = Field(min_length=3, max_length=5000)


class Decision(BaseModel):
    decision: Literal['aprobar', 'editar', 'rechazar']
    respuesta_editada: str | None = None
    issue_editado: IssuePropuesto | None = None
    comentario: str = ''
    revisor: str = Field(default='agente-soporte', max_length=80)
    propuesta_hash: str | None = Field(
        default=None, description='Huella de la propuesta que vio la persona (de GET /runs/{run_id}). '
                                  'Si no coincide con la pendiente, la API responde 409.')


class EstadoRun(BaseModel):
    run_id: str
    ticket_id: str | None
    status: Literal['esperando_revision', 'completado', 'rechazado', 'en_curso']
    pendiente_revision: bool
    ticket: dict | None = None
    propuesta: dict | None = None
    propuesta_hash: str | None = None
    observaciones: list[dict] = []
    uso: dict | None = None
    fallback: bool | None = None
    revision: dict | None = None
    resultado: dict | None = None
    actualizado_en: str | None = None


ERRORES = {404: {'description': 'No existe'}, 409: {'description': 'Transición no permitida'}}


def create_app(mesa: MesaAyuda | None = None) -> FastAPI:
    """Fábrica de la app. Los tests le pasan un servicio con almacenamiento temporal."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.mesa = mesa or MesaAyuda.crear()
        yield
        app.state.mesa.retriever.client.close()

    app = FastAPI(title='Mesa de Ayuda Agéntica', version='0.2.0', description=DESCRIPCION, lifespan=lifespan)

    def servicio(request: Request) -> MesaAyuda:
        return request.app.state.mesa

    @app.exception_handler(RunNoEncontrado)
    async def _no_encontrado(_, exc):
        return JSONResponse(status_code=404, content={'detail': exc.args[0]})

    @app.exception_handler(ConflictoRevision)
    async def _conflicto(_, exc):
        return JSONResponse(status_code=409, content={'detail': str(exc)})

    # --- salud y configuración ---
    @app.get('/health/live', tags=['salud'])
    def health_live():
        return {'status': 'ok'}

    @app.get('/health/ready', tags=['salud'], responses={503: {'description': 'No está listo'}})
    def health_ready(m: MesaAyuda = Depends(servicio)):
        estado = m.preparado()
        return JSONResponse(status_code=200 if estado['ok'] else 503, content=estado)

    @app.get('/config', tags=['salud'])
    def config(m: MesaAyuda = Depends(servicio)):
        """Proveedor de decisión, modo de GitHub (real o simulado) y si Langfuse está activo."""
        return m.configuracion()

    # --- datos del dominio ---
    @app.get('/clientes', tags=['datos'])
    def clientes(m: MesaAyuda = Depends(servicio)):
        return m.store.list_clientes()

    @app.get('/tickets', tags=['datos'])
    def tickets(estado: str | None = Query(None, examples=['abierto']), m: MesaAyuda = Depends(servicio)):
        return m.store.list_tickets(estado)

    @app.post('/tickets', tags=['datos'], status_code=201, responses={404: ERRORES[404]})
    def crear_ticket(body: NuevoTicket, m: MesaAyuda = Depends(servicio)):
        try:
            return m.nuevo_ticket(body.cliente_id, body.remitente, body.asunto, body.mensaje)
        except KeyError as exc:
            raise HTTPException(404, exc.args[0]) from exc

    @app.get('/tickets/{ticket_id}', tags=['datos'], responses={404: ERRORES[404]})
    def ticket(ticket_id: str, m: MesaAyuda = Depends(servicio)):
        t = m.store.get_ticket(ticket_id)
        if t is None:
            raise HTTPException(404, f'No existe el ticket {ticket_id}')
        return {**t, 'historial_cliente': m.store.historial(t['cliente_id'])}

    # --- ejecuciones del agente ---
    @app.post('/runs', tags=['runs'], status_code=201, response_model=EstadoRun, responses={404: ERRORES[404]})
    def crear_run(body: NuevoRun, m: MesaAyuda = Depends(servicio)):
        """Corre el agente sobre el ticket hasta la revisión humana. Espera a que termine (puede tardar
        unos segundos con un LLM real): no hay cola de trabajos."""
        try:
            return m.procesar(body.ticket_id)
        except RunNoEncontrado:
            raise
        except KeyError as exc:
            raise HTTPException(404, exc.args[0]) from exc

    @app.get('/runs', tags=['runs'])
    def listar_runs(limite: int = Query(20, ge=1, le=100), ticket_id: str | None = None,
                    m: MesaAyuda = Depends(servicio)):
        return m.listar_runs(limite, ticket_id)

    @app.get('/runs/{run_id}', tags=['runs'], response_model=EstadoRun, responses={404: ERRORES[404]})
    def estado_run(run_id: str, m: MesaAyuda = Depends(servicio)):
        return m.estado(run_id)

    @app.post('/runs/{run_id}/decisions', tags=['runs'], response_model=EstadoRun, responses=ERRORES)
    def decidir(run_id: str, body: Decision, m: MesaAyuda = Depends(servicio)):
        """Aplica la decisión humana y reanuda el run desde el interrupt. Aprobar o editar ejecuta la
        acción (respuesta al cliente, issue nuevo o comentario en uno existente); rechazar la descarta."""
        datos = body.model_dump(exclude={'propuesta_hash'})
        try:
            revision = RevisionHumana.model_validate(datos)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return m.revisar(run_id, revision, body.propuesta_hash)

    @app.get('/runs/{run_id}/events', tags=['eventos'], responses={404: ERRORES[404]})
    def eventos(run_id: str, m: MesaAyuda = Depends(servicio)) -> list[dict[str, Any]]:
        """Historial de hechos del run (decisiones del modelo, tools, política, revisión, ejecución)."""
        return m.eventos(run_id)

    @app.get('/runs/{run_id}/events/stream', tags=['eventos'], responses={404: ERRORES[404]})
    def eventos_sse(run_id: str, m: MesaAyuda = Depends(servicio)):
        """El mismo historial en formato Server-Sent Events (replay: termina al enviar lo guardado)."""
        evs = m.eventos(run_id)

        def generar() -> Iterator[str]:
            for e in evs:
                yield f"event: {e['event']}\ndata: {json.dumps(e, ensure_ascii=False, default=str)}\n\n"
        return StreamingResponse(generar(), media_type='text/event-stream')

    return app


app = create_app()
