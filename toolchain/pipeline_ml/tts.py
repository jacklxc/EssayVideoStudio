"""分段配音：断点续跑 + 时长看门狗 + 复读自动拆半。

用法（CLI）: python3 -m pipeline_ml tts -p projects/<name> [--lang en] [--only S03b S13]
"""
from __future__ import annotations

import re
import shutil
import subprocess
import time
from pathlib import Path

from .comfy import ComfyTTS
from .config import Project


def dur(p: str | Path) -> float:
    return float(subprocess.run(
        f"ffprobe -v error -show_entries format=duration -of csv=p=0 '{p}'",
        shell=True, capture_output=True, text=True).stdout or 0)


def _concat_parts(parts: list[str], out_wav: str, out_mp3: str, sr: int = 24000):
    """把多个 mp3 片段拼成一个（带 0.3s 间隔），输出 mp3。"""
    wavs = []
    for i, p in enumerate(parts):
        w = out_wav.replace(".wav", f"_{i}.wav")
        subprocess.run(f"ffmpeg -y -loglevel error -i '{p}' -ar {sr} -ac 1 '{w}'",
                       shell=True, check=True)
        wavs.append(w)
    sil = out_wav.replace(".wav", "_sil.wav")
    if not Path(sil).exists():
        subprocess.run(f"ffmpeg -y -loglevel error -f lavfi -i anullsrc=r={sr}:cl=mono "
                       f"-t 0.3 -ar {sr} -ac 1 '{sil}'", shell=True, check=True)
    inputs = " ".join(f"-i '{w}'" for w in wavs)
    n = len(wavs) * 2 - 1
    # 交错拼：片-静-片-静-片
    idx = []
    for i in range(len(wavs)):
        idx.append(f"[{i}]")
        if i < len(wavs) - 1:
            idx.append(f"[{len(wavs)}]")
    fc = "".join(idx) + f"concat=n={n}:v=0:a=1"
    subprocess.run(f"ffmpeg -y -loglevel error {inputs} -i '{sil}' -filter_complex "
                   f"\"{fc}\" '{out_wav}'", shell=True, check=True)
    subprocess.run(f"ffmpeg -y -loglevel error -i '{out_wav}' -c:a libmp3lame -b:a 192k '{out_mp3}'",
                   shell=True, check=True)


