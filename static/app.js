// Hermes Web Display — frontend.
// Recebe o estado por WebSocket e desenha cada "view". Dados do agente são
// inseridos sempre com textContent; só o campo `html` (gerado e escapado pelo
// servidor via markdown-it/Rich) usa innerHTML.
"use strict";

const $ = (id) => document.getElementById(id);
const content = $("content");
const rain = $("rain");
const config = { rain: true };

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

const fmt = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 2 });

// ------------------------------------------------------------------ header
function tickClock() {
  $("clock").textContent = new Date().toLocaleTimeString("pt-BR", { hour12: false });
}
setInterval(tickClock, 1000);
tickClock();

function setStatus(status, lastUpdate) {
  const s = $("status");
  s.textContent = status;
  s.className = "status " + String(status).split(" ")[0].toLowerCase();
  if (lastUpdate) $("last-update").textContent = lastUpdate;
}

// --------------------------------------------------------------------- log
const MAX_LOG = 200;
function addLog(entry) {
  const li = el("li");
  li.append(el("span", "ts", entry.ts), el("span", "lvl " + entry.level, "[" + entry.level + "]"),
            el("span", "", entry.message));
  const log = $("log");
  log.append(li);
  while (log.children.length > MAX_LOG) log.firstChild.remove();
  log.scrollTop = log.scrollHeight;
}

// ------------------------------------------------------------------- views
// Ajusta a fonte de um <pre> para caber na largura do painel (logo/Rich).
// `maxHeight` (px, opcional) limita também pela altura.
function fitPre(pre, maxPx, maxHeight) {
  pre.style.fontSize = "10px";
  const w = pre.scrollWidth, h = pre.scrollHeight;
  let size = maxPx;
  if (w > 0) size = Math.min(size, (10 * content.clientWidth * 0.98) / w);
  if (maxHeight && h > 0) size = Math.min(size, (10 * maxHeight) / h);
  pre.style.fontSize = size + "px";
}

