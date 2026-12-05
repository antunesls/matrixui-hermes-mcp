// Hermes Web Display — telas do modo web (fase 3 + telas do gerenciamento).
// Mesmas regras do app.js: texto sempre via textContent; SVG montado com
// createElementNS a partir de números. Cada view pode registrar timers com
// every(); eles são limpos ao trocar de tela.
"use strict";

// ----------------------------------------------------------------- helpers
const SVGNS = "http://www.w3.org/2000/svg";
function svg(tag, attrs, ...kids) {
  const n = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, String(v));
  kids.forEach((k) => k && n.append(k));
  return n;
}
// h("div.a.b", "texto", filho, ...) — atalho para montar árvores.
function h(spec, ...kids) {
  const [tag, ...cls] = spec.split(".");
  const n = document.createElement(tag || "div");
  if (cls.length) n.className = cls.join(" ");
  for (const k of kids) {
    if (k === null || k === undefined || k === false) continue;
    n.append(k instanceof Node ? k : String(k));
  }
  return n;
}
function box(titulo, cor, ...kids) {
  const b = h("section.box" + (cor ? "." + cor : ""), h("div.box-title", titulo), ...kids);
  return b;
}
const pad2 = (n) => String(n).padStart(2, "0");
const nf1 = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });
const dash = (v, suf = "") => (v === null || v === undefined || Number.isNaN(v) ? "—" : nf1.format(v) + suf);

function minutos(hhmm) {
  const m = /^(\d{1,2}):(\d{2})$/.exec(hhmm || "");
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}
function agoraMin() {
  const d = new Date();
  return d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60;
}
function duracao(min) {
  min = Math.max(0, Math.round(min));
  if (min < 1) return "agora";
  if (min < 60) return min + " min";
  return Math.floor(min / 60) + "h" + pad2(min % 60);
}
// Próximo evento (ou o que está acontecendo) da agenda.
function proximoEvento(agenda) {
  if (!agenda || !agenda.eventos) return null;
  const now = agoraMin();
  for (const e of agenda.eventos) {
    const ini = minutos(e.inicio), fim = minutos(e.fim) ?? (ini !== null ? ini + 60 : null);
    if (ini === null) continue;
    if (now < ini) return { e, falta: ini - now, agora: false };
    if (now < fim) return { e, falta: fim - now, agora: true };
  }
  return null;
}
function sparkline(valores, cor, max) {
  const W = 300, H = 80;
  const vals = valores && valores.length ? valores : [0];
  const top = max ?? Math.max(1, ...vals);
  const step = vals.length > 1 ? W / (vals.length - 1) : W;
  const pts = vals.map((v, i) => `${(i * step).toFixed(1)},${(H - (v / top) * (H - 4) - 2).toFixed(1)}`).join(" ");
  return svg("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", class: "spark", role: "img" },
    svg("line", { x1: 0, y1: H - 1, x2: W, y2: H - 1, stroke: "#30363d" }),
    svg("polyline", { points: pts, fill: "none", stroke: cor, "stroke-width": 2.5,
                      "vector-effect": "non-scaling-stroke", "stroke-linejoin": "round" }));
}
function barra(pct, cor) {
  const b = h("div.bar-h"), f = h("div.bar-f");
  f.style.width = Math.max(0, Math.min(100, pct || 0)) + "%";
  f.style.background = cor || limiar(pct);
  b.append(f);
  return b;
}
const limiar = (pct) => (pct >= 85 ? "var(--red)" : pct >= 60 ? "var(--yellow)" : "var(--green)");
function dot(cor) {
  const d = h("span.dot-s");
  d.style.background = cor;
  return d;
}
function qrSvg(matriz, cls) {
  const n = matriz.length, q = 2;
  let d = "";
  matriz.forEach((linha, y) => {
    for (let x = 0; x < linha.length; x++) if (linha[x] === "1") d += `M${x + q} ${y + q}h1v1h-1z`;
  });
  return svg("svg", { viewBox: `0 0 ${n + 2 * q} ${n + 2 * q}`, class: cls || "qr", "shape-rendering": "crispEdges",
                      role: "img", "aria-label": "QR code" },
    svg("rect", { width: n + 2 * q, height: n + 2 * q, fill: "#fff" }),
    svg("path", { d, fill: "#0a0e14" }));
}
function semDados(msg) {
  return h("div.empty", msg);
}

// Ícones de tempo (SVG simples, sem depender de fonte de emoji no Pi).
const NUVEM = "M9 30h21a8 8 0 0 0 0-16 10 10 0 0 0-19-2A7 7 0 0 0 9 30z";
function wxIcon(cond) {
  const s = svg("svg", { viewBox: "0 0 40 40", class: "wx", "aria-hidden": "true" });
  const sol = (cx, cy, r) => {
    s.append(svg("circle", { cx, cy, r, fill: "var(--yellow)" }));
    for (let i = 0; i < 8; i++) {
      const a = (i * Math.PI) / 4, r1 = r + 3, r2 = r + 7;
      s.append(svg("line", { x1: cx + r1 * Math.cos(a), y1: cy + r1 * Math.sin(a), x2: cx + r2 * Math.cos(a),
                             y2: cy + r2 * Math.sin(a), stroke: "var(--yellow)", "stroke-width": 2.5, "stroke-linecap": "round" }));
    }
  };
  const nuvem = (cor) => s.append(svg("path", { d: NUVEM, fill: cor }));
  switch (cond) {
    case "sol": sol(20, 20, 8); break;
    case "nuvem": sol(13, 13, 6); nuvem("#c9d1d9"); break;
    case "nublado": nuvem("#8b949e"); break;
    case "chuva":
      nuvem("#8b949e");
      for (const x of [13, 20, 27]) s.append(svg("line", { x1: x, y1: 33, x2: x - 2, y2: 38, stroke: "var(--cyan)", "stroke-width": 2.5, "stroke-linecap": "round" }));
      break;
    case "tempestade":
      nuvem("#6e7681");
      s.append(svg("polygon", { points: "21,27 15,35 20,35 17,40 26,31 21,31 24,27", fill: "var(--yellow)" }));
      break;
    case "neve":
      nuvem("#c9d1d9");
      for (const x of [13, 20, 27]) s.append(svg("circle", { cx: x, cy: 35, r: 1.8, fill: "#fff" }));
      break;
    case "neblina":
      for (const y of [14, 21, 28]) s.append(svg("line", { x1: 6, y1: y, x2: 34, y2: y, stroke: "#8b949e", "stroke-width": 3, "stroke-linecap": "round" }));
      break;
    default: nuvem("#c9d1d9");
  }
  return s;
}

