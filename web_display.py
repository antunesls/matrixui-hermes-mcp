#!/usr/bin/env python3
"""Hermes Web Display — interface visual servida em um browser (modo kiosk).

Alternativa à TUI (`tui_display.py`) para monitores onde um browser em tela
cheia está disponível (ex.: Orange Pi 4 Pro com `cage` + Chromium). Fala
exatamente o mesmo protocolo da TUI, então `mcp_server.py` não muda:

    Hermes ─stdio─▶ mcp_server.py ─TCP NDJSON :9999─▶ web_display.py ─WebSocket─▶ browser

Dois servidores no mesmo event loop:

* **TCP NDJSON** (default 127.0.0.1:9999) — recebe os payloads do MCP e
  responde `{"status":"ok"}` / `{"status":"error","message":...}` por linha,
  igual à TUI.
* **HTTP** (default 127.0.0.1:8080) — serve a página (`static/`) e o
  WebSocket `/ws`, que recebe um snapshot ao conectar e depois cada mudança.

Renderização:

* Skills com view nativa no browser: `markdown`, `tabela`, `grafico`,
  `jogos_futebol` e a tela de boas-vindas.
* As demais skills são renderizadas pelos renderers Rich existentes e
  exportadas como HTML (fallback), então todas funcionam desde já.

Segurança: todo HTML enviado ao browser é gerado aqui a partir de fontes que
escapam o texto (markdown-it com `html=False`, export HTML do Rich). Os dados
das views nativas trafegam como JSON e o frontend os insere com `textContent`.

Execução:
    python web_display.py

Variáveis de ambiente:
    HERMES_TUI_HOST  (default: 127.0.0.1)  — socket NDJSON (mesmo nome da TUI)
    HERMES_TUI_PORT  (default: 9999)
    HERMES_WEB_HOST  (default: 127.0.0.1)  — use 0.0.0.0 para ver de outro PC
    HERMES_WEB_PORT  (default: 8080)
    HERMES_WEB_RAIN  (default: 1)          — 0 desliga a chuva Matrix animada
"""

from __future__ import annotations

import asyncio
import io
import json
import os
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

from aiohttp import WSMsgType, web
from markdown_it import MarkdownIt
from rich.console import Console, RenderableType

from logo import MATRIXUI_LOGO_ASCII, VERSION
from renderers import RENDERERS, TITULOS_SKILL, _num, set_panel_width

# --------------------------------------------------------------------------- #
# Configuração
# --------------------------------------------------------------------------- #
HOST: str = os.getenv("HERMES_TUI_HOST", "127.0.0.1")
PORT: int = int(os.getenv("HERMES_TUI_PORT", "9999"))
WEB_HOST: str = os.getenv("HERMES_WEB_HOST", "127.0.0.1")
WEB_PORT: int = int(os.getenv("HERMES_WEB_PORT", "8080"))
RAIN: bool = os.getenv("HERMES_WEB_RAIN", "1").strip().lower() not in {"0", "false", "no", "off"}

MAX_LINE_BYTES: int = 4 * 1024 * 1024  # 4 MiB, igual à TUI
MAX_LOGS: int = 200
RICH_WIDTH: int = 110  # colunas usadas no fallback Rich → HTML

STATIC_DIR = Path(__file__).resolve().parent / "static"

_HTTP_METHODS = frozenset({"GET", "POST", "PUT", "DELETE", "HEAD", "OPTIONS", "PATCH", "CONNECT"})

# Markdown seguro: HTML cru desabilitado; links javascript:/data: já são
# bloqueados pelo validateLink padrão do markdown-it.
_MD = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])


def _is_http_request(line: str) -> bool:
    return line.split(" ", 1)[0].upper() in _HTTP_METHODS


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


# --------------------------------------------------------------------------- #
# Normalização dos dados das views nativas (mesmas regras dos renderers Rich)
# --------------------------------------------------------------------------- #
def _is_numeric(valor: str) -> bool:
    """Aceita 42, 3.5, 3,5, 1.800,00, R$ 15,00, 99%."""
    v = valor.replace("R$", "").replace("%", "").replace(" ", "").strip()
    if "," in v:  # formato pt-BR: ponto = milhar, vírgula = decimal
        v = v.replace(".", "").replace(",", ".")
    try:
        float(v)
        return True
    except ValueError:
        return False


