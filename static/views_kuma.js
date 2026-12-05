// Hermes Web Display — tela do Uptime Kuma (dados de web_uptimekuma.py).
// Mesmas regras de views.js: texto sempre via textContent.
"use strict";

const KM_COR = { no_ar: "var(--green)", fora: "var(--red)", pendente: "var(--yellow)", manutencao: "var(--cyan)" };
const KM_ROTULO = { no_ar: "NO AR", fora: "FORA DO AR", pendente: "PENDENTE", manutencao: "MANUTENÇÃO" };

function kmMs(v) {
  if (v === null || v === undefined) return "—";
  return v >= 100 ? Math.round(v).toLocaleString("pt-BR") : v.toLocaleString("pt-BR", { maximumFractionDigits: 1 });
}
function kmPct(v) {
  if (v === null || v === undefined) return "—";
  return v >= 99.995 ? "100%" : v.toLocaleString("pt-BR", { maximumFractionDigits: v >= 99 ? 2 : 1 }) + "%";
}
function kmStat(rotulo, valor, cor, sub) {
  return h("div.stat", h("div.k", rotulo), h("div.stat-v" + (cor ? "." + cor : ""), valor), sub ? h("div.km-sub", sub) : null);
}

Object.assign(VIEWS, {
  uptimekuma(s) {
    const d = s.dados;
    if (!d.monitores) {
      const cfg = d.estado === "sem_config";
      content.append(h("div.alerta." + (cfg ? "info" : "aviso"),
        h("div.alerta-nivel", "UPTIME KUMA" + (d.url ? " · " + d.url.replace(/^https?:\/\//, "") : "")),
        h("div.big-text", cfg ? "Tela não configurada" : "SEM CONTATO"),
        h("div.alerta-sub", cfg ? "Informe o endereço e a API key em /admin → Uptime Kuma → Editar."
          : d.erro || "Aguardando a primeira leitura.")));
      return;
    }
    const c = d.contagem;
    const resumo = h("div.stat-row.km-resumo",
      kmStat("NO AR", c.no_ar, "green"),
      kmStat("FORA DO AR", c.fora, c.fora ? "red" : ""),
      kmStat("PENDENTES", c.pendente, c.pendente ? "yellow" : ""),
      kmStat("MANUTENÇÃO", c.manutencao, c.manutencao ? "cyan" : ""),
      kmStat("CERTIFICADOS", d.certs, d.certs ? "yellow" : "", `vencendo em até ${d.cert_aviso_dias} dias`));

    // Com muitos monitores, os que estão no ar viram linhas compactas; problemas sempre em card.
    const compacto = d.monitores.length > 12;
    const grade = h("div.km-grade"), mini = h("div.km-mini-grade");
    for (const m of d.monitores) {
      if (compacto && m.status === "no_ar") {
        mini.append(h("div.km-mini", dot(KM_COR.no_ar), h("span.km-mini-n", m.nome),
          h("span.km-mini-ms", kmMs(m.ms), h("span.km-u", " ms")),
          h("span.km-mini-up" + (m.uptime_1d !== null && m.uptime_1d < 99 ? ".yellow" : ""), kmPct(m.uptime_1d)),
          m.cert_aviso ? h("span.km-cert", m.cert_dias + " d") : null));
        continue;
      }
      const rodape = m.status === "fora"
        ? h("div.km-nums", h("span.km-fora", "FORA DO AR"),
            h("span.km-u", [m.fora_s >= 60 ? "há " + duracao(m.fora_s / 60) : null,
                            m.uptime_1d !== null && m.uptime_1d !== undefined ? kmPct(m.uptime_1d) + " em 24 h" : null]
              .filter(Boolean).join(" · ")))
        : h("div.km-nums",
            h("span.km-ms", kmMs(m.ms), h("span.km-u", " ms")),
            h("span.km-up", kmPct(m.uptime_1d), h("span.km-u", " 24 h")));
      const tags = [m.host, m.tipo.toUpperCase()].filter(Boolean).join(" · ");
      grade.append(h("div.km-card." + m.status,
        h("div.km-topo", dot(KM_COR[m.status]), h("b.km-nome", m.nome),
          m.cert_aviso ? h("span.km-cert", "cert " + m.cert_dias + " d") : null),
        h("div.km-sub", m.status === "no_ar" ? tags : KM_ROTULO[m.status] + (tags ? " · " + tags : "")),
        m.hist.length > 1 && m.status !== "fora" ? sparkline(m.hist, KM_COR[m.status]) : h("div.km-vazio"),
        rodape));
    }
    if (!d.monitores.length) grade.append(semDados("Nenhum monitor ativo."));
    const temCards = grade.childElementCount > 0, temMini = mini.childElementCount > 0;
    const aviso = d.estado !== "ok" ? h("div.km-erro", "⚠ " + (d.erro || "sem contato") + " — mostrando a última leitura.") : null;
    content.append(h("div.km" + (temMini ? ".com-mini" : ""), resumo, aviso, temCards ? grade : null,
      temMini ? h("div.km-mini-titulo.k", `NO AR · ${mini.childElementCount}`) : null, temMini ? mini : null));
  },
});
