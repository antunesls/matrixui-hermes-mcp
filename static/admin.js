// Hermes · gerenciamento. Fala com /admin/api/* (cookie de sessão +
// cabeçalho X-Hermes-Admin em toda requisição que altera algo).
"use strict";

const $ = (id) => document.getElementById(id);
function h(spec, ...kids) {
  const [tag, ...cls] = spec.split(".");
  const n = document.createElement(tag || "div");
  if (cls.length) n.className = cls.join(" ");
  for (const k of kids) if (k !== null && k !== undefined && k !== false) n.append(k instanceof Node ? k : String(k));
  return n;
}
function btn(texto, fn, cls) {
  const b = h("button" + (cls ? "." + cls : ""), texto);
  b.type = "button";
  b.addEventListener("click", fn);
  return b;
}

let estado = null;

// --------------------------------------------------------------------- API
async function api(metodo, caminho, corpo) {
  const opts = { method: metodo, headers: { "X-Hermes-Admin": "1" }, credentials: "same-origin" };
  if (corpo instanceof FormData) opts.body = corpo;
  else if (corpo !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(corpo);
  }
  const r = await fetch("/admin/api/" + caminho, opts);
  let j = {};
  try { j = await r.json(); } catch { /* sem corpo */ }
  if (r.status === 401 && caminho !== "login" && caminho !== "senha") {
    mostrarLogin();
    throw new Error("sessão expirada");
  }
  if (!r.ok || j.ok === false) throw new Error(j.erro || r.statusText);
  return j;
}

// ------------------------------------------------------------------- login
function mostrarLogin() {
  $("app").hidden = true;
  $("login").hidden = false;
  $("senha").focus();
}
$("login-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("login-erro").textContent = "";
  try {
    await api("POST", "login", { senha: $("senha").value });
    $("senha").value = "";
    iniciar();
  } catch (e) {
    $("login-erro").textContent = e.message;
  }
});
$("sair").addEventListener("click", async () => {
  await api("POST", "logout").catch(() => {});
  mostrarLogin();
});

// ----------------------------------------------------------------- prévias
function encaixar(wrap) {
  const f = wrap.querySelector("iframe");
  const ajusta = () => { f.style.transform = `scale(${wrap.clientWidth / 1920})`; };
  new ResizeObserver(ajusta).observe(wrap);
  ajusta();
}
encaixar($("live-wrap"));
encaixar($("prev-wrap"));

// ------------------------------------------------------------ atualização
const nomeTela = (t) => (estado.telas.find((x) => x.tipo === t) || { label: t }).label;

function fmtUptime(s) {
  if (!s) return "—";
  const d = Math.floor(s / 86400), hh = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return (d ? d + "d " : "") + hh + "h " + m + "min";
}

function renderSituacao() {
  const e = estado, r = e.rotacao;
  let modo = "Automático";
  if (e.fixo) modo = "Fixada em " + nomeTela(e.fixo);
  else if (r.ativo && e.ocioso_ha >= r.ocioso_seg) modo = "Carrossel girando";
  else if (r.ativo) modo = `Automático (carrossel em ${Math.max(0, r.ocioso_seg - e.ocioso_ha)} s)`;
  const linhas = [
    ["Tela", e.atual === "erro" ? "Erro" : nomeTela(e.atual)], ["Modo", modo], ["Status", e.status],
    ["Monitores conectados", e.monitores], ["Mensagens hoje", `${e.contadores.mensagens} (${e.contadores.erros} erros)`],
    ["Versão", e.versao],
  ];
  $("situacao").replaceChildren(...linhas.flatMap(([k, v]) => [h("dt", k), h("dd", v)]));
  $("auto").disabled = !e.fixo;
}

