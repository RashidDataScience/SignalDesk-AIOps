"""SignalDesk's local HTTP app. Running the dashboard needs only Python 3.11+."""
import argparse
from contextlib import closing
from datetime import date, timedelta
import errno
from functools import partial
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
from threading import Timer
from urllib.parse import parse_qs, urlsplit
import webbrowser

from engine import FEATURES, FORMAT_VERSION, LABELS, classify

ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "artifacts" / "signaldesk.sqlite3"
SNAPSHOT_BYTES = 48259072
SNAPSHOT_SHA256 = "ed0cafa8ae5050a2518bef317f91fcde32e41fe64d4e00a0b9fc6e2518cdc083"
PAGE_SIZE = 15
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/style.css": ("style.css", "text/css; charset=utf-8"),
         "/favicon.svg": ("favicon.svg", "image/svg+xml")}


def restore_snapshot():
    """Unpack the bundled SQLite file once. Keep any locally retrained database."""
    source = DATABASE.with_suffix(".sqlite3.gz")
    if not source.is_file():
        raise FileNotFoundError(f"Missing {source.name}. Include the artifacts folder in your download.")
    temporary = None
    try:
        digest = hashlib.sha256()
        with gzip.open(source, "rb") as data, tempfile.NamedTemporaryFile(
                dir=DATABASE.parent, suffix=".tmp", delete=False) as output:
            temporary = Path(output.name)
            for chunk in iter(lambda: data.read(1024 * 1024), b""):
                if output.tell() + len(chunk) > SNAPSHOT_BYTES:
                    raise ValueError("The bundled snapshot is larger than expected.")
                digest.update(chunk)
                output.write(chunk)
        if digest.hexdigest() != SNAPSHOT_SHA256:
            raise ValueError("The bundled snapshot is incomplete or damaged. Download the project again.")
        if not DATABASE.exists():
            temporary.replace(DATABASE)
    except EOFError as error:
        raise ValueError("Incomplete snapshot. Download the entire project again.") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def connect():
    if not DATABASE.is_file():
        restore_snapshot()
    db = sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def read_assets():
    with closing(connect()) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != FORMAT_VERSION:
            raise ValueError("The model snapshot has an incompatible format.")
        return {row["name"]: json.loads(row["value"]) for row in db.execute("SELECT name, value FROM assets")}


def list_observations(db, query, overview):
    def field(name):
        return query.get(name, [""])[0]

    where, args = [], []
    for key, choices in (("incident_type", LABELS), ("server_id", overview["servers"]),
                         ("partition", ("train", "gap", "test"))):
        value = field(key)
        if value:
            if value not in choices:
                raise ValueError("Unknown observation filter.")
            where.append(f"{key} = ?")
            args.append(value)
    day = field("day")
    if day:
        if day not in overview["days"]:
            raise ValueError("Choose a date from the dataset.")
        where.append("timestamp >= ? AND timestamp < ?")
        args.extend([day, str(date.fromisoformat(day) + timedelta(days=1))])
    try:
        page = max(1, int(field("page") or 1))
    except ValueError:
        raise ValueError("Page must be a number.") from None
    clause = " WHERE " + " AND ".join(where) if where else ""
    count = db.execute("SELECT COUNT(*) FROM observations" + clause, args).fetchone()[0]
    pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    fields = "record_id,timestamp,server_id,service,incident_type,partition,cpu_usage_pct,memory_usage_pct"
    rows = db.execute("SELECT " + fields + " FROM observations" + clause
                      + " ORDER BY rowid DESC LIMIT ? OFFSET ?", [*args, PAGE_SIZE, (page - 1) * PAGE_SIZE])
    return {"rows": [dict(row) for row in rows], "count": count, "pages": pages, "page": page,
            "page_size": PAGE_SIZE}


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, assets, **kwargs):
        self.assets = assets
        super().__init__(*args, **kwargs)

    def send_bytes(self, content, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_json(self, data, status=200):
        self.send_bytes(json.dumps(data, allow_nan=False).encode("utf-8"), "application/json", status)

    def do_GET(self):
        target = urlsplit(self.path)
        path = target.path
        if path in FILES:
            name, mime = FILES[path]
            self.send_bytes((ROOT / "web" / name).read_bytes(), mime)
        elif path == "/api/project":
            self.send_json({"overview": self.assets["overview"], "evaluation": self.assets["evaluation"],
                            "features": FEATURES, "labels": LABELS, "medians": self.assets["model"]["medians"]})
        elif path == "/api/observations":
            try:
                with closing(connect()) as db:
                    result = list_observations(db, parse_qs(target.query), self.assets["overview"])
                self.send_json(result)
            except ValueError as error:
                self.send_json({"error": str(error)}, 400)
        elif re.fullmatch(r"/api/observations/OBS-[0-9]+", path):
            with closing(connect()) as db:
                row = db.execute("SELECT * FROM observations WHERE record_id = ?", (path.rsplit("/", 1)[1],)).fetchone()
            if row is None:
                self.send_json({"error": "Observation not found."}, 404)
            else:
                self.send_json(dict(row))
        else:
            self.send_json({"error": "Page not found."}, 404)

    def do_POST(self):
        if urlsplit(self.path).path != "/api/predict":
            self.send_json({"error": "Page not found."}, 404)
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json({"error": "Use JSON for telemetry inputs."}, 415)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8000:
                raise ValueError("Provide one telemetry observation.")
            values = json.loads(self.rfile.read(size))
            result = classify(self.assets["model"], values)
            self.send_json(result)
        except (ValueError, OverflowError, RecursionError) as error:
            self.send_json({"error": str(error)}, 400)

    def log_message(self, fmt, *args):
        # Keep the launcher readable during the demo. Show HTTP errors.
        if len(args) >= 2 and str(args[1]).startswith(("4", "5")):
            super().log_message(fmt, *args)


def main():
    parser = argparse.ArgumentParser(description="Open the SignalDesk dashboard on this computer.")
    parser.add_argument("--no-browser", action="store_true", help="Print the address without opening a browser.")
    parser.add_argument("--port", type=int, help="Use a specific port. Zero asks the OS for a free port.")
    options = parser.parse_args()
    if options.port is not None and not 0 <= options.port <= 65535:
        parser.error("Port must be between 0 and 65535.")
    try:
        assets = read_assets()
    except (sqlite3.Error, ValueError, OSError) as error:
        raise SystemExit(f"Could not open the bundled snapshot. Extract the entire SignalDesk folder.\n{error}")
    handler = partial(Handler, assets=assets)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", 8765 if options.port is None else options.port), handler)
    except OSError as error:
        if options.port is None and error.errno in (errno.EADDRINUSE, 10048):
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        else:
            raise SystemExit(str(error)) from error
    with server:
        address = f"http://127.0.0.1:{server.server_port}/"
        print(f"SignalDesk is running at {address}\nKeep this terminal open. Press Ctrl+C to stop.", flush=True)
        if not options.no_browser:
            opener = Timer(0.35, webbrowser.open, args=(address,))
            opener.daemon = True
            opener.start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nSignalDesk stopped.")


if __name__ == "__main__":
    if sys.version_info < (3, 11):
        raise SystemExit("Please start SignalDesk with Python 3.11 or newer.")
    main()
