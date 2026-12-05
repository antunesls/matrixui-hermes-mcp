#!/usr/bin/env python3
"""Hermes Web Display — interface visual servida em um browser (modo kiosk).

Alternativa à TUI (`tui_display.py`) para monitores onde um browser em tela
cheia está disponível (ex.: Orange Pi 4 Pro com Chromium em kiosk). Fala o
mesmo protocolo da TUI, então `mcp_server.py` funciona com os dois:

    Hermes ─stdio─▶ mcp_server.py ─TCP NDJSON :9999─▶ web_display.py ─WebSocket─▶ browser

Servidores no mesmo event loop:

* **TCP NDJSON** (default 127.0.0.1:9999) — recebe os payloads do MCP e
  responde `{"status":"ok"}` / `{"status":"error","message":...}` por linha.
* **HTTP** (default 127.0.0.1:8080):
    /            a tela do monitor (WebSocket /ws: snapshot + mudanças)
    /?preview=X  a tela X com os dados atuais (usada nas prévias do gerenciamento)
    /admin       página de gerenciamento (com senha)
    /media/      fotos do mural

Telas: ver `web_screens.py` (catálogo, dados de exemplo e validação). Os dados
de cada tela ficam guardados; o carrossel gira entre elas quando o agente fica
ocioso, e o gerenciamento pode mostrar, fixar ou editar qualquer uma.

Segurança: o HTML vindo de fora é gerado aqui por fontes que escapam texto
(markdown-it com `html=False`); dados de views nativas vão como JSON e o
frontend usa `textContent`. O gerenciamento exige senha (cookie HttpOnly,
SameSite=Strict) e um cabeçalho próprio em toda requisição que altera estado.

Variáveis de ambiente:
    HERMES_TUI_HOST / HERMES_TUI_PORT   socket NDJSON           (127.0.0.1 / 9999)
    HERMES_WEB_HOST / HERMES_WEB_PORT   HTTP                    (127.0.0.1 / 8080)
                                        use 0.0.0.0 para abrir o gerenciamento na rede
    HERMES_WEB_RAIN                     0 desliga a chuva Matrix (1)
    HERMES_WEB_STATE                    arquivo de estado       (~/.config/hermes/web_state.json)
    HERMES_MEDIA_DIR                    fotos do mural          (~/.local/share/hermes/fotos)
    HERMES_LLM_URL                      llama-server            (http://127.0.0.1:8080)
    HERMES_KRONOS_HOST                  servidor de tempo       (vazio = tela sem configuração)
    HERMES_MESH_HOST                    nó Meshtastic (TCP)     (vazio = tela sem configuração)
    HERMES_OPNSENSE_CONF                credenciais do firewall (~/.config/hermes/opnsense.json)
    HERMES_UPTIMEKUMA_CONF              credenciais do Uptime Kuma (~/.config/hermes/uptimekuma.json)
    HERMES_ADMIN_PASSWORD               senha fixa do gerenciamento (senão, gerada no 1º uso)
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from collections import deque
from datetime import date, datetime
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import WSMsgType, web
from markdown_it import MarkdownIt

from logo import MATRIXUI_LOGO_ASCII, VERSION
from web_collectors import LLM, Kronos, Mesh, Rede, Sistema
from web_screens import SCREENS, TITULOS
from web_firewall import TELAS_FW, Firewall, configurado as firewall_configurado  # registra as telas fw
from web_uptimekuma import UptimeKuma, configurado as kuma_configurado  # registra a tela uptimekuma

# --------------------------------------------------------------------------- #
# Configuração
# --------------------------------------------------------------------------- #
HOST: str = os.getenv("HERMES_TUI_HOST", "127.0.0.1")
PORT: int = int(os.getenv("HERMES_TUI_PORT", "9999"))
WEB_HOST: str = os.getenv("HERMES_WEB_HOST", "127.0.0.1")
WEB_PORT: int = int(os.getenv("HERMES_WEB_PORT", "8080"))
RAIN: bool = os.getenv("HERMES_WEB_RAIN", "1").strip().lower() not in {"0", "false", "no", "off"}
STATE_FILE = Path(os.getenv("HERMES_WEB_STATE", Path.home() / ".config" / "hermes" / "web_state.json"))
MEDIA_DIR = Path(os.getenv("HERMES_MEDIA_DIR", Path.home() / ".local" / "share" / "hermes" / "fotos"))
LLM_URL: str = os.getenv("HERMES_LLM_URL", "http://127.0.0.1:8080")
HOSTS_ENV: dict[str, str] = {"kronos": os.getenv("HERMES_KRONOS_HOST", "").strip(),
                             "meshtastic": os.getenv("HERMES_MESH_HOST", "").strip()}
ADMIN_PASSWORD_ENV: str = os.getenv("HERMES_ADMIN_PASSWORD", "")

MAX_LINE_BYTES: int = 4 * 1024 * 1024  # 4 MiB, igual à TUI
MAX_LOGS: int = 200
MAX_FOTO_BYTES: int = 10 * 1024 * 1024
MAX_FOTOS: int = 60
SESSAO_SEG: int = 30 * 24 * 3600

STATIC_DIR = Path(__file__).resolve().parent / "static"
# Muda quando os arquivos da página mudam: o monitor recarrega sozinho ao reconectar.
BUILD: str = hashlib.sha1(b"".join(
    p.read_bytes() for p in sorted(STATIC_DIR.glob("*")) if p.is_file())).hexdigest()[:12]

# Telas que ocupam o monitor inteiro (sem a barra lateral de log).
FULL = {"hermes", "llm", "avatar", "ambiente", "agenda", "diakonia", "diakopad", "rede", "nfl",
        "mural", "alerta", "kronos", "meshtastic"}
# Telas com dados coletados aqui, redesenhadas a cada coleta.
LIVE = {"llm", "rede", "hermes", "kronos", "meshtastic"}
# Telas montadas a partir dos dados de outras.
COMPOSTAS = {"ambiente", "mural", "hermes"}
# Firewall: tela cheia; redesenhadas pelo próprio loop de coleta (web_firewall.py).
FULL |= set(TELAS_FW) | {"uptimekuma"}
# Dados do agente que não fazem sentido depois de reiniciar.
TRANSITORIAS = {"hermes", "avatar"}

ROTACAO_PADRAO: dict[str, Any] = {
    "ativo": True,
    "ocioso_seg": 180,
    "itens": [{"tipo": "ambiente", "segundos": 30}, {"tipo": "agenda", "segundos": 20},
              {"tipo": "llm", "segundos": 15}, {"tipo": "rede", "segundos": 15},
              {"tipo": "mural", "segundos": 30}, {"tipo": "kronos", "segundos": 15},
              {"tipo": "meshtastic", "segundos": 20}],
}

_HTTP_METHODS = frozenset({"GET", "POST", "PUT", "DELETE", "HEAD", "OPTIONS", "PATCH", "CONNECT"})
_FOTO_RE = re.compile(r"[0-9a-f]{16}\.(?:jpg|png|webp)")

# Markdown seguro: HTML cru desabilitado; links javascript:/data: já são
# bloqueados pelo validateLink padrão do markdown-it.
_MD = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])


def markdown_html(texto: str) -> str:
    return _MD.render(texto)


def _is_http_request(line: str) -> bool:
    return line.split(" ", 1)[0].upper() in _HTTP_METHODS


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _foto_ext(dados: bytes) -> str | None:
    if dados[:3] == b"\xff\xd8\xff":
        return "jpg"
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "webp"
    return None


# --------------------------------------------------------------------------- #
# Senha do gerenciamento
# --------------------------------------------------------------------------- #
def _hash_senha(senha: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", senha.encode(), salt, 200_000).hex()


class Auth:
    """Senha (PBKDF2 no arquivo de estado, ou fixa via env) + sessões em memória."""

    def __init__(self, store: dict[str, Any]) -> None:
        self.store = store
        self.sessoes: dict[str, float] = {}
        self.falhas: dict[str, tuple[int, float]] = {}
        self.senha_inicial: Path | None = None
        if not ADMIN_PASSWORD_ENV and not store.get("salt"):
            senha = secrets.token_urlsafe(9)
            self.definir(senha)
            self.senha_inicial = STATE_FILE.parent / "admin-senha.txt"
            self.senha_inicial.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.senha_inicial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(senha + "\n")
            print(f"[hermes-web] senha inicial do gerenciamento em {self.senha_inicial}", flush=True)

    @property
    def fixa(self) -> bool:
        return bool(ADMIN_PASSWORD_ENV)

    def definir(self, senha: str) -> None:
        salt = secrets.token_bytes(16)
        self.store.update(salt=salt.hex(), hash=_hash_senha(senha, salt))
        inicial = STATE_FILE.parent / "admin-senha.txt"
        if self.senha_inicial is None and inicial.exists():
            inicial.unlink(missing_ok=True)

    def confere(self, senha: str) -> bool:
        if ADMIN_PASSWORD_ENV:
            return hmac.compare_digest(senha.encode(), ADMIN_PASSWORD_ENV.encode())
        salt = bytes.fromhex(self.store.get("salt", ""))
        return hmac.compare_digest(_hash_senha(senha, salt), self.store.get("hash", ""))

    def bloqueado(self, ip: str) -> bool:
        n, ate = self.falhas.get(ip, (0, 0.0))
        return n >= 8 and time.time() < ate

    def falhou(self, ip: str) -> None:
        n, ate = self.falhas.get(ip, (0, 0.0))
        if time.time() >= ate:
            n = 0 if n >= 8 else n
        self.falhas[ip] = (n + 1, time.time() + 300)

    def nova_sessao(self) -> str:
        agora = time.time()
        self.sessoes = {t: v for t, v in self.sessoes.items() if v > agora}
        token = secrets.token_urlsafe(32)
        self.sessoes[token] = agora + SESSAO_SEG
        return token

    def valida(self, token: str | None) -> bool:
        return bool(token) and self.sessoes.get(token, 0) > time.time()


# --------------------------------------------------------------------------- #
# Estado + broadcast
# --------------------------------------------------------------------------- #
class Display:
    """Guarda os dados de todas as telas e decide qual está no monitor."""

    def __init__(self) -> None:
        self.clients: dict[web.WebSocketResponse, str | None] = {}  # ws -> tipo da prévia
        self.logs: deque[dict[str, str]] = deque(maxlen=MAX_LOGS)
        self.status = "INICIANDO"
        self.last_update = "--:--:--"
        self.boot = datetime.now().strftime("%Y-%m-%d  %H:%M:%S")

        self.raw: dict[str, dict[str, Any]] = {}   # como recebido (para editar)
        self.data: dict[str, dict[str, Any]] = {}  # normalizado (para desenhar)
        self.rotacao: dict[str, Any] = json.loads(json.dumps(ROTACAO_PADRAO))
        self.fixo: str | None = None
        self.admin_store: dict[str, Any] = {}
        self._carregar()
        self.auth = Auth(self.admin_store)

        self.atual = self.fixo or "boas_vindas"
        self.erro: dict[str, Any] | None = None
        self.ultima_atividade = time.monotonic()
        self.rot_idx = -1
        self.rot_ate = 0.0

        self.dia = date.today()
        self.contadores = {"mensagens": 0, "erros": 0, "telas": 0}
        self.chamadas: deque[dict[str, str]] = deque(maxlen=8)

        self.sistema = Sistema()
        self.llm = LLM(LLM_URL)
        self.rede = Rede()
        self.kronos = Kronos()
        self.mesh = Mesh()
        self.firewall = Firewall()
        self.kuma = UptimeKuma()
        self._salvar_task: asyncio.Task | None = None

    # -------------------------- persistência ------------------------ #
    def _carregar(self) -> None:
        try:
            st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for tipo, raw in (st.get("raw") or {}).items():
            try:
                self._guardar(tipo, raw)
            except (ValueError, KeyError, TypeError) as exc:
                print(f"[hermes-web] dados salvos de '{tipo}' ignorados: {exc}", flush=True)
        if isinstance(st.get("rotacao"), dict):
            try:
                self.rotacao = self._valida_rotacao(st["rotacao"])
            except ValueError:
                pass
        if st.get("fixo") in SCREENS:
            self.fixo = st["fixo"]
        if isinstance(st.get("admin"), dict):
            self.admin_store.update(st["admin"])

    def _gravar(self) -> None:
        estado = {
            "versao": 1,
            "raw": {k: v for k, v in self.raw.items() if k not in TRANSITORIAS},
            "rotacao": self.rotacao, "fixo": self.fixo, "admin": self.admin_store,
        }
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(estado, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE_FILE)

    def salvar(self) -> None:
        """Grava em até 1 s, juntando mudanças seguidas."""
        if self._salvar_task and not self._salvar_task.done():
            return

        async def depois() -> None:
            await asyncio.sleep(1)
            try:
                self._gravar()
            except OSError as exc:
                await self.log("ERRO", f"Não consegui salvar o estado: {exc}")

        self._salvar_task = asyncio.ensure_future(depois())

    # ----------------------------- dados ---------------------------- #
    def _guardar(self, tipo: str, raw: Any) -> None:
        """Valida e guarda os dados de uma tela. Levanta ValueError."""
        if tipo not in SCREENS:
            raise ValueError(f"Tela desconhecida: '{tipo}'")
        if not isinstance(raw, dict):
            raise ValueError(f"{tipo}: 'dados' deve ser um objeto")
        if tipo == "markdown":
            norm = {"html": markdown_html(str(raw.get("conteudo", "")))}
        elif tipo == "boas_vindas":
            norm = {k: str(v) for k, v in raw.items() if isinstance(v, (str, int, float))}
            if "conteudo" in raw:
                norm = {"html": markdown_html(str(raw["conteudo"]))}
        else:
            norm = SCREENS[tipo]["norm"](raw)
        self.raw[tipo], self.data[tipo] = raw, norm

    def apagar(self, tipo: str) -> None:
        self.raw.pop(tipo, None)
        self.data.pop(tipo, None)

    def disponivel(self, tipo: str) -> bool:
        if tipo not in SCREENS:
            return False
        if tipo in TELAS_FW:
            return firewall_configurado()  # sem chave da API, fica fora do carrossel
        if tipo == "uptimekuma":
            return kuma_configurado()
        if tipo in HOSTS_ENV:
            return bool(self.host_de(tipo))  # sem endereço, fica fora do carrossel
        if SCREENS[tipo]["fonte"] in {"local", "composta"} or tipo in {"hermes", "avatar"}:
            return True
        return tipo in self.data

    def host_de(self, tipo: str) -> str:
        """Endereço do aparelho: o do gerenciamento vale mais que o do ambiente."""
        return (self.data.get(tipo) or {}).get("host") or HOSTS_ENV.get(tipo, "")

    def fotos(self) -> list[str]:
        try:
            arqs = sorted(MEDIA_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            return []
        return [p.name for p in arqs if _FOTO_RE.fullmatch(p.name)]

    # ----------------------------- telas ---------------------------- #
    def _dados(self, tipo: str) -> dict[str, Any]:
        d = self.data
        if tipo == "boas_vindas":
            w = dict(d.get("boas_vindas", {}))
            w.update(host=HOST, porta=str(PORT), versao=VERSION, boot=self.boot)
            return w
        if tipo == "llm":
            return {"llm": self.llm.data, "sistema": self.sistema.data}
        if tipo == "rede":
            disp = (d.get("rede") or {}).get("dispositivos", [])
            return {"dispositivos": self.rede.montar(disp), "sistema": self.sistema.data}
        if tipo in TELAS_FW:
            return self.firewall.montar(d.get("firewall") or {})
        if tipo == "uptimekuma":
            return self.kuma.montar(d.get("uptimekuma") or {})
        if tipo == "kronos":
            return self.kronos.montar()
        if tipo == "meshtastic":
            return self.mesh.montar((d.get("meshtastic") or {}).get("mostrar_mensagens", True))
        if tipo == "hermes":
            h = d.get("hermes") or {"tarefa": "", "origem": "", "status": "ocioso", "ferramentas": []}
            return {**h, "contadores": self.contadores, "chamadas": list(self.chamadas),
                    "logs": list(self.logs)[-14:]}
        if tipo == "avatar":
            return d.get("avatar") or {"estado": "ocioso", "fala": ""}
        if tipo == "ambiente":
            return {"clima": d.get("previsao_tempo"), "agenda": d.get("agenda"), "noticias": d.get("noticias")}
        if tipo == "mural":
            m = dict(d.get("mural") or {"wifi": {"ssid": "", "matriz": []}, "tocando": {}})
            m.update(fotos=["/media/fotos/" + f for f in self.fotos()][:12],
                     clima=d.get("previsao_tempo"), agenda=d.get("agenda"))
            return m
        return d.get(tipo, {})

    def montar(self, tipo: str) -> dict[str, Any]:
        """Monta a tela `tipo` (dict enviado ao browser)."""
        if tipo == "erro" and self.erro:
            return self.erro
        dados = self._dados(tipo)
        titulo = TITULOS.get(tipo, tipo.upper())
        if "html" in dados and tipo in {"markdown", "boas_vindas"}:
            return {"tipo": tipo, "view": "html", "titulo": titulo, "html": dados["html"], "classe": "markdown"}
        if tipo == "boas_vindas":
            return {"tipo": tipo, "view": "welcome", "titulo": titulo, "logo": MATRIXUI_LOGO_ASCII, "dados": dados}
        return {"tipo": tipo, "view": tipo, "titulo": titulo,
                "layout": "full" if tipo in FULL else "panel", "dados": dados}

    def snapshot(self, preview: str | None = None) -> dict[str, Any]:
        return {
            "kind": "snapshot",
            "screen": self.montar(preview or self.atual),
            "preview": bool(preview),
            "logs": list(self.logs),
            "status": self.status,
            "last_update": self.last_update,
            "config": {"rain": RAIN, "version": VERSION, "build": BUILD},
        }

    # --------------------------- broadcast -------------------------- #
    async def _send(self, ws: web.WebSocketResponse, msg: dict[str, Any]) -> None:
        try:
            await ws.send_str(json.dumps(msg, ensure_ascii=False))
        except (ConnectionError, RuntimeError):
            self.clients.pop(ws, None)

    async def broadcast(self, msg: dict[str, Any], so_monitor: bool = False) -> None:
        for ws, prev in list(self.clients.items()):
            if not (so_monitor and prev):
                await self._send(ws, msg)

    async def atualizar_telas(self, tipos: set[str], live: bool = False) -> None:
        """Reenvia as telas afetadas para o monitor e para as prévias abertas."""
        cache: dict[str, dict[str, Any]] = {}
        for ws, prev in list(self.clients.items()):
            tipo = prev or self.atual
            if tipo in tipos:
                if tipo not in cache:
                    cache[tipo] = self.montar(tipo)
                await self._send(ws, {"kind": "screen", "screen": cache[tipo], "live": live})

    async def mostrar(self, tipo: str) -> None:
        self.atual = tipo
        tela = self.montar(tipo)
        for ws, prev in list(self.clients.items()):
            if not prev:
                await self._send(ws, {"kind": "screen", "screen": tela})

    async def dados_mudaram(self, tipo: str) -> None:
        await self.atualizar_telas({tipo} | COMPOSTAS)
        self.salvar()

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

    # ----------------------- quem decide a tela ---------------------- #
    async def exibir_do_agente(self, tipo: str, forcar: bool = False) -> bool:
        """O agente pediu uma tela. Respeita a tela fixada (exceto alertas críticos)."""
        if self.fixo and not forcar and tipo != self.fixo:
            return False
        self.ultima_atividade = time.monotonic()
        await self.mostrar(tipo)
        return True

    def _contar(self, nome: str, ok: bool) -> None:
        if date.today() != self.dia:
            self.dia = date.today()
            self.contadores = {"mensagens": 0, "erros": 0, "telas": 0}
        self.contadores["mensagens"] += 1
        if not ok:
            self.contadores["erros"] += 1
        self.chamadas.append({"nome": nome, "hora": _now(), "status": "ok" if ok else "erro"})

    # ---------------------- protocolo NDJSON ------------------------ #
    async def processar(self, line: str) -> tuple[bool, str]:
        """Mesma semântica da TUI, mais as telas do modo web."""
        try:
            payload: Any = json.loads(line)
        except json.JSONDecodeError as exc:
            return False, f"JSON inválido: {exc}"
        if not isinstance(payload, dict):
            return False, "Payload não é um objeto JSON"

        acao = str(payload.get("acao", "update")).lower()
        tipo = str(payload.get("tipo", "markdown")).lower()
        log_msg = payload.get("log")
        try:
            ok, msg = await self._processar(acao, tipo, payload)
        except ValueError as exc:
            ok, msg = False, str(exc)
            self.erro = {"tipo": "erro", "view": "html", "titulo": "ERRO", "classe": "markdown",
                         "html": markdown_html(f"# Erro ao exibir `{tipo}`\n\n```\n{exc}\n```")}
            await self.exibir_do_agente("erro")
        self._contar(acao if acao not in {"update"} else tipo, ok)
        if self.atual == "hermes":
            await self.atualizar_telas({"hermes"})
        if log_msg:
            await self.log("AGENTE", str(log_msg))
        await self.mark_updated()
        return ok, msg

    async def _processar(self, acao: str, tipo: str, payload: dict[str, Any]) -> tuple[bool, str]:
        dados = payload.get("dados", {})
        if acao == "clear":
            await self.exibir_do_agente("boas_vindas")
            await self.log("INFO", "Painel limpo pelo agente.")
        elif acao == "set_welcome":
            if tipo == "boas_vindas":
                self._guardar("boas_vindas", dados if isinstance(dados, dict) else {})
            else:
                self._guardar("boas_vindas", {"conteudo": str(payload.get("conteudo", ""))})
            await self.dados_mudaram("boas_vindas")
            await self.exibir_do_agente("boas_vindas")
            await self.log("INFO", "Tela de boas-vindas personalizada pelo agente.")
        elif acao == "reset_welcome":
            self.apagar("boas_vindas")
            await self.dados_mudaram("boas_vindas")
            await self.exibir_do_agente("boas_vindas")
            await self.log("INFO", "Tela de boas-vindas restaurada para o padrão.")
        elif acao == "mostrar":
            if not self.disponivel(tipo):
                raise ValueError(f"A tela '{tipo}' não existe ou ainda não tem dados")
            if not await self.exibir_do_agente(tipo):
                return True, f"ok (tela '{self.fixo}' está fixada no gerenciamento)"
        elif acao == "update":
            if tipo == "markdown":
                if payload.get("conteudo") is None:
                    return True, "ok"
                dados = {"conteudo": str(payload["conteudo"])}
            if tipo not in SCREENS or tipo == "boas_vindas":
                raise ValueError(f"Tipo de renderização desconhecido: '{tipo}'")
            if payload.get("mesclar") and isinstance(dados, dict):
                dados = {**self.raw.get(tipo, {}), **dados}
            self._guardar(tipo, dados)
            await self.dados_mudaram(tipo)
            if payload.get("exibir", True):
                critico = tipo == "alerta" and self.data[tipo].get("nivel") == "critico"
                if not await self.exibir_do_agente(tipo, forcar=critico):
                    await self.log("INFO", f"'{tipo}' atualizada (tela '{self.fixo}' fixada)")
                    return True, f"ok (dados guardados; tela '{self.fixo}' está fixada)"
            if tipo != "markdown":
                await self.log("AGENTE", f"Tela atualizada: {tipo}")
        else:
            raise ValueError(f"Ação desconhecida: '{acao}'")
        return True, "ok"

    # --------------------------- carrossel -------------------------- #
    @staticmethod
    def _valida_rotacao(r: dict[str, Any]) -> dict[str, Any]:
        itens = []
        for it in r.get("itens") or []:
            if not isinstance(it, dict) or it.get("tipo") not in SCREENS:
                raise ValueError(f"carrossel: tela inválida {it!r}")
            seg = int(it.get("segundos") or 20)
            itens.append({"tipo": it["tipo"], "segundos": max(5, min(3600, seg))})
        return {"ativo": bool(r.get("ativo")), "ocioso_seg": max(10, min(86400, int(r.get("ocioso_seg") or 180))),
                "itens": itens}

    async def tick_rotacao(self) -> None:
        r = self.rotacao
        if self.fixo:
            if self.atual != self.fixo:
                await self.mostrar(self.fixo)
            return
        agora = time.monotonic()
        if not r["ativo"] or not r["itens"] or agora - self.ultima_atividade < r["ocioso_seg"]:
            self.rot_ate = 0.0
            return
        if agora < self.rot_ate:
            return
        n = len(r["itens"])
        for passo in range(1, n + 1):
            it = r["itens"][(self.rot_idx + passo) % n]
            if self.disponivel(it["tipo"]):
                self.rot_idx = (self.rot_idx + passo) % n
                self.rot_ate = agora + it["segundos"]
                if it["tipo"] != self.atual:
                    await self.mostrar(it["tipo"])
                return
        self.rot_ate = agora + 30

    # ---------------------------- coletas --------------------------- #
    async def loop_coleta(self) -> None:
        timeout = aiohttp.ClientTimeout(total=2)
        async with aiohttp.ClientSession(timeout=timeout) as s:
            while True:
                self.sistema.coletar()
                await self.llm.coletar(s)
                await self.atualizar_telas(LIVE, live=True)
                await asyncio.sleep(4)

    async def loop_rede(self) -> None:
        while True:
            disp = (self.data.get("rede") or {}).get("dispositivos", [])
            if disp:
                await self.rede.coletar(disp)
                await self.atualizar_telas({"rede"}, live=True)
            await asyncio.sleep(30)

    async def loop_kronos(self) -> None:
        timeout = aiohttp.ClientTimeout(total=4)
        async with aiohttp.ClientSession(timeout=timeout) as s:
            while True:
                await self.kronos.coletar(s, self.host_de("kronos"))
                await asyncio.sleep(10)

    async def loop_mesh(self) -> None:
        while True:
            self.mesh.configurar(self.host_de("meshtastic"))  # acompanha mudanças no gerenciamento
            await asyncio.sleep(2)

    async def loop_rotacao(self) -> None:
        while True:
            try:
                await self.tick_rotacao()
            except Exception as exc:  # noqa: BLE001 - o loop não pode morrer
                print(f"[hermes-web] carrossel: {exc!r}", flush=True)
            await asyncio.sleep(1)

    # ------------------------- gerenciamento ------------------------- #
    def estado_admin(self) -> dict[str, Any]:
        telas = [{"tipo": t, "label": v["label"], "fonte": v["fonte"], "disponivel": self.disponivel(t),
                  "tem_dados": t in self.raw, "raw": self.raw.get(t), "exemplo": v["exemplo"]}
                 for t, v in SCREENS.items() if t not in {"markdown"} or t in self.raw]
        sis = {k: v for k, v in self.sistema.data.items() if k != "hist_cpu"}
        llm = {k: v for k, v in self.llm.data.items() if k != "hist_tps"}
        return {
            "versao": VERSION, "atual": self.atual, "fixo": self.fixo, "rotacao": self.rotacao,
            "ocioso_ha": int(time.monotonic() - self.ultima_atividade),
            "status": self.status, "logs": list(self.logs)[-60:], "telas": telas,
            "sistema": sis, "llm": llm, "fotos": self.fotos(), "senha_fixa": self.auth.fixa,
            "contadores": self.contadores, "monitores": sum(1 for p in self.clients.values() if not p),
        }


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
                    resp = (json.dumps({"status": "ok", "message": msg}, ensure_ascii=False) + "\n").encode()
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
# Servidor HTTP: monitor, prévias e gerenciamento
# --------------------------------------------------------------------------- #
COOKIE = "hermes_admin"


def make_app(display: Display) -> web.Application:
    auth = display.auth

    def _json_erro(msg: str, status: int = 400) -> web.Response:
        return web.json_response({"ok": False, "erro": msg}, status=status)

    async def _corpo(request: web.Request) -> dict[str, Any]:
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise web.HTTPBadRequest(text="JSON inválido") from None
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(text="esperado um objeto JSON")
        return body

    # ---------------------------- monitor --------------------------- #
    async def index(_request: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    async def ws_handler(request: web.Request) -> web.WebSocketResponse:
        preview = request.query.get("preview")
        preview = preview if preview in SCREENS else None
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        display.clients[ws] = preview
        try:
            await ws.send_str(json.dumps(display.snapshot(preview), ensure_ascii=False))
            async for msg in ws:  # o browser não envia nada; só mantém a conexão
                if msg.type == WSMsgType.ERROR:
                    break
        finally:
            display.clients.pop(ws, None)
        return ws

    async def media(request: web.Request) -> web.StreamResponse:
        nome = request.match_info["nome"]
        caminho = MEDIA_DIR / nome
        if not _FOTO_RE.fullmatch(nome) or not caminho.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(caminho, headers={"Cache-Control": "max-age=86400"})

    # ------------------------- gerenciamento ------------------------ #
    async def admin_page(_request: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC_DIR / "admin.html", headers={"Cache-Control": "no-cache"})

    async def login(request: web.Request) -> web.Response:
        ip = request.remote or "?"
        if auth.bloqueado(ip):
            return _json_erro("Muitas tentativas. Espere 5 minutos.", 429)
        body = await _corpo(request)
        if not auth.confere(str(body.get("senha", ""))):
            auth.falhou(ip)
            await asyncio.sleep(1)
            await display.log("ERRO", f"Senha errada no gerenciamento ({ip})")
            return _json_erro("Senha incorreta.", 401)
        auth.falhas.pop(ip, None)
        resp = web.json_response({"ok": True})
        resp.set_cookie(COOKIE, auth.nova_sessao(), max_age=SESSAO_SEG, httponly=True,
                        samesite="Strict", path="/")
        await display.log("INFO", f"Gerenciamento: login de {ip}")
        return resp

    async def logout(request: web.Request) -> web.Response:
        auth.sessoes.pop(request.cookies.get(COOKIE, ""), None)
        resp = web.json_response({"ok": True})
        resp.del_cookie(COOKIE, path="/")
        return resp

    async def estado(_request: web.Request) -> web.Response:
        return web.json_response(display.estado_admin())

    async def mostrar(request: web.Request) -> web.Response:
        tipo = str((await _corpo(request)).get("tipo", ""))
        if not display.disponivel(tipo):
            return _json_erro(f"A tela '{tipo}' não existe ou ainda não tem dados.")
        display.ultima_atividade = time.monotonic()
        if display.fixo and display.fixo != tipo:
            display.fixo = None
            display.salvar()
        await display.mostrar(tipo)
        await display.log("INFO", f"Gerenciamento: mostrando '{SCREENS[tipo]['label']}'")
        return web.json_response({"ok": True})

    async def fixar(request: web.Request) -> web.Response:
        tipo = (await _corpo(request)).get("tipo")
        if tipo is not None and not display.disponivel(str(tipo)):
            return _json_erro(f"A tela '{tipo}' não existe ou ainda não tem dados.")
        display.fixo = tipo
        display.ultima_atividade = time.monotonic()
        display.salvar()
        if tipo:
            await display.mostrar(tipo)
            await display.log("INFO", f"Gerenciamento: tela fixada em '{SCREENS[tipo]['label']}'")
        else:
            await display.log("INFO", "Gerenciamento: modo automático")
        return web.json_response({"ok": True})

    async def rotacao(request: web.Request) -> web.Response:
        try:
            display.rotacao = display._valida_rotacao(await _corpo(request))
        except (ValueError, TypeError) as exc:
            return _json_erro(str(exc))
        display.rot_idx, display.rot_ate = -1, 0.0
        display.salvar()
        await display.log("INFO", "Gerenciamento: carrossel atualizado")
        return web.json_response({"ok": True, "rotacao": display.rotacao})

    async def tela_put(request: web.Request) -> web.Response:
        tipo = request.match_info["tipo"]
        body = await _corpo(request)
        try:
            display._guardar(tipo, body.get("dados"))
        except (ValueError, TypeError) as exc:
            return _json_erro(str(exc))
        await display.dados_mudaram(tipo)
        if body.get("mostrar"):
            display.ultima_atividade = time.monotonic()
            if display.fixo and display.fixo != tipo:
                display.fixo = None
            await display.mostrar(tipo)
        await display.log("INFO", f"Gerenciamento: dados de '{SCREENS[tipo]['label']}' salvos")
        return web.json_response({"ok": True})

    async def tela_delete(request: web.Request) -> web.Response:
        tipo = request.match_info["tipo"]
        display.apagar(tipo)
        await display.dados_mudaram(tipo)
        if display.atual == tipo and not display.disponivel(tipo):
            display.fixo = None if display.fixo == tipo else display.fixo
            await display.mostrar("boas_vindas")
        await display.log("INFO", f"Gerenciamento: dados de '{tipo}' apagados")
        return web.json_response({"ok": True})

    async def foto_post(request: web.Request) -> web.Response:
        if len(display.fotos()) >= MAX_FOTOS:
            return _json_erro(f"Limite de {MAX_FOTOS} fotos. Apague alguma antes.")
        reader = await request.multipart()
        campo = await reader.next()
        if campo is None or getattr(campo, "name", None) != "foto":
            return _json_erro("Envie o arquivo no campo 'foto'.")
        dados = bytearray()
        while chunk := await campo.read_chunk(65536):
            dados += chunk
            if len(dados) > MAX_FOTO_BYTES:
                return _json_erro("Foto maior que 10 MB.")
        ext = _foto_ext(bytes(dados[:16]))
        if not ext:
            return _json_erro("Formato não suportado (use JPG, PNG ou WebP).")
        MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        nome = f"{secrets.token_hex(8)}.{ext}"
        (MEDIA_DIR / nome).write_bytes(dados)
        await display.atualizar_telas({"mural"})
        await display.log("INFO", "Gerenciamento: foto adicionada ao mural")
        return web.json_response({"ok": True, "nome": nome})

    async def foto_delete(request: web.Request) -> web.Response:
        nome = request.match_info["nome"]
        if not _FOTO_RE.fullmatch(nome):
            raise web.HTTPNotFound()
        (MEDIA_DIR / nome).unlink(missing_ok=True)
        await display.atualizar_telas({"mural"})
        return web.json_response({"ok": True})

    async def recarregar(_request: web.Request) -> web.Response:
        await display.broadcast({"kind": "reload"}, so_monitor=True)
        await display.log("INFO", "Gerenciamento: tela do monitor recarregada")
        return web.json_response({"ok": True})

    async def reiniciar(_request: web.Request) -> web.Response:
        await display.log("INFO", "Gerenciamento: reiniciando o web display")
        try:
            display._gravar()
        except OSError:
            pass
        # O kiosk.sh roda o display num loop: ao sair, ele sobe de novo em ~2 s.
        asyncio.get_running_loop().call_later(0.5, os._exit, 0)
        return web.json_response({"ok": True})

    async def senha(request: web.Request) -> web.Response:
        if auth.fixa:
            return _json_erro("A senha é definida por HERMES_ADMIN_PASSWORD; troque-a lá.")
        body = await _corpo(request)
        if not auth.confere(str(body.get("atual", ""))):
            return _json_erro("Senha atual incorreta.", 401)
        nova = str(body.get("nova", ""))
        if len(nova) < 8:
            return _json_erro("A nova senha precisa ter pelo menos 8 caracteres.")
        auth.senha_inicial = None
        auth.definir(nova)
        token = request.cookies.get(COOKIE, "")
        auth.sessoes = {token: auth.sessoes.get(token, 0)}  # derruba as outras sessões
        display.salvar()
        await display.log("INFO", "Gerenciamento: senha alterada")
        return web.json_response({"ok": True})

    # -------------------------- middlewares ------------------------- #
    publicas = {"/admin/api/login"}

    @web.middleware
    async def proteger_admin(request: web.Request, handler):
        if request.path.startswith("/admin/api/"):
            if request.method != "GET" and request.headers.get("X-Hermes-Admin") != "1":
                return _json_erro("Cabeçalho X-Hermes-Admin ausente.", 403)
            if request.path not in publicas and not auth.valida(request.cookies.get(COOKIE)):
                return _json_erro("Faça login.", 401)
        return await handler(request)

    @web.middleware
    async def security_headers(request: web.Request, handler):
        try:
            resp = await handler(request)
        except web.HTTPException as exc:
            resp = exc
            if request.path.startswith("/admin/api/") and exc.status >= 400:
                resp = _json_erro(exc.text or exc.reason, exc.status)
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'self'; form-action 'self'",
        )
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.path.startswith("/admin"):
            resp.headers.setdefault("Cache-Control", "no-store")
        elif request.path.startswith("/static/"):
            resp.headers.setdefault("Cache-Control", "no-cache")  # revalida após atualizar o projeto
        if isinstance(resp, web.HTTPException):
            raise resp
        return resp

    app = web.Application(middlewares=[security_headers, proteger_admin], client_max_size=MAX_FOTO_BYTES + 65536)
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/media/fotos/{nome}", media)
    app.router.add_static("/static/", STATIC_DIR)
    app.router.add_get("/admin", admin_page)
    app.router.add_get("/admin/", admin_page)
    app.router.add_post("/admin/api/login", login)
    app.router.add_post("/admin/api/logout", logout)
    app.router.add_get("/admin/api/estado", estado)
    app.router.add_post("/admin/api/mostrar", mostrar)
    app.router.add_post("/admin/api/fixar", fixar)
    app.router.add_put("/admin/api/rotacao", rotacao)
    app.router.add_put("/admin/api/telas/{tipo}", tela_put)
    app.router.add_delete("/admin/api/telas/{tipo}", tela_delete)
    app.router.add_post("/admin/api/fotos", foto_post)
    app.router.add_delete("/admin/api/fotos/{nome}", foto_delete)
    app.router.add_post("/admin/api/recarregar", recarregar)
    app.router.add_post("/admin/api/reiniciar", reiniciar)
    app.router.add_put("/admin/api/senha", senha)
    return app


async def run() -> None:
    display = Display()

    runner = web.AppRunner(make_app(display), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, WEB_HOST, WEB_PORT).start()
    print(f"[hermes-web] página em http://{WEB_HOST}:{WEB_PORT}/  ·  gerenciamento em /admin", flush=True)

    tarefas = [asyncio.ensure_future(c) for c in
               (display.loop_coleta(), display.loop_rede(), display.loop_rotacao(),
                display.loop_kronos(), display.loop_mesh(),
                display.firewall.rodar(lambda: display.data.get("firewall") or {},
                                       lambda tipos: display.atualizar_telas(tipos, live=True)),
                display.kuma.rodar(lambda tipos: display.atualizar_telas(tipos, live=True)))]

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
    if display.auth.senha_inicial:
        await display.log("INFO", f"Senha inicial do gerenciamento em {display.auth.senha_inicial}")
    await display.set_status("ONLINE")
    display.salvar()
    try:
        async with server:
            await server.serve_forever()
    finally:
        for t in tarefas:
            t.cancel()
        display.mesh.parar()
        await runner.cleanup()


def main() -> None:
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
