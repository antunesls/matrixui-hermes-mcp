#!/bin/bash
#
# Hermes Terminal Dashboard — Script de instalação automatizada
#
# Uso:
#   sudo bash install.sh                    # detecta usuário via $SUDO_USER
#   sudo bash install.sh orangepi           # especifica usuário explicitamente
#   HERMES_USER=root bash install.sh        # via variável de ambiente
#   sudo HERMES_DISPLAY=web bash install.sh # modo web: browser em kiosk (cage)
#
# O script:
#   1. Valida que está rodando como root.
#   2. Detecta o usuário alvo (default: orangepi ou $SUDO_USER).
#   3. Cria/atualiza override do getty@tty1 com autologin + Restart.
#   4. Instala e habilita hermes-tui.service.
#   5. Configura ~/.bash_profile para iniciar no TTY1 a TUI (default) ou,
#      com HERMES_DISPLAY=web, o kiosk.sh (cage + browser + web_display.py).
#   6. Imprime resumo e comandos de verificação.

set -euo pipefail

# =========================================================================
# Configuração
# =========================================================================
HERMES_USER="${1:-${HERMES_USER:-${SUDO_USER:-orangepi}}}"
HERMES_DIR="${HERMES_DIR:-/home/$HERMES_USER/matrixui}"
PYTHON_BIN="${PYTHON_BIN:-$HERMES_DIR/.venv/bin/python}"
TUI_HOST="${TUI_HOST:-127.0.0.1}"
TUI_PORT="${TUI_PORT:-9999}"
HERMES_DISPLAY="${HERMES_DISPLAY:-tui}"   # tui | web

# Cores para output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# =========================================================================
# Funções
# =========================================================================
log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[OK]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERRO]${NC} $1"
    exit 1
}

# =========================================================================
# Validações
# =========================================================================
if [[ $EUID -ne 0 ]]; then
    log_error "Este script deve ser executado como root (use 'sudo bash install.sh')"
fi

if [[ ! -d "$HERMES_DIR" ]]; then
    log_error "Diretório $HERMES_DIR não existe. Clone o repositório primeiro."
fi

if [[ ! -f "$HERMES_DIR/tui_display.py" ]]; then
    log_error "tui_display.py não encontrado em $HERMES_DIR"
fi

if [[ ! -f "$HERMES_DIR/hermes-tui.service" ]]; then
    log_error "hermes-tui.service não encontrado em $HERMES_DIR"
fi

if [[ "$HERMES_DISPLAY" != "tui" && "$HERMES_DISPLAY" != "web" ]]; then
    log_error "HERMES_DISPLAY inválido: '$HERMES_DISPLAY' (use 'tui' ou 'web')"
fi

if [[ "$HERMES_DISPLAY" == "web" ]]; then
    for f in kiosk.sh web_display.py static/index.html; do
        [[ -f "$HERMES_DIR/$f" ]] || log_error "$f não encontrado em $HERMES_DIR"
    done
fi

# =========================================================================
# Verificar que o usuário alvo existe
# =========================================================================
if ! id "$HERMES_USER" &>/dev/null; then
    log_error "Usuário '$HERMES_USER' não existe no sistema"
fi

HERMES_HOME=$(eval echo "~$HERMES_USER")
log_info "Usuário alvo: $HERMES_USER (home: $HERMES_HOME)"
log_info "Diretório do projeto: $HERMES_DIR"
log_info "Python: $PYTHON_BIN"
log_info "TCP: $TUI_HOST:$TUI_PORT"
log_info "Interface: $HERMES_DISPLAY"
echo

# =========================================================================
# 0. Modo web: cage + browser + dependências Python
# =========================================================================
if [[ "$HERMES_DISPLAY" == "web" ]]; then
    log_info "Instalando dependências do modo web (cage + browser)..."
    apt-get update -qq || log_warn "apt-get update falhou; tentando instalar mesmo assim"

    # Backend gráfico: cage (Wayland) quando o apt tem; senão X11 (xinit + Xorg
    # sem window manager) — caso do Ubuntu 22.04, que não empacota o cage.
    if command -v cage &>/dev/null || apt-get install -y cage; then
        KIOSK_BACKEND=cage
    elif apt-get install -y xinit xserver-xorg-core xserver-xorg-video-fbdev x11-xserver-utils; then
        KIOSK_BACKEND=x11
    else
        log_error "Não foi possível instalar cage nem xinit/Xorg"
    fi
    log_success "Backend do kiosk: $KIOSK_BACKEND"

    if command -v chromium &>/dev/null || command -v chromium-browser &>/dev/null || command -v cog &>/dev/null; then
        log_success "Browser já instalado"
    elif apt-get install -y chromium; then
        # Debian/Armbian: pacote .deb nativo.
        log_success "Chromium instalado"
    elif [[ "$KIOSK_BACKEND" == "x11" ]] && apt-get install -y chromium-browser; then
        # Ubuntu: o pacote do apt instala o Chromium snap (o kiosk.sh já ajusta
        # o perfil para a pasta permitida pelo snap).
        log_success "Chromium (snap) instalado"
    elif [[ "$KIOSK_BACKEND" == "cage" ]] && apt-get install -y cog; then
        log_success "cog (WPE WebKit) instalado"
    else
        log_error "Não foi possível instalar um browser (chromium ou cog)"
    fi

    # Acesso a vídeo/GPU/entrada (o logind normalmente já concede ao seat ativo).
    usermod -aG video,render,input "$HERMES_USER" 2>/dev/null || true
    chmod +x "$HERMES_DIR/kiosk.sh"

    if ! sudo -u "$HERMES_USER" "$PYTHON_BIN" -c "import aiohttp" &>/dev/null; then
        log_warn "aiohttp não encontrado em $PYTHON_BIN. Rode como $HERMES_USER:"
        log_warn "  $PYTHON_BIN -m pip install -r $HERMES_DIR/requirements.txt"
    fi
    echo