function renderSistema() {
  const s = estado.sistema || {}, l = estado.llm || {}, m = s.mem || {};
  const v = (x, suf = "") => (x === null || x === undefined ? "—" : x + suf);
  const linhas = [
    ["Aparelho", v(s.host)], ["CPU", v(s.cpu, "%")], ["Temperatura", v(s.temp_cpu, " °C")],
    ["Memória", m.total_gb ? `${m.usado_gb} de ${m.total_gb} GB (${Math.round(m.pct)}%)` : "—"],
    ["Disco", s.disco ? `${s.disco.pct}% usado · ${s.disco.livre_gb} GB livres` : "—"],
    ["Ligado há", fmtUptime(s.uptime_s)],
    ["LLM", l.online ? "online · " + (l.modelo || "") : "offline (" + (l.url || "") + ")"],
    ["Tokens/s", l.metrics ? v(l.tps) : "sem --metrics no llama-server"],
  ];
  $("sis").replaceChildren(...linhas.flatMap(([k, val]) => [h("dt", k), h("dd", val)]));
}

function renderLogs() {
  const ol = $("logs");
  const noFim = ol.scrollTop + ol.clientHeight >= ol.scrollHeight - 10;
  ol.replaceChildren(...estado.logs.map((e) => h("li", h("span.ts", e.ts), h("span." + e.level, `[${e.level}] `), e.message)));
  if (noFim) ol.scrollTop = ol.scrollHeight;
}

const FONTES = { local: "AO VIVO", hermes: "HERMES", composta: "COMBINADA", admin: "MANUAL" };
function renderTelas() {
  const lista = $("lista-telas");
  lista.replaceChildren();
  for (const t of estado.telas) {
    const tile = h("div.tile" + (estado.atual === t.tipo ? ".atual" : "") + (estado.fixo === t.tipo ? ".fixa" : ""));
    let st = t.tem_dados ? "com dados" : t.disponivel ? "pronta" : "sem dados — envie pelo Hermes ou edite";
    if (estado.fixo === t.tipo) st = "FIXADA · " + st;
    else if (estado.atual === t.tipo) st = "NO MONITOR · " + st;
    tile.append(
      h("div.tile-head", h("span.tile-nome", t.label), h("span.badge." + t.fonte, FONTES[t.fonte] || t.fonte)),
      h("div.estado-dados" + (t.disponivel ? "" : ".dim"), st),
      h("div.acoes",
        btn("Mostrar", () => acao("mostrar", { tipo: t.tipo })),
        estado.fixo === t.tipo ? btn("Desafixar", () => acao("fixar", { tipo: null }))
          : btn("Fixar", () => acao("fixar", { tipo: t.tipo })),
        btn("Editar", () => abrirEditor(t.tipo), "ghost")));
    tile.querySelectorAll(".acoes button").forEach((b, i) => { if (i < 2 && !t.disponivel && estado.fixo !== t.tipo) b.disabled = true; });
    lista.append(tile);
  }
}

// --------------------------------------------------------------- carrossel
let rot = null;
function renderRotacao(forcar) {
  if (rot && !forcar) return; // não apaga edições ainda não salvas
  rot = JSON.parse(JSON.stringify(estado.rotacao));
  desenharRotacao();
  const sel = $("rot-add");
  sel.replaceChildren(...estado.telas.map((t) => { const o = h("option", t.label); o.value = t.tipo; return o; }));
}
function desenharRotacao() {
  $("rot-ativo").checked = rot.ativo;
  $("rot-ocioso").value = rot.ocioso_seg;
  const ol = $("rot-itens");
  ol.replaceChildren();
  rot.itens.forEach((it, i) => {
    const t = estado.telas.find((x) => x.tipo === it.tipo);
    const seg = h("input.num");
    seg.type = "number"; seg.min = 5; seg.max = 3600; seg.value = it.segundos;
    seg.setAttribute("aria-label", "Segundos para " + (t ? t.label : it.tipo));
    seg.addEventListener("change", () => { it.segundos = Number(seg.value) || 20; });
    const li = h("li" + (t && t.disponivel ? "" : ".sem"), h("span.nome", (i + 1) + ". " + (t ? t.label : it.tipo) + (t && t.disponivel ? "" : " (sem dados)")),
      seg, h("span.dim", "s"),
      btn("↑", () => mover(i, -1), "ghost"), btn("↓", () => mover(i, 1), "ghost"),
      btn("Remover", () => { rot.itens.splice(i, 1); desenharRotacao(); }, "ghost"));
    ol.append(li);
  });
  if (!rot.itens.length) ol.append(h("li.dim", "Nenhuma tela no carrossel."));
}
function mover(i, d) {
  const j = i + d;
  if (j < 0 || j >= rot.itens.length) return;
  [rot.itens[i], rot.itens[j]] = [rot.itens[j], rot.itens[i]];
  desenharRotacao();
}
$("rot-ativo").addEventListener("change", (e) => { rot.ativo = e.target.checked; });
$("rot-ocioso").addEventListener("change", (e) => { rot.ocioso_seg = Number(e.target.value) || 180; });
$("rot-add-btn").addEventListener("click", () => { rot.itens.push({ tipo: $("rot-add").value, segundos: 20 }); desenharRotacao(); });
$("rot-salvar").addEventListener("click", async () => {
  try {
    await api("PUT", "rotacao", rot);
    rot = null;
    await atualizar();
    renderRotacao(true);
  } catch (e) { alertaErro(e); }
});

