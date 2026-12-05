"""Catálogo de telas do Hermes Web Display.

Cada tela tem: rótulo, de onde vêm os dados (`fonte`), um exemplo de `dados`
(usado pela página de gerenciamento como ponto de partida) e uma função que
valida/normaliza os `dados` recebidos do Hermes ou do gerenciamento.

Fontes:
    hermes   — o agente envia pelas ferramentas MCP (ou o admin edita).
    local    — o próprio display coleta (CPU, LLM, rede…); o admin edita só a config.
    composta — montada a partir dos dados de outras telas.
    admin    — conteúdo mantido pela página de gerenciamento.

As normalizações levantam ValueError com mensagem legível; o servidor devolve
essa mensagem ao MCP (como a TUI faz) ou ao formulário do gerenciamento.
"""

from __future__ import annotations

from typing import Any, Callable

import re

from renderers import _num

_HOST_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-:]{0,252}")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _s(v: Any, default: str = "") -> str:
    return default if v is None else str(v)


def _lista(dados: dict[str, Any], campo: str, tela: str, vazia_ok: bool = False) -> list:
    v = dados.get(campo, [])
    if not isinstance(v, list) or (not v and not vazia_ok):
        raise ValueError(f"{tela}: '{campo}' deve ser uma lista{'' if vazia_ok else ' não vazia'}")
    return v


def _obj(v: Any, tela: str, campo: str) -> dict[str, Any]:
    if not isinstance(v, dict):
        raise ValueError(f"{tela}: cada item de '{campo}' deve ser um objeto")
    return v


def _int(v: Any) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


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


def qr_matrix(conteudo: str) -> list[str]:
    """Matriz do QR code como linhas de '0'/'1' (desenhada em SVG no browser)."""
    import qrcode

    qr = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(conteudo)
    qr.make(fit=True)
    return ["".join("1" if c else "0" for c in linha) for linha in qr.get_matrix()]


# --------------------------------------------------------------------------- #
# Normalizações — skills originais
# --------------------------------------------------------------------------- #
def n_tabela(d: dict[str, Any]) -> dict[str, Any]:
    colunas = [str(c) for c in _lista(d, "colunas", "tabela")]
    linhas = _lista(d, "linhas", "tabela", vazia_ok=True)
    n = len(colunas)
    norm = []
    for linha in linhas:
        cel = [str(c) for c in linha] if isinstance(linha, list) else [str(linha)]
        cel += [""] * (n - len(cel))
        norm.append(cel[:n])
    primeira = norm[0] if norm else [""] * n
    return {"titulo": _s(d.get("titulo")), "colunas": colunas, "linhas": norm,
            "numericas": [bool(norm) and _is_numeric(c) for c in primeira]}


def n_grafico(d: dict[str, Any]) -> dict[str, Any]:
    pontos = [{"label": _s(_obj(s, "grafico", "series").get("label")), "valor": _num(s.get("valor"))}
              for s in _lista(d, "series", "grafico")]
    return {"titulo": _s(d.get("titulo"), "Gráfico"), "unidade": _s(d.get("unidade")), "series": pontos}


def n_jogos(d: dict[str, Any]) -> dict[str, Any]:
    jogos = []
    for j in _lista(d, "jogos", "jogos_futebol"):
        j = _obj(j, "jogos_futebol", "jogos")
        jogos.append({
            "time_casa": _s(j.get("time_casa"), "—"), "time_fora": _s(j.get("time_fora"), "—"),
            "placar_casa": _int(j.get("placar_casa")), "placar_fora": _int(j.get("placar_fora")),
            "status": _s(j.get("status")).lower(), "horario": _s(j.get("horario")),
            "estadio": _s(j.get("estadio")), "destaque": _s(j.get("destaque")),
        })
    return {"titulo": _s(d.get("titulo"), "Jogos de Futebol"), "data": _s(d.get("data")), "jogos": jogos}


def n_metricas(d: dict[str, Any]) -> dict[str, Any]:
    out = []
    for m in _lista(d, "metricas", "metricas"):
        m = _obj(m, "metricas", "metricas")
        valor, maximo = _num(m.get("valor")), _num(m.get("max"), 100.0) or 100.0
        out.append({"label": _s(m.get("label")), "valor": valor, "max": maximo,
                    "unidade": _s(m.get("unidade")), "pct": max(0.0, min(100.0, valor / maximo * 100))})
    return {"titulo": _s(d.get("titulo"), "Métricas"), "metricas": out}


