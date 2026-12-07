#!/usr/bin/env python3
"""Slot-based image fetch + score + select for `video_loop` scenes (bgSlots).

For each image slot declared in `plan/storyboard.json` (scene["slots"], type=="image"):
  1. fetch  candidates via `pipeline.sources` (openverse + wikimedia, provenance kept)
  2. score  each candidate with a local vision LLM against the SLOT's `concept`
  3. select the best passing candidate (relevance >= THRESHOLD, no text, not too dark,
     cross-slot dHash dedup) -> visuals/final/<sid>/slot_NN.jpg  (NN = 1-based image-slot index)

Provenance of every picked image -> work/slot_credits.json.
Existing final/<sid>/slot_*.jpg are MOVED to bak/ (never deleted).

This is the content-free, reusable version of the slot-image workflow. Episode-specific
data (slot queries/concepts/timing, manuscripts) lives in projects/<id>/, never here.

Usage:
    python3 toolchain/essay_video/slot_images.py <project_root> [sid ...]
    # from the toolchain dir:  python3 -m essay_video.slot_images <project_root> [sid ...]
    # omit sid args to process every scene that declares slots.

Env:
    VISION_URL    OpenAI-compatible vision chat endpoint
                  (default http://127.0.0.1:8080/v1/chat/completions)
    VISION_MODEL  model name sent in the request (default "qwen")

Design notes / hard-won lessons:
  * The scoring prompt MUST bias hard toward photographic realism and cap maps / diagrams /
    charts / illustrations / flags / logos / textbook-slide graphics at <=3 even when
    thematically related — those read as lesson material, not an evocative real-world scene.
  * Auto-scoring can still mis-judge an abstract-concept slot (e.g. a stray photo scores 9).
    For weak slots, curate by eye: fetch candidates, lay them out numbered, pick, then place
    (see skills/essay-video/references/slot-images.md).
  * `max_tokens` must be >= ~800: the vision model is a reasoning model and 80 tokens get
    consumed by reasoning, yielding an empty answer.
  * The per-scene render cache hashes image name+mtime+size, so replacing a slot image
    auto-invalidates that scene. But changing the RENDER CODE (Cards.tsx) does NOT change the
    hash — clear work/render/video/remotion_cache to force a re-render after code changes.
"""
from __future__ import annotations

import sys
import os
import json
import base64
import time
import hashlib
import shutil
import urllib.request
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

# Make the toolchain importable when run as a standalone script.
_TOOLCHAIN = Path(__file__).resolve().parents[1]
if str(_TOOLCHAIN) not in sys.path:
    sys.path.insert(0, str(_TOOLCHAIN))
from pipeline import sources  # noqa: E402

from PIL import Image

_args = sys.argv[1:]
if not _args:
    raise SystemExit("usage: slot_images.py <project_root> [sid ...]")
P = Path(_args[0]).resolve()
ONLY = _args[1:] or None

SB = json.loads((P / "plan/storyboard.json").read_text(encoding="utf-8"))
SLOT_CAND = P / "visuals/slot_candidates"
FINAL = P / "visuals/final"
BAK = P / "bak"
SCORES = P / "work/slot_scores.jsonl"
CREDITS = P / "work/slot_credits.json"

ENABLED = ["openverse", "wikimedia"]
PER_SOURCE = 4
THRESHOLD = 6        # slot concepts are specific; slightly looser than scene-level 7
HAMMING_MAX = 6      # near-duplicate cutoff across slots
VISION_URL = os.environ.get("VISION_URL", "http://127.0.0.1:8080/v1/chat/completions")
VISION_MODEL = os.environ.get("VISION_MODEL", "qwen")