// --------------------------------------------------------- fase 3 (painel)
Object.assign(VIEWS, {
  metricas(s) {
    const d = s.dados;
    content.append(h("h2.headline", d.titulo));
    const grid = h("div.metric-grid");
    for (const m of d.metricas) {
      const v = h("div.metric-val", nf1.format(m.valor), h("span.unit", m.unidade ? " " + m.unidade : ""));
      v.style.color = limiar(m.pct);
      grid.append(h("div.metric", h("div.k", m.label), v, barra(m.pct),
                    h("div.metric-max", `de ${nf1.format(m.max)}${m.unidade ? " " + m.unidade : ""} · ${Math.round(m.pct)}%`)));
    }
    content.append(grid);
  },

  alerta(s) {
    const d = s.dados;
    const a = h("div.alerta." + d.nivel, h("div.alerta-nivel", { info: "INFORMAÇÃO", aviso: "ATENÇÃO", critico: "CRÍTICO" }[d.nivel]),
                h("div.alerta-texto", d.texto), d.subtitulo ? h("div.alerta-sub", d.subtitulo) : null);
    content.append(a);
    const t = a.querySelector(".alerta-texto");
    t.style.fontSize = Math.max(3, Math.min(11, 70 / Math.max(4, d.texto.length))) + "rem";
  },

  qrcode(s) {
    const d = s.dados;
    const wrap = h("div.qr-wrap", qrSvg(d.matriz), d.legenda ? h("div.qr-legenda", d.legenda) : null,
                   h("div.qr-conteudo", d.conteudo));
    content.append(wrap);
  },

  tarefas(s) {
    const d = s.dados;
    const feitas = d.itens.filter((t) => t.feito).length, total = d.itens.length;
    const pct = total ? (100 * feitas) / total : 0;
    content.append(h("h2.headline", d.titulo, h("span.meta", `${feitas} de ${total} feitas`)),
                   barra(pct, "var(--green)"));
    const cols = h("div.task-cols");
    for (const [p, nome, cor] of [["alta", "ALTA", "red"], ["media", "MÉDIA", "yellow"], ["baixa", "BAIXA", "cyan"]]) {
      const itens = d.itens.filter((t) => t.prioridade === p);
      if (!itens.length) continue;
      const col = h("div.task-col", h("div.k." + cor, "PRIORIDADE " + nome));
      for (const t of itens) col.append(h("div.task" + (t.feito ? ".done" : ""), h("span.chk", t.feito ? "✓" : ""), t.texto));
      cols.append(col);
    }
    content.append(cols);
  },

  noticias(s) {
    const d = s.dados;
    content.append(h("h2.headline", d.titulo, d.fonte ? h("span.meta", d.fonte) : null));
    const [primeira, ...resto] = d.itens;
    if (primeira) {
      content.append(h("article.news-top", h("div.news-meta", [primeira.categoria, primeira.tempo].filter(Boolean).join(" · ")),
                       h("div.news-title", primeira.titulo), primeira.resumo ? h("div.news-sum", primeira.resumo) : null));
    }
    for (const n of resto) {
      content.append(h("article.news-row", h("div.news-meta", [n.categoria, n.tempo].filter(Boolean).join(" · ")),
                       h("div.news-title", n.titulo), n.resumo ? h("div.news-sum", n.resumo) : null));
    }
  },

  previsao_tempo(s) {
    const d = s.dados;
    content.append(h("h2.headline", d.local || "Previsão do tempo"));
    const row = h("div.wx-row");
    d.dias.forEach((x, i) => {
      row.append(h("div.wx-card" + (i === 0 ? ".hoje" : ""), h("div.k", x.dia), wxIcon(x.condicao),
                   h("div.wx-temp", h("span.max", dash(x.temp_max, "°")), h("span.min", dash(x.temp_min, "°"))),
                   h("div.wx-desc", x.descricao),
                   x.umidade !== null ? h("div.wx-extra", `umidade ${x.umidade}%`) : null,
                   x.vento ? h("div.wx-extra", "vento " + x.vento) : null));
    });
    content.append(row);
  },
});

