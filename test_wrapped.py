#!/usr/bin/env python3
"""
Smoke tests for t3wrapped (an unofficial community skill for T3 Code):
1. Casual single-provider user (0 PRs, 0 mobile, 0 token cache, fresh V2-only DB)
2. Synthetic demo fixture build
3. Liner-note guardrail checks (XSS escaping, invented-number rejection, hype blocking, private flagging)
4. The Connect / Fleet chapter: T3 Connect when several devices reached one host, Fleet once machines
   are linked, neither for a single-device account. Also proves the extractor never needs secret columns.
5. The audited metrics reach the page for all three example profiles.
6. The card: one colourway per archetype at WCAG AA, no colour picker, and the deal-in animation on a wrapper
   so it cannot block the flip. The cover waits for a tap.
7. Day one: release dates, the positive origin framing per join date, one badge per release still ahead.
8. Agent notes: safe variants, the card read and the closer, with private names kept out of the safe view.
9. The arc: one scene order, chapters for the card's traits, nothing repeated in the B-sides.
10. The t3wrapped brand, a cover with no numbers, and one flat hero mark per archetype shared by the SVG and the PNG.
11. The 24-hour chart, chapter graphics, type tracking floors and row entrances.
12. Your prompts (aggregate counts from a fixed cue list), Models by month, the Rhythm chronotype chip, and a Hands
    chapter that never puts sessions and screenshots on one scale.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

from build_wrapped_html import MILESTONES, TEMPLATE, _archetype, _origin_story, adapt, build_html, sanitize_notes
from extract_wrapped import canonical_provider, extract_wrapped, load_model_manifest, pretty_model


def test_casual_v2_only_user() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ud = Path(tmp)
        db = sqlite3.connect(ud / "statev2.sqlite")
        db.executescript(
            """
            CREATE TABLE projection_projects (
                project_id TEXT PRIMARY KEY, title TEXT, workspace_root TEXT, created_at TEXT, deleted_at TEXT
            );
            CREATE TABLE orchestration_v2_projection_threads (
                thread_id TEXT PRIMARY KEY, project_id TEXT, title TEXT, default_provider TEXT,
                provider_instance_id TEXT, created_at TEXT, payload_json TEXT, deleted_at TEXT
            );
            CREATE TABLE orchestration_v2_projection_runs (
                run_id TEXT PRIMARY KEY, thread_id TEXT, provider TEXT, provider_instance_id TEXT,
                status TEXT, requested_at TEXT, completed_at TEXT, payload_json TEXT
            );
            INSERT INTO projection_projects VALUES ('p1', 'my-app', '/tmp/my-app', '2026-11-01T10:00:00Z', NULL);
            INSERT INTO orchestration_v2_projection_threads VALUES (
                't1', 'p1', 'Build <script>alert(1)</script> navbar', 'claudeAgent', 'claudeAgent',
                '2026-11-01T10:05:00Z', '{"createdBy":"user","creationSource":"web"}', NULL
            );
            INSERT INTO orchestration_v2_projection_runs VALUES (
                'r1', 't1', 'claudeAgent', 'claudeAgent', 'completed',
                '2026-11-01T10:05:00Z', '2026-11-01T10:12:00Z',
                '{"modelSelection":{"model":"claude-sonnet-5-5","options":[{"id":"effort","value":"high"}]}}'
            );
            """
        )
        db.commit()
        db.close()

        data = extract_wrapped(ud, year=2026)
        assert data["threads"]["total"] == 1
        assert data["tokens"]["available"] is False
        # Adaptive pruning drops empty relay/tokens/shipping/pocket/multiplier/heatmap
        assert "relay" not in data["selectedSlides"]
        assert "tokens" not in data["selectedSlides"]
        assert "time" in data["selectedSlides"] and "origin" in data["selectedSlides"] and "persona" in data["selectedSlides"]
        assert data["origin"]["cohort"] == "V2 Native"
        # New fields exist with honest zero values, and neither remote chapter unlocks
        assert data["controlPlane"]["connect"]["active"] is False and data["controlPlane"]["fleet"] is None
        assert "connect" not in data["selectedSlides"] and "fleet" not in data["selectedSlides"]
        assert data["threads"]["delegationLevels"] == 0 and data["quirks"]["limitWalls"]["count"] == 0
        assert data["timeDilation"]["medianRunSeconds"] == 420
        assert data["fingerprint"]["name"] == data["persona"]["name"]
        view = adapt(data)
        assert view["connect"] is None and view["fleet"] is None and view["minutes"] >= 1

        html_out = build_html(data)
        assert "<script>alert(1)</script>" not in html_out
        assert "t3wrapped 2026" in html_out and "T3 Code Wrapped" not in html_out
        print("PASS: test_casual_v2_only_user -> slides:", data["selectedSlides"])


def test_demo_and_guardrails() -> None:
    demo = json.loads(Path("examples/demo_data.json").read_text(encoding="utf-8"))
    bad_notes = {
        "eraTitle": "Amazing Journey!",  # banned hype + !
        "redactedEraTitle": "The 14-Agent Relay Era",  # valid (14 exists in demo)
        "closer": "You merged 999999 PRs with zero bugs",  # invented number -> rejected
        "slides": {
            "time": {"note": "642.5 agent hours across 112 active days."},  # valid
            "relay": {"note": "Incredible work 🚀"},  # emoji + banned -> rejected
            "shipping": {"note": "64 PRs landed in canvas-engine."},  # valid + auto-flagged private
        },
    }
    clean = sanitize_notes(bad_notes, demo)
    assert clean["eraTitle"] is None, f"Expected banned eraTitle rejected, got {clean['eraTitle']}"
    assert clean["redactedEraTitle"] == "The 14-Agent Relay Era"
    assert clean["closer"] is None, f"Expected invented-number closer rejected, got {clean['closer']}"
    assert "time" in clean["slides"]
    assert "relay" not in clean["slides"]
    assert clean["slides"]["shipping"]["quotesPrivate"] is True

    html_out = build_html(demo, notes=bad_notes)
    assert len(html_out) > 20000
    print("PASS: test_demo_and_guardrails -> validated notes:", list(clean["slides"].keys()))


def test_connect_and_fleet_modes() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ud = Path(tmp)
        db = sqlite3.connect(ud / "statev2.sqlite")
        db.executescript(
            """
            CREATE TABLE projection_projects (
                project_id TEXT PRIMARY KEY, title TEXT, workspace_root TEXT, created_at TEXT, deleted_at TEXT
            );
            CREATE TABLE orchestration_v2_projection_threads (
                thread_id TEXT PRIMARY KEY, project_id TEXT, title TEXT, default_provider TEXT,
                provider_instance_id TEXT, created_at TEXT, payload_json TEXT, deleted_at TEXT
            );
            CREATE TABLE orchestration_v2_projection_runs (
                run_id TEXT PRIMARY KEY, thread_id TEXT, provider TEXT, provider_instance_id TEXT,
                status TEXT, requested_at TEXT, completed_at TEXT, payload_json TEXT
            );
            CREATE TABLE auth_sessions (
                session_id TEXT PRIMARY KEY, client_device_type TEXT, client_os TEXT, issued_at TEXT,
                client_ip TEXT, client_user_agent TEXT
            );
            CREATE TABLE auth_connect_devices (device_id TEXT PRIMARY KEY, client_json TEXT, approved_at TEXT);
            INSERT INTO projection_projects VALUES ('p1', 'my-app', '/tmp/my-app', '2026-11-01T10:00:00Z', NULL);
            INSERT INTO orchestration_v2_projection_threads VALUES (
                't1', 'p1', 'Ship the navbar', 'claudeAgent', 'claudeAgent',
                '2026-11-01T10:05:00Z', '{"createdBy":"user","creationSource":"mobile"}', NULL
            );
            INSERT INTO orchestration_v2_projection_runs VALUES (
                'r1', 't1', 'claudeAgent', 'claudeAgent', 'completed',
                '2026-11-01T10:05:00Z', '2026-11-01T10:12:00Z', '{}'
            );
            INSERT INTO auth_connect_devices VALUES ('d1', '{"secret":"never read"}', '2026-11-01T09:00:00Z');
            INSERT INTO auth_connect_devices VALUES ('d2', '{"secret":"never read"}', '2026-11-02T09:00:00Z');
            """
        )
        rows = [("mobile", "iOS")] * 24 + [("desktop", "Windows")] * 6 + [("desktop", None)] * 9 + [("bot", None)] * 4
        for i, (kind, os_name) in enumerate(rows):
            db.execute(
                "INSERT INTO auth_sessions VALUES (?, ?, ?, ?, ?, ?)",
                (f"s{i}", kind, os_name, "2026-11-03T08:00:00Z", "203.0.113.9", "do-not-read/1.0"),
            )
        db.commit()

        data = extract_wrapped(ud, year=2026, tool_scan_seconds=0)
        connect = data["controlPlane"]["connect"]
        assert connect["active"] is True
        assert [(d["label"], d["sessions"]) for d in connect["devices"]] == [("iPhone", 24), ("Windows PC", 6)]
        assert connect["remoteSessions"] == 30 and connect["hostAppSessions"] == 9 and connect["pairedDevices"] == 2
        assert "Windows" in connect["osList"] and "iOS" in connect["osList"]
        assert "connect" in data["selectedSlides"] and "fleet" not in data["selectedSlides"]
        assert data["controlPlane"]["fleet"] is None
        dumped = json.dumps(data)
        assert "203.0.113.9" not in dumped and "do-not-read" not in dumped and "never read" not in dumped
        assert any(d["mode"] == "connect" for d in data["fingerprint"]["dims"])
        view = adapt(data)
        assert view["connect"]["count"] == 2 and view["fleet"] is None
        assert '"connect":{' in build_html(data)

        # Link two machines (one fenced off): the same chapter switches to Fleet and Connect steps aside.
        db.executescript(
            """
            CREATE TABLE peer_environment_links (
                link_id TEXT PRIMARY KEY, label TEXT, access TEXT, linked_at TEXT, last_reached_at TEXT,
                fenced INTEGER, secret_name TEXT, urls_json TEXT
            );
            INSERT INTO peer_environment_links VALUES
                ('l1', 'build <b>box</b>', 'full', '2026-08-02T10:00:00Z', '2026-12-01T10:00:00Z', 0, 'sk-secret', '["https://x"]'),
                ('l2', 'old-laptop', 'full', '2026-05-02T10:00:00Z', NULL, 1, 'sk-secret-2', '[]');
            """
        )
        db.commit()
        db.close()

        data = extract_wrapped(ud, year=2026, tool_scan_seconds=0)
        fleet = data["controlPlane"]["fleet"]
        assert fleet["machines"] == 2 and [m["label"] for m in fleet["list"]] == ["This machine", "build <b>box</b>"]
        assert "fleet" in data["selectedSlides"] and "connect" not in data["selectedSlides"]
        assert "sk-secret" not in json.dumps(data) and "https://x" not in json.dumps(data)
        assert any(d["mode"] == "fleet" for d in data["fingerprint"]["dims"])
        html_out = build_html(data)
        assert "<b>box</b>" not in html_out and '"fleet":{' in html_out
        print("PASS: test_connect_and_fleet_modes -> connect devices:", [d["label"] for d in connect["devices"]], "| fleet machines:", fleet["machines"])


def test_example_profiles_surface_audited_metrics() -> None:
    demo = json.loads(Path("examples/demo_data.json").read_text(encoding="utf-8"))
    casual = json.loads(Path("examples/casual_data.json").read_text(encoding="utf-8"))

    power = adapt(demo)
    assert power["fleet"]["machines"] == 3 and power["connect"] is not None  # Fleet wins the chapter in the reel
    assert power["quirks"]["viz"] == 58 and power["quirks"]["projects"] == 7
    assert power["quirks"]["toolFailed"] == 3940 and power["quirks"]["prompts"] == 310 and power["quirks"]["limitWalls"] == 5
    assert power["ship"]["add"] == 318400 and power["ship"]["bestDayN"] == 9 and power["ship"]["red"] == 3
    assert power["del"]["levels"] == 2 and power["del"]["family"] == 212 and power["del"]["perRun"] == 18
    assert power["run"]["medianSec"] == 74 and power["tok"]["saved"] == 61800 and power["tok"]["peakDay"] == "Nov 18"
    assert power["streak"] == 29 and power["streakLive"] is True and power["active"] == 112

    light = adapt(casual)
    assert light["connect"] is None and light["fleet"] is None
    assert light["relay"]["pairs"] == [] and light["del"]["agents"] == 0 and len(light["provRuns"]) == 1
    assert light["fp"]["name"] == "The Deep-Thread Craftsperson"

    for profile in (demo, casual):
        page = build_html(profile)
        assert page.count("__DATA__") == 0 and page.count("__NOTES__") == 0
        assert "<title>t3wrapped 2026</title>" in page
        assert "window.__wrappedJump" in page
    print("PASS: test_example_profiles_surface_audited_metrics")


def _contrast(a: str, b: str) -> float:
    def lum(h: str) -> float:
        v = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        v = [u / 12.92 if u <= 0.03928 else ((u + 0.055) / 1.055) ** 2.4 for u in v]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_card_colourways_flip_and_cover() -> None:
    table = re.search(r"var CW=\{(.*?)\};", TEMPLATE, re.S).group(1)
    ways = {
        m.group(1): dict(re.findall(r'(\w+):"(#[0-9a-f]{6})"', m.group(2)))
        for m in re.finditer(r"(\w+):\s*\{([^}]*)\}", table)
    }
    assert sorted(ways) == sorted(["swarm", "relay", "fleet", "connect", "pocket", "clock", "hands", "ship", "craft", "solo"])
    palette = {"#0c0c0c", "#f5f5f0", "#e6ff3d", "#2a2cff", "#ff4b1f", "#22e6a0"}
    for name, c in ways.items():
        assert set(c.values()) <= palette, f"{name} leaves the palette"
        assert _contrast(c["ct"], c["cb"]) >= 4.5, f"{name} ink on surface"
        assert _contrast(c["cat"], c["ca"]) >= 4.5, f"{name} pill"
        assert _contrast(c["pt"], c["poster"]) >= 4.5, f"{name} poster caption"
        assert _contrast(c["ai"], c["art"]) >= 3, f"{name} emblem on art window"
        assert c["rim"] != c["cb"], f"{name} rim disappears"
    # every archetype has its own look: no two share surface, pill, rim and art window
    looks = {(c["cb"], c["ca"], c["rim"], c["art"]) for c in ways.values()}
    assert len(looks) == 10

    card_rule = re.search(r"\n\.card\{[^}]*\}", TEMPLATE).group(0)
    assert "animation" not in card_rule, "the deal-in must not sit on the card: its end state would block the flip"
    assert re.search(r"\.deal\{[^}]*animation:dealIn", TEMPLATE) and 'class="deal"' in TEMPLATE
    assert 'data-act="finish"' not in TEMPLATE and "data-finish" not in TEMPLATE
    assert re.search(r'\{id:"cover",[^\n]*?dur:0,', TEMPLATE), "the cover must wait for a tap"
    assert "opacity:.82" not in TEMPLATE  # no dimmed text on the card

    real = json.loads(Path("examples/demo_data.json").read_text(encoding="utf-8"))
    assert adapt(real)["fp"]["arch"] == "relay"
    assert adapt(json.loads(Path("examples/casual_data.json").read_text(encoding="utf-8")))["fp"]["arch"] == "craft"
    assert _archetype({"dims": [{"k": "fleet", "mode": "connect", "score": 80, "rank": 0}], "name": "x"}) == "connect"
    assert _archetype({"dims": [{"k": "ship", "mode": "ship", "score": 30, "rank": 0}], "name": "The Solo Act"}) == "solo"
    print("PASS: test_card_colourways_flip_and_cover ->", ", ".join(sorted(ways)))


def test_origin_framing_and_timeline() -> None:
    assert [name for _, name in MILESTONES] == ["Public Alpha", "Nightlies", "T3 Connect", "Orchestrator V2", "v0.1.0 Stable"]
    launch = date(2026, 3, 1)

    def story(d: date) -> tuple[str, list[str]]:
        o = _origin_story(d, (d - launch).days, 2026)
        return o["lead"], o["badges"]

    assert story(date(2026, 3, 6)) == ("Day 5", ["Pre-Nightlies", "Pre-T3 Connect", "Pre-Orchestrator V2"])
    assert story(date(2026, 3, 1))[0] == "Day 1"
    assert story(date(2026, 3, 20)) == ("Founding month", ["Pre-Nightlies", "Pre-T3 Connect", "Pre-Orchestrator V2"])
    assert story(date(2026, 5, 2)) == ("Here before T3 Connect.", ["Pre-T3 Connect", "Pre-Orchestrator V2"])
    assert story(date(2026, 9, 22)) == ("Here before Orchestrator V2.", ["Pre-Orchestrator V2"])
    assert story(date(2026, 10, 8)) == ("Here before v0.1.0.", ["V2 Nightly"])
    assert story(date(2026, 10, 15)) == ("V2 Native.", [])
    assert story(date(2026, 11, 20)) == ("V2 Native.", [])

    casual = adapt(json.loads(Path("examples/casual_data.json").read_text(encoding="utf-8")))["origin"]
    assert casual["lead"] == "Here before Orchestrator V2." and casual["badges"] == ["Pre-Orchestrator V2"]
    # each mark carries its date, what shipped, and whether the user was already here
    marks = {m[2]: m for m in casual["ms"]}
    assert marks["T3 Connect"][1] == "Jul 14" and marks["T3 Connect"][3] is False
    assert marks["Orchestrator V2"][1] == "Oct 3" and marks["Orchestrator V2"][3] is True and marks["Orchestrator V2"][4] == 11
    assert 'class="ms ' in TEMPLATE and "data-nonav" in TEMPLATE
    print("PASS: test_origin_framing_and_timeline ->", casual["lead"], casual["badges"])


def test_notes_personalization() -> None:
    demo = json.loads(Path("examples/demo_data.json").read_text(encoding="utf-8"))
    project = demo["shipping"]["topProjects"][0]["title"]
    merged = f"{demo['shipping']['mergedPrs']:,}"
    notes = {
        "cardSubtitle": f"A year spent mostly inside {project}.",
        "redactedCardSubtitle": f"{merged} merged and a relay that never sat still.",
        "closer": f"Most of it went to {project}.",
        "redactedCloser": "Most of it went to one project.",
        "slides": {
            "time": {"note": f"Much of that was {project}.", "safeNote": "Much of that was one project."},
            "shipping": {"note": f"{project} took the most.", "safeNote": f"{project} again."},
            "tokens": {"note": "Cached reads did most of the work.", "safeNote": "Ran 9,999,999 times."},
        },
    }
    out = sanitize_notes(notes, demo)
    assert out["cardSubtitle"] == {"note": notes["cardSubtitle"], "quotesPrivate": True}
    assert out["redactedCardSubtitle"] == notes["redactedCardSubtitle"]
    assert out["closer"]["quotesPrivate"] is True and out["redactedCloser"] == "Most of it went to one project."
    assert out["slides"]["time"] == {"note": notes["slides"]["time"]["note"], "quotesPrivate": True, "safeNote": "Much of that was one project."}
    assert "safeNote" not in out["slides"]["shipping"], "a safe note that names a project is dropped"
    assert "safeNote" not in out["slides"]["tokens"], "a safe note with an invented number is dropped"
    assert out["slides"]["tokens"]["quotesPrivate"] is False

    bad = sanitize_notes({"cardSubtitle": "x" * 96, "redactedCardSubtitle": f"All about {project}.", "redactedCloser": "What an amazing year!"}, demo)
    assert bad["cardSubtitle"] is None and bad["redactedCardSubtitle"] is None and bad["redactedCloser"] is None
    assert set(sanitize_notes(None, demo)) == {"slides", "eraTitle", "redactedEraTitle", "closer", "redactedCloser", "cardSubtitle", "redactedCardSubtitle"}

    page = build_html(demo, notes)
    assert "readLine()" in page and "safeNote" in page and "redactedCloser" in page

    # the notes shipped for the real data, when present, must all survive validation
    if Path("wrapped_data.json").exists() and Path("notes.json").exists():
        data = json.loads(Path("wrapped_data.json").read_text(encoding="utf-8"))
        mine = json.loads(Path("notes.json").read_text(encoding="utf-8"))
        kept = sanitize_notes(mine, data)
        for key in ("eraTitle", "redactedEraTitle", "closer", "redactedCloser", "cardSubtitle", "redactedCardSubtitle"):
            assert not mine.get(key) or kept[key], f"notes.json {key} was rejected"
        for sid, row in (mine.get("slides") or {}).items():
            assert sid in kept["slides"], f"notes.json slide {sid} was rejected"
            assert "safeNote" not in row or "safeNote" in kept["slides"][sid], f"notes.json {sid} safeNote was rejected"
    print("PASS: test_notes_personalization")


def test_story_arc() -> None:
    order = json.loads(re.search(r"var SEQ=(\[.*?\]);", TEMPLATE).group(1))
    assert order[0] == "cover" and order[-1] == "card" and order[-2] == "bsides"
    scene_ids = re.findall(r'\n\{id:"(\w+)"', TEMPLATE)
    assert sorted(scene_ids) == sorted(order), "every scene has a place in the arc"
    # arrival, the engine, how you worked, what came out
    assert order.index("origin") < order.index("rhythm") < order.index("time") < order.index("tok") < order.index("models")
    assert order.index("models") < order.index("del") < order.index("peak") < order.index("relay") < order.index("ship")
    # the four chapters sit where they follow from the scene before them
    assert order.index("pocket") == order.index("rhythm") + 1 and order.index("clock") == order.index("time") + 1
    assert order.index("craft") == order.index("models") + 1 and order.index("hands") == order.index("ship") - 1
    # how you talked to your agents comes after the models that answered and before the threads they started
    assert order.index("craft") < order.index("voice") < order.index("del")
    for chapter, row in (("clock", "started by a schedule"), ("hands", "sessions driven by agents"), ("pocket", "started on a phone")):
        assert re.search(r"if\(!CH\." + chapter + r"[^\n]*" + re.escape(row), TEMPLATE), f"{chapter} must lift its row out of the B-sides"
    assert "var CAP=15" in TEMPLATE, "Your prompts joins the core reel; the chapter budget stays the same"

    demo = adapt(json.loads(Path("examples/demo_data.json").read_text(encoding="utf-8")))
    assert demo["scheduled"] == {"tasks": 9, "runs": 410} and demo["tools"]["shots"] == 96 and demo["mobile"]["desktop"] == 94
    print("PASS: test_story_arc ->", " > ".join(order))


def test_brand_cover_and_hero_marks() -> None:
    # the product brands itself t3wrapped; "T3 Code" names the app
    assert "T3 Code Wrapped" not in TEMPLATE and "t3-code-wrapped" not in TEMPLATE
    assert '<div class="brand">t3wrapped</div>' in TEMPLATE and '<div class="crow"><b>t3wrapped</b>' in TEMPLATE
    assert 'txt("t3wrapped "+D.year' in TEMPLATE and '"t3wrapped-"+D.year+".png"' in TEMPLATE and '"t3wrapped-"+D.year+"-"+sc.id+".png"' in TEMPLATE
    # the cover gives nothing away: no numbers, no era title, no "we"
    cover = re.search(r'\{id:"cover".*?\n\n', TEMPLATE, re.S).group(0)
    for leak in ("D.runs", "D.tok", "D.peak", "D.ship", "D.active", "eraTitle", "era()", "fmt(", "pl(", "B("):
        assert leak not in cover, f"the cover must not show {leak}"
    assert "threads ■ agents ■ tokens ■ handoffs ■ pull requests" in cover and "Your year in T3 Code." in cover
    assert not re.search(r"\b(we|our|logs?)\b", cover, re.I)
    # one hero mark per archetype, drawn from one geometry by both the SVG and the PNG
    hero_src = re.search(r"function hero\(arch\)\{.*?\n  return o;\}", TEMPLATE, re.S).group(0)
    for arch in ("swarm", "relay", "fleet", "connect", "pocket", "clock", "hands", "ship", "craft"):
        assert f'arch==="{arch}"' in hero_src, f"{arch} needs its own hero mark"
    assert not re.search(r"gradient|blur|filter|shadow", hero_src, re.I), "hero marks are flat ink"
    assert "hero(ARCH).forEach" in re.search(r"function emblemSVG\(\)\{.*?</svg>", TEMPLATE, re.S).group(0)
    assert "function emblemDraw(x,ox,oy,F){hero(ARCH).forEach" in TEMPLATE and "emblemDraw(x,X0,ay,F);" in TEMPLATE
    node = shutil.which("node")
    if node:  # every mark stays inside the 258 x 132 window (bleeding off an edge is allowed) and no two look alike
        js = (
            "var D={peak:{n:39,time:'11:49 AM'},fleet:null,connect:{devices:[['iPhone','iOS'],['Windows PC','Windows'],['iPad','iOS'],['Mac browser','macOS']],count:4},marathons:[['t',4674]]};"
            + hero_src
            + ";var out={};['swarm','relay','fleet','connect','pocket','clock','hands','ship','craft','solo'].forEach(function(a){out[a]=hero(a);});"
            + "process.stdout.write(JSON.stringify(out));"
        )
        marks = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        sigs = set()
        for arch, prims in marks.items():
            assert 2 <= len(prims) <= 48, f"{arch} hero should stay simple, has {len(prims)} shapes"
            for q in prims:
                xs, ys = ([q["x"], q["x"] + q["w"]], [q["y"], q["y"] + q["h"]]) if q["t"] == "r" else (
                    ([q["cx"] - q["r"], q["cx"] + q["r"]], [q["cy"] - q["r"], q["cy"] + q["r"]]) if q["t"] == "c" else (q["pts"][0::2], q["pts"][1::2]))
                assert min(xs) >= -1 and max(xs) <= 200 and min(ys) >= -4 and max(ys) <= 133, f"{arch} shape leaves the window: {q}"
                assert q.get("f") in (None, "ai", "cell", "art") and q.get("s") in (None, "ai", "cell", "art")
            sigs.add(tuple(sorted((q["t"], q.get("f") or "", q.get("s") or "") for q in prims)))
        assert len(sigs) == 10, "each archetype draws its own mark"
    print("PASS: test_brand_cover_and_hero_marks")


def test_scale_extremes_and_mobile_safety() -> None:
    # Trillion-scale token formatting + mobile overflow safeguards for 2-3 model users
    assert 'a>=1e12?(n/1e12).toFixed(d===0?1:d)+"T"' in TEMPLATE
    assert '<div class="n hero" data-fit>\'+L(B(t.total)' in TEMPLATE
    assert ".mrow>div{min-width:0}" in TEMPLATE
    assert ".rows.few .mrow{grid-template-columns:30px 24px 1fr 78px" in TEMPLATE
    node = shutil.which("node")
    if node:
        b_fn = re.search(r"function B\(n,d\)\{[^\n]+\}", TEMPLATE).group(0)
        out = subprocess.run(
            [node, "-e", f"{b_fn}; console.log(JSON.stringify([B(1428900000000), B(1428900000000, 0), B(203300000000), B(18400000)]));"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        assert json.loads(out) == ["1.4T", "1.4T", "203.3B", "18.4M"], f"Unexpected B() output: {out}"
    print("PASS: test_scale_extremes_and_mobile_safety")


def test_hours_graphics_tracking_and_entrances() -> None:
    # 11. The 24-hour chart on Rhythm, a graphic for every chapter, display type that never collides, rows that arrive whole.
    data = json.loads(Path("examples/demo_data.json").read_text(encoding="utf-8"))
    hourly = adapt(data)["rhythm"]["hourly"]
    assert len(hourly) == 24 and all(isinstance(v, int) for v in hourly)
    assert hourly == [h["runs"] for h in sorted(data["rhythm"]["hourly"], key=lambda h: h["hour"])]
    old = copy.deepcopy(data)
    old["rhythm"].pop("hourly")
    assert adapt(old)["rhythm"]["hourly"] == [], "older extracts without an hourly table fall back to the calendar alone"
    old["rhythm"]["hourly"] = [{"hour": h, "runs": 0} for h in range(24)]
    assert adapt(old)["rhythm"]["hourly"] == [], "an all-zero hourly table draws nothing"
    for f in ("examples/demo_data.json", "examples/casual_data.json"):
        assert len(adapt(json.loads(Path(f).read_text(encoding="utf-8")))["rhythm"]["hourly"]) == 24

    assert "function hourBars(" in TEMPLATE and 'segHTML("rhy",["Calendar","By hour"]' in TEMPLATE
    assert '.hc i.pk{background:var(--R)}' in TEMPLATE, "the busiest hour shares the busiest day's orange"
    for k in ("hands", "pocket", "clock", "craft", "fleet", "connect"):
        assert f'GX("{k}")' in TEMPLATE and re.search(r"\b" + k + r":function\(W,H\)", TEMPLATE), f"{k} chapter needs its graphic"
    assert "drawGX(el)" in TEMPLATE, "graphics are drawn after layout, at the size left free"
    assert "strip(st,1.3)" in TEMPLATE and "!got.viz" in TEMPLATE, "a one-bucket Hands chapter counts screenshots in a strip and drops repeated chips"

    # tracking: display type stays tight but never below these floors (the old -.046em/-.07em made letters collide)
    for rule, floor in ((r"\.h\{[^}]*", -0.03), (r"\.n\{[^}]*", -0.045), (r"\.s-origin \.n\.mega\{[^}]*", -0.03), (r"\.ptitle\{[^}]*", -0.03), (r"\.prod b\{[^}]*", -0.035)):
        ls = float(re.search(r"letter-spacing:(-?[.\d]+)em", re.search(rule, TEMPLATE).group(0)).group(1))
        assert ls >= floor, f"{rule} tracks at {ls}em"
    for v in re.findall(r"letter-spacing:(-[.\d]+)em", TEMPLATE):
        assert float(v) >= -0.06 or v == "-.1", f"letter-spacing {v}em is tight enough to make letters touch"

    # Models: the provider mark and the row's rule arrive with the rank, not before it
    assert "<span class=\"lg'+(anim?' a\" style=\"--k:pop" in TEMPLATE
    assert "<div class=\"mrow'+(i===0?\" top\":\"\")+(anim?' a\" style=\"--k:fade" in TEMPLATE
    print("PASS: test_hours_graphics_tracking_and_entrances")


def _js_fn(name: str) -> str:
    """One top-level function from the template, by name, up to the next top-level function or var."""
    m = re.search(r"\nfunction " + name + r"\(.*?(?=\n(?:function |var |/\*))", TEMPLATE, re.S)
    assert m, f"{name} not found"
    return m.group(0)


def test_voice_month_view_and_chronotype() -> None:
    # 12. Your prompts, Models by month, the chronotype chip, the Hands strip and the chrome snap (uses checked-in demo fixture)
    data = json.loads(Path("examples/demo_data.json").read_text(encoding="utf-8"))
    view = adapt(data)
    v = view["voice"]
    assert v["prompts"] == data["voice"]["prompts"] and v["median"] == data["voice"]["medianWords"] and v["style"] in ("One-liner", "Direct", "Detailed", "Spec writer")
    assert [c[1] for c in v["cues"]] == sorted((c[1] for c in v["cues"]), reverse=True) and all(c[1] > 0 for c in v["cues"])

    # only the fixed cue words and the four style words can reach the page: no free text from the voice block
    odd = copy.deepcopy(data)
    odd["voice"]["counts"]["<img src=x>"] = 10**6
    odd["voice"]["counts"]["my secret project"] = 10**6
    odd["voice"]["style"] = "Whatever the agent wrote"
    odd["voice"]["medianWords"] = 75
    ov = adapt(odd)["voice"]
    assert ov["style"] == "Spec writer" and {c[0] for c in ov["cues"]} <= {"actually", "test", "fix", "ship", "wait", "nice", "sorry", "please", "thanks"}
    page = build_html(odd)
    assert "my secret project" not in page and "Whatever the agent wrote" not in page and "<img src=x>" not in page

    # older extracts and accounts without prompts build without the scene
    legacy = copy.deepcopy(data)
    legacy.pop("voice")
    legacy["models"].pop("monthlyEvolution")
    legacy["rhythm"].pop("chronotype")
    lv = adapt(legacy)
    assert lv["voice"] is None and lv["evo"] == [] and lv["rhythm"]["chronotype"] == ""
    assert "when:function(){return !!(D.voice&&D.voice.prompts>=25);}" in TEMPLATE

    # months in calendar order, providers largest first, a short label, nothing for a single month
    ev = view["evo"]
    assert len(ev) == len(data["models"]["monthlyEvolution"]) >= 2
    assert [e[0] for e in ev] == ["Oct", "Nov", "Dec"] and ev[1][1] == 2480 and ev[1][2][0] == ["Claude", 1420]
    shuffled = copy.deepcopy(data)
    shuffled["models"]["monthlyEvolution"].reverse()
    assert adapt(shuffled)["evo"] == ev
    shuffled["models"]["monthlyEvolution"][0]["month"] = "2025-12"
    assert adapt(shuffled)["evo"][0][0] == "Dec \u201925", "a reel that spans two years labels the year"
    shuffled["models"]["monthlyEvolution"] = shuffled["models"]["monthlyEvolution"][:1]
    assert adapt(shuffled)["evo"] == []
    assert adapt(json.loads(Path("examples/casual_data.json").read_text(encoding="utf-8")))["evo"] == []

    assert view["rhythm"]["chronotype"] == data["rhythm"]["chronotype"] and view["rhythm"]["nightPct"] == data["rhythm"]["nightPct"]
    assert ".snap .chrome,.snap .chrome *{transition:none}" in TEMPLATE, "a programmatic jump snaps the chrome colour with the background"

    node = shutil.which("node")
    if node:
        stubs = (
            "var D,mode='runs',PCOL={Claude:'R',Codex:'U',Antigravity:'M',Cursor:'P',OpenCode:'V'};"
            "function MOB(){return false;}function esc(s){return String(s).replace(/[<>&\"]/g,'');}"
            "function L(h){return h;}function chip(h){return '<chip>'+h+'</chip>';}function GX(k){return '<gx '+k+'>';}"
            + "".join(_js_fn(n) for n in ("fmt", "B", "pl", "r1"))
            + "function linkRows(r){return r.map(function(x){return '<row>'+x[0]+'|'+x[3]+'</row>';}).join('');}"
            "function strip(r){return r.map(function(x){return '<st>'+x[0]+' '+x[1]+'</st>';}).join('');}"
        )
        fns = "".join(_js_fn(n) for n in ("modeOpts", "modeIdx", "evoProvs", "evoHTML", "evoNote", "chrono"))
        voice_scene = re.search(r'\{id:"voice".*?\}\},\n', TEMPLATE, re.S).group(0).rstrip().rstrip(",")
        js = stubs + fns + "var VS=" + voice_scene + ";" + """
