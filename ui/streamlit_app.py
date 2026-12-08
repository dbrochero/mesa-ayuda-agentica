"""Interfaz para la persona de soporte (C14). Solo habla con la API: no importa el agente ni lee checkpoints.

    streamlit run ui/streamlit_app.py      →  http://localhost:8501
"""
from __future__ import annotations
import json
import os
import requests
import streamlit as st

API_URL = os.getenv('API_URL', 'http://localhost:8000').rstrip('/')
# Dirección de la API vista desde el navegador (en Compose, API_URL es la red interna: http://api:8000).
API_PUBLIC_URL = os.getenv('API_PUBLIC_URL', API_URL).rstrip('/')
ACCIONES = {'responder': '💬 Responder', 'pedir_datos': '❓ Pedir datos', 'escalar': '🚨 Escalar',
            'derivar': '🙋 Derivar'}
PRIORIDAD = {'alta': '🔴 alta', 'media': '🟠 media', 'baja': '🟢 baja'}
STATUS = {'esperando_revision': '⏸️ Esperando revisión', 'completado': '✅ Completado', 'rechazado': '⛔ Rechazado',
          'en_curso': '⏳ En curso'}

st.set_page_config(page_title='Mesa de Ayuda Agéntica', page_icon='🎫', layout='wide')


# --- cliente HTTP ---
def api(method: str, path: str, **kw):
    try:
        r = requests.request(method, f'{API_URL}{path}', timeout=kw.pop('timeout', 30), **kw)
    except requests.RequestException as exc:
        st.error(f'No se pudo conectar con la API en {API_URL}: {exc}')
        st.stop()
    if r.status_code >= 400:
        try:
            detalle = r.json().get('detail')
        except ValueError:
            detalle = r.text
        st.error(f'La API respondió {r.status_code}: {detalle}')
        return None
    return r.json()


TAB_TICKETS, TAB_REVISION, TAB_NUEVO = '📥 Tickets', '🧠 Revisión', '➕ Nuevo ticket'


def abrir_run(run_id: str) -> None:
    st.session_state['run_id'] = run_id
    st.session_state['_ir_a_revision'] = True  # se aplica antes de dibujar las pestañas


def procesar(ticket_id: str) -> None:
    """Crea un run (POST /runs): el agente trabaja hasta la revisión humana y la UI lo abre."""
    with st.spinner(f'El agente está analizando {ticket_id}…'):
        run = api('POST', '/runs', json={'ticket_id': ticket_id}, timeout=300)
    if run:
        abrir_run(run['run_id'])


# --- barra lateral: configuración, tickets y runs ---
with st.sidebar:
    st.title('🎫 Mesa de Ayuda')
    cfg = api('GET', '/config') or {}
    gh = cfg.get('github', {})
    st.caption(f"Modelo: **{cfg.get('proveedor', '?')}** · GitHub: **{gh.get('modo', '?')}** "
               f"(`{gh.get('repo', '')}`) · Langfuse: **{'sí' if cfg.get('langfuse') else 'no'}**")
    st.caption(f'API: {API_PUBLIC_URL} · [Swagger]({API_PUBLIC_URL}/docs)')

    st.subheader('Ejecuciones recientes')
    for r in api('GET', '/runs', params={'limite': 8}) or []:
        etiqueta = f"{STATUS[r['status']].split()[0]} {r['ticket_id']} · {r['accion'] or ''}"
        st.button(etiqueta, key=f"run-{r['run_id']}", on_click=abrir_run, args=(r['run_id'],),
                  width='stretch', help=r['run_id'])

    st.subheader('Abrir un run por id')
    with st.form('abrir'):
        rid = st.text_input('run_id', placeholder='TCK-1001-1a2b3c4d')
        if st.form_submit_button('Abrir') and rid.strip():
            abrir_run(rid.strip())

if st.session_state.pop('_ir_a_revision', False):
    st.session_state['tab'] = TAB_REVISION
tab_tickets, tab_run, tab_nuevo = st.tabs([TAB_TICKETS, TAB_REVISION, TAB_NUEVO], key='tab', on_change='rerun')

