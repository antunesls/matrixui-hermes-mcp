#!/usr/bin/env python3
"""Inicia a interface visual escolhida por HERMES_DISPLAY.

    HERMES_DISPLAY=tui  (default) → tui_display.py  (Textual, terminal/TTY)
    HERMES_DISPLAY=web            → web_display.py  (browser em modo kiosk)

Ambas falam o mesmo protocolo NDJSON na porta HERMES_TUI_PORT (9999), então
o mcp_server.py funciona igual com qualquer uma.
"""

from __future__ import annotations

import os
import sys


def main() -> None:
    modo = os.getenv("HERMES_DISPLAY", "tui").strip().lower()
    if modo == "web":
        from web_display import main as run
    elif modo == "tui":
        from tui_display import main as run
    else:
        sys.exit(f"HERMES_DISPLAY inválido: {modo!r} (use 'tui' ou 'web')")
    run()


if __name__ == "__main__":
    main()