def _norm_tabela(dados: dict[str, Any]) -> dict[str, Any]:
    colunas = dados.get("colunas", [])
    linhas = dados.get("linhas", [])
    if not isinstance(colunas, list) or not colunas:
        raise ValueError("tabela: 'colunas' deve ser uma lista não vazia")
    if not isinstance(linhas, list):
        raise ValueError("tabela: 'linhas' deve ser uma lista")
    colunas = [str(c) for c in colunas]
    n = len(colunas)
    norm_linhas: list[list[str]] = []
    for linha in linhas:
        celulas = [str(c) for c in linha] if isinstance(linha, list) else [str(linha)]
        celulas += [""] * (n - len(celulas))
        norm_linhas.append(celulas[:n])
    numericas = [bool(norm_linhas) and _is_numeric(c) for c in (norm_linhas[0] if norm_linhas else [""] * n)]
    titulo = dados.get("titulo")
    return {
        "titulo": str(titulo) if titulo else "",
        "colunas": colunas,
        "linhas": norm_linhas,
        "numericas": numericas,
    }


def _norm_grafico(dados: dict[str, Any]) -> dict[str, Any]:
    series = dados.get("series", [])
    if not isinstance(series, list) or not series:
        raise ValueError("grafico: 'series' deve ser uma lista não vazia")
    pontos = []
    for s in series:
        if not isinstance(s, dict):
            raise ValueError("grafico: cada item de 'series' deve ser um objeto")
        pontos.append({"label": str(s.get("label", "")), "valor": _num(s.get("valor"))})
    return {
        "titulo": str(dados.get("titulo", "Gráfico")),
        "unidade": str(dados.get("unidade", "")),
        "series": pontos,
    }


def _placar(valor: Any) -> int | None:
    if valor is None or valor == "":
        return None
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _norm_jogos(dados: dict[str, Any]) -> dict[str, Any]:
    jogos = dados.get("jogos", [])
    if not isinstance(jogos, list) or not jogos:
        raise ValueError("jogos_futebol: 'jogos' deve ser uma lista não vazia")
    norm = []
    for j in jogos:
        if not isinstance(j, dict):
            raise ValueError("jogos_futebol: cada jogo deve ser um objeto")
        norm.append({
            "time_casa": str(j.get("time_casa", "—")),
            "time_fora": str(j.get("time_fora", "—")),
            "placar_casa": _placar(j.get("placar_casa")),
            "placar_fora": _placar(j.get("placar_fora")),
            "status": str(j.get("status", "")).lower(),
            "horario": str(j.get("horario", "")),
            "estadio": str(j.get("estadio", "")),
            "destaque": str(j.get("destaque", "")),
        })
    data = dados.get("data")
    return {
        "titulo": str(dados.get("titulo", "Jogos de Futebol")),
        "data": str(data) if data else "",
        "jogos": norm,
    }


NATIVE_VIEWS = {
    "tabela": _norm_tabela,
    "grafico": _norm_grafico,
    "jogos_futebol": _norm_jogos,
}


# --------------------------------------------------------------------------- #
# Helpers de HTML (sempre a partir de fontes que escapam texto)
# --------------------------------------------------------------------------- #
def markdown_html(texto: str) -> str:
    return _MD.render(texto)


def rich_html(renderable: RenderableType) -> str:
    """Renderiza um renderable Rich como <pre> HTML com estilos inline."""
    console = Console(
        record=True,
        width=RICH_WIDTH,
        file=io.StringIO(),
        force_terminal=True,
        color_system="truecolor",
    )
    console.print(renderable)
    return console.export_html(
        inline_styles=True,
        code_format='<pre class="rich"><code>{code}</code></pre>',
    )