// -------------------------------------------------- telas de tela inteira
Object.assign(VIEWS, {
  hermes(s) {
    const d = s.dados;
    const cor = { ocioso: "dim", processando: "yellow", erro: "red" }[d.status] || "yellow";
    const tarefa = box("TAREFA ATUAL", "", h("div.pill." + cor, d.status.toUpperCase()),
                       h("div.big-text", d.tarefa || "Aguardando o agente…"),
                       d.origem ? h("div.dim", "pedido via " + d.origem) : null);
    const lista = h("div.tool-list");
    const ferr = d.ferramentas.length ? d.ferramentas
      : d.chamadas.slice().reverse().map((c) => ({ nome: c.nome, duracao: c.hora, status: c.status }));
    if (!ferr.length) lista.append(semDados("Nenhuma ferramenta chamada ainda."));
    for (const f of ferr) {
      const st = { ok: ["✓", "green"], rodando: ["…", "yellow"], erro: ["✗", "red"] }[f.status] || ["·", "dim"];
      lista.append(h("div.tool", h("span.tool-st." + st[1], st[0]), h("span.tool-nome", f.nome), h("span.dim", f.duracao)));
    }
    const ferramentas = box(d.ferramentas.length ? "FERRAMENTAS DA TAREFA" : "ÚLTIMAS CHAMADAS AO MONITOR", "", lista);
    const c = d.contadores;
    const cards = h("div.stat-row",
      h("div.stat", h("div.k", "MENSAGENS HOJE"), h("div.stat-v.green", c.mensagens)),
      h("div.stat", h("div.k", "ERROS"), h("div.stat-v" + (c.erros ? ".red" : ""), c.erros)),
      h("div.stat", h("div.k", "STATUS"), h("div.stat-v.cyan", d.status === "ocioso" ? "OCIOSO" : "ATIVO")));
    const log = h("ol.mini-log");
    for (const e of d.logs.slice().reverse()) log.append(h("li", h("span.ts", e.ts), h("span.lvl." + e.level, e.level), e.message));
    content.append(h("div.g.g-hermes", h("div.col", tarefa, ferramentas), h("div.col", cards, box("ATIVIDADE", "green", log))));
  },

  llm(s) {
    const L = s.dados.llm || {}, S = s.dados.sistema || {};
    const status = L.online ? (L.slots_ocupados ? ["GERANDO", "yellow"] : ["PRONTO", "green"]) : ["OFFLINE", "red"];
    const tps = box("VELOCIDADE", "yellow",
      h("div.huge.yellow", L.metrics ? dash(L.tps) : "—"), h("div.k", "TOKENS / SEGUNDO"),
      L.metrics ? sparkline(L.hist_tps, "var(--yellow)")
        : h("div.hint", "Inicie o llama-server com --metrics para ver tokens/s e o histórico."),
      L.metrics ? h("div.dim", `média de geração ${dash(L.tps_medio)} tok/s · prompt ${dash(L.prompt_tps)} tok/s`) : null);
    const params = L.n_params ? (L.n_params / 1e9).toFixed(1) + " B" : "—";
    const modelo = box("MODELO", "",
      h("div.pill." + status[1], status[0]),
      h("div.model-name", (L.modelo || "—").replace(/\.gguf$/i, "")),
      h("dl.kv",
        h("dt", "Parâmetros"), h("dd", params),
        h("dt", "Contexto"), h("dd", L.n_ctx ? L.n_ctx + " tokens" : "—"),
        h("dt", "Slots"), h("dd", L.slots_total ? `${L.slots_ocupados} de ${L.slots_total} ocupados` : "—"),
        h("dt", "RAM do processo"), h("dd", L.rss_mb ? nf1.format(L.rss_mb / 1024) + " GB" : "—"),
        h("dt", "Tokens gerados"), h("dd", L.tokens_total ? nf1.format(L.tokens_total) : "—")));
    const cores = h("div.cores");
    (S.nucleos || []).forEach((p, i) => cores.append(h("div.core", h("span.k", "CPU" + i), barra(p), h("span.core-v", Math.round(p) + "%"))));
    if (!(S.nucleos || []).length) cores.append(semDados("Sem dados de CPU (só no Linux)."));
    const mem = S.mem || {};
    const cpu = box("PROCESSADOR", "",
      h("div.stat-row",
        h("div.stat", h("div.k", "CPU"), h("div.stat-v", dash(S.cpu, "%"))),
        h("div.stat", h("div.k", "TEMPERATURA"), h("div.stat-v", dash(S.temp_cpu, "°"))),
        h("div.stat", h("div.k", "MEMÓRIA"), h("div.stat-v", mem.total_gb ? `${nf1.format(mem.usado_gb)}/${nf1.format(mem.total_gb)} GB` : "—"))),
      cores, sparkline(S.hist_cpu, "var(--cyan)", 100), h("div.dim", "CPU total · últimos 10 minutos"));
    content.append(h("div.g.g-llm", h("div.col", tps, modelo), cpu));
  },

  avatar(s) {
    const d = s.dados;
    const face = svg("svg", { viewBox: "0 0 200 200", class: "face " + d.estado, role: "img", "aria-label": "Agente " + d.estado },
      svg("circle", { cx: 100, cy: 100, r: 92, class: "ring" }),
      svg("circle", { cx: 100, cy: 100, r: 80, class: "ring2" }),
      svg("rect", { x: 62, y: 72, width: 18, height: 30, rx: 9, class: "eye" }),
      svg("rect", { x: 120, y: 72, width: 18, height: 30, rx: 9, class: "eye" }));
    const boca = svg("g", { class: "mouth" });
    for (let i = 0; i < 5; i++) boca.append(svg("rect", { x: 74 + i * 11, y: 126, width: 7, height: 14, rx: 3.5, style: `animation-delay:${i * 90}ms` }));
    face.append(boca);
    const onda = h("div.wave");
    for (let i = 0; i < 28; i++) {
      const b = h("span");
      b.style.animationDelay = ((i * 137) % 900) + "ms";
      onda.append(b);
    }
    const rotulo = { ocioso: "EM ESPERA", ouvindo: "OUVINDO", pensando: "PENSANDO", falando: "FALANDO" }[d.estado];
    content.append(h("div.avatar." + d.estado, face, h("div.avatar-st", rotulo), onda,
                     d.fala ? h("div.fala", d.fala) : null));
  },

  ambiente(s) {
    const d = s.dados;
    const wrap = h("div.ambiente");
    content.append(wrap);
    const render = () => {
      const now = new Date();
      let data = now.toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" });
      data = data.charAt(0).toUpperCase() + data.slice(1);
      const cards = h("div.amb-cards");
      const hoje = d.clima && d.clima.dias && d.clima.dias[0];
      cards.append(hoje
        ? box("TEMPO", "", h("div.amb-wx", wxIcon(hoje.condicao), h("div", h("div.amb-big", dash(hoje.temp_max, "°"), h("span.dim", " / " + dash(hoje.temp_min, "°"))), h("div", hoje.descricao))), h("div.dim", d.clima.local))
        : box("TEMPO", "", semDados("Peça a previsão ao Hermes.")));
      const prox = proximoEvento(d.agenda);
      cards.append(prox
        ? box(prox.agora ? "ACONTECENDO AGORA" : "PRÓXIMO COMPROMISSO", "yellow", h("div.amb-big.yellow", prox.agora ? "termina em " + duracao(prox.falta) : "em " + duracao(prox.falta)),
              h("div.amb-ev", prox.e.inicio + " · " + prox.e.titulo), prox.e.local ? h("div.dim", prox.e.local) : null)
        : box("AGENDA", "", semDados(d.agenda ? "Nada mais para hoje." : "Sem agenda enviada.")));
      const n = d.noticias && d.noticias.itens && d.noticias.itens[0];
      cards.append(n
        ? box("MANCHETE", "", h("div.amb-news", n.titulo), h("div.dim", [d.noticias.fonte, n.tempo].filter(Boolean).join(" · ")))
        : box("MANCHETE", "", semDados("Sem notícias enviadas.")));
      wrap.replaceChildren(
        h("div.amb-clock", pad2(now.getHours()) + ":" + pad2(now.getMinutes()), h("span.amb-sec", pad2(now.getSeconds()))),
        h("div.amb-date", data), cards);
    };
    render();
    every(render, 1000);
  },

  agenda(s) {
    const d = s.dados;
    const wrap = h("div.g.g-agenda");
    content.append(wrap);
    const render = () => {
      const prox = proximoEvento(d);
      const left = box(prox && prox.agora ? "ACONTECENDO AGORA" : "PRÓXIMO", "yellow");
      if (prox) {
        const seg = Math.max(0, Math.round(prox.falta * 60));
        const hh = Math.floor(seg / 3600), mm = Math.floor((seg % 3600) / 60), ss = seg % 60;
        left.append(...[h("div.countdown", (hh ? hh + ":" : "") + pad2(mm) + ":" + pad2(ss)),
                    h("div.k", prox.agora ? "PARA TERMINAR" : "PARA COMEÇAR"),
                    h("div.big-text", prox.e.titulo),
                    h("div.dim", [prox.e.inicio + (prox.e.fim ? "–" + prox.e.fim : ""), prox.e.local].filter(Boolean).join(" · ")),
                    prox.e.nota ? h("div.nota", prox.e.nota) : null].filter(Boolean));
      } else {
        left.append(semDados("Nada mais na agenda de hoje."));
      }
      if (d.tarefas_total) {
        left.append(h("div.agenda-tasks", h("div.k", `TAREFAS DO DIA · ${d.tarefas_feitas || 0} DE ${d.tarefas_total}`),
                      barra((100 * (d.tarefas_feitas || 0)) / d.tarefas_total, "var(--green)")));
      }
      const tl = h("div.timeline");
      const now = agoraMin();
      let marcou = false;
      for (const e of d.eventos) {
        const ini = minutos(e.inicio), fim = minutos(e.fim) ?? ini + 60;
        if (!marcou && now < ini) {
          tl.append(h("div.now-line", h("span", "AGORA " + new Date().toTimeString().slice(0, 5))));
          marcou = true;
        }
        const estado = now >= fim ? ".past" : now >= ini ? ".current" : "";
        tl.append(h("div.ev" + estado, h("div.ev-time", e.inicio, e.fim ? h("span.dim", e.fim) : null),
                    h("div", h("div.ev-title", e.titulo), h("div.dim", [e.local, e.nota].filter(Boolean).join(" · ")))));
      }
      if (!marcou) tl.append(h("div.now-line", h("span", "AGORA " + new Date().toTimeString().slice(0, 5))));
      if (!d.eventos.length) tl.append(semDados("Nenhum compromisso hoje."));
      wrap.replaceChildren(left, box(d.titulo.toUpperCase(), "", tl));
    };
    render();
    every(render, 1000);
  },

  diakonia(s) {
    const d = s.dados;
    const st = { chegou: ["CHEGOU", "green"], a_caminho: ["A CAMINHO", "yellow"], falta: ["FALTA", "red"] };
    const tab = h("div.escala");
    for (const e of d.escala) {
      const [txt, cor] = st[e.status];
      tab.append(h("div.esc-row", h("div.esc-min", e.ministerio), h("div.esc-vol", e.voluntario), h("div.pill." + cor, txt)));
    }
    if (!d.escala.length) tab.append(semDados("Escala vazia."));
    const ok = d.escala.filter((e) => e.status === "chegou").length;
    const faltas = d.escala.filter((e) => e.status === "falta");
    const dir = h("div.col");
    dir.append(h("div.stat-row",
      h("div.stat", h("div.k", "PRESENTES"), h("div.stat-v.green", `${ok}/${d.escala.length}`)),
      h("div.stat", h("div.k", "FALTAS"), h("div.stat-v" + (faltas.length ? ".red" : ""), faltas.length))));
    if (faltas.length) {
      dir.append(box("ATENÇÃO", "red", ...faltas.map((f) => h("div.big-text.sm", `${f.ministerio}: ${f.voluntario || "sem voluntário"}`)),
                     h("div.dim", "Procure um substituto.")));
    }
    if (d.equipamentos.length) {
      const eq = box("EQUIPAMENTOS", "");
      const cor = { online: "var(--green)", offline: "var(--red)", aguardando: "var(--yellow)" };
      for (const e of d.equipamentos) eq.append(h("div.eq", dot(cor[e.status]), e.nome, h("span.dim", e.status)));
      dir.append(eq);
    }
    if (d.avisos.length) dir.append(box("AVISOS", "yellow", ...d.avisos.map((a) => h("div.aviso", a))));
    content.append(h("div.g.g-diakonia", box(d.titulo.toUpperCase() + " · ESCALA", "", tab), dir));
  },

  diakopad(s) {
    const d = s.dados;
    const beats = Math.max(1, Math.min(12, parseInt(d.compasso, 10) || 4));
    const dots = h("div.beats");
    for (let i = 0; i < beats; i++) dots.append(h("span"));
    const tempo = box("TEMPO", "yellow", h("div.bpm", d.bpm || "—"), h("div.k.wide", "BPM · " + d.compasso), dots,
                      h("div.dim", (d.tocando ? "tocando" : "parado") + " · metrônomo " + (d.metronomo ? "ligado" : "desligado")));
    const pads = h("div.pads");
    const lista = d.pads.length ? d.pads : Array.from({ length: 16 }, (_, i) => ({ nome: "Pad " + (i + 1), ativo: false }));
    lista.forEach((p, i) => pads.append(h("div.pad" + (p.ativo ? ".on" : ""), h("span.k", pad2(i + 1)), h("span.pad-n", p.nome))));
    const seq = h("div.seq");
    for (const r of d.sequencer) {
      const row = h("div.seq-row", h("span.k", r.nome));
      r.passos.forEach((on, i) => row.append(h("span.step" + (on ? ".on" : "") + (i % 4 === 0 ? ".b" : ""))));
      seq.append(row);
    }
    if (!d.sequencer.length) seq.append(semDados("Sequencer vazio."));
    const head = h("div.pad-head", h("span.k", "CENA"), h("b", d.cena || "—"), h("span.k", "KIT"), h("b", d.kit || "—"),
                   h("span.pill." + (d.tocando ? "green" : "dim"), d.tocando ? "TOCANDO" : "PARADO"));
    content.append(h("div.g.g-pad", tempo, h("div.col", head, box("PADS", "", pads), box("SEQUENCER", "", seq))));

    let passo = Math.max(0, (d.passo || 1) - 1);
    const pinta = () => {
      const beat = Math.floor(passo / 4) % beats;
      [...dots.children].forEach((b, i) => b.classList.toggle("on", i === beat));
      seq.querySelectorAll(".seq-row").forEach((row) =>
        [...row.querySelectorAll(".step")].forEach((st, i) => st.classList.toggle("cur", i === passo)));
    };
    if (!d.tocando && d.tempo_atual) passo = (d.tempo_atual - 1) * 4;
    pinta();
    if (d.tocando && d.bpm > 0) every(() => { passo = (passo + 1) % 16; pinta(); }, 15000 / d.bpm);
  },

  rede(s) {
    const d = s.dados, S = d.sistema || {};
    const lista = h("div.dev-list");
    const agora = Date.now() / 1000;
    for (const x of d.dispositivos) {
      const cor = x.online === null ? "var(--dim)" : x.online ? "var(--green)" : "var(--red)";
      const info = x.online === false && x.offline_desde ? "offline há " + duracao((agora - x.offline_desde) / 60) : x.descricao;
      lista.append(h("div.dev", dot(cor), h("div", h("b", x.nome), info ? h("span." + (x.online === false ? "red" : "dim"), " " + info) : null),
                     h("span.dim", x.host), h("span.dev-ms" + (x.online ? ".green" : ""), x.online ? (x.ms < 1 ? "<1 ms" : Math.round(x.ms) + " ms") : x.online === null ? "…" : "—")));
    }
    if (!d.dispositivos.length) lista.append(semDados("Cadastre os dispositivos no gerenciamento (/admin → Rede e casa)."));
    const on = d.dispositivos.filter((x) => x.online).length;
    const up = !S.uptime_s ? "—" : S.uptime_s < 3600 ? Math.floor(S.uptime_s / 60) + " min"
      : (S.uptime_s >= 86400 ? Math.floor(S.uptime_s / 86400) + "d " : "") + Math.floor((S.uptime_s % 86400) / 3600) + "h";
    const resumo = h("div.stat-row",
      h("div.stat", h("div.k", "ONLINE"), h("div.stat-v" + (on < d.dispositivos.length ? ".yellow" : ".green"), `${on} / ${d.dispositivos.length}`)),
      h("div.stat", h("div.k", "DISCO"), h("div.stat-v", S.disco ? Math.round(S.disco.pct) + "%" : "—")),
      h("div.stat", h("div.k", "UPTIME"), h("div.stat-v", up)));
    const off = d.dispositivos.filter((x) => x.online === false);
    const mem = S.mem || {};
    const dir = h("div.col",
      box("ESTE APARELHO · " + (S.host || "JARVIS"), "",
          h("dl.kv", h("dt", "CPU"), h("dd", dash(S.cpu, "%")), h("dt", "Temperatura"), h("dd", dash(S.temp_cpu, "°C")),
            h("dt", "Memória"), h("dd", mem.pct ? Math.round(mem.pct) + "%" : "—"),
            h("dt", "Carga"), h("dd", S.load ? S.load.map((v) => v.toFixed(2)).join("  ") : "—")),
          sparkline(S.hist_cpu, "var(--green)", 100), h("div.dim", "CPU · últimos 10 minutos")),
      off.length ? box("ALERTA", "red", ...off.map((x) => h("div.big-text.sm", x.nome + " offline"))) : null);
    content.append(h("div.g.g-rede", h("div.col", box("DISPOSITIVOS", "", lista), resumo), dir));
  },

  nfl(s) {
    const d = s.dados, j = d.jogo;
    const PAL = ["var(--red)", "var(--cyan)", "var(--yellow)", "var(--green)", "#b388ff", "#ff9f43"];
    const corTime = (sig) => PAL[[...sig].reduce((a, c) => a + c.charCodeAt(0), 0) % PAL.length];
    const escudo = (t) => { const e = h("span.crest", t.sigla); e.style.background = corTime(t.sigla); return e; };
    const lado = (t, casa) => {
      const info = h("div.team-info" + (casa ? ".r" : ""), h("div.team-n", t.nome.toUpperCase()),
                     h("div.dim", [t.recorde, t.timeouts !== null ? "● ".repeat(Math.max(0, t.timeouts)).trim() + " TO" : ""].filter(Boolean).join(" · ")));
      return h("div.team-side" + (casa ? ".r" : ""), ...(casa ? [info, escudo(t)] : [escudo(t), info]));
    };
    const lider = j.casa.placar > j.fora.placar ? "casa" : j.fora.placar > j.casa.placar ? "fora" : "";
    const placar = h("div.nfl-score", h("span" + (lider === "casa" ? ".yellow" : ""), j.casa.placar), "–", h("span" + (lider === "fora" ? ".yellow" : ""), j.fora.placar));
    const ev = { touchdown: "TOUCHDOWN!", field_goal: "FIELD GOAL!", safety: "SAFETY!", intercepcao: "INTERCEPTAÇÃO!", fumble: "FUMBLE!" }[j.evento];
    const main = box(ev ? "NFL · " + ev.replace("!", "") : "NFL · AO VIVO", ev ? "event" : "",
      ev ? h("div.nfl-event", ev) : h("div.nfl-clock", [j.quarto, j.relogio].filter(Boolean).join(" · ") || "AO VIVO"),
      h("div.nfl-teams", lado(j.casa, true), placar, lado(j.fora, false)),
      ev ? h("div.nfl-sit", h("span.red", [j.quarto, j.relogio].filter(Boolean).join(" · ")), j.situacao ? h("span", j.situacao) : null)
         : (j.situacao ? h("div.nfl-sit", h("span", j.situacao)) : null),
      j.destaque ? h("div.nfl-dest", j.destaque) : null);
    const c = j.campanha;
    if (c.inicio !== null && c.fim !== null) {
      const atk = j.posse === "fora" ? j.fora : j.casa, def = j.posse === "fora" ? j.casa : j.fora;
      const campo = h("div.field");
      for (let i = 0; i < 12; i++) campo.append(h("span" + (i === 0 || i === 11 ? ".ez" : "") + (i === 5 ? ".mid" : "")));
      const ini = Math.max(0, Math.min(100, c.inicio)), fim = Math.max(0, Math.min(100, c.fim));
      const pos = (y) => ((10 + y) / 120) * 100;
      const drive = h("div.drive");
      const [a, b] = j.posse === "fora" ? [100 - pos(ini), 100 - pos(fim)] : [pos(ini), pos(fim)];
      drive.style.left = Math.min(a, b) + "%";
      drive.style.width = Math.abs(b - a) + "%";
      campo.append(drive);
      const resumo = [c.jogadas !== null ? c.jogadas + " jogadas" : "", c.jardas !== null ? c.jardas + " jardas" : "", c.tempo].filter(Boolean).join(" · ");
      main.append(h("div.drive-wrap", h("div.drive-lbl", h("span", atk.sigla + " ATACA"), h("span", resumo ? "CAMPANHA: " + resumo : ""), h("span", def.sigla + " DEFENDE")), campo));
    }
    const dir = h("div.col");
    const cl = d.classificacao;
    if (cl.times.length) {
      const t = box((cl.titulo || "CLASSIFICAÇÃO").toUpperCase(), "", h("div.tr.k", h("span", "TIME"), h("span.n", "V"), h("span.n", "D"), h("span.n", "%")));
      for (const x of cl.times) {
        const pct = x.v + x.d ? (x.v / (x.v + x.d)).toFixed(3).replace(/^0/, "") : "—";
        t.append(h("div.tr" + (x.destaque ? ".hl" : ""), h("b", x.nome), h("span.n", x.v ?? "—"), h("span.n", x.d ?? "—"), h("span.n", pct)));
      }
      dir.append(t);
    }
    if (d.outros.length) {
      const o = box("OUTROS JOGOS", "");
      for (const x of d.outros) {
        const tem = x.placar_casa !== null && x.placar_fora !== null;
        o.append(h("div.other", h("span", h("b", x.casa), tem ? ` ${x.placar_casa} × ${x.placar_fora} ` : " × ", h("b", x.fora)),
                   h("span." + (/final/i.test(x.status) ? "dim" : "cyan"), x.status)));
      }
      dir.append(o);
    }
    const g = h("div.g.g-nfl", main, dir);
    if (!dir.children.length) g.style.gridTemplateColumns = "1fr";
    content.append(g);
  },

  mural(s) {
    const d = s.dados;
    const grid = h("div.mural");
    const slots = [h("div.ph.big"), h("div.ph"), h("div.ph")];
    const wifi = box("WI-FI VISITAS", "green");
    if (d.wifi && d.wifi.matriz && d.wifi.matriz.length) {
      wifi.append(qrSvg(d.wifi.matriz, "qr qr-mural"), h("div.wifi-ssid", d.wifi.ssid), h("div.dim.c", "Aponte a câmera para conectar"));
    } else {
      wifi.append(semDados("Configure o Wi-Fi em /admin → Mural."));
    }
    const t = d.tocando || {};
    const toc = box("TOCANDO AGORA", "",
      t.musica ? h("div.toc-m", t.musica + (t.artista ? " — " + t.artista : "")) : semDados("Nada tocando."),
      t.linha ? h("div.toc-l", "♪ " + t.linha) : null, t.proxima ? h("div.dim", t.proxima) : null,
      t.musica ? barra(t.progresso, "var(--cyan)") : null);
    const mini = box("HERMES", "green");
    const fotos = d.fotos || [];
    let off = 0;
    const pintaFotos = () => {
      slots.forEach((slot, i) => {
        if (i >= fotos.length) { slot.replaceChildren(h("span", i === 0 ? "Envie fotos em /admin → Mural" : "")); return; }
        const img = new Image();
        img.alt = "";
        img.src = fotos[(off + i) % fotos.length];
        slot.replaceChildren(img);
      });
      off = (off + 1) % Math.max(1, fotos.length);
    };
    const pintaMini = () => {
      const now = new Date();
      const hoje = d.clima && d.clima.dias && d.clima.dias[0];
      const prox = proximoEvento(d.agenda);
      mini.replaceChildren(...[h("div.box-title", "HERMES"), h("div.mini-clock", pad2(now.getHours()) + ":" + pad2(now.getMinutes())),
        hoje ? h("div", [dash(hoje.temp_max, "°"), hoje.descricao].filter(Boolean).join(" · ")) : null,
        prox ? h("div.yellow", `${prox.e.titulo} ${prox.agora ? "agora" : "em " + duracao(prox.falta)}`) : null].filter(Boolean));
    };
    grid.append(slots[0], slots[1], wifi, slots[2], toc, mini);
    content.append(grid);
    pintaFotos();
    pintaMini();
    if (fotos.length > 3) every(pintaFotos, 12000);
    every(pintaMini, 5000);
  },
});

