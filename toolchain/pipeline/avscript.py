"""生成 AV 分镜表（台词 ↔ 画面 两栏），导出 Markdown / CSV

专业流程：文案定稿后先做分镜表，标注每段对应的画面类型
（实拍 stock / 档案 archive / 图表 chart / 生成 t2i）与检索词，再开始找素材。
"""
from __future__ import annotations

import csv

from . import timeline
from .config import Project


def build(proj: Project) -> list[dict]:
    """按音频段展开成行，附带该段所属场景的画面计划"""
    man = {s["id"]: s for s in timeline.load_manifest(proj)}
    times, _ = timeline.segment_times(proj)
    rows = []
    for sc in proj.scenes:
        shots = sc.shots
        n_seg = max(len(sc.segments), 1)
        per = max(len(shots) // n_seg, 1) if shots else 0
        for i, sid in enumerate(sc.segments):
            seg = man.get(sid, {})
            start, _ = times.get(sid, (0, 0))
            # 该段负责的镜头
            if shots:
                chunk = shots[i * per:(i + 1) * per] or shots[-1:]
                vis = " / ".join(f"[{s.type}] {s.query or s.prompt or s.note}" for s in chunk)
            else:
                vis = " / ".join(f"[stock] {q}" for q in sc.queries)
            rows.append({
                "timecode": f"{int(start // 60):02d}:{start % 60:05.2f}",
                "scene": sc.id,
                "segment": sid,
                "dur": f"{seg.get('duration_s', 0):.1f}",
                "narration": (seg.get("text_head") or "").strip(),
                "visual": vis,
                "note": sc.note,
            })
    return rows


def write(proj: Project) -> str:
    rows = build(proj)
    md = [f"# {proj.name} — AV 分镜表", "",
          "| 时间码 | 场景 | 段 | 时长 | 台词（开头） | 画面计划 | 备注 |",
          "|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['timecode']} | {r['scene']} | {r['segment']} | {r['dur']}s | "
                  f"{r['narration'][:60]} | {r['visual']} | {r['note'][:30]} |")
    out = proj.dir / "AV_SCRIPT.md"
    out.write_text("\n".join(md) + "\n", encoding="utf-8")

    csv_path = proj.dir / "AV_SCRIPT.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else [])
        if rows:
            w.writeheader()
            w.writerows(rows)
    print(f"分镜表 -> {out} / {csv_path}（{len(rows)} 行）")
    return str(out)
