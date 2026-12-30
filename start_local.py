"""Launch SWYNEX Task 03 Recruiter Dashboard locally with health checks."""

from __future__ import annotations

import argparse
import json
import sys
import threading
import webbrowser
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.api_server import make_server  # noqa: E402


def verify(base_url: str) -> None:
    client = build_opener(ProxyHandler({}))
    for path in (
        "",
        "health",
        "api/tab-counts",
        "api/applications",
        "api/summary",
        "input/practice-data.csv",
    ):
        with client.open(base_url + path, timeout=5) as resp:
            if resp.status != 200 or not resp.read().strip():
                raise RuntimeError(f"Health check failed for /{path}: HTTP {resp.status}")
    with client.open(base_url + "health", timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if data.get("status") != "ok":
            raise RuntimeError(f"Unexpected health payload: {data}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run SWYNEX Recruiter Dashboard locally.")
    parser.add_argument("--check", action="store_true", help="Verify endpoints and exit")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser")
    parser.add_argument("--port", type=int, default=8082, help="Port to bind (0 for auto)")
    args = parser.parse_args()

    server = make_server("127.0.0.1", args.port)
    url = f"http://127.0.0.1:{server.server_port}/"
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        verify(url)
        print(f"All 6 dashboard checks passed. {url}", flush=True)
        if args.check:
            return 0
        print("Keep this terminal open. Press Ctrl+C to stop.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        while worker.is_alive():
            worker.join(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
