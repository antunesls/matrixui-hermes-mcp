#!/bin/bash
#
# Hermes Web Display — modo kiosk no monitor físico (TTY1).
#
# Chamado pelo ~/.bash_profile (via install.sh com HERMES_DISPLAY=web) quando o
# autologin do getty@tty1 abre a sessão. Rodar dentro dessa sessão é o que dá ao
# compositor (cage ou Xorg) acesso ao DRM/seat via logind, sem root.
#
# O que faz:
#   1. Sobe web_display.py em segundo plano (reinicia se cair).
#   2. Espera a página responder.
#   3. Abre o browser em tela cheia e o reinicia se cair, usando:
#        - cage  (Wayland, compositor kiosk mínimo) — Debian 12+, Ubuntu 23.04+;
#        - x11   (xinit + Xorg sem window manager)  — ex.: Ubuntu 22.04, onde
#          não há cage no apt.
#   4. Se o browser falhar 5 vezes seguidas rapidamente, cai para a TUI —
#      o monitor nunca fica preto.
#
# Variáveis (todas opcionais):
#   HERMES_DIR           diretório do projeto       (default: pasta deste script)
#   PYTHON_BIN           python do venv              (default: $HERMES_DIR/.venv/bin/python)
#   HERMES_WEB_PORT      porta HTTP                  (default: 8080)
#   HERMES_KIOSK_BACKEND cage | x11 | auto           (default: auto — cage se houver, senão x11)
#   HERMES_BROWSER       chromium | cog | auto       (default: auto — chromium se houver)
#   HERMES_KIOSK_GPU     0 = passa --disable-gpu ao Chromium (default: 1)
#   HERMES_KIOSK_LOG     diretório de logs           (default: ~/.cache/hermes)

set -u

HERMES_DIR="${HERMES_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
PYTHON_BIN="${PYTHON_BIN:-$HERMES_DIR/.venv/bin/python}"
WEB_PORT="${HERMES_WEB_PORT:-8080}"
URL="http://127.0.0.1:${WEB_PORT}/"
BACKEND_CHOICE="${HERMES_KIOSK_BACKEND:-auto}"
BROWSER_CHOICE="${HERMES_BROWSER:-auto}"
LOG_DIR="${HERMES_KIOSK_LOG:-$HOME/.cache/hermes}"
mkdir -p "$LOG_DIR"

[ -x "$PYTHON_BIN" ] || PYTHON_BIN="$(command -v python3)"

# Só em arquivo: escrever no console (tty1) pode bloquear se o driver de vídeo
# estiver segurando o console (ver nota sobre sunxi na sessão X abaixo).
log() { echo "$(date '+%F %T') [kiosk] $*" >>"$LOG_DIR/kiosk.log"; }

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

# Chromium empacotado como snap não pode escrever em pastas ocultas do $HOME
# (~/.cache etc.); o perfil precisa ficar em ~/snap/chromium/common.
is_snap() {
    case "$(readlink -f "$1")" in /snap/*|*/snap) return 0 ;; esac
    grep -qs "/snap/bin/chromium" "$1"   # wrapper /usr/bin/chromium-browser do Ubuntu
}

# Monta BROWSER_ARGS para o backend ($2: cage | x11).
browser_cmd() {
    local kind="${1%%:*}" bin="${1#*:}" backend="$2" profile
    if [ "$kind" = cog ]; then
        BROWSER_ARGS=("$bin" -P wl "$URL")
        return
    fi
    if is_snap "$bin"; then
        profile="$HOME/snap/chromium/common/hermes-kiosk"
        # Kernels de fabricante (ex.: Orange Pi 5.15) vêm sem AppArmor; aí o
        # snap-confine reexecutado de dentro do snap do snapd falha por falta de
        # capabilities. O snap-confine da distro funciona — força o uso dele.
        if [ "$(cat /sys/module/apparmor/parameters/enabled 2>/dev/null)" != Y ]; then
            export SNAP_REEXEC=0
        fi
    else
        profile="$HOME/.cache/hermes/chromium"
    fi
    BROWSER_ARGS=(
        "$bin"
        --kiosk "$URL"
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
        --user-data-dir="$profile"
    )
    if [ "$backend" = cage ]; then
        BROWSER_ARGS+=(--ozone-platform=wayland)
    else
        BROWSER_ARGS+=(--ozone-platform=x11 --window-position=0,0 --start-fullscreen)
    fi
    if [ "${HERMES_KIOSK_GPU:-1}" = 0 ]; then
        BROWSER_ARGS+=(--disable-gpu)
    fi
}