// ------------------------------------------------------- Kronos e Meshtastic
function semContato(titulo, tipo, d) {
  const msg = d.estado === "sem_config" ? `Informe o endereço em /admin → ${titulo} → Editar.`
    : d.ha_s === null || d.ha_s === undefined ? "Nenhum dado recebido ainda." : "Último dado há " + duracao(d.ha_s / 60) + ".";
  content.append(h("div.alerta." + (d.estado === "sem_config" ? "info" : "aviso"),
    h("div.alerta-nivel", titulo.toUpperCase()),
    h("div.big-text", d.estado === "sem_config" ? "Tela não configurada" : "SEM CONTATO"),
    h("div.alerta-sub", msg), d.erro ? h("div.dim", d.erro) : null));
}
const fix = (v, casas) => (v === null || v === undefined ? "—"
  : v.toLocaleString("pt-BR", { minimumFractionDigits: casas, maximumFractionDigits: casas }));
function ligadoHa(s) {
  if (s === null || s === undefined) return "—";
  const d = Math.floor(s / 86400), hh = Math.floor((s % 86400) / 3600);
  return d ? `${d}d ${hh}h` : hh ? `${hh}h ${Math.floor((s % 3600) / 60)}min` : Math.floor(s / 60) + " min";
}
function stat(rotulo, valor, unidade, cor) {
  return h("div.stat", h("div.k", rotulo), h("div.stat-v" + (cor ? "." + cor : ""), valor, unidade ? h("span.unit", " " + unidade) : null));
}
const GNSS = { G: ["GPS", "var(--green)"], E: ["Galileo", "var(--cyan)"], C: ["BeiDou", "var(--yellow)"],
               R: ["GLONASS", "#ff8fa3"] };

