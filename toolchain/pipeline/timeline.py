"""音频分段清单 -> 场景时间轴"""
from __future__ import annotations

import json

from .config import Project


def load_manifest(proj: Project) -> list[dict]:
    return json.loads(proj.manifest.read_text())


def segment_times(proj: Project) -> tuple[dict[str, tuple[float, float]], float]:
    """返回 {段id: (start, end)} 和总时长（不含量尾空白）"""
    segs = load_manifest(proj)
    gap = float(proj.get("segment_gap", 1.2))
    t = 0.0
    times = {}
    for s in segs:
        d = float(s["duration_s"])
        times[s["id"]] = (t, t + d)
        t += d + gap
    return times, t - gap


def scenes(proj: Project) -> list[dict]:
    """每个场景的起止时间：从首段起点到末段终点 + 该场景之后的空白（画面必须覆盖停顿）"""
    times, total = segment_times(proj)
    gap = float(proj.get("segment_gap", 1.2))
    ordered = [sc for sc in proj.scenes if sc.segments]
    out = []
    for i, sc in enumerate(ordered):
        missing = [s for s in sc.segments if s not in times]
        if missing:
            raise SystemExit(f"场景 {sc.id} 引用了不存在的段: {missing}")
        start = times[sc.segments[0]][0]
        end = times[sc.segments[-1]][1]
        if i < len(ordered) - 1:      # 最后一个场景不补尾空白
            end += gap
        out.append({"id": sc.id, "segments": sc.segments,
                    "start": round(start, 3), "end": round(end, 3),
                    "dur": round(end - start, 3)})
    return out


def check_gaps(proj: Project, tol: float = 0.5) -> list[str]:
    """检查场景是否覆盖全部音频段（漏段/重叠提示）"""
    times, total = segment_times(proj)
    covered = [s for sc in proj.scenes for s in sc.segments]
    problems = []
    dup = {s for s in covered if covered.count(s) > 1}
    if dup:
        problems.append(f"重复引用: {sorted(dup)}")
    miss = [s for s in times if s not in covered]
    if miss:
        problems.append(f"未覆盖的段: {miss}")
    return problems