# --- tickets ---
with tab_tickets:
    tickets = api('GET', '/tickets') or []
    estados = ['todos', 'abierto', 'esperando_cliente', 'escalado', 'derivado', 'resuelto']
    cuenta = {e: sum(t['estado'] == e for t in tickets) for e in estados[1:]}
    cuenta['todos'] = len(tickets)
    filtro = st.segmented_control('Estado', estados, default='todos', format_func=lambda e: f'{e} ({cuenta[e]})')
    visibles = [t for t in tickets if filtro in (None, 'todos') or t['estado'] == filtro]
    if not visibles:
        st.info('No hay tickets con ese estado.')
    for t in visibles:
        with st.container(border=True):
            c1, c2 = st.columns([5, 1])
            c1.markdown(f"**{t['ticket_id']} · {t['asunto']}**  \n`{t['cliente_id']}` · {t['remitente']} · "
                        f"estado: *{t['estado']}*")
            c1.caption(t['mensaje'])
            c2.button('Procesar', key=f"proc-{t['ticket_id']}", type='primary', on_click=procesar,
                      args=(t['ticket_id'],))

# --- nuevo ticket ---
with tab_nuevo:
    clientes = api('GET', '/clientes') or []
    with st.form('nuevo_ticket', clear_on_submit=True):
        cliente = st.selectbox('Cliente', clientes, format_func=lambda c: f"{c['cliente_id']} · {c['empresa']} "
                                                                           f"(plan {c['plan']})")
        remitente = st.text_input('Remitente', placeholder='nombre@empresa.example')
        asunto = st.text_input('Asunto')
        mensaje = st.text_area('Mensaje', height=120)
        procesar_ahora = st.checkbox('Procesarlo con el agente al crearlo', value=True)
        if st.form_submit_button('Crear ticket', type='primary') and cliente:
            nuevo = api('POST', '/tickets', json={'cliente_id': cliente['cliente_id'], 'remitente': remitente,
                                                  'asunto': asunto, 'mensaje': mensaje})
            if nuevo:
                st.success(f"Ticket {nuevo['ticket_id']} creado.")
                if procesar_ahora:
                    procesar(nuevo['ticket_id'])
                    st.rerun()