def n_alerta(d: dict[str, Any]) -> dict[str, Any]:
    texto = _s(d.get("texto")).strip()
    if not texto:
        raise ValueError("alerta: 'texto' é obrigatório")
    nivel = _s(d.get("nivel"), "info").lower()
    if nivel not in {"info", "aviso", "critico"}:
        nivel = "info"
    return {"texto": texto, "subtitulo": _s(d.get("subtitulo")), "nivel": nivel}


def n_qrcode(d: dict[str, Any]) -> dict[str, Any]:
    conteudo = _s(d.get("conteudo")).strip()
    if not conteudo:
        raise ValueError("qrcode: 'conteudo' é obrigatório")
    return {"conteudo": conteudo, "legenda": _s(d.get("legenda")), "matriz": qr_matrix(conteudo)}


def n_tarefas(d: dict[str, Any]) -> dict[str, Any]:
    itens = []
    for t in _lista(d, "itens", "tarefas"):
        t = _obj(t, "tarefas", "itens")
        p = _s(t.get("prioridade"), "media").lower()
        itens.append({"texto": _s(t.get("texto")), "feito": bool(t.get("feito")),
                      "prioridade": p if p in {"alta", "media", "baixa"} else "media"})
    return {"titulo": _s(d.get("titulo"), "Tarefas"), "itens": itens}


def n_noticias(d: dict[str, Any]) -> dict[str, Any]:
    itens = [{"titulo": _s(_obj(n, "noticias", "itens").get("titulo")), "resumo": _s(n.get("resumo")),
              "categoria": _s(n.get("categoria")), "tempo": _s(n.get("tempo"))}
             for n in _lista(d, "itens", "noticias")]
    return {"titulo": _s(d.get("titulo"), "Últimas Notícias"), "fonte": _s(d.get("fonte")), "itens": itens}


def n_previsao(d: dict[str, Any]) -> dict[str, Any]:
    dias = []
    for x in _lista(d, "dias", "previsao_tempo"):
        x = _obj(x, "previsao_tempo", "dias")
        dias.append({"dia": _s(x.get("dia")), "condicao": _s(x.get("condicao"), "nuvem").lower(),
                     "temp_max": _int(x.get("temp_max")), "temp_min": _int(x.get("temp_min")),
                     "descricao": _s(x.get("descricao")), "umidade": _int(x.get("umidade")),
                     "vento": _s(x.get("vento"))})
    return {"local": _s(d.get("local")), "dias": dias}


# --------------------------------------------------------------------------- #
# Normalizações — telas novas
# --------------------------------------------------------------------------- #
def n_hermes(d: dict[str, Any]) -> dict[str, Any]:
    ferr = []
    for f in d.get("ferramentas") or []:
        f = _obj(f, "hermes", "ferramentas")
        st = _s(f.get("status"), "ok").lower()
        ferr.append({"nome": _s(f.get("nome")), "duracao": _s(f.get("duracao")),
                     "status": st if st in {"ok", "rodando", "erro"} else "ok"})
    st = _s(d.get("status"), "ocioso").lower()
    return {"tarefa": _s(d.get("tarefa")), "origem": _s(d.get("origem")),
            "status": st if st in {"ocioso", "processando", "erro"} else "processando",
            "ferramentas": ferr[-8:]}


def n_avatar(d: dict[str, Any]) -> dict[str, Any]:
    e = _s(d.get("estado"), "ocioso").lower()
    if e not in {"ocioso", "ouvindo", "pensando", "falando"}:
        raise ValueError("avatar: 'estado' deve ser ocioso, ouvindo, pensando ou falando")
    return {"estado": e, "fala": _s(d.get("fala"))}


