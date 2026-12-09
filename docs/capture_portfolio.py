"""Capture the existing frontend with synthetic fixtures; never import the backend.

Requires an existing Chrome/Edge executable and frontend/dist from npm run build.
No third-party Python dependencies, exchange connection or production .env.
"""
from __future__ import annotations
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import tempfile
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
AT = "2026-01-01T12:00:00Z"
NOTICE = "DEMO: dados ficticios; sem conta, banco operacional ou worker conectado."
SNAPSHOT = {
    "updated_at": AT, "mode": "DEMO", "read_only": True, "system_state": "STOPPED",
    "context": {"strategy": "DEMO / SYNTHETIC DATA", "version": "preview", "symbol": "BTC/USDT", "timeframe": "1h"},
    "processes": {"worker": [], "daemon": []},
    "activity": {"worker_at": None, "daemon_at": None, "decision": None, "decision_at": None,
                 "signal": None, "signal_at": None, "errors": [], "events": []},
    "sources": {"mysql": {"status": "unavailable", "at": None}, "binance": {"status": "unavailable", "at": None}},
    "capital": {key: None for key in ("usdt_free", "committed_open", "dust_cost", "tracked_cost_capital", "realized_pnl")},
    "open_limit": 3, "open_positions": [], "dust_positions": [], "preserved_positions": [],
    "history": [], "orders": [], "operational_blocks": [], "alert_source": "Synthetic portfolio fixture",
    "last_closed_candle_available": None, "last_evaluated_position_candle": None,
    "balances": None, "binance_open_orders": None, "alerts": [NOTICE], "scope_note": NOTICE,
}
FIXTURES = {
    "/api/v1/dashboard": SNAPSHOT,
    "/api/v1/live/brl-quote": {"rate": None, "at": None, "source": "DEMO - no exchange connection", "status": "unavailable"},
    "/api/v1/live/services": {"at": AT, "note": NOTICE, "daemon_report_at": None, "services": [], "daemon_contexts": [], "errors": []},
    "/api/v1/platform/status": {"processes": {"worker": [], "daemon": []}, "starting": {},
                                "daemon_activity_at": None, "worker_command": "DISABLED IN SYNTHETIC CAPTURE"},
    "/api/v1/backtests": {
        "meta": {"page": 1, "page_size": 30, "total": 1},
        "items": [{"execution_id": "DEMO-SYNTHETIC-NO-RESULTS", "strategy": "TrendV1", "symbol": "BTC/USDT",
                   "timeframe": "1h", "status": "demo", "initial_capital": None, "final_capital": None,
                   "profit_factor": None, "sharpe": None, "expectancy": None, "drawdown": None}],
    },
}
class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass
    def do_POST(self):
        self.send_error(405, "Synthetic capture: mutations disabled")
    do_PUT = do_DELETE = do_PATCH = do_POST
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/"):
            if path not in FIXTURES:
                self.send_error(404, "No synthetic fixture")
                return
            content = json.dumps(FIXTURES[path]).encode()
            mime = "application/json"
        elif path in ("/", "/backtests"):
            # Synthetic auth state only. No credential is read or sent anywhere.
            source = (ROOT / "frontend/dist/index.html").read_text(encoding="utf-8")
            setup = "<script>localStorage.setItem('dashboard_auth_token','synthetic-preview');localStorage.setItem('dashboard_auth_role','read-only');</script>"
            content = source.replace("<head>", "<head>" + setup + "<style>.fade-in{animation:none!important}</style>").encode()
            mime = "text/html; charset=utf-8"
        else:
            return super().do_GET()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", type=Path, required=True, help="Existing Chrome/Edge executable")
    args = parser.parse_args()
    if not args.browser.is_file() or not (ROOT / "frontend/dist/index.html").is_file():
        parser.error("An existing browser and a built frontend are required")
    output = ROOT / "docs/images"
    output.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(ROOT / "frontend/dist")))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for route, name in (("/", "dashboard-synthetic.png"), ("/backtests", "backtests-synthetic.png")):
            with tempfile.TemporaryDirectory(prefix="cryptotrade-browser-") as profile:
                command = [str(args.browser), "--headless=new", "--disable-gpu", "--no-first-run",
                           "--no-default-browser-check", "--disable-background-networking", "--disable-extensions",
                           "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost",
                           "--user-data-dir=" + profile, "--window-size=1600,1100", "--hide-scrollbars",
                           "--virtual-time-budget=8000", "--screenshot=" + str(output / name),
                           f"http://127.0.0.1:{server.server_port}{route}"]
                subprocess.run(command, check=True, timeout=45, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            print(name)
    finally:
        server.shutdown()
        server.server_close()

if __name__ == "__main__":
    main()