# --------------------------------------------------------------------------- #
# Estado + broadcast
# --------------------------------------------------------------------------- #
class Display:
    """Mantém o estado da tela e o propaga para todos os browsers conectados."""

    def __init__(self) -> None:
        self.clients: set[web.WebSocketResponse] = set()
        self.logs: deque[dict[str, str]] = deque(maxlen=MAX_LOGS)
        self.status = "INICIANDO"
        self.last_update = "--:--:--"
        self.boot = datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
        self.welcome = self._welcome_screen({})
        self.screen: dict[str, Any] = self.welcome

    # ---------------------------- telas ---------------------------- #
    def _welcome_screen(self, dados: dict[str, Any]) -> dict[str, Any]:
        d = dict(dados)
        d.setdefault("host", HOST)
        d.setdefault("porta", PORT)
        d.setdefault("versao", VERSION)
        d.setdefault("boot", self.boot)
        return {
            "view": "welcome",
            "titulo": "⌂  BOAS-VINDAS",
            "logo": MATRIXUI_LOGO_ASCII,
            "dados": {k: str(v) for k, v in d.items() if isinstance(v, (str, int, float))},
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            "kind": "snapshot",
            "screen": self.screen,
            "logs": list(self.logs),
            "status": self.status,
            "last_update": self.last_update,
            "config": {"rain": RAIN, "version": VERSION},
        }

    # --------------------------- broadcast -------------------------- #
    async def broadcast(self, msg: dict[str, Any]) -> None:
        data = json.dumps(msg, ensure_ascii=False)
        for ws in list(self.clients):
            try:
                await ws.send_str(data)
            except (ConnectionError, RuntimeError):
                self.clients.discard(ws)

    async def set_screen(self, screen: dict[str, Any]) -> None:
        self.screen = screen
        await self.broadcast({"kind": "screen", "screen": screen})

    async def log(self, level: str, message: str) -> None:
        entry = {"ts": _now(), "level": level, "message": message}
        self.logs.append(entry)
        await self.broadcast({"kind": "log", "entry": entry})

    async def set_status(self, status: str) -> None:
        self.status = status
        await self.broadcast({"kind": "status", "status": status, "last_update": self.last_update})

    async def mark_updated(self) -> None:
        self.last_update = _now()
        await self.broadcast({"kind": "status", "status": self.status, "last_update": self.last_update})

    # ---------------------- protocolo NDJSON ------------------------ #
    async def processar(self, line: str) -> tuple[bool, str]:
        """Mesma semântica de `HermesDashboard._processar_mensagem` da TUI."""
        try:
            payload: Any = json.loads(line)
        except json.JSONDecodeError as exc:
            return False, f"JSON inválido: {exc}"
        if not isinstance(payload, dict):
            return False, "Payload não é um objeto JSON"

        acao = str(payload.get("acao", "update")).lower()
        tipo = str(payload.get("tipo", "markdown")).lower()
        log_msg = payload.get("log")
        resultado: tuple[bool, str] = (True, "ok")

        if acao == "clear":
            await self.set_screen(self.welcome)
            await self.log("INFO", "Painel limpo pelo agente.")
        elif acao == "set_welcome":
            if tipo == "boas_vindas":
                dados = payload.get("dados", {})
                self.welcome = self._welcome_screen(dados if isinstance(dados, dict) else {})
            else:
                conteudo = str(payload.get("conteudo", ""))
                self.welcome = {"view": "html", "titulo": "⌂  BOAS-VINDAS",
                                "html": markdown_html(conteudo)}
            await self.set_screen(self.welcome)
            await self.log("INFO", "Tela de boas-vindas personalizada pelo agente.")
        elif acao == "reset_welcome":
            self.welcome = self._welcome_screen({})
            await self.set_screen(self.welcome)
            await self.log("INFO", "Tela de boas-vindas restaurada para o padrão.")
        elif tipo != "markdown" and tipo in RENDERERS:
            resultado = await self._render_skill(tipo, payload.get("dados", {}))
        else:
            conteudo = payload.get("conteudo")
            if tipo != "markdown":
                resultado = False, f"Tipo de renderização desconhecido: '{tipo}'"
            elif conteudo is not None:
                await self.set_screen({"view": "html", "titulo": "PAINEL PRINCIPAL",
                                       "html": markdown_html(str(conteudo)),
                                       "classe": "markdown"})

        if log_msg:
            await self.log("AGENTE", str(log_msg))
        await self.mark_updated()
        return resultado

    async def _render_skill(self, tipo: str, dados: Any) -> tuple[bool, str]:
        dados = dados if isinstance(dados, dict) else {}
        titulo = TITULOS_SKILL.get(tipo, tipo.upper())
        try:
            if tipo in NATIVE_VIEWS:
                screen = {"view": tipo, "titulo": titulo, "dados": NATIVE_VIEWS[tipo](dados)}
            elif tipo == "boas_vindas":
                screen = self._welcome_screen(dados)
            else:
                set_panel_width(RICH_WIDTH)
                screen = {"view": "html", "titulo": titulo, "classe": "rich-fallback",
                          "html": rich_html(RENDERERS[tipo](dados))}
        except Exception as exc:  # noqa: BLE001 - dados vindos da rede
            await self.set_screen({
                "view": "html", "titulo": "ERRO", "classe": "markdown",
                "html": markdown_html(f"# ⚠️ Erro ao renderizar `{tipo}`\n\n```\n{exc}\n```"),
            })
            return False, f"Skill '{tipo}' falhou: {exc}"
        await self.set_screen(screen)
        await self.log("AGENTE", f"Skill renderizada: {tipo}")
        return True, "ok"