fi

# =========================================================================
# 1. Criar/atualizar override do getty@tty1
# =========================================================================
log_info "Configurando getty@tty1 com autologin e Restart..."

GETTY_OVERRIDE_DIR="/etc/systemd/system/getty@tty1.service.d"
GETTY_OVERRIDE_FILE="$GETTY_OVERRIDE_DIR/override.conf"

mkdir -p "$GETTY_OVERRIDE_DIR"

cat > "$GETTY_OVERRIDE_FILE" << EOF
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin ${HERMES_USER} --noclear %I \$TERM
Restart=always
RestartSec=3
EOF

log_success "Override do getty@tty1 criado/atualizado"

# =========================================================================
# 2. Habilitar getty@tty1
# =========================================================================
log_info "Habilitando getty@tty1 com systemctl..."
systemctl daemon-reload
systemctl enable --now getty@tty1

log_success "getty@tty1 habilitado e iniciado"

# =========================================================================
# 3. Configurar ~/.bash_profile
# =========================================================================
log_info "Configurando ~/.bash_profile do usuário $HERMES_USER..."

BASH_PROFILE="$HERMES_HOME/.bash_profile"
GUARD_START="# === HERMES TUI LAUNCHER (installer-managed) ==="
GUARD_END="# === END HERMES TUI LAUNCHER ==="

# Se o arquivo não existe, cria
if [[ ! -f "$BASH_PROFILE" ]]; then
    touch "$BASH_PROFILE"
    chown "$HERMES_USER:$HERMES_USER" "$BASH_PROFILE"
fi

# Se o bloco já existe, remove-o (para evitar duplicatas)
if grep -q "$GUARD_START" "$BASH_PROFILE"; then
    log_warn ".bash_profile já contém bloco hermes-tui; removendo versão antiga..."
    sed -i "/$GUARD_START/,/$GUARD_END/d" "$BASH_PROFILE"
fi

# Adicionar novo bloco
if [[ "$HERMES_DISPLAY" == "web" ]]; then
    # 0.0.0.0: o gerenciamento (/admin, com senha) fica acessível na rede local.
    # Use HERMES_WEB_HOST=127.0.0.1 na instalação para manter tudo só no aparelho.
    LAUNCH_CMD="exec env HERMES_DIR=$HERMES_DIR PYTHON_BIN=$PYTHON_BIN HERMES_WEB_HOST=${HERMES_WEB_HOST:-0.0.0.0} $HERMES_DIR/kiosk.sh"
else
    LAUNCH_CMD="exec $PYTHON_BIN $HERMES_DIR/tui_display.py"
fi

cat >> "$BASH_PROFILE" << EOF

$GUARD_START
if [ "\$(tty)" = "/dev/tty1" ]; then
    $LAUNCH_CMD
fi
$GUARD_END
EOF

chown "$HERMES_USER:$HERMES_USER" "$BASH_PROFILE"
log_success "Bloco TTY1 launcher adicionado a $BASH_PROFILE"

# =========================================================================
# 5. Resumo e próximos passos
# =========================================================================
echo
echo -e "${GREEN}╔════════════════════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║  Hermes Terminal Dashboard — Instalação concluída com sucesso!  ║${NC}"
echo -e "${GREEN}╚════════════════════════════════════════════════════════════════╝${NC}"
echo

echo "Resumo do que foi feito:"
echo "  ✓ getty@tty1 configurado com autologin (usuário: $HERMES_USER)"
echo "  ✓ getty@tty1 com Restart=always e RestartSec=3"
echo "  ✓ getty@tty1 habilitado e iniciado"
echo "  ✓ ~/.bash_profile configurado para iniciar no TTY1: $HERMES_DISPLAY"
if [[ "$HERMES_DISPLAY" == "web" ]]; then
    echo "  ✓ kiosk ($KIOSK_BACKEND) + browser instalados; kiosk.sh volta para a TUI se o browser falhar"
fi
echo

echo "Comandos de verificação:"
echo -e "  ${BLUE}systemctl is-active getty@tty1${NC}"
echo -e "  ${BLUE}systemctl status getty@tty1${NC}"
echo -e "  ${BLUE}cat ~/.bash_profile | grep -A 3 'HERMES TUI LAUNCHER'${NC}"
echo

echo "Próximos passos:"
echo -e "  1. ${YELLOW}Reinicie a Orange Pi${NC} para confirmar que tudo sobe sozinho:"
echo -e "     ${BLUE}sudo reboot${NC}"
echo
echo -e "  2. Após reboot, a interface ($HERMES_DISPLAY) deve aparecer automaticamente no monitor."
if [[ "$HERMES_DISPLAY" == "web" ]]; then
    echo -e "     Logs do modo web: ${BLUE}~/.cache/hermes/{kiosk,web_display,browser}.log${NC}"
    echo -e "     Sem GPU estável? Adicione ${BLUE}export HERMES_KIOSK_GPU=0${NC} antes do bloco no .bash_profile."
fi
echo
echo -e "  3. Para diagnosticar problemas:"
echo -e "     ${BLUE}journalctl -u getty@tty1 -n 30 --no-pager${NC}"
echo -e "     ${BLUE}cat ~/.bash_profile | grep -A 3 'HERMES TUI LAUNCHER'${NC}"
echo
echo -e "  4. Para parar/reiniciar o getty@tty1:"
echo -e "     ${BLUE}sudo systemctl stop getty@tty1${NC}"
echo -e "     ${BLUE}sudo systemctl restart getty@tty1${NC}"
echo

log_success "Instalação concluída!"
