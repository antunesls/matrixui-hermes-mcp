#!/usr/bin/env python3
"""Publica o estado do servidor de tempo em /run/matrixui/status.json.

Só lê: ntpq, gpsd (via gpspipe) e /proc. Posição (latitude, longitude,
altitude) nunca entra no arquivo. Rodado pelo timer matrixui-status.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import time

SAIDA = "/run/matrixui/status.json"
GNSS = {0: "G", 2: "E", 3: "C", 6: "R"}


def rodar(*args, timeout=6):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.stdout
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        return out.decode(errors="replace") if isinstance(out, bytes) else out
    except OSError:
        return ""


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def ntp():
    out = rodar("ntpq", "-c", "rv 0 stratum,refid,offset,sys_jitter,clk_jitter,frequency,rootdisp,leap")
    v = {k: x.strip('"') for k, x in re.findall(r'(\w+)=("[^"]*"|[^,\s]+)', out)}
    if "stratum" not in v:
        return None
    return {"stratum": num(v.get("stratum")), "refid": v.get("refid", ""), "leap": num(v.get("leap")),
            "offset_ms": num(v.get("offset")), "sys_jitter_ms": num(v.get("sys_jitter")),
            "clk_jitter_ms": num(v.get("clk_jitter")), "frequency_ppm": num(v.get("frequency")),
            "rootdisp_ms": num(v.get("rootdisp"))}


def fontes():
    lista = []
    corpo = False
    for linha in rodar("ntpq", "-pn").splitlines():
        if linha.startswith("==="):
            corpo = True
            continue
        p = linha[1:].split()
        if not corpo or len(p) < 10 or p[2] == "16":
            continue
        origem = {"SHM(2)": "GPS (SHM)", "PPS(0)": "PPS"}.get(p[0], p[0])
        lista.append({"tally": linha[0], "origem": origem, "ref": p[1].strip("."), "offset_ms": num(p[-2])})
    ordem = {"o": 0, "*": 0, "+": 1}
    lista.sort(key=lambda f: (ordem.get(f["tally"], 2), abs(f["offset_ms"] or 0)))
    return lista[:8]


def gnss():
    modo, ceu, dops = None, None, {}
    for linha in rodar("gpspipe", "-w", "-n", "20", timeout=5).splitlines():
        try:
            m = json.loads(linha)
        except ValueError:
            continue
        if m.get("class") == "TPV":
            modo = m.get("mode", modo)
        elif m.get("class") == "SKY":
            dops.update({k: m[k] for k in ("hdop", "pdop") if k in m})
            if m.get("satellites"):
                ceu = m["satellites"]
    sats = [{"gnss": GNSS.get(s.get("gnssid"), "?"), "id": s.get("svid", s.get("PRN")),
             "ss": s.get("ss"), "usado": bool(s.get("used"))} for s in ceu or []]
    return {"modo": modo, "usados": sum(s["usado"] for s in sats) if ceu else None,
            "visiveis": len(sats) if ceu else None, "hdop": dops.get("hdop"), "pdop": dops.get("pdop"),
            "satelites": sats}


def ler(caminho):
    try:
        with open(caminho) as f:
            return f.read()
    except OSError:
        return ""


def sistema():
    mem = dict(re.findall(r"(MemTotal|MemAvailable):\s+(\d+)", ler("/proc/meminfo")))
    temp = num(ler("/sys/class/thermal/thermal_zone0/temp").strip())
    carga = ler("/proc/loadavg").split()
    up = ler("/proc/uptime").split()
    du = shutil.disk_usage("/")
    return {"temp_c": round(temp / 1000, 1) if temp is not None else None,
            "carga": num(carga[0]) if carga else None,
            "mem_pct": round(100 * (1 - int(mem["MemAvailable"]) / int(mem["MemTotal"])), 1) if len(mem) == 2 else None,
            "disco_pct": round(100 * du.used / du.total, 1),
            "uptime_s": int(float(up[0])) if up else None}


def main():
    dados = {"host": socket.gethostname(), "ntp": ntp(), "fontes": fontes(), "gnss": gnss(), "sistema": sistema()}
    dados["gerado_em"] = time.time()
    tmp = SAIDA + ".tmp"
    with open(tmp, "w") as f:
        json.dump(dados, f)
    os.chmod(tmp, 0o644)
    os.replace(tmp, SAIDA)


if __name__ == "__main__":
    main()
