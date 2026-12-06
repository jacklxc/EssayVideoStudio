"""装配：逐段响度归一到 target LUFS → 段间空白拼接 → manifest.json。

manifest 结构: [{file, order, id, duration_s, text_head, start_s}]
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from .config import Project


def sh(cmd: str) -> str:
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"命令失败: {cmd}\n{r.stderr[-1500:]}")
    return r.stdout.strip()


def loudness(path: Path | str) -> float | None:
    out = sh(f"ffmpeg -i '{path}' -af ebur128 -f null - 2>&1")
    vals = re.findall(r"I:\s*(-?\d+\.\d+)\s*LUFS", out)
    if vals:
        return float(vals[-1])
    # 极短片段：用 RMS 近似
    p = sh(f"ffmpeg -i '{path}' -af astats=metadata=1:reset=1 -f null - 2>&1")
    m = re.findall(r"RMS level dB:\s*(-?\d+\.\d+)", p)
    return float(m[-1]) + 5.5 if m else None


def dur(p) -> float:
    return float(sh(f"ffprobe -v error -show_entries format=duration -of csv=p=0 '{p}'"))


def order_of(proj: Project, lang: str) -> list[str]:
    """按场景顺序展开该语言的段 id"""
    ids = []
    for sc in proj.scenes:
        for sid in proj.scene_segments(sc["id"], lang):
            if sid not in ids:
                ids.append(sid)
    return ids



def silences(path: Path | str, noise_db: float = -45.0, min_sil: float = 0.35):
    """返回 (总时长, [(静音起点, 静音终点), ...])"""
    out = sh(f"ffmpeg -i '{path}' -af silencedetect=noise={noise_db}dB:d={min_sil} -f null - 2>&1")
    d = dur(path)
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", out)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", out)]
    pairs = []
    for i, st in enumerate(starts):
        st = max(0.0, st)
        en = ends[i] if i < len(ends) else d
        pairs.append((st, min(d, en)))
    return d, pairs


def tighten(src: Path | str, dst: Path | str, keep: float = 1.2, noise_db: float = -55.0,
            min_sil: float = 0.45, tail_pad: float = 0.45, guard: float = 0.18,
            fade_out: float = 0.08) -> Path:
    """只删静音区间中段，语音边界不动。

    每段长静音保留：guard(收尾衰减) + keep(自然停顿) + guard(下一句起音)，
    中间多余部分删除。语音 chunk 严格以 silencedetect 边界切分，绝不裁进语音。
    """
    d, sils = silences(src, noise_db, min_sil)
    if fade_out == 0:
        # Keep the original edges and remove only the guarded center of a long pause.
        chunks, pos = [], 0.0
        for st, en in sils:
            if en - st <= keep + 2 * guard:
                continue
            chunks.append((pos, st + guard + keep))
            pos = en - guard
        chunks.append((pos, d))
        return _write_chunks(src, dst, chunks, tail_pad, fade_out)
    if not sils:
        sh(f"ffmpeg -y -loglevel error -i '{src}' -c:a libmp3lame -b:a 192k '{dst}'")
        return Path(dst)
    chunks, pos = [], 0.0
    for st, en in sils:
        st, en = max(0.0, st), min(d, en)
        if st - pos > 0.02:                        # 完整语音段（不裁剪）
            chunks.append((pos, st))
        sil_len = en - st
        if sil_len > keep + 2 * guard:             # 长静音：保留首尾 guard + keep
            chunks.append((st, st + guard))
            chunks.append((st + guard, st + guard + keep))
            chunks.append((max(st + guard + keep, en - guard), en))
        else:                                      # 短静音：原样保留
            chunks.append((st, en))
        pos = en
    if d - pos > 0.02:
        chunks.append((pos, d))
    chunks = [(a, b) for a, b in chunks if b - a > 0.01]
    if not chunks:
        sh(f"ffmpeg -y -loglevel error -i '{src}' -c:a libmp3lame -b:a 192k '{dst}'")
        return Path(dst)
    return _write_chunks(src, dst, chunks, tail_pad, fade_out)


def _write_chunks(src: Path | str, dst: Path | str, chunks: list[tuple[float, float]],
                  tail_pad: float, fade_out: float) -> Path:
    total = sum(b - a for a, b in chunks)
    parts = [f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[c{i}]"
             for i, (a, b) in enumerate(chunks)]
    fade = (f",afade=t=out:st={max(0.0, total - fade_out):.3f}:d={fade_out}"
            if fade_out > 0 and total > 0.2 else "")
    fc = ";".join(parts) + ";" + "".join(f"[c{i}]" for i in range(len(chunks))) + \
         f"concat=n={len(chunks)}:v=0:a=1{fade},apad=pad_dur={tail_pad}[out]"
    sh(f'ffmpeg -y -loglevel error -i "{src}" -filter_complex "{fc}" -map "[out]" '
       f'-c:a libmp3lame -b:a 192k "{dst}"')
    return Path(dst)


def run(proj: Project, lang: str, target_lufs: float = -16.0) -> dict:
    ls = proj.lang(lang)
    seg_dir = ls.segments_dir
    order = order_of(proj, lang)
    texts = ls.texts()
    norm_dir = seg_dir / "norm"
    norm_dir.mkdir(exist_ok=True)
    ds = {**(proj.cfg.get("desilence") or {}),
          **(proj.cfg.get("languages", {}).get(lang, {}).get("desilence") or {})}

    parts, manifest = [], []
    t = 0.0
    for sid in order:
        src = seg_dir / f"{sid}.mp3"
        if not src.exists():
            raise SystemExit(f"[{lang}] 缺段 {sid}")
        out = norm_dir / f"{sid}.mp3"
        # 去长停顿（精确版）：先 silencedetect 找出静音区间，再按区间 atrim 重建，
        # 语音部分一个采样都不动 —— 避免 silenceremove 把轻声尾音当静音剪掉
        src2 = src
        if ds.get("enabled", True):
            tmp = norm_dir / f"_{sid}_ds.mp3"
            tighten(src, tmp,
                    keep=float(ds.get("keep", 1.2)),
                    noise_db=float(ds.get("threshold_db", -55)),
                    min_sil=float(ds.get("min_silence", 0.45)),
                    tail_pad=float(ds.get("tail_pad", 0.45)),
                    guard=float(ds.get("guard", 0.18)),
                    fade_out=float(ds.get("fade_out", 0.08)))
            src2 = tmp
        lufs = loudness(src2)
        gain = 0.0 if lufs is None else target_lufs - lufs
        sh(f"ffmpeg -y -loglevel error -i '{src2}' -af volume={gain:.2f}dB "
           f"-c:a libmp3lame -b:a 192k '{out}'")
        d = dur(out)
        manifest.append({"file": f"{sid}.mp3", "order": len(manifest) + 1, "id": sid,
                         "duration_s": round(d, 6), "start_s": round(t, 3),
                         "text_head": (texts.get(sid, "")[:60])})
        parts.append(str(out.resolve()))
        t += d

    # 段间空白（同编码，避免 concat 丢静音）
    gap = proj.gap
    gap_mp3 = seg_dir / "_gap.mp3"
    sr = sh(f"ffprobe -v error -show_entries stream=sample_rate -of csv=p=0 '{parts[0]}'").splitlines()[0]
    sh(f"ffmpeg -y -loglevel error -f lavfi -i anullsrc=r={sr}:cl=mono -t {gap} "
       f"-c:a libmp3lame -b:a 192k '{gap_mp3}'")

    lst = seg_dir / "concat_list.txt"
    lines = []
    for i, p in enumerate(parts):
        lines.append(f"file '{Path(p).resolve()}'")
        if i < len(parts) - 1:
            lines.append(f"file '{gap_mp3.resolve()}'")
    lst.write_text("\n".join(lines) + "\n")
    final = seg_dir / f"{proj.name}_{lang}_final.mp3"
    sh(f"ffmpeg -y -loglevel error -f concat -safe 0 -i '{lst}' -c copy '{final}'")

    man = seg_dir / "manifest.json"
    man.write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    total = dur(final)
    print(f"[assemble {lang}] {len(manifest)} 段, 总长 {total:.1f}s -> {final}")
    return {"audio": str(final), "manifest": str(man), "total_s": round(total, 3),
            "segments": len(manifest)}
