"""python -m invoicepipe serve [--port 8230]   the app and the demo ledger, on this computer only"""

from __future__ import annotations

import argparse
import threading

import uvicorn
from dotenv import load_dotenv

from invoicepipe.config import ROOT, Settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m invoicepipe", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="start the app and the demo ledger")
    serve.add_argument("--port", type=int, default=8230)
    serve.add_argument("--ledger-port", type=int, default=8231)
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")

    from invoicepipe.api import WEB, create_app
    from invoicepipe.ledger_app import create_app as create_ledger

    ledger = uvicorn.Server(uvicorn.Config(create_ledger(), host="127.0.0.1", port=args.ledger_port, log_level="warning"))
    threading.Thread(target=ledger.run, daemon=True).start()
    app = create_app(Settings(ledger_url=f"http://127.0.0.1:{args.ledger_port}"))
    if not WEB.is_dir():
        print("The web page is not built yet. Run: npm --prefix web ci && npm --prefix web run build")
    print(f"Values are found by: {app.state.service.extractor.name}")
    print(f"Invoice pipeline: http://127.0.0.1:{args.port}   Demo ledger: http://127.0.0.1:{args.ledger_port}")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