// -------------------------------------------------------------- ações
function alertaErro(e) {
  const p = $("situacao").parentElement.querySelector(".erro") || h("p.erro");
  p.textContent = "Erro: " + e.message;
  $("situacao").after(p);
  setTimeout(() => p.remove(), 6000);
}
async function acao(caminho, corpo) {
  try {
    await api("POST", caminho, corpo);
    await atualizar();
  } catch (e) { alertaErro(e); }
}
$("auto").addEventListener("click", () => acao("fixar", { tipo: null }));
$("recarregar").addEventListener("click", () => acao("recarregar"));
$("reiniciar").addEventListener("click", async () => {
  if (!confirm("Reiniciar o programa do display? O monitor fica alguns segundos sem atualizar.")) return;
  await acao("reiniciar");
  setTimeout(() => { $("live").src = "/"; }, 4000);
});

$("senha-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const msg = $("senha-msg");
  try {
    await api("PUT", "senha", { atual: $("senha-atual").value, nova: $("senha-nova").value });
    msg.className = "small ok";
    msg.textContent = "Senha trocada. As outras sessões foram encerradas.";
    ev.target.reset();
  } catch (e) {
    msg.className = "small erro";
    msg.textContent = e.message;
  }
});

// ------------------------------------------------------------------ editor
// Formulários amigáveis para as telas editadas à mão; as demais usam JSON.
const SEL = (...o) => ({ t: "select", op: o });
const FORMS = {
  boas_vindas: [{ k: "titulo", l: "Título" }, { k: "subtitulo", l: "Subtítulo" }, { k: "mensagem", l: "Mensagem" },
                { k: "cor_tema", l: "Cor do tema", t: "color" }],
  alerta: [{ k: "texto", l: "Texto (curto)" }, { k: "subtitulo", l: "Detalhe" }, { k: "nivel", l: "Nível", ...SEL("info", "aviso", "critico") }],
  qrcode: [{ k: "conteudo", l: "Conteúdo (link ou texto)" }, { k: "legenda", l: "Legenda" }],
  avatar: [{ k: "estado", l: "Estado", ...SEL("ocioso", "ouvindo", "pensando", "falando") }, { k: "fala", l: "Fala", t: "area" }],
  agenda: [{ k: "titulo", l: "Título" },
           { k: "eventos", l: "Compromissos", t: "list", cols: [{ k: "inicio", l: "Início", t: "time" }, { k: "fim", l: "Fim", t: "time" },
             { k: "titulo", l: "Título" }, { k: "local", l: "Local" }, { k: "nota", l: "Nota" }] }],
  diakonia: [{ k: "titulo", l: "Culto / evento" },
             { k: "escala", l: "Escala", t: "list", cols: [{ k: "ministerio", l: "Ministério" }, { k: "voluntario", l: "Voluntário" },
               { k: "status", l: "Status", ...SEL("a_caminho", "chegou", "falta") }] },
             { k: "equipamentos", l: "Equipamentos", t: "list", cols: [{ k: "nome", l: "Nome" }, { k: "status", l: "Status", ...SEL("online", "aguardando", "offline") }] },
             { k: "avisos", l: "Avisos (um por linha)", t: "lines" }],
  rede: [{ k: "dispositivos", l: "Dispositivos para monitorar (ping a cada 30 s)", t: "list",
           cols: [{ k: "nome", l: "Nome" }, { k: "host", l: "IP ou nome" }, { k: "descricao", l: "Descrição" }] }],
  kronos: [{ k: "host", l: "IP ou nome do Kronos (vazio = HERMES_KRONOS_HOST)" }],
  firewall: [{ k: "url", l: "Endereço do OPNsense (https://IP)" },
             { k: "nome", l: "Nome exibido (vazio = nome do firewall)" },
             { k: "key", l: "Chave da API (vazio = manter a atual)", t: "password" },
             { k: "secret", l: "Segredo da API (vazio = manter o atual)", t: "password" },
             { k: "interfaces_top", l: "Redes medidas em “quem está usando” (uma por linha; vazio = as 3 com mais tráfego)", t: "lines" },
             { k: "wans", l: "Links de internet (uma por linha; vazio = detectar)", t: "lines" },
             { k: "verificar_tls", l: "Certificado válido (desmarcado = autoassinado, fixado na 1ª conexão)", t: "check" },
             { k: "renovar_certificado", l: "Aceitar o certificado novo do firewall", t: "check" }],
  uptimekuma: [{ k: "url", l: "Endereço do Uptime Kuma (http://IP:porta)" },
               { k: "titulo", l: "Título (opcional)" },
               { k: "key", l: "API key (Settings → API Keys; vazio = manter a atual)", t: "password" },
               { k: "ocultar", l: "Monitores para esconder (um nome por linha)", t: "lines" },
               { k: "cert_aviso_dias", l: "Avisar certificados que vencem em até (dias)", t: "number" }],
  meshtastic: [{ k: "host", l: "IP ou nome do nó (vazio = HERMES_MESH_HOST)" },
               { k: "mostrar_mensagens", l: "Mostrar as mensagens do canal no monitor", t: "check", def: true }],
  mural: [{ k: "wifi", l: "Wi-Fi de visitas", t: "group", campos: [{ k: "ssid", l: "Nome da rede (SSID)" },
            { k: "senha", l: "Senha", t: "password" }, { k: "seguranca", l: "Segurança", ...SEL("WPA", "WEP", "NENHUMA") }] },
          { k: "tocando", l: "Tocando agora", t: "group", campos: [{ k: "musica", l: "Música" }, { k: "artista", l: "Artista" },
            { k: "linha", l: "Linha atual da letra" }, { k: "proxima", l: "Próxima linha" }, { k: "progresso", l: "Progresso (0–100)", t: "number" }] }],
  tarefas: [{ k: "titulo", l: "Título" },
            { k: "itens", l: "Tarefas", t: "list", cols: [{ k: "texto", l: "Tarefa" }, { k: "feito", l: "Feita", t: "check" },
              { k: "prioridade", l: "Prioridade", ...SEL("alta", "media", "baixa") }] }],
};

