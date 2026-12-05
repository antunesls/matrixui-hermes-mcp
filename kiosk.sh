#!/bin/bash
#
# Hermes Web Display — modo kiosk no monitor físico (TTY1).
#
# Chamado pelo ~/.bash_profile (via install.sh com HERMES_DISPLAY=web) quando o
# autologin do getty@tty1 abre a sessão. Rodar dentro dessa sessão é o que dá ao
# cage acesso ao DRM/seat via logind, sem configurar permissões à parte.
#
# O que faz:
#   1. Sobe web_display.py em segundo plano (reinicia se cair).
#   2. Espera a página responder.
#   3. Abre o browser em tela cheia dentro do cage (reinicia se cair).
#   4. Se o cage/browser falhar 5 vezes seguidas rapidamente, cai para a TUI —
#      o monitor nunca fica preto.
#
# Variáveis (todas opcionais):
#   HERMES_DIR         diretório do projeto       (default: pasta deste script)
#   PYTHON_BIN         python do venv              (default: $HERMES_DIR/.venv/bin/python)
#   HERMES_WEB_PORT    porta HTTP                  (default: 8080)
#   HERMES_BROWSER     chromium | cog | auto       (default: auto — chromium se houver)
#   HERMES_KIOSK_GPU   0 = passa --disable-gpu ao Chromium (default: 1)
#   HERMES_KIOSK_LOG   diretório de logs           (default: ~/.cache/hermes)

set -u

HERMES_DIR="${HERMES_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
PYTHON_BIN="${PYTHON_BIN:-$HERMES_DIR/.venv/bin/python}"
WEB_PORT="${HERMES_WEB_PORT:-8080}"
URL="http://127.0.0.1:${WEB_PORT}/"
BROWSER_CHOICE="${HERMES_BROWSER:-auto}"
LOG_DIR="${HERMES_KIOSK_LOG:-$HOME/.cache/hermes}"
mkdir -p "$LOG_DIR"

[ -x "$PYTHON_BIN" ] || PYTHON_BIN="$(command -v python3)"

log() { echo "$(date '+%F %T') [kiosk] $*" | tee -a "$LOG_DIR/kiosk.log" >&2; }

fallback_tui() {
    log "Caindo para a TUI: $*"
    stop_web
    exec "$PYTHON_BIN" "$HERMES_DIR/tui_display.py"
}

# --------------------------------------------------------------- browser
find_browser() {
    local c
    case "$BROWSER_CHOICE" in
        chromium|auto)
            for c in chromium chromium-browser google-chrome; do
                command -v "$c" >/dev/null && { echo "chromium:$(command -v "$c")"; return; }
            done
            [ "$BROWSER_CHOICE" = auto ] && command -v cog >/dev/null && { echo "cog:$(command -v cog)"; return; }
            ;;
        cog)
            command -v cog >/dev/null && { echo "cog:$(command -v cog)"; return; }
            ;;
    esac
    return 1
}

browser_cmd() {
    local kind="${1%%:*}" bin="${1#*:}"
    if [ "$kind" = cog ]; then
        BROWSER_ARGS=("$bin" -P wl "$URL")
        return
    fi
    BROWSER_ARGS=(
        "$bin"
        --kiosk "$URL"
        --ozone-platform=wayland
        --incognito                       # sem "restaurar sessão" após queda
        --no-first-run
        --noerrdialogs
        --disable-infobars
        --disable-session-crashed-bubble
        --disable-translate
        --disable-features=Translate,MediaRouter
        --disable-pinch
        --overscroll-history-navigation=0
        --password-store=basic            # sem prompt de keyring
        --check-for-update-interval=31536000
        --user-data-dir="$HOME/.cache/hermes/chromium"
    )
    if [ "${HERMES_KIOSK_GPU:-1}" = 0 ]; then
        BROWSER_ARGS+=(--disable-gpu)
    fi
}

# ------------------------------------------------------------ web display
WEB_LOOP_PID=""
start_web() {
    (
        # O loop encerra o próprio filho ao receber TERM: a porta 9999 fica
        # livre antes de a TUI (fallback) tentar abri-la.
        child=""
        trap '[ -n "$child" ] && kill "$child" 2>/dev/null && wait "$child" 2>/dev/null; exit 0' TERM
        while true; do
            "$PYTHON_BIN" "$HERMES_DIR/web_display.py" >>"$LOG_DIR/web_display.log" 2>&1 &
            child=$!
            wait "$child"
            echo "$(date '+%F %T') web_display saiu ($?); reiniciando em 2s" >>"$LOG_DIR/web_display.log"
            child=""
            sleep 2
        done
    ) &
    WEB_LOOP_PID=$!
}

stop_web() {
    [ -n "$WEB_LOOP_PID" ] || return 0
    kill "$WEB_LOOP_PID" 2>/dev/null
    wait "$WEB_LOOP_PID" 2>/dev/null
    WEB_LOOP_PID=""
}
trap 'stop_web' EXIT
trap 'stop_web; exit 0' INT TERM HUP

wait_web() {
    local i
    for i in $(seq 1 60); do
        (exec 3<>"/dev/tcp/127.0.0.1/$WEB_PORT") 2>/dev/null && return 0
        sleep 0.5
    done
    return 1
}

# ------------------------------------------------------------------ main
command -v cage >/dev/null || fallback_tui "cage não instalado (sudo apt install cage)"
BROWSER="$(find_browser)" || fallback_tui "nenhum browser encontrado (chromium ou cog)"
browser_cmd "$BROWSER"

# Sem blanking/powerdown do console enquanto o cage não sobe.
setterm --blank 0 --powerdown 0 2>/dev/null

start_web
wait_web || fallback_tui "web_display.py não respondeu em $URL (veja $LOG_DIR/web_display.log)"
log "Web display em $URL; browser: ${BROWSER#*:}"

falhas=0
while true; do
    inicio=$(date +%s)
    # -d: sem decorações; -s: permite Ctrl+Alt+F2.. para trocar de TTY (debug).
    cage -d -s -- "${BROWSER_ARGS[@]}" >>"$LOG_DIR/browser.log" 2>&1
    rc=$?
    duracao=$(( $(date +%s) - inicio ))
    log "cage/browser saiu (código $rc após ${duracao}s)"
    if [ "$duracao" -lt 30 ]; then
        falhas=$((falhas + 1))
    else
        falhas=0
    fi
    [ "$falhas" -ge 5 ] && fallback_tui "browser falhou 5 vezes seguidas (veja $LOG_DIR/browser.log)"
    sleep 3
done