# ---------------------------------------------------- sessão X (xinit)
# `xinit kiosk.sh --x11-session` reentra aqui já dentro do X: desliga o
# protetor de tela/DPMS e mantém o browser aberto.
#
# O browser é reiniciado AQUI DENTRO, sem nunca deixar o Xorg sair: no kernel
# do fabricante do Orange Pi 4 Pro (sunxi, 5.15) o Xorg trava em estado D
# (sunxi_fbdev_plane_update) ao devolver a tela ao console, e só um reboot
# recupera o tty1. Por isso não há fallback para a TUI depois que o X subiu.
if [ "${1:-}" = "--x11-session" ]; then
    xset s off -dpms s noblank 2>/dev/null
    BROWSER="$(find_browser)" || exit 1
    browser_cmd "$BROWSER" x11
    # Sem window manager o --start-fullscreen não redimensiona a janela: passa o
    # tamanho da tela explicitamente. Escala fixa em 1 — monitores costumam
    # reportar tamanho físico errado via EDID (ex.: "16mm x 9mm") e o Chromium
    # erraria o DPI; a página já escala as fontes pela largura.
    size="$(xrandr 2>/dev/null | awk '/\*/{print $1; exit}')"
    if [ -n "$size" ]; then
        BROWSER_ARGS+=(--window-size="${size/x/,}" --force-device-scale-factor=1)
    fi
    falhas=0
    while true; do
        inicio=$(date +%s)
        "${BROWSER_ARGS[@]}"
        rc=$?
        duracao=$(( $(date +%s) - inicio ))
        log "browser saiu (código $rc após ${duracao}s); reabrindo"
        if [ "$duracao" -lt 30 ]; then falhas=$((falhas + 1)); else falhas=0; fi
        # Falhas seguidas: espera mais, mas não encerra o X.
        if [ "$falhas" -ge 5 ]; then sleep 30; else sleep 3; fi
    done
fi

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

fallback_tui() {
    log "Caindo para a TUI: $*"
    stop_web
    exec "$PYTHON_BIN" "$HERMES_DIR/tui_display.py"
}

wait_web() {
    local i
    for i in $(seq 1 60); do
        (exec 3<>"/dev/tcp/127.0.0.1/$WEB_PORT") 2>/dev/null && return 0
        sleep 0.5
    done
    return 1
}

pick_backend() {
    case "$BACKEND_CHOICE" in
        cage) command -v cage >/dev/null && { echo cage; return; } ;;
        x11)  command -v xinit >/dev/null && command -v Xorg >/dev/null && { echo x11; return; } ;;
        auto)
            command -v cage >/dev/null && { echo cage; return; }
            command -v xinit >/dev/null && command -v Xorg >/dev/null && { echo x11; return; }
            ;;
    esac
    return 1
}

run_browser() {
    if [ "$BACKEND" = cage ]; then
        # -d: sem decorações; -s: permite Ctrl+Alt+F2.. para trocar de TTY (debug).
        cage -d -s -- "${BROWSER_ARGS[@]}"
    else
        # Xorg sem root (logind) no VT atual; -nocursor esconde o ponteiro.
        local vt
        vt="vt$(fgconsole 2>/dev/null || tty | grep -o '[0-9]*$')"
        xinit "$HERMES_DIR/kiosk.sh" --x11-session -- :0 "$vt" -keeptty -nolisten tcp -nocursor
    fi
}

# ------------------------------------------------------------------ main
BACKEND="$(pick_backend)" || fallback_tui "nenhum backend gráfico (instale cage, ou xinit + Xorg)"
BROWSER="$(find_browser)" || fallback_tui "nenhum browser encontrado (chromium ou cog)"
[ "$BACKEND" = x11 ] && [ "${BROWSER%%:*}" = cog ] && fallback_tui "cog requer Wayland (cage)"
browser_cmd "$BROWSER" "$BACKEND"

# Sem blanking/powerdown do console enquanto o compositor não sobe.
setterm --blank 0 --powerdown 0 2>/dev/null

start_web
wait_web || fallback_tui "web_display.py não respondeu em $URL (veja $LOG_DIR/web_display.log)"
log "Web display em $URL; backend: $BACKEND; browser: ${BROWSER#*:}"

falhas=0
while true; do
    inicio=$(date +%s)
    run_browser >>"$LOG_DIR/browser.log" 2>&1
    rc=$?
    duracao=$(( $(date +%s) - inicio ))
    log "browser saiu (código $rc após ${duracao}s)"
    if [ "$duracao" -lt 30 ]; then
        falhas=$((falhas + 1))
    else
        falhas=0
    fi
    [ "$falhas" -ge 5 ] && fallback_tui "browser falhou 5 vezes seguidas (veja $LOG_DIR/browser.log)"
    sleep 3
done
