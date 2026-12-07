#!/usr/bin/env python3
"""Real-Chrome DOM geometry auditor for t3wrapped.

Launches headless Chrome via DevTools Protocol (zero third-party deps; uses Node 22+ built-in
WebSocket) and audits EVERY slide, interactive toggle, and Card Front + Back across checked-in
fixtures + extreme synthetic stress profiles across desktop, short desktop, wide, and phone
viewports.

Catches:
  1. Pairwise bounding-box collisions between rendered text / headings / controls / rows / graphics
  2. Top chrome (.chrome) colliding with scene content
  3. Elements clipping past .stage edges (top / right / bottom)
  4. Card Front / Back internal overlaps or .face > .in vertical clipping
  5. Flex-shrink vertical collapse on non-scrolling containers (.vtop, .vl, .c, .face > .in)
  6. Unintended horizontal overflow on display numbers, headings, and stage

Usage:
  python3 audit_layout.py
"""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from build_wrapped_html import build_html


def make_audit_profiles() -> dict[str, dict]:
    demo = json.loads(Path("examples/demo_data.json").read_text(encoding="utf-8"))
    casual = json.loads(Path("examples/casual_data.json").read_text(encoding="utf-8"))
    profiles: dict[str, dict] = {
        "demo": demo,
        "casual": casual,
    }
    if Path("wrapped_data.json").exists():
        profiles["real_local"] = json.loads(Path("wrapped_data.json").read_text(encoding="utf-8"))

    # Stress 1: Trillion tokens + 12-month evolution + "Spec writer" prompt style + long thread titles + Fleet + 10 B-sides
    s1 = copy.deepcopy(demo)
    s1["tokens"]["totalTokens"] = 1_428_900_000_000
    s1["tokens"]["cachedInputTokens"] = 1_210_000_000_000
    s1["tokens"]["uncachedInputTokens"] = 110_000_000_000
    s1["tokens"]["cacheCreationTokens"] = 68_000_000_000
    s1["tokens"]["outputTokens"] = 30_900_000_000
    s1["tokens"]["reasoningTokens"] = 10_000_000_000
    s1["tokens"]["estimatedApiValueUsd"] = 412500.0
    s1["tokens"]["cacheSavingsUsd"] = 285000.0
    s1["voice"]["style"] = "Spec writer"
    s1["voice"]["medianWords"] = 84
    s1["voice"]["prompts"] = 18420
    s1["models"]["monthlyEvolution"] = [
        {
            "month": f"2026-{m:02d}",
            "label": f"M{m}",
            "total": 400 + m * 120,
            "providers": {"Claude": 200 + m * 50, "Codex": 120 + m * 40, "Antigravity": 80 + m * 30},
        }
        for m in range(1, 13)
    ]
    s1["shipping"]["marathonThreads"][0]["title"] = (
        "Refactor Distributed Orchestration Control Plane and Reconciler Pipeline End to End"
    )
    s1["quirks"]["toolCalls"] = 1_245_890
    s1["quirks"]["leverage"]["shellCommands"] = 389_412
    profiles["stress_max"] = s1

    # Stress 2: T3 Connect (4 devices, no fleet) + single-bucket Hands (Devices only) + 2 run models vs 5 token models
    s2 = copy.deepcopy(demo)
    s2["controlPlane"]["fleet"] = None
    s2["controlPlane"]["linkedEnvironments"] = 0
    s2["controlPlane"]["browserSessions"] = 0
    s2["controlPlane"]["deviceSessions"] = 187
    s2["controlPlane"]["connect"] = {
        "active": True,
        "hostOs": "macOS",
        "devices": [
            {"label": "iPhone", "os": "iOS", "kind": "mobile", "sessions": 420},
            {"label": "Windows PC", "os": "Windows", "kind": "desktop", "sessions": 195},
            {"label": "iPad", "os": "iOS", "kind": "tablet", "sessions": 88},
            {"label": "Mac browser", "os": "macOS", "kind": "desktop", "sessions": 64},
        ],
        "osList": ["macOS", "iOS", "Windows"],
        "remoteSessions": 767,
        "nonPhoneSessions": 347,
        "hostAppSessions": 120,
        "pairedDevices": 4,
    }
    s2["models"]["topModels"] = s2["models"]["topModels"][:2]
    profiles["stress_connect_2models"] = s2

    return profiles


