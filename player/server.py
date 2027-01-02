# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "soundfile"]
# ///
"""Local multi-track player.  Run:  uv run player/server.py

GET  /api/songs          list of songs and listening questions
GET  /api/song?id=       everything about one song
GET  /api/peaks?id=      waveform of one stem
GET  /api/pcm?id=&start=&frames=   a slice of audio
POST /api/verdict        {"id", "answers": {ask: answer}, "note"} -> data/_player/verdicts.json
"""
import argparse
import json
import threading
import time
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import library

STATIC = Path(__file__).parent / "static"
VERDICTS = library.CACHE / "verdicts.json"
SONGS: dict = {}
STEMS: dict = {}
LOCK = threading.Lock()


def load_verdicts():
    return json.loads(VERDICTS.read_text()) if VERDICTS.exists() else {}


def load_library():
    global SONGS, STEMS
    SONGS = library.scan()
    STEMS = {x.id: x for s in SONGS.values() for x in s.stems + ([s.mix] if s.mix else [])}


class Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep connections open: the player asks for many small slices

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(STATIC), **kw)

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, *a):
        pass

    def reply(self, body, kind="application/json", code=200):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def local(self):
        """Refuse other host names, so a website can't reach this server through DNS tricks."""
        if (self.headers.get("Host") or "").rsplit(":", 1)[0] in ("localhost", "127.0.0.1"):
            return True
        self.close_connection = True
        self.reply({"error": "open this page as http://localhost"}, code=403)
        return False

    def do_GET(self):
        if not self.local():
            return
        url = urlsplit(self.path)
        if not url.path.startswith("/api/"):
            return super().do_GET()
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            match url.path:
                case "/api/songs":
                    with LOCK:
                        load_library()  # so reloading the page picks up new tracks
                        verdicts = load_verdicts()
                    self.reply({"songs": [{"id": s.id, **s.meta} for s in SONGS.values()], "verdicts": verdicts,
                                "questions": [x for x in library.QUESTIONS if all(t in STEMS for t in x["tracks"])]})
                case "/api/song":
                    self.reply(library.describe(SONGS[q["id"]]))
                case "/api/peaks":
                    self.reply(library.peaks(STEMS[q["id"]])[0].tobytes(), "application/octet-stream")
                case "/api/pcm":
                    self.reply(library.pcm(STEMS[q["id"]], int(q["start"]), int(q["frames"])), "application/octet-stream")
                case _:
                    self.reply({"error": "unknown address"}, code=404)
        except (KeyError, ValueError) as e:
            self.reply({"error": f"bad request: {e!r}"}, code=400)
        except (OSError, RuntimeError) as e:  # soundfile raises RuntimeErrors, e.g. for a stem deleted while the server runs
            self.reply({"error": str(e)}, code=500)

    def do_POST(self):
        if not self.local():
            return
        raw = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 100_000))
        # Requiring JSON makes browsers block posts from other sites.
        if self.path != "/api/verdict" or self.headers.get("Content-Type") != "application/json":
            return self.reply({"error": "unknown address"}, code=404)
        try:
            d = json.loads(raw)
            question = next(x for x in library.QUESTIONS if x["id"] == d["id"])
            answers = {a["id"]: d["answers"][a["id"]] for a in question["asks"] if d["answers"].get(a["id"]) in a["answers"]}
            entry = {"answers": answers, "note": str(d.get("note", "")), "at": time.strftime("%Y-%m-%d %H:%M")}
        except StopIteration:
            return self.reply({"error": "unknown question"}, code=400)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            return self.reply({"error": str(e)}, code=400)
        with LOCK:
            verdicts = load_verdicts() | {d["id"]: entry}
            VERDICTS.parent.mkdir(parents=True, exist_ok=True)
            VERDICTS.write_text(json.dumps(verdicts, ensure_ascii=False, indent=1))
        self.reply(verdicts)


def main():
    ap = argparse.ArgumentParser(description="Local multi-track player")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true", help="don't open the browser")
    args = ap.parse_args()
    load_library()
    if not SONGS:
        raise SystemExit("No separated songs found under data/.")
    # Draw waveforms in the background so the first click on each song is quick.
    threading.Thread(target=lambda: [library.describe(s) for s in SONGS.values()], daemon=True).start()
    url = f"http://localhost:{args.port}"
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"{len(SONGS)} songs, {len(STEMS)} stems. Listening at {url}  (Ctrl+C to stop)", flush=True)
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
