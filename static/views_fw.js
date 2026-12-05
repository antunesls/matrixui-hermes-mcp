// Hermes Web Display — telas do firewall OPNsense (dados de web_firewall.py).
// Mesmas regras de views.js: texto sempre via textContent, SVG a partir de números.
"use strict";

// ----------------------------------------------------------------- helpers
function fwMb(v) {
  if (v === null || v === undefined) return "—";
  if (v >= 100) return Math.round(v).toLocaleString("pt-BR");
  if (v >= 1) return v.toLocaleString("pt-BR", { maximumFractionDigits: 1 });
  return v.toLocaleString("pt-BR", { maximumFractionDigits: 2 });
}
const fwN = (n) => (n === null || n === undefined ? "—" : Number(n).toLocaleString("pt-BR"));
function fwUptime(s) {
  if (!s && s !== 0) return "—";
  const d = Math.floor(s / 86400), hh = Math.floor((s % 86400) / 3600), mm = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${hh}h` : hh ? `${hh}h ${pad2(mm)}min` : mm + " min";
}
function fwStat(rotulo, valor, unidade, cor, sub) {
  return h("div.stat", h("div.k", rotulo),
    h("div.stat-v" + (cor ? "." + cor : ""), valor, unidade ? h("span.unit", " " + unidade) : null),
    sub ? h("div.fw-sub", sub) : null);
}
// Soma ponto a ponto séries alinhadas pelo fim (vários links de internet).
function fwSomar(series) {
  const n = Math.max(0, ...series.map((s) => s.length));
  const out = new Array(n).fill(0);
  for (const s of series) s.forEach((v, i) => { out[n - s.length + i] += v || 0; });
  return out;
}
// Gráfico de área (download) + linha (upload).
function fwGrafico(rx, tx) {
  const W = 600, H = 170;
  const n = Math.max(rx.length, 2);
  const top = Math.max(1, ...rx, ...tx) * 1.1;
  const x = (i) => ((i * W) / (n - 1)).toFixed(1);
  const y = (v) => (H - (v / top) * (H - 6) - 2).toFixed(1);
  const pts = (vals) => vals.map((v, i) => `${x(i)},${y(v)}`).join(" ");
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", class: "fw-graf", role: "img",
                         "aria-label": "tráfego da internet na última hora" });
  for (const f of [0.25, 0.5, 0.75]) g.append(svg("line", { x1: 0, x2: W, y1: H * f, y2: H * f, class: "fw-grade" }));
  if (rx.length > 1) {
    g.append(svg("polygon", { points: `0,${H} ${pts(rx)} ${x(rx.length - 1)},${H}`, class: "fw-area" }));
    g.append(svg("polyline", { points: pts(rx), class: "fw-linha rx" }));
    g.append(svg("polyline", { points: pts(tx), class: "fw-linha tx" }));
  }
  return h("div.fw-graf-wrap", g, h("span.fw-escala", fwMb(top / 1.1) + " Mb/s"));
}
function fwBarras(vals, cor) {
  const W = 600, H = 120, n = vals.length || 1, top = Math.max(1, ...vals);
  const bw = W / n;
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", class: "fw-barras", role: "img" });
  vals.forEach((v, i) => {
    const hh = v ? Math.max(3, (v / top) * (H - 4)) : 0;
    if (hh) g.append(svg("rect", { x: (i * bw + 1).toFixed(1), y: (H - hh).toFixed(1), width: Math.max(1, bw - 2).toFixed(1),
                                    height: hh.toFixed(1), fill: cor, rx: 1.5 }));
  });
  g.append(svg("line", { x1: 0, x2: W, y1: H - 0.5, y2: H - 0.5, stroke: "#30363d" }));
  return h("div.fw-barras-wrap", g, h("div.fw-eixo", h("span", "-60 min"), h("span", "-30"), h("span", "agora")));
}
function fwRanking(itens, cor, rotulo) {
  const top = Math.max(1, ...itens.map((i) => i.n));
  const lista = h("div.fw-rank");
  if (!itens.length) lista.append(semDados("Nada na última hora."));
  for (const i of itens) {
    const b = h("div.fw-rank-b");
    b.style.width = Math.max(3, (i.n / top) * 100) + "%";
    b.style.background = cor;
    lista.append(h("div.fw-rank-l", h("span.fw-rank-n", rotulo(i)), h("span.fw-rank-t", b), h("span.fw-rank-v", fwN(i.n))));
  }
  return lista;
}
// Tela sem dados: não configurada, conectando ou sem contato.
function fwSem(d) {
  const cfg = d.estado === "sem_config";
  const titulo = cfg ? "Firewall não configurado" : d.estado === "conectando" ? "Conectando ao firewall…" : "SEM CONTATO";
  const sub = cfg ? "Informe o endereço e a chave da API em /admin → Firewall · visão geral → Editar."
    : d.erro || (d.ha_s ? "Último dado há " + duracao(d.ha_s / 60) + "." : "Aguardando a primeira leitura.");
  content.append(h("div.alerta." + (cfg || d.estado === "conectando" ? "info" : "aviso"),
    h("div.alerta-nivel", "OPNSENSE" + (d.url ? " · " + d.url.replace(/^https:\/\//, "") : "")),
    h("div.big-text", titulo), h("div.alerta-sub", sub)));
}
const FW_NIVEL = { ok: "var(--green)", aviso: "var(--yellow)", down: "var(--red)" };
// "online · 8 ms · perda 0%" quando há leitura do gateway; senão, pelo tráfego.
function fwGwTexto(g) {
  return [g.nivel === "ok" ? "online" : g.texto.toLowerCase(), g.delay_ms !== null ? nf1.format(g.delay_ms) + " ms" : null,
          g.perda_pct !== null ? "perda " + nf1.format(g.perda_pct) + "%" : null].filter(Boolean).join(" · ");
}
function fwLink(w) {
  const g = w.gateway;
  const cor = g ? FW_NIVEL[g.nivel] : w.online ? "var(--green)" : "var(--red)";
  const sub = g ? fwGwTexto(g) : w.online ? "online · com tráfego" : "sem tráfego há mais de 90 s";
  return h("div.fw-link" + (w.online ? "" : ".off"),
    dot(cor),
    h("div", h("b", w.nome), h("div.fw-sub", sub)),
    h("div.fw-link-v", h("span.green", "↓ " + fwMb(w.rx_mbps)), h("span.cyan", "↑ " + fwMb(w.tx_mbps))),
    h("div.fw-sub.r", w.hoje_gb !== null ? nf1.format(w.hoje_gb) + " GB hoje" : ""));
}

Object.assign(VIEWS, {
  // A · visão geral
  firewall(s) {
    const d = s.dados;
    if (d.estado !== "ok") return fwSem(d);
    const net = d.internet, S = d.sistema || {}, pf = d.pf || {};
    const rx = fwSomar(d.wans.map((w) => w.hist_rx)), tx = fwSomar(d.wans.map((w) => w.hist_tx));
    const internet = box("INTERNET · " + (d.nome || "OPNSENSE").toUpperCase(), "green",
      h("div.stat-row",
        fwStat("DOWNLOAD", fwMb(net.rx_mbps), "Mb/s", "green"),
        fwStat("UPLOAD", fwMb(net.tx_mbps), "Mb/s", "cyan"),
        fwStat("HOJE", nf1.format(net.hoje_gb), "GB", "", "desde que o monitor ligou"),
        fwStat("PICO HOJE", fwMb(net.pico_mbps), "Mb/s", "yellow")),
      fwGrafico(rx, tx),
      h("div.fw-legenda", h("span.green", "■ download"), h("span.cyan", "— upload"),
        h("span.dim", rx.length > 1 ? `últimos ${Math.round(rx.length / 2)} min` : "o histórico aparece em 1 minuto")));
    const linhas = d.wans.length ? d.wans.map(fwLink) : [semDados("Nenhuma WAN encontrada.")];
    for (const g of d.outros_gateways || []) {
      linhas.push(h("div.fw-link", dot(FW_NIVEL[g.nivel]), h("div", h("b", g.nome), h("div.fw-sub", fwGwTexto(g))),
        h("span"), h("div.fw-sub.r", "gateway")));
    }
    const links = box("LINKS DE INTERNET", "", ...linhas,
      d.gateways_ok ? null : h("div.fw-sub", "latência e perda: libere “System: Gateways” para o usuário hermes-monitor"));

    const mem = S.mem || {}, X = d.extra || {};
    const cores = h("div.fw-cores");
    (S.nucleos || []).forEach((p, i) => cores.append(h("div.fw-core", h("span.k", "CPU" + i), barra(p), h("span.fw-core-v", Math.round(p) + "%"))));
    const estPct = pf.limite ? (pf.estados / pf.limite) * 100 : 0;
    const sistema = box("SISTEMA", "",
      h("div.stat-row",
        fwStat("CPU", dash(S.cpu), "%", S.cpu >= 85 ? "red" : S.cpu >= 60 ? "yellow" : "green"),
        fwStat("MEMÓRIA", dash(mem.pct), "%", "", mem.total_gb ? `${nf1.format(mem.usado_gb)} de ${nf1.format(mem.total_gb)} GB` : ""),
        fwStat("ESTADOS", fwN(pf.estados), "", "cyan", pf.limite ? nf1.format(estPct) + "% do limite" : ""),
        fwStat("LIGADO HÁ", fwUptime(S.uptime_s), "", "", S.load ? "carga " + S.load.map((l) => nf1.format(l)).join(" · ") : "")),
      cores,
      h("div.stat-row.compacto.fw-extra",
        fwStat("TEMPERATURA", dash(X.temp), "°", X.temp >= 80 ? "red" : X.temp >= 65 ? "yellow" : ""),
        fwStat("DISCO", dash((X.disco || {}).pct), "%", "", X.disco ? `${X.disco.usado} de ${X.disco.total}` : ""),
        fwStat("OPNSENSE", X.versao || "—", "", X.atualizacao ? "yellow" : "",
               X.atualizacao ? "atualização disponível" : X.atualizacao === false ? "atualizado" : "")));
    const lista = h("div.fw-ifs", h("div.fw-if.hd", h("span.k", "REDE"), h("span.k.r", "↓ Mb/s"), h("span.k.r", "↑ Mb/s")));
    for (const i of d.interfaces) {
      lista.append(h("div.fw-if" + (i.parada ? ".parada" : ""), h("span", i.nome),
        h("span.r.green", fwMb(i.rx_mbps)), h("span.r.cyan", fwMb(i.tx_mbps))));
    }
    const procs = h("div.fw-procs");
    for (const p of (S.processos || []).slice(0, 4)) procs.append(h("div.fw-proc", h("span", p.nome), h("span.r.dim", nf1.format(p.cpu) + "%")));
    content.append(h("div.g.g-fw", h("div.col", internet, links),
      h("div.col", sistema, box("INTERFACES", "", lista), box("PROCESSOS", "", procs))));
  },

  // B · segurança
  fw_seguranca(s) {
    const d = s.dados;
    if (d.estado !== "ok") return fwSem(d);
    const B = d.bloqueios, pf = d.pf || {};
    const tab = h("div.fw-tab", h("div.fw-tr.hd", ...["HORA", "ORIGEM", "DESTINO", "REDE", "REGRA"].map((t) => h("span.k", t))));
    for (const b of B.recentes.slice(0, 11)) {
      tab.append(h("div.fw-tr",
        h("span.dim", b.hora),
        h("span", h("b", b.nome || b.origem), b.nome ? h("div.fw-sub", b.origem) : null),
        h("span", b.destino + (b.porta ? ":" + b.porta : ""), h("div.fw-sub", [b.proto.toUpperCase(), b.servico].filter(Boolean).join(" · "))),
        h("span.yellow", b.iface), h("span.dim", b.regra || "—")));
    }
    if (!B.recentes.length) tab.append(semDados("Nenhum bloqueio registrado na última hora."));
    const vivo = box("BLOQUEIOS AO VIVO", "red", tab,
      h("div.fw-sub", `últimos ${B.recentes.length} de ${fwN(B.ultima_hora)} na última hora · só regras com log ligado`));
    const resumo = h("div.stat-row",
      fwStat("BLOQUEIOS HOJE", fwN(B.hoje), "", "red", "desde que o monitor ligou"),
      fwStat("ÚLTIMA HORA", fwN(B.ultima_hora), "", "yellow"),
      fwStat("CONEXÕES NOVAS", dash(pf.novos_s), "/s", "cyan", "state mismatch: " + fwN(pf.mismatch)));
    const porMin = box("BLOQUEIOS POR MINUTO", "", fwBarras(B.por_min, "var(--red)"));
    const origens = box("ORIGENS QUE MAIS TENTARAM", "", fwRanking(B.origens, "var(--red)", (i) => i.nome || i.ip));
    const portas = box("PORTAS MAIS BLOQUEADAS", "", fwRanking(B.portas, "var(--yellow)",
      (i) => i.porta + (i.servico ? " " + i.servico : "")));
    content.append(h("div.g.g-fw-seg", vivo, h("div.col", resumo, porMin, h("div.fw-dupla", origens, portas))));
  },

  // C · tráfego e dispositivos
  fw_trafego(s) {
    const d = s.dados;
    if (d.estado !== "ok") return fwSem(d);
    const top = Math.max(1, ...d.top.map((t) => t.rx_mbps + t.tx_mbps));
    const lista = h("div.fw-top", h("div.fw-hr.hd", h("span.k", "DISPOSITIVO"), h("span.k", "USO (↓ VERDE · ↑ CIANO)"),
      h("span.k.r", "↓ Mb/s"), h("span.k.r", "↑")));
    for (const t of d.top.slice(0, 9)) {
      const bd = h("i"), bu = h("i.tx");
      bd.style.width = ((t.rx_mbps / top) * 100).toFixed(1) + "%";
      bu.style.width = ((t.tx_mbps / top) * 100).toFixed(1) + "%";
      lista.append(h("div.fw-hr", h("span", h("b", t.nome || t.ip), t.nome ? h("div.fw-sub", t.ip) : null),
        h("span.fw-bb", bd, bu), h("span.r.green.m", fwMb(t.rx_mbps)), h("span.r.cyan.m", fwMb(t.tx_mbps))));
    }
    if (!d.top.length) lista.append(semDados(d.top_ha_s === null ? "Medindo… (leva uns 30 s)" : "Nenhum tráfego agora."));
    const quem = box("QUEM ESTÁ USANDO A REDE · AGORA", "", lista,
      h("div.fw-sub", d.top_ifaces.length ? "redes: " + d.top_ifaces.join(", ") + (d.top_ha_s !== null ? ` · medido há ${d.top_ha_s} s` : "") : ""));

    const D = d.dispositivos;
    const disp = h("div.stat-row",
      fwStat("DISPOSITIVOS ONLINE", fwN(D.online), "", "green", `de ${fwN(D.total)} no DHCP`),
      fwStat("NOVOS · 24 H", fwN(D.novos.length), "", D.novos.length ? "yellow" : ""));
    const redes = box("ONLINE POR REDE", "", fwRanking(D.por_iface, "var(--cyan)", (i) => i.nome));
    const vpnL = h("div.fw-vpn");
    for (const v of d.vpn) {
      const ok = /^(ok|up|connected)$/i.test(v.status);
      vpnL.append(h("div.fw-vp", dot(ok ? "var(--green)" : "var(--dim)"), h("b", v.nome),
        h("span.dim.r", [v.tipo === "server" ? "servidor" : v.tipo, v.endereco, v.desde].filter(Boolean).join(" · "))));
    }
    if (!d.vpn.length) vpnL.append(semDados("Nenhuma VPN ativa."));
    const vpn = box("VPN · OPENVPN", "green", vpnL);
    let novo;
    if (D.novos.length) {
      const n = D.novos[0];
      novo = box("DISPOSITIVO NOVO NA REDE", "yellow", h("div.big-text.sm", `${n.nome} · ${n.ip}`),
        h("div.dim", [n.mac && "MAC " + n.mac, n.fabricante, n.iface, "primeira vez às " + n.hora].filter(Boolean).join(" · ")),
        D.novos.length > 1 ? h("div.fw-sub", "e mais " + (D.novos.length - 1) + " nas últimas 24 h") : null);
    } else {
      novo = box("DISPOSITIVO NOVO NA REDE", "", semDados("Nenhum aparelho novo nas últimas 24 h."));
    }
    content.append(h("div.g.g-fw-tr", quem, h("div.col", disp, vpn, redes, novo)));
  },

  // D · painel de parede
  fw_parede(s) {
    const d = s.dados;
    if (d.estado !== "ok") return fwSem(d);
    const on = d.wans.filter((w) => w.online), S = d.sistema || {}, net = d.internet;
    const tile = (rotulo, valor, unidade, sub, cor, extra) => h("div.fw-tile" + (extra || ""), h("div.fw-tk", rotulo),
      h("div.fw-tv" + (cor ? "." + cor : ""), valor, unidade ? h("span.fw-tu", " " + unidade) : null), h("div.fw-ts", sub || ""));
    const nuvem = [...d.vpn].filter((v) => /^(ok|up|connected)$/i.test(v.status));
    content.append(h("div.fw-parede",
      tile("INTERNET", on.length ? "ONLINE" : "OFFLINE", "",
           on.map((w) => w.gateway && w.gateway.delay_ms !== null ? `${w.nome} · ${nf1.format(w.gateway.delay_ms)} ms` : w.nome).join(" · ")
             || "nenhum link no ar",
           on.length ? "green" : "red", on.length ? "" : ".alerta-t"),
      tile("DOWNLOAD", fwMb(net.rx_mbps), "Mb/s", "pico hoje " + fwMb(net.pico_mbps) + " Mb/s", "green"),
      tile("UPLOAD", fwMb(net.tx_mbps), "Mb/s", nf1.format(net.hoje_gb) + " GB trafegados hoje", "cyan"),
      tile("BLOQUEIOS HOJE", fwN(d.bloqueios.hoje), "", "+" + fwN(d.bloqueios.ultima_hora) + " na última hora", "red"),
      tile("DISPOSITIVOS", fwN(d.dispositivos.online), "online",
           d.dispositivos.novos.length ? d.dispositivos.novos.length + " novo(s) hoje" : "nenhum aparelho novo", "",
           d.dispositivos.novos.length ? ".aviso-t" : ""),
      tile("FIREWALL", dash(S.cpu), "% CPU",
           [(d.extra || {}).temp != null ? dash(d.extra.temp) + "°" : null, `memória ${dash((S.mem || {}).pct)}%`,
            "ligado há " + fwUptime(S.uptime_s), nuvem.length ? "VPN " + nuvem.length : null,
            (d.extra || {}).atualizacao ? "atualização disponível" : null].filter(Boolean).join(" · "),
           S.cpu >= 85 ? "red" : "", (d.extra || {}).atualizacao ? ".aviso-t" : "")));
  },
});
