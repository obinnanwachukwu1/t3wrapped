#!/usr/bin/env python3
"""
T3 Code Wrapped — Local Read-Only Data Extractor (v5, audited metrics + T3 Connect)

Unofficial community skill for T3 Code.
Reads ONLY aggregate metadata from ~/.t3/userdata/statev2.sqlite (URI mode=ro),
optional token usage caches (scan, antigravity, cursor), and non-sensitive file counts.

NEVER accesses secrets/, credentials, API keys, message bodies, pairing material
(auth_connect_devices.client_json, peer_environment_links.secret_name / urls_json),
device-host files, or connection-catalog.json.
Cross-platform: works on macOS, Linux, and Windows.
"""

from __future__ import annotations

import argparse
import base64
import glob
import json
import math
import os
import platform
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone, tzinfo
from pathlib import Path
from typing import Any


PROVIDER_LABELS = {
    "claudeAgent": "Claude",
    "claude": "Claude",
    "codex": "Codex",
    "antigravity": "Antigravity",
    "cursor": "Cursor",
    "grok": "Cursor",
    "opencode": "OpenCode",
    "fx": "fx",
    "kiro": "Kiro",
    "muse": "Muse Code",
    "pi": "Pi",
}

def load_model_manifest(userdata_dir: Path) -> dict[str, str]:
    """Read T3 Code's own local model-manifest.json for official model display names."""
    names: dict[str, str] = {}
    p = userdata_dir / "model-manifest.json"
    if not p.exists():
        return names
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        manifest = doc.get("manifest") if isinstance(doc, dict) else None
        providers = (manifest or {}).get("providers") if isinstance(manifest, dict) else None
        if isinstance(providers, dict):
            for pdata in providers.values():
                for entry in (pdata or {}).get("models") or []:
                    slug = entry.get("slug")
                    name = entry.get("name")
                    if isinstance(slug, str) and isinstance(name, str) and slug and name:
                        names[slug] = name
    except Exception:
        pass
    return names


_CANONICAL_PROVIDERS = {
    "claudeagent": "claudeAgent",
    "claude": "claudeAgent",
    "codex": "codex",
    "antigravity": "antigravity",
    "cursor": "cursor",
    "grok": "cursor",
    "opencode": "opencode",
    "fx": "fx",
    "kiro": "kiro",
    "muse": "muse",
    "pi": "pi",
}


def canonical_provider(prov: str | None, instance_id: str | None = None) -> str:
    """Normalize provider or UUID-suffixed provider_instance_id (e.g. codex:uuid) to its provider family."""
    for raw in (prov, instance_id):
        if not raw or not isinstance(raw, str):
            continue
        s = raw.strip()
        if not s or s.lower() == "unknown":
            continue
        low = s.lower()
        if low in _CANONICAL_PROVIDERS:
            return _CANONICAL_PROVIDERS[low]
        head = re.split(r"[:/\-_@.\s]", low, maxsplit=1)[0]
        if head in _CANONICAL_PROVIDERS:
            return _CANONICAL_PROVIDERS[head]
    for raw in (prov, instance_id):
        if raw and isinstance(raw, str) and raw.strip():
            return raw.strip()
    return "unknown"


def pretty_provider(pid: str | None) -> str:
    if not pid:
        return "Unknown"
    fam = canonical_provider(pid)
    return PROVIDER_LABELS.get(fam, PROVIDER_LABELS.get(pid, fam))


_UPPER_TOKENS = {"gpt", "ai", "oss", "xl", "r1", "v1", "v2", "v3"}


def pretty_model(model: str | None, manifest_names: dict[str, str] | None = None) -> str:
    if not model:
        return "Unknown"
    raw = str(model).strip()
    if "/" in raw:
        raw = raw.split("/", 1)[1]
    if manifest_names:
        if raw in manifest_names:
            return manifest_names[raw]
        stripped = re.sub(r"-(?:20\d{6}|20\d{2}-\d{2}-\d{2}|latest)$", "", raw)
        if stripped in manifest_names:
            return manifest_names[stripped]
    # Algorithmic humanizer for any uncatalogued, nightly, or future model slug
    s = re.sub(r"-(?:20\d{6}|20\d{2}-\d{2}-\d{2}|latest)$", "", raw)
    # claude-<family>-<maj>-<min> -> Claude <Family> <maj>.<min>
    m_cl = re.match(r"^claude-([a-z]+)-(\d+)(?:-(\d+))?(?:-(.+))?$", s, re.I)
    if m_cl:
        fam = m_cl.group(1).capitalize()
        ver = f"{m_cl.group(2)}.{m_cl.group(3)}" if m_cl.group(3) else m_cl.group(2)
        tail = (" " + " ".join(w.capitalize() for w in m_cl.group(4).split("-"))) if m_cl.group(4) else ""
        return f"Claude {fam} {ver}{tail}"
    # gpt-<ver>[-rest] -> GPT-<ver> [Rest]
    m_gpt = re.match(r"^gpt-(\d+(?:\.\d+)?)(?:-(.+))?$", s, re.I)
    if m_gpt:
        ver = m_gpt.group(1)
        tail = (" " + " ".join(w.upper() if w.lower() in _UPPER_TOKENS else w.capitalize() for w in m_gpt.group(2).split("-"))) if m_gpt.group(2) else ""
        return f"GPT-{ver}{tail}"
    # grok-<ver>-(low|medium|high) -> Grok <ver>
    m_gr = re.match(r"^grok-(\d+(?:\.\d+)?)(?:-(?:low|medium|high))?$", s, re.I)
    if m_gr:
        return f"Grok {m_gr.group(1)}"
    parts = [p for p in s.split("-") if p]
    if parts and parts[0].lower() == "gpt" and len(parts) >= 2:
        parts = parts[1:]  # e.g. gpt-daybreak-blue-latest -> Daybreak Blue
    out: list[str] = []
    for tok in parts:
        low = tok.lower()
        if re.match(r"^\d+(?:\.\d+)?$", tok):
            out.append(tok)
        elif low in _UPPER_TOKENS:
            out.append(tok.upper())
        elif re.match(r"^o\d+$", low):
            out.append(low)
        else:
            out.append(tok.capitalize())
    return " ".join(out) if out else raw


def parse_iso(ts: str | None) -> datetime | None:
    if not ts or len(ts) < 19:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def short_day(iso_day: str | None) -> str | None:
    """'2026-11-20' -> 'Nov 20' (no zero padding, same on every platform)."""
    if not iso_day:
        return None
    try:
        d = datetime.strptime(iso_day[:10], "%Y-%m-%d")
    except ValueError:
        return None
    return f"{d.strftime('%b')} {d.day}"


def table_exists(cur: sqlite3.Cursor, name: str) -> bool:
    row = cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def to_local(dt: datetime, local_tz: tzinfo | None = None) -> datetime:
    """Convert an aware UTC/ISO datetime to local time using the DST rules in effect on that date."""
    return dt.astimezone(local_tz)


def local_dt_for(ts_str: str | None, local_tz: tzinfo | None = None) -> datetime | None:
    dt = parse_iso(ts_str)
    return to_local(dt, local_tz) if dt else None


def in_local_year(ts_str: str | None, year: int | None, local_tz: tzinfo | None = None) -> bool:
    """True when ts_str falls inside `year` in local time (or when year is None / timestamp unparseable)."""
    if year is None or not ts_str:
        return True
    ldt = local_dt_for(ts_str, local_tz)
    if ldt is not None:
        return ldt.year == year
    return ts_str.startswith(f"{year}-")


def detect_local_tz_offset_hours() -> float:
    local_now = datetime.now().astimezone()
    offset = local_now.utcoffset()
    return (offset.total_seconds() / 3600.0) if offset else 0.0