# --------------------------------------------------------------------------- #
# Servidor TCP NDJSON (idêntico ao da TUI)
# --------------------------------------------------------------------------- #
def make_tcp_handler(display: Display):
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        logged_error = False
        try:
            while not reader.at_eof():
                try:
                    raw = await reader.readline()
                except (asyncio.LimitOverrunError, ValueError):
                    break
                if not raw:
                    break
                if len(raw) > MAX_LINE_BYTES:
                    continue
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                if _is_http_request(line):
                    break
                ok, msg = await display.processar(line)
                if ok:
                    resp = b'{"status":"ok"}\n'
                else:
                    resp = (json.dumps({"status": "error", "message": msg}, ensure_ascii=False)
                            + "\n").encode("utf-8")
                    if not logged_error:
                        await display.log("ERRO", msg)
                        logged_error = True
                try:
                    writer.write(resp)
                    await writer.drain()
                except (ConnectionError, OSError):
                    break
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except (ConnectionError, OSError):
                pass

    return handle


# --------------------------------------------------------------------------- #
# Servidor HTTP + WebSocket
# --------------------------------------------------------------------------- #
def make_app(display: Display) -> web.Application:
    async def index(_request: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    async def ws_handler(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        display.clients.add(ws)
        try:
            await ws.send_str(json.dumps(display.snapshot(), ensure_ascii=False))
            async for msg in ws:  # o browser não envia nada; só mantém a conexão
                if msg.type == WSMsgType.ERROR:
                    break
        finally:
            display.clients.discard(ws)
        return ws

    @web.middleware
    async def security_headers(request: web.Request, handler):
        resp = await handler(request)
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'",
        )
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        return resp

    app = web.Application(middlewares=[security_headers])
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/static/", STATIC_DIR)
    return app


async def run() -> None:
    display = Display()

    runner = web.AppRunner(make_app(display), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, WEB_HOST, WEB_PORT).start()
    print(f"[hermes-web] página em http://{WEB_HOST}:{WEB_PORT}/", flush=True)

    try:
        server = await asyncio.start_server(make_tcp_handler(display), HOST, PORT)
    except OSError as exc:
        await display.log("ERRO", f"Falha ao abrir servidor TCP: {exc}")
        await display.set_status("ERRO SOCKET")
        print(f"[hermes-web] ERRO ao abrir TCP {HOST}:{PORT}: {exc}", flush=True)
        await asyncio.Event().wait()
        return

    addrs = ", ".join(str(s.getsockname()) for s in server.sockets)
    print(f"[hermes-web] NDJSON em {addrs}", flush=True)
    await display.log("INFO", f"Web display iniciado. Servidor TCP em {HOST}:{PORT}")
    await display.set_status("ONLINE")
    try:
        async with server:
            await server.serve_forever()
    finally:
        await runner.cleanup()


def main() -> None:
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