function input(c, valor) {
  let n;
  if (c.t === "select") {
    n = h("select", ...c.op.map((o) => { const op = h("option", o); op.value = o; return op; }));
    n.value = valor ?? c.op[0];
  } else if (c.t === "area" || c.t === "lines") {
    n = h("textarea");
    n.rows = c.t === "lines" ? 4 : 3;
    n.value = c.t === "lines" ? (valor || []).join("\n") : valor ?? "";
  } else {
    n = h("input");
    n.type = { check: "checkbox", number: "number", color: "color", time: "time", password: "password" }[c.t] || "text";
    if (c.t === "check") n.checked = Boolean(valor ?? c.def);
    else n.value = valor ?? (c.t === "color" ? "#00ff9c" : "");
    if (c.t === "password") n.autocomplete = "off";
  }
  n.setAttribute("aria-label", c.l);
  const ler = () => {
    if (c.t === "check") return n.checked;
    if (c.t === "number") return n.value === "" ? undefined : Number(n.value);
    if (c.t === "lines") return n.value.split("\n").map((x) => x.trim()).filter(Boolean);
    return n.value;
  };
  return { n, ler };
}

// Monta os campos de `campos` com os valores de `obj`; ler() devolve o objeto
// editado (chaves que o formulário não conhece são preservadas).
function montarCampos(campos, obj) {
  obj = obj || {};
  const raiz = h("div");
  const leitores = [];
  for (const c of campos) {
    if (c.t === "group") {
      const g = montarCampos(c.campos, obj[c.k]);
      raiz.append(h("fieldset", h("legend", c.l), g.n));
      leitores.push((o) => { o[c.k] = g.ler(); });
    } else if (c.t === "list") {
      const linhas = [];
      const tbody = h("tbody");
      const add = (item) => {
        const tr = h("tr");
        const cel = c.cols.map((col) => { const i = input(col, (item || {})[col.k]); tr.append(h("td", i.n)); return [col.k, i.ler]; });
        const reg = { item: item || {}, cel };
        tr.append(h("td.x", btn("✕", () => { linhas.splice(linhas.indexOf(reg), 1); tr.remove(); }, "ghost")));
        linhas.push(reg);
        tbody.append(tr);
      };
      (obj[c.k] || []).forEach(add);
      const tabela = h("table.lista", h("thead", h("tr", ...c.cols.map((col) => h("th", col.l)), h("th"))), tbody);
      raiz.append(h("fieldset", h("legend", c.l), tabela, btn("+ Adicionar", () => add(null), "ghost")));
      leitores.push((o) => {
        o[c.k] = linhas.map(({ item, cel }) => {
          const r = { ...item };
          for (const [k, ler] of cel) { const v = ler(); if (v === undefined || v === "") delete r[k]; else r[k] = v; }
          return r;
        });
      });
    } else {
      const i = input(c, obj[c.k]);
      raiz.append(c.t === "check" ? h("label.campo.check", i.n, c.l) : h("label.campo", h("span", c.l), i.n));
      leitores.push((o) => { const v = i.ler(); if (v === undefined || v === "") delete o[c.k]; else o[c.k] = v; });
    }
  }
  return { n: raiz, ler: () => { const o = { ...obj }; leitores.forEach((f) => f(o)); return o; } };
}