def find_userdata_dir(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    env_dir = os.environ.get("T3_DATA_DIR")
    if env_dir:
        cand = Path(env_dir).expanduser()
        return cand / "userdata" if (cand / "userdata").exists() else cand
    return Path.home() / ".t3" / "userdata"


def _latest_versioned_file(userdata_dir: Path, pattern: str) -> Path | None:
    matches = sorted(
        userdata_dir.glob(pattern),
        key=lambda p: int(re.search(r"v(\d+)", p.name).group(1)) if re.search(r"v(\d+)", p.name) else 0,
        reverse=True,
    )
    return matches[0] if matches else None


def extract_token_usage(
    userdata_dir: Path,
    year: int | None,
    local_tz: tzinfo | None = None,
    manifest_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Read unified multi-provider token usage across scan, Antigravity, and Cursor caches."""
    empty = {
        "available": False,
        "totalTokens": 0,
        "uncachedInputTokens": 0,
        "cachedInputTokens": 0,
        "cacheCreationTokens": 0,
        "outputTokens": 0,
        "reasoningTokens": 0,
        "cacheHitRatePct": 0.0,
        "estimatedApiValueUsd": 0.0,
        "records": 0,
        "byProvider": [],
        "topModelsByTokens": [],
        "peakTokenDay": None,
        "cacheSavingsUsd": 0.0,
        "cacheSavingsSince": None,
    }

    rates_doc: dict[str, Any] = {}
    rates_path = userdata_dir / "usage-model-rates.json"
    if rates_path.exists():
        try:
            raw_rates = json.loads(rates_path.read_text(encoding="utf-8"))
            rates_doc = raw_rates.get("document") or {}
        except Exception:
            rates_doc = {}

    rate_cache: dict[str, tuple[float, float, float, float] | None] = {}
    pretty_cache: dict[str, str] = {}
    ts_bucket_cache: dict[int, tuple[int, str]] = {}

    def lookup_rate_tuple(model_id: str) -> tuple[float, float, float, float] | None:
        if model_id in rate_cache:
            return rate_cache[model_id]
        res: tuple[float, float, float, float] | None = None
        if model_id and rates_doc:
            for key in (model_id, f"anthropic/{model_id}", f"openai/{model_id}", f"google/{model_id}", f"xai/{model_id}"):
                r = rates_doc.get(key)
                if isinstance(r, dict):
                    in_r = float(r.get("input_cost_per_token") or 0.0)
                    out_r = float(r.get("output_cost_per_token") or 0.0)
                    cr_r = float(r.get("cache_read_input_token_cost") or 0.0)
                    cc_r = float(r.get("cache_creation_input_token_cost") or in_r)
                    res = (in_r, cr_r, cc_r, out_r)
                    break
        rate_cache[model_id] = res
        return res

    def pretty_model_cached(model_id: str) -> str:
        val = pretty_cache.get(model_id)
        if val is None:
            val = pretty_model(model_id, manifest_names)
            pretty_cache[model_id] = val
        return val

    uncached = cached = cache_create = output_tok = reasoning_tok = records = 0
    api_cost = 0.0
    prov_tokens: Counter[str] = Counter()
    model_tokens: Counter[tuple[str, str]] = Counter()
    day_tokens: Counter[str] = Counter()

    def add_record(prov_name: str, model_id: str, ts_ms: Any, u_in: int, c_in: int, c_cr: int, out_t: int, rea_t: int, direct_cost: float | None = None) -> None:
        nonlocal uncached, cached, cache_create, output_tok, reasoning_tok, records, api_cost
        if not isinstance(ts_ms, (int, float)):
            return
        # 15-min UTC bucket keeps exact DST & year boundaries for every IANA zone (incl. :30/:45) while cutting datetime calls >100x
        bucket = int(ts_ms) // 900_000
        ymd_info = ts_bucket_cache.get(bucket)
        if ymd_info is None:
            try:
                local_dt = to_local(datetime.fromtimestamp(bucket * 900.0, tz=timezone.utc), local_tz)
            except (OverflowError, OSError, ValueError):
                return
            ymd_info = (local_dt.year, local_dt.strftime("%Y-%m-%d"))
            ts_bucket_cache[bucket] = ymd_info
        if year is not None and ymd_info[0] != year:
            return
        tot = u_in + c_in + c_cr + out_t + rea_t
        if tot <= 0:
            return
        day_tokens[ymd_info[1]] += tot
        uncached += u_in
        cached += c_in
        cache_create += c_cr
        output_tok += out_t
        reasoning_tok += rea_t
        records += 1
        prov_tokens[prov_name] += tot
        model_tokens[(prov_name, pretty_model_cached(model_id))] += tot
        if direct_cost is not None:
            api_cost += direct_cost
        else:
            rt = lookup_rate_tuple(model_id)
            if rt is not None:
                api_cost += u_in * rt[0] + c_in * rt[1] + c_cr * rt[2] + (out_t + rea_t) * rt[3]

    # 1. Main scan cache (Claude, Codex, Grok, Pi)
    scan_path = _latest_versioned_file(userdata_dir, "usage-scan-cache-v*.json")
    if scan_path:
        try:
            sc = json.loads(scan_path.read_text(encoding="utf-8"))
            models = sc.get("models") or []
            for entry in (sc.get("files") or {}).values():
                if not isinstance(entry, dict):
                    continue
                prov = pretty_provider(entry.get("p"))
                for r in entry.get("r") or []:
                    if not isinstance(r, list) or len(r) < 8:
                        continue
                    m_idx = r[1]
                    mid = models[m_idx] if isinstance(m_idx, int) and 0 <= m_idx < len(models) else ""
                    add_record(prov, mid, r[0], int(r[3] or 0), int(r[4] or 0), int(r[5] or 0), int(r[6] or 0), int(r[7] or 0))
        except Exception:
            pass

    # 2. Antigravity cache
    ag_path = _latest_versioned_file(userdata_dir, "usage-antigravity-cache-v*.json")
    if ag_path:
        try:
            ag = json.loads(ag_path.read_text(encoding="utf-8"))
            strings = ag.get("strings") or []
            for db_entry in (ag.get("databases") or {}).values():
                if not isinstance(db_entry, dict):
                    continue
                for r in db_entry.get("c") or []:
                    if not isinstance(r, list) or len(r) < 8:
                        continue
                    m_idx = r[1]
                    mid = strings[m_idx] if isinstance(m_idx, int) and 0 <= m_idx < len(strings) else "gemini-4-neon"
                    add_record("Antigravity", mid, r[0], int(r[3] or 0), int(r[4] or 0), int(r[5] or 0), int(r[6] or 0), int(r[7] or 0))
        except Exception:
            pass

    # 3. Cursor account cache (r[7] is direct USD cost)
    cu_path = _latest_versioned_file(userdata_dir, "usage-cursor-account-cache-v*.json")
    if cu_path:
        try:
            cu = json.loads(cu_path.read_text(encoding="utf-8"))
            strings = cu.get("strings") or []
            for acc in (cu.get("accounts") or {}).values():
                if not isinstance(acc, dict):
                    continue
                for r in acc.get("records") or []:
                    if not isinstance(r, list) or len(r) < 8:
                        continue
                    m_idx = r[1]
                    mid = strings[m_idx] if isinstance(m_idx, int) and 0 <= m_idx < len(strings) else "cursor"
                    direct_cost = float(r[7]) if isinstance(r[7], (int, float)) else None
                    add_record("Cursor", mid, r[0], int(r[3] or 0), int(r[4] or 0), int(r[5] or 0), int(r[6] or 0), 0, direct_cost=direct_cost)
        except Exception:
            pass

    total_tokens = uncached + cached + cache_create + output_tok + reasoning_tok
    if total_tokens == 0:
        return empty

    total_input = uncached + cached + cache_create
    cache_hit_pct = round((cached / max(total_input, 1)) * 100.0, 1)

    peak_token_day = None
    if day_tokens:
        pk_day, pk_tok = day_tokens.most_common(1)[0]
        peak_token_day = {"date": pk_day, "label": short_day(pk_day), "tokens": pk_tok}

    # Cache savings come from T3 Code's own usage summary, which only covers a recent window.
    # Report the window with the number; never extrapolate it to the year.
    savings_usd = 0.0
    savings_since = None
    sum_path = _latest_versioned_file(userdata_dir, "usage-summary-cache-v*.json")
    if sum_path:
        try:
            doc = json.loads(sum_path.read_text(encoding="utf-8"))
            best: tuple[float, str | None] = (0.0, None)
            for entry in doc.get("entries") or []:
                summ = (entry or {}).get("summary") or {}
                tot_s = 0.0
                first_day = None
                for b in summ.get("buckets") or []:
                    day = str(b.get("day") or "")
                    if year is not None and not day.startswith(f"{year}-"):
                        continue
                    v = b.get("cacheSavingsUsd")
                    if isinstance(v, (int, float)) and v > 0:
                        tot_s += float(v)
                        if day and (first_day is None or day < first_day):
                            first_day = day
                since = str(summ.get("sinceDay") or "") or first_day
                if tot_s > best[0]:
                    best = (tot_s, since)
            savings_usd, savings_since = round(best[0], 0), best[1]
        except Exception:
            savings_usd, savings_since = 0.0, None

    return {
        "available": True,
        "totalTokens": total_tokens,
        "uncachedInputTokens": uncached,
        "cachedInputTokens": cached,
        "cacheCreationTokens": cache_create,
        "outputTokens": output_tok,
        "reasoningTokens": reasoning_tok,
        "cacheHitRatePct": cache_hit_pct,
        "estimatedApiValueUsd": round(api_cost, 0),
        "records": records,
        "byProvider": [
            {"provider": p, "tokens": t, "sharePct": round(t / total_tokens * 100.0, 1)}
            for p, t in prov_tokens.most_common()
        ],
        "topModelsByTokens": [
            {"provider": p, "model": m, "tokens": t, "sharePct": round(t / total_tokens * 100.0, 1)}
            for (p, m), t in model_tokens.most_common(6)
        ],
        "peakTokenDay": peak_token_day,
        "cacheSavingsUsd": savings_usd,
        "cacheSavingsSince": short_day(savings_since),
    }


def compute_persona(stats: dict[str, Any]) -> dict[str, Any]:
    peak_c = stats["concurrency"]["peakConcurrent"]
    mult = stats["threads"]["multiplierRatio"]
    cross_pct = stats["relay"]["crossProviderPct"]
    providers_used = len(stats["models"]["providers"])
    mobile_pct = stats["controlPlane"]["mobileStartPct"]
    mobile_sessions = stats["controlPlane"]["mobileSessions"]
    worktree_pct = stats["shipping"]["worktreePct"]
    merge_rate = stats["shipping"]["mergeRatePct"]
    peak_hour = stats["rhythm"]["peakHour"]
    sched_runs = stats["controlPlane"]["scheduledRuns"]
    high_effort_pct = stats["quirks"]["effortDial"]["highPlusPct"]

    is_night = peak_hour >= 21 or peak_hour <= 4

    scores = [
        (
            "The Swarm Conductor",
            (40 if peak_c >= 15 else 25 if peak_c >= 6 else 8)
            + (35 if mult >= 20 else 20 if mult >= 5 else 0)
            + (20 if providers_used >= 3 else 5),
            "You direct parallel fleets of specialized agents and let the orchestrator compress weeks into afternoons.",
        ),
        (
            "The Polyglot Relayer",
            (45 if cross_pct >= 35 else 25 if cross_pct >= 15 else 5)
            + (30 if providers_used >= 4 else 15 if providers_used >= 3 else 0)
            + (15 if stats["relay"]["crossProviderCount"] >= 50 else 0),
            "Zero brand loyalty, maximum signal. You route every subtask to whichever model lab hits hardest.",
        ),
        (
            "The Pocket Commander",
            (45 if mobile_pct >= 35 else 25 if mobile_pct >= 15 else 5)
            + (30 if mobile_sessions >= 200 else 15 if mobile_sessions >= 30 else 0)
            + (10 if stats["controlPlane"]["connectedDevices"] >= 2 else 0),
            "Your desk is optional. Threads kick off from your phone while agents branch, test, and ship back home.",
        ),
        (
            "The Worktree Architect",
            (40 if worktree_pct >= 20 else 15 if worktree_pct >= 5 else 0)
            + (35 if merge_rate >= 80 and stats["shipping"]["mergedPrs"] >= 10 else 10)
            + (15 if stats["shipping"]["checkpoints"] >= 500 else 0),
            "Every experiment gets an isolated worktree, every turn gets a checkpoint, and almost everything merges to main.",
        ),
        (
            "The Midnight Automator",
            (35 if is_night else 10)
            + (45 if sched_runs >= 500 else 25 if sched_runs >= 50 else 0)
            + (15 if stats["rhythm"]["longestStreak"] >= 14 else 0),
            "Peak momentum hits after dark, and scheduled tasks keep running laps until morning.",
        ),
        (
            "The Deep-Thread Craftsperson",
            (35 if high_effort_pct >= 70 else 15)
            + (25 if stats["threads"]["total"] >= 10 else 10)
            + (20 if stats["shipping"]["checkpoints"] >= 50 else 5),
            "No throwaway prompts. Reasoning stays cranked high inside persistent threads until the diff holds up.",
        ),
    ]
    scores.sort(key=lambda x: x[1], reverse=True)
    name, _, tagline = scores[0]
    runner_up = scores[1][0]

    traits = [
        {"label": "Orchestration", "value": min(100, int(round(min(mult, 80) / 80 * 60 + min(peak_c, 35) / 35 * 40)))},
        {"label": "Multi-Model", "value": min(100, int(round(min(providers_used, 4) / 4 * 50 + min(cross_pct, 60) / 60 * 50)))},
        {"label": "Ship Velocity", "value": min(100, int(round(merge_rate * 0.6 + min(stats["shipping"]["mergedPrs"], 200) / 200 * 40))) if stats["shipping"]["totalPrs"] > 0 else min(100, int(round(min(stats["shipping"]["checkpoints"], 1000) / 1000 * 100)))},
        {"label": "Reasoning Heat", "value": min(100, int(round(high_effort_pct)))},
    ]

    return {
        "name": name,
        "runnerUp": runner_up,
        "tagline": tagline,
        "traits": traits,
    }


FINGERPRINT_ORDER = ["swarm", "relay", "fleet", "pocket", "clock", "hands", "ship"]
ARCHETYPES = {
    "swarm": "The Swarm Conductor",
    "relay": "The Polyglot Relayer",
    "fleet": "The Fleet Admiral",
    "connect": "The Remote Operator",
    "pocket": "The Pocket Commander",
    "clock": "The Night-Shift Automator",
    "hands": "The Hands-On Operator",
    "ship": "The Merge Machine",
}


def _fmt_int(n: float) -> str:
    return f"{int(round(n)):,}"


def compute_fingerprint(stats: dict[str, Any]) -> dict[str, Any]:
    """Score the seven T3 Code dimensions (0-100) that compose the collectible card.

    A dimension is unlocked at 15. The top-scoring one names the card when it reaches 45.
    The third dimension is "fleet" when machines are linked and "connect" when T3 Connect
    spans several devices; it keeps one slot on the card either way.
    """

    def clamp(x: float) -> float:
        return max(0.0, min(1.0, x))

    td = stats.get("timeDilation", {})
    th = stats.get("threads", {})
    rel = stats.get("relay", {})
    con = stats.get("concurrency", {})
    cp = stats.get("controlPlane", {})
    sh = stats.get("shipping", {})
    mod = stats.get("models", {})
    qk = stats.get("quirks", {})
    dims: list[dict[str, Any]] = []

    def add(key: str, name: str, score: float, stat: str, label: str, mode: str | None = None) -> None:
        sc = int(round(100 * clamp(score)))
        if sc >= 15:
            dims.append({"k": key, "name": name, "score": sc, "stat": stat, "lab": label, "mode": mode or key})

    peak = int(con.get("peakConcurrent") or 0)
    mult = float(th.get("multiplierRatio") or 0)
    add("swarm", "Swarm", (0.6 * clamp(peak / 32) + 0.4 * clamp(mult / 50)) if peak >= 3 else 0, str(peak), "agents at once")

    n_prov = len(mod.get("providers") or [])
    cross = [p for p in (rel.get("pairs") or []) if p.get("crossProvider")]
    top = cross[0] if cross else None
    add(
        "relay", "Relay",
        (0.75 * clamp(float(rel.get("crossProviderPct") or 0) / 45) + 0.25 * clamp((n_prov - 1) / 3)) if (n_prov > 1 and top) else 0,
        _fmt_int(top["count"]) if top else "0",
        f"{top['from']} to {top['to']}" if top else "",
    )

    fleet = cp.get("fleet") or None
    connect = cp.get("connect") or None
    if fleet and int(fleet.get("machines") or 0) >= 2:
        add("fleet", "Fleet", 0.5 * clamp(fleet["machines"] / 3) + 0.5 * clamp(float(fleet.get("handoffs") or 0) / 150),
            str(fleet["machines"]), "machines linked", "fleet")
    elif connect and connect.get("active"):
        n_dev = len(connect.get("devices") or [])
        n_os = len(connect.get("osList") or [])
        add("fleet", "Connect",
            0.45 * clamp((n_dev - 1) / 3) + 0.3 * clamp((n_os - 1) / 2) + 0.25 * clamp(float(connect.get("nonPhoneSessions") or 0) / 200),
            str(n_dev), "devices connected", "connect")

    m_pct = float(cp.get("mobileStartPct") or 0)
    m_sess = int(cp.get("mobileSessions") or 0)
    add("pocket", "Pocket", 0.7 * clamp(m_pct / 60) + 0.3 * clamp(m_sess / 500),
        f"{round(m_pct)}%", "started on a phone")

    sched = int(cp.get("scheduledRuns") or 0)
    add("clock", "Clockwork", (math.log10(1 + sched) / 4) if sched else 0, _fmt_int(sched), "scheduled runs")

    hands = int(cp.get("browserSessions") or 0) + int(cp.get("deviceSessions") or 0)
    add("hands", "Hands", (math.log10(1 + hands) / 3.4) if hands >= 20 else 0, _fmt_int(hands), "browser and device sessions")

    prs = int(sh.get("totalPrs") or 0)
    merged = int(sh.get("mergedPrs") or 0)
    add("ship", "Ship",
        (0.5 * clamp(merged / 500) + 0.5 * (float(sh.get("mergeRatePct") or 0) / 100) * clamp(prs / 20)) if prs >= 3 else 0,
        _fmt_int(merged), "PRs merged")

    ranked = sorted(dims, key=lambda d: -d["score"])  # stable: ties keep FINGERPRINT_ORDER
    for i, d in enumerate(ranked):
        d["rank"] = i

    marathons = sh.get("marathonThreads") or []
    longest = int(marathons[0].get("runs") or 0) if marathons else 0
    if ranked and ranked[0]["score"] >= 45:
        name = ARCHETYPES[ranked[0]["mode"]]
    elif longest >= 100:
        name = "The Deep-Thread Craftsperson"
    else:
        name = "The Solo Act"

    org = stats.get("origin", {})
    streak = int(con.get("longestStreak") or 0)
    high = float((qk.get("effortDial") or {}).get("highPlusPct") or 0)
    levels = int(th.get("delegationLevels") or 0)
    runs = int(td.get("totalRuns") or 0)
    active = int(td.get("activeDays") or 0)
    days_in = int(org.get("daysOnT3") or 0)
    top_models = mod.get("topModels") or []
    badges: list[str] = []
    if org.get("available") and int(org.get("daysAfterLaunch") or 99) <= 7:
        badges.append("Week 1")
    if streak >= 14:
        badges.append(f"{streak}-day streak")
    if high >= 75:
        badges.append(f"High reasoning {round(high)}%")
    if levels >= 3:
        badges.append(f"{levels} levels deep")
    if n_prov >= 3:
        badges.append(f"{n_prov} providers")
    if len(badges) < 2 and days_in >= 7:
        badges.append(f"{days_in} days in")
    if len(badges) < 2 and top_models and float(top_models[0].get("sharePct") or 0) >= 60:
        badges.append("Mostly " + str(top_models[0]["model"]).replace("Claude ", ""))
    if len(badges) < 2 and active >= 5:
        badges.append(f"{active} active days")

    slots = [[d["stat"], d["lab"]] for d in ranked[:3]]
    pool = [
        [_fmt_int(runs), "agent runs"],
        [str(active), "active days"],
        [_fmt_int(longest), "runs in one thread"],
        [str(len(top_models)), "model" if len(top_models) == 1 else "models"],
    ]
    if float(td.get("computeHours") or 0) < 10:
        pool.pop(0)  # the card's fixed pair already shows runs for small accounts
    while len(slots) < 3 and pool:
        slots.append(pool.pop(0))

    return {
        "order": FINGERPRINT_ORDER,
        "dims": dims,
        "name": name,
        "badges": badges[:3],
        "slots": slots,
        "unlocked": len(dims),
    }


def make_blend_code(stats: dict[str, Any]) -> str:
    """Zero-PII compact code (~70 chars) for Spotify-Blend-style friend comparison."""
    top_m = stats["models"]["topModels"][0]["model"] if stats["models"]["topModels"] else "Unknown"
    top_p = stats["models"]["providers"][0]["name"] if stats["models"]["providers"] else "Unknown"
    compact = {
        "y": stats["year"],
        "p": stats["persona"]["name"],
        "h": round(stats["timeDilation"]["computeHours"]),
        "d": stats["timeDilation"]["activeDays"],
        "c": stats["concurrency"]["peakConcurrent"],
        "x": round(stats["relay"]["crossProviderPct"]),
        "m": round(stats["shipping"]["mergeRatePct"]),
        "r": round(stats["quirks"]["effortDial"]["highPlusPct"]),
        "b": round(stats["controlPlane"]["mobileStartPct"]),
        "m1": top_m,
        "p1": top_p,
    }
    raw = json.dumps(compact, separators=(",", ":")).encode("utf-8")
    return "T3B1:" + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def compute_origin(
    first_seen_at: str | None,
    first_v2_run_at: str | None,
    first_project: str | None,
    userdata_dir: Path,
    local_tz: tzinfo | None = None,
) -> dict[str, Any]:
    """Compare user's install date against real T3 Code public release milestones."""
    launch_date = datetime(2026, 3, 1, 0, 0, 0, tzinfo=timezone.utc)
    now_dt = datetime.now(timezone.utc)

    version_str = None
    ver_file = userdata_dir / "desktop-last-started-version"
    if ver_file.exists():
        try:
            version_str = ver_file.read_text(encoding="utf-8").strip() or None
        except Exception:
            version_str = None

    first_dt = parse_iso(first_seen_at)
    if not first_dt:
        return {
            "available": False,
            "firstSeenAt": None,
            "firstSeenLabel": "Unknown",
            "daysOnT3": 0,
            "daysAfterLaunch": 0,
            "lifespanCoveragePct": 0.0,
            "cohort": "T3 Code Builder",
            "cohortCopy": "Running T3 Code.",
            "badges": [],
            "firstProject": first_project,
            "currentVersion": version_str,
            "milestones": [],
        }

    local_first = to_local(first_dt, local_tz)
    first_iso_day = local_first.strftime("%Y-%m-%d")
    first_label = local_first.strftime("%b %d, %Y").replace(" 0", " ")

    days_on_t3 = max(1, (now_dt.date() - first_dt.date()).days)
    days_after_launch = max(0, (first_dt.date() - launch_date.date()).days)
    total_lifespan = max(1, (now_dt.date() - launch_date.date()).days)
    lifespan_pct = min(100.0, round((days_on_t3 / total_lifespan) * 100.0, 1))

    if first_iso_day <= "2026-03-07":
        cohort = "Week 1 Alpha OG"
        cohort_copy = "Installed during launch week before v0.0.4 even shipped."
    elif first_iso_day <= "2026-03-31":
        cohort = "March Founding Crew"
        cohort_copy = "Onboarded in T3 Code's founding launch month."
    elif first_iso_day <= "2026-07-13":
        cohort = "Pre-Mobile Veteran"
        cohort_copy = "Building in T3 Code before T3 Connect mobile existed."
    elif first_iso_day <= "2026-10-02":
        cohort = "Pre-Orchestrator V2"
        cohort_copy = "Lived through Orchestrator V1 before cross-harness delegation."
    elif first_iso_day <= "2026-10-15":
        cohort = "V2 Nightly Pioneer"
        cohort_copy = "Tested Orchestrator V2 nightlies before v0.1.0 went stable."
    else:
        cohort = "V2 Native"
        cohort_copy = "Started straight in the multi-harness v0.1.0+ era."

    badges: list[str] = []
    if days_after_launch <= 7:
        badges.append(f"Week 1 Alpha (Day {days_after_launch})")
    elif days_after_launch <= 30:
        badges.append("Launch Month")
    if first_iso_day < "2026-07-14":
        badges.append("Pre-Mobile")
    if first_iso_day < "2026-10-03":
        badges.append("Pre-Orchestrator V2")
    if first_v2_run_at and first_v2_run_at[:10] < "2026-10-15":
        badges.append("V2 Nightly Tester")
    if version_str:
        badges.append(f"v{version_str}" if not version_str.startswith("v") else version_str)

    raw_milestones = [
        ("2026-03-01", "v0.0.0-alpha.1", "First public alpha"),
        ("2026-04-14", "Nightlies", "Nightly channel opens"),
        ("2026-07-14", "T3 Connect", "Remote & mobile sessions"),
        ("2026-10-03", "V2 Nightly", "Orchestrator V2 migration"),
        ("2026-10-15", "v0.1.0", "Stable V2 & cross-harness"),
    ]
    milestones = []
    for d_iso, label, desc in raw_milestones:
        m_dt = datetime.strptime(d_iso, "%Y-%m-%d").date()
        pos = min(98.0, max(2.0, round(((m_dt - launch_date.date()).days / total_lifespan) * 100.0, 1)))
        milestones.append({
            "date": d_iso,
            "shortDate": m_dt.strftime("%b %d").replace(" 0", " "),
            "label": label,
            "desc": desc,
            "posPct": pos,
            "witnessed": first_iso_day <= d_iso,
        })

    join_pos_pct = min(98.0, max(2.0, round((days_after_launch / total_lifespan) * 100.0, 1)))

    return {
        "available": True,
        "firstSeenAt": first_seen_at,
        "firstSeenIsoDay": first_iso_day,
        "firstSeenLabel": first_label,
        "daysOnT3": days_on_t3,
        "daysAfterLaunch": days_after_launch,
        "lifespanCoveragePct": lifespan_pct,
        "joinPosPct": join_pos_pct,
        "cohort": cohort,
        "cohortCopy": cohort_copy,
        "badges": badges[:5],
        "firstProject": first_project,
        "currentVersion": version_str,
        "milestones": milestones,
    }


def select_adaptive_slides(stats: dict[str, Any]) -> list[str]:
    """Select the strongest chapters for THIS user so casual & power users both get a tight experience."""
    slides = ["time"]
    if stats.get("origin", {}).get("available"):
        slides.append("origin")
    if len(stats["heatmap"]["days"]) >= 7:
        slides.append("heatmap")
    if stats["tokens"]["available"] and stats["tokens"]["totalTokens"] > 0:
        slides.append("tokens")
    if stats["threads"]["subagentTotal"] >= 5 or stats["threads"]["multiplierRatio"] >= 2.0:
        slides.append("multiplier")
    if stats["relay"]["crossProviderCount"] >= 3:
        slides.append("relay")
    cp = stats["controlPlane"]
    if (cp.get("fleet") or {}).get("machines", 0) >= 2:
        slides.append("fleet")
    elif (cp.get("connect") or {}).get("active"):
        slides.append("connect")
    if stats["concurrency"]["peakConcurrent"] >= 2 or stats["concurrency"]["longestStreak"] >= 3:
        slides.append("concurrency")
    slides.append("models")
    if stats["shipping"]["totalPrs"] > 0 or stats["shipping"]["worktrees"] > 0 or stats["shipping"]["checkpoints"] > 0:
        slides.append("shipping")
    slides.append("quirks")
    if (
        stats["controlPlane"]["mobileStarts"] >= 1
        or stats["controlPlane"]["mobileSessions"] >= 5
        or stats["controlPlane"]["scheduledRuns"] >= 5
        or stats["controlPlane"]["browserScreenshots"] >= 5
        or stats["controlPlane"]["linkedEnvironments"] >= 1
    ):
        slides.append("pocket")
    slides.append("persona")
    return slides


def table_columns(cur: sqlite3.Cursor, name: str) -> set[str]:
    return {r[1] for r in cur.execute(f"SELECT * FROM pragma_table_info('{name}')")}


def normalize_os(raw: str | None) -> str:
    low = (raw or "").strip().lower()
    if not low:
        return ""
    if low.startswith("mac") or "os x" in low or low == "darwin":
        return "macOS"
    if low in ("ios", "ipados") or low.startswith("iphone") or low.startswith("ipad"):
        return "iOS"
    if low.startswith("win"):
        return "Windows"
    if "android" in low:
        return "Android"
    if "linux" in low or "cros" in low or "ubuntu" in low:
        return "Linux"
    return (raw or "").strip()


_TOOL_NAME_RX = re.compile(r'"toolName"\s*:\s*"([^"]+)"')
_ENV_ID_RX = re.compile(r'"environmentId"\s*:\s*"([^"]+)"')


def scan_tool_names(
    db: sqlite3.Connection,
    year: int | None,
    budget_seconds: float,
    local_tz: tzinfo | None = None,
    need_env_calls: bool = True,
) -> dict[str, Any] | None:
    """Count T3 tool calls by name using only the leading 2 KB prefix of `payload_json`.

    Avoids `json_valid()` / `json_extract()` over multi-hundred-KB tool outputs (20x+ faster),
    and runs under a strict time budget so multi-gigabyte databases fall back cleanly to file counts.
    """
    if budget_seconds <= 0:
        return None
    cur = db.cursor()
    if not table_exists(cur, "orchestration_v2_projection_turn_items"):
        return None
    deadline = time.monotonic() + budget_seconds
    db.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 5000)
    idx = "orchestration_v2_projection_turn_items_thread_type_idx"
    has_idx = cur.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name=?", (idx,)).fetchone()
    # Loose UTC window around local year boundaries (covers UTC-12..UTC+14), then exact local-year filter on boundary dates
    if year is not None:
        lo_utc = f"{year - 1}-12-30T00:00:00Z"
        hi_utc = f"{year + 1}-01-02T23:59:59Z"
        q = (
            "SELECT substr(payload_json, 1, 2048), status, updated_at "
            "FROM orchestration_v2_projection_turn_items "
            + (f"INDEXED BY {idx} " if has_idx else "")
            + "WHERE type = 'dynamic_tool' "
            + "AND (updated_at IS NULL OR (updated_at >= ? AND updated_at <= ?))"
        )
        params: tuple[Any, ...] = (lo_utc, hi_utc)
    else:
        q = (
            "SELECT substr(payload_json, 1, 2048), status, updated_at "
            "FROM orchestration_v2_projection_turn_items "
            + (f"INDEXED BY {idx} " if has_idx else "")
            + "WHERE type = 'dynamic_tool'"
        )
        params = ()

    done: Counter[str] = Counter()
    env_calls: Counter[str] = Counter()
    yp = f"{year}-" if year is not None else ""
    y_jan1 = f"{year}-01-01" if year is not None else ""
    y_dec31 = f"{year}-12-31" if year is not None else ""
    try:
        for i, (head, status, ts) in enumerate(cur.execute(q, params)):
            if (i & 1023) == 1023 and time.monotonic() > deadline:
                return None
            if year is not None and ts and not (ts.startswith(yp) and not ts.startswith(y_jan1) and not ts.startswith(y_dec31)):
                if not in_local_year(ts, year, local_tz):
                    continue
            if not head:
                continue
            if status == "completed":
                m = _TOOL_NAME_RX.search(head)
                if m:
                    tool = m.group(1)
                    base = tool.rsplit("__", 1)[-1].rsplit(".", 1)[-1]
                    done[base] += 1
            if need_env_calls and "environmentId" in head:
                me = _ENV_ID_RX.search(head)
                if me:
                    env_calls[me.group(1)] += 1
    except sqlite3.OperationalError:
        return None
    finally:
        db.set_progress_handler(None, 0)

    return {"completed": done, "envCalls": env_calls}


def extract_wrapped(
    userdata_dir: Path,
    year: int | None = None,
    tool_scan_seconds: float = 3.0,
    local_tz: tzinfo | None = None,
) -> dict[str, Any]:
    db_path = userdata_dir / "statev2.sqlite"
    if not db_path.exists():
        raise FileNotFoundError(f"T3 Code database not found at {db_path}")

    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    db = sqlite3.connect(uri, uri=True)
    cur = db.cursor()
    manifest_names = load_model_manifest(userdata_dir)

    # Earliest ever T3 Code timestamp + earliest project name
    first_seen_candidates: list[str] = []
    first_project_name: str | None = None
    if table_exists(cur, "projection_projects"):
        r_proj = cur.execute("SELECT title, created_at FROM projection_projects ORDER BY created_at ASC LIMIT 1").fetchone()
        if r_proj:
            first_project_name = r_proj[0]
            if r_proj[1]:
                first_seen_candidates.append(r_proj[1])
    for tbl in ("projection_threads", "orchestration_v2_projection_threads"):
        if table_exists(cur, tbl):
            r_min = cur.execute(f"SELECT MIN(created_at) FROM {tbl}").fetchone()
            if r_min and r_min[0]:
                first_seen_candidates.append(r_min[0])

    # V1 legacy active days + per-day dominant provider (joined via V1 thread/session provider lock, never reading message text)
    v1_day_counts: Counter[str] = Counter()
    v1_day_providers: dict[str, Counter[str]] = defaultdict(Counter)
    v1_message_count = 0
    if table_exists(cur, "projection_thread_messages"):
        has_v1_threads = table_exists(cur, "projection_threads")
        has_v1_sessions = table_exists(cur, "projection_thread_sessions")
        if has_v1_threads and has_v1_sessions:
            v1_q = """
                SELECT
                    m.created_at,
                    COALESCE(
                        s.provider_instance_id,
                        s.provider_name,
                        json_extract(t.model_selection_json, '$.instanceId'),
                        json_extract(t.model_selection_json, '$.provider'),
                        'unknown'
                    ) AS prov
                FROM projection_thread_messages m
                LEFT JOIN projection_threads t ON t.thread_id = m.thread_id
                LEFT JOIN projection_thread_sessions s ON s.thread_id = m.thread_id
            """
        elif has_v1_threads:
            v1_q = """
                SELECT
                    m.created_at,
                    COALESCE(
                        json_extract(t.model_selection_json, '$.instanceId'),
                        json_extract(t.model_selection_json, '$.provider'),
                        'unknown'
                    ) AS prov
                FROM projection_thread_messages m
                LEFT JOIN projection_threads t ON t.thread_id = m.thread_id
            """
        else:
            v1_q = "SELECT created_at, 'unknown' FROM projection_thread_messages"

        for ts_str, v1_prov in cur.execute(v1_q):
            local_dt = local_dt_for(ts_str, local_tz)
            if local_dt is None:
                continue
            if year is not None and local_dt.year != year:
                continue
            dkey = local_dt.strftime("%Y-%m-%d")
            v1_day_counts[dkey] += 1
            v1_day_providers[dkey][pretty_provider(v1_prov)] += 1
            v1_message_count += 1
    if table_exists(cur, "projection_threads"):
        for ts_str, ms_json in cur.execute("SELECT created_at, model_selection_json FROM projection_threads"):
            local_dt = local_dt_for(ts_str, local_tz)
            if local_dt is None:
                continue
            if year is not None and local_dt.year != year:
                continue
            dkey = local_dt.strftime("%Y-%m-%d")
            v1_day_counts[dkey] += 1
            if ms_json:
                try:
                    ms = json.loads(ms_json)
                    p = canonical_provider(ms.get("provider"), ms.get("instanceId"))
                    if p and p != "unknown":
                        v1_day_providers[dkey][pretty_provider(p)] += 1
                except Exception:
                    pass

    # 1. Projects
    projects: dict[str, dict[str, Any]] = {}
    if table_exists(cur, "projection_projects"):
        for pid, title, root, created in cur.execute(
            "SELECT project_id, title, workspace_root, created_at FROM projection_projects WHERE deleted_at IS NULL"
        ):
            projects[pid] = {"title": title or "Untitled", "root": root, "created": created}

    # Scheduled task thread IDs
    scheduled_thread_ids: set[str] = set()
    scheduled_task_count = scheduled_runs_total = 0
    if table_exists(cur, "scheduled_tasks"):
        for tid, rc, created_at in cur.execute("SELECT thread_id, run_count, created_at FROM scheduled_tasks"):
            if tid:
                scheduled_thread_ids.add(tid)
            if not in_local_year(created_at, year, local_tz):
                continue
            scheduled_task_count += 1
            scheduled_runs_total += int(rc or 0)

    # 2. Threads
    top_threads = subagent_threads = user_forked_threads = 0
    worktree_threads = settled_threads = pinned_threads = 0
    creation_sources: Counter[str] = Counter()
    created_by: Counter[str] = Counter()
    proj_all_threads: Counter[str] = Counter()
    proj_top_threads: Counter[str] = Counter()
    thread_titles: dict[str, str] = {}
    thread_proj: dict[str, str] = {}
    human_top_thread_ids: set[str] = set()
    prs_by_url: dict[str, dict[str, Any]] = {}
    first_thread_at: str | None = None
    parent_of: dict[str, str] = {}
    family_size: Counter[str] = Counter()
    limit_windows: set[str] = set()
    top_settled = top_open = 0
    top_settle_days: list[float] = []

    if table_exists(cur, "orchestration_v2_projection_threads"):
        rows = cur.execute(
            """
            SELECT thread_id, project_id, title, default_provider, provider_instance_id,
                   created_at, payload_json
            FROM orchestration_v2_projection_threads
            WHERE deleted_at IS NULL
            """
        )
        for tid, pid, title, def_prov, pinst, created_at, pjson in rows:
            if not in_local_year(created_at, year, local_tz):
                continue
            d = json.loads(pjson) if pjson else {}
            thread_titles[tid] = title or "Untitled thread"
            thread_proj[tid] = pid or ""
            if created_at and (first_thread_at is None or created_at < first_thread_at):
                first_thread_at = created_at

            lin = d.get("lineage") or {}
            rel = lin.get("relationshipToParent")
            is_sub = rel == "subagent" or bool(d.get("delegatedFrom"))
            c_by = d.get("createdBy") or "unknown"
            if is_sub:
                subagent_threads += 1
                par = lin.get("parentThreadId")
                if isinstance(par, str) and par and par != tid:
                    parent_of[tid] = par
                root = lin.get("rootThreadId")
                if isinstance(root, str) and root and root != tid:
                    family_size[root] += 1
            else:
                top_threads += 1
                if d.get("settledAt"):
                    top_settled += 1
                    t_a, t_b = parse_iso(created_at), parse_iso(d.get("settledAt"))
                    if t_a and t_b and t_b > t_a:
                        top_settle_days.append((t_b - t_a).total_seconds() / 86400.0)
                else:
                    top_open += 1
                proj_top_threads[pid] += 1
                if c_by == "user" and tid not in scheduled_thread_ids:
                    human_top_thread_ids.add(tid)
            if rel == "fork":
                user_forked_threads += 1
            if d.get("worktreePath"):
                worktree_threads += 1
            if d.get("settledAt"):
                settled_threads += 1
            if d.get("pinnedAt"):
                pinned_threads += 1

            reset_at = (d.get("limitRecovery") or {}).get("resetAt")
            if isinstance(reset_at, str) and reset_at:
                limit_windows.add(reset_at)

            creation_sources[d.get("creationSource") or "unknown"] += 1
            created_by[c_by] += 1
            proj_all_threads[pid] += 1

            for pr in d.get("pullRequests") or []:
                url = pr.get("url")
                if not url:
                    continue
                snap = pr.get("snapshot") or {}
                state = snap.get("state") or pr.get("state") or "unknown"
                rank = {"merged": 4, "closed": 3, "open": 2, "unknown": 1}
                prev = prs_by_url.get(url)
                if not prev or rank.get(state, 0) > rank.get(prev["state"], 0):
                    prs_by_url[url] = {
                        "state": state,
                        "repo": pr.get("repository") or "unknown",
                        "additions": snap.get("additions") if isinstance(snap.get("additions"), int) else 0,
                        "deletions": snap.get("deletions") if isinstance(snap.get("deletions"), int) else 0,
                        "changedFiles": snap.get("changedFiles") if isinstance(snap.get("changedFiles"), int) else 0,
                        "mergedAt": snap.get("mergedAt"),
                        "checksState": snap.get("checksState"),
                    }

    # 3. Runs
    provider_runs: Counter[str] = Counter()
    model_runs: Counter[tuple[str, str]] = Counter()
    month_provider_runs: dict[str, Counter[str]] = defaultdict(Counter)
    month_model_runs: dict[str, Counter[str]] = defaultdict(Counter)
    day_provider_runs: dict[str, Counter[str]] = defaultdict(Counter)
    hour_runs: Counter[int] = Counter()
    day_runs: Counter[str] = Counter()
    thread_run_counts: Counter[str] = Counter()
    run_statuses: Counter[str] = Counter()
    effort_buckets: Counter[str] = Counter()

    total_compute_secs = 0.0
    timed_runs = total_runs = 0
    intervals: list[tuple[float, int]] = []
    human_run_timestamps: list[float] = []
    late_night_human_runs = 0
    ghost_run: dict[str, Any] | None = None
    best_ghost_dist = 999999
    run_durations: list[float] = []
    longest_completed_secs = 0.0
    weekday_runs: Counter[int] = Counter()
    human_weekday_runs: Counter[int] = Counter()

    if table_exists(cur, "orchestration_v2_projection_runs"):
        rows = cur.execute(
            """
            SELECT thread_id, provider, provider_instance_id, status, requested_at, completed_at, payload_json
            FROM orchestration_v2_projection_runs
            """
        )
        for tid, prov, pinst, status, req_at, comp_at, pjson in rows:
            dt = parse_iso(req_at)
            local_dt = to_local(dt, local_tz) if dt else None
            if year is not None:
                if local_dt is not None:
                    if local_dt.year != year:
                        continue
                elif req_at and not req_at.startswith(f"{year}-"):
                    continue
            total_runs += 1
            run_statuses[status or "unknown"] += 1
            d = json.loads(pjson) if pjson else {}
            ms = d.get("modelSelection") or {}
            model = ms.get("model") or d.get("model") or "unknown"
            p = canonical_provider(prov, pinst)
            provider_runs[p] += 1
            model_runs[(p, model)] += 1
            thread_run_counts[tid] += 1

            for opt in ms.get("options") or []:
                if not isinstance(opt, dict):
                    continue
                oid = str(opt.get("id") or "")
                val = str(opt.get("value") or "").lower()
                if oid in ("effort", "reasoningEffort", "reasoning_effort", "thought_level", "variant"):
                    if val in ("xhigh", "max", "ultra", "ultrathink"):
                        effort_buckets["max"] += 1
                    elif val == "high":
                        effort_buckets["high"] += 1
                    elif val == "medium":
                        effort_buckets["medium"] += 1
                    elif val == "low":
                        effort_buckets["low"] += 1

            if dt and local_dt:
                ts = dt.timestamp()
                mkey = local_dt.strftime("%Y-%m")
                dkey = local_dt.strftime("%Y-%m-%d")
                month_provider_runs[mkey][p] += 1
                month_model_runs[mkey][model] += 1
                day_provider_runs[dkey][pretty_provider(p)] += 1
                hour_runs[local_dt.hour] += 1
                day_runs[dkey] += 1
                weekday_runs[local_dt.weekday()] += 1

                if tid in human_top_thread_ids:
                    human_weekday_runs[local_dt.weekday()] += 1
                    human_run_timestamps.append(ts)
                    if 1 <= local_dt.hour <= 4:
                        late_night_human_runs += 1
                        mins = local_dt.hour * 60 + local_dt.minute
                        dist = abs(mins - (3 * 60 + 15))
                        t_title = thread_titles.get(tid, "")
                        if dist < best_ghost_dist and t_title:
                            best_ghost_dist = dist
                            ghost_run = {
                                "timeLabel": local_dt.strftime("%I:%M %p").lstrip("0"),
                                "dateLabel": local_dt.strftime("%b %d"),
                                "threadTitle": t_title,
                                "project": projects.get(thread_proj.get(tid, ""), {}).get("title", "No project"),
                            }

                dt2 = parse_iso(comp_at)
                if dt2:
                    dur = (dt2 - dt).total_seconds()
                    if 0 < dur <= 259200:  # anything past 72 h is a stuck clock, not a run
                        run_durations.append(dur)
                        if status == "completed" and dur > longest_completed_secs:
                            longest_completed_secs = dur
                    if 0 < dur < 14400:
                        total_compute_secs += dur
                        timed_runs += 1
                        intervals.append((ts, 1))
                        intervals.append((dt2.timestamp(), -1))

    # Peak concurrent runs (sweep-line)
    intervals.sort()
    cur_c = peak_c = 0
    peak_c_ts: float | None = None
    for ts, delta in intervals:
        cur_c += delta
        if cur_c > peak_c:
            peak_c = cur_c
            peak_c_ts = ts

    peak_c_date = None
    if peak_c_ts is not None:
        local_peak = to_local(datetime.fromtimestamp(peak_c_ts, tz=timezone.utc), local_tz)
        peak_c_date = local_peak.strftime("%b %d, %Y · %I:%M %p").replace(" 0", " ")

    # Longest continuous HUMAN coding session
    human_run_timestamps.sort()
    max_block_secs = 0.0
    if human_run_timestamps:
        block_start = prev_ts = human_run_timestamps[0]
        for ts in human_run_timestamps[1:]:
            if ts - prev_ts <= 2700:
                prev_ts = ts
            else:
                max_block_secs = max(max_block_secs, prev_ts - block_start)
                block_start = prev_ts = ts
        max_block_secs = max(max_block_secs, prev_ts - block_start)
    longest_human_session_hours = round(max_block_secs / 3600.0, 1)

    # Full-year active days + heatmap (V1 + V2 merged)
    all_active_days = sorted(set(day_runs.keys()) | set(v1_day_counts.keys()))
    v2_active_days = len(day_runs)
    longest_streak = cur_streak = 0
    prev_d = None
    for ds in all_active_days:
        d_obj = datetime.strptime(ds, "%Y-%m-%d").date()
        cur_streak = cur_streak + 1 if (prev_d and (d_obj - prev_d).days == 1) else 1
        longest_streak = max(longest_streak, cur_streak)
        prev_d = d_obj

    heatmap_days = []
    for ds in all_active_days:
        if ds in day_runs:
            dom_p = day_provider_runs[ds].most_common(1)[0][0] if day_provider_runs[ds] else "Claude"
            heatmap_days.append({"date": ds, "count": day_runs[ds], "provider": dom_p, "era": "v2"})
        else:
            dom_p = v1_day_providers[ds].most_common(1)[0][0] if v1_day_providers[ds] else "Codex"
            heatmap_days.append({"date": ds, "count": v1_day_counts[ds], "provider": dom_p, "era": "v1"})

    first_seen_at = min(first_seen_candidates) if first_seen_candidates else first_thread_at
    first_v2_run_at = (
        cur.execute("SELECT MIN(requested_at) FROM orchestration_v2_projection_runs").fetchone()[0]
        if table_exists(cur, "orchestration_v2_projection_runs")
        else None
    )
    origin_stats = compute_origin(first_seen_at, first_v2_run_at, first_project_name, userdata_dir, local_tz)

    peak_day_iso, peak_day_runs = day_runs.most_common(1)[0] if day_runs else ("", 0)
    peak_day_label = (
        datetime.strptime(peak_day_iso, "%Y-%m-%d").strftime("%b %d, %Y") if peak_day_iso else "N/A"
    )

    # Model Breakup
    model_breakup = None
    sorted_months = sorted(month_model_runs.keys())
    if len(sorted_months) >= 2:
        m1 = month_model_runs[sorted_months[0]].most_common(1)[0][0]
        m2 = month_model_runs[sorted_months[-1]].most_common(1)[0][0]
        if m1 != m2:
            model_breakup = {
                "fromModel": pretty_model(m1, manifest_names),
                "fromMonth": datetime.strptime(sorted_months[0] + "-01", "%Y-%m-%d").strftime("%b"),
                "toModel": pretty_model(m2, manifest_names),
                "toMonth": datetime.strptime(sorted_months[-1] + "-01", "%Y-%m-%d").strftime("%b"),
            }

    # 4. Subagents & Cross-Provider Relay
    subagent_total = app_owned_subagents = provider_native_subagents = cross_provider_count = 0
    relay_pairs: Counter[tuple[str, str]] = Counter()
    subagents_per_run: Counter[str] = Counter()
    if table_exists(cur, "orchestration_v2_projection_subagents"):
        sub_cols = table_columns(cur, "orchestration_v2_projection_subagents")
        run_col = "s.run_id" if "run_id" in sub_cols else "NULL"
        q = f"""
            SELECT
                s.origin,
                p.default_provider AS parent_prov,
                p.provider_instance_id AS parent_inst,
                s.provider AS child_prov,
                s.provider_instance_id AS child_inst,
                s.started_at,
                {run_col}
            FROM orchestration_v2_projection_subagents s
            LEFT JOIN orchestration_v2_projection_threads p ON p.thread_id = s.thread_id
        """
        for origin, p_def, p_inst, c_prov, c_inst, started_at, sub_run_id in cur.execute(q):
            if not in_local_year(started_at, year, local_tz):
                continue
            if sub_run_id:
                subagents_per_run[sub_run_id] += 1
            subagent_total += 1
            if origin == "app_owned":
                app_owned_subagents += 1
            else:
                provider_native_subagents += 1
            p_fam = canonical_provider(p_def, p_inst)
            c_fam = canonical_provider(c_prov, c_inst)
            relay_pairs[(p_fam, c_fam)] += 1
            if p_fam != c_fam and p_fam != "unknown" and c_fam != "unknown":
                cross_provider_count += 1

    handoff_count = 0
    if table_exists(cur, "orchestration_v2_projection_context_handoffs"):
        handoff_count = sum(
            1
            for (ts_str,) in cur.execute("SELECT updated_at FROM orchestration_v2_projection_context_handoffs")
            if in_local_year(ts_str, year, local_tz)
        )

    transfer_count = 0
    if table_exists(cur, "orchestration_v2_projection_context_transfers"):
        transfer_count = sum(
            1
            for (ts_str,) in cur.execute("SELECT updated_at FROM orchestration_v2_projection_context_transfers")
            if in_local_year(ts_str, year, local_tz)
        )

    # 5. Checkpoints & Plans
    checkpoints_count = 0
    if table_exists(cur, "orchestration_v2_projection_checkpoints"):
        checkpoints_count = sum(
            1
            for (ts_str,) in cur.execute("SELECT captured_at FROM orchestration_v2_projection_checkpoints")
            if in_local_year(ts_str, year, local_tz)
        )
    plans_count = (
        cur.execute("SELECT COUNT(*) FROM orchestration_v2_projection_plans").fetchone()[0]
        if table_exists(cur, "orchestration_v2_projection_plans")
        else 0
    )

    # 6. Left on read & Leverage
    left_on_read = {"totalQuestions": 0, "resolved": 0, "pending": 0, "avgReplyMinutes": 0.0, "medianReplyMinutes": 0.0}
    if table_exists(cur, "orchestration_v2_projection_runtime_requests"):
        reply_secs: list[float] = []
        q_total = q_res = q_pend = 0
        for status, ca, ra in cur.execute(
            "SELECT status, created_at, resolved_at FROM orchestration_v2_projection_runtime_requests WHERE kind='user_input'"
        ):
            if not in_local_year(ca, year, local_tz):
                continue
            q_total += 1
            if status == "pending":
                q_pend += 1
            elif status == "resolved":
                q_res += 1
                t1, t2 = parse_iso(ca), parse_iso(ra)
                if t1 and t2:
                    dur = (t2 - t1).total_seconds()
                    if 0 < dur < 86400:
                        reply_secs.append(dur)
        reply_secs.sort()
        left_on_read = {
            "totalQuestions": q_total,
            "resolved": q_res,
            "pending": q_pend,
            "avgReplyMinutes": round((sum(reply_secs) / len(reply_secs)) / 60.0, 1) if reply_secs else 0.0,
            "medianReplyMinutes": round(reply_secs[len(reply_secs) // 2] / 60.0, 1) if reply_secs else 0.0,
        }

    approval_prompts = 0
    if table_exists(cur, "orchestration_v2_projection_runtime_requests"):
        for (ca,) in cur.execute("SELECT created_at FROM orchestration_v2_projection_runtime_requests WHERE kind='command'"):
            if not in_local_year(ca, year, local_tz):
                continue
            approval_prompts += 1

    leverage = {"shellCommands": 0, "fileChanges": 0, "reasoningBlocks": 0, "webSearches": 0, "userMessages": 0, "commandsPerMessage": 0.0}
    tool_calls_total = tool_calls_failed = compactions = handoff_items = 0
    if table_exists(cur, "orchestration_v2_projection_turn_items"):
        ti_counts: Counter[str] = Counter()
        tool_types = ("command_execution", "dynamic_tool", "file_change", "file_search", "web_search")
        for ti_type, ti_status, ti_n in cur.execute(
            "SELECT type, status, COUNT(*) FROM orchestration_v2_projection_turn_items GROUP BY 1, 2"
        ):
            ti_counts[ti_type] += int(ti_n)
            if ti_type in tool_types:
                tool_calls_total += int(ti_n)
                if ti_status == "failed":
                    tool_calls_failed += int(ti_n)
            if ti_type == "compaction" and ti_status == "completed":
                compactions += int(ti_n)
            if ti_type == "handoff" and ti_status == "completed":
                handoff_items += int(ti_n)
        sh = int(ti_counts.get("command_execution", 0))
        um = int(ti_counts.get("user_message", 0))
        leverage = {
            "shellCommands": sh,
            "fileChanges": int(ti_counts.get("file_change", 0)),
            "reasoningBlocks": int(ti_counts.get("reasoning", 0)),
            "webSearches": int(ti_counts.get("web_search", 0)),
            "userMessages": um,
            "commandsPerMessage": round(sh / max(um, 1), 1) if um else 0.0,
        }

    # 7. Fleet, Linked Environments, Surfaces, Devices, Browser Artifacts
    connected_devices = (
        cur.execute("SELECT COUNT(*) FROM auth_connect_devices").fetchone()[0]
        if table_exists(cur, "auth_connect_devices")
        else 0
    )

    host_os = {"Darwin": "macOS", "Windows": "Windows", "Linux": "Linux"}.get(platform.system(), platform.system())

    # T3 Connect: which kinds of device signed in to this host. Only the coarse device type and OS
    # columns are read; IP addresses, user agents, labels, subjects and key thumbprints are not.
    mobile_sessions = tablet_sessions = desktop_sessions = 0
    device_os_counts: Counter[str] = Counter()
    device_classes: Counter[tuple[str, str, str]] = Counter()
    host_app_sessions = 0
    if table_exists(cur, "auth_sessions"):
        for dtype, cos, issued_at in cur.execute("SELECT client_device_type, client_os, issued_at FROM auth_sessions"):
            if not in_local_year(issued_at, year, local_tz):
                continue
            os_name = normalize_os(cos)
            if dtype == "mobile":
                mobile_sessions += 1
                label = "iPhone" if os_name == "iOS" else "Android phone" if os_name == "Android" else "Phone"
            elif dtype == "tablet":
                tablet_sessions += 1
                label = "iPad" if os_name == "iOS" else "Android tablet" if os_name == "Android" else "Tablet"
            elif dtype == "desktop":
                desktop_sessions += 1
                if not os_name:
                    host_app_sessions += 1  # the desktop app on the host itself reports no OS
                    continue
                label = {"Windows": "Windows PC", "macOS": "Mac browser", "Linux": "Linux PC"}.get(os_name, f"{os_name} desktop")
            else:
                continue  # bots and unknown clients are not devices
            if cos:
                device_os_counts[cos] += 1
            device_classes[(label, os_name, dtype)] += 1

    connect_devices = [
        {"label": lbl, "os": os_name, "kind": dtype, "sessions": n}
        for (lbl, os_name, dtype), n in device_classes.most_common(5)
    ]
    remote_sessions = sum(d["sessions"] for d in connect_devices)
    non_phone_sessions = sum(d["sessions"] for d in connect_devices if d["kind"] != "mobile")
    connect_os = [host_os] + [o for o in dict.fromkeys(d["os"] for d in connect_devices if d["os"]) if o != host_os]
    connect = {
        "active": len(connect_devices) >= 2 and remote_sessions >= 20,
        "hostOs": host_os,
        "devices": connect_devices,
        "osList": connect_os,
        "remoteSessions": remote_sessions,
        "nonPhoneSessions": non_phone_sessions,
        "hostAppSessions": host_app_sessions,
        "pairedDevices": connected_devices,
    }

    # Linked machines. Only label, access, dates and the fenced flag are read.
    linked_envs_list: list[str] = []
    linked_rows: list[dict[str, Any]] = []
    if table_exists(cur, "peer_environment_links"):
        pel_cols = table_columns(cur, "peer_environment_links")
        sel = [c for c in ("label", "access", "linked_at", "last_reached_at", "fenced") if c in pel_cols]
        if sel:
            for row in cur.execute(f"SELECT {', '.join(sel)} FROM peer_environment_links"):
                rec = dict(zip(sel, row))
                if rec.get("fenced"):
                    continue
                linked_rows.append(rec)
                if rec.get("label"):
                    linked_envs_list.append(rec["label"])

    # T3 tool usage by name (time-boxed), with fast file-count fallbacks.
    att_dir = userdata_dir / "attachments"
    html_attachments = len(list(att_dir.glob("*.html"))) if att_dir.exists() else 0
    dev_sessions_dir = userdata_dir / "device" / "agent-device" / "sessions"
    device_session_dirs = 0
    if dev_sessions_dir.exists():
        for p in dev_sessions_dir.iterdir():
            if not p.is_dir():
                continue
            if year is not None:
                try:
                    if to_local(datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc), local_tz).year != year:
                        continue
                except OSError:
                    continue
            device_session_dirs += 1
    tools = scan_tool_names(db, year, tool_scan_seconds, local_tz, need_env_calls=bool(linked_rows))
    if tools:
        t_done = tools["completed"]
        visualizations = html_attachments or int(t_done.get("html_render", 0))
        browser_sessions = int(t_done.get("preview_open", 0))
        device_sessions = int(t_done.get("device_open", 0)) or device_session_dirs
        machine_handoffs = int(t_done.get("t3_thread_handoff", 0)) + int(t_done.get("t3_worktree_handoff", 0))
        env_calls = tools["envCalls"]
    else:
        visualizations = html_attachments
        browser_sessions = 0
        device_sessions = device_session_dirs
        machine_handoffs = 0
        env_calls = Counter()

    hosts_dir = userdata_dir / "device" / "hosts"
    device_hosts = len(list(hosts_dir.glob("*.json"))) if hosts_dir.exists() else 0  # counted, never opened

    fleet = None
    if linked_rows:
        ranked_envs = env_calls.most_common()
        local_calls = ranked_envs[0][1] if ranked_envs else 0
        remote_calls = sum(n for _, n in ranked_envs[1:])
        all_calls = local_calls + remote_calls
        fleet_list = [{"label": "This machine", "kind": host_os,
                       "sharePct": round(local_calls / all_calls * 100) if all_calls else None}]
        for i, rec in enumerate(linked_rows[:4]):
            n = ranked_envs[i + 1][1] if i + 1 < len(ranked_envs) else 0
            since = short_day(str(rec.get("linked_at") or "")[:10])
            fleet_list.append({
                "label": rec.get("label") or f"Linked machine {i + 1}",
                "kind": f"linked {since}" if since else "linked machine",
                "sharePct": round(n / all_calls * 100) if all_calls else None,
            })
        fleet = {
            "machines": 1 + len(linked_rows),
            "handoffs": machine_handoffs,
            "remoteCalls": remote_calls,
            "deviceHosts": device_hosts,
            "list": fleet_list,
        }

    new_projects = 0
    if table_exists(cur, "projection_projects"):
        for (created,) in cur.execute("SELECT created_at FROM projection_projects"):
            if not in_local_year(created, year, local_tz):
                continue
            new_projects += 1

    ba_dir = userdata_dir / "browser-artifacts"
    browser_screenshots = browser_recordings = 0
    if ba_dir.exists():
        for p in glob.glob(str(ba_dir / "*")):
            if p.endswith((".png", ".jpg", ".webp")):
                browser_screenshots += 1
            elif p.endswith((".mp4", ".webm")):
                browser_recordings += 1

    device_dir = userdata_dir / "device"
    device_artifacts = len(list(device_dir.glob("*"))) if device_dir.exists() else 0

    # 8. Token usage across ALL harnesses
    token_stats = extract_token_usage(userdata_dir, year, local_tz, manifest_names)

    # Derived metrics
    total_threads = top_threads + subagent_threads
    user_started = created_by.get("user", 0)
    agent_started = created_by.get("agent", 0)
    multiplier_ratio = round(agent_started / max(user_started, 1), 1)
    active_days = len(all_active_days)
    compute_hours = round(total_compute_secs / 3600.0, 1)
    compute_days = round(compute_hours / 24.0, 1)
    timed_span_days = max(v2_active_days, 1)
    time_dilation = round(compute_hours / (timed_span_days * 24.0), 2)

    mobile_starts = creation_sources.get("mobile", 0)
    web_starts = creation_sources.get("web", 0)
    human_surface_total = mobile_starts + web_starts
    mobile_start_pct = round(mobile_starts / human_surface_total * 100, 1) if human_surface_total else 0.0

    pr_states = Counter(v["state"] for v in prs_by_url.values())
    merged_prs = pr_states.get("merged", 0)
    total_prs = len(prs_by_url)
    merge_rate_pct = round(merged_prs / max(total_prs, 1) * 100, 1) if total_prs else 0.0
    pr_repo_counts = Counter(v["repo"] for v in prs_by_url.values())

    effort_total = sum(effort_buckets.values())
    high_plus = effort_buckets["high"] + effort_buckets["max"]
    high_plus_pct = round(high_plus / max(effort_total, 1) * 100, 1) if effort_total else 0.0

    interrupted_total = run_statuses.get("interrupted", 0) + run_statuses.get("cancelled", 0)
    completed_total = run_statuses.get("completed", 0)
    completion_rate_pct = round(completed_total / max(total_runs, 1) * 100, 1) if total_runs else 0.0

    marathon_list = [
        {
            "title": thread_titles.get(tid, "Untitled thread"),
            "project": projects.get(thread_proj.get(tid, ""), {}).get("title", "No project"),
            "runs": rcnt,
        }
        for tid, rcnt in thread_run_counts.most_common(5)
    ]

    top_projects = [
        {
            "title": projects.get(pid, {}).get("title", "No project"),
            "threads": cnt,
            "topLevelThreads": proj_top_threads.get(pid, 0),
        }
        for pid, cnt in proj_all_threads.most_common(6)
    ]

    relay_list = [
        {"from": pretty_provider(p1), "to": pretty_provider(p2), "count": cnt, "crossProvider": p1 != p2}
        for (p1, p2), cnt in relay_pairs.most_common(8)
    ]
    cross_provider_pct = round(cross_provider_count / max(subagent_total, 1) * 100, 1)

    top_models = [
        {"provider": pretty_provider(p), "model": pretty_model(m, manifest_names), "runs": cnt, "sharePct": round(cnt / max(total_runs, 1) * 100, 1)}
        for (p, m), cnt in model_runs.most_common(6)
    ]

    providers_summary = [
        {"id": p, "name": pretty_provider(p), "runs": cnt, "sharePct": round(cnt / max(total_runs, 1) * 100, 1)}
        for p, cnt in provider_runs.most_common()
    ]

    monthly_evolution = [
        {
            "month": mk,
            "label": datetime.strptime(mk + "-01", "%Y-%m-%d").strftime("%b %Y"),
            "total": sum(month_provider_runs[mk].values()),
            "providers": {pretty_provider(k): v for k, v in month_provider_runs[mk].items()},
        }
        for mk in sorted(month_provider_runs.keys())
    ]

    peak_hour = hour_runs.most_common(1)[0][0] if hour_runs else 12
    hour_label = (
        "12 AM" if peak_hour == 0
        else "12 PM" if peak_hour == 12
        else f"{peak_hour} AM" if peak_hour < 12
        else f"{peak_hour - 12} PM"
    )
    total_hourly = sum(hour_runs.values())
    night_runs = sum(hour_runs.get(h, 0) for h in (22, 23, 0, 1, 2, 3))
    morning_runs = sum(hour_runs.get(h, 0) for h in (5, 6, 7, 8, 9, 10))
    afternoon_runs = sum(hour_runs.get(h, 0) for h in (12, 13, 14, 15, 16, 17))
    night_pct = round(night_runs / max(total_hourly, 1) * 100, 1) if total_hourly else 0.0
    chronotype = (
        "Night owl" if night_pct >= 26
        else "Early bird" if (morning_runs / max(total_hourly, 1) * 100) >= 32
        else "Afternoon builder" if (afternoon_runs / max(total_hourly, 1) * 100) >= 36
        else "All-hours"
    )

    # Human prompt voice (aggregate counts only, never storing raw message text)
    voice_patterns = {
        "actually": re.compile(r"\bactually\b", re.I),
        "fix": re.compile(r"\b(fix|broken|bug)\b", re.I),
        "test": re.compile(r"\b(test|verify|check)\b", re.I),
        "ship": re.compile(r"\b(ship|push|merge|commit)\b", re.I),
        "wait": re.compile(r"\b(wait|hold on)\b", re.I),
        "nice": re.compile(r"\b(lgtm|looks good|nice|awesome|perfect)\b", re.I),
        "sorry": re.compile(r"\b(sorry|my bad|oops)\b", re.I),
        "please": re.compile(r"\b(please|pls|plz)\b", re.I),
        "thanks": re.compile(r"\b(thanks|thank you|thx|ty)\b", re.I),
    }
    voice_counts: Counter[str] = Counter()
    voice_word_lens: list[int] = []
    voice_prompts = voice_questions = voice_attachments = 0
    if table_exists(cur, "orchestration_v2_projection_messages"):
        v2_msg_q = """
            SELECT created_at, payload_json
            FROM orchestration_v2_projection_messages
            WHERE role = 'user'
              AND json_extract(payload_json, '$.createdBy') = 'user'
        """
        for ts_str, pjson in cur.execute(v2_msg_q):
            if not in_local_year(ts_str, year, local_tz):
                continue
            try:
                pj = json.loads(pjson) if pjson else {}
            except Exception:
                continue
            txt = (pj.get("text") or "").strip()
            att = pj.get("attachments")
            has_att = isinstance(att, list) and len(att) > 0
            if not txt and not has_att:
                continue
            voice_prompts += 1
            if has_att:
                voice_attachments += 1
            if txt:
                voice_word_lens.append(len(txt.split()))
                if "?" in txt:
                    voice_questions += 1
                for vk, vrx in voice_patterns.items():
                    if vrx.search(txt):
                        voice_counts[vk] += 1
    if table_exists(cur, "projection_thread_messages"):
        for ts_str, txt, att_json in cur.execute(
            "SELECT created_at, text, attachments_json FROM projection_thread_messages WHERE role = 'user'"
        ):
            if not in_local_year(ts_str, year, local_tz):
                continue
            s = (txt or "").strip()
            has_att = bool(att_json and att_json not in ("[]", "null", ""))
            if not s and not has_att:
                continue
            voice_prompts += 1
            if has_att:
                voice_attachments += 1
            if s:
                voice_word_lens.append(len(s.split()))
                if "?" in s:
                    voice_questions += 1
                for vk, vrx in voice_patterns.items():
                    if vrx.search(s):
                        voice_counts[vk] += 1
    voice_word_lens.sort()
    voice_median_words = voice_word_lens[len(voice_word_lens) // 2] if voice_word_lens else 0
    voice_style = (
        "One-liner" if voice_median_words <= 12
        else "Direct" if voice_median_words <= 28
        else "Detailed" if voice_median_words <= 60
        else "Spec writer"
    )
    voice_polite = voice_counts["please"] + voice_counts["thanks"]
    voice_stats = {
        "prompts": voice_prompts,
        "medianWords": voice_median_words,
        "style": voice_style,
        "questions": voice_questions,
        "withAttachments": voice_attachments,
        "polite": voice_polite,
        "politePct": round(voice_polite / max(voice_prompts, 1) * 100, 1) if voice_prompts else 0.0,
        "counts": {k: int(voice_counts[k]) for k in voice_patterns},
    }

    # Delegation shape: how deep the thread tree goes and how big one family got
    depth_memo: dict[str, int] = {}

    def depth_of(tid0: str) -> int:
        chain: list[str] = []
        cur_id = tid0
        while cur_id in parent_of and cur_id not in depth_memo and len(chain) < 64:
            chain.append(cur_id)
            cur_id = parent_of[cur_id]
        base = depth_memo.get(cur_id, 0)
        for node in reversed(chain):
            base += 1
            depth_memo[node] = base
        return depth_memo.get(tid0, 0)

    delegation_levels = max((depth_of(t) for t in parent_of), default=0)
    largest_family = max(family_size.values(), default=0)
    max_subagents_per_run = max(subagents_per_run.values(), default=0)

    run_durations.sort()
    median_run_secs = run_durations[len(run_durations) // 2] if run_durations else 0.0
    p90_run_secs = run_durations[int(len(run_durations) * 0.9)] if run_durations else 0.0

    wk = human_weekday_runs if human_weekday_runs else weekday_runs
    weekday_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    top_weekday = weekday_names[wk.most_common(1)[0][0]] if wk else None
    weekend_pct = round((weekday_runs[5] + weekday_runs[6]) / max(sum(weekday_runs.values()), 1) * 100, 1) if weekday_runs else 0.0

    merged_list = [v for v in prs_by_url.values() if v["state"] == "merged"]
    merge_days: Counter[str] = Counter()
    for v in merged_list:
        m_dt = parse_iso(v.get("mergedAt"))
        if m_dt:
            merge_days[to_local(m_dt, local_tz).strftime("%Y-%m-%d")] += 1
    best_merge_day = None
    if merge_days:
        bd, bn = merge_days.most_common(1)[0]
        best_merge_day = {"date": bd, "label": short_day(bd), "count": bn}

    limit_months: Counter[str] = Counter()
    for ra in limit_windows:
        if not in_local_year(ra, year, local_tz):
            continue
        ldt = local_dt_for(ra, local_tz)
        limit_months[ldt.strftime("%Y-%m") if ldt else ra[:7]] += 1
    limit_top = limit_months.most_common(1)[0] if limit_months else None

    result: dict[str, Any] = {
        "year": year or datetime.now().year,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "timeDilation": {
            "computeHours": compute_hours,
            "computeDays": compute_days,
            "totalRuns": total_runs,
            "timedRuns": timed_runs,
            "activeDays": active_days,
            "v2ActiveDays": v2_active_days,
            "v1Messages": v1_message_count,
            "avgAgentHoursPerActiveDay": round(compute_hours / timed_span_days, 1),
            "timeDilationFactor": time_dilation,
            "firstThreadAt": first_seen_at,
            "medianRunSeconds": round(median_run_secs),
            "p90RunMinutes": round(p90_run_secs / 60.0, 1),
            "longestRunHours": round(longest_completed_secs / 3600.0, 1),
        },
        "origin": origin_stats,
        "heatmap": {
            "days": heatmap_days,
            "startDay": all_active_days[0] if all_active_days else None,
            "endDay": all_active_days[-1] if all_active_days else None,
        },
        "tokens": token_stats,
        "threads": {
            "total": total_threads,
            "topLevel": top_threads,
            "subagent": subagent_threads,
            "userStarted": user_started,
            "agentStarted": agent_started,
            "multiplierRatio": multiplier_ratio,
            "settled": settled_threads,
            "pinned": pinned_threads,
            "userForked": user_forked_threads,
            "appOwnedSubagents": app_owned_subagents,
            "providerNativeSubagents": provider_native_subagents,
            "subagentTotal": subagent_total,
            "appOwnedPct": round(app_owned_subagents / max(subagent_total, 1) * 100, 1),
            "delegationLevels": delegation_levels,
            "largestFamily": largest_family,
            "maxSubagentsPerRun": max_subagents_per_run,
            "topLevelSettled": top_settled,
            "topLevelOpen": top_open,
            "avgDaysToSettle": round(sum(top_settle_days) / len(top_settle_days), 1) if top_settle_days else 0.0,
        },
        "relay": {
            "pairs": relay_list,
            "crossProviderCount": cross_provider_count,
            "crossProviderPct": cross_provider_pct,
            "contextHandoffs": handoff_count,
            "contextTransfers": transfer_count,
        },
        "concurrency": {
            "peakConcurrent": peak_c,
            "peakConcurrentAt": peak_c_date,
            "peakDayLabel": peak_day_label,
            "peakDayRuns": peak_day_runs,
            "longestStreak": longest_streak,
            "topDays": [
                {"date": datetime.strptime(d, "%Y-%m-%d").strftime("%b %d"), "runs": c}
                for d, c in day_runs.most_common(7)
            ],
        },
        "models": {
            "providers": providers_summary,
            "topModels": top_models,
            "topModelsByTokens": token_stats.get("topModelsByTokens", []),
            "monthlyEvolution": monthly_evolution,
            "modelBreakup": model_breakup,
        },
        "shipping": {
            "worktrees": worktree_threads,
            "worktreePct": round(worktree_threads / max(total_threads, 1) * 100, 1),
            "checkpoints": checkpoints_count,
            "plans": plans_count,
            "totalPrs": total_prs,
            "mergedPrs": merged_prs,
            "openPrs": pr_states.get("open", 0),
            "closedPrs": pr_states.get("closed", 0),
            "mergeRatePct": merge_rate_pct,
            "topPrRepos": [{"repo": r, "count": c} for r, c in pr_repo_counts.most_common(5)],
            "topProjects": top_projects,
            "marathonThreads": marathon_list[:4],
            "additions": sum(v.get("additions") or 0 for v in merged_list),
            "deletions": sum(v.get("deletions") or 0 for v in merged_list),
            "changedFiles": sum(v.get("changedFiles") or 0 for v in merged_list),
            "bestMergeDay": best_merge_day,
            "mergedOnRed": sum(1 for v in merged_list if v.get("checksState") == "failing"),
        },
        "quirks": {
            "effortDial": {
                "low": effort_buckets["low"],
                "medium": effort_buckets["medium"],
                "high": effort_buckets["high"],
                "max": effort_buckets["max"],
                "total": effort_total,
                "highPlusPct": high_plus_pct,
            },
            "interruptedCount": interrupted_total,
            "failedCount": run_statuses.get("failed", 0),
            "completionRatePct": completion_rate_pct,
            "ghostRun": ghost_run,
            "lateNightHumanRuns": late_night_human_runs,
            "longestHumanSessionHours": longest_human_session_hours,
            "leftOnRead": left_on_read,
            "leverage": leverage,
            "pinnedThreads": pinned_threads,
            "toolCalls": tool_calls_total,
            "toolCallsFailed": tool_calls_failed,
            "approvalPrompts": approval_prompts,
            "limitWalls": {
                "count": sum(limit_months.values()),
                "topMonth": datetime.strptime(limit_top[0] + "-01", "%Y-%m-%d").strftime("%B") if limit_top else None,
                "topMonthCount": limit_top[1] if limit_top else 0,
            },
            "compactions": compactions,
            "visualizations": visualizations,
            "visualizationsSource": "attachment files" if html_attachments else "tool calls",
            "newProjects": new_projects,
        },
        "controlPlane": {
            "hostOs": host_os,
            "mobileStarts": mobile_starts,
            "webStarts": web_starts,
            "mobileStartPct": mobile_start_pct,
            "mobileSessions": mobile_sessions,
            "tabletSessions": tablet_sessions,
            "desktopSessions": desktop_sessions,
            "connectedDevices": connected_devices,
            "deviceOS": [os_name for os_name, _ in device_os_counts.most_common(4)],
            "linkedEnvironments": len(linked_envs_list),
            "linkedEnvironmentNames": linked_envs_list[:4],
            "deviceToolsActive": device_artifacts > 0,
            "scheduledTasks": scheduled_task_count,
            "scheduledRuns": scheduled_runs_total,
            "browserScreenshots": browser_screenshots,
            "browserRecordings": browser_recordings,
            "browserSessions": browser_sessions,
            "deviceSessions": device_sessions,
            "toolScan": "complete" if tools else "skipped",
            "connect": connect,
            "fleet": fleet,
        },
        "rhythm": {
            "peakHour": peak_hour,
            "peakHourLabel": hour_label,
            "peakHourRuns": hour_runs.get(peak_hour, 0),
            "hourly": [{"hour": h, "runs": hour_runs.get(h, 0)} for h in range(24)],
            "longestStreak": longest_streak,
            "topWeekday": top_weekday,
            "weekendPct": weekend_pct,
            "nightPct": night_pct,
            "chronotype": chronotype,
        },
        "voice": voice_stats,
    }

    result["persona"] = compute_persona(result)
    result["fingerprint"] = compute_fingerprint(result)
    result["persona"]["name"] = result["fingerprint"]["name"]  # the card title and the Blend code agree
    result["blendCode"] = make_blend_code(result)
    result["selectedSlides"] = select_adaptive_slides(result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract T3 Code Wrapped stats (read-only)")
    parser.add_argument("--userdata", default=None, help="Path to ~/.t3/userdata")
    parser.add_argument("--year", type=int, default=None, help="Filter to a specific year (e.g. 2026)")
    parser.add_argument("--out", default=None, help="Optional output JSON file path")
    parser.add_argument(
        "--tool-scan-seconds", type=float, default=3.0,
        help="Time budget for counting T3 tool calls by name (0 skips it and uses file counts)",
    )
    args = parser.parse_args()

    userdata = find_userdata_dir(args.userdata)
    data = extract_wrapped(userdata, year=args.year, tool_scan_seconds=args.tool_scan_seconds)
    out_json = json.dumps(data, indent=2)
    if args.out:
        Path(args.out).write_text(out_json, encoding="utf-8")
        print(f"Wrote T3 Code Wrapped stats to {args.out}", file=sys.stderr)
    else:
        print(out_json)


if __name__ == "__main__":
    main()
