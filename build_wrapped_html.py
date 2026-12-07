#!/usr/bin/env python3
"""
Build the t3wrapped reel for T3 Code: one self-contained HTML file from wrapped_data.json,
plus optional agent-authored liner notes (--notes notes.json).

    python3 build_wrapped_html.py wrapped_data.json --notes notes.json --out wrapped_preview.html

The reel is a tap-through story sized for T3 Code's inline html_render frame (728px desktop,
360-390px mobile, fixed height, transparent page). FINAL_BLUEPRINT.md is the design spec.

- Flat colour fields, one heavy grotesque, solid bars and a ruled timeline. A canvas under the type draws
  motion only where motion is the subject: the Agent time warp, the Relay stream and the Peak flock.
  Every other scene change is a depth handoff on a shared vector.
- The reel is one arc in four acts (arrival, the engine, how you worked, what came out) and ends on the card.
  Each trait printed on the card has a scene of its own earlier in the reel, tagged as it passes.
- Scenes are data-gated. A casual one-provider account gets a short reel; nothing renders empty.
- Fleet (linked machines) and T3 Connect (several devices on one host) share one chapter.
- The finale is a single collectible card: tilt, flip to Side B, Safe to share, and a 1080x1350 PNG
  drawn on a canvas so it works in sandboxed frames. Each of the ten archetypes owns one colourway.
- Liner notes are where an agent earns its keep: an era title, per-scene notes, a one-line read on the
  card and a closer, each with an optional safe variant that Safe to share swaps in.
- Names (projects, repos, thread titles, machine labels) are escaped on render and hidden by
  Safe to share. Liner notes pass sanitize_notes() before they reach the page: no invented
  numbers, no hype words, no private names in shareable text.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any


BANNED_PHRASES = (
    "incredible",
    "amazing",
    "unstoppable",
    "extraordinary",
    "journey",
    "superhero",
    "rockstar",
    "wizard",
    "masterpiece",
    "not just",
)

EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002700-\U000027BF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "]+",
    flags=re.UNICODE,
)


def collect_known_numbers(obj: Any, out: set[str]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, int):
        out.add(str(obj))
        out.add(f"{obj:,}")
    elif isinstance(obj, float):
        out.add(str(obj))
        out.add(str(round(obj)))
        out.add(f"{obj:.1f}")
        out.add(f"{obj:.2f}")
        out.add(f"{round(obj):,}")
        if obj >= 1_000_000_000:
            out.add(f"{obj / 1e9:.1f}")
            out.add(f"{round(obj / 1e9)}")
        if obj >= 1_000_000:
            out.add(f"{obj / 1e6:.1f}")
            out.add(f"{round(obj / 1e6)}")
        if obj >= 1_000:
            out.add(f"{obj / 1e3:.1f}")
            out.add(f"{round(obj / 1e3)}")
    elif isinstance(obj, dict):
        for v in obj.values():
            collect_known_numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            collect_known_numbers(v, out)
    elif isinstance(obj, str):
        for m in re.findall(r"\d+(?:\.\d+)?", obj):
            out.add(m)


def validate_note(text: str, max_len: int, known_nums: set[str]) -> str | None:
    if not isinstance(text, str):
        return None
    s = " ".join(text.strip().split())
    if not s or len(s) > max_len:
        return None
    if "!" in s or EMOJI_RE.search(s):
        return None
    low = s.lower()
    if any(b in low for b in BANNED_PHRASES):
        return None
    for m in re.findall(r"\d[\d,]*(?:\.\d+)?", s):
        clean = m.replace(",", "")
        if clean not in known_nums and m not in known_nums:
            if clean not in {"1", "2", "3", "24", "7", "100"}:
                return None
    return s


def sanitize_notes(raw_notes: dict[str, Any] | None, data: dict[str, Any]) -> dict[str, Any]:
    """Validate agent-written liner notes. Every line must be short, free of hype and emoji, and quote only
    numbers that exist in the data. A line that names a project, repo or thread is flagged private; its safe
    variant (safeNote, redactedEraTitle, redactedCardSubtitle, redactedCloser) must name none, and is what
    Safe to share shows instead."""
    out: dict[str, Any] = {
        "slides": {},
        "eraTitle": None,
        "redactedEraTitle": None,
        "closer": None,
        "redactedCloser": None,
        "cardSubtitle": None,
        "redactedCardSubtitle": None,
    }
    if not isinstance(raw_notes, dict):
        return out

    known_nums: set[str] = set()
    collect_known_numbers(data, known_nums)

    private_tokens: set[str] = set()
    fp = (data.get("origin", {}).get("firstProject") or "").strip().lower()
    if len(fp) >= 3:
        private_tokens.add(fp)
    for p in data.get("shipping", {}).get("topProjects", []):
        t = (p.get("title") or "").strip().lower()
        if len(t) >= 3 and t != "no project":
            private_tokens.add(t)
    for r in data.get("shipping", {}).get("topPrRepos", []):
        repo = (r.get("repo") or "").strip().lower()
        if "/" in repo:
            private_tokens.add(repo.split("/", 1)[1])
        elif len(repo) >= 3:
            private_tokens.add(repo)
    for m in data.get("shipping", {}).get("marathonThreads", []):
        t = (m.get("title") or "").strip().lower()
        if len(t) >= 6:
            private_tokens.add(t[:18])

    def mentions_private(s: str) -> bool:
        low = s.lower()
        return any(tok in low for tok in private_tokens)

    def safe_line(value: Any, max_len: int) -> str | None:
        ok = validate_note(value if isinstance(value, str) else "", max_len, known_nums)
        return ok if ok and not mentions_private(ok) else None

    slides_in = raw_notes.get("slides") or {}
    if isinstance(slides_in, dict):
        for sid, entry in slides_in.items():
            safe_txt: Any = ""
            if isinstance(entry, str):
                txt, qpriv = entry, False
            elif isinstance(entry, dict):
                txt = entry.get("note", "")
                qpriv = bool(entry.get("quotesPrivate", False))
                safe_txt = entry.get("safeNote", "")
            else:
                continue
            ok = validate_note(txt, 82, known_nums)
            if ok:
                row: dict[str, Any] = {"note": ok, "quotesPrivate": qpriv or mentions_private(ok)}
                safe_ok = safe_line(safe_txt, 82)
                if safe_ok:
                    row["safeNote"] = safe_ok
                out["slides"][sid] = row

    era = validate_note(raw_notes.get("eraTitle", ""), 42, known_nums)
    if era:
        out["eraTitle"] = era
    out["redactedEraTitle"] = safe_line(raw_notes.get("redactedEraTitle", ""), 42)
    closer = validate_note(raw_notes.get("closer", ""), 140, known_nums)
    if closer:
        out["closer"] = {"note": closer, "quotesPrivate": mentions_private(closer)}
    out["redactedCloser"] = safe_line(raw_notes.get("redactedCloser", ""), 140)
    sub = validate_note(raw_notes.get("cardSubtitle", ""), 95, known_nums)
    if sub:
        out["cardSubtitle"] = {"note": sub, "quotesPrivate": mentions_private(sub)}
    out["redactedCardSubtitle"] = safe_line(raw_notes.get("redactedCardSubtitle", ""), 95)

    return out



# The whole reel: markup, styles and script. __DATA__, __NOTES__ and __YEAR__ are filled by build_html().
TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>t3wrapped __YEAR__</title>
<style>
html,body{margin:0;padding:0;background:transparent}
.wr{display:flex;justify-content:center}
.stage{
  --K:#0c0c0c;--P:#f5f5f0;--V:#e6ff3d;--U:#2a2cff;--R:#ff4b1f;--M:#22e6a0;
  --sans:"SF Pro Display",system-ui,-apple-system,"Segoe UI Variable Display","Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
  --mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
  --mx:36px;--top:66px;--bot:28px;--cf:var(--P);--cbg:var(--K);
  position:relative;width:100%;max-width:728px;height:580px;border-radius:24px;overflow:hidden;background:var(--K);color:var(--P);
  font-family:var(--sans);container-type:size;isolation:isolate;-webkit-font-smoothing:antialiased;user-select:none;-webkit-user-select:none;
  touch-action:pan-y;cursor:pointer;outline:1px solid rgba(128,128,128,.24);outline-offset:-1px;-webkit-tap-highlight-color:transparent;
  transition:background-color .7s cubic-bezier(.22,1,.36,1)
}
.stage.snap{transition:none}
@media (max-width:560px){.stage{height:600px;border-radius:20px;--mx:20px;--top:60px;--bot:22px}}
.stage:focus-visible{outline:2px solid var(--U);outline-offset:2px}
.stage *{box-sizing:border-box}
.stage button{font-family:inherit}
.stage button:focus-visible{outline:2px solid currentColor;outline-offset:2px}
.fx{position:absolute;inset:0;width:100%;height:100%;z-index:1;pointer-events:none}
.scenes{position:absolute;inset:0;z-index:2}
/* Scenes are transparent and the stage colour eases between them. A scene change is a depth handoff: the outgoing
   scene glides along a shared vector and recedes, the incoming one arrives from the opposite side and settles.
   A canvas under the type draws motion only where motion is the point: the warp, the relay stream, the peak flock. */
.scene{position:absolute;inset:0;overflow:hidden;color:var(--fg);--in:.14s;animation:sIn .66s cubic-bezier(.22,1,.36,1) .06s both}
.scene.first,.scene.settled{--in:0s;animation:none}
.scene.cutin{animation:none}
.scene.out{animation:sOut .34s cubic-bezier(.55,0,.9,.4) both;pointer-events:none;z-index:1}
.scene.on{z-index:2}
@keyframes sIn{from{opacity:0;transform:translate(calc(var(--vx,-44px) * -1),calc(var(--vy,0px) * -1)) scale(1.035)}to{opacity:1;transform:none}}
@keyframes sOut{to{opacity:0;transform:translate(var(--vx,-44px),var(--vy,0px)) scale(.955)}}
/* the one hard entrance: a diagonal sweep clears the outgoing scene, and the warp is already at full speed behind it */
.scene.swept{animation:swOut .56s cubic-bezier(.7,0,.2,1) both;pointer-events:none;z-index:1}
@keyframes swOut{from{clip-path:polygon(0 0,100% 0,100% 100%,-30% 100%)}to{clip-path:polygon(130% 0,130% 0,130% 100%,100% 100%)}}
.scene>.c{position:absolute;inset:var(--top) var(--mx) var(--bot);z-index:2;display:flex;flex-direction:column;min-height:0}

/* chrome */
.chrome{position:absolute;left:0;right:0;top:0;z-index:20;padding:8px 14px 0;color:var(--cf);pointer-events:none;transition:opacity .16s,color .45s cubic-bezier(.22,1,.36,1) .08s}
.holding .chrome{opacity:0}
.snap .chrome,.snap .chrome *{transition:none}
.bars{display:flex;gap:4px;pointer-events:auto}
.bars button{flex:1;height:17px;padding:7px 0;background:none;border:0;cursor:pointer;color:inherit}
.bars i{display:block;height:3px;border-radius:2px;background:color-mix(in srgb,currentColor 26%,transparent);overflow:hidden}
.bars b{display:block;height:100%;background:currentColor;transform-origin:left;transform:scaleX(0)}
.top{display:flex;justify-content:space-between;align-items:center;margin-top:1px}
.brand{font-size:12.5px;font-weight:800;letter-spacing:-.012em}
.lead{display:flex;align-items:center;gap:12px;min-width:0}
/* the scene behind one of the card's traits says so, so the card at the end is made of things already seen */
.trt{display:flex;align-items:center;gap:7px;font-size:12px;font-weight:700;letter-spacing:-.01em;white-space:nowrap}
.trt[hidden]{display:none}
.trt b{font-weight:800;border:2px solid currentColor;border-radius:999px;padding:2px 9px 3px;line-height:1.2}
.trt.live{animation:trIn .5s cubic-bezier(.2,.9,.3,1.2) 2.7s both}
@keyframes trIn{from{opacity:0;transform:translateX(-8px)}to{opacity:1;transform:none}}
@container (max-width:560px){.chrome.tr .brand{display:none}}
.brand em{font-style:normal;font-weight:700;opacity:.7;margin-left:8px}
.tb{display:flex;gap:6px}
.ib::after{content:"";position:absolute;inset:-7px}
.ib{position:relative;pointer-events:auto;width:30px;height:30px;border-radius:50%;border:2px solid currentColor;background:transparent;color:inherit;display:grid;place-items:center;cursor:pointer;padding:0;transition:transform .12s}
.ib:active{transform:scale(.92)}
.ib[hidden]{display:none}
.ib svg{width:13px;height:13px}
.ib{transition:transform .12s,background-color .3s,color .3s}
.ib[aria-pressed="true"]{background:var(--cf);color:var(--cbg)}

/* type */
.h{font-weight:800;font-size:clamp(27px,min(8cqw,10.2cqh),58px);letter-spacing:-.024em;line-height:.98;margin:0}
.h.sm{font-size:clamp(22px,min(5.6cqw,7.4cqh),42px)}
.n{font-weight:900;letter-spacing:-.038em;line-height:.84;font-variant-numeric:tabular-nums;white-space:nowrap;display:block}
.n.mega{font-size:min(35cqw,44cqh)}
.n.hero{font-size:min(23cqw,29cqh)}
.s{font-size:clamp(14.5px,2.3cqw,17px);line-height:1.32;font-weight:600;letter-spacing:-.012em;margin:0;max-width:40ch}
.s b{font-weight:800}
.lb{font-size:12.5px;font-weight:700;letter-spacing:-.008em;line-height:1.25;margin:0}
.chip{display:inline-flex;align-items:center;font-size:12.5px;font-weight:700;letter-spacing:-.012em;line-height:1;padding:7px 11px;border-radius:99px;border:2px solid currentColor;white-space:nowrap}
.chip.f{background:var(--fg);color:var(--bg);border-color:var(--fg)}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.ac{color:var(--ac)}
.grow{flex:1;min-height:0}
.ln{display:block;overflow:hidden;padding:.07em .08em .12em 0;margin:-.07em 0 -.12em}
.ln>span{display:inline-block}
.ch{display:inline-block}
.priv{background:currentColor;border-radius:2px;letter-spacing:-.1em;user-select:none}
.seg{display:inline-flex;border:2px solid currentColor;border-radius:99px;padding:2px;gap:2px;align-self:flex-start}
.seg button{font-size:12.5px;font-weight:700;letter-spacing:-.012em;color:inherit;background:none;border:0;border-radius:99px;padding:8px 12px;cursor:pointer;white-space:nowrap;transition:transform .12s}
.seg button:active{transform:scale(.96)}
.seg button[aria-pressed="true"]{background:var(--fg);color:var(--bg)}

/* choreography primitives */
.a{animation-name:var(--k,up);animation-duration:var(--t,.7s);animation-timing-function:var(--e,cubic-bezier(.2,.9,.25,1.08));animation-delay:calc(var(--d,0s) + var(--in,0s));animation-fill-mode:both}
.settled .a{animation-delay:-9s!important}
.paused .scene,.paused .scene *{animation-play-state:paused!important}
@keyframes up{from{transform:translateY(112%);visibility:hidden}to{transform:none}}
@keyframes slam{0%{transform:translateY(120%) rotate(9deg);visibility:hidden}68%{transform:translateY(-5%) rotate(-1.5deg)}100%{transform:none}}
@keyframes fromL{from{transform:translateX(-110%)}to{transform:none}}
@keyframes fade{from{opacity:0}to{opacity:1}}
@keyframes pop{0%{transform:scale(0)}70%{transform:scale(1.14)}100%{transform:scale(1)}}
@keyframes grow{from{transform:scaleX(0)}to{transform:scaleX(1)}}
@keyframes rise{from{transform:scaleY(0)}to{transform:none}}
@keyframes wipe{from{clip-path:inset(0 100% 0 0)}to{clip-path:inset(0 0 0 0)}}
@keyframes wk{from{opacity:0;transform:translateY(7px)}to{opacity:1;transform:none}}
@keyframes drop{0%{transform:translateY(-260%);visibility:hidden}62%{transform:translateY(0)}78%{transform:translateY(-22%)}100%{transform:none}}
@keyframes zoom{from{transform:scale(2.2);opacity:0}to{transform:none;opacity:1}}
@keyframes mq{to{transform:translateX(-50%)}}
@keyframes odo{from{transform:translateY(0)}to{transform:translateY(calc(var(--n) * -5%))}}
@keyframes gOut{to{opacity:0;transform:translateY(-22px);visibility:hidden}}
@keyframes inout{0%{opacity:0;transform:translate(-50%,-50%) scale(.94)}12%{opacity:1;transform:translate(-50%,-50%)}82%{opacity:1;transform:translate(-50%,-50%)}100%{opacity:0;transform:translate(-50%,-50%) scale(1.04)}}

/* stat strip: the audited numbers get display type, never a footnote */
.strip{display:grid;grid-template-columns:repeat(var(--sn,4),minmax(0,1fr));gap:10px 14px;border-top:3px solid currentColor;padding-top:10px;margin-top:auto;flex:none}
.strip b{display:block;font-weight:900;font-size:clamp(20px,4.6cqw,31px);letter-spacing:-.034em;line-height:1;white-space:nowrap}
.strip span{font-size:12px;font-weight:600;line-height:1.2;display:block;margin-top:3px}
.kick{font-size:12.5px;font-weight:800;letter-spacing:-.008em;line-height:1;margin:0 0 8px}
.lnote{margin-top:10px}
@container (max-width:560px){.strip.w2{grid-template-columns:repeat(2,minmax(0,1fr))}.strip b{font-size:clamp(19px,5.6cqw,24px)}.strip span{font-size:11.5px}}

/* 0 cover */
.s-cover .band{position:absolute;left:-12%;width:124%;overflow:hidden;white-space:nowrap;font-weight:900;letter-spacing:-.024em;line-height:1;padding:.22em 0;z-index:2}
.s-cover .band>div{display:inline-block;animation:mq 26s linear infinite}
.s-cover .b1{top:17%;background:var(--V);color:var(--K);transform:rotate(-4deg);font-size:38px}
.s-cover .b2{top:74%;background:var(--K);color:var(--P);transform:rotate(3deg);font-size:21px}
.s-cover .yr{position:absolute;left:var(--mx);right:var(--mx);top:47%;transform:translateY(-50%);z-index:1;text-align:center;color:var(--V);font-size:min(40cqw,52cqh);letter-spacing:-.046em}
.s-cover .yr .ln{padding:.07em .04em .12em}
.s-cover .ft{position:absolute;left:var(--mx);right:var(--mx);bottom:var(--bot);z-index:2;display:flex;justify-content:space-between;align-items:flex-end;gap:14px}
.s-cover .ft .lb{white-space:nowrap;flex:none;animation:wait 1.8s ease-in-out 2.4s infinite}
@keyframes wait{0%,100%{opacity:1}50%{opacity:.4}}
.s-cover .ft .h{max-width:16ch}
@container (max-width:560px){.s-cover .b1{font-size:26px;top:16%}.s-cover .b2{font-size:16px;top:67%}.s-cover .yr{top:43%}}

/* 1 origin */
.s-origin .h{font-size:clamp(27px,min(8cqw,7.4cqh),43px)}
.s-origin .mid{margin-top:6px}
.s-origin .n.mega{font-size:min(30cqw,38cqh);letter-spacing:-.025em}
.s-origin .pre{margin-bottom:6px}
.tl{position:relative;margin-top:8px;flex:none}
.tl .rail{position:relative;height:58px}
.tl .ax{position:absolute;left:0;right:0;bottom:0;height:3px;background:currentColor;transform-origin:left}
.tl .ten{position:absolute;right:0;bottom:3px;height:20px;background:var(--ac);transform-origin:left}
/* one mark per release. Solid: it shipped after you arrived. Hollow: it was already out. */
.tl .ms{position:absolute;bottom:0;width:26px;height:47px;margin-left:-13px;padding:0;border:0;background:none;color:inherit;font:inherit;cursor:pointer;transform-origin:bottom;z-index:3;-webkit-tap-highlight-color:transparent}
.tl .ms i{position:absolute;left:11px;bottom:0;width:4px;height:35px;background:var(--fg)}
.tl .ms i::before{content:"";position:absolute;left:-4px;top:-10px;width:12px;height:12px;box-sizing:border-box;background:var(--fg);transition:transform .14s cubic-bezier(.2,.9,.3,1.3)}
.tl .ms.past i{left:12px;width:2px}
.tl .ms.past i::before{left:-5px;background:var(--bg);border:3px solid var(--fg)}
.tl .ms:hover i::before,.tl .ms:focus-visible i::before,.tl .ms.open i::before{transform:scale(1.3)}
.tl .ms:focus-visible{outline:2px solid var(--fg);outline-offset:2px}
.tl .ms .pop{position:absolute;left:50%;bottom:calc(100% + 7px);--px:-50%;transform:translate(var(--px),5px);background:var(--K);color:var(--P);padding:8px 11px 9px;border-radius:9px;font-size:12px;font-weight:600;letter-spacing:-.01em;line-height:1.3;white-space:nowrap;text-align:left;opacity:0;visibility:hidden;transition:opacity .14s,transform .14s,visibility 0s .14s;pointer-events:none}
.tl .ms .pop b{display:block;font-weight:900;font-size:15px;letter-spacing:-.02em;line-height:1.15}
.tl .ms .pop small{display:block;font-size:11px;font-weight:600}
.tl .ms.l .pop{left:0;--px:0px}
.tl .ms.r .pop{left:auto;right:0;--px:0px}
.tl .ms:hover,.tl .ms:focus-visible,.tl .ms.open{z-index:6}
.tl .ms:hover .pop,.tl .ms:focus-visible .pop,.tl .ms.open .pop{opacity:1;visibility:visible;transform:translate(var(--px),0);transition-delay:0s}
/* once the marks are up their heads nudge in turn, which says they can be pressed. No fill mode: a filled end state
   would out-rank :hover and .open, the trap the card flip fell into. */
.tl .ms i::before{animation:nudge .5s ease calc(3.4s + var(--i,0) * .11s)}
.settled .tl .ms i::before,.tl.used .ms i::before{animation:none}
@keyframes nudge{40%{transform:scale(1.45)}}
.tl .mos{position:relative;height:16px;margin-top:5px}
.tl .mo{position:absolute;top:0;font-size:11px;font-weight:700;letter-spacing:-.01em;line-height:16px}
.tl .you{position:absolute;bottom:0;margin-left:-2px;width:4px;height:58px;background:var(--fg);z-index:4;pointer-events:none}
.tl .you b{position:absolute;left:-7px;top:-6px;width:18px;height:18px;background:var(--ac);border:3px solid var(--fg)}
.tl .you span{position:absolute;left:18px;top:-7px;font-size:12px;font-weight:800;white-space:nowrap}
.tl .you.r span{left:auto;right:18px}
.capr{display:flex;justify-content:space-between;align-items:baseline;gap:14px;margin-top:12px}
.capr .cap{margin-top:0}
.capr .tip{margin:0;font-size:12px;font-weight:700;letter-spacing:-.01em;white-space:nowrap;flex:none}
.s-origin .cap{margin-top:12px}
.s-origin .chips{margin-top:12px}
@container (max-width:560px){.tl .mo.x{display:none}.capr{display:block}.capr .tip{margin-top:5px}}

/* 2 rhythm */
.s-rhythm .row{display:flex;align-items:flex-end;gap:16px;margin-top:10px}
.s-rhythm .row .n{color:var(--ac)}
.cal{display:flex;gap:3px;margin-top:auto}
.cal .half{flex:var(--cols);min-width:0}
.cal .grid{display:grid;grid-template-columns:repeat(var(--cols),minmax(0,1fr));gap:3px}
.cal .wk{display:grid;gap:3px}
.cal .wk i{display:block;aspect-ratio:1;background:var(--K)}
.cal .mos{position:relative;height:17px;margin-top:5px;font-size:11px;font-weight:700}
.cal .mos span{position:absolute;top:0}
.s-rhythm .chips{margin-top:12px}
/* the day in 24 bars: runs started in each local hour, the busiest one in the same orange as the busiest day */
.hrs{flex:1 1 0;min-height:84px;max-height:214px;margin-top:auto;padding:16px 0 18px;display:flex;flex-direction:column}
.hb{flex:1;min-height:0;display:flex;align-items:flex-end;gap:3px;padding-top:20px;border-bottom:3px solid currentColor}
.hc{position:relative;flex:1;height:100%;display:flex;align-items:flex-end;min-width:0}
.hc i{display:block;width:100%;background:var(--K);transform-origin:bottom}
.hc i.pk{background:var(--R)}
.hc b{position:absolute;left:50%;transform:translateX(-50%);margin-bottom:6px;font-size:11.5px;font-weight:800;letter-spacing:-.01em;line-height:1;white-space:nowrap}
.hc b.l{left:0;transform:none}.hc b.r{left:auto;right:0;transform:none}
.hx{position:relative;height:16px;margin-top:5px;font-size:11px;font-weight:700}
.hx span{position:absolute;top:0}
.duo .cal{margin-top:0}
.duo .row .n.hero{font-size:min(15cqw,19cqh)}.duo .row{margin-top:6px}
.duo .row+.hrs{padding:10px 0 12px;min-height:110px}
.rv{margin-top:auto;display:flex;flex-direction:column}
.rv .hrs{flex:none;height:var(--rvh,214px);max-height:none;margin:0;padding:6px 0 0}
.s-rhythm .chips{align-items:center}.s-rhythm .chips .seg{margin-right:4px}
.s-rhythm .h{font-size:clamp(27px,min(7.4cqw,9.4cqh),54px)}
.s-ship .n.mega{font-size:min(31cqw,38cqh)}
@container (max-width:560px){.cal{flex-direction:column;gap:10px}.cal .grid,.cal .wk{gap:2px}.s-rhythm .row{gap:12px}}

/* 3 agent time */
.s-time>.c{gap:10px}
.s-time .hook{position:absolute;left:50%;top:50%;z-index:3;background:var(--P);color:var(--K);padding:12px 18px;border-radius:14px;font-weight:800;font-size:clamp(17px,3.3cqw,24px);letter-spacing:-.018em;white-space:nowrap;animation:inout 1.2s ease both calc(.1s + var(--in,0s))}
.settled .hook{display:none}
.s-time .col{max-width:60%;display:flex;flex-direction:column;flex:none}
.s-time .h{font-size:clamp(26px,min(6.4cqw,7.6cqh),44px)}
.s-time .n{color:var(--ac);font-size:min(19cqw,23cqh);margin:6px 0 2px}
.s-time .s{margin-top:8px}
.s-time .seg{margin-top:12px}
.s-time .strip{--sn:3;max-width:60%}
@container (max-width:560px){.s-time .col{max-width:none}.s-time .strip{max-width:none}}

/* 4 tokens */
.odo{display:flex;font-weight:900;letter-spacing:-.034em;font-size:min(10.2cqw,13.5cqh);line-height:1;margin-top:10px;font-variant-numeric:tabular-nums}
.odoD{display:inline-block;height:1em;overflow:hidden;width:.62em;text-align:center}
.odoD>span{display:flex;flex-direction:column;line-height:1}
.odoC{display:inline-block;width:.27em}
.s-tok .big{display:flex;align-items:baseline;gap:.5em;flex-wrap:wrap;margin-top:14px}
.s-tok .big .n{color:var(--ac);font-size:min(17cqw,22cqh)}
.split{height:26px;margin-top:18px;flex:none;display:flex;gap:2px}
.split i{display:block;height:100%;min-width:3px}
.legend{display:grid;grid-template-columns:repeat(5,auto);justify-content:space-between;gap:10px 14px;margin-top:12px}
.legend div{font-size:12px;font-weight:600;letter-spacing:-.01em;line-height:1.25}
.legend b{display:block;font-size:19px;font-weight:900;letter-spacing:-.026em;line-height:1.05}
.legend b::before{content:"";display:inline-block;width:9px;height:9px;background:var(--sc);margin-right:6px;border-radius:1px}
.s-tok .strip{--sn:3}
@container (max-width:560px){.odo{font-size:9.4cqw}.legend{grid-template-columns:repeat(2,1fr);gap:8px 12px}.legend b{font-size:17px}.split{margin-top:14px}}

/* 5 delegation: your count on volt, then the stage eases to blue and theirs takes over */
.s-del .A{position:absolute;inset:var(--top) var(--mx) var(--bot);display:flex;flex-direction:column;justify-content:center}
.s-del .A .n{margin:8px 0}
.s-del .B{position:absolute;inset:var(--top) var(--mx) var(--bot);display:flex;flex-direction:column;color:var(--P)}
.s-del .B .h,.s-del .B .n{max-width:calc(100% - 154px)}
.s-del .B .n{color:var(--V);margin:8px 0 6px}
.ratio{margin-top:auto;padding-top:14px}
.s-del .B .s{margin-top:12px}
.ratio .rb{display:flex;gap:4px;height:56px;transform-origin:left}
.ratio .rb i{display:block;height:100%;background:var(--P);min-width:6px}
.ratio .rb i.y{background:var(--V)}
.ratio .rk{display:flex;justify-content:space-between;gap:12px;margin-top:7px;font-size:12.5px;font-weight:600;letter-spacing:-.01em;line-height:1.2}
.ratio .rk b{font-weight:900}
.s-del .strip{--sn:3;margin-top:16px}
.s-del .stamp{position:absolute;right:0;top:52px;width:138px;height:138px;border-radius:50%;background:var(--R);color:var(--K);display:grid;place-items:center;text-align:center}
.s-del .stamp b{display:block;font-weight:900;font-size:54px;letter-spacing:-.04em;line-height:.9}
.s-del .stamp span{display:block;font-size:11.5px;font-weight:700;line-height:1.1;margin-top:3px}
@container (max-width:560px){.s-tok .big .n{font-size:25.5cqw}.s-del .B .h,.s-del .B .n{max-width:calc(100% - 108px)}.ratio .rb{height:84px}
  .s-del .B .s{max-width:calc(100% - 108px)}.s-del .stamp{width:98px;height:98px;top:38px}.s-del .stamp b{font-size:36px}.s-del .stamp span{font-size:9.5px}}

/* 6 relay */
.node{position:absolute;transform:translate(-50%,-50%);z-index:3;width:var(--nd,92px);height:var(--nd,92px)}
.node .nd{width:100%;height:100%;border-radius:50%;background:var(--K);color:var(--P);display:grid;place-items:center}
.node svg{width:54%;height:54%}
.node p{position:absolute;left:50%;top:calc(100% + 7px);transform:translateX(-50%);margin:0;text-align:center;white-space:nowrap;font-size:12px;font-weight:600;line-height:1.2}
.node p b{display:block;font-size:14px;font-weight:900;letter-spacing:-.02em}
.node.sm{--nd:54px}
.s-relay .chips{margin-top:auto}
.s-relay .h{font-size:clamp(27px,min(8cqw,7.2cqh),42px)}
@container (max-width:560px){.node{--nd:72px}.node.sm{--nd:46px}}

/* 7 peak */
.s-peak .body{display:flex;gap:22px;align-items:flex-end;margin-top:14px}
.s-peak .lft{flex:none;width:38%}
.s-peak .lft .n{color:var(--P)}
.tiles{flex:1;align-self:stretch;min-width:0}
.s-peak .strip{--sn:2;margin-top:14px}
@container (max-width:560px){.s-peak .body{gap:14px}.s-peak .lft{width:44%}}

/* 8 models */
.s-models .hd{display:flex;justify-content:space-between;align-items:flex-end;gap:14px;flex-wrap:wrap}
.rows{margin-top:14px;display:grid}
.rows.few .mrow{grid-template-columns:46px 38px 1fr 104px;gap:14px;padding:18px 0 16px}
.rows.few .rk{font-size:40px}
.rows.few .lg{width:34px;height:34px}
.rows.few .nm,.rows.few .mrow.top .nm{font-size:clamp(24px,6cqw,42px)}
.rows.few .bar{height:14px;margin-top:10px}
.rows.few .v{font-size:14px}
.mrow{display:grid;grid-template-columns:30px 26px 1fr 92px;align-items:center;gap:10px;border-top:2px solid color-mix(in srgb,var(--fg) 30%,transparent);padding:7px 0 6px}
.mrow>div{min-width:0}
.mrow .rk{font-weight:900;font-size:24px;letter-spacing:-.034em;line-height:1}
.mrow .lg{width:22px;height:22px;display:grid;place-items:center}
.mrow .lg svg{width:100%;height:100%}
.mrow .nm{font-weight:800;font-size:clamp(15px,2.9cqw,21px);letter-spacing:-.02em;line-height:1.05;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mrow .bar{height:7px;margin-top:5px}
.mrow .bar i{display:block;height:100%;min-width:3px;transform-origin:left}
.mrow .v{font-size:12.5px;font-weight:700;text-align:right;letter-spacing:-.01em;white-space:nowrap}
.mrow.top .nm{font-size:clamp(19px,3.9cqw,28px)}
.s-models .note{margin-top:auto}
@container (max-width:560px){.mrow{grid-template-columns:22px 20px 1fr 78px;gap:8px}.mrow .rk{font-size:19px}.mrow .lg{width:18px;height:18px}.mrow:nth-child(n+6){display:none}.rows.few .mrow{grid-template-columns:30px 24px 1fr 78px;gap:8px;padding:13px 0 12px}.rows.few .rk{font-size:26px}.rows.few .lg{width:22px;height:22px}.rows.few .nm,.rows.few .mrow.top .nm{font-size:clamp(18px,5.2cqw,26px)}.rows.few .v{font-size:12.5px}}

/* models by month: one stacked column per month, the same provider colours as the rows */
.s-models .rows.ev{flex:1;min-height:0;display:flex;flex-direction:column}
.evo{flex:1;min-height:150px;display:flex;flex-direction:column;padding-bottom:10px}
.ecols{flex:1;min-height:0;display:flex;justify-content:center;gap:14px;padding-top:22px;border-bottom:3px solid currentColor}
.ecol{flex:1;max-width:120px;min-width:0;display:flex;flex-direction:column}
.ebx{position:relative;flex:1;min-height:0}
.estk{position:absolute;left:0;right:0;bottom:0;display:flex;flex-direction:column-reverse;gap:2px;transform-origin:bottom}
.estk i{display:block;min-height:2px}
.ebx b{position:absolute;left:0;right:0;text-align:center;font-size:12.5px;font-weight:800;letter-spacing:-.01em;line-height:1;white-space:nowrap}
.ecol>span{order:2;position:relative;top:9px;height:0;text-align:center;font-size:11.5px;font-weight:700;line-height:1;white-space:nowrap}
.ekey{display:flex;flex-wrap:wrap;gap:6px 16px;margin-top:24px;font-size:12px;font-weight:600;letter-spacing:-.01em;line-height:1.2}
.ekey b{font-weight:800;margin-right:5px}
.ekey b::before{content:"";display:inline-block;width:9px;height:9px;background:var(--sc);margin-right:6px;border-radius:1px}
.evo.many .ecols{gap:6px}
@container (max-width:560px){.ecols{gap:8px}.evo.many .ecols{gap:3px}.ebx b,.evo.many .ecol>span{font-size:10.5px}.evo.many .ebx b{font-size:9.5px;letter-spacing:-.02em}.ekey{gap:5px 12px;font-size:11.5px}}

/* your prompts: the style word, a typical prompt in a bubble, the words you used most */
.vtop{display:flex;gap:24px;align-items:stretch;flex:none}
.vl{flex:none;max-width:54%;min-width:0;display:flex;flex-direction:column}
.s-voice .kick{margin-bottom:4px}
.s-voice .n.word{font-size:min(12.5cqw,15cqh);letter-spacing:-.03em;color:var(--ac);margin:2px 0 8px}
.s-voice .vtop .gx{flex:1 1 0;min-height:0;max-height:176px;margin:0;align-self:stretch;min-width:0}
.s-voice .vtop .gx svg{top:4px;height:calc(100% - 8px)}
.gx .vcur{animation:vblink 1.06s linear calc(var(--d) + var(--in,0s)) 4 backwards}
.settled .gx .vcur{animation:none}
@keyframes vblink{0%,49%{opacity:0}50%,100%{opacity:1}}
.vhd{display:flex;justify-content:space-between;font-size:12px;font-weight:700;letter-spacing:-.01em;line-height:1;margin-top:12px;flex:none}
.s-voice .frows{margin-top:6px;flex:none}
.s-voice .frow{padding:5px 0 4px}.s-voice .frow b{font-size:clamp(15px,2.4cqw,19px)}.s-voice .fbar{height:13px}
.s-voice .frow span.v{min-width:56px}
.s-voice .strip{--sn:3;margin-top:auto;padding-top:10px}
@container (max-height:560px){.s-voice .n.word{font-size:min(11.5cqw,13.5cqh);margin:2px 0 6px}.vhd{margin-top:8px}.s-voice .frow{padding:4px 0 3px}.s-voice .fbar{height:11px}.s-voice .strip{padding-top:8px}}
@container (max-width:560px){.vtop{flex-direction:column;gap:6px}.vl{max-width:none}.s-voice .n.word{font-size:18cqw;margin-bottom:4px}
  .s-voice .vtop .gx{flex:none;height:88px;max-height:88px}.s-voice .frow{padding:4px 0 3px}.s-voice .fbar{height:11px}.vhd{margin-top:8px}.s-voice .strip{padding-top:8px}}

/* 9 shipping */
.s-ship .hdr{display:flex;justify-content:space-between;align-items:flex-start;gap:16px}
.waffle{flex:none;width:min(168px,25cqw);aspect-ratio:1;margin-top:6px;display:grid;grid-template-columns:repeat(10,1fr);gap:3px}
.waffle i{display:block;background:var(--K)}
.waffle i.o{background:none;box-shadow:inset 0 0 0 2px var(--K)}
.s-ship .s{margin-top:10px}
.s-ship .chips{margin-top:10px}
@container (max-width:560px){.waffle{width:104px;gap:2px}.waffle i.o{box-shadow:inset 0 0 0 1.5px var(--K)}}

/* T3 Connect (several devices on one host) or Fleet (linked machines): one chapter, two modes */
.frows{margin-top:14px;display:grid}
.frow{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.5fr) auto;gap:14px;align-items:center;border-top:2px solid currentColor;padding:9px 0 8px}
.frow b{font-weight:900;font-size:clamp(16px,3cqw,22px);letter-spacing:-.022em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:block}
.frow b .ln>span{display:block;overflow:hidden;text-overflow:ellipsis}
.frow b .priv{display:inline-block;max-width:100%;overflow:hidden;vertical-align:bottom;white-space:nowrap}
.frow b small{display:block;overflow:hidden;text-overflow:ellipsis;font-size:11.5px;font-weight:600;letter-spacing:-.005em;margin-top:1px}
.frow .fbar{height:18px}
.frow .fbar i{display:block;height:100%;min-width:4px;background:var(--ac);transform-origin:left}
.frow span.v{font-size:12.5px;font-weight:700;white-space:nowrap;min-width:92px;text-align:right}
.s-link .row{display:flex;align-items:flex-end;gap:16px;margin-top:2px}
.s-link .row .n{color:var(--ac);font-size:min(16cqw,20cqh)}
.s-link .row .s{margin:6px 0 4px}
.s-link .chips{margin-top:auto;padding-top:10px}
.s-craft .frow{grid-template-columns:minmax(0,1.5fr) minmax(0,1fr) auto}
/* chapter graphics: flat drawings in the scene's inks that take the free height and step aside when there is none */
.gx{flex:1 1 0;min-height:0;max-height:224px;position:relative;margin:auto 0}
.gx svg{position:absolute;left:0;top:16px;width:100%;height:calc(100% - 24px);overflow:visible}
.gx .sk{fill:none;stroke:var(--fg)}.gx .sa{fill:none;stroke:var(--ac)}
.gx .gk{fill:var(--fg)}.gx .ga{fill:var(--ac)}.gx .gb{fill:var(--bg)}
.gx .a{transform-box:fill-box;transform-origin:50% 50%}
.gx .ol{transform-origin:0 50%}.gx .ob{transform-origin:50% 100%}.gx .ot{transform-origin:50% 0}
.s-link .gx+.frows{margin-top:0}
.n[data-fit]{max-width:100%}
.frows.dense .frow{padding:6px 0 5px}.frows.dense .fbar{height:14px}
.s-clock .row .n,.s-hands .row .n,.s-craft .row .n{font-size:min(14cqw,18cqh)}
@container (max-width:560px){.s-pocket .row,.s-clock .row,.s-hands .row,.s-craft .row{display:block;margin-top:8px}
  .s-pocket .row .n,.s-clock .row .n,.s-hands .row .n,.s-craft .row .n{font-size:22cqw;margin-bottom:6px}}
@container (max-width:560px){.frow{grid-template-columns:minmax(0,.95fr) minmax(0,1fr) auto;gap:10px}.frow span.v{min-width:0}}

/* 10 b-sides: every audited habit gets its own tile, the two most T3-specific ones lead in volt */
.s-bsides .hd{display:flex;justify-content:space-between;align-items:flex-end;gap:20px}
.s-bsides .hd .s{max-width:34ch;text-align:right}
.s-bsides .hd .h{flex:none;white-space:nowrap}
.bs.few{max-height:calc(var(--rows,3) * 124px)}.bs.few b{font-size:min(7.4cqw,9.4cqh)}
.s-bsides .dot{display:inline-block;width:.17em;height:.17em;margin-left:.05em;background:var(--V)}
.bs{margin-top:12px;display:grid;grid-template-columns:1fr 1fr;grid-auto-rows:1fr;gap:0 26px;flex:1;min-height:0;max-height:calc(var(--rows,5) * 94px)}
.bs>div{display:grid;grid-template-columns:var(--bw,128px) 1fr;align-items:center;gap:12px;border-top:2px solid color-mix(in srgb,var(--fg) 34%,transparent);padding:6px 0;min-height:0}
.bs>div>.ln:first-child{text-align:center;padding-right:0}
.bs b{font-weight:900;font-size:min(5.6cqw,7cqh);letter-spacing:-.034em;line-height:1;color:var(--ac);white-space:nowrap;display:block}
.bs span{font-weight:600;font-size:clamp(13px,2.1cqw,15px);letter-spacing:-.012em;line-height:1.2;display:block}
.bs>div.ft{background:var(--V);color:var(--K);border-top-color:transparent;border-radius:8px;padding:6px 12px;margin:0 -12px 6px}
.bs>div.ft b{color:var(--K)}
@container (max-width:560px){.bs.few b{font-size:9.4cqw}.bs{grid-template-columns:1fr;margin-top:10px}.bs>div{grid-template-columns:var(--bwm,98px) 1fr;gap:10px;padding:4px 0}.bs b{font-size:7.2cqw}.bs>div.ft{margin:0 -8px 4px;padding:4px 8px}.s-bsides .hd .s{display:none}}

/* 11 finale */
.fin{position:absolute;inset:var(--top) var(--mx) var(--bot);z-index:2;display:grid;grid-template-columns:1fr 292px 1fr;align-items:center;gap:30px}
.scene3d{position:relative;width:292px;height:440px;flex:none;perspective:1100px;cursor:pointer;grid-column:2;grid-row:1}
.tilt{position:absolute;inset:0;transform-style:preserve-3d;transform:rotateX(var(--rx,0deg)) rotateY(var(--ry,0deg));transition:transform .5s cubic-bezier(.2,.8,.2,1);animation:idle 7s ease-in-out infinite}
.tilt.live{transition:none;animation:none}
@keyframes idle{0%,100%{transform:rotateY(-5deg) rotateX(2deg)}50%{transform:rotateY(5deg) rotateX(-2deg)}}
/* The deal-in lives on its own wrapper. On the card itself its filled end state (transform:none) out-ranked
   .card.flip in the cascade, and the card could not be flipped after a live entrance. */
.deal{position:absolute;inset:0;transform-style:preserve-3d;pointer-events:none;animation:dealIn 1.1s cubic-bezier(.2,.85,.2,1) .15s both}
.settled .deal{animation:none}
.card{position:absolute;inset:0;transform-style:preserve-3d;transition:transform .8s cubic-bezier(.3,1.2,.4,1)}
@keyframes dealIn{from{transform:translateY(64%) rotateZ(9deg) rotateY(-70deg);opacity:0}35%{opacity:1}to{transform:none;opacity:1}}
.card.flip{transform:rotateY(180deg)}
.face{position:absolute;inset:0;border-radius:18px;backface-visibility:hidden;-webkit-backface-visibility:hidden;overflow:hidden;background:var(--rim);padding:3px;box-shadow:0 26px 50px -22px rgba(0,0,0,.75)}
.face>.in{position:relative;height:100%;border-radius:15px;background:var(--cb);color:var(--ct);padding:11px 14px 11px;display:flex;flex-direction:column}
.front{transform:translateZ(.5px)}
.back{transform:rotateY(180deg) translateZ(.5px)}
/* Taps must land on the face that is showing. The tilt and card boxes share a plane with the faces, and coplanar 3D
   boxes can out-rank the visible face in hit testing, so the containers are click-through, the faces sit half a pixel
   proud of them, and the face turned away takes no taps. */
.tilt,.card{pointer-events:none}
.face{pointer-events:auto}
.card.flip .front,.card:not(.flip) .back{pointer-events:none}
.crow{display:flex;justify-content:space-between;align-items:center;font-size:11px;font-weight:800;letter-spacing:-.01em}
.crow span{font-family:var(--mono);font-size:10px;font-weight:600;letter-spacing:.02em}
.art{position:relative;height:132px;border-radius:10px;overflow:hidden;background:var(--art);margin-top:7px;flex:none}
.art svg{position:absolute;inset:0;width:100%;height:100%;z-index:1}
.art .yr{position:absolute;right:-8px;bottom:-22px;font-weight:900;font-size:150px;letter-spacing:-.06em;line-height:.8;color:var(--yr)}
.art .sheen{position:absolute;inset:0;background:linear-gradient(105deg,transparent 30%,rgba(255,255,255,.55) 46%,transparent 60%);background-size:260% 100%;background-position:var(--sp,120%) 0;mix-blend-mode:soft-light;pointer-events:none;z-index:2}
.ptitle{font-weight:900;font-size:24px;letter-spacing:-.026em;line-height:.96;margin:8px 0 0}
.pclass{display:flex;align-items:center;gap:5px;margin-top:6px;font-size:10.5px;font-weight:800;letter-spacing:-.005em}
.pclass span{border:1.5px solid currentColor;border-radius:99px;padding:3px 7px 3px;line-height:1}
.pclass span:first-child{background:var(--ca);color:var(--cat);border-color:var(--ca)}
.pips{margin-left:auto;display:flex;gap:3px}
.pips i{width:7px;height:7px;background:currentColor;opacity:.22}
.pips i.on{opacity:1}
.u2{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px;border-top:2px solid currentColor;padding-top:7px}
.u2 b{display:block;font-weight:900;font-size:28px;letter-spacing:-.038em;line-height:.95}
.u2 span,.f3 span{display:block;font-size:10.5px;font-weight:600;letter-spacing:-.005em;line-height:1.15;margin-top:2px}
.f3{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:7px;border-top:1.5px solid color-mix(in srgb,currentColor 35%,transparent);padding-top:7px}
.f3 b{display:block;font-weight:900;font-size:19px;letter-spacing:-.032em;line-height:1}
.bdg{display:flex;flex-wrap:wrap;gap:4px;margin-top:auto;padding-top:6px}
.bdg span{font-size:9.5px;font-weight:800;letter-spacing:.01em;line-height:1;padding:4px 6px 3px;background:color-mix(in srgb,var(--ct) 12%,transparent);border-radius:3px;white-space:nowrap}
.cfoot{display:flex;justify-content:space-between;align-items:center;margin-top:7px;font-size:10.5px;font-weight:700;flex:none}
.lgs{display:flex;gap:8px;align-items:center}
.lgs svg{width:15px;height:15px;display:block}
.card[data-mono] .lgs svg,.card[data-mono] .lgs svg *{fill:var(--ct)!important;color:var(--ct)}
/* side B */
.back .in{padding:15px 15px 13px}
.bh{display:flex;justify-content:space-between;align-items:baseline;border-bottom:2px solid currentColor;padding-bottom:7px}
.bh b{font-weight:900;font-size:22px;letter-spacing:-.028em;line-height:1}
.bh span{font-size:11px;font-weight:700}
.trk{display:grid;grid-template-columns:22px 1fr auto;gap:7px;align-items:baseline;border-bottom:1.5px solid color-mix(in srgb,currentColor 28%,transparent);padding:7px 0 6px}
.trk i{font-style:normal;font-family:var(--mono);font-size:9.5px}
.trk b{font-weight:800;font-size:13.5px;letter-spacing:-.018em;line-height:1.1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.trk span{font-size:10.5px;font-weight:700;white-space:nowrap}
.read{font-size:12.5px;font-weight:800;letter-spacing:-.02em;line-height:1.25;margin:10px 0 0}
.cred{font-size:11.5px;line-height:1.38;font-weight:500;margin:6px 0 0}
.prod{margin:12px 0 0;font-size:10.5px;font-weight:600;line-height:1.1}
.prod b{display:block;font-weight:900;font-size:27px;letter-spacing:-.03em;line-height:1;margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cred b{font-weight:800}
.adv{align-self:flex-start;margin-top:10px;background:#fff;color:#000;border:2px solid #000;padding:4px 7px 3px;font-weight:900;font-size:10px;line-height:1;text-align:center;letter-spacing:.03em;text-transform:uppercase}
.adv small{display:block;font-size:7.5px;border-top:1.5px solid #000;margin-top:3px;padding-top:3px;letter-spacing:.02em}
.liner{display:flex;gap:16px;align-items:flex-end;margin-top:auto;padding-bottom:11px}
.liner b{display:block;font-weight:900;font-size:19px;letter-spacing:-.032em;line-height:1;white-space:nowrap}
.liner span{display:block;font-size:10.5px;font-weight:600;line-height:1.15;margin-top:2px;white-space:nowrap}
.liner .adv{margin:0 0 0 auto;transform:rotate(-3deg)}
.liner+.blend{margin-top:0}
.blend{margin-top:auto;border-top:2px solid currentColor;padding-top:8px;display:grid;grid-template-columns:1fr auto;gap:4px 8px;align-items:center}
.blend p{grid-column:1/-1;margin:0;font-size:10.5px;font-weight:700}
.blend code{font-family:var(--mono);font-size:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;user-select:all;-webkit-user-select:all}
.btn{font-size:12.5px;font-weight:800;letter-spacing:-.012em;border-radius:99px;border:2px solid currentColor;background:transparent;color:inherit;padding:8px 13px;cursor:pointer;white-space:nowrap;transition:transform .12s}
.btn:active{transform:scale(.96)}
.btn.f{background:var(--P);color:var(--K);border-color:var(--P)}
.btn.xs{font-size:10.5px;padding:4px 9px;border-width:1.5px}
.side{display:flex;flex-direction:column;cursor:default;min-width:0}
.side.l{grid-column:1;grid-row:1;align-items:flex-end;text-align:right}
.side.l .lb{text-wrap:balance}
.side.r{grid-column:3;grid-row:1;align-items:flex-start}
.side .h{font-size:40px;margin-top:8px}
.side .s{font-size:14px;margin-top:10px;max-width:18ch}
.side .acts{display:flex;flex-direction:column;gap:8px;align-items:flex-start}
.side .hint{font-size:11.5px;font-weight:600;opacity:.7;margin-top:14px;line-height:1.3;max-width:17ch}
@container (max-width:560px){
  .fin{display:block}
  .scene3d{margin:0 auto;top:-4px}
  .side.l{display:none}
  .side.r{position:absolute;left:0;right:0;bottom:0;flex-direction:row;align-items:center;justify-content:center;gap:10px;margin:0}
  .side .hint{display:none}
  .side .acts{flex-direction:row}
}
@container (max-height:590px) and (max-width:560px){.scene3d{transform:scale(.94);transform-origin:top center}}
@container (max-height:555px) and (max-width:560px){.scene3d{transform:scale(.84);transform-origin:top center}}
@container (max-height:520px){
  .s-origin .n.mega{font-size:min(24cqw,28cqh)}
  .s-origin .mid{margin-top:8px}
  .s-origin .pre{margin-bottom:2px}
  .duo .row+.hrs{min-height:70px;padding:6px 0 8px}
  .s-rhythm .chips{margin-top:6px}
  .rows{margin-top:8px}
  .mrow{padding:4px 0 4px}
  .mrow.top .nm{font-size:clamp(17px,3.2cqw,23px)}
  .s-link .frows{margin-top:8px}
  .s-link .frow{padding:6px 0 5px}
  .s-link .chips{padding-top:6px}
  .s-ship .n.mega{font-size:min(25cqw,30cqh)}
  .s-ship .s,.s-ship .chips{margin-top:6px}
}

/* toast + png sheet */
.toast{position:absolute;left:50%;bottom:18px;z-index:30;transform:translate(-50%,20px);opacity:0;background:var(--P);color:var(--K);font-size:12.5px;font-weight:700;padding:9px 14px;border-radius:99px;pointer-events:none;transition:transform .25s cubic-bezier(.2,.9,.3,1.2),opacity .2s;white-space:nowrap;max-width:92%;overflow:hidden;text-overflow:ellipsis}
.toast.show{transform:translate(-50%,0);opacity:1}
.stage.at-card .toast{bottom:auto;top:52px;transform:translate(-50%,-16px)}
.stage.at-card .toast.show{transform:translate(-50%,0)}
.sheet{position:absolute;inset:0;z-index:40;background:rgba(12,12,12,.94);color:var(--P);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;padding:22px;cursor:default}
.sheet[hidden]{display:none}
.sheet img{max-height:72%;max-width:80%;border-radius:10px;box-shadow:0 0 0 1px rgba(255,255,255,.2);-webkit-user-select:auto;user-select:auto}
.sheet p{margin:0;font-size:13px;font-weight:600;text-align:center;max-width:40ch;line-height:1.35}

@media (prefers-reduced-motion:reduce){.scene{animation:none!important}.stage{transition:none}.s-cover .band>div,.s-cover .ft .lb,.tilt,.deal,.tl .ms i::before,.trt{animation:none!important}}
</style>
</head>
<body>
<div class="wr">
  <div class="stage" id="stage" tabindex="0" role="region" aria-roledescription="story" aria-label="t3wrapped __YEAR__">
    <div class="scenes" id="scenes"></div>
    <div class="chrome">
      <div class="bars" id="bars" role="tablist" aria-label="Scenes"></div>
      <div class="top">
        <div class="lead"><div class="brand">t3wrapped</div><div class="trt" id="trt" hidden></div></div>
        <div class="tb">
          <button class="ib" id="rp" aria-label="Replay from the start" title="Replay" hidden><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M3 8a5 5 0 1 0 1.5-3.5"/><path d="M3 2.2V5h2.8"/></svg></button>
          <button class="ib" id="sh" aria-label="Share this slide as a PNG" title="Share slide" hidden><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M8 10.5V2.5"/><path d="M4.8 5.4 8 2.2l3.2 3.2"/><path d="M3 10v2.5a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1V10"/></svg></button>
          <button class="ib" id="sf" aria-label="Safe to share: hide project and thread names" aria-pressed="false" title="Safe to share"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M8 1.6 13.4 3.6v4.1c0 3.2-2.2 5.5-5.4 6.7-3.2-1.2-5.4-3.5-5.4-6.7V3.6z"/></svg></button>
          <button class="ib" id="pp" aria-label="Pause" title="Pause"><svg viewBox="0 0 16 16" fill="currentColor" id="ppi"><rect x="3.2" y="2.5" width="3.2" height="11" rx="1"/><rect x="9.6" y="2.5" width="3.2" height="11" rx="1"/></svg></button>
        </div>
      </div>
    </div>
    <div class="toast" id="toast" role="status" aria-live="polite"></div>
    <div class="sheet" id="sheet" hidden data-nonav>
      <img id="sheetImg" alt="Your t3wrapped __YEAR__ card as a PNG">
      <p id="sheetMsg"></p>
      <button class="btn f" id="sheetClose" type="button">Close</button>
    </div>
  </div>
</div>

<script>
(function(){
"use strict";
var ICONS={"Claude":"<svg viewBox=\"0 0 256 257\" fill=\"#d97757\" aria-hidden=\"true\"><path d=\"m50.228 170.321 50.357-28.257.843-2.463-.843-1.361h-2.462l-8.426-.518-28.775-.778-24.952-1.037-24.175-1.296-6.092-1.297L0 125.796l.583-3.759 5.12-3.434 7.324.648 16.202 1.101 24.304 1.685 17.629 1.037 26.118 2.722h4.148l.583-1.685-1.426-1.037-1.101-1.037-25.147-17.045-27.22-18.017-14.258-10.37-7.713-5.25-3.888-4.925-1.685-10.758 7-7.713 9.397.649 2.398.648 9.527 7.323 20.35 15.75L94.817 91.9l3.889 3.24 1.555-1.102.195-.777-1.75-2.917-14.453-26.118-15.425-26.572-6.87-11.018-1.814-6.61c-.648-2.723-1.102-4.991-1.102-7.778l7.972-10.823L71.42 0 82.05 1.426l4.472 3.888 6.61 15.101 10.694 23.786 16.591 32.34 4.861 9.592 2.592 8.879.973 2.722h1.685v-1.556l1.36-18.211 2.528-22.36 2.463-28.776.843-8.1 4.018-9.722 7.971-5.25 6.222 2.981 5.12 7.324-.713 4.73-3.046 19.768-5.962 30.98-3.889 20.739h2.268l2.593-2.593 10.499-13.934 17.628-22.036 7.778-8.749 9.073-9.657 5.833-4.601h11.018l8.1 12.055-3.628 12.443-11.342 14.388-9.398 12.184-13.48 18.147-8.426 14.518.778 1.166 2.01-.194 30.46-6.481 16.462-2.982 19.637-3.37 8.88 4.148.971 4.213-3.5 8.62-20.998 5.184-24.628 4.926-36.682 8.685-.454.324.519.648 16.526 1.555 7.065.389h17.304l32.21 2.398 8.426 5.574 5.055 6.805-.843 5.184-12.962 6.611-17.498-4.148-40.83-9.721-14-3.5h-1.944v1.167l11.666 11.406 21.387 19.314 26.767 24.887 1.36 6.157-3.434 4.86-3.63-.518-23.526-17.693-9.073-7.972-20.545-17.304h-1.36v1.814l4.73 6.935 25.017 37.59 1.296 11.536-1.814 3.76-6.481 2.268-7.13-1.297-14.647-20.544-15.1-23.138-12.185-20.739-1.49.843-7.194 77.448-3.37 3.953-7.778 2.981-6.48-4.925-3.436-7.972 3.435-15.749 4.148-20.544 3.37-16.333 3.046-20.285 1.815-6.74-.13-.454-1.49.194-15.295 20.999-23.267 31.433-18.406 19.702-4.407 1.75-7.648-3.954.713-7.064 4.277-6.286 25.47-32.405 15.36-20.092 9.917-11.6-.065-1.686h-.583L44.07 198.125l-12.055 1.555-5.185-4.86.648-7.972 2.463-2.593 20.35-13.999-.064.065Z\"/><\/svg>","Codex":"<svg viewBox=\"100 100 411 411\" fill=\"currentColor\" aria-hidden=\"true\"><path fill-rule=\"evenodd\" clip-rule=\"evenodd\" d=\"M252.794 108.802C289.191 99.0484 326.265 110.305 351.148 135.135C385.113 126.072 422.85 134.862 449.492 161.505C476.136 188.149 484.925 225.888 475.862 259.85V259.854C500.696 284.735 511.95 321.81 502.198 358.207C492.447 394.602 464.161 421.084 430.215 430.217C421.083 464.162 394.603 492.448 358.206 502.199C321.812 511.951 284.734 500.693 259.852 475.864C225.887 484.927 188.15 476.137 161.507 449.495C134.864 422.851 126.073 385.111 135.136 351.149C110.304 326.266 99.0496 289.192 108.801 252.795C118.552 216.4 146.84 189.918 180.784 180.785C189.917 146.841 216.396 118.553 252.794 108.802ZM374.292 407.145C374.292 411.271 372.092 415.086 368.517 417.148L283.723 466.102C302.487 480.585 327.555 486.459 352.217 479.852C386.997 470.532 410.068 439.312 410.555 405.006V317.717C410.555 315.08 409.125 312.621 406.843 311.303L374.292 292.509V407.145ZM251.868 415.897C248.296 417.959 243.893 417.959 240.317 415.897L155.526 366.942C152.366 390.436 159.811 415.08 177.866 433.136H177.863C203.325 458.594 241.896 462.962 271.85 446.232L347.449 402.586C349.735 401.268 351.148 398.8 351.148 396.163V358.579L251.868 415.897ZM368.602 220.628C366.319 219.309 363.474 219.318 361.191 220.637L328.641 239.431L427.921 296.749C431.496 298.811 433.697 302.627 433.697 306.752V404.661C455.622 395.654 473.244 376.881 479.851 352.218C489.169 317.442 473.668 281.85 444.201 264.274L368.602 220.628ZM177.303 206.34C155.377 215.348 137.756 234.122 131.148 258.783C121.832 293.561 137.331 329.153 166.799 346.727L242.398 390.373C244.68 391.692 247.525 391.684 249.807 390.366L282.357 371.572L183.078 314.253C179.504 312.189 177.303 308.375 177.303 304.251V206.34ZM259.849 279.145V331.858L305.5 358.213L351.15 331.858V279.145L305.5 252.789L259.849 279.145ZM327.276 144.9C308.512 130.418 283.445 124.543 258.782 131.15C224.002 140.471 200.931 171.691 200.445 205.995V293.286C200.445 295.923 201.875 298.381 204.158 299.7L236.707 318.493V203.856C236.707 199.731 238.909 195.916 242.483 193.853L327.276 144.9ZM433.137 177.867C407.675 152.407 369.103 148.038 339.149 164.769L263.55 208.415C261.265 209.734 259.852 212.202 259.852 214.838V252.423L359.132 195.105C362.703 193.041 367.108 193.041 370.682 195.105L455.473 244.06C458.635 220.567 451.189 195.922 433.135 177.867H433.137Z\"/><\/svg>","Cursor":"<svg viewBox=\"0 0 466.73 532.09\" fill=\"currentColor\" aria-hidden=\"true\"><path d=\"M457.43,125.94L244.42,2.96c-6.84-3.95-15.28-3.95-22.12,0L9.3,125.94c-5.75,3.32-9.3,9.46-9.3,16.11v247.99c0,6.65,3.55,12.79,9.3,16.11l213.01,122.98c6.84,3.95,15.28,3.95,22.12,0l213.01-122.98c5.75-3.32,9.3-9.46,9.3-16.11v-247.99c0-6.65-3.55-12.79-9.3-16.11h-.01ZM444.05,151.99l-205.63,356.16c-1.39,2.4-5.06,1.42-5.06-1.36v-233.21c0-4.66-2.49-8.97-6.53-11.31L24.87,145.67c-2.4-1.39-1.42-5.06,1.36-5.06h411.26c5.84,0,9.49,6.33,6.57,11.39h-.01Z\"/><\/svg>","Antigravity":"<svg viewBox=\"0 0 24 24\" fill=\"none\" aria-hidden=\"true\"><defs><linearGradient id=\"agGrad\" x1=\"2\" y1=\"22\" x2=\"22\" y2=\"2\" gradientUnits=\"userSpaceOnUse\"><stop offset=\"0%\" stop-color=\"#3b82f6\"/><stop offset=\"55%\" stop-color=\"#10b981\"/><stop offset=\"100%\" stop-color=\"#c5f82a\"/><\/linearGradient><\/defs><path d=\"M12 2.2C12.8 7.5 16.5 11.2 21.8 12C16.5 12.8 12.8 16.5 12 21.8C11.2 16.5 7.5 12.8 2.2 12C7.5 11.2 11.2 7.5 12 2.2Z\" fill=\"url(#agGrad)\"/><\/svg>","OpenCode":"<svg viewBox=\"0 0 32 40\" fill=\"currentColor\" aria-hidden=\"true\"><path d=\"M24 32H8V16H24V32Z\" opacity=\"0.35\"/><path d=\"M24 8H8V32H24V8ZM32 40H0V0H32V40Z\"/><\/svg>"};

/* ---------- data: written by build_wrapped_html.py from wrapped_data.json. D is the reel's view of it, N the validated liner notes. ---------- */
var D=__DATA__,N=__NOTES__;

/* ---------- helpers ---------- */
function $(id){return document.getElementById(id);}
var RM=!!(window.matchMedia&&matchMedia("(prefers-reduced-motion: reduce)").matches);
var stage=$("stage"),scenesEl=$("scenes"),barsEl=$("bars"),pp=$("pp"),ppi=$("ppi"),rp=$("rp"),sh=$("sh"),sf=$("sf"),trt=$("trt"),toastEl=$("toast"),sheet=$("sheet");
function esc(s){return String(s).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];});}
function fmt(n){return Math.round(n).toLocaleString("en-US");}
function B(n,d){d=d==null?1:d;var a=Math.abs(n);return a>=1e12?(n/1e12).toFixed(d===0?1:d)+"T":a>=1e9?(n/1e9).toFixed(d)+"B":a>=1e6?(n/1e6).toFixed(d)+"M":a>=1e3?(n/1e3).toFixed(a>=1e5?0:d)+"K":String(Math.round(n));}
function pl(n,w,ws){return fmt(n)+" "+(Math.round(n)===1?w:(ws||w+"s"));}
function r1(v){return Math.round(v*10)/10;}
function aOrAn(n){var s=String(Math.round(n));return (/^8/.test(s)||(/^(11|18)/.test(s)&&s.length%3===2))?"an":"a";}
function listAnd(a){return a.length>1?a.slice(0,-1).join(", ")+" and "+a[a.length-1]:(a[0]||"");}
function dur(sec){return sec<100?Math.round(sec)+" s":sec<5400?Math.round(sec/60)+" min":r1(sec/3600)+" h";}
function MOB(){return stage.clientWidth<560;}
function icon(n){return ICONS[n]||"";}
function short(m){return String(m).replace(/^Claude /,"");}
var SAFE=false,safeTouched=false;
function priv(s){return SAFE?'<span class="priv" aria-label="hidden">'+"█".repeat(Math.max(4,Math.min(11,String(s).length)))+'</span>':esc(s);}
/* agent-written notes. Safe to share shows the safe variant when the agent wrote one, and drops a private note otherwise */
function note(k){var n=N.slides&&N.slides[k];if(!n)return "";if(SAFE)return n.safeNote||(n.quotesPrivate?"":n.note);return n.note;}
function readLine(){var c=N.cardSubtitle;if(SAFE||!c)return N.redactedCardSubtitle||"";return c.note;}
function L(html,d,k){return '<span class="ln"><span class="a" style="--k:'+(k||"up")+';--d:'+d+'s">'+html+'</span></span>';}
function C(txt,d,step){var s="",i=0;String(txt).split("").forEach(function(c){s+=c===" "?" ":'<span class="ch a" style="--k:slam;--d:'+(d+i*(step||.05)).toFixed(3)+'s">'+esc(c)+'</span>';i++;});return '<span class="ln">'+s+'</span>';}
function ct(to,at,len,f){return '<span class="ct" data-to="'+to+'" data-at="'+at+'" data-len="'+(len||1100)+'" data-f="'+(f||"int")+'">'+fnum(to,f)+'</span>';}
function fnum(v,f){return f==="d1"?(Math.round(v*10)/10).toFixed(1):fmt(v);}
function chip(html,d,filled){return '<span class="ln"><span class="a" style="--d:'+d+'s"><span class="chip'+(filled?" f":"")+'">'+html+'</span></span></span>';}
function strip(items,d,cls){return items.length?'<div class="strip a'+(cls?" "+cls:"")+'" style="--k:fade;--t:.4s;--d:'+(d-.12).toFixed(2)+'s;--sn:'+items.length+'">'+items.map(function(x,i){return '<div>'+L('<b>'+x[0]+'</b>',d+i*.1)+L('<span>'+x[1]+'</span>',d+.08+i*.1)+'</div>';}).join("")+'</div>':"";}
function rep(x,n){var s="";for(var i=0;i<n;i++)s+=x;return esc(s);}
/* Rhythm: the year as a calendar, and the day as 24 hourly bars (runs started in each local hour) */
function hasHours(){var h=D.rhythm&&D.rhythm.hourly;return !!(h&&h.length===24&&Math.max.apply(null,h)>0);}
function calHTML(hi,d0){d0=d0==null?1.15:d0;var halves=MOB()&&NW>24?[Math.ceil(NW/2),Math.floor(NW/2)]:[NW],c0=0,cal="";
  halves.forEach(function(cols){var g="";
    for(var c=0;c<cols;c++){var col=c0+c,cells="";
      for(var r=0;r<7;r++){var d=START+col*7+r,v=hi.heat[d]||0,q=Math.sqrt(v/hi.mx),pk=v===hi.mx&&v>0,sk=hi.big&&v&&d>=hi.ss&&d<hi.ss+D.streak;
        cells+=d>END?'<i style="visibility:hidden"></i>':'<i style="'+(pk?"background:var(--R)":sk?"background:var(--U);opacity:"+(q<.25?.42:q<.55?.72:1):"opacity:"+(!v?.08:q<.25?.3:q<.55?.58:1))+'"></i>';}
      g+='<div class="wk a" style="--k:wk;--t:.32s;--e:ease-out;--d:'+(d0+col*.022).toFixed(3)+'s">'+cells+'</div>';}
    cal+='<div class="half" style="--cols:'+cols+'"><div class="grid">'+g+'</div><div class="mos">'+months(c0,cols)+'</div></div>';c0+=cols;});
  return '<div class="cal" role="img" aria-label="Calendar of active days">'+cal+'</div>';}
function hourName(h){return (h%12||12)+(h<12?" AM":" PM");}
function hourBars(d0){var h=D.rhythm.hourly,mx=Math.max.apply(null,h),pk=h.indexOf(mx),tk={0:"12a",6:"6a",12:"12p",18:"6p"};
  var bars=h.map(function(v,i){var q=(v/mx*100).toFixed(1),d=(d0+i*.026).toFixed(3);
    return '<div class="hc">'+(i===pk?'<b class="a'+(i>=19?" r":i<=3?" l":"")+'" style="bottom:'+q+'%;--k:fade;--t:.35s;--d:'+(d0+.95).toFixed(2)+'s">'+pl(v,"run")+'</b>':'')+
      '<i class="a'+(i===pk?" pk":"")+'" style="height:'+(v?Math.max(1.5,+q):0)+'%;--k:rise;--t:.55s;--e:cubic-bezier(.2,.9,.25,1.04);--d:'+d+'s"></i></div>';}).join("");
  var ticks=[0,6,12,18].map(function(i){return '<span style="left:'+(i/24*100).toFixed(3)+'%">'+tk[i]+'</span>';}).join("");
  return '<div class="hrs" role="img" aria-label="Runs by hour of day. Busiest hour: '+hourName(pk)+', '+pl(mx,"run")+'.">'+
    '<div class="hb a" style="--k:fade;--t:.3s;--d:'+(d0-.1).toFixed(2)+'s">'+bars+'</div><div class="hx">'+ticks+'</div></div>';}
var CUM=[0,31,59,90,120,151,181,212,243,273,304,334],LEAP=(D.year%4===0&&D.year%100!==0)||D.year%400===0;
function dayIdx(md){var p=md.split("-");return CUM[+p[0]-1]+(+p[1])-1+(LEAP&&+p[0]>2?1:0);}
var START=dayIdx(D.span.start),END=Math.max(START,dayIdx(D.span.end)),SPAN=Math.max(1,END-START),NW=Math.ceil((SPAN+1)/7);
function weekOf(md){return Math.max(0,Math.min(NW-1,Math.floor((dayIdx(md)-START)/7)));}
var MON=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
function months(c0,cols){var s="",last=-9;for(var m=1;m<=12;m++){var md=(m<10?"0":"")+m+"-01",di=dayIdx(md);if(di<START||di>END)continue;var col=Math.floor((di-START)/7);
  if(col<c0||col>=c0+cols||col-last<2)continue;last=col;s+='<span class="mo'+(m%2?"":" x")+'" style="left:'+((col-c0)/cols*100).toFixed(2)+'%">'+MON[m-1]+'</span>';}return s;}
function m1(x){return Math.max(0,Math.min(1,x));}
function hash(i){var v=Math.sin(i*127.1+311.7)*43758.5453;return v-Math.floor(v);}
var HEAT=null;
function heatInfo(){if(HEAT)return HEAT;var heat={},mx=1,ss=0,best=0,run=0,rs=0,d;D.heat.forEach(function(h){var i=dayIdx(h[0]);heat[i]=h[1];if(h[1]>mx)mx=h[1];});
  for(d=START;d<=END;d++){if(heat[d]){if(!run)rs=d;run++;if(run>best){best=run;ss=rs;}}else run=0;}
  return HEAT={heat:heat,mx:mx,ss:ss,big:D.streak>=3};}

/* ---------- the fingerprint: seven T3 Code dimensions scored 0-100 by the extractor; the card is drawn from it ---------- */
var ORDER=["swarm","relay","fleet","pocket","clock","hands","ship"];
var FP=(function(){var f=D.fp||{dims:[],name:"The Solo Act",badges:[],slots:[]},by={};f.dims.forEach(function(x){by[x.k]=x;});
  return {dims:f.dims,sorted:f.dims.slice().sort(function(a,b){return a.rank-b.rank;}),by:by,name:f.name,badges:f.badges||[],slots:f.slots||[]};})();
/* ---------- the card's hero: one signature shape per archetype, drawn identically by the SVG and the PNG ----------
   hero() returns flat primitives in the 258x132 art window: r (rect), c (circle), p (path, z closes it). f fills and
   s strokes with a token (ai, cell or art); a shape with both paints its stroke first, so an art stroke cuts a clean gap.
   The user's numbers only nudge a shape (agents at once, machines, devices, the peak minute); the silhouette stays put. */
function hero(arch){var o=[],i;
  function put(t,a,ex){a.t=t;for(var k in ex)a[k]=ex[k];o.push(a);}
  function R(x,y,w,h,f,ex){put("r",{x:x,y:y,w:w,h:h,f:f},ex);}
  function Ci(cx,cy,r,f,ex){put("c",{cx:cx,cy:cy,r:r,f:f},ex);}
  function P(pts,ex){put("p",{pts:pts},ex);}
  var cl=function(v,a,b){return Math.max(a,Math.min(b,v));};
  if(arch==="swarm"){ /* a conductor bar and the grid it runs: one square per agent at your peak, up to 40 */
    var n=cl(D.peak.n||12,1,40);R(14,30,10,71,"ai");
    for(i=0;i<40;i++)R(34+Math.floor(i/5)*15,30+(i%5)*15,11,11,"cell",{o:i<n?1:.22});}
  else if(arch==="relay"){ /* one provider hands the thread to another */
    Ci(40,66,24,"ai");[76,88,100].forEach(function(cx){P([cx-5,56,cx+1,56,cx+7,66,cx+1,76,cx-5,76,cx+1,66],{f:"cell",z:1});});
    Ci(136,66,22,null,{s:"cell",sw:4});}
  else if(arch==="fleet"){ /* your machines on one line, the host filled */
    var m=cl(D.fleet?D.fleet.machines:D.connect?D.connect.count:3,2,4),last=14+(m-1)*38+15;
    for(i=0;i<m;i++){var mx=14+i*38;P([mx+15,62,mx+15,92],{s:"cell",sw:3});
      if(i)R(mx+1.5,41.5,27,19,null,{s:"cell",sw:3});else R(mx,40,30,22,"ai");}
    P([29,92,last,92],{s:"ai",sw:3});for(i=0;i<m;i++)R(14+i*38+11.5,88.5,7,7,"ai");}
  else if(arch==="connect"){ /* the devices you reached in from, all wired to one host */
    var dv=(D.connect&&D.connect.devices.length?D.connect.devices:[["iPhone","iOS"],["iPad","iOS"],["PC","Windows"]]).slice(0,4);
    var sz=dv.map(function(d){var nm=String(d[0]),os=String(d[1]||"");
      return /ipad|tablet/i.test(nm)?[20,26,3]:/phone|android/i.test(nm)||/ios|android/i.test(os)?[13,24,3]:[28,18,1.5];});
    var tot=sz.reduce(function(a,z){return a+z[1];},0)+8*(sz.length-1),dy=66-tot/2;
    R(18,44,50,32,"ai",{rx:3});R(10,80,66,5,"ai");
    sz.forEach(function(z){var dx=128-z[0]/2;P([68,60,dx,dy+z[1]/2],{s:"cell",sw:2});R(dx,dy,z[0],z[1],"cell",{rx:z[2]});dy+=z[1]+8;});}
  else if(arch==="pocket"){ /* a phone, mid-conversation */
    R(32,10,56,112,null,{s:"cell",sw:4,rx:11});R(50,17,20,5,"cell",{rx:2.5});
    R(40,36,32,12,"ai",{rx:6});R(48,54,32,12,"cell",{rx:6});R(40,72,24,12,"ai",{rx:6});R(48,111,24,3,"cell",{rx:1.5});}
  else if(arch==="clock"){ /* a clock face; the hands show the minute your busiest day peaked */
    var tm=/(\d+):(\d+)/.exec(D.peak.time||""),hh=tm?+tm[1]%12:10,mm=tm?+tm[2]:10,cx=66,cy=66;
    function at(a,r){a=a*Math.PI/180;return [+(cx+Math.sin(a)*r).toFixed(2),+(cy-Math.cos(a)*r).toFixed(2)];}
    Ci(cx,cy,48,null,{s:"cell",sw:4});
    for(i=0;i<12;i++){var q=i%3===0;P(at(i*30,q?35:39).concat(at(i*30,44)),{s:"cell",sw:q?4:2.5});}
    P([cx,cy].concat(at((hh+mm/60)*30,24)),{s:"ai",sw:6});P([cx,cy].concat(at(mm*6,36)),{s:"ai",sw:4});Ci(cx,cy,6,"ai");}
  else if(arch==="hands"){ /* a browser window and the agent's cursor clicking through it */
    R(15.5,19.5,107,83,null,{s:"cell",sw:3,rx:6});P([14,36,124,36],{s:"cell",sw:3});[25,33,41].forEach(function(cx){Ci(cx,27.5,2.5,"cell");});
    R(28,46,64,6,"cell");R(28,56,40,6,"cell",{o:.5});R(28,72,64,16,"cell",{rx:2});
    P([76,80,76,116.8,85.2,108.75,91.53,121.4,97.85,118.53,91.53,106.45,103.6,106.45],{f:"ai",s:"art",sw:3,z:1});
    [-135,-90,-45].forEach(function(a){a=a*Math.PI/180;P([76+Math.cos(a)*12,80+Math.sin(a)*12,76+Math.cos(a)*18,80+Math.sin(a)*18].map(function(v){return +v.toFixed(2);}),{s:"ai",sw:3});});}
  else if(arch==="ship"){ /* a branch leaves main and merges back */
    P([0,86,170,86],{s:"cell",sw:5});P([34,86,72,48,104,48,142,86],{s:"ai",sw:5});
    Ci(34,86,7,"cell");Ci(88,86,6,"cell");Ci(72,48,7,"ai");Ci(104,48,7,"ai");Ci(142,86,11,"ai",{s:"art",sw:3});}
  else if(arch==="craft"){ /* one thread that keeps going: your turns in ink, a scroll thumb near the bottom of a long track */
    var aw=[92,104,70,98,84],uw=[44,30,52,36,46],runs=D.marathons[0]?D.marathons[0][1]:100,th=Math.round(cl(28-5*Math.log10(Math.max(1,runs)),8,24));
    for(i=0;i<10;i++){var ry=-3+i*14;if(i%2)R(118-uw[(i>>1)%5],ry,uw[(i>>1)%5],7,"ai");else R(14,ry,aw[(i>>1)%5],7,"cell");}
    P([132,10,132,122],{s:"cell",sw:2,o:.3});R(129,118-th,6,th,"ai",{rx:3});}
  else{ /* solo: one act in its own spotlight, seen from above */
    Ci(70,66,50,"cell",{o:.16});R(50,46,40,40,"ai");}
  return o;}

/* ---------- the arc ----------
   One order for everyone: arrival (cover, day one, rhythm), the engine (agent time, tokens, models), how you worked
   (delegation, peak, relay, machines), what came out (shipped, the rest, the card). Four chapters, phone, scheduled,
   hands-on and deep thread, join the reel only when the data earns them, and they take their numbers out of the
   B-sides when they do. The card's own traits always get their chapter; other strong ones fill the reel up to CAP. */
var SEQ=["cover","origin","rhythm","pocket","time","clock","tok","models","craft","voice","del","peak","relay","fleet","connect","hands","ship","bsides","card"];
var CAP=15,CH={},TR={};
var CHAP={
  pocket:function(){return D.mobile.startPct>=15&&D.mobile.sessions>=5;},
  clock:function(){return D.scheduled.runs>=20;},
  hands:function(){return D.tools.browser+D.tools.device>=20;},
  craft:function(){return D.marathons.length>0&&D.marathons[0][1]>=100;}};
var HOST={swarm:["peak","del"],relay:["relay"],fleet:["fleet","connect"],pocket:["pocket"],clock:["clock"],hands:["hands"],ship:["ship"],craft:["craft"]};
/* One colourway per archetype, used by the card and by its PNG. cb surface, ct ink, ca/cat the filled pill and its text,
   rim the 3px edge, art the window, ai/cell the emblem, yr the ghost year, poster/pt the PNG field and its caption.
   mono: the surface is a colour, so provider logos are drawn in the card ink and none of them can vanish into it. */
var CW={
  swarm:  {cb:"#0c0c0c",ct:"#f5f5f0",ca:"#e6ff3d",cat:"#0c0c0c",rim:"#ff4b1f",art:"#ff4b1f",ai:"#f5f5f0",cell:"#0c0c0c",yr:"rgba(12,12,12,.16)",poster:"#ff4b1f",pt:"#0c0c0c"},
  relay:  {cb:"#f5f5f0",ct:"#0c0c0c",ca:"#2a2cff",cat:"#f5f5f0",rim:"#0c0c0c",art:"#2a2cff",ai:"#e6ff3d",cell:"#f5f5f0",yr:"rgba(245,245,240,.16)",poster:"#0c0c0c",pt:"#f5f5f0"},
  fleet:  {mono:1,cb:"#2a2cff",ct:"#f5f5f0",ca:"#e6ff3d",cat:"#0c0c0c",rim:"#e6ff3d",art:"#0c0c0c",ai:"#e6ff3d",cell:"#f5f5f0",yr:"rgba(245,245,240,.09)",poster:"#0c0c0c",pt:"#f5f5f0"},
  connect:{mono:1,cb:"#e6ff3d",ct:"#0c0c0c",ca:"#2a2cff",cat:"#f5f5f0",rim:"#0c0c0c",art:"#2a2cff",ai:"#f5f5f0",cell:"#e6ff3d",yr:"rgba(245,245,240,.18)",poster:"#0c0c0c",pt:"#f5f5f0"},
  pocket: {mono:1,cb:"#22e6a0",ct:"#0c0c0c",ca:"#0c0c0c",cat:"#f5f5f0",rim:"#0c0c0c",art:"#0c0c0c",ai:"#f5f5f0",cell:"#22e6a0",yr:"rgba(245,245,240,.09)",poster:"#0c0c0c",pt:"#f5f5f0"},
  clock:  {cb:"#0c0c0c",ct:"#f5f5f0",ca:"#22e6a0",cat:"#0c0c0c",rim:"#22e6a0",art:"#22e6a0",ai:"#2a2cff",cell:"#0c0c0c",yr:"rgba(12,12,12,.14)",poster:"#22e6a0",pt:"#0c0c0c"},
  hands:  {mono:1,cb:"#ff4b1f",ct:"#0c0c0c",ca:"#0c0c0c",cat:"#f5f5f0",rim:"#0c0c0c",art:"#0c0c0c",ai:"#f5f5f0",cell:"#ff4b1f",yr:"rgba(245,245,240,.09)",poster:"#0c0c0c",pt:"#f5f5f0"},
  ship:   {cb:"#f5f5f0",ct:"#0c0c0c",ca:"#0c0c0c",cat:"#f5f5f0",rim:"#0c0c0c",art:"#22e6a0",ai:"#2a2cff",cell:"#0c0c0c",yr:"rgba(12,12,12,.14)",poster:"#0c0c0c",pt:"#f5f5f0"},
  craft:  {cb:"#0c0c0c",ct:"#f5f5f0",ca:"#f5f5f0",cat:"#0c0c0c",rim:"#f5f5f0",art:"#f5f5f0",ai:"#2a2cff",cell:"#0c0c0c",yr:"rgba(12,12,12,.1)",poster:"#f5f5f0",pt:"#0c0c0c"},
  solo:   {cb:"#0c0c0c",ct:"#f5f5f0",ca:"#e6ff3d",cat:"#0c0c0c",rim:"#2a2cff",art:"#2a2cff",ai:"#e6ff3d",cell:"#f5f5f0",yr:"rgba(245,245,240,.16)",poster:"#2a2cff",pt:"#f5f5f0"}};
var ARCH=CW[(D.fp||{}).arch]?D.fp.arch:"solo";
/* the traits printed on the card, strongest first. A craft card leads with the thread that named it. */
function traits(){var t=FP.sorted.slice(0,ARCH==="craft"?2:3).map(function(x){return {k:x.k,name:x.name};});if(ARCH==="craft")t.unshift({k:"craft",name:"Deep thread"});return t;}
function pickChapters(){var want=[],seen={};CH={};
  function add(k,must){if(CHAP[k]&&!seen[k]&&CHAP[k]()){seen[k]=1;want.push([k,must]);}}
  add(ARCH,true);traits().forEach(function(t){add(t.k,true);});
  FP.sorted.forEach(function(d){if(d.score>=45)add(d.k,false);});
  if(D.marathons.length&&D.marathons[0][1]>=1000)add("craft",false);
  want.forEach(function(w){CH[w[0]]=true;if(ALL.filter(function(s){return s.when();}).length>(w[1]?CAP+2:CAP))CH[w[0]]=false;});}
function cwStyle(){var c=CW[ARCH];return "--cb:"+c.cb+";--ct:"+c.ct+";--ca:"+c.ca+";--cat:"+c.cat+";--rim:"+c.rim+";--art:"+c.art+";--ai:"+c.ai+";--cell:"+c.cell+";--yr:"+c.yr;}
var HTOK={ai:"var(--ai)",cell:"var(--cell)",art:"var(--art)"};
function emblemSVG(){var s='<svg viewBox="0 0 258 132" aria-hidden="true">';
  hero(ARCH).forEach(function(p){var a=' fill="'+(p.f?HTOK[p.f]:"none")+'"'+(p.s?' stroke="'+HTOK[p.s]+'" stroke-width="'+p.sw+'"'+(p.f?' paint-order="stroke"':''):'')+(p.o!=null?' opacity="'+p.o+'"':'');
    if(p.t==="r")s+='<rect x="'+p.x+'" y="'+p.y+'" width="'+p.w+'" height="'+p.h+'"'+(p.rx?' rx="'+p.rx+'"':'')+a+'/>';
    else if(p.t==="c")s+='<circle cx="'+p.cx+'" cy="'+p.cy+'" r="'+p.r+'"'+a+'/>';
    else{var d="";for(var i=0;i<p.pts.length;i+=2)d+=(i?"L":"M")+p.pts[i]+" "+p.pts[i+1];s+='<path d="'+d+(p.z?"Z":"")+'"'+a+'/>';}});
  return s+'</svg>';}
/* the same primitives on a canvas, offset to the art window */
function emblemDraw(x,ox,oy,F){hero(ARCH).forEach(function(p){x.save();x.translate(ox,oy);x.globalAlpha=p.o==null?1:p.o;x.beginPath();
    if(p.t==="r"){var r=Math.min(p.rx||0,p.w/2,p.h/2);if(r){x.moveTo(p.x+r,p.y);x.arcTo(p.x+p.w,p.y,p.x+p.w,p.y+p.h,r);x.arcTo(p.x+p.w,p.y+p.h,p.x,p.y+p.h,r);x.arcTo(p.x,p.y+p.h,p.x,p.y,r);x.arcTo(p.x,p.y,p.x+p.w,p.y,r);x.closePath();}else x.rect(p.x,p.y,p.w,p.h);}
    else if(p.t==="c")x.arc(p.cx,p.cy,p.r,0,2*Math.PI);
    else{for(var i=0;i<p.pts.length;i+=2)x[i?"lineTo":"moveTo"](p.pts[i],p.pts[i+1]);if(p.z)x.closePath();}
    if(p.s){x.strokeStyle=F[p.s];x.lineWidth=p.sw;x.lineJoin="miter";x.miterLimit=4;x.lineCap="butt";x.stroke();}
    if(p.f){x.fillStyle=F[p.f];x.fill();}
    x.restore();});}

/* ---------- scenes ---------- */
var unit=0,mode="runs",flipped=false,rview=0;
function units(){var u=[];
  if(D.hours>=1)u.push({k:"Hours",to:D.hours,f:"int",unit:D.hours===1?"hour.":"hours.",sub:note("time")||(D.agentDays>=2?"That is <b>"+D.agentDays+" days</b> of round-the-clock work.":"Across "+pl(D.runs,"run")+".")});
  else u.push({k:"Minutes",to:D.minutes,f:"int",unit:D.minutes===1?"minute.":"minutes.",sub:note("time")||"Across "+pl(D.runs,"run")+"."});
  if(D.agentDays>=1)u.push({k:"Full days",to:D.agentDays,f:"d1",unit:"days, nonstop.",sub:"Run back to back."+(D.origin?" You have been on T3 Code for "+D.origin.daysIn+" days.":"")});
  if(D.timedDays>=3&&D.perDay>=1)u.push({k:"Per timed day",to:D.perDay,f:"d1",unit:"agent-hours a day.",sub:"Averaged across the <b>"+D.timedDays+" days</b> with timed runs"+(D.active>D.timedDays?", out of "+D.active+" active days.":".")});
  return u;}
function segHTML(act,labels,cur,d){return '<div class="seg a" style="--k:fade;--d:'+d+'s" data-nonav role="group">'+labels.map(function(l,i){return '<button type="button" data-act="'+act+'" data-i="'+i+'" aria-pressed="'+(i===cur)+'">'+l+'</button>';}).join("")+'</div>';}
function relayGeo(){var m=MOB();return {a:m?[19,47]:[15,53],b:m?[81,47]:[85,53],c:m?[50,29]:[50,25],minor:m?[[34,68],[66,68]]:[[39,76],[61,76]]};}
function relayTop(){return D.relay.pairs.filter(function(p){return p[0]!==p[1];})[0];}
function relaySelf(n){var p=D.relay.pairs.filter(function(p){return p[0]===n&&p[1]===n;})[0];return p?p[2]:0;}
function relayMinor(){var t=relayTop();return D.relay.pairs.filter(function(p){return p[0]===t[0]&&p[1]!==t[0]&&p[1]!==t[1];}).slice(0,2);}
var PCOL={Claude:"R",Codex:"U",Antigravity:"M",Cursor:"P",OpenCode:"V"};
function modelList(){return mode!=="tokens"||D.modelsTok.length<2?D.models:D.modelsTok;}
/* the toggle shows only the views the data can fill: runs always, tokens when two models used any, months when two have runs */
function modeOpts(){var o=[["runs","By runs"]];if(D.modelsTok.length>=2)o.push(["tokens","By tokens"]);if(D.evo.length>=2)o.push(["month","By month"]);return o;}
function modeIdx(){var o=modeOpts();for(var i=0;i<o.length;i++)if(o[i][0]===mode)return i;mode="runs";return 0;}
function evoProvs(){var t={};D.evo.forEach(function(m){m[2].forEach(function(p){t[p[0]]=(t[p[0]]||0)+p[1];});});
  return Object.keys(t).map(function(k){return [k,t[k]];}).sort(function(a,b){return b[1]-a[1];});}
/* runs per month, one stacked column each, providers in the same order and colours in every column */
function evoHTML(){var ev=D.evo,mx=0,pv=evoProvs(),order=pv.map(function(p){return p[0];}),m=MOB();ev.forEach(function(e){mx=Math.max(mx,e[1]);});
  var cols=ev.map(function(e){var h=Math.max(2,e[1]/mx*100),by={};e[2].forEach(function(p){by[p[0]]=p[1];});
    var seg=order.filter(function(k){return by[k];}).map(function(k){return '<i style="flex:'+by[k]+' 1 0;background:var(--'+(PCOL[k]||"P")+')"></i>';}).join("");
    return '<div class="ecol"><div class="ebx"><div class="estk" style="height:'+h.toFixed(1)+'%">'+seg+'</div><b style="bottom:calc('+h.toFixed(1)+'% + 5px)">'+(ev.length>6||m&&ev.length>4?B(e[1],e[1]<1e4?1:0):fmt(e[1]))+'</b></div><span>'+esc(e[0])+'</span></div>';}).join("");
  return '<div class="evo'+(ev.length>6?" many":"")+'" role="img" aria-label="Runs per month by provider: '+esc(ev.map(function(e){return e[0]+" "+fmt(e[1]);}).join(", "))+'"><div class="ecols">'+cols+'</div>'+
    '<div class="ekey">'+pv.map(function(p){return '<span style="--sc:var(--'+(PCOL[p[0]]||"P")+')"><b>'+esc(p[0])+'</b>'+fmt(p[1])+'</span>';}).join("")+'</div></div>';}
function evoNote(){var b=D.evo.reduce(function(a,e){return e[1]>a[1]?e:a;},D.evo[0]);return "Busiest month: "+b[0]+", with "+pl(b[1],"run")+".";}
function modelRows(anim){var list=modelList(),tok=list!==D.models,mx=list[0][3]||1;
  return list.map(function(m,i){var d=anim?(.7+i*.11):0;
    var bs='width:'+Math.max(.6,m[3]/mx*100).toFixed(1)+'%;background:var(--'+(PCOL[m[1]]||"P")+')';
    /* the row, its rule and its provider mark arrive with the rank, never ahead of it */
    return '<div class="mrow'+(i===0?" top":"")+(anim?' a" style="--k:fade;--t:.4s;--e:ease-out;--d:'+(d-.06).toFixed(2)+'s"':'"')+' data-k="'+esc(m[0])+'">'+
      '<span class="rk">'+L(String(i+1),d)+'</span><span class="lg'+(anim?' a" style="--k:pop;--t:.45s;--d:'+(d+.03).toFixed(2)+'s"':'"')+'>'+icon(m[1])+'</span>'+
      '<div><div class="nm">'+L(esc(short(m[0])),d+.04)+'</div><div class="bar">'+(anim?'<i class="a" style="'+bs+';--k:grow;--d:'+(d+.2).toFixed(2)+'s;--t:.7s;--e:cubic-bezier(.7,0,.2,1)"></i>':'<i style="'+bs+'"></i>')+'</div></div>'+
      '<span class="v">'+L(tok?B(m[2])+" tokens":pl(m[2],"run"),d+.1)+'</span></div>';}).join("");}
function tokParts(){var t=D.tok;return [["cached reads",t.cached,"M"],["fresh input",t.fresh,"P"],["cache writes",t.writes,"V"],["output",t.out,"R"],["reasoning",t.reasoning,"U"]].filter(function(p){return p[1]>0;});}

/* B-sides, most T3-specific habits first. Nothing is tucked into a footnote: what does not fit is not shown at all. */
function bsides(){var q=D.quirks,r=[],hs=D.tools.browser+D.tools.device;
  if(!CH.hands&&q.viz>=3)r.push([fmt(q.viz),"visualizations rendered inside your threads."]);
  if(q.projects>=2)r.push([String(q.projects),"new projects started this year."]);
  if(q.toolFailed>=50)r.push([fmt(q.toolFailed),"tool calls failed. "+q.completion+"% of runs finished anyway."]);
  if(D.runs>=300&&q.prompts>=1&&q.prompts/D.runs<.1)r.push([fmt(q.prompts),"permission prompts in "+fmt(D.runs)+" runs."+(q.prompts/D.runs<.01?" Almost always full access.":"")]);
  if(q.limitWalls>=3)r.push([String(q.limitWalls),"times you hit a usage limit."+(q.limitMonthN>=2?" "+q.limitMonthN+" of them in "+esc(q.limitMonth)+".":"")]);
  if(!CH.clock&&D.scheduled.runs>=20)r.push([fmt(D.scheduled.runs),"runs started by a schedule."]);
  if(!CH.hands&&hs>=10)r.push([fmt(hs),D.tools.device>=5&&D.tools.browser>=5?"browser and device sessions driven by agents.":D.tools.device>D.tools.browser?"device sessions driven by agents.":"browser sessions driven by agents."]);
  if(q.questions>=3)r.push([String(q.questions),"questions from your agents. Median reply: "+q.medianReply+" min."]);
  if(D.effort.highPct>=60)r.push([D.effort.highPct+"%","of runs on high reasoning or above."]);
  if(q.shell>=500)r.push([B(q.shell,0),"shell commands. About "+q.cmdPerMsg+" for every message you sent."]);
  if(q.compactions>=5)r.push([fmt(q.compactions),"context windows filled up and got compacted."]);
  if(!CH.pocket&&!D.connect&&D.mobile.startPct>=15)r.push([Math.round(D.mobile.startPct)+"%","of the threads you opened started on a phone."]);
  return r;}
function endsOn(){return D.origin?(D.origin.joined===D.span.endLabel?"One day, "+esc(D.span.endLabel):esc(D.origin.joined)+" to "+esc(D.span.endLabel)):"Through "+esc(D.span.endLabel);}
function credits(){var c=N.closer;if(SAFE&&N.redactedCloser)return esc(N.redactedCloser);if(c&&!(SAFE&&c.quotesPrivate))return esc(c.note);
  var f=D.models.slice(1,4).map(function(m){return esc(short(m[0]));}),ft=listAnd(f);
  return (ft?'Also ran '+ft+'. ':'')+endsOn()+(D.streak>=7?(D.streakLive?', ending on ':', with ')+aOrAn(D.streak)+' '+D.streak+'-day streak.':'.');}
function liner(){var r=[];if(D.peak.n>=3)r.push([esc(D.peak.date),"busiest day"]);if(D.run.longestH>=1)r.push([Math.round(D.run.longestH)+" h","longest run"]);if(r.length<2||D.effort.highPct<60)r.push([String(D.active),"active days"]);return r.slice(0,D.effort.highPct>=60?2:3);}
function cardPair(){return [D.hours>=10?[fmt(D.hours),"agent-hours"]:[fmt(D.runs),D.runs===1?"agent run":"agent runs"],D.tok.total>0?[B(D.tok.total),"tokens"]:[String(D.active),D.active===1?"active day":"active days"]];}
function cardSpan(){return D.origin?D.origin.joinedShort+" to "+D.span.endShort:String(D.year);}
function cardHTML(){
  var fp=FP,top3=traits(),provs=D.provRuns.map(function(p){return p[0];}),cp=cardPair();
  var f3=fp.slots.map(function(x){return '<div><b>'+esc(x[0])+'</b><span>'+esc(x[1])+'</span></div>';}).join("");
  var pips=ORDER.map(function(k){return '<i class="'+(fp.by[k]?"on":"")+'"></i>';}).join("");
  var front='<div class="face front"><div class="in">'+
    '<div class="crow"><b>t3wrapped</b><span>'+D.year+' / 1 of 1</span></div>'+
    '<div class="art">'+emblemSVG()+'<div class="yr">'+String(D.year).slice(2)+'</div><div class="sheen"></div></div>'+
    '<h3 class="ptitle">'+esc(fp.name)+'</h3>'+
    '<div class="pclass">'+(top3.length?top3.map(function(x){return '<span>'+esc(x.name)+'</span>';}).join(""):'<span>Solo</span>')+'<div class="pips" aria-label="'+fp.dims.length+' of 7 T3 Code dimensions unlocked">'+pips+'</div></div>'+
    '<div class="u2"><div><b>'+cp[0][0]+'</b><span>'+cp[0][1]+'</span></div><div><b>'+cp[1][0]+'</b><span>'+cp[1][1]+'</span></div></div>'+
    '<div class="f3">'+f3+'</div>'+
    '<div class="bdg">'+fp.badges.map(function(b){return '<span>'+esc(b)+'</span>';}).join("")+'</div>'+
    '<div class="cfoot"><span class="lgs">'+provs.map(icon).join("")+'</span><span>'+esc(cardSpan())+'</span></div>'+
    '</div></div>';
  var rd=readLine(),trk=D.marathons.slice(0,rd?3:4).map(function(m,i){return '<div class="trk"><i>'+(i+1)+'</i><b>'+priv(m[0])+'</b><span>'+pl(m[1],"run")+'</span></div>';}).join("");
  var back='<div class="face back"><div class="in">'+
    '<div class="bh"><b>Side B</b><span>Longest threads</span></div>'+trk+
    (rd?'<p class="read" id="read">'+esc(rd)+'</p>':'')+
    (D.models[0]?'<p class="prod"><span>Most used model</span><b>'+esc(short(D.models[0][0]))+'</b></p>':'')+'<p class="cred">'+credits()+'</p>'+
    '<div class="liner">'+liner().map(function(x){return '<div><b>'+x[0]+'</b><span>'+x[1]+'</span></div>';}).join("")+(D.effort.highPct>=60?'<div class="adv">High reasoning<small>'+D.effort.highPct+'% of the time</small></div>':'')+'</div>'+
    '<div class="blend"><p>T3 Blend code. Trade it with a friend to compare years.</p><code id="blend">'+esc(D.blend)+'</code><button class="btn xs" type="button" data-act="copy">Copy</button></div>'+
    '</div></div>';
  return front+back;
}
function linkRows(rows){var mx=0;rows.forEach(function(m){mx=Math.max(mx,+m[2]||0);});
  return '<div class="frows a'+(rows.length>=4?" dense":"")+'" style="--k:fade;--t:.4s;--d:1.1s">'+rows.map(function(m,i){var d=1.25+i*.12;return '<div class="frow"><b>'+L(m[0]+'<small>'+m[1]+'</small>',d)+'</b><div class="fbar"><i class="a" style="width:'+Math.max(.6,(+m[2]||0)/(mx||1)*100).toFixed(1)+'%;--k:grow;--d:'+(d+.15).toFixed(2)+'s;--t:.7s;--e:cubic-bezier(.7,0,.2,1)"></i></div><span class="v">'+L(m[3],d+.1)+'</span></div>';}).join("")+'</div>';}
/* ---------- chapter graphics ----------
   Each chapter gets one flat drawing in the scene's own three inks (fg, ac, bg), built from the same rects, circles and
   straight paths as the card's hero marks. It takes the free height between the headline and the breakdown rows, so a
   chapter with a single bucket never leaves a hole, and it hides itself when there is no room for it. */
function GX(k){return '<div class="gx" data-gx="'+k+'" aria-hidden="true"></div>';}
/* drawn after layout, at the size the scene left free, one viewBox unit per CSS pixel */
function drawGX(el){var g=el.querySelectorAll(".gx[data-gx]");for(var i=0;i<g.length;i++){var b=g[i],W=b.clientWidth,H=b.clientHeight-24,f=GXF[b.getAttribute("data-gx")];
  b.innerHTML=f&&W>=200&&H>=56?'<svg viewBox="0 0 '+W+' '+H+'" preserveAspectRatio="xMinYMid meet">'+f(W,Math.min(H,200))+'</svg>':"";}}
function gq(v){return +(+v).toFixed(2);}
function gE(tag,at,cls,o){o=o||{};var s='<'+tag;for(var k in at)s+=' '+k+'="'+(typeof at[k]==="number"?gq(at[k]):at[k])+'"';
  if(o.sw)s+=' stroke-width="'+o.sw+'"';if(o.po)s+=' paint-order="stroke"';
  s+=' class="'+cls+(o.d!=null?' a':'')+(o.org?' '+o.org:'')+'"';
  if(o.d!=null)s+=' style="--k:'+(o.k||"pop")+';--t:'+(o.t||.5)+'s;--d:'+o.d.toFixed(3)+'s'+(o.e?';--e:'+o.e:'')+'"';
  return s+'/>';}
function gR(x,y,w,h,cls,o){o=o||{};var a={x:x,y:y,width:Math.max(0,w),height:Math.max(0,h)};if(o.rx)a.rx=o.rx;return gE("rect",a,cls,o);}
function gC(cx,cy,r,cls,o){return gE("circle",{cx:cx,cy:cy,r:r},cls,o);}
function gP(pts,cls,o){o=o||{};var d="";for(var i=0;i<pts.length;i+=2)d+=(i?"L":"M")+gq(pts[i])+" "+gq(pts[i+1]);return gE("path",{d:d+(o.z?"Z":"")},cls,o);}
var GROW="cubic-bezier(.7,0,.2,1)";
function gBar(x,y,w,h,d){return gR(x,y,w,h,"gk",{d:d,k:"grow",org:"ol",t:.45,e:GROW});}
function gFrame(x,y,w,h,rx,d,cls){return gR(x+2,y+2,w-4,h-4,cls||"sk",{sw:4,rx:rx,d:d,k:"wk",t:.4,e:"ease-out"});}
/* the agent's pointer from the hands hero mark, tip at (x,y) */
function gPointer(x,y,s,d){var p=[0,0,0,36.8,9.2,28.75,15.53,41.4,21.85,38.53,15.53,26.45,27.6,26.45],q=[];for(var i=0;i<p.length;i+=2)q.push(x+p[i]*s,y+p[i+1]*s);
  return gP(q,"ga sk",{sw:3,po:1,z:1,d:d,k:"drop",t:.6,e:"ease-out"});}
/* a reticle locked on the tap target */
function gReticle(cx,cy,r,d){var o=gC(cx,cy,r,"ga",{d:d}),R=r*2.3;o+=gC(cx,cy,R,"sk",{sw:3,d:d+.1,k:"zoom",t:.45,e:"cubic-bezier(.2,.8,.2,1)"});
  [[0,-1],[1,0],[0,1],[-1,0]].forEach(function(v,i){o+=gP([cx+v[0]*(R-5),cy+v[1]*(R-5),cx+v[0]*(R+8),cy+v[1]*(R+8)],"sk",{sw:3,d:d+.22+i*.04,k:"fade",t:.2});});return o;}
var GXF={
  /* your typical prompt in a speech bubble: one block per word of the median prompt, typed in, then the cursor waits */
  voice:function(W,H){var n=Math.max(1,Math.min(96,D.voice.median||1)),ws=[],i,lh,pad,th,lines,bw,bh,bk,cw,cur;
    for(i=0;i<n;i++)ws.push(.8+hash(i+11)*1.9);
    for(lh=24;lh>=7;lh--){pad=Math.max(10,Math.round(lh*.85));th=Math.max(8,Math.round(lh*.7));bk=Math.max(3,Math.round(lh*.48));cw=Math.max(3,Math.round(lh*.4));
      var iw=W-4-2*pad,gp=Math.max(3,lh*.42),x=0,y=0,w=0;lines=[];
      for(i=0;i<=n;i++){var px=i<n?ws[i]*lh:cw;if(x>0&&x+px>iw){x=0;y++;}if(i<n)lines.push([x,y,px]);else cur=[x,y];x+=px+gp;w=Math.max(w,x-gp);}
      bw=Math.min(W-4,w+2*pad);bh=2*pad+y*lh+bk;if(bh+th<=H-2)break;}
    var bx=W-2-bw,by=Math.max(0,(H-bh-th)/2),o=gR(bx,by,bw,bh,"ga",{rx:Math.min(18,bh/3),d:.9,k:"wk",t:.35,e:"ease-out"});
    o+=gP([bx+bw-pad-th*1.6,by+bh-1,bx+bw-pad,by+bh-1,bx+bw-pad*.35,by+bh+th],"ga",{z:1,d:.95,k:"fade",t:.25});
    var step=Math.min(.05,1.1/n);
    lines.forEach(function(l,j){o+=gR(bx+pad+l[0],by+pad+l[1]*lh,l[2],bk,"gb",{rx:Math.min(3,bk/2),d:1.1+j*step,k:"fade",t:.1});});
    var ch=Math.round(Math.min(lh*.95,bk*2.1)),cy=by+pad+cur[1]*lh+bk/2-ch/2;
    return o+'<rect x="'+gq(bx+pad+cur[0])+'" y="'+gq(cy)+'" width="'+cw+'" height="'+ch+'" class="gb vcur" style="--d:'+(1.15+n*step).toFixed(2)+'s"/>';},
  hands:function(W,H){var t=D.tools,m=MOB(),dv=t.device>0,br=t.browser>0,o="",d0=1.15,x=0,tg;if(!dv&&!br)dv=true;
    var lead=dv&&(!br||t.device>=t.browser)?"dv":"br",ph=Math.min(H-4,196),top=(H-ph)/2,pw=Math.round(ph*.54),u=ph/190;
    if(br){var bh=Math.round(ph*.78),bw=Math.round(Math.min(W*(dv?.38:.46),bh*(dv?1.55:1.8))),by=top+ph-bh;
      o+=gFrame(x,by,bw,bh,8,d0)+gP([x,by+bh*.19,x+bw,by+bh*.19],"sk",{sw:4,d:d0+.08,k:"fade"});
      [1,2,3].forEach(function(j){o+=gC(x+bh*.1*j+2,by+bh*.1,Math.max(2.5,bh*.026),"gk",{d:d0+.1+j*.04});});
      o+=gBar(x+16,by+bh*.31,bw*.4,8*u+2,d0+.2)+gBar(x+16,by+bh*.31+15*u+4,bw*.3,8*u+2,d0+.26)+gR(x+bw*.6,by+bh*.31,bw*.4-16,bh*.5,"sk",{sw:3,rx:3,d:d0+.3,k:"fade"});
      if(lead==="br")tg=[x+bw*.3,by+bh*.74];x+=bw+(dv?Math.max(12,W*.025):0);}
    if(dv){var dx=x;o+=gFrame(dx,top,pw,ph,pw*.17,d0+(br?.12:0))+gR(dx+pw*.35,top+ph*.05,pw*.3,Math.max(3,ph*.026),"gk",{rx:2,d:d0+.1,k:"fade"});
      o+=gBar(dx+pw*.16,top+ph*.17,pw*.68,8*u+2,d0+.2)+gBar(dx+pw*.16,top+ph*.17+15*u+4,pw*.42,8*u+2,d0+.26)+gR(dx+pw*.16,top+ph*.41,pw*.68,ph*.15,"sk",{sw:3,rx:3,d:d0+.3,k:"fade"});
      o+=gR(dx+pw*.32,top+ph-ph*.065,pw*.36,Math.max(3,ph*.02),"gk",{rx:2,d:d0+.1,k:"fade"});
      if(lead==="dv")tg=[dx+pw/2,top+ph*.75];x+=pw;}
    o+=gReticle(tg[0],tg[1],Math.max(5,ph*.04),d0+.55)+gPointer(tg[0]+2,tg[1]+2,Math.max(.6,u*.95),d0+.85);
    /* what the agent looked at: a row of the screens it read, sitting on one shelf */
    var th=Math.round(ph*.5),tw=Math.round(lead==="dv"?th*.56:th*1.35),gp=Math.max(10,Math.round(tw*.32)),x0=x+(m?18:40),k=Math.min(m?6:12,Math.floor((W-x0+gp)/(tw+gp)));
    if(k>=2){var y0=top+ph-th-9;o+=gP([x0,top+ph-1.5,x0+k*(tw+gp)-gp,top+ph-1.5],"sk",{sw:3,d:d0+.4,k:"grow",org:"ol",t:.6,e:GROW});
      for(var i=0;i<k;i++){var tx=x0+i*(tw+gp),dd=d0+.5+i*.06;o+=gFrame(tx,y0,tw,th,lead==="dv"?Math.max(4,tw*.16):4,dd);
        o+=gR(tx+tw*.2,y0+th*.16,tw*.6,Math.max(3,th*.06),"gk",{d:dd+.05,k:"fade"})+gR(tx+tw*.2,y0+th*.16+Math.max(3,th*.06)+4,tw*(.25+hash(i+5)*.3),Math.max(3,th*.06),"gk",{d:dd+.08,k:"fade"});
        o+=gC(tx+tw*(.3+hash(i+3)*.4),y0+th*(.55+hash(i+9)*.22),Math.max(3,th*.05),"ga",{d:dd+.14});}}
    return o;},
  pocket:function(W,H){var cols=10,g=Math.max(8,Math.round(H*.09)),h=(H-g)/2,w=h/1.78,o="";if((W-w)/9<w*1.3){w=W/(9*1.3+1);h=w*1.78;}
    var pitch=(W-w)/(cols-1),y0=(H-2*h-g)/2,on=Math.round(Math.max(0,Math.min(100,D.mobile.startPct))/5);
    /* twenty threads, five percent each: the ones you started on a phone are filled */
    for(var i=0;i<20;i++){var x=(i%cols)*pitch,y=y0+Math.floor(i/cols)*(h+g),d=1.2+i*.035;
      o+=i<on?gR(x,y,w,h,"ga",{rx:w*.2,d:d})+gR(x+w*.33,y+h*.08,w*.34,Math.max(3,h*.04),"gb",{rx:1.5,d:d+.1,k:"fade"})
        :gR(x+2,y+2,w-4,h-4,"sk",{sw:4,rx:w*.18,d:d});}
    return o;},
  clock:function(W,H){var c=D.scheduled,r=Math.min(H/2-3,92),cx=r+3,cy=H/2,o=gC(cx,cy,r-2.5,"sk",{sw:5,d:1.15,k:"zoom",t:.5,e:"cubic-bezier(.2,.8,.2,1)"}),i,j;
    function at(a,rr){a=a*Math.PI/180;return [cx+Math.sin(a)*rr,cy-Math.cos(a)*rr];}
    for(i=0;i<12;i++){var q=i%3===0;o+=gP(at(i*30,r*(q?.68:.76)).concat(at(i*30,r*.86)),"sk",{sw:q?5:3,d:1.25+i*.02,k:"fade",t:.2});}
    o+=gP([cx,cy].concat(at(300,r*.46)),"sa",{sw:Math.max(5,r*.09),d:1.45,k:"fade"})+gP([cx,cy].concat(at(60,r*.68)),"sa",{sw:Math.max(4,r*.06),d:1.5,k:"fade"})+gC(cx,cy,Math.max(5,r*.08),"ga",{d:1.55});
    /* a timetable: each row a schedule firing at its own interval, the same slot again and again */
    var rows=Math.max(1,Math.min(3,c.tasks||1)),x0=cx+r+Math.max(18,r*.4),sq=Math.min(Math.round(r*.36),Math.floor((2*r-8)/(rows*1.45))),gap=Math.round(sq*.45),n=Math.min(32,Math.floor((W-x0+gap)/(sq+gap))),y0=cy-(rows*sq+(rows-1)*gap)/2;
    for(j=0;j<rows;j++){var ev=[1,2,4][j],y=y0+j*(sq+gap);
      for(i=0;i<n;i++){var sx=x0+i*(sq+gap),d=1.4+i*.05+j*.08;o+=i%ev===0?gR(sx,y,sq,sq,"ga",{d:d}):gR(sx+1.5,y+1.5,sq-3,sq-3,"sk",{sw:3,d:d,k:"fade",t:.3});}}
    return o;},
  craft:function(W,H){var m=MOB(),cy=Math.round(H*.4),pitch=m?9:11,bw=m?5:6,n=Math.floor((W+pitch-bw)/pitch),o=gP([0,cy,W,cy],"sk",{sw:3,d:1.1,k:"grow",org:"ol",t:.7,e:GROW});
    /* one thread as a strip of turns: yours above the line, the agent's longer replies below, running off the edge */
    for(var i=0;i<n;i++){var x=i*pitch,you=i%3===0,hh=you?8+hash(i)*(cy-14):10+hash(i+40)*(H-cy-12),d=1.2+i*.012;
      o+=you?gR(x,cy-3-hh,bw,hh,"gk",{d:d,k:"rise",org:"ob",t:.4,e:"ease-out"}):gR(x,cy+3,bw,hh,"ga",{d:d,k:"rise",org:"ot",t:.4,e:"ease-out"});}
    return o;},
  fleet:function(W,H){var f=D.fleet,n=Math.max(2,Math.min(MOB()?4:6,f.machines)),pitch=W/n,w=Math.min(pitch-24,(H-48)/.64,170),h=Math.round(w*.64),y=(H-h-48)/2,by=y+h+40,o="",i;
    /* the machines on one line, the first one the host */
    o+=gP([pitch/2,by,pitch*(n-.5),by],"sa",{sw:5,d:1.5,k:"grow",org:"ol",t:.7,e:GROW});
    for(i=0;i<n;i++){var cx=pitch*(i+.5),x=cx-w/2,d=1.15+i*.1;
      o+=i?gFrame(x,y,w,h,5,d)+gBar(x+w*.12,y+h*.2,w*.42,Math.max(5,h*.09),d+.2)+gBar(x+w*.12,y+h*.2+Math.max(5,h*.09)+6,w*.26,Math.max(5,h*.09),d+.25)
          :gR(x,y,w,h,"gk",{rx:5,d:d,k:"wk",t:.4,e:"ease-out"})+gR(x+w*.12,y+h*.2,w*.42,Math.max(5,h*.09),"ga",{d:d+.2,k:"grow",org:"ol",t:.4,e:GROW});
      o+=gP([cx,y+h,cx,by],"sk",{sw:4,d:d+.2,k:"fade"})+gR(cx-8,by-8,16,16,"ga",{d:1.7+i*.08});}
    return o;},
  connect:function(W,H){var c=D.connect,m=MOB(),dv=(c.devices||[]).slice(0,m?3:5),hh=Math.round(Math.min(H*.5,W*.16)),hw=Math.round(hh*1.6),hy=(H-hh)/2-12,bus=H-3;
    var o=gR(0,hy,hw,hh,"gk",{rx:5,d:1.15,k:"wk",t:.4,e:"ease-out"})+gR(hw*.12,hy+hh*.2,hw*.42,Math.max(5,hh*.09),"ga",{d:1.35,k:"grow",org:"ol",t:.4,e:GROW})+gR(hw*.25,hy+hh+6,hw*.5,6,"gk",{d:1.2,k:"fade"});
    /* the devices that reached in, each wired back to the one host */
    var u=Math.min(H*.66,150),sz=dv.map(function(d){var nm=String(d[0]),os=String(d[1]||"");return /ipad|tablet/i.test(nm)?[u*.72,u,7]:/phone|android/i.test(nm)||/ios|android/i.test(os)?[u*.5,u*.9,8]:[u*1.3,u*.78,4];});
    var x0=hw+Math.max(24,W*.07),tot=sz.reduce(function(a,z){return a+z[0];},0);if(tot>(W-x0)*.8){var k=(W-x0)*.8/tot;sz=sz.map(function(z){return [z[0]*k,z[1]*k,z[2]];});tot*=k;}
    var gap=(W-x0-tot)/Math.max(1,sz.length),x=x0+gap/2,last=0;
    sz.forEach(function(z,i){var cx=x+z[0]/2,y=(H-z[1])/2-12,d=1.4+i*.1;last=cx;o+=gP([cx,y+z[1],cx,bus],"sk",{sw:3,d:d+.1,k:"fade"})+gFrame(x,y,z[0],z[1],z[2],d,"gb sk")+gR(x+z[0]*.18,y+z[1]*.16,z[0]*.64,z[1]*.36,"ga",{d:d+.15,k:"fade"})+gR(cx-6,bus-6,12,12,"ga",{d:d+.2});x+=z[0]+gap;});
    return gP([hw/2,hy+hh+12,hw/2,bus,last,bus],"sk",{sw:3,d:1.35,k:"fade",t:.4})+o;}};
/* the extractor's chronotype, as one chip. Night is 10 PM to 4 AM local time. */
function chrono(){var r=D.rhythm,np=Math.round(r.nightPct||0);
  if(r.chronotype==="Night owl")return "Night owl · "+np+"% of runs after 10 PM";
  if(r.chronotype==="Early bird")return "Early bird";
  return np>=20?np+"% of runs after 10 PM":"";}
function phoneChip(d){return !CH.pocket&&D.mobile.startPct>=15?chip(Math.round(D.mobile.startPct)+"% of the threads you opened started on a phone",d,true):"";}

/* the agent's era title, shown on the finale: the cover stays free of anything the reel reveals later */
function era(){return SAFE?N.redactedEraTitle:(N.eraTitle||N.redactedEraTitle);}
var ALL=[
{id:"cover",title:"Cover",bg:"var(--U)",fg:"var(--P)",ac:"var(--V)",dur:0,v:[-44,0],when:function(){return true;},html:function(){
  return '<div class="n yr" data-fit aria-label="'+D.year+'">'+C(String(D.year),.12,.085)+'</div>'+
    '<div class="band b1"><div>'+rep("t3wrapped "+D.year+" ■ ",10)+'</div></div><div class="band b2"><div>'+rep("threads ■ agents ■ tokens ■ handoffs ■ pull requests ■ ",8)+'</div></div>'+
    '<div class="ft"><h2 class="h sm">'+L("Your year in T3 Code.",.5)+'</h2><p class="lb">'+L("Tap to start",1)+'</p></div>';}},

{id:"origin",title:"Day one",bg:"var(--V)",fg:"var(--K)",ac:"var(--U)",dur:7000,v:[-44,0],when:function(){return !!D.origin;},html:function(){
  var o=D.origin,ms=o.ms||[],nt=note("origin");function pc(md){return m1((dayIdx(md)-START)/SPAN)*100;}var jp=pc(o.join);
  var head=o.kind==="days"?L("You showed up "+esc(o.joined)+".",.2)+L("That was "+pl(o.daysIn,"day")+" ago.",.75):L("T3 Code went public "+esc(o.launch)+".",.2)+L("You showed up "+esc(o.joined)+".",.75);
  var hero=o.kind==="before"?'<h3 class="h sm pre">'+L("Here before",1.3)+'</h3><div class="n mega ac" data-fit>'+C(o.lead.replace(/^Here before /,""),1.5,.045)+'</div>'
    :'<div class="n mega ac" data-fit>'+C(o.kind==="days"?pl(o.daysIn,"day"):o.lead,1.45,o.kind==="day"?.07:.045)+'</div>';
  var cap=nt?esc(nt):o.kind==="days"?pl(D.active,"active day")+" this year.":pl(o.daysIn,"day")+" in, "+(D.active>=o.daysIn?"all":D.active+" of them")+" active.";
  var chips=(o.kind==="day"?chip("Week 1",2.7,true):o.kind==="native"?chip(pl(D.active,"active day"),2.7,true):"")+
    (o.badges||[]).map(function(b,i){return chip(esc(b),2.78+i*.08,o.kind!=="day"&&i===0);}).join("")+(o.firstProject?chip("First project: "+priv(o.firstProject),3.1):"");
  return '<div class="c"><h2 class="h">'+head+'</h2>'+
    '<div class="mid grow" style="display:flex;flex-direction:column;justify-content:center">'+hero+'</div>'+
    '<div class="tl"><div class="rail"><div class="ax a" style="--k:grow;--d:.4s;--t:.9s;--e:cubic-bezier(.7,0,.2,1)"></div>'+
    '<div class="ten a" style="left:'+jp.toFixed(2)+'%;--k:grow;--d:1.9s;--t:.8s;--e:cubic-bezier(.7,0,.2,1)"></div>'+
    ms.map(function(m,i){var x=pc(m[0]),rel=m[4]===0?"The day you joined":pl(m[4],"day")+(m[3]?" after you joined":" before you joined");
      return '<button type="button" class="ms '+(m[3]?"here":"past")+(x<24?" l":x>76?" r":"")+' a" data-nonav style="left:'+x.toFixed(2)+'%;--i:'+i+';--k:rise;--d:'+(2.4+i*.09).toFixed(2)+'s;--t:.35s;--e:cubic-bezier(.2,.9,.25,1.2)" aria-expanded="false" aria-label="'+esc(m[2])+', '+esc(m[1])+'. '+rel+'."><i></i><span class="pop"><b>'+esc(m[2])+'</b>'+esc(m[1])+'<small>'+rel+'</small></span></button>';}).join("")+
    '<div class="you'+(jp>78?" r":"")+' a" style="left:'+jp.toFixed(2)+'%;--k:drop;--d:1.25s;--t:.6s;--e:ease-out"><b></b><span>you</span></div></div>'+
    '<div class="mos">'+months(0,NW)+'</div></div>'+
    '<div class="capr"><p class="s cap">'+L(cap,2.5)+'</p>'+(ms.length?'<p class="tip">'+L("Tap a milestone to see what shipped",2.9)+'</p>':"")+'</div>'+
    '<div class="chips">'+chips+'</div></div>';}},

{id:"rhythm",title:"Rhythm",bg:"var(--P)",fg:"var(--K)",ac:"var(--U)",dur:6600,v:[0,-38],when:function(){return D.heat.length>=3;},html:function(){
  var hi=heatInfo(),r=D.rhythm,m=MOB(),hrs=hasHours(),duo=hrs&&!m,sw=hrs&&!duo,cr=chrono();if(!sw)rview=0;
  /* On a wide stage the day's 24 hours sit over the year's calendar. On a phone one shows at a time under a
     Calendar / By hour switch, in the same slot and at the same height. */
  var view=sw?'<div class="rv" id="rv">'+(rview?hourBars(1.2):calHTML(hi))+'</div>':(duo?hourBars(1.2):"")+calHTML(hi);
  return '<div class="c'+(duo?" duo":"")+'"><h2 class="h">'+L("You showed up "+pl(D.active,"day")+".",.2)+'</h2>'+
    (hi.big?'<div class="row"><div class="n hero">'+C(String(D.streak),.6,.1)+'</div><div><h3 class="h sm">'+L("in a row.",.9)+'</h3><p class="s" style="margin:6px 0 4px">'+L(D.streakLive?"Not one day off since "+esc(D.streakStart)+".":"From "+esc(D.streakStart)+", without a day off.",1.05)+'</p></div></div>':'<p class="s" style="margin-top:10px">'+L("Busiest one: "+pl(hi.mx,"run")+".",.7)+'</p>')+
    view+
    '<div class="chips">'+(sw?segHTML("rhy",["Calendar","By hour"],rview,2.2):"")+(r.peakHour?chip("Busiest hour: "+esc(r.peakHour),2.3,true):"")+(cr?chip(cr,2.35):"")+(r.topDay&&!(m&&sw&&cr)?chip("Busiest day: "+esc(r.topDay),2.4):"")+(r.weekendPct>=20&&!(m&&sw)?chip(Math.round(r.weekendPct)+"% of runs on weekends",2.5):"")+'</div></div>';}},

{id:"time",title:"Agent time",bg:"var(--K)",fg:"var(--P)",ac:"var(--V)",dur:7000,v:[0,-24],when:function(){return D.runs>=1&&D.minutes>=1;},html:function(){
  var us=units();if(unit>=us.length)unit=0;var u=us[unit],st=[];
  if(D.run.medianSec>=1)st.push([dur(D.run.medianSec),"median run"]);if(D.run.longestH>=2)st.push([Math.round(D.run.longestH)+" h","longest single run"]);st.push([fmt(D.runs),D.runs===1?"run":"runs"]);
  return '<div class="hook">Meanwhile, your agents kept working.</div>'+
    '<div class="c"><div class="col"><h2 class="h">'+L("Your agents clocked",1.3)+'</h2>'+
    '<div class="n hero" id="atn" data-fit>'+L(ct(u.to,1500,1100,u.f),1.45,"slam")+'</div>'+
    '<h2 class="h" id="atu">'+L(u.unit,1.75)+'</h2><p class="s" id="ats">'+L(u.sub,2)+'</p>'+
    (us.length>1?segHTML("unit",us.map(function(x){return x.k;}),unit,2.35):"")+'</div>'+strip(st,2.55)+'</div>';}},

{id:"tok",title:"Tokens",bg:"var(--K)",fg:"var(--P)",ac:"var(--M)",dur:7400,v:[0,-24],when:function(){return D.tok.total>0;},html:function(){
  var t=D.tok,str=fmt(t.total),o="",k=0,parts=tokParts(),nt=note("tokens"),st=[];
  str.split("").forEach(function(c){if(c===","){o+='<span class="odoC">,</span>';return;}var col="";for(var j=0;j<20;j++)col+="<span>"+(j%10)+"</span>";
    o+='<span class="odoD"><span class="a" style="--k:odo;--n:'+(10+(+c))+';--d:'+(.55+k*.06).toFixed(2)+'s;--t:1.4s;--e:cubic-bezier(.3,.1,.1,1)">'+col+'</span></span>';k++;});
  if(t.hit>0)st.push([t.hit+"%","input cache hit"]);if(t.usd>=1)st.push([priv("$"+fmt(t.usd)),"at API list prices"]);if(t.saved>=100)st.push([priv("$"+B(t.saved,0)),"saved by the cache since "+esc(t.savedSince)]);
  return '<div class="c"><h2 class="h sm">'+L("Your agents used",.3)+'</h2><div class="odo" id="odo" data-fit aria-label="'+str+' tokens">'+o+'</div>'+
    '<div class="big"><div class="n hero" data-fit>'+L(B(t.total),1.55,"slam")+'</div><h2 class="h">'+L("tokens.",1.75)+'</h2></div>'+
    (nt?'<p class="s lnote">'+L(esc(nt),1.95)+'</p>':"")+
    '<div class="split a" id="split" role="img" aria-label="Token mix" style="--k:wipe;--d:2.05s;--t:.9s;--e:cubic-bezier(.7,0,.2,1)">'+parts.map(function(p){return '<i style="flex:'+(p[1]/t.total*1000).toFixed(3)+' 1 0;background:var(--'+p[2]+')"></i>';}).join("")+'</div>'+
    '<div class="legend">'+parts.map(function(p,i){return '<div class="a" style="--k:fade;--d:'+(2.5+i*.07).toFixed(2)+'s;--sc:var(--'+p[2]+')"><b>'+B(p[1],p[1]>=1e9?2:1)+'</b>'+p[0]+'</div>';}).join("")+'</div>'+strip(st,2.9)+'</div>';}},

/* How you talked to your agents: counts only, from the prompts you typed. The cue words come from a fixed list. */
{id:"voice",title:"Your prompt style",bg:"var(--U)",fg:"var(--P)",ac:"var(--V)",dur:7000,v:[0,-38],when:function(){return !!(D.voice&&D.voice.prompts>=25);},html:function(){
  var v=D.voice,cues=v.cues.slice(0,5),st=[],pp=v.politePct;
  if(v.questions>=1)st.push([fmt(v.questions),v.questions===1?"was a question":"were questions"]);
  if(v.att>=1)st.push([fmt(v.att),"came with images or files"]);
  if(v.please+v.thanks>0)st.push([(pp>0&&pp<10?r1(pp):Math.round(pp))+"%","said “please” or “thanks”"]);
  return '<div class="c"><div class="vtop"><div class="vl"><p class="kick">'+L("Your prompt style",.15)+'</p>'+
    '<div class="n hero word" data-fit>'+L(esc(v.style)+".",.35,"slam")+'</div>'+
    '<p class="s">'+L("Your typical prompt: <b>"+pl(v.median,"word")+"</b>.",.75)+L(pl(v.prompts,"prompt")+" this year.",.85)+'</p></div>'+GX("voice")+'</div>'+
    (cues.length?'<div class="vhd a" style="--k:fade;--d:1.05s"><span>Words that came up most</span><span>prompts</span></div>'+
      linkRows(cues.map(function(c){return ["“"+esc(c[0])+"”","",c[1],fmt(c[1])];})):"")+
    strip(st,2.3)+'</div>';}},

{id:"del",title:"Delegation",bg:"var(--V)",fg:"var(--K)",ac:"var(--U)",dur:7600,v:[-44,0],chromeAt:1700,cf2:"var(--P)",bg2:"var(--U)",when:function(){return D.del.agents>=5&&D.del.mult>=2;},html:function(){
  var d=D.del,st=[];
  if(d.levels>=2)st.push([String(d.levels),"levels deep"]);if(d.family>=20)st.push([fmt(d.family),"threads from one root thread"]);if(d.perRun>=5)st.push([fmt(d.perRun),"subagents from a single run"]);
  return '<div class="A a" style="--k:gOut;--d:1.7s;--t:.3s;--e:cubic-bezier(.5,0,.85,.45)"><h2 class="h">'+L("You started",.2)+'</h2><div class="n mega" data-fit>'+C(fmt(d.you),.4,.08)+'</div><h2 class="h">'+L(d.you===1?"thread.":"threads.",.62)+'</h2></div>'+
    '<div class="B a" style="--k:fade;--d:1.95s;--t:.3s;--e:ease"><h2 class="h">'+L("Your agents started",2.1)+'</h2><div class="n hero" data-fit>'+L(ct(d.agents,2200,1000),2.2,"slam")+'</div>'+
    '<p class="s">'+L(esc(note("multiplier"))||(d.levels>=2?"Some of those agents started agents of their own.":"Each one got its own thread."),2.6)+'</p>'+
    '<div class="ratio"><div class="rb a" style="--k:grow;--d:2.9s;--t:.8s;--e:cubic-bezier(.7,0,.2,1)" role="img" aria-label="'+fmt(d.you)+' threads from you, '+fmt(d.agents)+' from your agents"><i class="y" style="flex:'+d.you+' 1 0"></i><i style="flex:'+d.agents+' 1 0"></i></div>'+
    '<div class="rk a" style="--k:fade;--d:3.4s"><span><b>'+fmt(d.you)+'</b> from you</span><span><b>'+fmt(d.agents)+'</b> from your agents</span></div></div>'+
    strip(st,3.3)+'<div class="stamp a" style="--k:pop;--d:2.8s"><div><b>'+Math.round(d.mult)+'×</b><span>for every one<br>of yours</span></div></div></div>';}},

{id:"relay",title:"Relay",bg:"var(--P)",fg:"var(--K)",ac:"var(--R)",dur:6800,v:[0,-38],when:function(){return D.provRuns.length>1&&relayTop()&&relayTop()[2]>=10;},html:function(){
  var t=relayTop(),g=relayGeo(),mi=relayMinor(),nt=note("relay");
  function node(n,p,d,sm,sub){return '<div class="node'+(sm?" sm":"")+'" style="left:'+p[0]+'%;top:'+p[1]+'%"><div class="nd a" style="--k:pop;--d:'+d+'s">'+icon(n)+'</div><p class="a" style="--k:fade;--d:'+(d+.3)+'s"><b>'+esc(n)+'</b>'+sub+'</p></div>';}
  var sa=relaySelf(t[0]),sb=relaySelf(t[1]);
  return '<div class="c"><h2 class="h">'+L(esc(t[0])+" handed work to "+esc(t[1]),.2)+L(ct(t[2],700,1300)+" times.",.45)+'</h2>'+(nt?'<p class="s lnote">'+L(esc(nt),2.1)+'</p>':"")+'<div class="grow"></div>'+
    '<div class="chips">'+chip(D.relay.crossPct+"% of handoffs crossed providers",2.4,true)+chip(fmt(D.relay.cross)+" cross-provider handoffs",2.5)+'</div></div>'+
    node(t[0],g.a,.5,false,sa?fmt(sa)+" to itself":"")+node(t[1],g.b,.62,false,sb?fmt(sb)+" to itself":"")+
    mi.map(function(p,i){return node(p[1],g.minor[i],1.5+i*.12,true,fmt(p[2])+" from "+esc(p[0]));}).join("");}},

/* One chapter, two modes. Linked machines win when they exist; otherwise T3 Connect shows the devices that reached this host. Neither: no scene. */
{id:"fleet",cls:"link",title:"Fleet",bg:"var(--V)",fg:"var(--K)",ac:"var(--U)",dur:6600,v:[-44,0],when:function(){return !!(D.fleet&&D.fleet.machines>=2);},html:function(){
  var f=D.fleet,any=f.list.some(function(m){return m[2]!=null;});
  return '<div class="c"><p class="kick">'+L("Linked machines",.15)+'</p><h2 class="h">'+L("One thread list.",.25)+'</h2><div class="row"><div class="n hero">'+C(String(f.machines),.5,.1)+'</div><div><h3 class="h sm">'+L("machines.",.8)+'</h3><p class="s">'+L(f.handoffs>=1?pl(f.handoffs,"thread")+" moved between machines.":"Each one a full T3 Code environment.",1)+'</p></div></div>'+GX("fleet")+
    linkRows(f.list.map(function(m){return [priv(m[0]),esc(m[1]),any?(m[2]||0):1,m[2]!=null?m[2]+"% of tool calls":""];}))+
    '<div class="chips">'+(f.remoteCalls>=1?chip(pl(f.remoteCalls,"tool call")+" sent to other machines",2.2,true):"")+(f.deviceHosts>1?chip(f.deviceHosts+" device hosts",2.3):"")+phoneChip(2.4)+'</div></div>';}},

{id:"connect",cls:"link",title:"T3 Connect",bg:"var(--V)",fg:"var(--K)",ac:"var(--U)",dur:6600,v:[-44,0],when:function(){return !(D.fleet&&D.fleet.machines>=2)&&!!D.connect;},html:function(){
  var c=D.connect,nt=note("connect")||(CH.pocket?"":note("pocket"));
  return '<div class="c"><p class="kick">'+L("T3 Connect",.15)+'</p><h2 class="h">'+L("One "+esc(c.host)+" host.",.25)+'</h2><div class="row"><div class="n hero">'+C(String(c.count),.5,.1)+'</div><div><h3 class="h sm">'+L("devices on it.",.8)+'</h3><p class="s">'+L("Across "+esc(listAnd(c.os))+".",1)+'</p></div></div>'+GX("connect")+
    linkRows(c.devices.map(function(m){return [esc(m[0]),esc(m[1]),m[2],pl(m[2],"session")];}))+
    (nt?'<p class="s lnote">'+L(esc(nt),2.1)+'</p>':"")+
    '<div class="chips">'+phoneChip(2.2)+chip(pl(c.remote,"remote session"),2.3)+'</div></div>';}},

{id:"peak",title:"Peak",bg:"var(--R)",fg:"var(--K)",ac:"var(--P)",dur:6400,v:[0,-38],when:function(){return D.peak.n>=3;},html:function(){
  var p=D.peak,nt=note("concurrency"),st=[[fmt(p.dayRuns),"runs that day"]];
  if(D.tok.peakDayTok>=1e8)st.push([B(D.tok.peakDayTok),D.tok.peakDay===p.date?"tokens that day":"tokens on "+esc(D.tok.peakDay)+", the heaviest day"]);
  return '<div class="c"><h2 class="h">'+L(esc(p.date)+(p.time?", "+esc(p.time):"")+".",.2)+L("Your busiest moment.",.45)+'</h2>'+
    '<div class="body grow"><div class="lft"><div class="n mega" data-fit><span class="a" style="--k:zoom;--d:2.1s;--t:.45s;--e:cubic-bezier(.2,.8,.2,1);display:inline-block">'+p.n+'</span></div><h3 class="h sm" style="margin-top:8px">'+L("agents at once.",2.3)+'</h3>'+(nt?'<p class="s lnote">'+L(esc(nt),2.5)+'</p>':"")+'</div>'+
    '<div class="tiles" id="tiles" role="img" aria-label="'+p.n+' agents"></div></div>'+strip(st,2.6)+'</div>';}},

{id:"models",title:"Models",bg:"var(--K)",fg:"var(--P)",ac:"var(--V)",dur:7200,v:[-44,0],when:function(){return D.models.length>=2;},html:function(){
  var nt=note("models"),a=D.provRuns[1],b=D.provTok[1];
  if(!nt){if(a&&b&&a[0]===b[0]&&Math.abs(a[1]-b[1])>=8)nt=a[0]+" handled "+Math.round(a[1])+"% of runs and used "+Math.round(b[1])+"% of tokens.";
    else nt=short(D.models[0][0])+" took "+Math.round(D.models[0][3])+"% of your runs.";}
  var mo=modeOpts(),mi=modeIdx(),ev=mode==="month";
  return '<div class="c"><div class="hd"><h2 class="h sm">'+L("The models that did the work.",.2)+'</h2>'+(mo.length>=2?segHTML("mode",mo.map(function(o){return o[1];}),mi,1.6):"")+'</div>'+
    '<div class="rows'+(!ev&&modelList().length<=3?" few":"")+(ev?" ev":"")+'" id="mrows" data-nt="'+esc(nt)+'">'+(ev?evoHTML():modelRows(true))+'</div><p class="s note" id="mnote">'+L(esc(ev?evoNote():nt),1.9)+'</p></div>';}},

{id:"ship",title:"Shipped",bg:"var(--M)",fg:"var(--K)",ac:"var(--U)",dur:6800,v:[0,-38],when:function(){return D.ship.prs>=3;},html:function(){
  var s=D.ship,st=[],nt=note("shipping"),ch="",wf="",wm=Math.round(s.rate);
  for(var wi=0;wi<100;wi++)wf+='<i class="a'+(wi<wm?"":" o")+'" style="--k:pop;--t:.3s;--d:'+(.7+wi*.011).toFixed(3)+'s"></i>';
  if(s.add>=100)st.push(["+"+B(s.add,2),"lines added, −"+B(s.del)+" removed"]);
  if(s.bestDayN>=2)st.push([String(s.bestDayN),"merged on "+esc(s.bestDay)]);if(s.red>=1)st.push([String(s.red),"merged on red CI"]);
  if(s.checkpoints)st.push([fmt(s.checkpoints),"checkpoints"]);if(s.worktrees)st.push([fmt(s.worktrees),"worktrees"]);
  if(st.length>4){ch=chip(st[4][0]+" "+st[4][1],1.5);st=st.slice(0,4);}
  return '<div class="c"><div class="hdr"><div style="flex:1;min-width:0"><div class="n mega" data-fit>'+C(fmt(s.merged),.2,.09)+'</div><h2 class="h" style="margin-top:8px">'+L(s.merged===1?"pull request merged.":"pull requests merged.",.6)+'</h2></div><div class="waffle" id="waffle" role="img" aria-label="'+r1(s.rate)+'% merge rate">'+wf+'</div></div>'+
    '<p class="s">'+L("<b>"+r1(s.rate)+"%</b> of the "+fmt(s.prs)+" you opened.",1.15)+'</p>'+(nt?'<p class="s lnote" style="margin-top:6px">'+L(esc(nt),1.3)+'</p>':"")+
    '<div class="chips">'+(s.topRepo?chip(fmt(s.topRepoPrs)+" of them went to "+priv(s.topRepo),1.4):"")+ch+'</div>'+strip(st,1.7,"w2")+'</div>';}},

{id:"bsides",title:"Also this year",bg:"var(--U)",fg:"var(--P)",ac:"var(--V)",dur:8200,v:[-44,0],when:function(){return bsides().length>=3;},html:function(){
  var m=MOB(),r=bsides().slice(0,m?8:10),nt=note("quirks");if(!m&&r.length%2)r.pop();
  var ml=r.reduce(function(a,x){return Math.max(a,String(x[0]).length);},1);
  /* a short list gets taller rows and bigger numbers, so three rows fill the page instead of floating at the top */
  var few=m?r.length<=4:r.length<=6,k=few?(m?1.22:1.3):1,bw=Math.round((ml<=2?72:ml===3?96:ml===4?118:ml===5?132:152)*k),bwm=Math.round((ml<=2?58:ml===3?76:ml===4?92:ml===5?102:118)*k);
  return '<div class="c"><div class="hd"><h2 class="h">'+L('Also this year<i class="dot" id="dot"></i>',.2)+'</h2>'+(nt?'<p class="s">'+L(esc(nt),.6)+'</p>':"")+'</div>'+
    '<div class="bs'+(few?" few":"")+'" style="--rows:'+(m?r.length:r.length/2)+';--bw:'+bw+'px;--bwm:'+bwm+'px">'+r.map(function(x,i){var d=.45+(m?i:Math.floor(i/2))*.13;return '<div class="a'+(i<2?" ft":"")+'" style="--k:fade;--t:.35s;--d:'+(d-.1).toFixed(2)+'s">'+L('<b>'+esc(x[0])+'</b>',d,"fromL")+L('<span>'+x[1]+'</span>',d+.1)+'</div>';}).join("")+'</div></div>';}},

/* Chapters. Each is the scene behind one card trait and sits where it follows from the scene before it. */
{id:"pocket",cls:"link",title:"Phone",bg:"var(--U)",fg:"var(--P)",ac:"var(--V)",dur:6400,v:[-44,0],when:function(){return !!CH.pocket;},html:function(){
  var m=D.mobile,nt=note("pocket"),rows=[["Phone",m.sessions],["Desktop",m.desktop],["Tablet",m.tablet]].filter(function(r){return r[1]>0;});
  return '<div class="c"><p class="kick">'+L("Phone",.15)+'</p><h2 class="h">'+L((m.startPct>=35?"A lot":"Some")+" of this started on your phone.",.25)+'</h2><div class="row"><div class="n hero">'+C(Math.round(m.startPct)+"%",.5,.1)+'</div><div><h3 class="h sm">'+L("of the threads you opened",.8)+'</h3><p class="s">'+L("started on a phone.",1)+'</p></div></div>'+GX("pocket")+
    (rows.length>=2?linkRows(rows.map(function(r){return [r[0],"",r[1],pl(r[1],"session")];})):"")+
    (nt?'<p class="s lnote">'+L(esc(nt),2.1)+'</p>':"")+'<div class="chips">'+(rows.length<2?chip(pl(m.sessions,"phone session"),2.2,true):"")+'</div></div>';}},

{id:"clock",cls:"link",title:"Scheduled",bg:"var(--M)",fg:"var(--K)",ac:"var(--U)",dur:6400,v:[-44,0],when:function(){return !!CH.clock;},html:function(){
  var c=D.scheduled,nt=note("clock"),pct=D.runs?c.runs/D.runs*100:0,rest=Math.max(0,D.runs-c.runs),per=D.origin&&D.origin.daysIn?c.runs/D.origin.daysIn:0;
  return '<div class="c"><p class="kick">'+L("Scheduled tasks",.15)+'</p><h2 class="h">'+L("Your agents didn't wait for you.",.25)+'</h2><div class="row"><div class="n hero">'+C(fmt(c.runs),.5,.08)+'</div><div><h3 class="h sm">'+L(c.runs===1?"scheduled run.":"scheduled runs.",.8)+'</h3><p class="s">'+L(c.tasks>=1?"Triggered by "+pl(c.tasks,"scheduled task")+".":"All kicked off on a schedule.",1)+'</p></div></div>'+GX("clock")+
    (rest>0?linkRows([["On a schedule","",c.runs,pl(c.runs,"run")],["The rest","",rest,pl(rest,"run")]]):"")+
    (nt?'<p class="s lnote">'+L(esc(nt),2.1)+'</p>':"")+
    '<div class="chips">'+(pct>=1?chip(Math.round(pct)+"% of all your runs",2.2,true):"")+(per>=1?chip("About "+Math.round(per)+" a day since you joined",2.3):"")+'</div></div>';}},

{id:"craft",cls:"link",title:"Deep thread",bg:"var(--P)",fg:"var(--K)",ac:"var(--U)",dur:6600,v:[0,-38],when:function(){return !!CH.craft;},html:function(){
  var ms=D.marathons,top=ms[0],nt=note("craft"),pct=D.runs?top[1]/D.runs*100:0;
  return '<div class="c"><p class="kick">'+L("Longest thread",.15)+'</p><h2 class="h">'+L("One thread kept going.",.25)+'</h2><div class="row"><div class="n hero">'+C(fmt(top[1]),.5,.08)+'</div><div><h3 class="h sm">'+L("runs in one thread.",.8)+'</h3><p class="s">'+L(pct>=5?"That is "+Math.round(pct)+"% of all your runs this year.":"You kept coming back to it.",1)+'</p></div></div>'+GX("craft")+
    linkRows(ms.slice(0,4).map(function(m){return [priv(m[0]),"",m[1],pl(m[1],"run")];}))+
    (nt?'<p class="s lnote">'+L(esc(nt),2.1)+'</p>':"")+'</div>';}},

{id:"hands",cls:"link",title:"Hands on",bg:"var(--R)",fg:"var(--K)",ac:"var(--P)",dur:6400,v:[-44,0],when:function(){return !!CH.hands;},html:function(){
  var t=D.tools,n=t.browser+t.device,nt=note("hands"),rows=[["Browser",t.browser,pl(t.browser,"session")],["Devices",t.device,pl(t.device,"session")]].filter(function(r){return r[1]>0;}),got={},st=[];
  /* Bars compare sessions with sessions, so they show only when both kinds exist. With one kind, what the agents
     brought back is counted in its own units in a stat strip, never on the session bar's scale. */
  if(rows.length<2){[[t.shots,5,"shots",t.shots===1?"screenshot":"screenshots"],[D.quirks.viz,3,"viz","visualizations rendered"],[t.recs,2,"recs","recordings"]]
    .forEach(function(x){if(x[0]>=x[1])st.push([fmt(x[0]),x[3],x[2]]);});
    if(st.length>=2)st.forEach(function(x){got[x[2]]=1;});else st=[];}
  return '<div class="c"><p class="kick">'+L(t.browser&&t.device?"Browser and devices":t.device?"Devices":"Browser",.15)+'</p><h2 class="h">'+L("Your agents drove "+(t.browser&&t.device?"browsers and devices":t.device?"the device":"the browser")+" themselves.",.25)+'</h2><div class="row"><div class="n hero">'+C(fmt(n),.5,.08)+'</div><div><h3 class="h sm">'+L("sessions run by agents.",.8)+'</h3><p class="s">'+L(t.shots>=5&&!got.shots?"They took "+pl(t.shots,"screenshot")+" along the way.":"Clicking through flows and checking their own work.",1)+'</p></div></div>'+
    GX("hands")+(rows.length>=2?linkRows(rows.map(function(r){return [r[0],"",r[1],r[2]];})):strip(st,1.3))+
    (nt?'<p class="s lnote">'+L(esc(nt),2.1)+'</p>':"")+
    '<div class="chips">'+(D.quirks.viz>=3&&!got.viz?chip(pl(D.quirks.viz,"visualization")+" rendered in your threads",2.2,true):"")+(t.recs>=2&&!got.recs?chip(pl(t.recs,"recording"),2.3):"")+'</div></div>';}},

{id:"card",title:"Your card",bg:"var(--K)",fg:"var(--P)",ac:"var(--V)",dur:0,v:[0,-30],when:function(){return true;},html:function(){
  return '<div class="fin">'+
    '<div class="side l"><p class="lb a" style="--k:fade;--d:1.1s">'+(era()?esc(era()):D.year)+'</p><h2 class="h">'+L("Your card.",1.2)+'</h2>'+
    '<p class="s a" style="--k:fade;--d:1.5s">'+(traits().length?"Built from "+esc(listAnd(traits().map(function(t){return t.name;})))+".":"Built from your year in T3 Code.")+'</p></div>'+
    '<div class="scene3d" id="s3d" data-nonav><div class="deal"><div class="tilt" id="tilt"><div class="card'+(flipped?" flip":"")+'" id="card" data-arch="'+ARCH+'"'+(CW[ARCH].mono?' data-mono':'')+' style="'+cwStyle()+'" role="button" tabindex="0" aria-label="Your '+D.year+' card. Press to flip.">'+cardHTML()+'</div></div></div></div>'+
    '<div class="side r" data-nonav>'+
    '<div class="acts a" style="--k:fade;--d:1.7s"><button class="btn f" type="button" data-act="save">Save PNG</button></div>'+
    '<p class="hint a" style="--k:fade;--d:1.9s">Tap the card to flip.</p></div></div>';}}
];

/* ---------- engine state ---------- */
var S=[],idx=0,T=0,last=0,userPaused=false,holdPaused=false,stick=false,chromeFlip=false,barFills=[],SETTLED=4600,IN=140;
function cur(){return scenesEl.querySelector(".scene.on");}
function paused(){return userPaused||holdPaused||!sheet.hidden;}
function ease(x){return 1-Math.pow(1-x,3);}

/* ---------- the kinetic canvas ----------
   One canvas under the type, used only where motion is the point: the hyperspace warp of Agent time, its collapse into
   the token odometer, the relay stream and the peak flock. Every other scene is plain DOM and the canvas is empty.
   When a scene without a formation follows, the squares leave with the outgoing type. Flat fills only. */
var FX=(function(){
  var cv=document.createElement("canvas"),x=cv.getContext("2d"),W=0,H=0,dpr=1,P=[],Gh=[],cur=null,COL={},still=false,MC={},HX={},st={},lf=null,la=-1,exit=null;
  cv.className="fx";cv.setAttribute("aria-hidden","true");stage.insertBefore(cv,scenesEl);
  var seed=20261206;
  function rnd(){seed=seed+0x6D2B79F5|0;var t=Math.imul(seed^seed>>>15,1|seed);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296;}
  function size(){var w=stage.clientWidth,h=stage.clientHeight,d=Math.min(2,window.devicePixelRatio||1);if(w===W&&h===H&&d===dpr)return;W=w;H=h;dpr=d;cv.width=Math.round(W*d);cv.height=Math.round(H*d);x.setTransform(d,0,0,d,0,0);still=false;}
  function cols(){var cs=getComputedStyle(stage);["K","P","V","U","R","M"].forEach(function(k){COL[k]=cs.getPropertyValue("--"+k).trim()||"#ffffff";});}
  function rgb(c){var v=HX[c];if(v)return v;if(c.charAt(0)==="#"){var h=c.slice(1);if(h.length===3)h=h[0]+h[0]+h[1]+h[1]+h[2]+h[2];v=[parseInt(h.slice(0,2),16),parseInt(h.slice(2,4),16),parseInt(h.slice(4,6),16)];}
    else{var m=c.match(/[\d.]+/g)||[0,0,0];v=[+m[0],+m[1],+m[2]];}return HX[c]=v;}
  function mix(a,b,q){if(q<=0||a===b)return a;if(q>=8)return b;var k=a+b+q,v=MC[k];if(v)return v;var A=rgb(a),Z=rgb(b),t=q/8;
    return MC[k]="rgb("+Math.round(A[0]+(Z[0]-A[0])*t)+","+Math.round(A[1]+(Z[1]-A[1])*t)+","+Math.round(A[2]+(Z[2]-A[2])*t)+")";}
  function colOf(p){return p.cp>=1?p.c1:mix(p.c0,p.c1,Math.round(p.cp*8));}
  function mk(px,py){return {x:px,y:py,vx:0,vy:0,s:0,a:0,tx:px,ty:py,ts:0,ta:0,c0:"#000000",c1:"#000000",cp:1,dl:0,age:0,k:.085,dm:.8,oy:0,life:0,gl:400,ga:1,r1:rnd(),r2:rnd(),r3:rnd(),u:0,ang:0,ln:0,w0:4};}
  function clone(p){var q=mk(p.x,p.y);q.vx=p.vx;q.vy=p.vy;q.s=p.s;q.a=p.a;q.c0=p.c0;q.c1=p.c1;q.cp=p.cp;return q;}
  function aim(p,t,o){p.tx=t.x;p.ty=t.y;p.ts=t.s;p.ta=t.a==null?1:t.a;if(t.c!==p.c1){p.c0=colOf(p);p.c1=t.c;p.cp=0;}p.dl=t.dl||0;p.age=0;p.k=o.k||.085;p.dm=o.dm||.8;p.oy=0;}
  function morph(tg,o){o=o||{};var old=P,Mo=old.length,Mn=tg.length,np=new Array(Mn),i,j,p,t;
    if(o.snap){for(j=0;j<Mn;j++){t=tg[j];p=old[j]||mk(t.x,t.y);p.x=p.tx=t.x;p.y=p.ty=t.y;p.vx=p.vy=0;p.s=p.ts=t.s;p.a=p.ta=t.a==null?1:t.a;p.c0=p.c1=t.c;p.cp=1;p.dl=0;p.age=1e6;p.oy=0;np[j]=p;}P=np;Gh=[];still=false;return;}
    if(!Mo){for(j=0;j<Mn;j++){t=tg[j];p=mk(rnd()*W,64+rnd()*(H-110));p.s=t.s;p.a=1;p.c0=p.c1=t.c;aim(p,t,o);np[j]=p;}}
    else if(Mn>=Mo){var used=-1;for(j=0;j<Mn;j++){i=Math.floor(j*Mo/Mn);p=i===used?clone(old[i]):old[i];used=i;aim(p,tg[j],o);np[j]=p;}}
    else{var lastJ=-1;for(i=0;i<Mo;i++){p=old[i];j=Math.floor(i*Mn/Mo);t=tg[j];
      if(j!==lastJ){lastJ=j;aim(p,t,o);np[j]=p;}
      else{p.tx=t.x;p.ty=t.y;p.ts=Math.min(p.s,t.s);p.dl=Math.min(260,t.dl||0);p.age=0;p.k=o.k||.085;p.dm=o.dm||.8;p.oy=0;p.life=0;p.gl=300+p.r3*240;p.ga=p.a;Gh.push(p);}}}
    P=np;if(Gh.length>9000)Gh.splice(0,Gh.length-9000);still=false;}
  function sq(c,a,px,py,s){if(a<=.015||s<=.2)return;if(a>1)a=1;if(a!==la){x.globalAlpha=a;la=a;}if(c!==lf){x.fillStyle=c;lf=c;}
    var w=Math.max(1,Math.round(s*dpr))/dpr,h=s/2;x.fillRect(Math.round((px-h)*dpr)/dpr,Math.round((py-h)*dpr)/dpr,w,w);}
  function step(p,dt,sc,e){var f=Math.pow(p.dm,sc);p.vx=(p.vx+(p.tx-p.x)*p.k*sc)*f;p.vy=(p.vy+(p.ty-p.y)*p.k*sc)*f;p.x+=p.vx*sc;p.y+=p.vy*sc;p.s+=(p.ts-p.s)*e;if(p.cp<1)p.cp=Math.min(1,p.cp+dt/360);}
  function ghosts(dt,sc,e){var n=Gh.length,k=0,i,p;for(i=0;i<n;i++){p=Gh[i];
      if(dt>0){p.age+=dt;if(p.age>=p.dl){step(p,dt,sc,e);p.life+=dt;}}
      if(p.life>=p.gl)continue;sq(colOf(p),p.ga*(1-p.life/p.gl),p.x,p.y,p.s);Gh[k++]=p;}
    Gh.length=k;}
  function box(el){if(!el)return {x:W*.3,y:H*.4,w:W*.4,h:H*.2};var x0=0,y0=0,e=el;while(e&&e!==stage){x0+=e.offsetLeft;y0+=e.offsetTop;e=e.offsetParent;}return {x:x0,y:y0,w:el.offsetWidth,h:el.offsetHeight};}
  function one(tg,opt,init){return [{at:-1e9,tg:tg||[],opt:opt||{},init:init}];}

  var FORMS={
    /* agent time: warp streaks fill the frame at speed from the first frame (a sweep reveals them), then the
       vanishing point pulls aside so the type owns a clean field. On the way out the same streaks keep
       running and fade with the outgoing type; they are never turned into something else. */
    time:{build:function(el,settled){var n=MOB()?190:280,pal=[COL.V,COL.V,COL.P,COL.P,COL.U,COL.R],tg=[];
        for(var j=0;j<n;j++)tg.push({x:W/2,y:H/2,s:4,c:pal[j%6],a:1});
        return one(tg,{},function(){for(var i=0;i<P.length;i++){var p=P[i];p.ang=p.r1*6.2832;p.u=(p.r2+.68*(.55+p.r3))%1;p.a=1;p.c0=p.c1;p.cp=1;}});},
      draw:function(t,dt,sc,c,arr,fade){arr=arr||P;fade=fade==null?1:fade;
        var set=c.settled,tw=set?SETTLED:t+IN,m=MOB(),k=c.kx!=null?c.kx:set?1:ease(m1((tw-960)/560));c.kl=k;
        var cx=W*(.5+(m?0:.26)*k),cy=H*(.5+(m?.34:0)*k),mr=Math.hypot(W,H)*.72,e0=-.3+(m?.97:.8)*k,e1=-.2+(m?.99:.86)*k;x.lineCap="butt";
        for(var i=0;i<arr.length;i++){var p=arr[i],spd=.00034*(.55+p.r3);
          if(dt>0&&!RM){p.u+=dt*spd;if(p.u>1){p.u-=1;p.r1=(p.r1*7.31+.137)%1;p.ang=p.r1*6.2832;}}
          var u=p.u,r=10+Math.pow(u,2.3)*mr,cs=Math.cos(p.ang),sn=Math.sin(p.ang),px=cx+cs*r,py=cy+sn*r,wd=1.5+u*5.5,len=8+u*u*110,v=2.3*Math.pow(u,1.3)*mr*spd*16.7;
          p.x=px;p.y=py;p.vx=cs*v;p.vy=sn*v;p.s=wd;
          var q=m?py/H:px/W,a=Math.min(1,u*3)*(k>0?m1((q-e0)/(e1-e0)):1);if(py<58)a*=m1((py-30)/28);
          p.a=a;a*=fade;if(a<=.02)continue;
          x.globalAlpha=a;x.strokeStyle=p.c1;x.lineWidth=wd;x.beginPath();x.moveTo(px-cs*wd/2,py-sn*wd/2);x.lineTo(px+cs*(len-wd/2),py+sn*(len-wd/2));x.stroke();}
        la=-1;lf=null;}},
    /* relay: squares stream along the handoff arcs and pass under the provider discs; a wavefront leaves the source first */
    relay:{build:function(el,settled){var g=relayGeo(),mi=relayMinor(),m=MOB(),n=m?150:230,tg=[],i;function px(p){return [p[0]/100*W,p[1]/100*H];}
        var A=px(g.a),Z=px(g.b);st.lanes=[{a:A,b:Z,c:px(g.c),w:m?12:18}];
        mi.forEach(function(q,k){var e=px(g.minor[k]);st.lanes.push({a:A,b:e,c:[(A[0]+e[0])/2-14,(A[1]+e[1])/2+(m?30:34)],w:5});});
        var nm=st.lanes.length-1;
        for(i=0;i<n;i++){var z=i%12,ln=(nm>=1&&z===0)?1:(nm>=2&&z===1)?2:0,u=hash(i),l=st.lanes[ln],v=1-u;
          tg.push({x:v*v*l.a[0]+2*v*u*l.c[0]+u*u*l.b[0],y:v*v*l.a[1]+2*v*u*l.c[1]+u*u*l.b[1],s:ln?4:5+hash(i+5)*3,c:ln?COL.K:(i%4===0?COL.R:COL.K),a:1,ln:ln,u:u});}
        return one(tg,{k:.15,dm:.72},function(){for(var j=0;j<P.length;j++){var p=P[j];p.ln=tg[j].ln;p.u=tg[j].u;if(!settled){p.x=p.tx;p.y=p.ty;p.vx=p.vy=0;p.a=0;p.age=1e6;}}});},
      tick:function(t,dt,sc,c){var done=c.settled||RM,snap=done&&!st.sn,f0=done?9:(t-700)/800,f1=done?9:(t-1600)/700;st.sn=1;
        for(var i=0;i<P.length;i++){var p=P[i],l=st.lanes[p.ln]||st.lanes[0],wrap=false;
          if(dt>0&&!RM){p.u+=dt*(p.ln?.00016:.00024)*(.7+p.r3*.6);if(p.u>=1){p.u-=1;wrap=true;}}
          var u=p.u,v=1-u,j=(p.r2-.5)*l.w;p.tx=v*v*l.a[0]+2*v*u*l.c[0]+u*u*l.b[0]+j*.3;p.ty=v*v*l.a[1]+2*v*u*l.c[1]+u*u*l.b[1]+j;
          if(wrap){p.x=p.tx;p.y=p.ty;p.vx=p.vy=0;p.a=0;}else if(snap){p.x=p.tx;p.y=p.ty;p.vx=p.vy=0;}
          p.ta=u>(p.ln?f1:f0)?0:Math.max(0,p.ln?Math.min(1,(u-.34)*9,(1-u)*14):Math.min(1,u*14,(1-u)*14));}
        return true;}},
    /* peak: one square per concurrent agent; they fly in from the edges as a loose flock, then lock into a block */
    peak:{build:function(el,settled){var b=box(el.querySelector("#tiles")),n=Math.min(120,D.peak.n),m=MOB(),gap=m?4:6,cols=Math.max(2,Math.ceil(Math.sqrt(n*b.w/Math.max(40,b.h)))),rows=Math.ceil(n/cols),
          cell=Math.min((b.w-(cols-1)*gap)/cols,(b.h-(rows-1)*gap)/rows,m?44:66),y0=b.y+b.h-rows*(cell+gap)+gap,x0=b.x+b.w-cols*(cell+gap)+gap,tg=[];
        st.cx=b.x+b.w/2;st.cy=b.y+b.h/2;st.R=Math.min(b.w,b.h)*.46;
        for(var i=0;i<n;i++)tg.push({x:x0+(i%cols)*(cell+gap)+cell/2,y:y0+Math.floor(i/cols)*(cell+gap)+cell/2,s:cell,c:i%7===3?COL.P:COL.K,a:1});
        st.tg=tg;return one(tg,{k:.06,dm:.82},function(){if(settled)return;for(var j=0;j<P.length;j++){var p=P[j];
          if(j%2){p.x=W+14+p.r1*90;p.y=H*(.3+.6*p.r2);}else{p.x=W*(.45+.55*p.r1);p.y=H+14+p.r2*90;}p.vx=p.vy=0;p.s=8+p.r3*5;p.a=1;p.age=0;p.dl=230+j*5;}});},
      tick:function(t,dt,sc,c){if(c.settled||RM)return false;var n=P.length;if(t>1100+n*9+1400)return false;
        for(var i=0;i<n;i++){var p=P[i],g=st.tg[i];if(!g)continue;
          if(t<1100+i*9){var ang=p.r1*6.2832+t*.0026*(.5+p.r2)*(i%2?1:-1),rr=st.R*(.25+p.r3*.9)*(1+.2*Math.sin(t*.003+i));p.tx=st.cx+Math.cos(ang)*rr;p.ty=st.cy+Math.sin(ang)*rr*.8;p.ts=8+p.r3*5;p.k=.06;p.dm=.82;}
          else{p.tx=g.x;p.ty=g.y;p.ts=g.s;p.k=.16;p.dm=.7;}}
        return true;}}
  };
  function apply(ph,snap){var o=ph.opt||{};o.snap=!!snap;morph(ph.tg,o);if(ph.init)ph.init();}
  /* Nothing on the canvas bridges two scenes. Squares drift along the transition's vector with the outgoing type and
     fade; a drawn effect (the warp) keeps running for 320 ms while it fades on the same vector. */
  function release(v){exit=null;if(!v){P=[];Gh=[];still=false;return;}
    if(cur&&cur.form.draw&&P.length){cur.kx=cur.kl;exit={form:cur.form,c:cur,P:P,v:v,t:0};P=[];still=false;return;}
    for(var i=0;i<P.length;i++){var p=P[i];if(p.a<=.02||p.s<=.2)continue;
      p.tx=p.x+v[0]*1.4;p.ty=p.y+v[1]*1.4;p.ts=p.s*.9;p.dl=0;p.age=0;p.k=.04;p.dm=.82;p.oy=0;p.life=0;p.gl=240;p.ga=p.a;Gh.push(p);}
    P=[];still=false;}
  function leaving(dt,sc){var ex=exit;if(!ex)return;ex.t+=dt;var q=1-ex.t/320;if(q<=0){exit=null;return;}
    var g=1-q;x.save();x.translate(ex.v[0]*1.4*g,ex.v[1]*1.4*g);ex.form.draw(T,dt,sc,ex.c,ex.P,q*q);x.restore();la=-1;lf=null;}
  function enter(sc,el,settled,v){size();cols();var f=FORMS[sc.id];st={};
    if(settled){P=[];Gh=[];exit=null;x.clearRect(0,0,W,H);still=true;}
    else release(v);
    if(!f){cur=null;return;}
    cur={form:f,phases:f.build(el,settled,false),ph:0,settled:settled,el:el};
    if(settled){apply(cur.phases[cur.phases.length-1],true);cur.ph=cur.phases.length;frame(0);}
    else{apply(cur.phases[0],false);cur.ph=1;}}
  function frame(dt){var sc=Math.min(2.4,dt/16.7),t=T,i,p,n;
    if(!cur){if(exit||Gh.length||!still){x.clearRect(0,0,W,H);la=-1;lf=null;leaving(dt,sc);ghosts(dt,sc,1-Math.pow(.8,sc));x.globalAlpha=1;still=!Gh.length&&!exit;}return;}
    var f=cur.form;
    while(cur.ph<cur.phases.length&&t>=cur.phases[cur.ph].at)apply(cur.phases[cur.ph++],false);
    var live=f.tick?f.tick(t,dt,sc,cur)!==false:false;
    if(still&&!live&&!Gh.length&&!f.draw&&!exit)return;
    x.clearRect(0,0,W,H);la=-1;lf=null;var e=1-Math.pow(.8,sc),moving=exit?1:0;leaving(dt,sc);
    if(f.draw){f.draw(t,dt,sc,cur);ghosts(dt,sc,e);x.globalAlpha=1;return;}
    for(i=0,n=P.length;i<n;i++){p=P[i];
      if(dt>0){p.age+=dt;
        if(p.age>=p.dl){step(p,dt,sc,e);p.a+=(p.ta-p.a)*e;
          if(Math.abs(p.tx-p.x)<.06&&Math.abs(p.ty-p.y)<.06&&Math.abs(p.vx)<.03&&Math.abs(p.vy)<.03&&Math.abs(p.ts-p.s)<.05&&Math.abs(p.ta-p.a)<.01&&p.cp>=1){p.x=p.tx;p.y=p.ty;p.s=p.ts;p.a=p.ta;p.vx=p.vy=0;}else moving++;}
        else{var h=Math.pow(.9,sc);p.vx*=h;p.vy*=h;p.x+=p.vx*sc;p.y+=p.vy*sc;moving++;}}
      sq(colOf(p),p.a,p.x,p.y+p.oy,p.s);}
    ghosts(dt,sc,e);x.globalAlpha=1;still=!moving&&dt>0;}
  return {enter:enter,frame:frame,count:function(){return P.length;},probe:function(){return {n:P.length,ghosts:Gh.length,exit:!!exit,still:still,w:W,h:H,pts:P.slice(0,4000).map(function(p){return [Math.round(p.x),Math.round(p.y),Math.round(p.s*10)/10,Math.round(p.a*100)/100];})};}};
})();

/* ---------- engine ---------- */
function build(){pickChapters();
  S=ALL.filter(function(s){return s.when();}).sort(function(a,b){return SEQ.indexOf(a.id)-SEQ.indexOf(b.id);});
  var ids=S.map(function(s){return s.id;}),got=[],used={};TR={};
  traits().forEach(function(t){var h=HOST[t.k]||[];for(var i=0;i<h.length;i++){var j=ids.indexOf(h[i]);if(j>=0&&!used[h[i]]){used[h[i]]=1;got.push([j,h[i],t.name]);break;}}});
  got.sort(function(a,b){return a[0]-b[0];}).forEach(function(g,i){TR[g[1]]={name:g[2],n:i+1,m:got.length};});
  barsEl.innerHTML=S.map(function(s,i){return '<button type="button" role="tab" data-go="'+i+'" aria-label="'+esc(s.title)+'"><i><b></b></i></button>';}).join("");
  barFills=barsEl.querySelectorAll("b");}
function traitTag(sc,settled){var t=TR[sc.id];trt.hidden=!t;trt.parentNode.parentNode.parentNode.classList.toggle("tr",!!t);if(!t)return;
  trt.className="trt";trt.innerHTML='<span>Card trait'+(t.m>1?" "+t.n+" of "+t.m:"")+'</span><b>'+esc(t.name)+'</b>';if(!settled){void trt.offsetWidth;trt.className="trt live";}}
function chromeSet(sc,second){stage.style.setProperty("--cf",second?sc.cf2:sc.fg);stage.style.setProperty("--cbg",second?sc.bg2:sc.bg);}
function setBg(c,snap){if(snap){stage.classList.add("snap");stage.style.backgroundColor=c;void stage.offsetWidth;stage.classList.remove("snap");}else stage.style.backgroundColor=c;}
function fitAll(el){var f=el.querySelectorAll("[data-fit]");for(var i=0;i<f.length;i++){var e=f[i];e.style.fontSize="";var m=e.querySelector(".ln")||e,cw=m.clientWidth,sw=m.scrollWidth;
  if(cw>0&&sw>cw+1){var fs=parseFloat(getComputedStyle(e).fontSize);e.style.fontSize=Math.floor(fs*cw/sw*.97)+"px";}}}
function go(i,settled,first){
  i=Math.max(0,Math.min(S.length-1,i|0));var prev=first?null:S[idx],back=!first&&i<idx;idx=i;var sc=S[i];settled=!!settled||RM;
  /* the shared vector: forward uses the incoming scene's, back retraces the one that brought us here */
  var pv=back&&prev&&prev.v?prev.v:(sc.v||[-44,0]),v=back?[-pv[0],-pv[1]]:pv;
  /* entering Agent time is the one cut: a diagonal sweep straight into full-frame warp */
  var sweep=!settled&&!first&&!back&&sc.id==="time";
  var el=document.createElement("section");el.className="scene s-"+sc.id+(sc.cls?" s-"+sc.cls:"")+(settled?" settled":first?" first":sweep?" cutin":"");el.setAttribute("aria-label",sc.title);
  el.style.setProperty("--bg",sc.bg);el.style.setProperty("--fg",sc.fg);el.style.setProperty("--ac",sc.ac);
  el.style.setProperty("--vx",v[0]+"px");el.style.setProperty("--vy",v[1]+"px");
  el.innerHTML=sc.html();
  var olds=scenesEl.querySelectorAll(".scene"),was=getComputedStyle(stage).backgroundColor;
  el.classList.add("on");scenesEl.appendChild(el);
  T=settled?SETTLED:first?0:-IN;stick=settled;chromeFlip=!!(settled&&sc.cf2);chromeSet(sc,chromeFlip);
  fitAll(el);drawGX(el);traitTag(sc,settled);ptr0=ptr.slice();
  FX.enter(sc,el,settled,sweep?null:v);
  for(var k=0;k<olds.length;k++){var n=olds[k];if(settled||first||n.classList.contains("out")||n.classList.contains("swept"))n.remove();
    else{n.classList.remove("on");
      if(sweep){n.style.background=was;n.classList.add("swept");}
      else{n.style.setProperty("--vx",v[0]+"px");n.style.setProperty("--vy",v[1]+"px");n.classList.add("out");}
      (function(n){setTimeout(function(){if(n.parentNode)n.remove();},sweep?580:360);})(n);}}
  setBg(chromeFlip?sc.bg2:sc.bg,settled||first||sweep);
  rp.hidden=!(i===S.length-1&&S.length>1);sh.hidden=sc.id==="cover";stage.classList.toggle("at-card",sc.id==="card");
  if(sc.id==="card"){
    if(!safeTouched&&!SAFE){SAFE=true;sf.setAttribute("aria-pressed","true");el.querySelector("#card").innerHTML=cardHTML();toast("Safe to share is on. Names are hidden.");}
    bindCard(el);}
  updCounters();updBars();
}
function rerender(){var t=T,s=stick;go(idx,true);T=Math.max(t,SETTLED);stick=s;}
function updBars(){for(var k=0;k<barFills.length;k++){var v=k<idx?1:k>idx?0:(S[idx].dur?Math.max(0,Math.min(1,T/S[idx].dur)):idx===S.length-1?1:0);barFills[k].style.transform="scaleX("+v+")";}}
function updCounters(){var el=cur();if(!el)return;var cs=el.querySelectorAll(".ct");for(var k=0;k<cs.length;k++){var c=cs[k],to=+c.getAttribute("data-to"),at=+c.getAttribute("data-at"),len=+c.getAttribute("data-len");
  c.textContent=fnum(to*ease(m1((T-at)/len)),c.getAttribute("data-f"));}}
function setPausedUI(){stage.classList.toggle("paused",paused());stage.classList.toggle("holding",holdPaused);pp.setAttribute("aria-label",userPaused?"Play":"Pause");pp.title=userPaused?"Play":"Pause";
  ppi.innerHTML=userPaused?'<path d="M4.5 2.5v11l9-5.5z"/>':'<rect x="3.2" y="2.5" width="3.2" height="11" rx="1"/><rect x="9.6" y="2.5" width="3.2" height="11" rx="1"/>';}
function next(){if(idx<S.length-1)go(idx+1);}
function prev(){go(idx>0?idx-1:0);}
function loop(now){var dt=Math.min(64,now-last);last=now;var p=paused();
  if(!p){T+=dt;var sc=S[idx];if(sc.chromeAt&&!chromeFlip&&T>=sc.chromeAt){chromeFlip=true;chromeSet(sc,true);setBg(sc.bg2,false);}
    if(sc.dur&&!stick&&T>=sc.dur&&idx<S.length-1)go(idx+1);}
  updCounters();updBars();FX.frame(p?0:dt);requestAnimationFrame(loop);}
var toastT=0;
function toast(m){toastEl.textContent=m;toastEl.classList.add("show");clearTimeout(toastT);toastT=setTimeout(function(){toastEl.classList.remove("show");},2800);}

/* ---------- story navigation: edge tap, swipe, press-and-hold ---------- */
var down=null,holdTimer=0;
stage.addEventListener("pointerdown",function(e){if(e.target.closest("button,[data-nonav]"))return;down={x:e.clientX,y:e.clientY,held:false};clearTimeout(holdTimer);
  holdTimer=setTimeout(function(){if(down){down.held=true;holdPaused=true;setPausedUI();}},260);});
function endPtr(e,cancel){clearTimeout(holdTimer);if(!down)return;var d=down;down=null;if(d.held){holdPaused=false;setPausedUI();return;}if(cancel)return;
  var dx=e.clientX-d.x,dy=e.clientY-d.y;if(Math.abs(dx)>42&&Math.abs(dx)>Math.abs(dy)){if(dx<0)next();else if(idx>0)prev();return;}
  if(Math.abs(dx)>12||Math.abs(dy)>12)return;if(S[idx].id==="cover"){next();return;}var r=stage.getBoundingClientRect();
  if(e.clientX-r.left<r.width*.3&&idx>0)prev();else next();}
stage.addEventListener("pointerup",function(e){endPtr(e,false);});
stage.addEventListener("pointercancel",function(e){endPtr(e,true);});
stage.addEventListener("pointerleave",function(e){if(down&&down.held)endPtr(e,true);});
stage.addEventListener("contextmenu",function(e){if(down&&down.held)e.preventDefault();});
stage.addEventListener("keydown",function(e){if(e.target.closest&&e.target.closest("button,#card")&&(e.key===" "||e.key==="Enter"))return;
  if(e.key==="ArrowRight"){next();e.preventDefault();}else if(e.key==="ArrowLeft"){prev();e.preventDefault();}
  else if((e.key===" "||e.key==="Enter")&&S[idx].id==="cover"){next();e.preventDefault();}
  else if(e.key===" "){userPaused=!userPaused;setPausedUI();e.preventDefault();}else if(e.key==="Home"){go(0);}else if(e.key==="End"){go(S.length-1);}});
pp.addEventListener("click",function(){userPaused=!userPaused;setPausedUI();});
rp.addEventListener("click",function(){userPaused=false;setPausedUI();go(0);});
sh.addEventListener("click",function(){if(S[idx].id==="card")savePNG();else shareSlide();});
sf.addEventListener("click",function(){SAFE=!SAFE;safeTouched=true;sf.setAttribute("aria-pressed",String(SAFE));rerender();toast(SAFE?"Safe to share is on. Names are hidden.":"Safe to share is off.");});
$("sheetClose").addEventListener("click",function(){sheet.hidden=true;setPausedUI();});

/* ---------- in-scene controls ---------- */
function closeMarks(keep){var o=stage.querySelectorAll(".ms.open");for(var k=0;k<o.length;k++)if(o[k]!==keep){o[k].classList.remove("open");o[k].setAttribute("aria-expanded","false");}}
/* a mark holds the scene only when the pointer was moved onto it. A pointer that was already resting there when the
   scene arrived is not a choice, and must not stop the reel. */
var ptr=[-9,-9],ptr0=[-9,-9];
function markUsed(e){var m=e.target.closest&&e.target.closest(".ms");if(!m)return;
  if(e.type==="pointermove"){ptr=[e.clientX,e.clientY];if(Math.abs(ptr[0]-ptr0[0])+Math.abs(ptr[1]-ptr0[1])<5)return;}
  stick=true;m.parentNode.parentNode.classList.add("used");}
stage.addEventListener("pointermove",function(e){ptr=[e.clientX,e.clientY];markUsed(e);});stage.addEventListener("pointerdown",function(e){ptr=[e.clientX,e.clientY];});
stage.addEventListener("focusin",markUsed);
stage.addEventListener("click",function(e){
  var mk=e.target.closest(".ms");closeMarks(mk);
  if(mk){var on=!mk.classList.contains("open");mk.classList.toggle("open",on);mk.setAttribute("aria-expanded",String(on));stick=true;mk.parentNode.parentNode.classList.add("used");return;}
  var g=e.target.closest("[data-go]");if(g){go(+g.getAttribute("data-go"));return;}
  var a=e.target.closest("[data-act]");if(!a)return;var act=a.getAttribute("data-act"),i=+a.getAttribute("data-i"),el=cur();
  if(act==="unit"){unit=i;stick=true;var u=units()[unit];
    el.querySelector("#atn").innerHTML='<span class="ln"><span>'+ct(u.to,Math.round(T),450,u.f)+'</span></span>';
    el.querySelector("#atu").innerHTML='<span class="ln"><span>'+u.unit+'</span></span>';el.querySelector("#ats").innerHTML='<span class="ln"><span>'+u.sub+'</span></span>';
    press(a);fitAll(el);
  }else if(act==="mode"){var box=el.querySelector("#mrows"),old={};[].forEach.call(box.children,function(r){var bi=r.querySelector(".bar i");old[r.getAttribute("data-k")]=[r.getBoundingClientRect().top,bi?bi.getBoundingClientRect().width:0];});
    var nm=(modeOpts()[i]||["runs"])[0],was=mode;if(nm===was)return;mode=nm;stick=true;press(a);box.classList.add("settled");
    var mn=el.querySelector("#mnote");if(mn)mn.innerHTML='<span class="ln"><span>'+esc(mode==="month"?evoNote():box.getAttribute("data-nt"))+'</span></span>';
    box.classList.toggle("ev",mode==="month");
    box.classList.toggle("few",mode!=="month"&&modelList().length<=3);
    if(mode==="month"){box.innerHTML=evoHTML();if(RM)return;
      [].forEach.call(box.querySelectorAll(".estk"),function(c,n){if(c.animate)c.animate([{transform:"scaleY(0)"},{transform:"none"}],{duration:620,easing:"cubic-bezier(.7,0,.2,1)",delay:n*45,fill:"backwards"});});
      [].forEach.call(box.querySelectorAll(".ebx b,.ekey"),function(c,n){if(c.animate)c.animate([{opacity:0},{opacity:1}],{duration:260,delay:380+n*30,fill:"backwards"});});return;}
    box.innerHTML=modelRows(false);
    [].forEach.call(box.children,function(r,n){var o=old[r.getAttribute("data-k")],dy=o==null?0:o[0]-r.getBoundingClientRect().top,bi=r.querySelector(".bar i"),nw=bi?bi.getBoundingClientRect().width:0;if(RM||!r.animate)return;
      if(o&&o[1]&&nw)bi.animate([{transform:"scaleX("+(o[1]/nw).toFixed(3)+")"},{transform:"none"}],{duration:560,easing:"cubic-bezier(.3,1.2,.5,1)",delay:n*18,fill:"backwards"});
      r.animate(o==null?[{opacity:0},{opacity:1}]:[{transform:"translateY("+dy+"px)"},{transform:"none"}],{duration:520,easing:"cubic-bezier(.3,1.25,.5,1)",delay:n*18,fill:"backwards"});});
  }else if(act==="rhy"){if(rview===i)return;rview=i;stick=true;var rv=el.querySelector("#rv");press(a);
    if(rv){var h0=rv.offsetHeight;if(rview)rv.style.setProperty("--rvh",Math.max(150,h0)+"px");rv.innerHTML=rview?hourBars(.05):calHTML(heatInfo(),0);}
  }else if(act==="flip"){flip();
  }else if(act==="save"){savePNG();
  }else if(act==="copy"){copyBlend();}
});
function press(b){var s=b.parentNode.querySelectorAll("button");for(var k=0;k<s.length;k++)s[k].setAttribute("aria-pressed",String(s[k]===b));}
function flip(){flipped=!flipped;var el=cur(),c=el.querySelector("#card");
  if(c)c.classList.toggle("flip",flipped);}
function bindCard(el){var s3=el.querySelector("#s3d"),card=el.querySelector("#card");
  s3.addEventListener("click",function(e){if(e.target.closest("button"))return;flip();});
  card.addEventListener("keydown",function(e){if(e.key==="Enter"||e.key===" "){flip();e.preventDefault();e.stopPropagation();}});
}
function copyBlend(){var code=cur().querySelector("#blend");
  function fail(){try{var r=document.createRange();r.selectNodeContents(code);var s=getSelection();s.removeAllRanges();s.addRange(r);}catch(_){}toast("Copy is blocked here. The code is selected: press Ctrl or Cmd + C.");}
  try{if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(D.blend).then(function(){toast("Blend code copied.");},fail);else fail();}catch(_){fail();}}

/* ---------- PNG export: the card is redrawn on a canvas, so it works in sandboxed frames and on iOS ---------- */
function plain(h){return String(h).replace(/<[^>]+>/g,"").replace(/&lt;/g,"<").replace(/&gt;/g,">").replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/&amp;/g,"&");}
function renderPNG(){
  var Wd=1080,Hd=1350,cv=document.createElement("canvas");cv.width=Wd;cv.height=Hd;
  var x=cv.getContext("2d"),F=CW[ARCH],fam=getComputedStyle(stage).fontFamily,mono="ui-monospace,Menlo,Consolas,monospace",X0=17,XW=258,y;
  function font(w,s,f){x.font=w+" "+s+"px "+(f||fam);try{x.letterSpacing=f?"0px":(-.022*s).toFixed(2)+"px";}catch(_){}}
  function rr(a,b,w,h,r){x.beginPath();x.moveTo(a+r,b);x.arcTo(a+w,b,a+w,b+h,r);x.arcTo(a+w,b+h,a,b+h,r);x.arcTo(a,b+h,a,b,r);x.arcTo(a,b,a+w,b,r);x.closePath();}
  function txt(s,a,b,col,al){x.fillStyle=col;x.textAlign=al||"left";x.fillText(s,a,b);}
  function bar(a,b,w,h,col){x.fillStyle=col;x.fillRect(a,b,w,h);}
  function clip(s,mw){s=String(s);if(!mw||x.measureText(s).width<=mw)return s;while(s.length>3&&x.measureText(s+"…").width>mw)s=s.slice(0,-1);return s+"…";}
  function ptxt(s,a,b,col,mw,fs){if(SAFE){bar(a,b-fs*.78,Math.min(mw,Math.max(36,String(s).length*fs*.46)),fs*.92,col);return;}txt(clip(s,mw),a,b,col);}
  function wrap(s,a,b,mw,lh,col){var ws=s.split(" "),line="";ws.forEach(function(w){var t=line?line+" "+w:w;if(x.measureText(t).width>mw&&line){txt(line,a,b,col);b+=lh;line=w;}else line=t;});if(line){txt(line,a,b,col);b+=lh;}return b;}
  function drawIcon(name,a,b,s,col){var svg=ICONS[name];if(!svg)return;var vb=/viewBox="([^"]+)"/.exec(svg);if(!vb)return;var v=vb[1].split(/\s+/).map(Number),sc=s/Math.max(v[2],v[3]);
    x.save();x.translate(a,b);x.scale(sc,sc);x.translate(-v[0],-v[1]);
    var fa=/<svg[^>]*\sfill="([^"]+)"/.exec(svg),base=fa&&fa[1]!=="currentColor"&&fa[1]!=="none"&&!F.mono?fa[1]:col;
    if(name==="Antigravity"&&!F.mono){var g=x.createLinearGradient(2,22,22,2);g.addColorStop(0,"#3b82f6");g.addColorStop(.55,"#10b981");g.addColorStop(1,"#c5f82a");base=g;}
    var re=/<path([^>]*)>/g,m;while((m=re.exec(svg))){var d=/\sd="([^"]+)"/.exec(m[1]);if(!d)continue;var op=/opacity="([^"]+)"/.exec(m[1]);x.globalAlpha=op?+op[1]:1;x.fillStyle=base;
      try{x.fill(new Path2D(d[1]),/evenodd/.test(m[1])?"evenodd":"nonzero");}catch(_){}}
    x.restore();x.globalAlpha=1;}
  x.fillStyle=F.poster;x.fillRect(0,0,Wd,Hd);
  var k=2.84;x.save();x.translate((Wd-292*k)/2,36);x.scale(k,k);x.textBaseline="alphabetic";
  rr(0,0,292,440,18);x.fillStyle=F.rim;x.fill();rr(3,3,286,434,15);x.fillStyle=F.cb;x.fill();
  if(!flipped){
    var top3=traits(),provs=D.provRuns.map(function(p){return p[0];});
    font(800,11);txt("t3wrapped",X0,30,F.ct);font(600,9.5,mono);txt(D.year+" / 1 of 1",X0+XW,30,F.ct,"right");
    var ay=40,ah=132;x.save();rr(X0,ay,XW,ah,10);x.clip();x.fillStyle=F.art;x.fillRect(X0,ay,XW,ah);
    font(900,150);try{x.letterSpacing="-13px";}catch(_){}txt(String(D.year).slice(2),X0+XW+2,ay+ah+12,F.yr,"right");
    emblemDraw(x,X0,ay,F);
    x.restore();
    font(900,26);var lines=[""];FP.name.split(" ").forEach(function(w){var t=lines[lines.length-1]?lines[lines.length-1]+" "+w:w;if(x.measureText(t).width>XW&&lines[lines.length-1])lines.push(w);else lines[lines.length-1]=t;});
    y=ay+ah+34;lines.slice(0,2).forEach(function(l){txt(l,X0,y,F.ct);y+=25;});
    y-=3;var px=X0;font(800,10.5);
    (top3.length?top3.map(function(d){return d.name;}):["Solo"]).forEach(function(nm,i){var w=x.measureText(nm).width+15;rr(px,y-11,w,16,8);if(i===0){x.fillStyle=F.ca;x.fill();txt(nm,px+7.5,y+1,F.cat);}else{x.strokeStyle=F.ct;x.lineWidth=1.5;x.stroke();txt(nm,px+7.5,y+1,F.ct);}px+=w+5;});
    ORDER.forEach(function(kk,i){x.globalAlpha=FP.by[kk]?1:.22;bar(X0+XW-(7-i)*10+3,y-7,7,7,F.ct);});x.globalAlpha=1;
    y+=15;bar(X0,y,XW,2,F.ct);y+=35;
    var cp=cardPair();font(900,30);txt(cp[0][0],X0,y,F.ct);txt(cp[1][0],X0+XW/2+4,y,F.ct);
    font(600,10.5);txt(cp[0][1],X0,y+14,F.ct);txt(cp[1][1],X0+XW/2+4,y+14,F.ct);
    y+=25;x.globalAlpha=.35;bar(X0,y,XW,1.5,F.ct);x.globalAlpha=1;y+=25;
    FP.slots.forEach(function(c,i){var cx=X0+i*(XW+8)/3;font(900,19);txt(c[0],cx,y,F.ct);font(600,10.5);wrap(c[1],cx,y+13,78,11.5,F.ct);});
    var bx=X0;font(800,9.5);FP.badges.forEach(function(b){var w=x.measureText(b).width+12;x.globalAlpha=.12;rr(bx,387,w,15,3);x.fillStyle=F.ct;x.fill();x.globalAlpha=1;txt(b,bx+6,398,F.ct);bx+=w+4;});
    provs.forEach(function(p,i){drawIcon(p,X0+i*23,410,15,F.ct);});font(700,10.5);txt(cardSpan(),X0+XW,422,F.ct,"right");
  }else{
    var rd=readLine();font(900,22);txt("Side B",X0+1,38,F.ct);font(700,11);txt("Longest threads",X0+XW-1,38,F.ct,"right");bar(X0+1,46,XW-2,2,F.ct);
    y=68;D.marathons.slice(0,rd?3:4).forEach(function(m,i){font(600,9.5,mono);txt(String(i+1),X0+1,y,F.ct);font(800,13.5);ptxt(m[0],X0+26,y,F.ct,150,13.5);
      font(700,10.5);txt(pl(m[1],"run"),X0+XW-1,y,F.ct,"right");x.globalAlpha=.28;bar(X0+1,y+9,XW-2,1.5,F.ct);x.globalAlpha=1;y+=29;});
    if(rd){font(800,12.5);y=wrap(rd,X0+1,y+3,XW-2,15.5,F.ct)+4;}
    if(D.models[0]){font(600,10.5);txt("Most used model",X0+1,y+2,F.ct);font(900,27);txt(clip(short(D.models[0][0]),XW-2),X0+1,y+29,F.ct);}
    font(500,11.5);y=wrap(plain(credits()),X0+1,y+50,XW-2,16,F.ct);
    var lx=X0+1;liner().forEach(function(c){font(900,19);txt(plain(c[0]),lx,356,F.ct);var w1=x.measureText(c[0]).width;font(600,10.5);txt(c[1],lx,370,F.ct);lx+=Math.max(w1,x.measureText(c[1]).width)+16;});
    if(D.effort.highPct>=60){x.save();x.translate(X0+XW-58,354);x.rotate(-3*Math.PI/180);bar(-56,-16,112,31,"#000");bar(-54,-14,108,27,"#fff");bar(-54,1,108,1.5,"#000");font(900,10);try{x.letterSpacing="0.3px";}catch(_){}txt("HIGH REASONING",0,-2.5,"#000","center");font(900,7.5);try{x.letterSpacing="0.2px";}catch(_){}txt(D.effort.highPct+"% OF THE TIME",0,10,"#000","center");x.restore();}
    bar(X0+1,386,XW-2,2,F.ct);font(700,10.5);txt("T3 Blend code",X0+1,402,F.ct);font(500,10,mono);txt(clip(D.blend,XW-2),X0+1,418,F.ct);
  }
  x.restore();
  font(800,26);txt("t3wrapped "+D.year,Wd/2,Hd-26,F.pt,"center");
  return cv;
}
function openPNGSheet(url,fname,msg){
  $("sheetImg").src=url;$("sheetMsg").textContent=msg;
  sheet.hidden=false;setPausedUI();
  try{var a=document.createElement("a");a.href=url;a.download=fname;document.body.appendChild(a);a.click();a.remove();}catch(_){}
}
function savePNG(){var url;
  try{url=renderPNG().toDataURL("image/png");}catch(err){toast("This viewer blocked the PNG export.");return;}
  openPNGSheet(url,"t3wrapped-"+D.year+".png",(SAFE&&flipped?"Thread names are hidden in this image. ":"")+"If no download started, press and hold the image (or right-click it) to save.");
}
function shareSlide(){
  var sc=S[idx],w=stage.clientWidth,h=stage.clientHeight;
  if(!sc||!w||!h)return;
  var clone=stage.cloneNode(true);
  clone.classList.add("snap");
  [].forEach.call(clone.querySelectorAll(".bars,.tb,.sheet,.toast,.seg,.tip,.scene:not(.on)"),function(n){n.remove();});
  var act=clone.querySelector(".scene.on");if(act)act.classList.add("settled");
  /* ensure counters show final values if shared mid-entrance */
  [].forEach.call(clone.querySelectorAll(".ct"),function(c){c.textContent=fnum(+c.getAttribute("data-to"),c.getAttribute("data-f"));});
  var origCv=stage.querySelector("canvas#fx"),cloneCv=clone.querySelector("canvas#fx");
  if(origCv&&cloneCv){try{var im=document.createElement("img");im.src=origCv.toDataURL("image/png");im.style.cssText="position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:1";cloneCv.replaceWith(im);}catch(_){cloneCv.remove();}}
  clone.style.width=w+"px";clone.style.height=h+"px";clone.style.maxWidth="none";clone.style.borderRadius="0px";
  var css=[].map.call(document.querySelectorAll("style"),function(s){return s.textContent;}).join("\n");
  var xhtml=new XMLSerializer().serializeToString(clone);
  var svg='<svg xmlns="http://www.w3.org/2000/svg" width="'+w+'" height="'+h+'"><foreignObject width="100%" height="100%"><div xmlns="http://www.w3.org/1999/xhtml"><style>'+css+'</style>'+xhtml+'</div></foreignObject></svg>';
  var img=new Image();
  img.onload=function(){
    try{var cv=document.createElement("canvas");cv.width=w*2;cv.height=h*2;var x=cv.getContext("2d");x.scale(2,2);x.drawImage(img,0,0,w,h);
      var url=cv.toDataURL("image/png");
      openPNGSheet(url,"t3wrapped-"+D.year+"-"+sc.id+".png",(SAFE?"Safe to share is on. ":"")+"If no download started, press and hold the image (or right-click it) to save.");
    }catch(_){toast("This viewer blocked slide image export. Try Save PNG on the final card.");}};
  img.onerror=function(){toast("Could not render this slide as a PNG here.");};
  img.src="data:image/svg+xml;charset=utf-8,"+encodeURIComponent(svg);
}

/* ---------- resize, hooks, start ---------- */
var lastW=stage.clientWidth,rz=0;
if(window.ResizeObserver)new ResizeObserver(function(){var w=stage.clientWidth;if(Math.abs(w-lastW)<2)return;lastW=w;clearTimeout(rz);rz=setTimeout(rerender,80);}).observe(stage);
window.__wrappedJump=function(index,settled){if(settled===undefined)settled=true;go(index,!!settled);return {count:S.length,title:S[idx].title,id:S[idx].id};};
window.__wrappedPNG=function(){return renderPNG().toDataURL("image/png");};
window.__wrappedProbe=function(){return FX.probe();};
build();go(0,false,true);requestAnimationFrame(function(n){last=n;loop(n);});
})();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# wrapped_data.json -> the reel's compact view
# ---------------------------------------------------------------------------

LAUNCH_ISO = "2026-03-01"
# the cue words the extractor counts; anything else in voice.counts is ignored, so no free text can reach the page
VOICE_CUES = ("actually", "test", "fix", "ship", "wait", "nice", "sorry", "please", "thanks")
VOICE_STYLES = ("One-liner", "Direct", "Detailed", "Spec writer")
_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def _hourly(rows: Any) -> list[int]:
    """Runs per local hour, 0-23, as 24 ints. Older extracts have no hourly table, and an all-zero one says nothing: both give []."""
    out = [0] * 24
    for i, row in enumerate(rows if isinstance(rows, list) else []):
        h, v = (row.get("hour", i), row.get("runs")) if isinstance(row, dict) else (i, row)
        try:
            h = int(h)
        except (TypeError, ValueError):
            continue
        if 0 <= h < 24:
            out[h] += max(0, _int(v))
    return out if sum(out) > 0 else []


def _num(v: Any, default: float = 0) -> float:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def _int(v: Any) -> int:
    return int(round(_num(v)))


def _day(iso: str | None) -> date | None:
    try:
        return datetime.strptime(str(iso)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _long_day(d: date, year: int) -> str:
    return f"{_MONTHS[d.month - 1]} {d.day}" + ("" if d.year == year else f", {d.year}")


def _short_day(d: date, year: int) -> str:
    return f"{_MONTHS[d.month - 1][:3]} {d.day}" + ("" if d.year == year else f" {d.year}")


# What shipped and when. The Day one timeline shows these, and the origin headline is built from them.
MILESTONES = (
    ("2026-03-01", "Public Alpha"),
    ("2026-04-14", "Nightlies"),
    ("2026-07-14", "T3 Connect"),
    ("2026-10-03", "Orchestrator V2"),
    ("2026-10-15", "v0.1.0 Stable"),
)


def _origin_story(first: date, days_after_launch: int, year: int) -> dict[str, Any]:
    """Frame the join date by the earliest release the user was already here for, so nobody reads as late.
    Each release still ahead of them on arrival is its own badge."""
    if first.year != year or str(year) != LAUNCH_ISO[:4]:
        return {"kind": "days", "lead": "", "badges": []}
    iso = first.isoformat()
    ahead = [name for d, name in MILESTONES[1:] if iso < d]
    badges = ["Pre-" + name for name in ahead if not name.startswith("v0.1.0")]
    if days_after_launch <= 7:
        return {"kind": "day", "lead": f"Day {max(1, days_after_launch)}", "badges": badges}
    if days_after_launch <= 31:
        return {"kind": "month", "lead": "Founding month", "badges": badges}
    if ahead and ahead[0].startswith("v0.1.0"):
        return {"kind": "before", "lead": "Here before v0.1.0.", "badges": ["V2 Nightly"]}
    if ahead:
        return {"kind": "before", "lead": f"Here before {ahead[0]}.", "badges": badges}
    return {"kind": "native", "lead": "V2 Native.", "badges": []}


def _archetype(fp: dict[str, Any]) -> str:
    """The card's colourway key: the top dimension's mode once it reaches 45, else craft or solo."""
    known = {"swarm", "relay", "fleet", "connect", "pocket", "clock", "hands", "ship", "craft", "solo"}
    if fp.get("arch") in known:
        return fp["arch"]
    dims = [d for d in fp.get("dims") or [] if isinstance(d, dict)]
    if dims:
        top = min(dims, key=lambda d: _int(d.get("rank")))
        mode = top.get("mode") or top.get("k")
        if _int(top.get("score")) >= 45 and mode in known:
            return mode
    return "craft" if "Craftsperson" in str(fp.get("name") or "") else "solo"



def _fingerprint(data: dict[str, Any]) -> dict[str, Any]:
    fp = data.get("fingerprint")
    if not (isinstance(fp, dict) and isinstance(fp.get("dims"), list)):
        try:  # data files written by an older extractor carry no fingerprint
            from extract_wrapped import compute_fingerprint

            fp = compute_fingerprint(data)
        except Exception:
            fp = {"dims": [], "name": (data.get("persona") or {}).get("name") or "The Solo Act", "badges": [], "slots": []}
    fp = dict(fp)
    fp["arch"] = _archetype(fp)
    return fp


def _voice(vo: Any) -> dict[str, Any] | None:
    """Aggregate prompt counts only. The style is one of four fixed words and the cues come from a fixed list."""
    if not isinstance(vo, dict) or _int(vo.get("prompts")) <= 0:
        return None
    med = _int(vo.get("medianWords"))
    style = vo.get("style") if vo.get("style") in VOICE_STYLES else (
        "One-liner" if med <= 12 else "Direct" if med <= 28 else "Detailed" if med <= 60 else "Spec writer")
    counts = vo.get("counts") if isinstance(vo.get("counts"), dict) else {}
    cues = sorted(([k, _int(counts.get(k))] for k in VOICE_CUES if _int(counts.get(k)) > 0), key=lambda c: (-c[1], VOICE_CUES.index(c[0])))
    return {
        "prompts": _int(vo.get("prompts")),
        "median": med,
        "style": style,
        "questions": _int(vo.get("questions")),
        "att": _int(vo.get("withAttachments")),
        "please": _int(counts.get("please")),
        "thanks": _int(counts.get("thanks")),
        "politePct": round(_num(vo.get("politePct")), 1),
        "cues": cues,
    }


def _evolution(rows: Any) -> list[Any]:
    """[short month, total runs, [[provider, runs], ...]] in calendar order, or [] when there are fewer than two months."""
    out = []
    months = sorted((m for m in rows or [] if isinstance(m, dict) and re.match(r"^\d{4}-\d{2}$", str(m.get("month") or ""))), key=lambda m: m["month"])
    years = {m["month"][:4] for m in months}
    for m in months:
        provs = sorted(([str(k), _int(v)] for k, v in (m.get("providers") or {}).items() if _int(v) > 0), key=lambda x: -x[1])
        total = max(_int(m.get("total")), sum(x[1] for x in provs))
        if total <= 0:
            continue
        lab = _MONTHS[int(m["month"][5:]) - 1][:3] + (" ’" + m["month"][2:4] if len(years) > 1 else "")
        out.append([lab, total, provs])
    return out if len(out) >= 2 else []


def adapt(data: dict[str, Any]) -> dict[str, Any]:
    """Flatten wrapped_data.json into the small object the reel reads. Every field has a default,
    so a casual one-provider account and a data file from an older extractor both build."""
    year = _int(data.get("year")) or datetime.now().year
    ys = str(year)
    td = data.get("timeDilation") or {}
    org = data.get("origin") or {}
    tok = data.get("tokens") or {}
    th = data.get("threads") or {}
    rel = data.get("relay") or {}
    con = data.get("concurrency") or {}
    mod = data.get("models") or {}
    sh = data.get("shipping") or {}
    qk = data.get("quirks") or {}
    cp = data.get("controlPlane") or {}
    rh = data.get("rhythm") or {}
    hm = data.get("heatmap") or {}

    heat: dict[date, int] = {}
    for row in hm.get("days") or []:
        d = _day(row.get("date"))
        if d and d.year == year and _int(row.get("count")) > 0:
            heat[d] = _int(row.get("count"))

    end = _day(hm.get("endDay")) or (max(heat) if heat else None) or _day(data.get("generatedAt")) or date(year, 12, 31)
    if end.year != year:
        end = date(year, 12, 31)
    start = _day(LAUNCH_ISO) if ys == LAUNCH_ISO[:4] else date(year, 1, 1)
    if heat and min(heat) < start:
        start = date(year, 1, 1)
    if end < start:
        end = start

    # longest run of consecutive active days, from the same days the calendar draws
    streak = streak_len = 0
    streak_start = streak_end = None
    run_start = None
    prev = None
    for d in sorted(heat):
        if prev and (d - prev).days == 1:
            streak_len += 1
        else:
            streak_len, run_start = 1, d
        if streak_len > streak:
            streak, streak_start, streak_end = streak_len, run_start, d
        prev = d

    origin = None
    first = _day(org.get("firstSeenIsoDay")) if org.get("available") else None
    if first:
        after = _int(org.get("daysAfterLaunch"))
        first_iso = first.isoformat()
        origin = {
            "joined": _long_day(first, year),
            "joinedShort": _short_day(first, year),
            "launch": _long_day(_day(LAUNCH_ISO), year),
            "day": after,
            "daysIn": max(1, _int(org.get("daysOnT3"))),
            "firstProject": org.get("firstProject") or "",
            "join": max(first, start).strftime("%m-%d"),
            # [month-day, short date, what shipped, was the user already here, days between it and the join]
            "ms": [
                [d[5:], _short_day(_day(d), year), name, first_iso <= d, abs((_day(d) - first).days)]
                for d, name in MILESTONES
                if d[:4] == ys and start.isoformat() <= d <= end.isoformat()
            ],
        }
        origin.update(_origin_story(first, after, year))

    hours = _num(td.get("computeHours"))
    has_tok = bool(tok.get("available")) and _num(tok.get("totalTokens")) > 0
    peak_day = tok.get("peakTokenDay") or {}
    tokens = {
        "total": _int(tok.get("totalTokens")) if has_tok else 0,
        "cached": _int(tok.get("cachedInputTokens")),
        "fresh": _int(tok.get("uncachedInputTokens")),
        "writes": _int(tok.get("cacheCreationTokens")),
        "out": _int(tok.get("outputTokens")),
        "reasoning": _int(tok.get("reasoningTokens")),
        "hit": _num(tok.get("cacheHitRatePct")),
        "usd": _int(tok.get("estimatedApiValueUsd")),
        "saved": _int(tok.get("cacheSavingsUsd")),
        "savedSince": tok.get("cacheSavingsSince") or "",
        "peakDay": peak_day.get("label") or "",
        "peakDayTok": _int(peak_day.get("tokens")),
    }

    peak_at = str(con.get("peakConcurrentAt") or "")
    peak_date, _, peak_time = peak_at.partition(" · ")
    peak_date = re.sub(r",\s*\d{4}$", "", peak_date.strip())

    top_repo = ((sh.get("topPrRepos") or [{}])[0]) if sh.get("topPrRepos") else {}
    best = sh.get("bestMergeDay") or {}
    walls = qk.get("limitWalls") or {}
    lor = qk.get("leftOnRead") or {}
    lev = qk.get("leverage") or {}
    eff = qk.get("effortDial") or {}
    reply = _num(lor.get("medianReplyMinutes"))

    connect = None
    cn = cp.get("connect") or {}
    if cn.get("active") and cn.get("devices"):
        devs = [[str(d.get("label") or "Device"), str(d.get("os") or ""), _int(d.get("sessions"))] for d in cn["devices"][:5]]
        connect = {
            "host": {"macOS": "Mac", "Windows": "Windows", "Linux": "Linux"}.get(str(cn.get("hostOs") or cp.get("hostOs") or ""), "desktop"),
            "devices": devs,
            "os": [str(o) for o in cn.get("osList") or []][:5],
            "count": max(_int(cn.get("pairedDevices")), len(devs)),
            "remote": _int(cn.get("remoteSessions")),
        }

    fleet = None
    fl = cp.get("fleet") or {}
    if _int(fl.get("machines")) >= 2 and fl.get("list"):
        fleet = {
            "machines": _int(fl.get("machines")),
            "handoffs": _int(fl.get("handoffs")),
            "remoteCalls": _int(fl.get("remoteCalls")),
            "deviceHosts": _int(fl.get("deviceHosts")),
            "list": [
                [str(m.get("label") or "Machine"), str(m.get("kind") or ""), (_int(m["sharePct"]) if m.get("sharePct") is not None else None)]
                for m in fl["list"][:5]
            ],
        }

    return {
        "year": year,
        "span": {
            "start": start.strftime("%m-%d"),
            "end": end.strftime("%m-%d"),
            "endLabel": _long_day(end, year),
            "endShort": _short_day(end, year),
        },
        "origin": origin,
        "active": _int(td.get("activeDays")) or len(heat),
        "streak": streak,
        "streakStart": _long_day(streak_start, year) if streak_start else "",
        "streakLive": bool(streak_end and (end - streak_end).days <= 1),
        "timedDays": _int(td.get("v2ActiveDays")) or _int(td.get("activeDays")),
        "hours": _int(hours),
        "minutes": _int(hours * 60),
        "agentDays": round(_num(td.get("computeDays")), 1),
        "perDay": round(_num(td.get("avgAgentHoursPerActiveDay")), 1),
        "runs": _int(td.get("totalRuns")),
        "run": {"medianSec": _int(td.get("medianRunSeconds")), "longestH": round(_num(td.get("longestRunHours")), 1)},
        "tok": tokens,
        "provTok": [[str(p.get("provider")), _num(p.get("sharePct"))] for p in tok.get("byProvider") or []],
        "provRuns": [[str(p.get("name")), _num(p.get("sharePct"))] for p in mod.get("providers") or []],
        "del": {
            "you": _int(th.get("userStarted")),
            "agents": _int(th.get("agentStarted")),
            "mult": _num(th.get("multiplierRatio")),
            "levels": _int(th.get("delegationLevels")),
            "family": _int(th.get("largestFamily")),
            "perRun": _int(th.get("maxSubagentsPerRun")),
        },
        "relay": {
            "pairs": [[str(p.get("from")), str(p.get("to")), _int(p.get("count"))] for p in (rel.get("pairs") or [])[:12]],
            "cross": _int(rel.get("crossProviderCount")),
            "crossPct": _num(rel.get("crossProviderPct")),
        },
        "peak": {"n": _int(con.get("peakConcurrent")), "date": peak_date, "time": peak_time.strip(), "dayRuns": _int(con.get("peakDayRuns"))},
        "models": [[str(m.get("model")), str(m.get("provider")), _int(m.get("runs")), _num(m.get("sharePct"))] for m in (mod.get("topModels") or [])[:6]],
        "modelsTok": [
            [str(m.get("model")), str(m.get("provider")), _int(m.get("tokens")), _num(m.get("sharePct"))]
            for m in (tok.get("topModelsByTokens") or [])[:6]
        ] if has_tok else [],
        "ship": {
            "prs": _int(sh.get("totalPrs")),
            "merged": _int(sh.get("mergedPrs")),
            "rate": _num(sh.get("mergeRatePct")),
            "worktrees": _int(sh.get("worktrees")),
            "checkpoints": _int(sh.get("checkpoints")),
            "add": _int(sh.get("additions")),
            "del": _int(sh.get("deletions")),
            "bestDay": best.get("label") or "",
            "bestDayN": _int(best.get("count")),
            "red": _int(sh.get("mergedOnRed")),
            "topRepo": str(top_repo.get("repo") or "").split("/")[-1],
            "topRepoPrs": _int(top_repo.get("count")),
        },
        "marathons": [[str(m.get("title") or "Untitled thread"), _int(m.get("runs"))] for m in (sh.get("marathonThreads") or [])[:4]],
        "effort": {"highPct": _num(eff.get("highPlusPct")), "low": _int(eff.get("low"))},
        "quirks": {
            "shell": _int(lev.get("shellCommands")),
            "cmdPerMsg": _int(lev.get("commandsPerMessage")),
            "toolFailed": _int(qk.get("toolCallsFailed")),
            "completion": _num(qk.get("completionRatePct")),
            "prompts": _int(qk.get("approvalPrompts")),
            "limitWalls": _int(walls.get("count")),
            "limitMonth": walls.get("topMonth") or "",
            "limitMonthN": _int(walls.get("topMonthCount")),
            "compactions": _int(qk.get("compactions")),
            "questions": _int(lor.get("totalQuestions")),
            "medianReply": int(reply) if reply == int(reply) else round(reply, 1),
            "pending": _int(lor.get("pending")),
            "viz": _int(qk.get("visualizations")),
            "projects": _int(qk.get("newProjects")),
        },
        "mobile": {
            "sessions": _int(cp.get("mobileSessions")),
            "startPct": _num(cp.get("mobileStartPct")),
            "tablet": _int(cp.get("tabletSessions")),
            "desktop": _int(cp.get("desktopSessions")),
        },
        "scheduled": {"tasks": _int(cp.get("scheduledTasks")), "runs": _int(cp.get("scheduledRuns"))},
        "tools": {
            "browser": _int(cp.get("browserSessions")),
            "device": _int(cp.get("deviceSessions")),
            "shots": _int(cp.get("browserScreenshots")),
            "recs": _int(cp.get("browserRecordings")),
        },
        "rhythm": {"peakHour": rh.get("peakHourLabel") or "", "topDay": rh.get("topWeekday") or "", "weekendPct": _num(rh.get("weekendPct")),
                   "hourly": _hourly(rh.get("hourly")),
                   "chronotype": rh.get("chronotype") if rh.get("chronotype") in ("Night owl", "Early bird", "Afternoon builder", "All-hours") else "",
                   "nightPct": _num(rh.get("nightPct"))},
        "voice": _voice(data.get("voice")),
        "evo": _evolution(mod.get("monthlyEvolution")),
        "connect": connect,
        "fleet": fleet,
        "heat": [[d.strftime("%m-%d"), n] for d, n in sorted(heat.items())],
        "fp": _fingerprint(data),
        "blend": str(data.get("blendCode") or ""),
    }


def _js(obj: Any) -> str:
    """JSON that is safe inside a <script> block: no markup characters survive, so no name can close the tag."""
    return (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace(" ", "\\u2028")
        .replace(" ", "\\u2029")
    )


def build_html(data: dict[str, Any], notes: dict[str, Any] | None = None) -> str:
    """Return the complete self-contained reel for one wrapped_data.json. Notes are optional and validated."""
    view = adapt(data)
    values = {"DATA": _js(view), "NOTES": _js(sanitize_notes(notes, data)), "YEAR": str(view["year"])}
    return re.sub(r"__(DATA|NOTES|YEAR)__", lambda m: values[m.group(1)], TEMPLATE)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the t3wrapped reel for T3 Code (one self-contained HTML file)")
    parser.add_argument("data_json", type=Path, help="Path to wrapped_data.json")
    parser.add_argument("--notes", type=Path, default=None, help="Optional agent-authored liner notes JSON")
    parser.add_argument("--out", type=Path, default=Path("wrapped_preview.html"), help="Output HTML path")
    args = parser.parse_args()

    data = json.loads(args.data_json.read_text(encoding="utf-8"))
    notes = json.loads(args.notes.read_text(encoding="utf-8")) if args.notes and args.notes.exists() else None
    out_html = build_html(data, notes=notes)
    args.out.write_text(out_html, encoding="utf-8")
    print(f"Wrote {args.out} ({len(out_html):,} bytes)")


if __name__ == "__main__":
    main()
