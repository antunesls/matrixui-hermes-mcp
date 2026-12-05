# Changelog

Todas as mudanças notáveis neste projeto serão documentadas neste arquivo.

O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/), e este projeto
adere ao [Semantic Versioning](https://semver.org/lang/pt-BR/).

## [Unreleased]

### Added

- **Tela `uptimekuma` (modo web):** status de todos os monitores do Uptime Kuma pelo
  `/metrics` (API key em `~/.config/hermes/uptimekuma.json`, 0600): problemas em destaque,
  tempo de resposta, uptime de 24 h e aviso de certificado vencendo.
- **Telas do firewall OPNsense (modo web):** `firewall` (visão geral), `fw_seguranca`,
  `fw_trafego` e `fw_parede`, lidas pela API REST com um usuário só-leitura
  (`web_firewall.py`). A chave fica em `~/.config/hermes/opnsense.json` (0600), nunca no
  estado; certificado autoassinado é fixado na primeira conexão. Configuração em
  /admin → Firewall · visão geral.
- **Telas `kronos` e `meshtastic` (modo web):** servidor de tempo GPS/NTP, lido do
  `status.json` publicado por `kronos/` (timer do systemd), e nó Meshtastic pela API
  TCP, somente leitura, com opção de ocultar as mensagens do canal.
- **Modo web (`web_display.py`), fase 1:** interface servida no browser (aiohttp +
  WebSocket), com o mesmo protocolo NDJSON da TUI na porta 9999 — `mcp_server.py`
  não muda. Views nativas para `markdown`, `tabela`, `grafico`, `jogos_futebol` e
  boas-vindas; demais skills via export HTML dos renderers Rich. Frontend em
  `static/` sem dependências externas, com CSP e texto sempre escapado.
- **`hermes_display.py`:** inicia a TUI ou o modo web conforme `HERMES_DISPLAY`.
- **Modo web, fase 2 — kiosk (`kiosk.sh`):** sobe `web_display.py` e o browser
  (Chromium ou cog) em tela cheia dentro do `cage`, reiniciando ambos se caírem;
  volta para a TUI se o browser falhar 5 vezes seguidas.
- **`install.sh`:** `HERMES_DISPLAY=web` instala `cage` + browser e configura o
  `.bash_profile` para iniciar o `kiosk.sh` no TTY1. Sem a variável, nada muda (TUI).
- **Modo web, fase 3 — telas e gerenciamento:**
  - Views nativas para todas as skills (`metricas`, `alerta`, `qrcode`, `tarefas`,
    `noticias`, `previsao_tempo`); o fallback Rich → HTML saiu.
  - 10 telas novas: painel do Hermes, monitor do LLM, rosto do agente, ambiente,
    agenda, Diakonia, DiakoPad, rede e casa, NFL ao vivo e mural (`web_screens.py`).
  - Coletas locais (`web_collectors.py`): CPU por núcleo, memória, temperatura,
    disco, `llama-server` e ping nos dispositivos da casa.
  - Cada tela guarda os últimos dados (persistidos em `web_state.json`); carrossel
    quando o agente fica ocioso; tela fixa; alertas críticos furam a fixação.
  - Página de gerenciamento `/admin` com senha: mostrar/fixar/editar telas
    (formulário ou JSON, com prévia), carrossel, fotos do mural, sistema e log.
  - Ferramentas MCP: `mostrar_tela`, `exibir_painel_hermes`, `exibir_avatar`,
    `exibir_agenda`, `exibir_diakonia`, `exibir_diakopad`, `exibir_nfl`,
    `atualizar_tocando_agora`. Payloads aceitam `"exibir": false` e `"mesclar": true`.
  - Kiosk instalado escuta em `0.0.0.0` (`HERMES_WEB_HOST`) para o `/admin` na rede.

### Fixed

- **`requirements.txt`:** `mcp[cli]` travado em `<2` — o mcp 2.x removeu
  `mcp.server.fastmcp` e quebrava instalações novas do `mcp_server.py`.

## [1.6.0] — 2026-06-13

### Changed

- **Logo substituído por arte customizada:** `logo.py` agora usa um logo ASCII
  manual estilo Matrix com borda própria (`╔═╗/╚═╝`), chuva binária, "MATRIX"
  em blocos ██, "UI" abaixo, e labels de status (`ACCESS_GRANTED`,
  `STATUS::ACTIVE`, `MATRIX_UI::READY`) e rodapé
  `[ booting interface ] [ neural display ] [ secure shell ]`.
- **Coloração inteligente por linha:** blocos ██ fixos em verde Matrix
  `#00ff00`; borda, status e decorações no cor tema configurável (default
  `#00ff9c`); chuva binária e rodapé em `dim`.
- **Removido pyfiglet do logo:** o logo é agora estático — sem geração
  dinâmica. `pyfiglet` permanece em uso apenas em `render_alerta` (`renderers.py`).
- **`VERSION` atualizado para `1.6.0`** em `logo.py`.
- **README:** header atualizado com o novo logo.

## [1.5.0] — 2026-06-13

### Fixed

- **Deadlock no protocolo TCP eliminado:** a TUI agora envia a resposta
  (`{"status":"ok"}` ou `{"status":"error","message":"..."}`) **imediatamente
  após processar cada mensagem** (dentro do `while`, não após EOF). O mcp_server
  não precisa mais fechar a conexão antes de ler a confirmação.

- **Propagação de erros TUI → MCP:** `_processar_mensagem` e `_render_skill`
  agora retornam `tuple[bool, str]`. Quando a TUI reporta erro, `_enviar_payload`
  interpreta a resposta e retorna a mensagem de erro real para o agente em vez do
  genérico `"✅ Monitor atualizado com sucesso."`.

- **Supressão de ruído de conexões HTTP:** se um browser ou ferramenta de
  health-check conectar na porta 9999 (ex.: `mcp dev` abrindo o inspector),
  a primeira linha com método HTTP (`GET`, `POST`, `OPTIONS`, etc.) causa
  fechamento silencioso da conexão — sem nenhuma entrada no log lateral.

- **Limite de 1 log de erro por conexão:** qualquer outro dado não-JSON limita
  o spam a 1 entrada de erro por conexão TCP (não por linha).

### Changed

- **`logo.py`:** adicionado "MATRIXUI" abaixo de "HERMES" em estilo Matrix —
  verde clássico `#00ff00`, fonte pyfiglet `digital` com fallback em box-drawing
  (╔╦╗╔═╗...). Versão atualizada para `1.5.0`. Chuva digital estilo Matrix
  adicionada como decoração.

## [1.4.0] — 2026-06-13

### Added

- **`logo.py` (novo):** constante `HERMES_LOGO_ASCII` (arte ASCII do projeto,
  embutida no README) e função `render_logo(cor) → RenderableType` que gera o logo
  via pyfiglet (font `doom`) com fallback hand-crafted. Executável standalone:
  `python logo.py` imprime o logo diretamente no terminal.

- **Tela de boas-vindas elaborada:** substitui o placeholder Markdown antigo por
  uma tela completa com logo do projeto, grade de informações do sistema (host TCP,
  porta, versão, hora de boot) e mensagem de status. Renderizada pela função
  `render_boas_vindas(dados)` em `renderers.py`.

- **Boas-vindas customizável via MCP:** o agente pode alterar a tela inicial sem
  reiniciar a TUI:
  - `personalizar_boas_vindas(titulo, subtitulo, mensagem, cor_tema)` — sobrescreve
    a tela com parâmetros escolhidos; a cor muda o tema visual inteiro (logo + bordas).
  - `resetar_boas_vindas()` — restaura o padrão com logo verde neon.

- **Protocolo estendido (`acao`):** dois novos valores:
  - `"set_welcome"` — define a tela de boas-vindas atual (suporta `tipo: "boas_vindas"`
    ou `tipo: "markdown"` com `conteudo`).
  - `"reset_welcome"` — restaura o default. Ambos persistem até o próximo reset ou
    reinício da TUI.

- **`acao: "clear"` aprimorado:** agora exibe a tela de boas-vindas *atual*
  (customizada ou padrão) em vez de um Markdown hardcoded. Tecla `C` também segue
  o mesmo comportamento.

### Changed

- **`tui_display.py`:** removida a constante `WELCOME_MARKDOWN`; adicionado atributo
  de instância `self._welcome` inicializado em `on_mount` com `render_boas_vindas`.
  `compose()` não define mais conteúdo inicial — o conteúdo é definido em `on_mount`
  após o servidor TCP ser registrado.
- **`renderers.py`:** adicionados `render_boas_vindas` ao registry `RENDERERS` e
  título `"⌂  BOAS-VINDAS"` ao dicionário `TITULOS_SKILL`.
- **README.md:** logo ASCII no cabeçalho; tabela de skills atualizada com as novas
  ferramentas; seção de exemplos inclui exemplo 8 (boas-vindas customizável) com
  payloads de `set_welcome` e `reset_welcome`.

## [1.3.0] — 2026-06-13

### Added

- **Protocolo estendido (`tipo` + `dados`):** o payload NDJSON agora aceita um campo
  `tipo` que seleciona um renderizador especializado. Sem `tipo` (ou `tipo: "markdown"`),
  o comportamento é idêntico ao original — **totalmente compatível**.

- **`renderers.py` (novo):** registry de renderizadores que transforma `dados`
  estruturados em renderables do Rich (Panel, Table, Columns, arte ASCII).

- **7 skills de renderização**, cada uma com um tool MCP dedicado e docstring rica:
  - `exibir_previsao_tempo` — cards de previsão do tempo estilo `wttr.in` (arte ASCII
    por condição, temperaturas, umidade, vento).
  - `exibir_tabela` — tabela rica (`rich.Table`) com bordas e cores.
  - `exibir_grafico` — gráfico de barras via `plotext` (com fallback unicode).
  - `exibir_metricas` — gauges/barras coloridas por limiar (verde/amarelo/vermelho).
  - `exibir_alerta` — banner com texto gigante via `pyfiglet`, cor por nível.
  - `exibir_qrcode` — QR code em ASCII via `qrcode`.
  - `exibir_tarefas` — checklist com ✓/☐ e prioridades coloridas.

- **Dependências:** `plotext>=5.2`, `pyfiglet>=1.0`, `qrcode>=7.4` (todas pure-python).

- **README:** nova seção "Skills disponíveis" com tabela de ferramentas e exemplos de
  payload para teste via `nc`; seção "Protocolo" atualizada com `tipo`/`dados`;
  seção "Exemplos de uso" documentando casos práticos de cada skill.

- **`examples.py` (novo):** 14 exemplos prontos de payloads (previsão, tabela, gráfico,
  métricas, alerta, QR, tarefas, markdown). Copia direto e cola no `nc` para testar.

### Changed

- **`tui_display.py`:** `_processar_mensagem` agora despacha por `tipo` via registry;
  `_set_content` aceita qualquer renderable do Rich (não só Markdown). Erros de
  renderização são capturados e exibidos como fallback sem derrubar a TUI.
- **`atualizar_monitor`:** docstring atualizada para orientar o uso das skills
  especializadas quando os dados forem estruturados.

## [1.2.0] — 2026-06-13

### Changed

- **Abordagem recomendada alterada:** getty@tty1 + .bash_profile agora é a **Opção A**
  (testada em produção, mais simples e confiável).
- **hermes-tui.service rebaixado:** agora é a **Opção B** (alternativa para quem prefere
  systemd reclama o TTY1 diretamente).
- **Removidos hardcodes:** todas as referências a `orangepi` foram substituídas por
  `<SEU_USUARIO>` ou `$HERMES_USER` para ser agnóstico do nome de usuário.

### Fixed

- **install.sh:** bug crítico no heredoc do override do getty — single-quoted `'EOF'`
  impedia expansão de `$HERMES_USER`. Mudado para double-quoted `"EOF"` com escape de
  `$TERM`. Agora o script gera o override correto para qualquer nome de usuário.
- **install.sh:** removido passo obrigatório de instalação do `hermes-tui.service` —
  agora foca em getty + bash_profile (fluxo simplificado).
- **Troubleshooting:** seção "TUI não aparece no monitor" atualizada para diagnosticar
  via getty@tty1 (Opção A) e hermes-tui.service (Opção B).

## [1.1.0] — 2026-06-13

### Added

- **install.sh** — Script Bash automatizado para instalação completa em um ambiente Linux
  (Orange Pi/Ubuntu Server). Detecta o usuário alvo, configura getty@tty1 com autologin,
  instala o serviço systemd, habilita restart automático e configura o ~/.bash_profile.
  Uso: `sudo bash install.sh [usuario]`.

- **Seção "Solução de Problemas" (Troubleshooting)** no README.md (PT + EN) com
  diagnóstico e fixes para:
  - getty@tty1 não sobe no boot
  - TUI não aparece no monitor
  - Porta 9999 já em uso

- **Comentários detalhados** no `config.example.json` para cada campo e variável de
  ambiente, facilitando a configuração na Orange Pi.

### Changed

- **hermes-tui.service** — Aumentado `RestartSec` de 2s para 3s para dar mais tempo
  ao serviço recuperar-se de falhas transitórias (ex.: TTY não pronto imediatamente
  após boot).

## [1.0.0] — 2026-06-13

### Added

- **Projeto inicial: Hermes Terminal Dashboard** — Plugin MCP completo e pronto para
  produção que permite a um agente de IA exibir informações visuais em um monitor
  físico ligado a um dispositivo Linux sem interface gráfica (Orange Pi, Ubuntu
  Server, etc.).

- **tui_display.py** — Interface visual (Textual + Rich) com:
  - Header em tempo real: título, relógio, indicador de status de conexão
  - Painel principal (70%): renderizador Markdown com suporte a títulos, listas,
    tabelas, blocos de código
  - Sidebar (30%): RichLog com histórico de atividades
  - Servidor asyncio TCP (NDJSON) em segundo plano
  - Atalhos: `Q` (sair), `C` (limpar)
  - Tema cyberpunk: cores neon verde (#00ff9c) e ciano (#00e5ff)

- **mcp_server.py** — Servidor MCP (SDK oficial `mcp[cli]`, transporte stdio) com:
  - Ferramenta `atualizar_monitor(conteudo_markdown, mensagem_log)` — exibe Markdown
    no painel principal
  - Ferramenta `limpar_monitor()` — reseta o painel
  - Docstrings ricas guiando o modelo sobre quando usar as ferramentas
  - Conexão TCP rápida com timeout e tratamento de erros gracioso
  - Mensagens amigáveis para a IA quando o monitor está offline

- **requirements.txt** — Dependências: `textual>=0.80`, `rich>=13.7`, `mcp[cli]>=1.2`

- **hermes-tui.service** — Unit systemd para rodar a TUI no TTY1 com:
  - Autoinício no boot via `WantedBy=multi-user.target`
  - Restart automático (`Restart=always`, `RestartSec=2`)
  - Captura de stdout/stderr para journald

- **config.example.json** — Exemplo de configuração MCP para o agente Hermes,
  mostrando como registrar o `mcp_server.py` via stdio.

- **README.md** (Português + English) — Documentação completa:
  - Descrição da arquitetura (diagram ASCII)
  - Protocolo NDJSON explicado
  - Guia de instalação (venv + pip)
  - 3 opções de rodar a TUI no TTY1 (systemd recomendado, openvt, tmux)
  - Configuração do Hermes
  - Testes manuais e via MCP Inspector
  - Referência de env vars e atalhos

- **.gitignore** — Padrões para Python, venv, IDEs, logs e arquivos locais.

[1.1.0]: https://github.com/antunesls/matrixui-hermes-mcp/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/antunesls/matrixui-hermes-mcp/releases/tag/v1.0.0
