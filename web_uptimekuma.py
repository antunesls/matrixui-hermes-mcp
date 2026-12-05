"""Tela do Uptime Kuma no modo web: lê o /metrics (formato Prometheus) com uma API key.

A chave fica em ``~/.config/hermes/uptimekuma.json`` (modo 0600, fora do estado do
web display e fora do git)::

    {"url": "http://10.100.100.50:31050", "key": "uk1_..."}

O /metrics só lê: status, tempo de resposta, uptime e validade do certificado de
cada monitor. Monitores pausados não aparecem nele. As URLs dos monitores nunca
vão para o browser: só o nome do host.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections import deque
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit

import aiohttp

from web_screens import SCREENS, TITULOS

CONF_FILE = Path(os.getenv("HERMES_UPTIMEKUMA_CONF", Path.home() / ".config" / "hermes" / "uptimekuma.json"))
TELA = "uptimekuma"
INTERVALO_S = 20
HIST_PONTOS = 45  # 15 min de tempo de resposta por monitor

_URL_RE = re.compile(r"https?://[A-Za-z0-9.\-]{1,253}(:\d{1,5})?")
_CHAVE_RE = re.compile(r"uk\d+_[A-Za-z0-9_\-]{8,200}")
_LINHA_RE = re.compile(r"^(monitor_[a-z_]+)\{(.*)\}\s+(\S+)$")
_ROTULO_RE = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')
STATUS = {0: "fora", 1: "no_ar", 2: "pendente", 3: "manutencao"}


# --------------------------------------------------------------------------- #
# Configuração
# --------------------------------------------------------------------------- #
def ler_conf() -> dict[str, Any]:
    try:
        conf = json.loads(CONF_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return conf if isinstance(conf, dict) else {}


def gravar_conf(conf: dict[str, Any]) -> None:
    CONF_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONF_FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(conf, f, indent=1)
    os.replace(tmp, CONF_FILE)


def configurado(conf: dict[str, Any] | None = None) -> bool:
    conf = ler_conf() if conf is None else conf
    return bool(conf.get("url") and conf.get("key"))


def n_uptimekuma(d: dict[str, Any]) -> dict[str, Any]:
    """Configuração da tela. A chave sai de `d` (o dado bruto guardado no estado)
    e vai só para o arquivo de credenciais."""
    key = str(d.pop("key", "") or "").strip()
    url = str(d.get("url") or "").strip().rstrip("/")
    if url.endswith("/dashboard"):
        url = url[: -len("/dashboard")]
    if url and not _URL_RE.fullmatch(url):
        raise ValueError("uptimekuma: endereço inválido (use http://IP:porta)")
    if key and not _CHAVE_RE.fullmatch(key):
        raise ValueError("uptimekuma: a chave da API deve começar com uk1_")
    conf = ler_conf()
    novo = dict(conf)
    if url:
        novo["url"] = url
    if key:
        novo["key"] = key
    if novo != conf:
        gravar_conf(novo)

    ocultar = d.get("ocultar") or []
    if isinstance(ocultar, str):
        ocultar = ocultar.splitlines()
    if not isinstance(ocultar, list):
        raise ValueError("uptimekuma: 'ocultar' deve ser uma lista de nomes")
    try:
        aviso = int(d.get("cert_aviso_dias") or 14)
    except (TypeError, ValueError):
        raise ValueError("uptimekuma: 'cert_aviso_dias' deve ser um número") from None
    return {"url": novo.get("url", ""), "titulo": str(d.get("titulo") or "")[:40],
            "ocultar": [str(n).strip()[:80] for n in ocultar if str(n).strip()][:60],
            "cert_aviso_dias": max(1, min(aviso, 90))}


def registrar() -> None:
    SCREENS[TELA] = {"label": "Uptime Kuma", "fonte": "local", "norm": n_uptimekuma,
                     "exemplo": {"url": "http://10.100.100.50:31050", "titulo": "", "ocultar": [],
                                 "cert_aviso_dias": 14}}
    TITULOS[TELA] = "UPTIME KUMA"


registrar()


# --------------------------------------------------------------------------- #
# Coleta
# --------------------------------------------------------------------------- #
def _host(rot: dict[str, str]) -> str:
    """Só o nome do host: a URL pode ter caminho, usuário ou token."""
    h = rot.get("monitor_hostname", "")
    if h and h != "null":
        return h[:60]
    try:
        return (urlsplit(rot.get("monitor_url", "")).hostname or "")[:60]
    except ValueError:
        return ""


def parse_metrics(texto: str) -> dict[str, dict[str, Any]]:
    """Agrupa as séries do /metrics por monitor."""
    mons: dict[str, dict[str, Any]] = {}
    for linha in texto.splitlines():
        m = _LINHA_RE.match(linha)
        if not m:
            continue
        nome, rotulos, valor = m.groups()
        rot = dict(_ROTULO_RE.findall(rotulos))
        mid = rot.get("monitor_id")
        if not mid:
            continue
        try:
            v = float(valor)
        except ValueError:
            continue
        mon = mons.setdefault(mid, {"id": mid, "nome": rot.get("monitor_name", "").strip()[:60],
                                    "tipo": rot.get("monitor_type", ""), "host": _host(rot)})
        janela = rot.get("window")
        if nome == "monitor_status":
            mon["status"] = int(v)
        elif nome == "monitor_response_time":
            mon["ms"] = None if v < 0 else round(v, 1)
        elif nome == "monitor_cert_days_remaining":
            mon["cert_dias"] = int(v)
        elif nome == "monitor_cert_is_valid":
            mon["cert_ok"] = v == 1
        elif nome == "monitor_uptime_ratio" and janela in {"1d", "30d"}:
            mon["uptime_" + janela] = round(v * 100, 2)
    return mons


class UptimeKuma:
    def __init__(self) -> None:
        self.estado = "sem_config"
        self.erro = ""
        self.ok_em: float | None = None
        self.monitores: dict[str, dict[str, Any]] = {}
        self.hist: dict[str, deque] = {}
        self.fora_desde: dict[str, float] = {}

    def _receber(self, mons: dict[str, dict[str, Any]]) -> None:
        agora = time.time()
        for mid, m in mons.items():
            self.hist.setdefault(mid, deque(maxlen=HIST_PONTOS)).append(m.get("ms"))
            if m.get("status") == 0:
                self.fora_desde.setdefault(mid, agora)
            else:
                self.fora_desde.pop(mid, None)
        for mid in set(self.hist) - set(mons):  # apagado ou pausado
            self.hist.pop(mid, None)
            self.fora_desde.pop(mid, None)
        self.monitores = mons

    async def rodar(self, avisar: Callable[[set[str]], Awaitable[None]]) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            while True:
                conf = ler_conf()
                if not configurado(conf):
                    self.estado, self.erro = "sem_config", ""
                else:
                    try:
                        async with s.get(conf["url"] + "/metrics",
                                         auth=aiohttp.BasicAuth("", conf["key"])) as r:
                            if r.status == 401:
                                raise PermissionError
                            r.raise_for_status()
                            self._receber(parse_metrics(await r.text()))
                        self.estado, self.erro, self.ok_em = "ok", "", time.time()
                    except PermissionError:
                        self.estado, self.erro = "erro", "O Uptime Kuma recusou a chave (apagada ou desabilitada?)."
                    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as exc:
                        self.estado = "erro"
                        self.erro = f"Sem resposta do Uptime Kuma ({type(exc).__name__})."
                    except Exception as exc:  # noqa: BLE001 - o loop não pode morrer
                        self.estado, self.erro = "erro", f"Erro inesperado: {exc!r}"[:200]
                await avisar({TELA})
                await asyncio.sleep(INTERVALO_S)

    def montar(self, cfg: dict[str, Any]) -> dict[str, Any]:
        base = {"estado": self.estado, "erro": self.erro, "titulo": cfg.get("titulo") or "",
                "url": cfg.get("url") or ler_conf().get("url", ""),
                "ha_s": round(time.time() - self.ok_em) if self.ok_em else None}
        if self.estado != "ok" and not self.monitores:
            return base
        ocultar = {n.lower() for n in cfg.get("ocultar") or []}
        aviso = int(cfg.get("cert_aviso_dias") or 14)
        agora = time.time()
        lista = []
        for mid, m in self.monitores.items():
            if m.get("tipo") == "group" or m["nome"].lower() in ocultar or "status" not in m:
                continue
            st = STATUS.get(m["status"], "pendente")
            cert = m.get("cert_dias")
            lista.append({"nome": m["nome"], "tipo": m["tipo"], "host": m["host"], "status": st,
                          "ms": m.get("ms"), "uptime_1d": m.get("uptime_1d"), "uptime_30d": m.get("uptime_30d"),
                          "cert_dias": cert, "cert_aviso": cert is not None and cert <= aviso,
                          "fora_s": round(agora - self.fora_desde[mid]) if mid in self.fora_desde else None,
                          "hist": [v for v in self.hist.get(mid, []) if v is not None]})
        ordem = {"fora": 0, "pendente": 1, "manutencao": 2, "no_ar": 3}
        lista.sort(key=lambda x: (ordem[x["status"]], x["nome"].lower()))
        cont = {k: sum(1 for x in lista if x["status"] == k) for k in ordem}
        return {**base, "monitores": lista, "contagem": cont,
                "certs": sum(1 for x in lista if x["cert_aviso"]), "cert_aviso_dias": aviso}
