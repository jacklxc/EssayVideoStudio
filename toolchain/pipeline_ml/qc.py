"""质量闸门：时长合理性 + ASR 转写比对。"""
from __future__ import annotations

import difflib
import json
import re
import unicodedata
from pathlib import Path

from .config import Project
from .tts import dur


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"[^\w]", "", s, flags=re.UNICODE).lower()


def duration_gate(proj: Project, lang: str) -> dict:
    ls = proj.lang(lang)
    texts = ls.texts()
    have = {p.stem for p in ls.segments_dir.glob("*.mp3")}
    bad, ok = [], 0
    for sid, text in texts.items():
        p = ls.segments_dir / f"{sid}.mp3"
        if sid not in have:
            bad.append({"id": sid, "why": "MISSING"})
            continue
        d = dur(p)
        exp = len(text) / ls.rate
        if d > exp * 2.4 or d < exp * 0.45:
            bad.append({"id": sid, "why": f"{d:.0f}s vs exp {exp:.0f}s"})
        else:
            ok += 1
    return {"lang": lang, "ok": ok, "bad": bad}


def asr_gate(proj: Project, lang: str, threshold: float = 0.85, ids: list[str] | None = None) -> dict:
    from faster_whisper import WhisperModel  # 可选依赖
    ls = proj.lang(lang)
    m = WhisperModel("large-v3", device="cpu", compute_type="int8")
    texts = ls.texts()
    rows = []
    for sid in (ids or sorted(texts)):
        p = ls.segments_dir / f"{sid}.mp3"
        if not p.exists() or sid not in texts:
            continue
        segs, _ = m.transcribe(str(p), language=ls.asr_lang, beam_size=1, vad_filter=False,
                               initial_prompt=ls.asr_prompt or None)
        asr = "".join(s.text for s in segs)
        r = difflib.SequenceMatcher(None, _norm(texts[sid]), _norm(asr)).ratio()
        rows.append({"id": sid, "ratio": round(r, 3), "pass": r >= threshold,
                     "asr_head": asr[:80]})
        print(f"  {sid:8} {r:.2f} {'OK' if r >= threshold else 'CHECK'}", flush=True)
    return {"lang": lang, "rows": rows, "fails": [r["id"] for r in rows if not r["pass"]]}


def run(proj: Project, langs: list[str], asr: bool = False, ids: list[str] | None = None) -> dict:
    out = {}
    for code in langs:
        d = duration_gate(proj, code)
        out[code] = {"duration": d}
        print(f"[{code}] 时长闸门: {d['ok']} 通过, 异常 {[b['id'] for b in d['bad']]}")
        if asr:
            a = asr_gate(proj, code, ids=ids)
            out[code]["asr"] = a
            print(f"[{code}] ASR 闸门: 失败 {a['fails']}")
    return out
