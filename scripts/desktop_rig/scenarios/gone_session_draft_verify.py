"""Live Desktop proof for #179235: recover an unsent draft after its session is deleted."""

from __future__ import annotations

import json
import time
from urllib.parse import quote
from urllib.request import Request, urlopen


EDITOR = '[data-slot="composer-rich-input"]'
VISIBLE = f"[...document.querySelectorAll({EDITOR!r})].find(e => e.getBoundingClientRect().width > 0)"
MARKER = "unsent draft 179235 recovery marker"
FRESH_REMOTE_ROUTE = "/?connection=m1-vps&profile=default"
CONNECTION_ID = "m1-vps"
PROFILE = "default"


def send_text(leg, text: str, expected_done: int) -> None:
    leg.wait_for(f"!!{VISIBLE}", 60, "composer")
    leg.eval(f"{VISIBLE}.focus()")
    leg.cdp("Input.insertText", text=text)
    leg.wait_for(
        "[...document.querySelectorAll(\"button\")].some(e => e.getAttribute(\"aria-label\") === \"Send\" && e.getBoundingClientRect().width > 0)",
        15,
        "Send button",
    )
    leg.click(text="Send")
    leg.wait_for(f"document.body.innerText.split('done').length - 1 > {expected_done}", 90, "seed reply")


def active_connection(leg) -> str | None:
    return leg.eval("(async () => (await import('/src/store/connections.ts')).$activeConnectionId.get())()")


def delete_seeded_session(leg, session_id: str) -> dict:
    state_path = leg.out_dir.parent / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    leg_state = next(row for row in state["legs"] if row["name"] == leg.name)
    machine = next(row for row in leg_state["machines"] if row["id"] == CONNECTION_ID)
    request = Request(
        f"http://127.0.0.1:{machine['port']}/api/sessions/bulk-delete",
        data=json.dumps({"ids": [session_id], "profile": PROFILE}).encode(),
        headers={
            "Content-Type": "application/json",
            "X-Hermes-Session-Token": machine["token"],
        },
        method="POST",
    )
    with urlopen(request, timeout=30) as response:
        result = json.loads(response.read())
    if result.get("deleted") != 1:
        raise RuntimeError(f"expected to delete one seeded session; backend returned {result!r}")
    return result


def run(leg) -> None:
    leg.goto("/")
    leg.switch_machine("VPS")
    leg.click(selector='button[aria-label="New chat"]')
    leg.wait_for(f"!!{VISIBLE}", 60, "new-chat composer")

    initial_done = int(leg.eval("document.body.innerText.split('done').length - 1"))
    send_text(leg, "seed a session for deleted-draft recovery", initial_done)
    leg.wait_for("location.hash.startsWith('#/') && location.hash.split('?')[0].length > 2", 30, "stored session route")
    session_id = leg.eval("decodeURIComponent(location.hash.slice(2).split('?')[0])")
    if not session_id:
        raise RuntimeError("seed chat did not receive a stored session id")

    leg.wait_for(f"!!{VISIBLE}", 30, "session composer")
    leg.eval(f"{VISIBLE}.focus()")
    leg.cdp("Input.insertText", text=MARKER)
    leg.wait_for(
        f"Object.keys(localStorage).some(k => (localStorage.getItem(k) || '').includes({MARKER!r}))",
        30,
        "persisted unsent draft",
    )
    if active_connection(leg) != CONNECTION_ID:
        raise RuntimeError("the seeded session and unsent draft are not on the VPS connection")
    leg.record("session_id", session_id)
    leg.record("before_route", leg.eval("location.hash"))
    leg.record("before_connection", active_connection(leg))
    leg.record("before_text", leg.eval(f"{VISIBLE}.innerText"))
    leg.shot("deleted-session-draft-before-recovery")

    # Leave the session first so the backend can delete it without changing the live composer.
    leg.goto(FRESH_REMOTE_ROUTE)
    leg.wait_for("location.hash.split('?')[0] === '#/'", 30, "fresh VPS chat route")
    if active_connection(leg) != CONNECTION_ID:
        raise RuntimeError("opening New chat changed away from the VPS connection")

    deleted = delete_seeded_session(leg, session_id)
    leg.record("deleted", deleted)

    leg.goto(f"/{quote(session_id, safe='')}?connection={CONNECTION_ID}&profile={PROFILE}")
    leg.wait_for("location.hash.split('?')[0] === '#/'", 120, "gone session falling back to a fresh draft")
    leg.wait_for(f"!!{VISIBLE}", 60, "fresh recovery composer")
    time.sleep(1)

    restored = bool(leg.eval(f"{VISIBLE}.innerText.includes({MARKER!r})"))
    notice = bool(leg.eval("document.querySelector('[data-slot=\"composer-restored-draft\"]')"))
    leg.record("after_connection", active_connection(leg))
    leg.record("after_route", leg.eval("location.hash"))
    leg.record("draft_restored", restored)
    leg.record("restored_notice", notice)
    leg.record("after_text", leg.eval(f"{VISIBLE}.innerText"))
    leg.shot("deleted-session-draft-after-recovery")