PROMPT = (
    "This image is a background candidate for ONE segment of an essay video about: {concept}\n"
    "Score how well it works as an EVOCATIVE VIDEO BACKGROUND for that segment.\n"
    "Reply with ONLY one JSON object, no markdown, no other text:\n"
    '{"relevance": <integer 0-10. Strongly prefer photographic / realistic images that let a viewer '
    'imagine the scene. Score 3 or BELOW for maps, diagrams, charts, graphs, illustrations, flags, '
    'symbols, logos, clip-art, coats-of-arms, or any textbook/lecture/slide graphic — even if thematically '
    'related — because those read as lesson material, not a real-world scene. A real photograph of the '
    'subject (people, places, objects, landscapes) should score high>, '
    '"has_text": <true if ANY readable text, watermark, caption, or prominent logo is visible>, '
    '"too_dark": <true if the photo is too dark / underexposed to read as a background>}'
)


def call_vision(img_path: Path, concept: str):
    b64 = base64.b64encode(img_path.read_bytes()).decode()
    body = {"model": VISION_MODEL, "messages": [{"role": "user", "content": [
        {"type": "text", "text": PROMPT.replace("{concept}", concept)},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}}]}],
        "max_tokens": 800, "temperature": 0}
    req = urllib.request.Request(VISION_URL,
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    r = json.load(urllib.request.urlopen(req, timeout=120))
    txt = r["choices"][0]["message"]["content"].strip()
    s, e = txt.find("{"), txt.rfind("}")
    if s < 0 or e < 0:
        raise ValueError(f"no json: {txt[:80]}")
    o = json.loads(txt[s:e + 1])
    return {"relevance": int(o.get("relevance", 0)),
            "has_text": bool(o.get("has_text", False)),
            "too_dark": bool(o.get("too_dark", False))}


def dhash(path: Path, hs: int = 8):
    img = Image.open(path).convert("L").resize((hs + 1, hs))
    px = list(img.getdata())
    bits = 0
    for r in range(hs):
        for c in range(hs):
            bits = (bits << 1) | (1 if px[r * (hs + 1) + c] < px[r * (hs + 1) + c + 1] else 0)
    return bits


def hamming(a, b):
    return bin(a ^ b).count("1") if (a is not None and b is not None) else 999


def fetch_slot(tag: str, slot: dict) -> list:
    outdir = SLOT_CAND / tag
    outdir.mkdir(parents=True, exist_ok=True)
    mpath = outdir / "meta.json"
    meta = json.loads(mpath.read_text()) if mpath.exists() else []
    have = {m["url"] for m in meta}
    seen, items = set(), []
    for q in slot.get("queries", []):
        for it in sources.search(q, PER_SOURCE, ENABLED):
            u = it.get("url")
            if not u or u in seen or u in have:
                continue
            seen.add(u)
            items.append(it)
    todo = []
    for it in items:
        src = "ov" if it["source"] == "openverse" else "wm"
        name = f"{src}_{hashlib.md5(it['url'].encode()).hexdigest()[:6]}.jpg"
        dest = outdir / name
        if not dest.exists():
            todo.append((it, name, dest))
        else:
            it.update({"file": name})
            meta.append(it)
            have.add(it["url"])
    if todo:
        print(f"    {len(todo)} to download (8 threads)...", flush=True)
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = {pool.submit(sources.download,
                                [it.get("thumb"), it.get("thumb2"), it.get("url")], dest): (it, name)
                    for it, name, dest in todo}
            for fut in as_completed(futs):
                it, name = futs[fut]
                try:
                    ok = fut.result()
                except Exception:
                    ok = False
                if not ok:
                    continue
                it.update({"file": name})
                meta.append(it)
                have.add(it["url"])
    mpath.write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    return meta


def load_done(tag: str) -> set:
    done = set()
    if SCORES.exists():
        for line in SCORES.open():
            try:
                r = json.loads(line)
                if r.get("slot") == tag and r.get("relevance", -1) != -1:
                    done.add(r["file"])
            except Exception:
                pass
    return done


def score_slot(tag: str, slot: dict, meta: list):
    concept = slot.get("concept", "")
    outdir = SLOT_CAND / tag
    done = load_done(tag)
    fout = SCORES.open("a")
    n = 0
    for m in meta:
        if m["file"] in done:
            continue
        img = outdir / m["file"]
        if not img.exists():
            continue
        t0 = time.time()
        try:
            sc = call_vision(img, concept)
            err = ""
        except Exception as ex:
            sc = {"relevance": -1, "has_text": False, "too_dark": False}
            err = str(ex)[:100]
        rec = {"slot": tag, "file": m["file"], "source": m.get("source"),
               "license": m.get("license"), "title": (m.get("title") or "")[:80],
               "creator": m.get("creator"), "license_url": m.get("license_url"),
               "landing": m.get("landing"), **sc, "err": err,
               "secs": round(time.time() - t0, 1)}
        fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fout.flush()
        n += 1
        print(f"  [{tag}] {m['file']} rel={sc['relevance']} text={sc['has_text']} dark={sc['too_dark']}", flush=True)
    fout.close()
    return n


def load_rows(tag: str) -> list:
    rows = []
    if SCORES.exists():
        for line in SCORES.open():
            try:
                r = json.loads(line)
                if r.get("slot") == tag and r.get("relevance", -1) >= 0:
                    rows.append(r)
            except Exception:
                pass
    return rows


def select_place(sid: str, n: int, slot: dict, used_hashes: list):
    tag = f"{sid}_s{n}"
    outdir = SLOT_CAND / tag
    rows = load_rows(tag)
    good = [r for r in rows if r["relevance"] >= THRESHOLD
            and not r.get("has_text") and not r.get("too_dark")]
    good.sort(key=lambda r: -r["relevance"])
    pick = None
    for r in good:
        img = outdir / r["file"]
        if not img.exists():
            continue
        h = dhash(img)
        if any(hamming(h, uh) <= HAMMING_MAX for uh in used_hashes):
            continue
        pick = (r, h)
        break
    if not pick:
        print(f"  [{tag}] NO passing candidate (scored={len(rows)} good={len(good)})")
        return None
    r, h = pick
    used_hashes.append(h)
    dst = FINAL / sid / f"slot_{n:02d}.jpg"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(outdir / r["file"], dst)
    print(f"  [{tag}] PICK {r['file']} rel={r['relevance']} {r.get('source')}/{r.get('license')} -> {dst.name}")
    return {"sid": sid, "slot": n, "file": r["file"], "rel": r["relevance"],
            "source": r.get("source"), "license": r.get("license"), "title": r.get("title"),
            "creator": r.get("creator"), "license_url": r.get("license_url"),
            "landing": r.get("landing")}


def main():
    scenes = [s for s in SB["scenes"] if s.get("slots")]
    if ONLY:
        scenes = [s for s in scenes if s["id"] in ONLY]
    SLOT_CAND.mkdir(parents=True, exist_ok=True)
    BAK.mkdir(exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    used_hashes, credits = [], []
    for sc in scenes:
        sid = sc["id"]
        fdir = FINAL / sid
        if fdir.exists():
            old = list(fdir.glob("slot_*.jpg"))
            if old:
                bdir = BAK / f"final_{sid}_slot_{ts}"
                bdir.mkdir(parents=True, exist_ok=True)
                for o in old:
                    shutil.move(str(o), str(bdir / o.name))
        img_slots = [sl for sl in sc["slots"] if sl.get("type") == "image"]
        print(f"=== {sid}: {len(img_slots)} image slots ===", flush=True)
        for n, sl in enumerate(img_slots, 1):
            tag = f"{sid}_s{n}"
            meta = fetch_slot(tag, sl)
            print(f"  [{tag}] fetched {len(meta)} candidates", flush=True)
            score_slot(tag, sl, meta)
        for n, sl in enumerate(img_slots, 1):
            cred = select_place(sid, n, sl, used_hashes)
            if cred:
                credits.append(cred)
    CREDITS.write_text(json.dumps({"selected": credits}, ensure_ascii=False, indent=2))
    print(f"\nDONE: {len(credits)} slots filled -> {CREDITS}")
    print("cross-slot dHash dedup: on")


if __name__ == "__main__":
    main()