# t3wrapped (Unofficial Community Skill for T3 Code)

An unofficial, open-source **T3 Code skill** you paste straight into T3 Code as a repo URL. Your own agent reads [`SKILL.md`](./SKILL.md), runs the local read-only extractor against `~/.t3/userdata`, writes a few concise bespoke liner notes, and renders an animated Spotify-inspired story deck inline with T3 Code's native `html_preview` and `html_render` tools.

## Why a Skill Repo Instead of `npx`?

1. **Auditability & trust:** Every line of [`extract_wrapped.py`](./extract_wrapped.py) and [`build_wrapped_html.py`](./build_wrapped_html.py) is plain, dependency-free Python (stdlib only). Your agent reads the repo in the open—no opaque npm postinstall scripts, no telemetry, no UA-sniffing servers.
2. **Deterministic visuals, light agent notes:** All math, adaptive slide selection, inline SVG provider marks, transitions, Safe to share mode, and PNG exports are deterministic — while your agent writes short, data-verified liner notes tailored to your year.

## How to Run It in T3 Code

Paste the repo URL into any T3 Code thread:

```text
Read https://github.com/obinnanwachukwu1/t3wrapped/blob/main/SKILL.md and build my t3wrapped 2026
```

## Privacy Note

- Opens `~/.t3/userdata/statev2.sqlite` strictly in SQLite read-only URI mode (`?mode=ro`).
- Never reads `secrets/`, `providers/`, credentials, or exports raw message text (prompt cue counts are aggregated in memory only; zero message bodies are written or rendered).
- Includes a live **Safe to share** toggle that masks private repo, project, and thread names (and turns on automatically at the 2026 Card) — the downloadable **1080×1350 PNG** card is redacted by default.
- Before publishing your own fork, make sure you never commit local `wrapped_data.json`, `notes.json`, or `wrapped_preview.html` outputs (add them to `.gitignore`).

## Files

- [`SKILL.md`](./SKILL.md) — Instructions your T3 Code agent follows
- [`extract_wrapped.py`](./extract_wrapped.py) — Read-only local SQLite + token cache extractor (macOS, Linux, Windows; merges V1 + V2 history)
- [`build_wrapped_html.py`](./build_wrapped_html.py) — Single-container 4-act story engine (depth-handoff transitions, interactive timeline, 24h rhythm chart, selective kinetic canvas, per-slide PNG share) + 10 archetype cards, each with its own colorway and hero mark, + 1080×1350 Canvas PNG exporter
- [`test_wrapped.py`](./test_wrapped.py) — End-to-end smoke & regression tests (`python3 test_wrapped.py`)
- [`examples/`](./examples/) — Synthetic power-user and casual-user fixtures for testing
- [`index.html`](./index.html) — Optional static landing page (plainly links to `SKILL.md`, zero UA sniffing)

---

*Unofficial community project. Not affiliated with Ping Labs or T3 Code.*
