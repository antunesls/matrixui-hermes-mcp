"""Coletores locais do Hermes Web Display.

Tudo aqui é barato (leitura de /proc e /sys, HTTP local, um ping por
dispositivo) e roda no mesmo event loop do display. Em sistemas sem /proc
(ex.: Windows, durante o desenvolvimento) os coletores devolvem o que
conseguirem e deixam o resto como None — as telas mostram "—".

    Sistema — CPU por núcleo, memória, temperatura, disco, uptime.
    LLM     — llama-server: /health, /slots, /v1/models e /metrics (se o
              servidor foi iniciado com --metrics), mais a RAM do processo.
    Rede    — ping periódico nos dispositivos configurados no gerenciamento.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import sys
import time
from collections import deque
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
