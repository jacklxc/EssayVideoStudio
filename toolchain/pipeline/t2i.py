"""本地文生图（ComfyUI + Qwen-Image-2.1）

用途：图库检索不到的"概念镜头"用本地生成。按项目配置里的 prompt 驱动。

用法:
  python3 -m pipeline t2i -p projects/<name> --only s04 s05   # 生成指定场景
  python3 -m pipeline t2i -p projects/<name> --draft          # 1024x576/12步 快速看构图
  python3 -m pipeline t2i -p projects/<name> --prompt "测试提示词" --out test.jpg

约定：每个镜头一张图，落在 images/final/<scene>/NN.jpg（自动裁 16:9 到目标尺寸）
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from .config import Project

API = "http://127.0.0.1:8188"
OUT_PREFIX = "pipeline_t2i"
COMFY_OUT = Path.home() / "ComfyUI" / "output"

# Qwen-Image-2.1 的固定模型组件
MODELS = {
    "unet": "qwen_image_2.1_int8_convrot.safetensors",
    "clip": "qwen3vl_8b_int8_convrot.safetensors",
    "vae": "qwen_image_2.1_vae_bf16.safetensors",
}


def _workflow(prompt: str, negative: str, w: int, h: int, steps: int, cfg: float, seed: int) -> dict:
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": MODELS["unet"], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": MODELS["clip"], "type": "qwen_image"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": MODELS["vae"]}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "5": {"class_type": "TextEncodeQwenImage21",
              "inputs": {"clip": ["2", 0], "prompt": prompt, "negative_prompt": negative, "resolution": 0}},
        "6": {"class_type": "KSampler",
              "inputs": {"model": ["1", 0], "positive": ["5", 0], "negative": ["5", 1], "latent_image": ["4", 0],
                         "seed": seed, "steps": steps, "cfg": cfg, "sampler_name": "euler",
                         "scheduler": "simple", "denoise": 1.0}},
        "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["3", 0]}},
        "8": {"class_type": "SaveImage", "inputs": {"filename_prefix": OUT_PREFIX, "images": ["7", 0]}},
    }


def submit(prompt, negative, w, h, steps, cfg, seed) -> str:
    body = json.dumps({"prompt": _workflow(prompt, negative, w, h, steps, cfg, seed),
                       "client_id": str(uuid.uuid4())}).encode()
    req = urllib.request.Request(API + "/prompt", data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode()[:600]}")
    if "prompt_id" not in res:
        raise RuntimeError(f"submit rejected: {res}")
    return res["prompt_id"]


def wait(prompt_id: str, timeout: int = 1800) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        hist = json.load(urllib.request.urlopen(API + f"/history/{prompt_id}", timeout=30))
        if prompt_id in hist:
            e = hist[prompt_id]
            if e.get("status", {}).get("completed") or "outputs" in e:
                return e
        time.sleep(3)
    raise TimeoutError(f"{timeout}s 超时: {prompt_id}")


def _collect(entry: dict) -> Path | None:
    for node in (entry.get("outputs") or {}).values():
        for im in node.get("images", []):
            p = COMFY_OUT / im.get("subfolder", "") / im["filename"]
            if p.exists():
                return p
    return None


def _to_16x9(src: Path, dst: Path, w: int, h: int):
    """裁成目标 16:9（居中），保证成片尺寸一致"""
    import subprocess
    dst.parent.mkdir(parents=True, exist_ok=True)
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
          f"crop={w}:{h}:(iw-{w})/2:(ih-{h})/2")
    if dst.suffix.lower() in (".jpg", ".jpeg"):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", vf,
                        "-q:v", "2", str(dst)], check=True)
    else:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", vf,
                        str(dst)], check=True)


def check_gpu_free_vram_mib() -> int | None:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            text=True,
            timeout=5,
        )
        return int(out.strip().splitlines()[0].strip())
    except Exception:
        return None


def _free_comfy_vram(comfy_url: str, min_free_mib: int = 10000, wait_s: float = 12.0) -> None:
    try:
        req = urllib.request.Request(
            comfy_url.rstrip("/") + "/free",
            data=json.dumps({"unload_models": True, "free_memory": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            r.read()
        deadline = time.time() + wait_s
        while time.time() < deadline:
            time.sleep(1.0)
            free_mib = check_gpu_free_vram_mib()
            if free_mib is None or free_mib >= min_free_mib:
                break
    except Exception:
        pass


def generate(proj: Project, prompt: str, out: Path, *, steps: int = 25, w: int | None = None,
             h: int | None = None, seed: int | None = None, negative: str = "", draft: bool = False,
             min_free_vram_mib: int = 10000):
    free_mib = check_gpu_free_vram_mib()
    if free_mib is not None and free_mib < min_free_vram_mib:
        _free_comfy_vram(
            str(proj.get("t2i", {}).get("comfy_url", "http://127.0.0.1:8188")),
            min_free_mib=min_free_vram_mib,
        )
        free_mib = check_gpu_free_vram_mib()
    if free_mib is not None and free_mib < min_free_vram_mib:
        raise RuntimeError(
            f"空闲显存不足 ({free_mib} MiB < {min_free_vram_mib} MiB)，请先停止本地 LLM 服务（如 ~/start-qwen4.sh stop）再跑 Qwen-Image-2.1"
        )
    v = proj.get("video", {})
    tw = int(proj.get("images", {}).get("target_width", 2560))
    th = int(proj.get("images", {}).get("target_height", 1440))
    if draft:
        w, h, steps = 1024, 576, min(steps, 12)
    w = w or tw
    h = h or th
    # 生成分辨率用 2K 等效，再缩裁到目标
    gw, gh = (w, h) if w * h > 1024 * 576 else (1536, 864)
    seed = seed if seed is not None else int(time.time() * 1000) % (2 ** 31)
    cfg = float(proj.get("t2i", {}).get("cfg", 1.0))
    print(f"  t2i {gw}x{gh} {steps}步 seed={seed}")
    pid = submit(prompt, negative, gw, gh, steps, cfg, seed)
    entry = wait(pid)
    src = _collect(entry)
    if not src:
        raise RuntimeError("ComfyUI 没有输出图片（看 ComfyUI 日志）")
    _to_16x9(src, out, tw, th)
    print(f"  -> {out}")
    return out


def _style_suffix(proj: Project) -> str:
    return str(proj.get("t2i", {}).get("style_suffix", "") or "")


def _default_negative(proj: Project) -> str:
    return str(proj.get("t2i", {}).get("negative", "") or
               "nude, naked, bare skin, bare shoulders, exposed body, swimwear, "
               "text, watermark, logo, signature, deformed hands, extra fingers, "
               "low quality, blurry, cartoon, anime, clown colors")


def run(proj: Project, only: list[str] | None = None, draft: bool = False,
        steps: int | None = None, prompt: str | None = None, out: str | None = None,
        force: bool = False):
    steps = steps or int(proj.get("t2i", {}).get("steps", 25))
    suffix = _style_suffix(proj)

    if prompt:  # 单张测试
        dst = Path(out or (proj.dir / "t2i_test.jpg")).expanduser()
        generate(proj, f"{prompt}\n{suffix}" if suffix else prompt, dst, steps=steps,
                 draft=draft, negative=_default_negative(proj))
        return

    jobs = []
    for sc in proj.scenes:
        if only and sc.id not in only:
            continue
        prompts = [sh.prompt or sh.query for sh in sc.shots if (sh.prompt or sh.query)] or ([sc.prompt] if sc.prompt else [])
        if not prompts:
            print(f"  {sc.id}: 没有 prompt，跳过")
            continue
        for i, p in enumerate(prompts, 1):
            jobs.append((sc.id, i, p))

    print(f"共 {len(jobs)} 个生成任务")
    generated: list[tuple[str, Path, str]] = []
    for sc_id, idx, p in jobs:
        dst = proj.final_dir / sc_id / f"{idx:02d}.jpg"
        if dst.exists() and not force:
            print(f"[{sc_id}/{idx}] 已存在，跳过（--force 重生成）")
            continue
        if dst.exists() and force:
            bak_dir = dst.parent / "bak"
            bak_dir.mkdir(exist_ok=True)
            shutil.move(str(dst), str(bak_dir / f"{dst.stem}_{int(time.time())}{dst.suffix}"))
        print(f"[{sc_id}/{idx}] {p[:70]}...")
        full_prompt = f"{p}\n{suffix}" if suffix else p
        generate(proj, full_prompt, dst, steps=steps, draft=draft, negative=_default_negative(proj))
        generated.append((sc_id, dst, p))
    return generated