var out={},base=%s;
function run(patch){D=JSON.parse(JSON.stringify(base));for(var k in patch)D[k]=patch[k];return D;}
run({});out.opts=modeOpts().map(function(o){return o[1];});out.evo=evoHTML();out.note=evoNote();
run({modelsTok:[]});out.optsNoTok=modeOpts().map(function(o){return o[1];});
run({evo:[]});out.optsNoEvo=modeOpts().map(function(o){return o[1];});
var r=base.rhythm;function ch(c,n){D=JSON.parse(JSON.stringify(base));D.rhythm.chronotype=c;D.rhythm.nightPct=n;return chrono();}
out.chrono=[ch('Night owl',28.4),ch('All-hours',25.1),ch('All-hours',12),ch('Early bird',4),ch('Afternoon builder',11)];
run({});out.voice=VS.html();out.when=VS.when();
run({voice:Object.assign({},base.voice,{please:0,thanks:0,politePct:0})});out.rude=VS.html();
run({voice:Object.assign({},base.voice,{prompts:12})});out.tooFew=VS.when();
process.stdout.write(JSON.stringify(out));""" % json.dumps(view)
        out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        assert out["opts"] == ["By runs", "By tokens", "By month"] and out["optsNoTok"] == ["By runs", "By month"] and out["optsNoEvo"] == ["By runs", "By tokens"]
        assert out["evo"].count('class="ecol"') == 3 and "var(--R)" in out["evo"] and ">Oct<" in out["evo"] and ">Dec<" in out["evo"]
        assert out["note"] == "Busiest month: Nov, with 2,480 runs."
        assert out["chrono"] == ["Night owl · 28% of runs after 10 PM", "25% of runs after 10 PM", "", "Early bird", ""]
        assert out["when"] is True and out["tooFew"] is False
        vh = out["voice"]
        assert "Your prompt style" in vh and v["style"] + "." in vh and f"<b>{v['median']} words</b>" in vh and f"{v['prompts']:,} prompts this year." in vh
        assert vh.count("<row>") == 5 and "<row>\u201ctest\u201d|212</row>" in vh and "<row>\u201cactually\u201d|194</row>" in vh and '<gx voice>' in vh
        assert "<st>1,120 were questions</st>" in vh and "<st>295 came with images or files</st>" in vh and "<st>6.4% said \u201cplease\u201d or \u201cthanks\u201d</st>" in vh
        assert "please\u201d or" not in out["rude"], "no politeness stat when there is none to report"
    print("PASS: test_voice_month_view_and_chronotype")


def test_dynamic_model_names() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ud = Path(tmp)
        (ud / "model-manifest.json").write_text(json.dumps({
            "manifest": {
                "providers": {
                    "claudeAgent": {"models": [{"slug": "claude-fable-5", "name": "Claude Fable 5"}]},
                    "antigravity": {"models": [{"slug": "gemini-pro-agent", "name": "Gemini 3.1 Pro (High)"}]},
                }
            }
        }), encoding="utf-8")
        names = load_model_manifest(ud)
        assert pretty_model("claude-fable-5", names) == "Claude Fable 5"
        assert pretty_model("anthropic/claude-fable-5-20261015", names) == "Claude Fable 5"
        assert pretty_model("gemini-pro-agent", names) == "Gemini 3.1 Pro (High)"
        # Algorithmic humanization for uncatalogued/future slugs (no hardcoded model list)
        assert pretty_model("claude-fable-6-1", names) == "Claude Fable 6.1"
        assert pretty_model("gpt-6.2-astra", names) == "GPT-6.2 Astra"
        assert pretty_model("gpt-daybreak-blue-latest", names) == "Daybreak Blue"
        assert pretty_model("gemini-4-neon", names) == "Gemini 4 Neon"
        assert pretty_model("grok-4.7-medium", names) == "Grok 4.7"
        assert pretty_model("composer-2.5", names) == "Composer 2.5"
    print("PASS: test_dynamic_model_names")


def test_provider_family_normalization_and_dst_year_boundary() -> None:
    # 14. Multiple provider installations merge to one family (including relay), historical DST applies per timestamp,
    #     and New Year UTC timestamps are filtered by local year rather than raw UTC string prefix.
    assert canonical_provider("codex", "codex:7b2e19a0-4c11-4f90-a1b2-c3d4e5f60001") == "codex"
    assert canonical_provider(None, "codex-7b2e19a0-4c11-4f90-a1b2-c3d4e5f60001") == "codex"
    assert canonical_provider(None, "claudeAgent:work") == "claudeAgent"

    ny = ZoneInfo("America/New_York")
    with tempfile.TemporaryDirectory() as tmp:
        ud = Path(tmp)
        db = sqlite3.connect(ud / "statev2.sqlite")
        db.executescript(
            """
            CREATE TABLE projection_projects (
                project_id TEXT PRIMARY KEY, title TEXT, workspace_root TEXT, created_at TEXT, deleted_at TEXT
            );
            CREATE TABLE orchestration_v2_projection_threads (
                thread_id TEXT PRIMARY KEY, project_id TEXT, title TEXT, default_provider TEXT,
                provider_instance_id TEXT, created_at TEXT, payload_json TEXT, deleted_at TEXT
            );
            CREATE TABLE orchestration_v2_projection_runs (
                run_id TEXT PRIMARY KEY, thread_id TEXT, provider TEXT, provider_instance_id TEXT,
                status TEXT, requested_at TEXT, completed_at TEXT, payload_json TEXT
            );
            CREATE TABLE orchestration_v2_projection_subagents (
                subagent_id TEXT PRIMARY KEY, thread_id TEXT, origin TEXT, provider TEXT,
                provider_instance_id TEXT, started_at TEXT, run_id TEXT
            );
            INSERT INTO projection_projects VALUES ('p1', 'demo', '/tmp/demo', '2026-10-14T12:00:00Z', NULL);
            INSERT INTO orchestration_v2_projection_threads VALUES
                ('t1', 'p1', 'Main thread', 'codex', 'codex', '2026-10-15T03:30:00Z', '{"createdBy":"user","creationSource":"web"}', NULL),
                ('t2', 'p1', 'Sub thread', 'codex', 'codex:7b2e19a0-4c11-4f90-a1b2-c3d4e5f60001', '2026-12-01T04:30:00Z', '{"createdBy":"agent","lineage":{"relationshipToParent":"subagent","parentThreadId":"t1"}}', NULL);
            -- 2026-01-01T03:00:00Z is 2025-12-31 10:00 PM EST -> must be excluded from 2026!
            -- 2026-10-15T03:30:00Z is 2026-10-14 11:30 PM EDT (hour 23 in Oct)
            -- 2026-12-01T04:30:00Z is 2026-11-30 11:30 PM EST (hour 23 in Dec)
            -- 2027-01-01T03:00:00Z is 2026-12-31 10:00 PM EST -> must be INCLUDED in 2026!
            INSERT INTO orchestration_v2_projection_runs VALUES
                ('r_prev', 't1', 'codex', 'codex', 'completed', '2026-01-01T03:00:00Z', '2026-01-01T03:02:00Z', '{"modelSelection":{"model":"gpt-6.1-sol"}}'),
                ('r_oct', 't1', 'codex', 'codex', 'completed', '2026-10-15T03:30:00Z', '2026-10-15T03:32:00Z', '{"modelSelection":{"model":"gpt-6.1-sol"}}'),
                ('r_dec', 't2', 'codex', 'codex:7b2e19a0-4c11-4f90-a1b2-c3d4e5f60001', 'completed', '2026-12-01T04:30:00Z', '2026-12-01T04:32:00Z', '{"modelSelection":{"model":"gpt-6.1-sol"}}'),
                ('r_nye', 't1', 'codex', 'codex:7b2e19a0-4c11-4f90-a1b2-c3d4e5f60001', 'completed', '2027-01-01T03:00:00Z', '2027-01-01T03:02:00Z', '{"modelSelection":{"model":"gpt-6.1-sol"}}');
            -- Delegation between two Codex installations must stay within Codex (not cross-provider!)
            INSERT INTO orchestration_v2_projection_subagents VALUES
                ('s1', 't1', 'app_owned', 'codex', 'codex:7b2e19a0-4c11-4f90-a1b2-c3d4e5f60001', '2026-10-15T03:31:00Z', 'r_oct');
            """
        )
        db.commit()
        db.close()

        data = extract_wrapped(ud, year=2026, tool_scan_seconds=0, local_tz=ny)
        # 3 runs in local 2026 (r_prev excluded as local 2025; r_nye included as local 2026-12-31)
        assert data["timeDilation"]["totalRuns"] == 3, f"Expected 3 local-2026 runs, got {data['timeDilation']['totalRuns']}"
        # Both Codex installations merge into one Codex provider
        assert [(p["name"], p["runs"]) for p in data["models"]["providers"]] == [("Codex", 3)]
        assert [(m["provider"], m["runs"]) for m in data["models"]["topModels"]] == [("Codex", 3)]
        # Delegation between the two Codex instances stays within Codex
        assert data["relay"]["crossProviderCount"] == 0
        assert data["relay"]["pairs"] == [{"from": "Codex", "to": "Codex", "count": 1, "crossProvider": False}]
        # Both Oct EDT (03:30Z -> 23:30 EDT) and Dec EST (04:30Z -> 23:30 EST) land in local hour 23!
        by_hour = {h["hour"]: h["runs"] for h in data["rhythm"]["hourly"]}
        assert by_hour[23] == 2 and by_hour[22] == 1, f"DST/NYE hour bucketing wrong: { {k: v for k, v in by_hour.items() if v} }"
        assert data["rhythm"]["peakHour"] == 23 and data["rhythm"]["peakHourLabel"] == "11 PM"
        days = {d["date"] for d in data["heatmap"]["days"]}
        assert days == {"2026-10-14", "2026-11-30", "2026-12-31"}, f"Unexpected local days: {days}"
    print("PASS: test_provider_family_normalization_and_dst_year_boundary")


def test_fast_tool_scan_token_buckets_and_voice_layout() -> None:
    # 15. Fast prefix scan reads toolName/environmentId without parsing huge tool outputs, device session dirs
    #     provide a fast fallback when tool scan is skipped, 15-min token buckets preserve NYE/DST boundaries,
    #     and .vtop never shrinks into .vhd on compact stages.
    ny = ZoneInfo("America/New_York")
    with tempfile.TemporaryDirectory() as tmp:
        ud = Path(tmp)
        db = sqlite3.connect(ud / "statev2.sqlite")
        huge_output = "x" * 30000
        db.executescript(
            """
            CREATE TABLE projection_projects (
                project_id TEXT PRIMARY KEY, title TEXT, workspace_root TEXT, created_at TEXT, deleted_at TEXT
            );
            CREATE TABLE orchestration_v2_projection_threads (
                thread_id TEXT PRIMARY KEY, project_id TEXT, title TEXT, default_provider TEXT,
                provider_instance_id TEXT, created_at TEXT, payload_json TEXT, deleted_at TEXT
            );
            CREATE TABLE orchestration_v2_projection_runs (
                run_id TEXT PRIMARY KEY, thread_id TEXT, provider TEXT, provider_instance_id TEXT,
                status TEXT, requested_at TEXT, completed_at TEXT, payload_json TEXT
            );
            CREATE TABLE orchestration_v2_projection_turn_items (
                turn_item_id TEXT PRIMARY KEY, thread_id TEXT, type TEXT, status TEXT, updated_at TEXT, payload_json TEXT
            );
            CREATE TABLE peer_environment_links (
                link_id TEXT PRIMARY KEY, label TEXT, access TEXT, linked_at TEXT, last_reached_at TEXT, fenced INTEGER
            );
            INSERT INTO projection_projects VALUES ('p1', 'demo', '/tmp/demo', '2026-10-14T12:00:00Z', NULL);
            INSERT INTO orchestration_v2_projection_threads VALUES
                ('t1', 'p1', 'Main', 'codex', 'codex', '2026-10-15T12:00:00Z', '{"createdBy":"user","creationSource":"web"}', NULL);
            INSERT INTO orchestration_v2_projection_runs VALUES
                ('r1', 't1', 'codex', 'codex', 'completed', '2026-10-15T12:00:00Z', '2026-10-15T12:05:00Z', '{"modelSelection":{"model":"gpt-6.1-sol"}}');
            INSERT INTO peer_environment_links VALUES ('l1', 'remote-box', 'full', '2026-10-01T00:00:00Z', '2026-11-01T00:00:00Z', 0);
            """
        )
        p1 = json.dumps({"id": "ti1", "type": "dynamic_tool", "toolName": "mcp__t3-code__preview_open", "input": {"environmentId": "env-remote"}, "output": huge_output})
        p2 = json.dumps({"id": "ti2", "type": "dynamic_tool", "toolName": "t3-code.device_open", "input": {"environmentId": "env-local"}, "output": huge_output})
        db.execute("INSERT INTO orchestration_v2_projection_turn_items VALUES ('ti1', 't1', 'dynamic_tool', 'completed', '2026-10-15T12:01:00Z', ?)", (p1,))
        db.execute("INSERT INTO orchestration_v2_projection_turn_items VALUES ('ti2', 't1', 'dynamic_tool', 'completed', '2026-10-15T12:02:00Z', ?)", (p2,))
        db.commit()
        db.close()

        # Token usage cache with NYE boundary records in America/New_York
        # 2026-01-01T03:00:00Z = 1767236400000 ms -> 2025-12-31 22:00 EST (excluded from 2026)
        # 2027-01-01T03:00:00Z = 1798772400000 ms -> 2026-12-31 22:00 EST (included in 2026)
        (ud / "usage-scan-cache-v1.json").write_text(json.dumps({
            "models": ["gpt-6.1-sol"],
            "files": {
                "f1": {
                    "p": "codex",
                    "r": [
                        [1767236400000, 0, 0, 1000, 0, 0, 500, 0],
                        [1798772400000, 0, 0, 2000, 3000, 0, 1000, 0],
                    ],
                }
            },
        }), encoding="utf-8")

        # Full prefix scan
        data = extract_wrapped(ud, year=2026, tool_scan_seconds=3.0, local_tz=ny)
        assert data["controlPlane"]["browserSessions"] == 1
        assert data["controlPlane"]["deviceSessions"] == 1
        assert data["controlPlane"]["toolScan"] == "complete"
        assert data["controlPlane"]["fleet"]["remoteCalls"] == 1
        assert data["tokens"]["totalTokens"] == 6000 and data["tokens"]["peakTokenDay"]["date"] == "2026-12-31"

        # Fast filesystem fallback for deviceSessions when tool scan is skipped
        import os
        for name in ("sess-a", "sess-b", "sess-c"):
            d = ud / "device" / "agent-device" / "sessions" / name
            d.mkdir(parents=True)
            os.utime(d, (1792065600, 1792065600))  # 2026-10-15T12:00:00Z
        skipped = extract_wrapped(ud, year=2026, tool_scan_seconds=0.0, local_tz=ny)
        assert skipped["controlPlane"]["toolScan"] == "skipped"
        assert skipped["controlPlane"]["deviceSessions"] == 3

    assert ".vtop{display:flex;gap:24px;align-items:stretch;flex:none}" in TEMPLATE
    assert 'box.classList.toggle("few",mode!=="month"&&modelList().length<=3)' in TEMPLATE
    assert ".s-del .B .h,.s-del .B .n{max-width:calc(100% - 154px)}" in TEMPLATE
    assert "@container (max-height:555px) and (max-width:560px)" in TEMPLATE
    print("PASS: test_fast_tool_scan_token_buckets_and_voice_layout")


if __name__ == "__main__":
    test_casual_v2_only_user()
    test_demo_and_guardrails()
    test_connect_and_fleet_modes()
    test_example_profiles_surface_audited_metrics()
    test_card_colourways_flip_and_cover()
    test_origin_framing_and_timeline()
    test_notes_personalization()
    test_story_arc()
    test_brand_cover_and_hero_marks()
    test_scale_extremes_and_mobile_safety()
    test_hours_graphics_tracking_and_entrances()
    test_voice_month_view_and_chronotype()
    test_dynamic_model_names()
    test_provider_family_normalization_and_dst_year_boundary()
    test_fast_tool_scan_token_buckets_and_voice_layout()
    print("ALL TESTS PASSED")
