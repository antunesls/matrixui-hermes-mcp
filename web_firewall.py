"""Telas do firewall OPNsense no modo web: coleta pela API REST, somente leitura.

A chave da API fica em ``~/.config/hermes/opnsense.json`` (modo 0600, fora do
estado do web display e fora do git)::

    {"url": "https://10.100.100.1", "key": "...", "secret": "...", "verificar_tls": false}

Com ``verificar_tls`` falso (certificado autoassinado), o certificado visto na
primeira conexão é guardado (``fingerprint``) e conferido nas seguintes: se ele
mudar, a coleta para até alguém confirmar no gerenciamento.

Endpoints usados (o usuário da chave só precisa das permissões correspondentes):
    /api/diagnostics/traffic/interface      tráfego por interface
    /api/diagnostics/traffic/top/<ifs>      quem mais usa a rede
    /api/diagnostics/activity/get_activity  CPU, memória, uptime, processos
    /api/diagnostics/firewall/pf_states     estados
    /api/diagnostics/firewall/pf_statistics/info
    /api/diagnostics/firewall/log           bloqueios (regras com log ligado)
    /api/dhcpv4/leases/searchLease          dispositivos
    /api/openvpn/service/search_sessions    VPN
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import ssl
import time
from collections import Counter, deque
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit

import aiohttp

from web_screens import SCREENS, TITULOS

CONF_FILE = Path(os.getenv("HERMES_OPNSENSE_CONF", Path.home() / ".config" / "hermes" / "opnsense.json"))
MACS_FILE = CONF_FILE.with_name("opnsense-macs.json")

TELAS_FW: tuple[str, ...] = ("firewall", "fw_seguranca", "fw_trafego", "fw_parede")

_URL_RE = re.compile(r"https://[A-Za-z0-9.\-]{1,253}(:\d{1,5})?")
_CHAVE_RE = re.compile(r"[A-Za-z0-9+/=]{16,256}")
_IFACE_RE = re.compile(r"[A-Za-z0-9_.\-]{1,32}")

RAPIDO_S, LOG_S, TOP_S, LENTO_S = 5, 15, 30, 60
HIST_PASSO_S, HIST_PONTOS = 30, 120  # 1 ponto a cada 30 s, 1 hora

PORTAS = {"21": "FTP", "22": "SSH", "23": "Telnet", "25": "SMTP", "53": "DNS", "67": "DHCP", "80": "HTTP",
          "123": "NTP", "137": "NetBIOS", "443": "HTTPS", "445": "SMB", "1900": "SSDP", "3389": "RDP",
          "5353": "mDNS", "5900": "VNC", "8080": "HTTP-alt", "8443": "HTTPS-alt"}


# --------------------------------------------------------------------------- #
# Configuração (arquivo de credenciais)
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
    return all(conf.get(k) for k in ("url", "key", "secret"))


def n_firewall(d: dict[str, Any]) -> dict[str, Any]:
    """Configuração da tela. A chave e o segredo saem de `d` (que é o dado bruto
    guardado no estado) e vão só para o arquivo de credenciais."""
    key = str(d.pop("key", "") or "").strip()
    secret = str(d.pop("secret", "") or "").strip()
    renovar = bool(d.pop("renovar_certificado", False))
    url = str(d.get("url") or "").strip().rstrip("/")
    if url and not _URL_RE.fullmatch(url):
        raise ValueError("firewall: endereço inválido (use https://IP ou https://nome)")
    for nome, v in (("chave", key), ("segredo", secret)):
        if v and not _CHAVE_RE.fullmatch(v):
            raise ValueError(f"firewall: {nome} da API em formato inesperado")

    conf = ler_conf()
    novo = dict(conf)
    if url and url != conf.get("url"):
        novo["url"] = url
        novo.pop("fingerprint", None)  # outro aparelho, outro certificado
    if key:
        novo["key"] = key
    if secret:
        novo["secret"] = secret
    if "verificar_tls" in d:
        novo["verificar_tls"] = bool(d["verificar_tls"])
    if renovar:
        novo.pop("fingerprint", None)
    if novo != conf:
        gravar_conf(novo)

    def nomes(campo: str) -> list[str]:
        v = d.get(campo) or []
        if isinstance(v, str):
            v = [p.strip() for p in v.replace("\n", ",").split(",")]
        if not isinstance(v, list):
            raise ValueError(f"firewall: '{campo}' deve ser uma lista de interfaces")
        out = [str(p).strip() for p in v if str(p).strip()]
        for p in out:
            if not _IFACE_RE.fullmatch(p):
                raise ValueError(f"firewall: interface inválida em '{campo}': {p!r}")
        return out[:6]

    return {"url": novo.get("url", ""), "nome": str(d.get("nome") or "")[:40],
            "verificar_tls": bool(novo.get("verificar_tls", False)),
            "interfaces_top": nomes("interfaces_top")[:4], "wans": nomes("wans")}


def n_vazio(_d: dict[str, Any]) -> dict[str, Any]:
    return {}


def registrar() -> None:
    """Põe as quatro telas no catálogo (labels, normalizadores e títulos)."""
    SCREENS["firewall"] = {"label": "Firewall · visão geral", "fonte": "local", "norm": n_firewall,
                           "exemplo": {"url": "https://10.100.100.1", "nome": "firewall",
                                       "interfaces_top": ["LAN", "IoT"], "wans": []}}
    SCREENS["fw_seguranca"] = {"label": "Firewall · segurança", "fonte": "local", "norm": n_vazio, "exemplo": {}}
    SCREENS["fw_trafego"] = {"label": "Firewall · tráfego e dispositivos", "fonte": "local", "norm": n_vazio,
                             "exemplo": {}}
    SCREENS["fw_parede"] = {"label": "Firewall · painel de parede", "fonte": "local", "norm": n_vazio, "exemplo": {}}
    TITULOS.update(firewall="FIREWALL", fw_seguranca="FIREWALL · SEGURANÇA",
                   fw_trafego="FIREWALL · TRÁFEGO", fw_parede="FIREWALL")


registrar()


# --------------------------------------------------------------------------- #
# Leitura dos dados
# --------------------------------------------------------------------------- #
def _int(v: Any) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _float(v: Any) -> float | None:
    try:
        f = float(str(v).rstrip("%"))
    except (TypeError, ValueError):
        return None
    return f if f == f else None


_UNID = {"K": 1 / 1024, "M": 1, "G": 1024, "T": 1024 * 1024}


def parse_top(headers: list[str], detalhes: list[dict[str, Any]]) -> dict[str, Any]:
    """Cabeçalho e processos do `top` do FreeBSD (get_activity)."""
    out: dict[str, Any] = {}
    for linha in headers:
        if m := re.search(r"load averages?:\s*([\d.]+),\s*([\d.]+),\s*([\d.]+)", linha):
            out["load"] = [float(x) for x in m.groups()]
        if m := re.search(r"\bup (?:(\d+)\+)?(\d+):(\d+):(\d+)", linha):
            d, hh, mm, ss = (int(x or 0) for x in m.groups())
            out["uptime_s"] = ((d * 24 + hh) * 60 + mm) * 60 + ss
        if linha.startswith("CPU:") and (m := re.search(r"([\d.]+)% idle", linha)):
            out["cpu"] = round(100 - float(m.group(1)), 1)
        if linha.startswith("Mem:"):
            mem = {nome: float(n) * _UNID[u] for n, u, nome in re.findall(r"([\d.]+)([KMGT])\s+(\w+)", linha)}
            usado = sum(mem.get(k, 0) for k in ("Active", "Wired", "Laundry"))
            total = usado + mem.get("Inact", 0) + mem.get("Free", 0)
            if total:
                out["mem"] = {"pct": round(usado / total * 100, 1), "usado_gb": round(usado / 1024, 1),
                              "total_gb": round(total / 1024, 1)}
    nucleos: dict[int, float] = {}
    procs = []
    for p in detalhes:
        cmd = str(p.get("COMMAND", ""))
        wcpu = _float(p.get("WCPU")) or 0.0
        if m := re.match(r"\[idle\{idle: cpu(\d+)\}\]", cmd):
            nucleos[int(m.group(1))] = round(max(0.0, 100 - wcpu), 1)
        elif not cmd.startswith("[idle"):
            procs.append({"nome": cmd.strip("[]")[:36], "cpu": wcpu, "mem": str(p.get("RES", ""))})
    if nucleos:
        out["nucleos"] = [nucleos[i] for i in sorted(nucleos)]
        out["cpu"] = round(sum(out["nucleos"]) / len(nucleos), 1)
    procs.sort(key=lambda x: x["cpu"], reverse=True)
    out["processos"] = procs[:6]
    return out


def _ts(v: str) -> float | None:
    try:
        return datetime.fromisoformat(v).timestamp()
    except (TypeError, ValueError):
        return None


class Firewall:
    """Coleta e guarda o estado do firewall; `montar()` entrega o que as telas usam."""

    def __init__(self) -> None:
        self._zerar()

    def _zerar(self) -> None:
        self.estado = "sem_config"
        self.erro = ""
        self.ok_em: float | None = None
        self.host = ""
        self.sistema: dict[str, Any] = {}
        self.pf: dict[str, Any] = {}
        self.ifaces: dict[str, dict[str, Any]] = {}  # chave (lan, opt1...) -> nome, device, wan, taxas
        self._ant: dict[str, tuple[float, int, int]] = {}
        self._hist_ant: dict[str, tuple[float, int, int]] = {}
        self.hist: dict[str, deque] = {}
        self._dia: dict[str, tuple[str, int, int]] = {}
        self.pico: dict[str, tuple[str, float]] = {}
        self.visto: dict[str, float] = {}
        self.sem_permissao: set[str] = set()
        # segurança
        self._digests: deque[str] = deque(maxlen=6000)
        self._digests_set: set[str] = set()
        self.bloqueios: deque[dict[str, Any]] = deque(maxlen=4000)  # última hora
        self.bloq_hoje: tuple[str, int] = ("", 0)
        # dispositivos e tráfego
        self.leases: list[dict[str, Any]] = []
        self.nomes_ip: dict[str, str] = {}
        self.novos: list[dict[str, Any]] = []
        self.vpn: list[dict[str, Any]] = []
        self.top: list[dict[str, Any]] = []
        self.top_ifaces: list[str] = []
        self.top_em: float | None = None
        self.extra: dict[str, Any] = {}  # temperatura, disco, versão, atualização
        self.gateways: list[dict[str, Any]] | None = None  # None = sem permissão ou sem leitura
        self._top_task: asyncio.Task | None = None
        self._assinatura: tuple | None = None
        self._t = {"rapido": 0.0, "log": 0.0, "top": 0.0, "lento": 0.0}

    # ----------------------------- HTTP ----------------------------- #
    async def _ssl(self, conf: dict[str, Any]) -> Any:
        if conf.get("verificar_tls"):
            return None  # verificação normal
        fp = conf.get("fingerprint")
        if not fp:
            u = urlsplit(conf["url"])
            pem = await asyncio.to_thread(ssl.get_server_certificate, (u.hostname, u.port or 443), timeout=6)
            fp = sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
            novo = ler_conf()
            if novo.get("url") == conf["url"]:
                novo["fingerprint"] = fp
                gravar_conf(novo)
        return aiohttp.Fingerprint(bytes.fromhex(fp))

    async def _get(self, s: aiohttp.ClientSession, conf: dict[str, Any], tls: Any, caminho: str,
                   timeout: float = 10) -> Any:
        async with s.get(conf["url"] + caminho, ssl=tls, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
            if r.status in (401, 403):
                self.sem_permissao.add(caminho.split("?")[0])
                raise PermissionError(caminho)
            r.raise_for_status()
            self.sem_permissao.discard(caminho.split("?")[0])
            return await r.json(content_type=None)

    # ---------------------------- coletas --------------------------- #
    def _trafego(self, corpo: dict[str, Any], wans_cfg: list[str]) -> None:
        agora = _float(corpo.get("time")) or time.time()
        hoje = datetime.fromtimestamp(agora).strftime("%Y-%m-%d")
        wans_cfg_l = {w.lower() for w in wans_cfg}
        ifaces = {}
        for chave, i in (corpo.get("interfaces") or {}).items():
            if not isinstance(i, dict):
                continue
            nome, dev = str(i.get("name") or chave), str(i.get("device") or "")
            rx, tx = _int(i.get("bytes received")), _int(i.get("bytes transmitted"))
            wan = (nome.lower() in wans_cfg_l or chave.lower() in wans_cfg_l) if wans_cfg else (
                chave == "wan" or dev.startswith("pppoe") or nome.upper().startswith("WAN"))
            info = {"chave": chave, "nome": nome, "device": dev, "wan": wan, "rx": rx, "tx": tx,
                    "rx_mbps": None, "tx_mbps": None, "ativa": i.get("link state") == "2" or dev.startswith("pppoe")}
            if (ant := self._ant.get(chave)) and agora > ant[0] and rx >= ant[1] and tx >= ant[2]:
                dt = agora - ant[0]
                info["rx_mbps"] = round((rx - ant[1]) * 8 / dt / 1e6, 2)
                info["tx_mbps"] = round((tx - ant[2]) * 8 / dt / 1e6, 2)
                if rx > ant[1] or tx > ant[2]:
                    self.visto[chave] = agora
            self._ant[chave] = (agora, rx, tx)
            ifaces[chave] = info
            if not wan:
                continue
            # histórico de 1 h, total do dia e pico do dia (desde que o display subiu)
            dia = self._dia.get(chave)
            if not dia or dia[0] != hoje or rx < dia[1] or tx < dia[2]:
                self._dia[chave] = (hoje, rx, tx)
            if info["rx_mbps"] is not None:
                p = self.pico.get(chave)
                if not p or p[0] != hoje or info["rx_mbps"] > p[1]:
                    self.pico[chave] = (hoje, info["rx_mbps"])
            h_ant = self._hist_ant.get(chave)
            if not h_ant or rx < h_ant[1] or tx < h_ant[2]:
                self._hist_ant[chave] = (agora, rx, tx)
            elif agora - h_ant[0] >= HIST_PASSO_S:
                dt = agora - h_ant[0]
                self.hist.setdefault(chave, deque(maxlen=HIST_PONTOS)).append(
                    (round((rx - h_ant[1]) * 8 / dt / 1e6, 2), round((tx - h_ant[2]) * 8 / dt / 1e6, 2)))
                self._hist_ant[chave] = (agora, rx, tx)
        self.ifaces = ifaces
        self.agora_fw = agora

    def _log(self, linhas: list[dict[str, Any]]) -> None:
        dev_nome = {i["device"]: i["nome"] for i in self.ifaces.values()}
        hoje = datetime.now().strftime("%Y-%m-%d")
        if self.bloq_hoje[0] != hoje:
            self.bloq_hoje = (hoje, 0)
        novos = []
        for e in reversed(linhas):  # do mais antigo para o mais novo
            dg = e.get("__digest__")
            if not dg or dg in self._digests_set:
                continue
            if len(self._digests) == self._digests.maxlen:
                self._digests_set.discard(self._digests[0])
            self._digests.append(dg)
            self._digests_set.add(dg)
            if e.get("action") != "block":
                continue
            t = _ts(e.get("__timestamp__", ""))
            if t is None:
                continue
            novos.append({"t": t, "origem": str(e.get("src", "")), "destino": str(e.get("dst", "")),
                          "porta": str(e.get("dstport", "") or ""), "proto": str(e.get("protoname", "")),
                          "iface": dev_nome.get(e.get("interface", ""), str(e.get("interface", ""))),
                          "dir": str(e.get("dir", "")), "regra": str(e.get("label", ""))[:48]})
            if datetime.fromtimestamp(t).strftime("%Y-%m-%d") == hoje:
                self.bloq_hoje = (hoje, self.bloq_hoje[1] + 1)
            if e.get("__host__") and not self.host:
                self.host = str(e["__host__"])
        self.bloqueios.extend(sorted(novos, key=lambda b: b["t"]))
        limite = time.time() - 3600
        while self.bloqueios and self.bloqueios[0]["t"] < limite:
            self.bloqueios.popleft()

    def _leases(self, corpo: dict[str, Any]) -> None:
        rows = [r for r in corpo.get("rows") or [] if isinstance(r, dict)]
        self.leases = rows
        self.nomes_ip = {str(r.get("address")): str(r.get("hostname") or r.get("descr") or "")
                         for r in rows if r.get("address")}
        try:
            macs = json.loads(MACS_FILE.read_text(encoding="utf-8"))
            primeira = False
        except (OSError, ValueError):
            macs, primeira = {}, True
        agora = time.time()
        mudou = False
        for r in rows:
            mac = str(r.get("mac") or "").lower()
            if mac and mac not in macs:
                macs[mac] = 0 if primeira else agora  # na 1ª vez, todos são conhecidos
                mudou = True
        if mudou:
            MACS_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = MACS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(macs), encoding="utf-8")
            os.replace(tmp, MACS_FILE)
        novos = []
        for r in rows:
            t = macs.get(str(r.get("mac") or "").lower(), 0)
            if t and agora - t < 24 * 3600:
                mac = str(r.get("mac") or "")
                novos.append({"nome": str(r.get("hostname") or r.get("descr") or "sem nome"),
                              "ip": str(r.get("address", "")), "mac": mac[:8] + ":…:" + mac[-2:] if mac else "",
                              "fabricante": str(r.get("man") or ""), "iface": str(r.get("if_descr") or ""),
                              "t": t, "online": r.get("status") == "online"})
        self.novos = sorted(novos, key=lambda n: n["t"], reverse=True)[:5]

    def _temperatura(self, corpo: Any) -> None:
        temps = [t for t in (_float(x.get("temperature")) for x in corpo or [] if isinstance(x, dict)
                             and x.get("type") == "cpu") if t is not None]
        self.extra["temp"] = max(temps) if temps else None

    def _disco(self, corpo: dict[str, Any]) -> None:
        for d in (corpo or {}).get("devices") or []:
            if isinstance(d, dict) and d.get("mountpoint") == "/":
                self.extra["disco"] = {"pct": _float(d.get("used_pct")), "usado": str(d.get("used", "")),
                                       "total": str(d.get("blocks", ""))}

    def _info(self, corpo: dict[str, Any]) -> None:
        versoes = [str(v) for v in (corpo or {}).get("versions") or []]
        m = re.match(r"OPNsense\s+(\S+)", versoes[0]) if versoes else None
        self.extra["versao"] = m.group(1).rsplit("-", 1)[0] if m else ""
        upd = str((corpo or {}).get("updates") or "").lower()
        self.extra["atualizacao"] = (True if "pending" in upd or "available" in upd
                                     else False if "up to date" in upd or "up-to-date" in upd else None)
        if corpo.get("name"):
            self.host = str(corpo["name"])

    def _gateways(self, corpo: dict[str, Any]) -> None:
        out = []
        for g in (corpo or {}).get("items") or []:
            if not isinstance(g, dict):
                continue
            st = str(g.get("status") or "").lower()
            nivel = "ok" if st in {"none", "online", ""} else "down" if "down" in st else "aviso"
            out.append({"nome": str(g.get("name") or ""), "nivel": nivel,
                        "texto": str(g.get("status_translated") or st)[:30],
                        "delay_ms": _float(str(g.get("delay") or "").replace("ms", "").strip()),
                        "perda_pct": _float(str(g.get("loss") or "").replace("%", "").strip())})
        self.gateways = out

    def _vpn(self, corpo: dict[str, Any]) -> None:
        out = []
        for r in corpo.get("rows") or []:
            if not isinstance(r, dict):
                continue
            out.append({"nome": str(r.get("common_name") or r.get("description") or r.get("id") or "")[:40],
                        "tipo": str(r.get("type") or ""), "status": str(r.get("status") or ""),
                        "endereco": str(r.get("virtual_address") or r.get("real_address") or ""),
                        "desde": str(r.get("connected_since") or "")})
        self.vpn = out[:8]

    async def _coletar_top(self, s: aiohttp.ClientSession, conf: dict[str, Any], tls: Any,
                           cfg: dict[str, Any]) -> None:
        pedidas = {n.lower() for n in cfg.get("interfaces_top") or []}
        internas = [i for i in self.ifaces.values() if not i["wan"] and not i["device"].startswith("ovpn")]
        if pedidas:
            escolha = [i for i in internas if i["nome"].lower() in pedidas or i["chave"].lower() in pedidas]
        else:  # as três internas com mais tráfego agora
            escolha = sorted((i for i in internas if (i["tx_mbps"] or 0) > 0.01),
                             key=lambda i: i["tx_mbps"] or 0, reverse=True)[:3]
        if not escolha:
            self.top, self.top_ifaces = [], []
            return
        corpo = await self._get(s, conf, tls, "/api/diagnostics/traffic/top/" + ",".join(i["chave"] for i in escolha),
                                timeout=40)
        soma: dict[str, list[float]] = {}
        for chave, v in (corpo or {}).items():
            for r in (v or {}).get("records") or []:
                ip = str(r.get("address", ""))
                acc = soma.setdefault(ip, [0.0, 0.0])
                acc[0] += _int(r.get("rate_bits_in")) / 1e6
                acc[1] += _int(r.get("rate_bits_out")) / 1e6
        self.top = [{"ip": ip, "nome": self.nomes_ip.get(ip, ""), "rx_mbps": round(v[0], 2), "tx_mbps": round(v[1], 2)}
                    for ip, v in sorted(soma.items(), key=lambda kv: kv[1][0] + kv[1][1], reverse=True)[:10]]
        self.top_ifaces = [i["nome"] for i in escolha]
        self.top_em = time.time()

    async def _rodar_top(self, s, conf, tls, cfg) -> None:
        try:
            await self._coletar_top(s, conf, tls, cfg)
        except Exception as exc:  # noqa: BLE001 - o top é opcional
            print(f"[hermes-web] firewall/top: {exc!r}", flush=True)

    async def _ciclo(self, s: aiohttp.ClientSession, conf: dict[str, Any], tls: Any, cfg: dict[str, Any]) -> None:
        agora = time.monotonic()
        t = self._t

        async def tentar(caminho: str, fn: Callable[[Any], None], timeout: float = 10) -> None:
            try:
                fn(await self._get(s, conf, tls, caminho, timeout))
            except PermissionError:
                pass

        if agora - t["rapido"] >= RAPIDO_S - 0.5:
            t["rapido"] = agora
            await tentar("/api/diagnostics/traffic/interface", lambda c: self._trafego(c, cfg.get("wans") or []))
            await tentar("/api/diagnostics/activity/get_activity",
                         lambda c: self.sistema.update(parse_top(c.get("headers") or [], c.get("details") or [])))
            await tentar("/api/diagnostics/firewall/pf_states",
                         lambda c: self.pf.update(estados=_int(c.get("current")), limite=_int(c.get("limit"))))

            def pf_info(c: dict[str, Any]) -> None:
                info = c.get("info") or {}
                st, cont = info.get("state-table") or {}, info.get("counters") or {}
                self.pf.update(buscas_s=(st.get("searches") or {}).get("rate"),
                               novos_s=(st.get("inserts") or {}).get("rate"),
                               match_s=(cont.get("match") or {}).get("rate"),
                               mismatch=(cont.get("state-mismatch") or {}).get("total"))
            await tentar("/api/diagnostics/firewall/pf_statistics/info", pf_info)
        if agora - t["log"] >= LOG_S:
            t["log"] = agora
            await tentar("/api/diagnostics/firewall/log?limit=1000", lambda c: self._log(c if isinstance(c, list) else []))
            try:  # opcional: exige a permissão "System: Gateways"
                self._gateways(await self._get(s, conf, tls, "/api/routes/gateway/status"))
            except PermissionError:
                self.gateways = None
        if agora - t["lento"] >= LENTO_S:
            t["lento"] = agora
            await tentar("/api/dhcpv4/leases/searchLease", self._leases)
            await tentar("/api/openvpn/service/search_sessions", self._vpn)
            await tentar("/api/diagnostics/system/system_temperature", self._temperatura)
            await tentar("/api/diagnostics/system/system_disk", self._disco)
            await tentar("/api/diagnostics/system/system_information", self._info)
        if agora - t["top"] >= TOP_S and self.ifaces and not (self._top_task and not self._top_task.done()):
            t["top"] = agora
            self._top_task = asyncio.ensure_future(self._rodar_top(s, conf, tls, cfg))

    async def rodar(self, cfg_fn: Callable[[], dict[str, Any]],
                    avisar: Callable[[set[str]], Awaitable[None]]) -> None:
        """Loop de coleta. `cfg_fn` devolve a configuração da tela; `avisar` redesenha."""
        s: aiohttp.ClientSession | None = None
        tls: Any = None
        while True:
            conf = ler_conf()
            assin = tuple(conf.get(k) for k in ("url", "key", "secret", "verificar_tls", "fingerprint"))
            try:
                if not configurado(conf):
                    if self.estado != "sem_config":
                        self._zerar()
                        await avisar(set(TELAS_FW))
                    await asyncio.sleep(5)
                    continue
                if assin != self._assinatura or s is None:
                    if s is not None:
                        await s.close()
                    self._zerar()
                    self.estado = "conectando"
                    tls = await self._ssl(conf)
                    s = aiohttp.ClientSession(auth=aiohttp.BasicAuth(conf["key"], conf["secret"]))
                    self._assinatura = tuple(ler_conf().get(k) for k in
                                             ("url", "key", "secret", "verificar_tls", "fingerprint"))
                await self._ciclo(s, conf, tls, cfg_fn())
                if self.ifaces or self.sistema:
                    self.estado, self.erro, self.ok_em = "ok", "", time.time()
                elif self.sem_permissao:
                    self.estado, self.erro = "erro", "A chave não tem permissão para ler o tráfego nem o sistema."
            except aiohttp.ServerFingerprintMismatch:
                self.estado = "erro"
                self.erro = ("O certificado do firewall mudou. Se foi você (renovação), confirme em "
                             "/admin → Firewall → Editar → 'Aceitar o certificado novo'.")
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as exc:
                self.estado = "erro" if self.ok_em is None or time.time() - self.ok_em > 30 else self.estado
                self.erro = f"Sem resposta do firewall ({type(exc).__name__})."
            except Exception as exc:  # noqa: BLE001 - o loop não pode morrer
                self.estado, self.erro = "erro", f"Erro inesperado: {exc!r}"[:200]
                print(f"[hermes-web] firewall: {exc!r}", flush=True)
            await avisar(set(TELAS_FW))
            await asyncio.sleep(1)

    # ----------------------------- telas ---------------------------- #
    def montar(self, cfg: dict[str, Any]) -> dict[str, Any]:
        base = {"estado": self.estado, "erro": self.erro, "nome": cfg.get("nome") or self.host.split(".")[0],
                "host": self.host, "url": cfg.get("url") or ler_conf().get("url", ""),
                "ha_s": round(time.time() - self.ok_em) if self.ok_em else None}
        if self.estado != "ok":
            return base
        agora = time.time()
        hoje = datetime.now().strftime("%Y-%m-%d")
        wans, internas = [], []
        for chave, i in self.ifaces.items():
            if i["wan"]:
                dia = self._dia.get(chave)
                hist = list(self.hist.get(chave, []))
                if i["rx_mbps"] is not None:
                    hist.append((i["rx_mbps"], i["tx_mbps"]))
                pico = self.pico.get(chave)
                wans.append({"nome": i["nome"], "rx_mbps": i["rx_mbps"], "tx_mbps": i["tx_mbps"],
                             "online": agora - self.visto.get(chave, 0) < 90,
                             "hoje_gb": round(((i["rx"] - dia[1]) + (i["tx"] - dia[2])) / 1e9, 2) if dia else None,
                             "pico_mbps": pico[1] if pico and pico[0] == hoje else None,
                             "hist_rx": [p[0] for p in hist], "hist_tx": [p[1] for p in hist]})
            elif i["ativa"] and not i["nome"].upper().startswith("VLAN_WAN"):
                # do ponto de vista da rede: o que o firewall envia é download
                internas.append({"nome": i["nome"], "rx_mbps": i["tx_mbps"], "tx_mbps": i["rx_mbps"],
                                 "parada": agora - self.visto.get(chave, 0) > 300})
        # gateway do link: o nome do gateway começa com o nome da interface (WAN_X → WAN_X_PPPOE)
        gws = list(self.gateways or [])
        for w in sorted(wans, key=lambda w: -len(w["nome"])):
            gw = next((g for g in gws if g["nome"].upper().startswith(w["nome"].upper())), None)
            w["gateway"] = gw
            if gw:
                gws.remove(gw)
                w["online"] = gw["nivel"] != "down"
        wans.sort(key=lambda w: (not w["online"], -(w["rx_mbps"] or 0)))
        internas.sort(key=lambda x: -((x["rx_mbps"] or 0) + (x["tx_mbps"] or 0)))

        bl = list(self.bloqueios)
        por_min = [0] * 60
        for b in bl:
            idx = 59 - int((agora - b["t"]) // 60)
            if 0 <= idx < 60:
                por_min[idx] += 1
        origens = Counter(b["origem"] for b in bl)
        portas = Counter(b["porta"] for b in bl if b["porta"])
        ifs = Counter(b["iface"] for b in bl)
        recentes = [{**{k: b[k] for k in ("origem", "destino", "porta", "proto", "iface", "regra")},
                     "hora": datetime.fromtimestamp(b["t"]).strftime("%H:%M:%S"),
                     "nome": self.nomes_ip.get(b["origem"], ""), "servico": PORTAS.get(b["porta"], "")}
                    for b in reversed(bl[-14:])]

        online = sum(1 for r in self.leases if r.get("status") == "online")
        por_iface = Counter(str(r.get("if_descr") or "?") for r in self.leases if r.get("status") == "online")
        return {**base,
                "sistema": self.sistema, "pf": self.pf, "wans": wans, "interfaces": internas[:8],
                "internet": {"rx_mbps": round(sum(w["rx_mbps"] or 0 for w in wans), 2),
                             "tx_mbps": round(sum(w["tx_mbps"] or 0 for w in wans), 2),
                             "hoje_gb": round(sum(w["hoje_gb"] or 0 for w in wans), 1),
                             "pico_mbps": max((w["pico_mbps"] or 0 for w in wans), default=0)},
                "bloqueios": {"hoje": self.bloq_hoje[1] if self.bloq_hoje[0] == hoje else 0,
                              "ultima_hora": len(bl), "por_min": por_min, "recentes": recentes,
                              "origens": [{"ip": ip, "nome": self.nomes_ip.get(ip, ""), "n": n}
                                          for ip, n in origens.most_common(6)],
                              "portas": [{"porta": p, "servico": PORTAS.get(p, ""), "n": n}
                                         for p, n in portas.most_common(6)],
                              "interfaces": [{"nome": k, "n": n} for k, n in ifs.most_common(4)]},
                "dispositivos": {"total": len(self.leases), "online": online,
                                 "por_iface": [{"nome": k, "n": n} for k, n in por_iface.most_common(6)],
                                 "novos": [{**n, "hora": datetime.fromtimestamp(n["t"]).strftime("%H:%M")}
                                           for n in self.novos]},
                "top": self.top, "top_ifaces": self.top_ifaces,
                "top_ha_s": round(agora - self.top_em) if self.top_em else None,
                "vpn": self.vpn, "sem_permissao": sorted(self.sem_permissao),
                "extra": self.extra, "gateways_ok": self.gateways is not None, "outros_gateways": gws}
