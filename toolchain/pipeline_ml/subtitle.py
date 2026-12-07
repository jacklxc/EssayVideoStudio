"""由对齐结果生成 SRT，逐句字幕使用单行显示。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .config import Project


def ts(sec: float) -> str:
    whole, ms = divmod(round(max(sec, 0) * 1000), 1000)
    hours_and_minutes, s = divmod(whole, 60)
    h, m = divmod(hours_and_minutes, 60)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def wrap(text: str, width: int = 42) -> str:
    if len(text) <= width:
        return text
    mid = len(text) // 2
    cand = [m.start() for m in re.finditer(r"[。！？，、,.!?;；:：\s]", text)]
    if cand:
        cut = min(cand, key=lambda i: abs(i - mid)) + 1
    else:
        cut = mid
    return text[:cut].strip() + "\n" + text[cut:].strip()


def build(proj: Project, langs: list[str] | None = None, width: int = 42,
          timeline_path: Path | None = None, out_dir: Path | None = None) -> dict:
    out = {}
    for code in (langs or list(proj.langs)):
        per = proj.dir / f"timeline_{code}.json"
        if timeline_path is not None:
            shared = json.loads(timeline_path.read_text(encoding="utf-8"))
            if code not in shared.get("languages", {}):
                continue
            cues = shared["languages"][code]["cues"]
            use_per = False
        elif per.exists():
            cues = json.loads(per.read_text(encoding="utf-8"))["cues"]
            use_per = True
        else:
            shared = json.loads((proj.dir / "timeline.json").read_text(encoding="utf-8"))
            if code not in shared.get("languages", {}):
                continue
            cues = shared["languages"][code]["cues"]
            use_per = False
        ls = proj.lang(code)
        texts = ls.texts()
        cue_path = proj.cfg.get("languages", {}).get(code, {}).get("sentence_cues")
        lang_speed = float(proj.cfg.get("languages", {}).get(code, {}).get("speed", 1.0))
        if cue_path:
            by_segment = json.loads(proj.p(cue_path).read_text(encoding="utf-8"))
            cues = [
                {
                    "start": segment["start"] + sentence["start"] / lang_speed,
                    "end": min(segment["end"], segment["start"] + sentence["end"] / lang_speed),
                    "id": segment["id"],
                    "text": sentence["text"],
                }
                for segment in cues
                for sentence in by_segment[segment["id"]]
            ]
        lines = []
        for i, c in enumerate(cues, 1):
            txt = c.get("text", texts.get(c["id"], c["id"]))
            caption = " ".join(txt.splitlines()) if cue_path else wrap(txt, width)
            lines += [str(i), f"{ts(c['start'])} --> {ts(c['end'])}", caption, ""]
        target_dir = out_dir or ls.segments_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        p = target_dir / f"{proj.name}_{code}.srt"
        p.write_text("\n".join(lines), encoding="utf-8")
        out[code] = str(p)
        print(f"[subs {code}] {len(cues)} 条 -> {p}")
    return out