def n_agenda(d: dict[str, Any]) -> dict[str, Any]:
    eventos = []
    for e in _lista(d, "eventos", "agenda", vazia_ok=True):
        e = _obj(e, "agenda", "eventos")
        inicio = _s(e.get("inicio")).strip()
        if len(inicio) != 5 or inicio[2] != ":":
            raise ValueError(f"agenda: 'inicio' deve ser HH:MM (recebido {inicio!r})")
        eventos.append({"inicio": inicio, "fim": _s(e.get("fim")), "titulo": _s(e.get("titulo")),
                        "local": _s(e.get("local")), "nota": _s(e.get("nota"))})
    eventos.sort(key=lambda e: e["inicio"])
    t = d.get("tarefas") if isinstance(d.get("tarefas"), dict) else {}
    return {"titulo": _s(d.get("titulo"), "Hoje"), "eventos": eventos,
            "tarefas_feitas": _int(t.get("feitas")), "tarefas_total": _int(t.get("total"))}


def n_diakonia(d: dict[str, Any]) -> dict[str, Any]:
    escala = []
    for e in _lista(d, "escala", "diakonia", vazia_ok=True):
        e = _obj(e, "diakonia", "escala")
        st = _s(e.get("status"), "a_caminho").lower()
        escala.append({"ministerio": _s(e.get("ministerio")), "voluntario": _s(e.get("voluntario")),
                       "status": st if st in {"chegou", "a_caminho", "falta"} else "a_caminho"})
    equip = []
    for e in d.get("equipamentos") or []:
        e = _obj(e, "diakonia", "equipamentos")
        st = _s(e.get("status"), "online").lower()
        equip.append({"nome": _s(e.get("nome")),
                      "status": st if st in {"online", "offline", "aguardando"} else "online"})
    return {"titulo": _s(d.get("titulo"), "Culto"), "escala": escala, "equipamentos": equip,
            "avisos": [_s(a) for a in (d.get("avisos") or []) if _s(a).strip()]}


def n_diakopad(d: dict[str, Any]) -> dict[str, Any]:
    pads = [{"nome": _s(_obj(p, "diakopad", "pads").get("nome")), "ativo": bool(p.get("ativo"))}
            for p in (d.get("pads") or [])][:16]
    seq = []
    for r in d.get("sequencer") or []:
        r = _obj(r, "diakopad", "sequencer")
        passos = [1 if x else 0 for x in (r.get("passos") or [])][:16]
        seq.append({"nome": _s(r.get("nome")), "passos": passos + [0] * (16 - len(passos))})
    return {"cena": _s(d.get("cena")), "kit": _s(d.get("kit")), "tocando": bool(d.get("tocando")),
            "bpm": _int(d.get("bpm")) or 0, "compasso": _s(d.get("compasso"), "4/4"),
            "tempo_atual": _int(d.get("tempo_atual")) or 1, "passo": _int(d.get("passo")),
            "metronomo": bool(d.get("metronomo", True)), "pads": pads, "sequencer": seq[:6]}


def _time(t: Any, campo: str) -> dict[str, Any]:
    t = t if isinstance(t, dict) else {}
    sigla = _s(t.get("sigla")).strip().upper()
    if not sigla:
        raise ValueError(f"nfl: '{campo}.sigla' é obrigatório")
    return {"sigla": sigla[:4], "nome": _s(t.get("nome"), sigla), "placar": _int(t.get("placar")) or 0,
            "recorde": _s(t.get("recorde")), "timeouts": _int(t.get("timeouts"))}


def n_nfl(d: dict[str, Any]) -> dict[str, Any]:
    j = d.get("jogo") if isinstance(d.get("jogo"), dict) else None
    if not j:
        raise ValueError("nfl: 'jogo' é obrigatório")
    camp = j.get("campanha") if isinstance(j.get("campanha"), dict) else {}
    evento = _s(j.get("evento")).lower()
    clas = d.get("classificacao") if isinstance(d.get("classificacao"), dict) else {}
    return {
        "titulo": _s(d.get("titulo"), "NFL"),
        "jogo": {
            "casa": _time(j.get("casa"), "jogo.casa"), "fora": _time(j.get("fora"), "jogo.fora"),
            "quarto": _s(j.get("quarto")), "relogio": _s(j.get("relogio")),
            "situacao": _s(j.get("situacao")), "destaque": _s(j.get("destaque")),
            "posse": _s(j.get("posse")).lower(),
            "evento": evento if evento in {"touchdown", "field_goal", "safety", "intercepcao", "fumble"} else "",
            "campanha": {"jogadas": _int(camp.get("jogadas")), "jardas": _int(camp.get("jardas")),
                         "tempo": _s(camp.get("tempo")), "inicio": _int(camp.get("inicio")),
                         "fim": _int(camp.get("fim"))},
        },
        "classificacao": {"titulo": _s(clas.get("titulo")),
                          "times": [{"nome": _s(t.get("nome")), "v": _int(t.get("v")), "d": _int(t.get("d")),
                                     "destaque": bool(t.get("destaque"))}
                                    for t in (clas.get("times") or []) if isinstance(t, dict)][:8]},
        "outros": [{"casa": _s(o.get("casa")), "fora": _s(o.get("fora")),
                    "placar_casa": _int(o.get("placar_casa")), "placar_fora": _int(o.get("placar_fora")),
                    "status": _s(o.get("status"))}
                   for o in (d.get("outros") or []) if isinstance(o, dict)][:6],
    }


