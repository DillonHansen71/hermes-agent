from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))


def serve(port):
    from tests.fakes.providers.openai_responses import Message, Turn, turn_events

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def do_GET(self):
            if not self.path.rstrip("/").endswith("/models"):
                self.send_error(404)
                return
            payload = json.dumps({"object": "list", "data": [{"id": "fake-responses-model", "object": "model"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0") or 0))
            if not self.path.rstrip("/").endswith("/responses"):
                self.send_error(404)
                return
            events = turn_events(Turn([Message("done")], input_tokens=5000, output_tokens=8, cached_tokens=4480))
            events[-1]["response"]["prompt_cache_retention"] = "24h"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            for event in events:
                self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())
            self.wfile.flush()
            self.close_connection = True

    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


def verify(code, base):
    from scripts.desktop_rig import rig, seed, trees
    from scripts.desktop_rig.cdp import Leg
    from scripts.desktop_rig.scenarios.prompt_cache_miss import DONE_COUNT, PILL, VISIBLE, _send

    def seed_home(dirs, port):
        (dirs["hermes_home"] / "config.yaml").write_text(f"""model:
  provider: resp-relay
  default: fake-responses-model
  context_length: 128000
providers:
  resp-relay:
    name: resp-relay
    base_url: http://127.0.0.1:{port}/v1
    api_key: sk-fake-relay
    transport: codex_responses
    default_model: fake-responses-model
agent:
  api_max_retries: 1
auxiliary:
  title_generation:
    enabled: false
nous:
  guest: false
telemetry:
  shared_metrics:
    enabled: false
    send: false
    offer_version: 2
""", encoding="utf-8")

    def start_provider(run):
        port = run.state["provider_port"]
        record = run.spawn("provider", [sys.executable, str(Path(__file__).resolve()), "serve", str(port)],
                           env=trees.clean_env(), cwd=run.dir)
        rig._wait_listening(port, record, 20)

    seed.seed_home = seed_home
    rig._start_provider = start_provider
    target = base if code == "main" else str(Path.cwd())
    artifacts = Path("verification").resolve()
    artifacts.mkdir(exist_ok=True)
    run = rig.up([rig.Named("desktop", target)], [rig.Named("VPS", "HEAD")], sys.executable)
    print(json.dumps(rig.summary(run), indent=2), flush=True)
    try:
        leg = Leg("desktop", run.state["legs"][0]["page_ws"], artifacts, rig.WINDOW)
        try:
            leg.wait_for("!!document.documentElement", 60, "renderer document")
            leg.assert_redesign_shell(timeout=120)
            leg.goto("/")
            leg.dismiss_first_run()
            leg.switch_machine("VPS")
            leg.click(selector='button[aria-label="New chat"]')
            leg.wait_for(f"!!{VISIBLE}", 60, "composer")
            _send(leg, "Report the current cache policy", int(leg.eval(DONE_COUNT)) + 1)
            tooltip = None
            if code == "fix":
                leg.wait_for(f"!!{PILL}", 30, "cache status pill")
            if leg.eval(f"!!{PILL}"):
                point = leg.eval(f"""(() => {{ const r = ({PILL}).getBoundingClientRect();
                    return [r.x + r.width / 2, r.y + r.height / 2] }})()""")
                leg.cdp("Input.dispatchMouseEvent", type="mouseMoved", x=point[0], y=point[1])
                time.sleep(1)
                tooltip = leg.eval("document.querySelector('[role=tooltip]')?.innerText || null")
            leg.shot("cache-status")
            observed = tooltip or ""
            (artifacts / "result.json").write_text(json.dumps({"tooltip": tooltip, "shots": leg.shots}, indent=2) + "\n")
            if code == "fix":
                assert "24h retention reported" in observed and "expiry unknown" in observed
                assert "4480" in observed.replace(",", ""), observed
            else:
                assert "24h retention reported" not in observed, observed
        except Exception:
            leg.shot("renderer-diagnostic")
            raise
        finally:
            leg.close()
    finally:
        print(json.dumps(rig.down(run)), flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        serve(int(sys.argv[2]))
    else:
        verify(os.environ["VERIFY_CODE"], os.environ["VERIFY_BASE"])
