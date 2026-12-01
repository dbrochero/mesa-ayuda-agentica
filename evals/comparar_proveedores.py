"""Compara proveedores de decisión (reglas vs Gemini) sobre los tickets de demo etiquetados.

Uso:
    python -m evals.comparar_proveedores                 # solo reglas (no requiere clave)
    python -m evals.comparar_proveedores reglas gemini   # requiere GEMINI_API_KEY

Métricas por ticket: acción correcta, prioridad correcta, cita la fuente esperada, si hubo fallback,
tools usadas, tokens y latencia del modelo. Escribe el detalle en var/evals/<fecha>.json.
"""
from __future__ import annotations
import json
import sys
import tempfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from app.config import ROOT, settings
from app.llm import get_provider
from app.service import MesaAyuda

ESPERADOS = Path(__file__).with_name('esperados_demo.json')


def evaluar(provider_name: str, esperados: list[dict], tmp: Path) -> list[dict]:
    cfg = replace(settings, llm_provider=provider_name, embeddings_provider='local', min_score_kb=0.22,
                  github_token='', github_repo='', db_path=tmp / provider_name / 'mesa.db',
                  checkpoints_path=tmp / provider_name / 'checkpoints.db', qdrant_path=tmp / provider_name / 'qdrant',
                  traces_dir=ROOT / 'var' / 'traces' / 'evals')
    mesa = MesaAyuda.crear(cfg, provider=get_provider(cfg, estricto=True))
    filas = []
    try:
        for e in esperados:
            st = mesa.procesar(e['ticket_id'])
            p, uso = st['propuesta'], st['uso'] or {}
            fila = {'ticket_id': e['ticket_id'], 'esperada': e['accion'], 'accion': p['accion'],
                    'ok_accion': p['accion'] == e['accion'], 'ok_prioridad': p['prioridad'] == e['prioridad'],
                    'ok_fuente': e['fuente'] is None or e['fuente'] in p['fuentes'],
                    'fallback': bool(st['fallback']), 'tools': [o['tool'] for o in st['observaciones']],
                    'tokens': uso.get('input_tokens', 0) + uso.get('output_tokens', 0),
                    'latencia_ms': uso.get('llm_latency_ms', 0),
                    'propuestas_rechazadas': uso.get('propuestas_rechazadas', 0), 'justificacion': p['justificacion']}
            filas.append(fila)
            print(f"  [{provider_name}] {e['ticket_id']} esperada={e['accion']:<11} obtenida={p['accion']:<11} "
                  f"{'OK' if fila['ok_accion'] else 'X '} prio={'OK' if fila['ok_prioridad'] else 'X'} "
                  f"fuente={'OK' if fila['ok_fuente'] else 'X'}{' FALLBACK' if fila['fallback'] else ''}", flush=True)
    finally:
        mesa.retriever.client.close()
    return filas


def resumen(filas: list[dict]) -> dict:
    n = len(filas)
    return {'tickets': n, 'accion': sum(f['ok_accion'] for f in filas), 'prioridad': sum(f['ok_prioridad'] for f in filas),
            'fuente': sum(f['ok_fuente'] for f in filas), 'fallbacks': sum(f['fallback'] for f in filas),
            'rechazos_politica': sum(f['propuestas_rechazadas'] for f in filas),
            'tokens_promedio': round(sum(f['tokens'] for f in filas) / n), 'latencia_ms_promedio':
            round(sum(f['latencia_ms'] for f in filas) / n)}


def main(proveedores: list[str]) -> None:
    esperados = json.loads(ESPERADOS.read_text(encoding='utf-8'))
    resultados = {}
    with tempfile.TemporaryDirectory() as tmp:
        for nombre in proveedores:
            filas = evaluar(nombre, esperados, Path(tmp))
            modelo = {'gemini': settings.gemini_model, 'ollama': settings.ollama_model}.get(nombre, 'reglas')
            resultados[nombre] = {'modelo': modelo, 'resumen': resumen(filas), 'detalle': filas}
    print('\n| Proveedor | Acción | Prioridad | Fuente | Fallbacks | Rechazos de política | Tokens/ticket | Latencia LLM/ticket |')
    print('|---|---|---|---|---|---|---|---|')
    for nombre, r in resultados.items():
        s = r['resumen']
        print(f"| {nombre} ({r['modelo']}) | {s['accion']}/{s['tickets']} | {s['prioridad']}/{s['tickets']} | {s['fuente']}/{s['tickets']} "
              f"| {s['fallbacks']} | {s['rechazos_politica']} | {s['tokens_promedio']} | {s['latencia_ms_promedio']} ms |")
    salida = ROOT / 'var' / 'evals' / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text(json.dumps(resultados, ensure_ascii=False, indent=2),
                      encoding='utf-8')
    print(f'\nDetalle: {salida.relative_to(ROOT)}')


if __name__ == '__main__':
    main(sys.argv[1:] or ['reglas'])
