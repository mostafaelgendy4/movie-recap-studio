#!/usr/bin/env python3
"""AutoRecap Studio launcher.

    python run.py                      # opens http://127.0.0.1:7860
    python run.py --port 8000 --no-browser
"""
import argparse
import os
import sys
import threading
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from autorecap.webapp import create_app  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7860)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--home", default=os.path.join(os.getcwd(), "autorecap_data"))
    ap.add_argument("--demo-film")
    ap.add_argument("--demo-narration")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    demo = {"film": a.demo_film, "narration": a.demo_narration}
    app = create_app(root=a.home, demo=demo)
    url = "http://%s:%d" % (a.host, a.port)
    print("AutoRecap Studio -> %s" % url)
    if not a.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host=a.host, port=a.port, threaded=True, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