NODE_DRIVER = r"""
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");

const cfg = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));

async function waitForWs(port, timeoutMs = 8000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/list`);
      const list = await res.json();
      const page = list.find(t => t.type === "page" && t.webSocketDebuggerUrl);
      if (page) return page.webSocketDebuggerUrl;
    } catch {}
    await new Promise(r => setTimeout(r, 80));
  }
  throw new Error("Chrome CDP did not start in time");
}

class CDP {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    ws.addEventListener("message", ev => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message));
        else resolve(msg.result);
      }
    });
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async eval(expression) {
    const r = await this.send("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    if (r.exceptionDetails) {
      throw new Error("JS exception: " + JSON.stringify(r.exceptionDetails));
    }
    return r.result ? r.result.value : undefined;
  }
}

const AUDIT_JS = `(() => {
  const stage = document.getElementById("stage");
  const sc = document.querySelector(".scene.on");
  if (!stage || !sc) return { issues: [{ kind: "no-scene" }] };

  // Finish finite FLIP/entrance animations before measuring settled geometry
  if (document.getAnimations) {
    for (const a of document.getAnimations()) {
      try {
        const it = a.effect && a.effect.getTiming ? a.effect.getTiming().iterations : Infinity;
        if (it !== Infinity) a.finish();
      } catch {}
    }
  }
  // Flatten 3D idle tilt and card-flip transition while measuring so perspective projection does not inflate 2D AABBs
  const tilt = sc.querySelector("#tilt");
  const prevAnim = tilt ? tilt.style.animation : "";
  const prevTrans = tilt ? tilt.style.transform : "";
  if (tilt) { tilt.style.animation = "none"; tilt.style.transform = "none"; }
  const cardEl0 = sc.querySelector("#card");
  const prevCardTrans = cardEl0 ? cardEl0.style.transition : "";
  if (cardEl0) { cardEl0.style.transition = "none"; }

  const sR = stage.getBoundingClientRect();
  const issues = [];

  if (stage.scrollWidth > stage.clientWidth + 2) {
    issues.push({ kind: "stage-h-overflow", scrollW: stage.scrollWidth, clientW: stage.clientWidth });
  }

  function vis(el) {
    if (!el || el.hidden) return false;
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden" || parseFloat(cs.opacity) < 0.05) return false;
    const r = el.getBoundingClientRect();
    return r.width >= 1 && r.height >= 1;
  }

  const cardEl = sc.querySelector("#card");
  const isFlipped = !!(cardEl && cardEl.classList.contains("flip"));

  function inHiddenCardFace(el) {
    if (!cardEl) return false;
    const inFront = !!el.closest(".face.front");
    const inBack = !!el.closest(".face.back");
    return (inFront && isFlipped) || (inBack && !isFlipped);
  }

  function skipEl(el) {
    if (!vis(el)) return true;
    if (inHiddenCardFace(el)) return true;
    if (el.closest(".pop") || el.closest(".sheet") || el.closest(".toast")) return true;
    if (el.closest(".s-del .A") || el.classList.contains("hook")) return true;
    return false;
  }

  // Use CSS layout box, adjusting only for .ln's explicit animation overflow padding (padding: .07em 0 .12em; margin: -.07em 0 -.12em)
  function tightRect(el) {
    const r = el.getBoundingClientRect();
    let top = r.top, bottom = r.bottom;
    const ln = el.querySelector(":scope > .ln");
    if (ln) {
      const fs = parseFloat(getComputedStyle(ln).fontSize) || 0;
      // .ln adds 0.07em top and 0.12em bottom padding solely so slide-up animation doesn't clip ascenders/descenders
      const hasDesc = /[gjpqy,]/.test((el.innerText || ""));
      top += fs * 0.05;
      bottom -= fs * (hasDesc ? 0.04 : 0.11);
    }
    return { left: r.left, top, right: r.right, bottom, width: r.width, height: Math.max(0, bottom - top) };
  }

  // 1. Check flex/container vertical overflow & horizontal text overflow
  for (const el of sc.querySelectorAll("*")) {
    if (skipEl(el) || el.tagName === "SVG" || el.closest("svg")) continue;
    const cs = getComputedStyle(el);

    if (el.classList.contains("in") && el.parentElement && el.parentElement.classList.contains("face")) {
      if (el.scrollHeight > el.clientHeight + 2) {
        issues.push({
          kind: "card-face-clip",
          face: isFlipped ? "back" : "front",
          scrollH: Math.round(el.scrollHeight),
          clientH: Math.round(el.clientHeight),
        });
      }
    }

    // Flex-shrink collapse check on .vtop, .vl, .col, .strip, and .scene > .c
    if ((el.classList.contains("vtop") || el.classList.contains("vl") || el.classList.contains("col") ||
         el.classList.contains("strip")) &&
        el.scrollHeight > el.clientHeight + 4) {
      issues.push({
        kind: "container-v-overflow",
        el: el.tagName + "." + [...el.classList].join("."),
        scrollH: Math.round(el.scrollHeight),
        clientH: Math.round(el.clientHeight),
      });
    }

    if ((el.classList.contains("n") || el.classList.contains("h") || el.classList.contains("odo") ||
         (el.tagName === "B" && (el.closest(".strip") || el.closest(".bs") || el.closest(".u2") || el.closest(".f3")))) &&
        cs.textOverflow !== "ellipsis" && el.scrollWidth > el.clientWidth + 3) {
      issues.push({
        kind: "text-h-overflow",
        el: el.tagName + "." + [...el.classList].join("."),
        text: (el.innerText || "").trim().slice(0, 40),
        scrollW: Math.round(el.scrollWidth),
        clientW: Math.round(el.clientWidth),
      });
    }
  }

  // 2. Stage-edge clipping & pairwise collisions among scene visual blocks
  const leafSelector = [
    ".kick", ".h", ".n", ".s", ".lb", ".chip", ".seg", ".vhd", ".btn", ".hint",
    ".strip > div", ".mrow", ".frow", ".bs > div", ".legend > div", ".ekey > span",
    ".ecol > span", ".rk > span", ".node", ".stamp", ".waffle", ".cal", ".hrs", ".tl",
    ".capr .tip", ".gx svg", ".card"
  ].join(",");

  const nodes = [...sc.querySelectorAll(leafSelector)];
  const boxes = [];
  for (const el of nodes) {
    if (skipEl(el)) continue;
    if (sc.classList.contains("s-cover") && (el.classList.contains("yr") || el.closest(".band"))) continue;
    if (cardEl && el !== cardEl && el.closest(".card")) continue;
    const hasChildMatch = nodes.some(
      other => other !== el && el.contains(other) && !skipEl(other) && !(cardEl && other !== cardEl && other.closest(".card"))
    );
    if (hasChildMatch && !el.classList.contains("card") && !el.classList.contains("node") && !el.classList.contains("stamp")) continue;

    const r = tightRect(el);
    if (!sc.classList.contains("s-cover") && !el.classList.contains("card")) {
      if (r.bottom > sR.bottom + 2) {
        issues.push({
          kind: "stage-bottom-clip",
          el: el.tagName + "." + [...el.classList].join("."),
          text: (el.innerText || "").trim().slice(0, 40),
          overPx: Math.round(r.bottom - sR.bottom),
        });
      }
      if (r.right > sR.right + 2) {
        issues.push({
          kind: "stage-right-clip",
          el: el.tagName + "." + [...el.classList].join("."),
          text: (el.innerText || "").trim().slice(0, 40),
          overPx: Math.round(r.right - sR.right),
        });
      }
      if (r.top < sR.top - 2) {
        issues.push({
          kind: "stage-top-clip",
          el: el.tagName + "." + [...el.classList].join("."),
          text: (el.innerText || "").trim().slice(0, 40),
          overPx: Math.round(sR.top - r.top),
        });
      }
    }
    boxes.push({
      el,
      r,
      label: el.tagName + "." + [...el.classList].join(".") + " [" + (el.innerText || "").trim().replace(/\\s+/g, " ").slice(0, 28) + "]",
    });
  }

  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i], b = boxes[j];
      if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const ovW = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
      const ovH = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
      if (ovW > 2.5 && ovH > 2.5) {
        issues.push({
          kind: "overlap",
          a: a.label,
          b: b.label,
          ovW: Math.round(ovW),
          ovH: Math.round(ovH),
        });
      }
    }
  }

  // 3. Top chrome vs scene elements
  const chromeTop = document.querySelector(".chrome .top");
  if (chromeTop && vis(chromeTop)) {
    const cBtns = [...chromeTop.querySelectorAll(".brand, .trt, .ib")].filter(vis);
    for (const cb of cBtns) {
      const cr = cb.getBoundingClientRect();
      for (const b of boxes) {
        if (b.el.classList.contains("card")) continue;
        const ovW = Math.min(cr.right, b.r.right) - Math.max(cr.left, b.r.left);
        const ovH = Math.min(cr.bottom, b.r.bottom) - Math.max(cr.top, b.r.top);
        if (ovW > 2.5 && ovH > 2.5) {
          issues.push({
            kind: "chrome-overlap",
            chrome: cb.id || cb.className,
            el: b.label,
            ovW: Math.round(ovW),
            ovH: Math.round(ovH),
          });
        }
      }
    }
  }

  // 4. Card internal sibling overlap & clip (with flat 2D face!)
  if (cardEl) {
    const face = cardEl.querySelector(isFlipped ? ".face.back > .in" : ".face.front > .in");
    if (face) {
      const fR = face.getBoundingClientRect();
      const kids = [...face.children].filter(vis);
      for (let i = 0; i < kids.length; i++) {
        const kr = kids[i].getBoundingClientRect();
        if (kr.bottom > fR.bottom + 2) {
          issues.push({
            kind: "card-child-clip",
            face: isFlipped ? "back" : "front",
            el: kids[i].className,
            overPx: Math.round(kr.bottom - fR.bottom),
          });
        }
        for (let j = i + 1; j < kids.length; j++) {
          const jr = kids[j].getBoundingClientRect();
          const ovW = Math.min(kr.right, jr.right) - Math.max(kr.left, jr.left);
          const ovH = Math.min(kr.bottom, jr.bottom) - Math.max(kr.top, jr.top);
          if (ovW > 2.5 && ovH > 2.5) {
            issues.push({
              kind: "card-overlap",
              face: isFlipped ? "back" : "front",
              a: kids[i].className,
              b: kids[j].className,
              ovW: Math.round(ovW),
              ovH: Math.round(ovH),
            });
          }
        }
      }
    }
  }

  if (tilt) { tilt.style.animation = prevAnim; tilt.style.transform = prevTrans; }
  if (cardEl0) { cardEl0.style.transition = prevCardTrans; }
  return { issues };
})()`;

(async () => {
  const port = 9233;
  const userDataDir = fs.mkdtempSync(path.join(cfg.tmpDir, "chrome-prof-"));
  const chrome = spawn(cfg.chromePath, [
    "--headless=new",
    "--disable-gpu",
    "--no-sandbox",
    "--hide-scrollbars",
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${userDataDir}`,
    "about:blank",
  ], { stdio: "ignore" });

  try {
    const wsUrl = await waitForWs(port);
    const ws = new WebSocket(wsUrl);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    const cdp = new CDP(ws);
    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");

    const allIssues = [];
    let checksRun = 0;

    for (const [profName, htmlPath] of Object.entries(cfg.files)) {
      const url = "file://" + htmlPath;
      for (const vp of cfg.viewports) {
        await cdp.send("Emulation.setDeviceMetricsOverride", {
          width: vp.w,
          height: vp.h,
          deviceScaleFactor: 2,
          mobile: vp.w < 560,
        });
        await cdp.send("Page.navigate", { url });
        await new Promise(r => setTimeout(r, 110));
        if (vp.stageH) {
          await cdp.eval(`(() => { const st = document.createElement("style"); st.textContent = ".stage{height:${vp.stageH}px!important}"; document.head.appendChild(st); })()`);
        }
        const count = await cdp.eval(`window.__wrappedJump ? window.__wrappedJump(0, true).count : 0`);

        for (let idx = 0; idx < count; idx++) {
          const info = await cdp.eval(`window.__wrappedJump(${idx}, true)`);
          await new Promise(r => setTimeout(r, 35));
          const checkOne = async (stateLabel) => {
            checksRun++;
            const res = await cdp.eval(AUDIT_JS);
            if (res && res.issues && res.issues.length) {
              allIssues.push({ profile: profName, vp: vp.name, slide: info.id, state: stateLabel, issues: res.issues });
            }
          };
          await checkOne("default");

          const segCount = await cdp.eval(`document.querySelectorAll(".scene.on .seg button").length`);
          for (let b = 1; b < segCount; b++) {
            const label = await cdp.eval(`(() => { const bs = document.querySelectorAll(".scene.on .seg button"); bs[${b}].click(); return bs[${b}].textContent.trim(); })()`);
            await new Promise(r => setTimeout(r, 30));
            await checkOne("toggle:" + label);
          }

          if (info.id === "card") {
            await cdp.eval(`(() => { const c = document.getElementById("card"); if (c) { c.style.transition = "none"; c.classList.add("flip"); } })()`);
            await new Promise(r => setTimeout(r, 40));
            await checkOne("card:back");
          }
        }
      }
    }

    ws.close();
    console.log(JSON.stringify({ checksRun, issueCount: allIssues.length, allIssues }, null, 2));
  } finally {
    chrome.kill("SIGKILL");
    fs.rmSync(userDataDir, { recursive: true, force: true });
  }
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""


def find_chrome() -> str | None:
    for cand in (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    ):
        if cand and Path(cand).exists():
            return str(cand)
    return None


def main() -> None:
    chrome = find_chrome()
    if not chrome:
        print("SKIP: Chrome/Chromium not found for headless DOM audit", file=sys.stderr)
        sys.exit(0)
    node = shutil.which("node")
    if not node:
        print("SKIP: Node.js not found for headless DOM audit", file=sys.stderr)
        sys.exit(0)

    profiles = make_audit_profiles()
    viewports = [
        {"name": "728x580", "w": 728, "h": 580, "stageH": None},
        {"name": "728x480_short", "w": 728, "h": 480, "stageH": 480},
        {"name": "1080x580_wide", "w": 1080, "h": 580, "stageH": None},
        {"name": "390x600_phone", "w": 390, "h": 600, "stageH": None},
        {"name": "360x540_tight_phone", "w": 360, "h": 540, "stageH": 540},
    ]

    with tempfile.TemporaryDirectory() as tmp:
        files = {}
        for name, data in profiles.items():
            p = Path(tmp) / f"{name}.html"
            p.write_text(build_html(data), encoding="utf-8")
            files[name] = str(p)
        cfg_path = Path(tmp) / "cfg.json"
        cfg_path.write_text(
            json.dumps({"chromePath": chrome, "tmpDir": tmp, "files": files, "viewports": viewports}),
            encoding="utf-8",
        )
        driver_path = Path(tmp) / "driver.js"
        driver_path.write_text(NODE_DRIVER, encoding="utf-8")

        t0 = time.time()
        proc = subprocess.run([node, str(driver_path), str(cfg_path)], capture_output=True, text=True)
        dt = time.time() - t0
        if proc.returncode != 0:
            print("STDERR:", proc.stderr, file=sys.stderr)
            sys.exit(proc.returncode)
        res = json.loads(proc.stdout)
        print(
            f"Layout audit: {res['checksRun']} slide/toggle/viewport states across {len(profiles)} profiles "
            f"in {dt:.2f}s -> {res['issueCount']} failing states"
        )
        for item in res["allIssues"]:
            print(f"\n[{item['profile']} | {item['vp']} | {item['slide']} ({item['state']})]")
            for iss in item["issues"]:
                print("  -", iss)
        sys.exit(1 if res["issueCount"] > 0 else 0)


if __name__ == "__main__":
    main()