# --- revisión humana del run abierto ---
def revision() -> None:
    run_id = st.session_state.get('run_id')
    if not run_id:
        st.info('Procesá un ticket o abrí un run desde la barra lateral.')
        return
    run = api('GET', f'/runs/{run_id}')
    if not run:
        return

    t, p = run['ticket'] or {}, run['propuesta'] or {}
    c1, c2 = st.columns([3, 2])
    c1.subheader(f"{run['ticket_id']} · {t.get('asunto', '')}")
    c1.caption(f"run `{run_id}` · {STATUS[run['status']]}")
    c2.button('🔄 Actualizar', on_click=abrir_run, args=(run_id,))
    with st.expander('Mensaje del cliente', expanded=True):
        st.markdown(f"**{t.get('remitente', '')}** (`{t.get('cliente_id', '')}`)\n\n{t.get('mensaje', '')}")

    st.markdown('### Propuesta del agente')
    m1, m2, m3 = st.columns(3)
    m1.metric('Acción', ACCIONES.get(p.get('accion'), p.get('accion')))
    m2.metric('Prioridad', PRIORIDAD.get(p.get('prioridad'), p.get('prioridad')))
    uso = run.get('uso') or {}
    tokens = uso.get('input_tokens', 0) + uso.get('output_tokens', 0)
    m3.metric('Decisiones del modelo', uso.get('llm_calls', 0),
              help=f"Tokens: {tokens:,} · latencia del modelo: {uso.get('llm_latency_ms', 0) / 1000:.1f} s · propuestas rechazadas "
                   f"por la política: {uso.get('propuestas_rechazadas', 0)}")
    if run.get('fallback'):
        st.warning('El modelo no logró una propuesta válida: el agente derivó a una persona.')
    st.markdown(f"**Justificación.** {p.get('justificacion', '')}")
    if p.get('fuentes'):
        st.markdown('**Fuentes:** ' + ', '.join(f'`{f}`' for f in p['fuentes']))
    if p.get('issue_existente'):
        st.markdown(f"**Issue abierto que ya cubre el incidente:** {p['issue_existente']}")

    with st.expander(f"Trayectoria: {len(run['observaciones'])} llamadas a tools"):
        for i, o in enumerate(run['observaciones'], 1):
            ok = '✅' if o['resultado']['ok'] else '❌'
            st.markdown(f"{i}. {ok} `{o['tool']}` · {json.dumps(o['args'], ensure_ascii=False)}")
            st.json(o['resultado'], expanded=False)

    if run['pendiente_revision']:
        st.markdown('### Tu revisión')
        respuesta = st.text_area('Respuesta al cliente', value=p.get('respuesta_cliente', ''), height=200)
        issue = p.get('issue')
        if issue:
            st.markdown('**Issue que se va a crear en GitHub**')
            titulo = st.text_input('Título del issue', value=issue['titulo'])
            cuerpo = st.text_area('Cuerpo del issue', value=issue['cuerpo'], height=160)
        comentario = st.text_input('Comentario interno (opcional)')
        revisor = st.text_input('Revisor', value=st.session_state.get('revisor', 'agente-soporte'))
        st.session_state['revisor'] = revisor

        editado = respuesta.strip() != p.get('respuesta_cliente', '').strip()
        issue_editado = None
        if issue and (titulo != issue['titulo'] or cuerpo != issue['cuerpo']):
            issue_editado = {**issue, 'titulo': titulo, 'cuerpo': cuerpo}
        base = {'comentario': comentario, 'revisor': revisor, 'propuesta_hash': run['propuesta_hash']}

        b1, b2, b3 = st.columns(3)
        decision = None
        if b1.button('✅ Aprobar' + (' con cambios' if editado or issue_editado else ''), type='primary',
                     width='stretch'):
            if editado or issue_editado:
                decision = {**base, 'decision': 'editar', 'respuesta_editada': respuesta if editado else None,
                            'issue_editado': issue_editado}
            else:
                decision = {**base, 'decision': 'aprobar'}
        if b3.button('⛔ Rechazar', width='stretch'):
            decision = {**base, 'decision': 'rechazar'}
        b2.caption('Editá la respuesta o el issue y aprobá: se envía la versión editada.')
        if decision:
            with st.spinner('Reanudando el run…'):
                res = api('POST', f'/runs/{run_id}/decisions', json=decision, timeout=120)
            if res:
                st.rerun()
    else:
        st.markdown('### Resultado')
        rev, res = run.get('revision') or {}, run.get('resultado') or {}
        st.markdown(f"Decisión humana: **{rev.get('decision', '?')}** por *{rev.get('revisor', '?')}*"
                    + (f" · “{rev['comentario']}”" if rev.get('comentario') else ''))
        if res.get('respuesta_enviada'):
            st.markdown('**Respuesta enviada al cliente**')
            st.info(res['respuesta_enviada'])
        issue = res.get('issue') or {}
        if issue.get('error'):
            st.error(f"GitHub: {issue['error']}")
        elif issue.get('existente'):
            st.success(f"Se comentó en el issue existente: {issue.get('comentario') or issue['url']}")
        elif issue.get('url'):
            st.success(f"Issue #{issue['numero']} creado{' (simulado)' if issue.get('simulado') else ''}: "
                       f"{issue['url']}")

    with st.expander('Eventos del run (traza)'):
        eventos = api('GET', f'/runs/{run_id}/events') or []
        st.dataframe([{'hora': e['ts'][11:23], 'evento': e['event'],
                       'detalle': json.dumps({k: v for k, v in e.items() if k not in ('ts', 'run_id', 'event')},
                                             ensure_ascii=False, default=str)[:160]} for e in eventos],
                     width='stretch', hide_index=True)


with tab_run:
    revision()