let ed = null; // { tipo, tela, form, modo }
function abrirEditor(tipo) {
  const t = estado.telas.find((x) => x.tipo === tipo);
  const temForm = Boolean(FORMS[tipo]);
  ed = { tipo, tela: t, form: null, modo: temForm ? "form" : "json" };
  $("ed-titulo").textContent = "Editar · " + t.label;
  $("ed-msg").textContent = "";
  $("tab-form").hidden = !temForm;
  carregarDados(t.raw ?? (["local", "composta"].includes(t.fonte) ? {} : t.exemplo));
  $("ed-fotos").hidden = tipo !== "mural";
  if (tipo === "mural") renderFotos();
  const semEdicao = ["llm", "ambiente", "hermes"].includes(tipo) && !t.raw;
  $("ed-salvar").disabled = $("ed-mostrar").disabled = false;
  if (semEdicao) {
    $("ed-msg").textContent = "Esta tela é preenchida sozinha (coletas locais e dados das outras telas); não há o que editar.";
  }
  $("prev").src = "/?preview=" + encodeURIComponent(tipo);
  $("editor").showModal();
}
function carregarDados(dados) {
  if (FORMS[ed.tipo]) {
    ed.form = montarCampos(FORMS[ed.tipo], dados);
    $("ed-campos").replaceChildren(ed.form.n);
  }
  $("ed-json").value = JSON.stringify(dados, null, 2);
  trocarAba(ed.modo);
}
function trocarAba(modo) {
  if (modo === "json" && ed.modo === "form" && ed.form) $("ed-json").value = JSON.stringify(ed.form.ler(), null, 2);
  if (modo === "form" && ed.modo === "json") {
    try { ed.form = montarCampos(FORMS[ed.tipo], JSON.parse($("ed-json").value)); $("ed-campos").replaceChildren(ed.form.n); }
    catch (e) { $("ed-msg").textContent = "JSON inválido: " + e.message; return; }
  }
  ed.modo = modo;
  $("ed-campos").hidden = modo !== "form";
  $("ed-json").hidden = modo !== "json";
  $("tab-form").setAttribute("aria-selected", modo === "form");
  $("tab-json").setAttribute("aria-selected", modo === "json");
}
$("tab-form").addEventListener("click", () => trocarAba("form"));
$("tab-json").addEventListener("click", () => trocarAba("json"));

