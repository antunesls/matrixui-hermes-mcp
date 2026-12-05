"""Coletores locais do Hermes Web Display.

Tudo aqui é barato (leitura de /proc e /sys, HTTP local, um ping por
dispositivo) e roda no mesmo event loop do display. Em sistemas sem /proc
(ex.: Windows, durante o desenvolvimento) os coletores devolvem o que
conseguirem e deixam o resto como None — as telas mostram "—".

    Sistema — CPU por núcleo, memória, temperatura, disco, uptime.
    LLM     — llama-server: /health, /slots, /v1/models e /metrics (se o
              servidor foi iniciado com --metrics), mais a RAM do processo.
    Rede    — ping periódico nos dispositivos configurados no gerenciamento.
    Kronos  — status.json publicado pelo servidor de tempo (ver kronos/).
    Mesh    — nó Meshtastic pela API TCP (porta 4403), somente leitura.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import sys
import threading
import time
from collections import deque
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import aiohttp

HIST = 150  # pontos de histórico (≈10 min a cada 4 s)


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


# --------------------------------------------------------------------------- #
# Sistema
# --------------------------------------------------------------------------- #
class Sistema:
    def __init__(self) -> None:
        self._prev: list[tuple[int, int]] | None = None
        self.hist_cpu: deque[float] = deque(maxlen=HIST)
        self.data: dict[str, Any] = {}

    def _cpu(self) -> tuple[float | None, list[float]]:
        txt = _read("/proc/stat")
        if not txt:
            return None, []
        tempos: list[tuple[int, int]] = []
        for linha in txt.splitlines():
            if not linha.startswith("cpu"):
                break
            campos = [int(x) for x in linha.split()[1:]]
            ocioso = campos[3] + (campos[4] if len(campos) > 4 else 0)
            tempos.append((sum(campos), ocioso))
        prev, self._prev = self._prev, tempos
        if not prev or len(prev) != len(tempos):
            return None, []
        pcts = []
        for (tot, idle), (ptot, pidle) in zip(tempos, prev):
            dt = tot - ptot
            pcts.append(round(100.0 * (1 - (idle - pidle) / dt), 1) if dt > 0 else 0.0)
        return pcts[0], pcts[1:]

    @staticmethod
    def _mem() -> dict[str, float] | None:
        txt = _read("/proc/meminfo")
        if not txt:
            return None
        kb = {}
        for linha in txt.splitlines():
            nome, _, resto = linha.partition(":")
            if nome in {"MemTotal", "MemAvailable"}:
                kb[nome] = int(resto.split()[0])
        if "MemTotal" not in kb:
            return None
        total = kb["MemTotal"] / 1048576
        usado = total - kb.get("MemAvailable", 0) / 1048576
        return {"total_gb": round(total, 1), "usado_gb": round(usado, 1), "pct": round(100 * usado / total, 1)}

    @staticmethod
    def _temps() -> dict[str, float]:
        out: dict[str, float] = {}
        for zona in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
            tipo, temp = _read(str(zona / "type")), _read(str(zona / "temp"))
            if tipo and temp and temp.strip().lstrip("-").isdigit():
                out[tipo.strip()] = round(int(temp) / 1000, 1)
        return out

    def coletar(self) -> dict[str, Any]:
        total, nucleos = self._cpu()
        if total is not None:
            self.hist_cpu.append(total)
        temps = self._temps()
        cpu_temps = [v for k, v in temps.items() if "cpu" in k.lower()] or list(temps.values())
        try:
            du = shutil.disk_usage("/")
            disco = {"pct": round(100 * du.used / du.total, 1), "livre_gb": round(du.free / 1e9, 1)}
        except OSError:
            disco = None
        up = _read("/proc/uptime")
        load = _read("/proc/loadavg")
        self.data = {
            "cpu": total, "nucleos": nucleos, "hist_cpu": list(self.hist_cpu),
            "mem": self._mem(), "temp_cpu": max(cpu_temps) if cpu_temps else None, "temps": temps,
            "disco": disco, "uptime_s": int(float(up.split()[0])) if up else None,
            "load": [float(x) for x in load.split()[:3]] if load else None,
            "host": os.uname().nodename if hasattr(os, "uname") else os.getenv("COMPUTERNAME", ""),
        }
        return self.data


# --------------------------------------------------------------------------- #
# LLM (llama-server)
# --------------------------------------------------------------------------- #
_METRIC_RE = re.compile(r"^(llamacpp:[a-z_]+)\s+([0-9.eE+-]+)$", re.M)


def _pid_por_nome(nome: str) -> int | None:
    proc = Path("/proc")
    if not proc.is_dir():
        return None
    for p in proc.iterdir():
        if p.name.isdigit() and (_read(str(p / "comm")) or "").strip() == nome:
            return int(p.name)
    return None


class LLM:
    def __init__(self, url: str) -> None:
        self.url = url.rstrip("/")
        self.hist_tps: deque[float] = deque(maxlen=HIST)
        self._modelo: dict[str, Any] = {}
        self._modelo_ts = 0.0
        self._prev_tokens: tuple[float, float] | None = None
        self._pid: int | None = None
        self.data: dict[str, Any] = {"online": False}

    async def _get(self, s: aiohttp.ClientSession, path: str) -> Any:
        async with s.get(self.url + path) as r:
            if r.status != 200:
                return None
            return await (r.json() if path != "/metrics" else r.text())

    def _rss_mb(self) -> int | None:
        if self._pid is None or not Path(f"/proc/{self._pid}").exists():
            self._pid = _pid_por_nome("llama-server")
        status = _read(f"/proc/{self._pid}/status") if self._pid else None
        m = re.search(r"VmRSS:\s+(\d+)", status or "")
        return int(m.group(1)) // 1024 if m else None

    async def coletar(self, s: aiohttp.ClientSession) -> dict[str, Any]:
        d: dict[str, Any] = {"url": self.url, "online": False, "rss_mb": self._rss_mb()}
        try:
            saude = await self._get(s, "/health")
            d["online"] = bool(saude) and saude.get("status") == "ok"
            slots = await self._get(s, "/slots")
            if isinstance(slots, list):
                d["slots_total"] = len(slots)
                d["slots_ocupados"] = sum(1 for x in slots if x.get("is_processing"))
            if time.monotonic() - self._modelo_ts > 60:
                m = await self._get(s, "/v1/models")
                item = (m or {}).get("data", [{}])[0] if isinstance(m, dict) else {}
                meta = item.get("meta", {}) if isinstance(item, dict) else {}
                self._modelo = {"modelo": item.get("id", ""), "n_ctx": meta.get("n_ctx"),
                                "n_params": meta.get("n_params"), "tamanho": meta.get("size")}
                self._modelo_ts = time.monotonic()
            d.update(self._modelo)
            metrics = await self._get(s, "/metrics")
            if isinstance(metrics, str):
                mm = {k.split(":", 1)[1]: float(v) for k, v in _METRIC_RE.findall(metrics)}
                d["metrics"] = True
                tokens = mm.get("tokens_predicted_total")
                agora = time.monotonic()
                tps = 0.0
                if tokens is not None and self._prev_tokens:
                    dt = agora - self._prev_tokens[1]
                    tps = max(0.0, (tokens - self._prev_tokens[0]) / dt) if dt > 0 else 0.0
                if tokens is not None:
                    self._prev_tokens = (tokens, agora)
                self.hist_tps.append(round(tps, 1))
                d.update({"tps": round(tps, 1), "tps_medio": mm.get("predicted_tokens_seconds"),
                          "prompt_tps": mm.get("prompt_tokens_seconds"),
                          "tokens_total": tokens, "fila": mm.get("requests_deferred")})
            else:
                d["metrics"] = False
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, OSError):
            pass
        d["hist_tps"] = list(self.hist_tps)
        self.data = d
        return d


# --------------------------------------------------------------------------- #
# Rede (ping)
# --------------------------------------------------------------------------- #
_PING_MS = re.compile(r"(?:time|tempo)[=<]\s*([0-9.,]+)\s*ms", re.I)


async def ping(host: str) -> float | None:
    """Um ping ICMP via o binário do sistema (sem shell). None = sem resposta."""
    if host.startswith("-"):
        return None
    args = ["ping", "-n", "1", "-w", "1000", host] if sys.platform == "win32" else ["ping", "-c", "1", "-W", "1", host]
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=4)
    except (OSError, asyncio.TimeoutError):
        return None
    if proc.returncode != 0:
        return None
    m = _PING_MS.search(out.decode(errors="replace"))
    return float(m.group(1).replace(",", ".")) if m else 0.5


class Rede:
    def __init__(self) -> None:
        self.estado: dict[str, dict[str, Any]] = {}  # host -> {ms, visto, offline_desde}

    async def coletar(self, dispositivos: list[dict[str, Any]]) -> None:
        hosts = [d["host"] for d in dispositivos]
        resultados = await asyncio.gather(*(ping(h) for h in hosts))
        agora = time.time()
        for host, ms in zip(hosts, resultados):
            e = self.estado.setdefault(host, {"ms": None, "visto": None, "offline_desde": None})
            if ms is None:
                e["ms"] = None
                e["offline_desde"] = e["offline_desde"] or agora
            else:
                e.update(ms=ms, visto=agora, offline_desde=None)
        for host in list(self.estado):
            if host not in hosts:
                del self.estado[host]

    def montar(self, dispositivos: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for d in dispositivos:
            e = self.estado.get(d["host"], {})
            online = e.get("visto") is not None and e.get("offline_desde") is None
            out.append({**d, "online": online if e else None, "ms": e.get("ms"),
                        "offline_desde": e.get("offline_desde")})
        return out


# --------------------------------------------------------------------------- #
# Kronos (servidor de tempo GPS/NTP)
# --------------------------------------------------------------------------- #
KRONOS_VELHO_S = 60     # status.json mais antigo que isto não é mostrado como atual
KRONOS_HIST_S = 60      # um ponto de histórico por minuto (24 h = 1440)


def _n(v: Any) -> float | None:
    """Número finito ou None (os dados vêm da rede)."""
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def _d(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def _l(v: Any) -> list:
    return v if isinstance(v, list) else []


def normalizar_kronos(corpo: Any) -> dict[str, Any]:
    """Filtra o status.json para os campos que a tela usa. Levanta ValueError."""
    if not isinstance(corpo, dict) or _n(corpo.get("gerado_em")) is None:
        raise ValueError("status.json sem 'gerado_em'")
    ntp, gnss, sis = _d(corpo.get("ntp")), _d(corpo.get("gnss")), _d(corpo.get("sistema"))
    nums = ("stratum", "offset_ms", "sys_jitter_ms", "clk_jitter_ms", "frequency_ppm", "rootdisp_ms", "leap")
    return {
        "gerado_em": _n(corpo["gerado_em"]),
        "ntp": {**{k: _n(ntp.get(k)) for k in nums}, "refid": str(ntp.get("refid") or "")[:20]},
        "fontes": [{"tally": str(f.get("tally") or " ")[:1], "origem": str(f.get("origem") or "")[:40],
                    "ref": str(f.get("ref") or "")[:12], "offset_ms": _n(f.get("offset_ms"))}
                   for f in _l(corpo.get("fontes")) if isinstance(f, dict)][:8],
        "gnss": {**{k: _n(gnss.get(k)) for k in ("modo", "usados", "visiveis", "hdop", "pdop")},
                 "satelites": [{"gnss": str(s.get("gnss") or "?")[:1], "id": int(_n(s.get("id")) or 0),
                                "ss": _n(s.get("ss")) or 0, "usado": bool(s.get("usado"))}
                               for s in _l(gnss.get("satelites")) if isinstance(s, dict)][:64]},
        "sistema": {k: _n(sis.get(k)) for k in ("temp_c", "carga", "mem_pct", "disco_pct", "uptime_s")},
    }


class Kronos:
    def __init__(self) -> None:
        self.host = ""
        self._zerar()

    def _zerar(self) -> None:
        self.dados: dict[str, Any] | None = None
        self.erro = ""
        self._idade = 0.0
        self._recebido = 0.0
        self.hist: deque[tuple[float, float]] = deque(maxlen=1440)  # (epoch, |offset| em µs)

    def configurar(self, host: str) -> None:
        if host != self.host:
            self.host = host
            self._zerar()

    def receber(self, corpo: Any, agora_servidor: float) -> None:
        """Guarda uma leitura. A idade é medida no relógio do próprio Kronos."""
        dados = normalizar_kronos(corpo)
        self.dados, self.erro = dados, ""
        self._idade = max(0.0, agora_servidor - dados["gerado_em"])
        self._recebido = time.monotonic()
        off = dados["ntp"]["offset_ms"]
        if off is not None and self._idade <= KRONOS_VELHO_S and (
                not self.hist or dados["gerado_em"] - self.hist[-1][0] >= KRONOS_HIST_S):
            self.hist.append((dados["gerado_em"], round(abs(off) * 1000, 2)))

    async def coletar(self, s: aiohttp.ClientSession, host: str) -> None:
        self.configurar(host)
        if not host:
            return
        try:
            async with s.get(f"http://{host}/matrixui/status.json", allow_redirects=False) as r:
                if r.status != 200:
                    raise ValueError(f"HTTP {r.status}")
                corpo = await r.json(content_type=None)
                try:
                    agora = parsedate_to_datetime(r.headers["Date"]).timestamp()
                except (KeyError, TypeError, ValueError):
                    agora = time.time()
            if host == self.host:
                self.receber(corpo, agora)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, OSError) as exc:
            self.erro = str(exc) or type(exc).__name__

    def montar(self) -> dict[str, Any]:
        if not self.host:
            return {"estado": "sem_config"}
        if self.dados is None:
            return {"estado": "sem_contato", "ha_s": None, "erro": self.erro}
        idade = self._idade + (time.monotonic() - self._recebido)
        if idade > KRONOS_VELHO_S:
            return {"estado": "sem_contato", "ha_s": int(idade), "erro": self.erro}
        pontos = [v for _, v in self.hist]
        passo = max(1, len(pontos) // 240)
        return {"estado": "ok", "idade_s": int(idade), "agora": self.dados["gerado_em"] + idade,
                "dados": self.dados, "hist": pontos[::passo],
                "hist_min": int((self.hist[-1][0] - self.hist[0][0]) / 60) if len(self.hist) > 1 else 0}


# --------------------------------------------------------------------------- #
# Meshtastic
# --------------------------------------------------------------------------- #
MESH_SILENCIO_S = 300   # o nó manda telemetria local a cada ~60 s
MESH_ONLINE_S = 7200


class Mesh:
    """Acompanha um nó em uma thread (a biblioteca é bloqueante). Nunca envia nada
    à malha nem altera o nó. Posições, chaves e senhas não são lidas."""

    def __init__(self) -> None:
        self.host = ""
        self._trava = threading.Lock()
        self._parar: threading.Event | None = None
        self._zerar()

    def _zerar(self) -> None:
        self.conectado = False
        self.erro = ""
        self.meu_id = ""
        self.base: dict[str, Any] = {}
        self.radio: dict[str, Any] = {}
        self.stats: dict[str, Any] = {}
        self.ligado: float | None = None  # uptime do nó, da telemetria recebida
        self.nos: dict[str, dict[str, Any]] = {}
        self.sinal: dict[str, tuple[float | None, float | None]] = {}
        self.mensagens: deque[dict[str, Any]] = deque(maxlen=20)
        self.hist: deque[tuple[str, float]] = deque(maxlen=600)  # (id, SNR)
        self.visto = 0.0  # monotonic do último dado vindo do nó

    def configurar(self, host: str) -> None:
        """Inicia, troca ou para a thread conforme o endereço."""
        if host == self.host:
            return
        self.parar()
        with self._trava:
            self.host = host
            self._zerar()
        if host:
            self._parar = threading.Event()
            threading.Thread(target=self._rodar, args=(host, self._parar), daemon=True, name="mesh").start()

    def parar(self) -> None:
        if self._parar:
            self._parar.set()
            self._parar = None

    # ------------------------------ thread ------------------------------ #
    def _rodar(self, host: str, parar: threading.Event) -> None:
        try:
            from meshtastic.tcp_interface import TCPInterface
            from pubsub import pub
        except ImportError:
            self.erro = "pacote 'meshtastic' não instalado"
            return
        atual: dict[str, Any] = {"iface": None}
        perdido = threading.Event()

        def recebeu(packet: dict, interface: Any) -> None:
            if not parar.is_set() and interface is atual["iface"]:
                self.receber(packet)

        def perdeu(interface: Any) -> None:
            if interface is atual["iface"]:
                perdido.set()

        pub.subscribe(recebeu, "meshtastic.receive")
        pub.subscribe(perdeu, "meshtastic.connection.lost")
        espera = 5
        while not parar.is_set():
            iface = None
            try:
                perdido.clear()
                iface = TCPInterface(host, timeout=30)
                atual["iface"] = iface
                self.visto = time.monotonic()
                while not parar.is_set():
                    self._fotografar(iface, parar)
                    espera = 5
                    if parar.wait(5) or perdido.is_set() or time.monotonic() - self.visto > MESH_SILENCIO_S:
                        break
            except (Exception, SystemExit) as exc:  # noqa: BLE001 - a thread não pode morrer
                self.erro = str(exc) or type(exc).__name__
            finally:
                atual["iface"] = None
                if not parar.is_set():
                    self.conectado = False
                if iface is not None:
                    try:
                        iface.close()
                    except Exception:  # noqa: BLE001 - socket já pode ter caído
                        pass
            parar.wait(espera)
            espera = min(espera * 2, 60)

    def _fotografar(self, iface: Any, parar: threading.Event) -> None:
        from meshtastic.protobuf import config_pb2

        eu = iface.getMyNodeInfo() or {}
        lora = iface.localNode.localConfig.lora
        cfg = config_pb2.Config.LoRaConfig
        radio = {"regiao": cfg.RegionCode.Name(lora.region), "preset": cfg.ModemPreset.Name(lora.modem_preset)}
        nos = list((iface.nodes or {}).values())
        with self._trava:
            if not parar.is_set():
                self.guardar_nos(eu, nos, radio)

    # ------------------------------ dados ------------------------------- #
    def guardar_nos(self, eu: dict, nos: list, radio: dict) -> None:
        u = _d(eu.get("user"))
        self.meu_id = str(u.get("id") or "")
        met = _d(eu.get("deviceMetrics"))
        self.base = {"nome": str(u.get("longName") or "")[:40], "curto": str(u.get("shortName") or "")[:8],
                     "id": self.meu_id, "hw": str(u.get("hwModel") or "")[:30],
                     "bateria": _n(met.get("batteryLevel")), "tensao": _n(met.get("voltage")),
                     "uso_canal": _n(met.get("channelUtilization")), "tx_ar": _n(met.get("airUtilTx")),
                     "uptime_s": _n(met.get("uptimeSeconds"))}
        self.radio = radio
        for no in nos:
            u = _d(_d(no).get("user"))
            ident = str(u.get("id") or "")
            if ident and ident != self.meu_id:
                self.nos[ident] = {"id": ident, "nome": str(u.get("longName") or ident)[:40],
                                   "curto": str(u.get("shortName") or "")[:8], "hw": str(u.get("hwModel") or "")[:30],
                                   "snr": _n(no.get("snr")), "saltos": _n(no.get("hopsAway")),
                                   "ouvido": _n(no.get("lastHeard"))}
        self.conectado, self.erro = True, ""

    def receber(self, packet: dict) -> None:
        with self._trava:
            self.visto = time.monotonic()
            de = str(packet.get("fromId") or "")
            dec = _d(packet.get("decoded"))
            porta = dec.get("portnum")
            if porta == "TELEMETRY_APP":
                tel = _d(dec.get("telemetry"))
                st = _d(tel.get("localStats"))
                # deviceMetrics do próprio nó chega a cada 1–2 min; localStats, a cada 15.
                met = _d(tel.get("deviceMetrics")) if de and de == self.meu_id else {}
                ligado = _n(met.get("uptimeSeconds")) or _n(st.get("uptimeSeconds"))
                if ligado is not None:
                    self.ligado = ligado
                if st:
                    self.stats = {"rx": _n(st.get("numPacketsRx")) or 0, "tx": _n(st.get("numPacketsTx")) or 0,
                                  "rx_ruim": _n(st.get("numPacketsRxBad")) or 0,
                                  "heap_livre": _n(st.get("heapFreeBytes")),
                                  "uptime_s": _n(st.get("uptimeSeconds"))}
            if not de or de == self.meu_id:
                return
            snr, rssi = _n(packet.get("rxSnr")), _n(packet.get("rxRssi"))
            if snr is not None:
                self.sinal[de] = (snr, rssi)
                self.hist.append((de, snr))
            # Só mensagens do canal: as diretas não vão para o monitor.
            if porta == "TEXT_MESSAGE_APP" and packet.get("toId") == "^all":
                self.mensagens.append({"ts": _n(packet.get("rxTime")) or time.time(), "de": de,
                                       "texto": str(dec.get("text") or "")[:240]})

    def montar(self, mostrar_mensagens: bool = True) -> dict[str, Any]:
        with self._trava:
            if not self.host:
                return {"estado": "sem_config"}
            ha = time.monotonic() - self.visto if self.visto else None
            if not self.conectado or ha is None or ha > MESH_SILENCIO_S:
                return {"estado": "sem_contato", "ha_s": int(ha) if ha is not None else None, "erro": self.erro}
            agora = time.time()
            nos = []
            for n in sorted(self.nos.values(), key=lambda n: -(n["ouvido"] or 0)):
                snr, rssi = self.sinal.get(n["id"], (n["snr"], None))
                ha_no = int(max(0, agora - n["ouvido"])) if n["ouvido"] else None
                nos.append({**n, "snr": snr, "rssi": rssi, "ha_s": ha_no,
                            "online": ha_no is not None and ha_no <= MESH_ONLINE_S})
            nomes = {n["id"]: n["curto"] or n["nome"] for n in nos}
            msgs = [{"ts": m["ts"], "de": nomes.get(m["de"], m["de"]), "texto": m["texto"]}
                    for m in list(self.mensagens)[-6:]] if mostrar_mensagens else []
            grafico = None
            if self.hist:
                alvo = self.hist[-1][0]
                grafico = {"nome": nomes.get(alvo, alvo), "snr": [v for i, v in self.hist if i == alvo][-80:]}
            st = self.stats
            alerta = ""
            if st and (st.get("uptime_s") or 0) > 3600 and st["rx"] < st["tx"] * 0.01:
                alerta = "Poucos pacotes recebidos desde a última partida"
            # O "ligado há" guardado na base de nós pode ser antigo; vale o da telemetria.
            base = {**self.base, "uptime_s": self.ligado}
            return {"estado": "ok", "base": base, "radio": dict(self.radio), "stats": dict(st),
                    "nos": nos[:12], "online": 1 + sum(n["online"] for n in nos), "mensagens": msgs,
                    "mensagens_ocultas": not mostrar_mensagens, "grafico": grafico, "alerta": alerta}