const VIEWS = {
  welcome(s) {
    const d = s.dados || {};
    const box = el("div", "welcome");
    if (/^#[0-9a-fA-F]{3,8}$/.test(d.cor_tema || "")) box.style.setProperty("--theme", d.cor_tema);

    const logo = el("pre", "logo", s.logo);
    const info = el("dl", "info");
    const rows = [
      ["CANAL", `TCP NDJSON  ·  ${d.host}:${d.porta}`],
      ["VERSÃO", "v" + d.versao],
      ["BOOT", d.boot],
      ["STATUS", "◉  ONLINE"],
    ];
    for (const [k, v] of rows) {
      info.append(el("dt", "", k), el("dd", k === "STATUS" ? "online" : "", v));
    }
    box.append(
      logo, info,
      el("div", "msg", d.mensagem || "◈  Aguardando comandos do agente...  ◈"),
      el("div", "sub", d.subtitulo || "Terminal Dashboard  ·  Modo de Espera"),
    );
    content.append(box);
    fitPre(logo, 34, content.clientHeight * 0.55);
    return { rain: true };
  },

  html(s) {
    const box = el("div", s.classe || "markdown");
    box.innerHTML = s.html; // HTML gerado e escapado pelo servidor
    content.append(box);
    if (s.classe === "rich-fallback") box.querySelectorAll("pre.rich").forEach((p) => fitPre(p, 30));
  },

  tabela(s) {
    const d = s.dados;
    if (d.titulo) content.append(el("h2", "headline", d.titulo));
    const table = el("table", "data");
    const trh = el("tr");
    d.colunas.forEach((c, i) => trh.append(el("th", d.numericas[i] ? "num" : "", c)));
    const thead = el("thead");
    thead.append(trh);
    table.append(thead);
    const tbody = el("tbody");
    for (const linha of d.linhas) {
      const tr = el("tr");
      linha.forEach((c, i) => tr.append(el("td", d.numericas[i] ? "num" : "", c)));
      tbody.append(tr);
    }
    table.append(tbody);
    const n = d.linhas.length;
    content.append(table, el("div", "count", `── ${n} registro${n !== 1 ? "s" : ""} ──`));
  },

  grafico(s) {
    const d = s.dados;
    const head = el("h2", "headline", "📈 " + d.titulo);
    if (d.unidade) head.append(el("span", "meta", "(" + d.unidade + ")"));
    content.append(head);

    const valores = d.series.map((p) => p.valor);
    const top = Math.max(0, ...valores);
    const bottom = Math.min(0, ...valores);
    const range = top - bottom || 1;
    const zeroPct = (top / range) * 100; // distância do topo até a linha zero
    const maxIdx = valores.indexOf(Math.max(...valores));

    const chart = el("div", "chart");
    // Altura do plot: o que sobra no painel depois do título e dos rótulos.
    const zero = el("div", "zero");
    zero.style.top = zeroPct + "%";
    chart.append(zero);
    const labels = el("div", "chart-labels");

    d.series.forEach((p, i) => {
      const col = el("div", "col");
      const h = (Math.abs(p.valor) / range) * 100;
      const bar = el("div", "bar" + (p.valor < 0 ? " neg" : "") + (i === maxIdx && p.valor > 0 ? " max" : ""));
      const val = el("div", "val", fmt.format(p.valor) + (d.unidade ? " " + d.unidade : ""));
      bar.style.height = h + "%";
      if (p.valor >= 0) {
        bar.style.bottom = 100 - zeroPct + "%";
        val.style.bottom = `calc(${100 - zeroPct + h}% + 0.3rem)`;
      } else {
        bar.style.top = zeroPct + "%";
        val.style.top = `calc(${zeroPct + h}% + 0.3rem)`;
      }
      col.append(bar, val);
      chart.append(col);
      labels.append(el("span", "", p.label));
    });
    content.append(chart, labels);
    // Reserva espaço para o rótulo de valor acima da maior barra.
    const free = content.clientHeight - head.offsetHeight - labels.offsetHeight - 80;
    chart.style.setProperty("--plot-h", Math.max(200, free) + "px");
    chart.style.marginTop = "2.5rem";
  },

  jogos_futebol(s) {
    const d = s.dados;
    const head = el("h2", "headline", "⚽ " + d.titulo);
    head.style.color = "var(--yellow)";
    if (d.data) head.append(el("span", "meta", d.data));
    content.append(head);

    const por = (st) => d.jogos.filter((j) => j.status === st);
    const temPlacar = (j) => j.placar_casa !== null && j.placar_fora !== null;

    const aoVivo = por("ao_vivo");
    if (aoVivo.length) {
      const t = el("div", "section-title live");
      t.append(el("span", "dot"), "AO VIVO");
      content.append(t);
      for (const j of aoVivo) {
        const card = el("div", "live-card");
        const teams = el("div", "teams");
        teams.append(
          el("div", "team home", j.time_casa),
          el("div", "score", temPlacar(j) ? `${j.placar_casa} × ${j.placar_fora}` : "– × –"),
          el("div", "team away", j.time_fora),
        );
        card.append(teams);
        if (j.destaque) card.append(el("div", "highlight", "↳ " + j.destaque));
        if (j.estadio) card.append(el("div", "venue", "📍 " + j.estadio));
        content.append(card);
      }
    }

    const encerrados = por("encerrado");
    if (encerrados.length) {
      content.append(el("div", "section-title done", "✅ ENCERRADOS"));
      for (const j of encerrados) {
        const row = el("div", "match-row");
        let ch = "", cf = "";
        if (temPlacar(j) && j.placar_casa !== j.placar_fora) {
          const casaVence = j.placar_casa > j.placar_fora;
          ch = casaVence ? "win" : "lose";
          cf = casaVence ? "lose" : "win";
        }
        row.append(
          el("span", "time", "FIM"),
          el("span", "home " + ch, j.time_casa),
          el("span", "mid", temPlacar(j) ? `${j.placar_casa} × ${j.placar_fora}` : "× ×"),
          el("span", "away " + cf, j.time_fora),
          el("span", "venue", j.estadio),
        );
        content.append(row);
        if (j.destaque) content.append(el("div", "match-note", "↳ " + j.destaque));
      }
    }

    const agendados = por("agendado");
    if (agendados.length) {
      content.append(el("div", "section-title next", "🕐 AGENDA"));
      for (const j of agendados) {
        const row = el("div", "match-row");
        row.append(
          el("span", "time", j.horario || "—"),
          el("span", "home", j.time_casa),
          el("span", "mid vs", "vs"),
          el("span", "away", j.time_fora),
          el("span", "venue", j.estadio),
        );
        content.append(row);
      }
    }
  },
};

// Timers das views (relógios, metrônomo...): limpos a cada troca de tela.
let viewTimers = [];
function every(fn, ms) {
  viewTimers.push(setInterval(fn, ms));
}

const params = new URLSearchParams(location.search);
const PREVIEW = params.get("preview");
if (PREVIEW) document.body.classList.add("preview");

function showScreen(screen, live) {
  const mesmaTela = live && current && lastShown && lastShown.tipo === screen.tipo;
  lastShown = screen;
  viewTimers.forEach(clearInterval);
  viewTimers = [];
  const full = screen.layout === "full";
  document.body.classList.toggle("full", full);
  $("brand-sub").textContent = full ? "· " + (screen.titulo || "") : "· MatrixUI";
  $("panel-title").textContent = screen.titulo || "PAINEL PRINCIPAL";
  const scroll = content.scrollTop;
  content.replaceChildren();
  content.scrollTop = 0;
  const view = VIEWS[screen.view] || VIEWS.html;
  let opts = {};
  try {
    opts = view(screen) || {};
  } catch (err) {
    content.replaceChildren(el("pre", "", "Erro ao desenhar a tela: " + err));
  }
  Rain.toggle(Boolean(opts.rain) && config.rain);
  if (mesmaTela) {
    content.scrollTop = scroll; // atualização ao vivo: sem animação
    return;
  }
  content.classList.remove("enter");
  void content.offsetWidth; // reinicia a animação
  content.classList.add("enter");
}

// -------------------------------------------------- chuva Matrix (canvas)
// Limitada a ~15 fps e só ativa na tela de boas-vindas: barata em CPU.
const Rain = (() => {
  const ctx = rain.getContext("2d");
  const FPS = 15;
  let drops = [], size = 18, timer = null;

  function resize() {
    rain.width = rain.clientWidth;
    rain.height = rain.clientHeight;
    size = Math.max(14, Math.round(rain.width / 90));
    drops = Array.from({ length: Math.ceil(rain.width / size) }, () => Math.random() * -50);
  }
  function frame() {
    ctx.fillStyle = "rgba(13, 17, 23, 0.25)";
    ctx.fillRect(0, 0, rain.width, rain.height);
    ctx.fillStyle = "#00ff00";
    ctx.font = size + "px monospace";
    for (let i = 0; i < drops.length; i++) {
      ctx.fillText(Math.random() < 0.5 ? "0" : "1", i * size, drops[i] * size);
      if (drops[i] * size > rain.height && Math.random() > 0.975) drops[i] = 0;
      drops[i] += 1;
    }
  }
  return {
    toggle(on) {
      rain.classList.toggle("on", on);
      if (on && !timer) { resize(); timer = setInterval(frame, 1000 / FPS); }
      if (!on && timer) { clearInterval(timer); timer = null; }
    },
    resize() { if (timer) resize(); },
  };
})();

// --------------------------------------------------------------- WebSocket
let current = null;
let lastShown = null;
let retry = 1000;

function connect() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const q = PREVIEW ? "?preview=" + encodeURIComponent(PREVIEW) : "";
  const ws = new WebSocket(`${proto}//${location.host}/ws${q}`);

  ws.onopen = () => { retry = 1000; };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    switch (msg.kind) {
      case "snapshot":
        // Página nova no servidor (projeto atualizado): recarrega para pegá-la.
        if (config.build && msg.config && msg.config.build && msg.config.build !== config.build) {
          location.reload();
          return;
        }
        Object.assign(config, msg.config || {});
        $("log").replaceChildren();
        (msg.logs || []).forEach(addLog);
        setStatus(msg.status, msg.last_update);
        current = msg.screen;
        showScreen(current);
        break;
      case "screen":
        current = msg.screen;
        showScreen(current, msg.live);
        break;
      case "reload":
        if (!PREVIEW) location.reload();
        break;
      case "log":
        addLog(msg.entry);
        break;
      case "status":
        setStatus(msg.status, msg.last_update);
        break;
    }
  };
  ws.onclose = () => {
    setStatus("OFFLINE");
    setTimeout(connect, retry);
    retry = Math.min(retry * 2, 10000);
  };
}

// Redesenha ao mudar o tamanho da janela (ajuste de fontes e gráfico).
let resizeTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    Rain.resize();
    if (current) showScreen(current);
  }, 200);
});

// views.js (carregado depois deste arquivo) completa o VIEWS antes da conexão.
window.addEventListener("DOMContentLoaded", connect);