def gen_with_fallback(tts: ComfyTTS, text: str, lang: str, ls, out: Path,
                      attempts: int = 5, depth: int = 0, seed_offset: int = 0,
                      speaker: str = "", instruct: str = "") -> float | None:
    """生成一段；时长离谱就换 seed/xvec 重试，仍不行就拆半递归。返回时长或 None。"""
    exp = len(text) / ls.rate
    lo, hi = exp * 0.45, exp * 2.4
    for att in range(attempts):
        seed = 3301 + seed_offset + att * 173 + depth * 7 + len(text)
        f = tts.generate(text, lang, seed, f"ml_{lang}_{out.stem}_{int(time.time()) % 100000}",
                         ls.voice_audio, ls.voice_text, expected_s=exp,
                         x_vector_only=False, language=ls.language,
                         speaker=speaker, instruct=instruct)
        if not f:
            print(f"      att{att}: no file", flush=True)
            continue
        d = dur(f)
        if lo <= d <= hi:
            shutil.copy2(f, out)
            print(f"      att{att}: ok {d:.0f}s (exp {exp:.0f}s)", flush=True)
            return d
        print(f"      att{att}: {d:.0f}s vs exp {exp:.0f}s", flush=True)
    if depth >= 2 or len(text) < 40:
        return None
    bounds = [m.end() for m in re.finditer(r"[.!?。！？]\s*", text)] or [len(text) // 2]
    cut = min(bounds, key=lambda b: abs(b - len(text) / 2))
    a, b = text[:cut].strip(), text[cut:].strip()
    if not a or not b:
        return None
    print(f"      split {len(text)}→{len(a)}+{len(b)}", flush=True)
    tmp = out.parent / "bak"
    tmp.mkdir(exist_ok=True)
    pa, pb = tmp / f"_{out.stem}a.mp3", tmp / f"_{out.stem}b.mp3"
    da = gen_with_fallback(tts, a, lang, ls, pa, attempts, depth + 1, speaker=speaker, instruct=instruct)
    db = gen_with_fallback(tts, b, lang, ls, pb, attempts, depth + 1, speaker=speaker, instruct=instruct)
    if not da or not db:
        return None
    _concat_parts([str(pa), str(pb)], str(tmp / f"_{out.stem}.wav"), str(out))
    print(f"      concat -> {dur(out):.0f}s", flush=True)
    return dur(out)


def _make_comfy_tts(tcfg, *, node_override: str = "", speaker_override: str = "", instruct_override: str = ""):
    return ComfyTTS(
        url=tcfg["url"],
        output_dir=tcfg.get("output_dir"),
        input_dir=tcfg.get("input_dir"),
        model_size=tcfg["model_size"],
        quality=tcfg["quality"],
        node=node_override or tcfg.get("node", "AILab_Qwen3TTSVoiceClone_Advanced"),
        precision=tcfg.get("precision", "bf16"),
        attention=tcfg.get("attention", "auto"),
        unload_models=tcfg.get("unload_models", True),
        do_sample=tcfg.get("do_sample", True),
        temperature=tcfg.get("temperature", 0.85),
        top_p=tcfg.get("top_p", 0.95),
        top_k=tcfg.get("top_k", 50),
        repetition_penalty=tcfg.get("repetition_penalty", 1.05),
        max_new_tokens=tcfg.get("max_new_tokens", 0),
        speaker=speaker_override or tcfg.get("speaker", "Ryan"),
        instruct=instruct_override if instruct_override != "" else tcfg.get("instruct", ""),
    )


def _make_breeze_tts(tcfg):
    from .breeze import BreezeTTS
    bcfg = tcfg.get("breeze") or {}
    return BreezeTTS(
        model_dir=bcfg.get("model_dir", "~/breeze-tts-2"),
        repo_dir=bcfg.get("repo_dir", "~/breeze-tts"),
        python=bcfg.get("python", "~/anaconda3/envs/comfyui/bin/python"),
        port=int(bcfg.get("port", 7860)),
        output_dir=tcfg.get("output_dir"),
        input_dir=tcfg.get("input_dir"),
        cfg_scale=float(bcfg.get("cfg_scale", 1.0)),
    )


def run(proj: Project, langs: list[str] | None = None, only: list[str] | None = None,
        force_split: bool = False) -> dict:
    tcfg = proj.tts
    backends: dict[str, object] = {}
    summary = {}
    for code in (langs or list(proj.langs)):
        ls = proj.lang(code)
        backend_name = getattr(ls, "tts_backend", "comfy") or "comfy"
        lang_node = getattr(ls, "tts_node", "") or tcfg.get("node", "AILab_Qwen3TTSVoiceClone_Advanced")
        cache_key = f"{backend_name}:{lang_node}"
        if cache_key not in backends:
            backends[cache_key] = (
                _make_breeze_tts(tcfg)
                if backend_name == "breeze"
                else _make_comfy_tts(
                    tcfg,
                    node_override=getattr(ls, "tts_node", ""),
                    speaker_override=getattr(ls, "speaker", ""),
                    instruct_override=getattr(ls, "instruct", ""),
                )
            )
        tts = backends[cache_key]
        if backend_name == "breeze":
            if not tts.ensure_server():
                raise SystemExit(f"Breeze TTS API 不可用: {tts.url}")
        elif not tts.alive():
            raise SystemExit(f"ComfyUI 不可用: {tts.url}")
        seg_dir = ls.segments_dir
        seg_dir.mkdir(parents=True, exist_ok=True)
        (seg_dir / "bak").mkdir(exist_ok=True)
        texts = ls.texts()
        todo = [i for i in (only or sorted(texts)) if i in texts]
        ok = skip = fail = 0
        for i, sid in enumerate(todo, 1):
            dst = seg_dir / f"{sid}.mp3"
            if dst.exists() and not only:
                skip += 1
                continue
            print(f"[{code} {i}/{len(todo)}] {sid} ({len(texts[sid])} 字)", flush=True)
            pending = seg_dir / "bak" / f"{sid}.take{time.time_ns()}.mp3"
            seed_offset = 0
            speech_report = proj.dir / "work" / "speech" / code / f"{sid}.json"
            if speech_report.is_file():
                try:
                    import json as _json
                    if not _json.loads(speech_report.read_text(encoding="utf-8")).get("passed", True):
                        seed_offset = (int(time.time()) % 100000) + 1009
                except Exception:
                    pass
            seg_instruct = (getattr(ls, "instructs", {}) or {}).get(sid) or getattr(ls, "instruct", "") or tcfg.get("instruct", "")
            seg_speaker = getattr(ls, "speaker", "") or tcfg.get("speaker", "Ryan")
            d = gen_with_fallback(tts, texts[sid], code, ls, pending,
                                  attempts=1 if force_split else 5,
                                  seed_offset=seed_offset,
                                  speaker=seg_speaker,
                                  instruct=seg_instruct)
            if d:
                if dst.exists():
                    shutil.copy2(dst, seg_dir / "bak" / f"{sid}.old{time.time_ns()}.mp3")
                pending.replace(dst)
                ok += 1
            else:
                print(f"  ✗ {sid} 失败", flush=True)
                fail += 1
        summary[code] = {"ok": ok, "skip": skip, "fail": fail}
        print(f"[{code}] ok={ok} skip={skip} fail={fail}")
    return summary