Object.assign(VIEWS, {
  kronos(s) {
    const d = s.dados;
    if (d.estado !== "ok") return semContato("Kronos", "kronos", d);
    const { ntp, fontes, gnss, sistema } = d.dados;

    const hora = h("div.k-hora"), data = h("div.dim.c");
    const base = d.agora * 1000, t0 = performance.now();
    const tique = () => {
      const t = new Date(base + performance.now() - t0);
      hora.textContent = t.toLocaleTimeString("pt-BR", { hour12: false });
      data.textContent = t.toLocaleDateString("pt-BR", { weekday: "short", day: "2-digit", month: "2-digit", year: "numeric" })
        + " · UTC " + t.toISOString().slice(11, 19);
    };
    tique();
    every(tique, 250);
    const sinc = ntp.stratum !== null && ntp.stratum < 16 && ntp.leap !== 3;
    const fixo = gnss.modo === 3 ? ["GPS FIX 3D", "cyan"] : gnss.modo === 2 ? ["GPS FIX 2D", "yellow"] : ["GPS SEM FIX", "red"];
    const relogio = box("HORA DE REFERÊNCIA", sinc ? "green" : "red", hora, data,
      h("div.pills", h("span.pill." + (sinc ? "green" : "red"), sinc ? "STRATUM " + ntp.stratum : "SEM SINCRONIA"),
        h("span.pill." + (sinc ? "green" : "dim"), "FONTE " + (ntp.refid || "—")), h("span.pill." + fixo[1], fixo[0])));
    const us = (ms) => (ms === null ? "—" : fix(ms * 1000, 1));
    const medidas = h("div.stat-row.compacto", stat("OFFSET", us(ntp.offset_ms), "µs"), stat("JITTER", us(ntp.sys_jitter_ms), "µs"),
      stat("FREQ.", fix(ntp.frequency_ppm, 1), "ppm"), stat("DISPERSÃO", fix(ntp.rootdisp_ms, 2), "ms"));
    const tab = box("FONTES NTP", "", h("div.src.k", h("span"), h("span", "ORIGEM"), h("span", "REF"), h("span.n", "OFFSET")));
    for (const f of fontes.slice(0, 6)) {
      const uso = f.tally === "o" || f.tally === "*";
      const off = f.offset_ms === null ? "—" : Math.abs(f.offset_ms) < 1 ? us(f.offset_ms) + " µs" : fix(f.offset_ms, 2) + " ms";
      tab.append(h("div.src" + (uso ? ".uso" : f.tally === "+" ? "" : ".fora"), h("b", f.tally.trim() || "·"),
        h("span", f.origem + (uso ? " (em uso)" : "")), h("span", f.ref), h("span.n", off)));
    }
    if (!fontes.length) tab.append(semDados("Sem fontes NTP."));

    const sats = gnss.satelites.filter((x) => x.usado).sort((a, b) => b.ss - a.ss);
    const barras = h("div.sats");
    for (const x of sats.slice(0, 14)) {
      const i = h("i");
      i.style.height = Math.max(4, Math.min(100, (x.ss / 50) * 100)) + "%";
      i.style.background = (GNSS[x.gnss] || ["", "var(--dim)"])[1];
      barras.append(h("div.sat", h("span", Math.round(x.ss)), h("div.sat-b", i), h("span", x.gnss + pad2(x.id))));
    }
    if (!sats.length) barras.append(semDados("Nenhum satélite em uso."));
    const legenda = h("div.legenda");
    for (const [letra, [nome, cor]] of Object.entries(GNSS)) {
      const n = h("span", `${letra} · ${nome} ${sats.filter((x) => x.gnss === letra).length}`);
      n.style.color = cor;
      legenda.append(n);
    }
    legenda.append(h("span.dim", "dB-Hz"));
    const ceu = box("SATÉLITES", "", h("div.stat-row.compacto",
      stat("EM USO / VISÍVEIS", `${gnss.usados ?? "—"} / ${gnss.visiveis ?? "—"}`, "", "green"),
      stat("HDOP", fix(gnss.hdop, 2)), stat("PDOP", fix(gnss.pdop, 2))), barras, legenda);
    const hist = box("OFFSET ABSOLUTO (µs)" + (d.hist_min ? " · " + (d.hist_min < 90 ? d.hist_min + " min" : Math.round(d.hist_min / 60) + " h") : ""), "",
      d.hist.length > 1 ? sparkline(d.hist, "var(--green)") : semDados("Juntando histórico (um ponto por minuto)."),
      d.hist.length > 1 ? h("div.dim", "máximo no período: " + fix(Math.max(...d.hist), 1) + " µs") : null);
    const maq = h("div.stat-row.compacto", stat("TEMPERATURA", fix(sistema.temp_c, 0), "°C"), stat("CARGA", fix(sistema.carga, 2)),
      stat("DISCO", fix(sistema.disco_pct, 0), "%"), stat("UPTIME", ligadoHa(sistema.uptime_s)));
    content.append(h("div.g.g-kronos", h("div.col", relogio, medidas, tab), h("div.col", ceu, hist, maq)));
  },

  meshtastic(s) {
    const d = s.dados;
    if (d.estado !== "ok") return semContato("Meshtastic", "meshtastic", d);
    const b = d.base, st = d.stats;

    const nos = box("NÓS NA MALHA · " + d.online + " ONLINE", "");
    const energia = b.bateria > 100 ? "USB" : b.bateria === null ? "—" : Math.round(b.bateria) + "%";
    nos.append(h("div.no.base", h("div.no-top", h("b", b.nome || "—"), h("span.green", "BASE")),
      h("div.dim", [b.curto, b.id, b.hw].filter(Boolean).join(" · ")),
      h("div", `${energia} · ${fix(b.tensao, 2)} V · ligado há ${ligadoHa(b.uptime_s)}`)));
    for (const n of d.nos.slice(0, 3)) {
      nos.append(h("div.no" + (n.online ? "" : ".fora"),
        h("div.no-top", h("b", n.nome), h("span.cyan", n.saltos ? n.saltos + " salto(s)" : "DIRETO")),
        h("div.dim", [n.id, n.hw].filter(Boolean).join(" · ")),
        h("div", `SNR ${fix(n.snr, 2)} dB` + (n.rssi === null ? "" : ` · RSSI ${fix(n.rssi, 0)} dBm`)),
        h("div.dim", n.ha_s === null ? "nunca ouvido" : n.ha_s < 60 ? "ouvido agora" : "ouvido há " + duracao(n.ha_s / 60))));
    }
    if (!d.nos.length) nos.append(semDados("Nenhum outro nó ouvido."));
    if (d.nos.length > 3) nos.append(h("div.dim", `e mais ${d.nos.length - 3} nó(s)`));

    const msgs = box("MENSAGENS DO CANAL", "green");
    if (d.mensagens_ocultas) msgs.append(semDados("Mensagens ocultas no gerenciamento."));
    else if (!d.mensagens.length) msgs.append(semDados("Nenhuma mensagem desde que o display ligou."));
    for (const m of d.mensagens) {
      msgs.append(h("div.msg-l", h("span.dim", new Date(m.ts * 1000).toTimeString().slice(0, 5)), h("b.cyan", m.de), h("span", m.texto)));
    }
    const g = d.grafico;
    const sinal = box("SNR (dB)" + (g ? " · " + g.nome : ""), "",
      g && g.snr.length > 1 ? sparkline(g.snr.map((v) => v + 20), "var(--green)", 35)
        : semDados("Aguardando pacotes de outro nó."),
      g ? h("div.dim", `último ${fix(g.snr[g.snr.length - 1], 2)} · menor ${fix(Math.min(...g.snr), 2)} · ${g.snr.length} pacote(s)`) : null);

    const radio = box("RÁDIO DA BASE", "", h("div.dim", [d.radio.regiao, d.radio.preset].filter(Boolean).join(" · ")),
      h("div.col.justo", stat("USO DO CANAL", fix(b.uso_canal, 1), "%"), stat("TEMPO DE AR (TX)", fix(b.tx_ar, 2), "%"),
        stat("ENVIADOS", st.tx ?? "—", "", "cyan"), stat("RECEBIDOS", st.rx ?? "—", "", "yellow"),
        stat("CORROMPIDOS", st.rx_ruim ?? "—"), stat("MEM. LIVRE", st.heap_livre ? Math.round(st.heap_livre / 1024) : "—", "KB")));
    content.append(h("div.g.g-mesh", nos, h("div.col", msgs, sinal),
      h("div.col", radio, d.alerta ? box("ATENÇÃO", "yellow", h("div", d.alerta)) : null)));
  },
});
