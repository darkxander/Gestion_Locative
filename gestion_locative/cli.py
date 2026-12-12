"""Entry point pour lancer Gestion Locative."""

import atexit
import os
import signal
import socket
import sys
import threading
import webbrowser
import time

from gestion_locative.app import _get_data_dir, create_app, init_db


def _find_free_port(start=5000, end=5100):
    """Trouve un port libre en commençant par 5000."""
    for port in range(start, end):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(('127.0.0.1', port))
                return port
        except OSError:
            continue
    return start


def _open_browser(port):
    """Ouvre le navigateur après un court délai."""
    time.sleep(1.5)
    webbrowser.open(f'http://127.0.0.1:{port}')


def _publier_url(url):
    """Écrit l'URL du serveur (utilisée par l'app macOS pour rouvrir le navigateur)."""
    fichier = os.path.join(_get_data_dir(), 'serveur.url')
    with open(fichier, 'w') as f:
        f.write(url)

    def _nettoyer():
        try:
            os.remove(fichier)
        except OSError:
            pass
    atexit.register(_nettoyer)


def main():
    """Lance l'application Gestion Locative."""
    port = _find_free_port()
    app = create_app()
    init_db(app)
    _publier_url(f'http://127.0.0.1:{port}')
    # Arrêt propre quand l'app macOS est quittée (SIGTERM)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    print()
    print("=" * 50)
    print("  GESTION LOCATIVE")
    print("=" * 50)
    print()
    print(f"  → http://127.0.0.1:{port}")
    print()
    print("  Ctrl+C pour arrêter")
    print("=" * 50)
    print()

    threading.Thread(target=_open_browser, args=(port,), daemon=True).start()
    app.run(host='127.0.0.1', port=port, debug=False, use_reloader=False)
