"""Integración externa con GitHub Issues vía API REST (C9 / C13).

Sin GITHUB_TOKEN y GITHUB_REPO funciona en modo simulado: guarda los issues en un JSON local.
Así cualquiera puede ejecutar la demo completa sin credenciales.
"""
from __future__ import annotations
import json
from pathlib import Path
import httpx
from ..rag.embeddings import terminos

API = 'https://api.github.com'


class GitHubError(RuntimeError):
    pass


def _parecido(consulta: str, titulo: str) -> float:
    a, b = set(terminos(consulta)), set(terminos(titulo))
    return len(a & b) / len(a) if a else 0.0


class GitHubIssues:
    def __init__(self, token: str, repo: str, mock_path: Path | None = None, timeout: float = 10.0):
        self.mock = not (token and repo)
        self.repo = repo or 'demo/mesa-ayuda'
        self.mock_path = mock_path
        self._headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json',
                         'X-GitHub-Api-Version': '2022-11-28'}
        self.timeout = timeout

    # --- modo simulado ---
    def _mock_load(self) -> list[dict]:
        if self.mock_path and self.mock_path.exists():
            return json.loads(self.mock_path.read_text(encoding='utf-8'))
        return []

    def _mock_save(self, issues: list[dict]) -> None:
        if self.mock_path:
            self.mock_path.parent.mkdir(parents=True, exist_ok=True)
            self.mock_path.write_text(json.dumps(issues, ensure_ascii=False, indent=2), encoding='utf-8')

    # --- API ---
    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            resp = httpx.request(method, f'{API}{path}', headers=self._headers, timeout=self.timeout, **kwargs)
        except httpx.HTTPError as exc:
            raise GitHubError(f'No se pudo conectar con GitHub: {exc}') from exc
        if resp.status_code >= 400:
            raise GitHubError(f'GitHub respondió {resp.status_code}: {resp.text[:200]}')
        return resp

    def buscar_abiertos(self, consulta: str, minimo: float = 0.4) -> list[dict]:
        if self.mock:
            issues = [i for i in self._mock_load() if i['state'] == 'open']
        else:
            issues = self._request('GET', f'/repos/{self.repo}/issues',
                                   params={'state': 'open', 'labels': 'soporte', 'per_page': 50}).json()
        similares = [{'numero': i['number'], 'titulo': i['title'], 'url': i['html_url'],
                      'parecido': round(_parecido(consulta, i['title']), 2)} for i in issues]
        return sorted([s for s in similares if s['parecido'] >= minimo], key=lambda s: -s['parecido'])

    def crear(self, titulo: str, cuerpo: str, etiquetas: list[str]) -> dict:
        if self.mock:
            issues = self._mock_load()
            numero = len(issues) + 1
            issue = {'number': numero, 'title': titulo, 'body': cuerpo, 'labels': etiquetas, 'state': 'open',
                     'html_url': f'https://github.com/{self.repo}/issues/{numero}?mock=1'}
            self._mock_save(issues + [issue])
        else:
            issue = self._request('POST', f'/repos/{self.repo}/issues',
                                  json={'title': titulo, 'body': cuerpo, 'labels': etiquetas}).json()
        return {'numero': issue['number'], 'url': issue['html_url'], 'simulado': self.mock}