def n_mural(d: dict[str, Any]) -> dict[str, Any]:
    wifi = d.get("wifi") if isinstance(d.get("wifi"), dict) else {}
    ssid, senha = _s(wifi.get("ssid")).strip(), _s(wifi.get("senha"))
    seg = _s(wifi.get("seguranca"), "WPA").upper()
    matriz: list[str] = []
    if ssid:
        def esc(x: str) -> str:
            return "".join("\\" + c if c in '\\;,:"' else c for c in x)
        payload = f"WIFI:T:{'nopass' if seg == 'NENHUMA' else seg};S:{esc(ssid)};"
        payload += f"P:{esc(senha)};;" if seg != "NENHUMA" else ";"
        matriz = qr_matrix(payload)
    toc = d.get("tocando") if isinstance(d.get("tocando"), dict) else {}
    fotos = [f for f in (d.get("fotos") or []) if isinstance(f, str)]
    return {"wifi": {"ssid": ssid, "seguranca": seg, "matriz": matriz},
            "fotos": fotos[:12],
            "tocando": {"musica": _s(toc.get("musica")), "artista": _s(toc.get("artista")),
                        "linha": _s(toc.get("linha")), "proxima": _s(toc.get("proxima")),
                        "progresso": max(0, min(100, _int(toc.get("progresso")) or 0))}}


def n_rede(d: dict[str, Any]) -> dict[str, Any]:
    disp = []
    for x in d.get("dispositivos") or []:
        x = _obj(x, "rede", "dispositivos")
        host = _s(x.get("host")).strip()
        if not _HOST_RE.fullmatch(host):
            raise ValueError(f"rede: host inválido: {host!r} (use IP ou nome, ex.: 192.168.0.1)")
        disp.append({"nome": _s(x.get("nome"), host), "host": host, "descricao": _s(x.get("descricao"))})
    return {"dispositivos": disp[:16]}


def _host(d: dict[str, Any], tela: str) -> str:
    """Endereço opcional; vazio = usar a variável de ambiente."""
    host = _s(d.get("host")).strip()
    if host and not _HOST_RE.fullmatch(host):
        raise ValueError(f"{tela}: host inválido: {host!r} (use IP ou nome)")
    return host


def n_kronos(d: dict[str, Any]) -> dict[str, Any]:
    return {"host": _host(d, "kronos")}


def n_meshtastic(d: dict[str, Any]) -> dict[str, Any]:
    return {"host": _host(d, "meshtastic"), "mostrar_mensagens": bool(d.get("mostrar_mensagens", True))}


def n_vazio(d: dict[str, Any]) -> dict[str, Any]:
    return {}


# --------------------------------------------------------------------------- #
# Catálogo
# --------------------------------------------------------------------------- #
Normalizer = Callable[[dict[str, Any]], dict[str, Any]]