function dadosDoEditor() {
  if (ed.modo === "form") return ed.form.ler();
  return JSON.parse($("ed-json").value || "{}");
}
async function salvar(mostrar) {
  const msg = $("ed-msg");
  try {
    const dados = dadosDoEditor();
    await api("PUT", "telas/" + ed.tipo, { dados, mostrar });
    msg.className = "small ok";
    msg.textContent = mostrar ? "Salvo e no monitor." : "Salvo.";
    await atualizar();
    ed.tela = estado.telas.find((x) => x.tipo === ed.tipo);
  } catch (e) {
    msg.className = "small erro";
    msg.textContent = e.message;
  }
}
$("ed-salvar").addEventListener("click", () => salvar(false));
$("ed-mostrar").addEventListener("click", () => salvar(true));
$("ed-exemplo").addEventListener("click", () => carregarDados(ed.tela.exemplo));
$("ed-apagar").addEventListener("click", async () => {
  if (!confirm("Apagar os dados de " + ed.tela.label + "?")) return;
  try {
    await api("DELETE", "telas/" + ed.tipo);
    await atualizar();
    ed.tela = estado.telas.find((x) => x.tipo === ed.tipo);
    carregarDados(ed.tela.exemplo);
    $("ed-msg").textContent = "Dados apagados (o formulário mostra o exemplo).";
  } catch (e) { $("ed-msg").textContent = e.message; }
});
$("editor").addEventListener("close", () => { $("prev").src = "about:blank"; ed = null; });

function renderFotos() {
  $("foto-lista").replaceChildren(...estado.fotos.map((nome) => {
    const img = new Image();
    img.src = "/media/fotos/" + nome;
    img.alt = "Foto do mural";
    return h("div.foto", img, btn("✕", async () => {
      await api("DELETE", "fotos/" + nome).catch((e) => { $("foto-msg").textContent = e.message; });
      await atualizar();
      renderFotos();
    }));
  }));
  if (!estado.fotos.length) $("foto-lista").append(h("p.dim.small", "Nenhuma foto ainda."));
}
$("foto-arq").addEventListener("change", async (ev) => {
  const msg = $("foto-msg");
  const arqs = [...ev.target.files];
  let ok = 0;
  for (const [i, arq] of arqs.entries()) {
    msg.textContent = `Enviando ${i + 1} de ${arqs.length}…`;
    const fd = new FormData();
    fd.append("foto", arq);
    try { await api("POST", "fotos", fd); ok++; } catch (e) { msg.textContent = arq.name + ": " + e.message; }
  }
  if (ok === arqs.length) msg.textContent = `${ok} foto(s) enviada(s).`;
  ev.target.value = "";
  await atualizar();
  renderFotos();
});

// ------------------------------------------------------------------ início
async function atualizar() {
  estado = await api("GET", "estado");
  renderSituacao();
  renderSistema();
  renderLogs();
  if (!$("editor").open) renderTelas();
  renderRotacao(false);
}

let timer = null;
async function iniciar() {
  try {
    await atualizar();
  } catch {
    return; // api() já mostrou o login
  }
  $("login").hidden = true;
  $("app").hidden = false;
  if ($("live").src.endsWith("about:blank")) $("live").src = "/";
  clearInterval(timer);
  timer = setInterval(() => { if (!$("app").hidden) atualizar().catch(() => {}); }, 3000);
}
iniciar();