SCREENS: dict[str, dict[str, Any]] = {
    "boas_vindas": {"label": "Boas-vindas", "fonte": "local", "norm": n_vazio, "exemplo": {}},
    "hermes": {"label": "Painel do Hermes", "fonte": "hermes", "norm": n_hermes, "exemplo": {
        "tarefa": "Montando o resumo do dia", "origem": "Telegram", "status": "processando",
        "ferramentas": [{"nome": "calendar.list_events", "duracao": "0,8 s", "status": "ok"},
                        {"nome": "hermes-monitor.exibir_agenda", "status": "rodando"}]}},
    "llm": {"label": "Monitor do LLM", "fonte": "local", "norm": n_vazio, "exemplo": {}},
    "avatar": {"label": "Rosto do agente", "fonte": "hermes", "norm": n_avatar, "exemplo": {
        "estado": "pensando", "fala": "Você tem dois compromissos hoje à tarde."}},
    "ambiente": {"label": "Ambiente (relógio)", "fonte": "composta", "norm": n_vazio, "exemplo": {}},
    "agenda": {"label": "Agenda", "fonte": "hermes", "norm": n_agenda, "exemplo": {
        "titulo": "Hoje", "eventos": [
            {"inicio": "16:00", "fim": "18:00", "titulo": "Ensaio do louvor", "local": "Templo", "nota": "levar cifras"},
            {"inicio": "19:30", "titulo": "Culto", "nota": "Escala de som: você"}],
        "tarefas": {"feitas": 3, "total": 5}}},
    "diakonia": {"label": "Diakonia", "fonte": "hermes", "norm": n_diakonia, "exemplo": {
        "titulo": "Culto de domingo 19h",
        "escala": [{"ministerio": "Louvor", "voluntario": "Nome", "status": "chegou"},
                   {"ministerio": "Som", "voluntario": "Nome", "status": "a_caminho"},
                   {"ministerio": "Kids", "voluntario": "Nome", "status": "falta"}],
        "equipamentos": [{"nome": "Mesa de som", "status": "online"}, {"nome": "Stream", "status": "aguardando"}],
        "avisos": ["Ceia no próximo domingo"]}},
    "diakopad": {"label": "DiakoPad", "fonte": "hermes", "norm": n_diakopad, "exemplo": {
        "cena": "Culto — Abertura", "kit": "Acoustic Worship", "tocando": True, "bpm": 92,
        "compasso": "4/4", "tempo_atual": 2, "passo": 5, "metronomo": True,
        "pads": [{"nome": "Kick", "ativo": True}, {"nome": "Snare"}, {"nome": "Hi-hat"}, {"nome": "Crash"}],
        "sequencer": [{"nome": "Kick", "passos": [1, 0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0]},
                      {"nome": "Snare", "passos": [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0]}]}},
    "rede": {"label": "Rede e casa", "fonte": "local", "norm": n_rede, "exemplo": {
        "dispositivos": [{"nome": "roteador", "host": "192.168.0.1"},
                         {"nome": "diakopad-pi", "host": "diakopad-pi.local", "descricao": "DiakoPad"}]}},
    "kronos": {"label": "Kronos (hora GPS/NTP)", "fonte": "local", "norm": n_kronos,
               "exemplo": {"host": "kronos.local"}},
    "meshtastic": {"label": "Meshtastic", "fonte": "local", "norm": n_meshtastic,
                   "exemplo": {"host": "meshtastic.local", "mostrar_mensagens": True}},
    "nfl": {"label": "NFL ao vivo", "fonte": "hermes", "norm": n_nfl, "exemplo": {
        "titulo": "NFL · Semana 14",
        "jogo": {"casa": {"sigla": "KC", "nome": "Chiefs", "placar": 24, "recorde": "10-2", "timeouts": 2},
                 "fora": {"sigla": "BUF", "nome": "Bills", "placar": 17, "recorde": "9-3", "timeouts": 3},
                 "quarto": "Q4", "relogio": "2:14", "situacao": "Extra point a seguir", "posse": "casa",
                 "evento": "touchdown", "destaque": "Jogador corre 12 jardas para o TD",
                 "campanha": {"jogadas": 9, "jardas": 75, "tempo": "4:31", "inicio": 25, "fim": 100}},
        "classificacao": {"titulo": "AFC West", "times": [
            {"nome": "Chiefs", "v": 10, "d": 2, "destaque": True}, {"nome": "Chargers", "v": 8, "d": 4}]},
        "outros": [{"casa": "PHI", "fora": "DAL", "placar_casa": 27, "placar_fora": 20, "status": "FINAL"},
                   {"casa": "MIA", "fora": "NYJ", "status": "SEG 22:15"}]}},
    "mural": {"label": "Mural e mídia", "fonte": "admin", "norm": n_mural, "exemplo": {
        "wifi": {"ssid": "Casa_Visitas", "senha": "troque-esta-senha", "seguranca": "WPA"},
        "tocando": {"musica": "Música", "artista": "Artista", "linha": "linha atual", "proxima": "próxima linha",
                    "progresso": 40}, "fotos": []}},
    "previsao_tempo": {"label": "Previsão do tempo", "fonte": "hermes", "norm": n_previsao, "exemplo": {
        "local": "São Paulo, SP", "dias": [
            {"dia": "Hoje", "condicao": "chuva", "temp_max": 24, "temp_min": 17, "descricao": "Pancadas", "umidade": 80},
            {"dia": "Amanhã", "condicao": "sol", "temp_max": 28, "temp_min": 18, "descricao": "Ensolarado"}]}},
    "noticias": {"label": "Notícias", "fonte": "hermes", "norm": n_noticias, "exemplo": {
        "titulo": "Últimas Notícias", "fonte": "Fonte",
        "itens": [{"titulo": "Manchete", "resumo": "Resumo curto.", "categoria": "Geral", "tempo": "há 30 min"}]}},
    "tarefas": {"label": "Tarefas", "fonte": "hermes", "norm": n_tarefas, "exemplo": {
        "titulo": "Hoje", "itens": [{"texto": "Comprar pão", "feito": False, "prioridade": "alta"},
                                    {"texto": "Pagar conta", "feito": True}]}},
    "metricas": {"label": "Métricas", "fonte": "hermes", "norm": n_metricas, "exemplo": {
        "titulo": "Sistema", "metricas": [{"label": "CPU", "valor": 42, "unidade": "%"},
                                          {"label": "RAM", "valor": 6, "max": 8, "unidade": "GB"}]}},
    "alerta": {"label": "Alerta", "fonte": "hermes", "norm": n_alerta, "exemplo": {
        "texto": "BACKUP OK", "nivel": "info", "subtitulo": "concluído às 03:00"}},
    "qrcode": {"label": "QR Code", "fonte": "hermes", "norm": n_qrcode, "exemplo": {
        "conteudo": "https://exemplo.com", "legenda": "Aponte a câmera"}},
    "tabela": {"label": "Tabela", "fonte": "hermes", "norm": n_tabela, "exemplo": {
        "titulo": "Vendas", "colunas": ["Produto", "Qtd"], "linhas": [["Café", "12"], ["Pão", "30"]]}},
    "grafico": {"label": "Gráfico", "fonte": "hermes", "norm": n_grafico, "exemplo": {
        "titulo": "Temperatura", "unidade": "°C", "series": [{"label": "Seg", "valor": 23}, {"label": "Ter", "valor": 27}]}},
    "jogos_futebol": {"label": "Futebol", "fonte": "hermes", "norm": n_jogos, "exemplo": {
        "titulo": "Rodada 15", "jogos": [{"time_casa": "Flamengo", "time_fora": "Palmeiras", "placar_casa": 2,
                                          "placar_fora": 1, "status": "encerrado"}]}},
    "markdown": {"label": "Texto (Markdown)", "fonte": "hermes", "norm": n_vazio, "exemplo": {}},
}

TITULOS: dict[str, str] = {
    "boas_vindas": "⌂  BOAS-VINDAS", "hermes": "AGENTE", "llm": "LLM LOCAL", "avatar": "JARVIS",
    "ambiente": "AMBIENTE", "agenda": "AGENDA", "diakonia": "DIAKONIA", "diakopad": "DIAKOPAD",
    "rede": "REDE DA CASA", "kronos": "KRONOS", "meshtastic": "MESHTASTIC", "nfl": "NFL AO VIVO", "mural": "MURAL", "previsao_tempo": "PREVISÃO DO TEMPO",
    "noticias": "NOTÍCIAS", "tarefas": "TAREFAS", "metricas": "MÉTRICAS", "alerta": "ALERTA",
    "qrcode": "QR CODE", "tabela": "TABELA", "grafico": "GRÁFICO", "jogos_futebol": "JOGOS DE FUTEBOL",
    "markdown": "PAINEL PRINCIPAL",
}

# Telas que precisam de dados enviados antes de poderem aparecer.
PRECISA_DADOS = {k for k, v in SCREENS.items() if v["fonte"] in {"hermes", "admin"}} - {"hermes", "avatar"}
