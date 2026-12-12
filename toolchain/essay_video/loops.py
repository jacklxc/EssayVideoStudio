"""Loop asset management: procedural dark ambient loops + episode loop assembly."""

from . import project as proj_mod, schema
import json, os, re, shutil, subprocess, time, urllib.error, urllib.request, uuid
from pathlib import Path

SAFE_LOOP_NEGATIVE = "human face, close-up person, hands, fingers, crowd, text, watermark, logo, signature, deformed, flickering, strobe, nude, naked"

FORBIDDEN_SUBJECTS = ("face", "portrait", "hands", "fingers", "crowd", "people", "text", "watermark", "logo", "nude", "naked")

MINIMAX_H3_MODELS = {
    "clip_gguf": "qwen3vl-32B-MiniMax-H3-Q4_K_M.gguf",
    "unet": "minimax_h3_fl2va_int8_convrot_dmitrydb.safetensors",
    "turbo_lora": "minimax_h3_turbo_v4_step600_ema.safetensors",
    "video_vae": "minimax_h3_video_vae_fp16.safetensors",
    "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
}

HYPERFLOW_MODELS = {
    "unet": "minimax_h3_fl2va_hyperflow_flash_14b-int8_convrot.safetensors",
    "clip": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
    "video_vae": "minimax_h3_video_vae_fp16.safetensors",
    "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
}


def loops_dir() -> Path:
    return proj_mod.ROOT / "assets" / "loops"


def validate_loop_prompt(prompt: str) -> None:
    scrubbed = re.sub(r"\b(?:no|without|zero)\s+[a-z0-9_-]+\b", "", prompt, flags=re.IGNORECASE)
    for word in FORBIDDEN_SUBJECTS:
        if re.search(rf"\b{re.escape(word)}\b", scrubbed, re.IGNORECASE):
            raise ValueError(
                f"Loop prompt contains forbidden subject '{word}'. "
                f"Loops must never depict {FORBIDDEN_SUBJECTS}."
            )


def list_loops(tag: str | None = None) -> list[dict]:
    root = loops_dir()
    out: list[dict] = []
    if not root.is_dir():
        return out
    for entry in sorted(root.iterdir()):
        meta_path = entry / "loop.json"
        if not entry.is_dir() or not meta_path.is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        tags = meta.get("tags") or []
        if tag and tag not in tags:
            continue
        video = entry / "loop.mp4"
        out.append(
            {
                "id": entry.name,
                "file": str(video) if video.exists() else "",
                "tags": tags,
                "generator": meta.get("generator", ""),
                "prompt": meta.get("prompt", ""),
            }
        )
    return out


def resolve_loop(spec: str = "", *, tag: str = "") -> Path | None:
    if spec:
        p = Path(spec)
        if not p.is_absolute():
            p = proj_mod.ROOT / spec
        if p.is_file():
            return p
        candidate = loops_dir() / spec / "loop.mp4"
        if candidate.is_file():
            return candidate
    if tag:
        for loop in list_loops(tag=tag):
            if loop["file"]:
                return Path(loop["file"])
    return None


def generate_procedural_loop(
    out_path: Path,
    *,
    duration_s: float = 5.0,
    width: int = 1280,
    height: int = 720,
    fps: int = 30,
    style: str = "thinking",
    seed: int = 42,
) -> Path:
    """Zero-GPU deterministic FFmpeg dark ambient loop for white text overlay."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pending = out_path.with_suffix(".pending.mp4")

    filt = (
        f"color=c=#0B0E14:s={width}x{height}:r={fps}:d={duration_s},"
        "noise=alls=5:allf=t+u,"
        "gblur=sigma=2.0,"
        "drawgrid=w=64:h=64:t=1:c=#1E293B@0.18,"
        "vignette=angle=PI/4,"
        f"trim=duration={duration_s}"
    )
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", filt,
        "-c:v", "libx264", "-preset", "medium", "-crf", "23",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-t", f"{duration_s}",
        str(pending),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=300)
    except subprocess.CalledProcessError as exc:
        if pending.exists():
            pending.unlink()
        raise RuntimeError(f"FFmpeg procedural loop generation failed: {exc.stderr.decode(errors='replace')[:500]}")
    except subprocess.TimeoutExpired:
        if pending.exists():
            pending.unlink()
        raise RuntimeError("FFmpeg procedural loop generation timed out")
    pending.rename(out_path)
    return out_path


def register_loop(
    loop_id: str,
    mp4_path: Path,
    *,
    tags: list[str],
    prompt: str = "",
    generator: str = "procedural",
) -> Path:
    mp4_path = Path(mp4_path)
    dest_dir = loops_dir() / loop_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / "loop.mp4"
    shutil.copy2(mp4_path, dest)
    proj_mod.write_json(
        dest_dir / "loop.json",
        {
            "id": loop_id,
            "tags": list(tags),
            "prompt": prompt,
            "generator": generator,
            "file": dest.name,
        },
    )
    return dest


def check_gpu_free_vram_mib() -> int | None:
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            check=True,
            capture_output=True,
            timeout=5,
        )
        return int(proc.stdout.decode().strip().splitlines()[0].strip())
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def build_minimax_h3_workflow(
    prompt: str,
    *,
    width: int = 768,
    height: int = 448,
    length: int = 97,
    steps: int = 6,
    seed: int = 42,
    first_frame_name: str = "",
    prefix: str = "essay_loop_h3",
) -> dict:
    """Build speed-optimized MiniMax H3 Turbo API workflow (GGUF TE + DmitryDB INT8 + Turbo LoRA)."""
    if width % 32 != 0 or height % 32 != 0:
        raise ValueError(f"MiniMax H3 dimensions must be multiples of 32, got {width}x{height}")
    h3_inputs: dict = {
        "clip": ["5", 0],
        "vae": ["11", 0],
        "prompt": prompt,
        "width": int(width),
        "height": int(height),
        "length": int(length),
    }
    wf: dict = {
        "5": {"class_type": "CLIPLoaderGGUF", "inputs": {
            "clip_name": MINIMAX_H3_MODELS["clip_gguf"], "type": "minimax", "device": "default"}},
        "6": {"class_type": "UNETLoader", "inputs": {
            "unet_name": MINIMAX_H3_MODELS["unet"], "weight_dtype": "default"}},
        "70": {"class_type": "MiniMaxH3TurboLoRA", "inputs": {
            "model": ["6", 0], "lora_name": MINIMAX_H3_MODELS["turbo_lora"],
            "strength": 1.0, "low_vram": False}},
        "11": {"class_type": "VAELoader", "inputs": {"vae_name": MINIMAX_H3_MODELS["video_vae"]}},
        "24": {"class_type": "VAELoader", "inputs": {"vae_name": MINIMAX_H3_MODELS["audio_vae"]}},
        "15": {"class_type": "RandomNoise", "inputs": {"noise_seed": int(seed)}},
        "71": {"class_type": "MiniMaxH3TurboSampler", "inputs": {}},
        "9": {"class_type": "BasicScheduler", "inputs": {
            "scheduler": "simple", "steps": int(steps), "denoise": 1.0, "model": ["70", 0]}},
        "16": {"class_type": "BasicGuider", "inputs": {
            "model": ["70", 0], "conditioning": ["104", 0]}},
        "14": {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["15", 0], "guider": ["16", 0], "sampler": ["71", 0],
            "sigmas": ["9", 0], "latent_image": ["104", 1]}},
        "10": {"class_type": "VAEDecode", "inputs": {"samples": ["14", 0], "vae": ["11", 0]}},
        "23": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["14", 0], "vae": ["24", 0]}},
        "91": {"class_type": "CreateVideo", "inputs": {"fps": 24, "audio": ["23", 0], "images": ["10", 0]}},
        "99": {"class_type": "SaveVideo", "inputs": {
            "filename_prefix": prefix, "format": "mp4", "codec": "h264", "video": ["91", 0]}},
    }
    if first_frame_name:
        wf["50"] = {"class_type": "LoadImage", "inputs": {"image": first_frame_name}}
        h3_inputs["first_frame"] = ["50", 0]
    wf["104"] = {"class_type": "MiniMaxH3ImageToVideo", "inputs": h3_inputs}
    return wf


def build_hyperflow_workflow(
    prompt: str,
    *,
    width: int = 768,
    height: int = 448,
    length: int = 97,
    steps: int = 6,
    seed: int = 42,
    first_frame_name: str = "",
    prefix: str = "essay_loop_hf",
) -> dict:
    """HyperFlow H3 Flash INT8 API workflow (14B, few-step, no CFG).

    Mirrors ComfyUI-HyperFlow-Flash's hyperflow_t2v_int8 template.
    """
    if width % 32 != 0 or height % 32 != 0:
        raise ValueError(f"HyperFlow dimensions must be multiples of 32, got {width}x{height}")
    h3_inputs: dict = {
        "clip": ["2", 0],
        "vae": ["3", 0],
        "prompt": prompt,
        "width": int(width),
        "height": int(height),
        "length": int(length),
    }
    wf: dict = {
        "1": {"class_type": "HyperFlowLoader", "inputs": {
            "unet_name": HYPERFLOW_MODELS["unet"]}},
        "2": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": HYPERFLOW_MODELS["clip"], "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": HYPERFLOW_MODELS["video_vae"]}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": HYPERFLOW_MODELS["audio_vae"]}},
        "6": {"class_type": "HyperFlowSigmas", "inputs": {
            "model": ["1", 0], "steps": int(steps)}},
        "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "8": {"class_type": "RandomNoise", "inputs": {"noise_seed": int(seed)}},
        "9": {"class_type": "BasicGuider", "inputs": {
            "model": ["1", 0], "conditioning": ["5", 0]}},
        "10": {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["8", 0], "guider": ["9", 0], "sampler": ["7", 0],
            "sigmas": ["6", 0], "latent_image": ["5", 1]}},
        "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["3", 0]}},
        "12": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["10", 0], "vae": ["4", 0]}},
        "13": {"class_type": "CreateVideo", "inputs": {"fps": 24, "audio": ["12", 0], "images": ["11", 0]}},
        "14": {"class_type": "SaveVideo", "inputs": {
            "filename_prefix": prefix, "format": "mp4", "codec": "h264", "video": ["13", 0]}},
    }
    if first_frame_name:
        wf["50"] = {"class_type": "LoadImage", "inputs": {"image": first_frame_name}}
        h3_inputs["first_frame"] = ["50", 0]
    wf["5"] = {"class_type": "MiniMaxH3ImageToVideo", "inputs": h3_inputs}
    return wf


def _free_comfy_vram(comfy_url: str, min_free_mib: int = 19000, wait_s: float = 12.0) -> None:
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


def generate_minimax_loop(
    out_path: Path,
    prompt: str,
    *,
    image_path: Path | None = None,
    comfy_url: str = "http://127.0.0.1:8188",
    steps: int = 6,
    width: int = 768,
    height: int = 448,
    length: int = 97,
    seed: int | None = None,
    input_dir: str | None = None,
    output_dir: str | None = None,
    min_free_vram_mib: int = 19000,
    target_width: int = 1280,
    target_height: int = 720,
    timeout_s: int = 900,
    engine: str = "minimax",
) -> Path:
    """Generate a muted 720p ambient video loop via local ComfyUI (T2V or I2V).

    engine="minimax"  -> MiniMax H3 Turbo (GGUF TE + DmitryDB INT8 + Turbo LoRA)
    engine="hyperflow" -> HyperFlow H3 Flash INT8 (14B, HyperFlowSigmas 6-step)
    """
    validate_loop_prompt(prompt)
    free_mib = check_gpu_free_vram_mib()
    if free_mib is not None and free_mib < min_free_vram_mib:
        _free_comfy_vram(comfy_url, min_free_mib=min_free_vram_mib)
        free_mib = check_gpu_free_vram_mib()
    if free_mib is not None and free_mib < min_free_vram_mib:
        raise RuntimeError(
            f"Insufficient free GPU VRAM for MiniMax H3 ({free_mib} MiB < {min_free_vram_mib} MiB). "
            "Stop local LLM server (e.g. ~/start-qwen4.sh stop) before running ComfyUI video generation."
        )

    api = comfy_url.rstrip("/")
    q_data = json.loads(urllib.request.urlopen(api + "/queue", timeout=10).read())
    if q_data.get("queue_running") or q_data.get("queue_pending"):
        raise RuntimeError("ComfyUI queue is currently busy; wait for active jobs to finish.")

    comfy_in = Path(os.path.expanduser(input_dir or os.environ.get("COMFYUI_INPUT", "~/ComfyUI/input")))
    comfy_out = Path(os.path.expanduser(output_dir or os.environ.get("COMFYUI_OUTPUT", "~/ComfyUI/output")))

    first_frame_name = ""
    if image_path is not None:
        img = Path(image_path)
        if not img.is_file():
            raise FileNotFoundError(f"I2V first frame missing: {img}")
        comfy_in.mkdir(parents=True, exist_ok=True)
        ref_name = f"h3_ref_{img.stem}_{img.stat().st_size}{img.suffix}"
        shutil.copy2(img, comfy_in / ref_name)
        first_frame_name = ref_name

    seed_val = int(seed if seed is not None else int(time.time() * 1000) % (2 ** 31))
    prefix = f"essay_h3_{out_path.stem}"
    builder = build_hyperflow_workflow if engine == "hyperflow" else build_minimax_h3_workflow
    wf = builder(
        prompt, width=width, height=height, length=length, steps=steps,
        seed=seed_val, first_frame_name=first_frame_name, prefix=prefix,
    )
    body = json.dumps({"prompt": wf, "client_id": str(uuid.uuid4())}).encode()
    req = urllib.request.Request(api + "/prompt", data=body, headers={"Content-Type": "application/json"})
    pid = json.loads(urllib.request.urlopen(req, timeout=30).read())["prompt_id"]
    print(f"[{engine}-h3] submitted {pid} ({'I2V' if first_frame_name else 'T2V'} {width}x{height} {length}f {steps}steps)", flush=True)

    deadline = time.time() + timeout_s
    entry = None
    while time.time() < deadline:
        time.sleep(5)
        hist = json.loads(urllib.request.urlopen(f"{api}/history/{pid}", timeout=15).read())
        if pid in hist:
            st = hist[pid].get("status", {})
            if st.get("completed") or "outputs" in hist[pid]:
                if st.get("status_str") == "error":
                    raise RuntimeError(f"MiniMax H3 execution error: {st.get('messages')}")
                entry = hist[pid]
                break
    if entry is None:
        raise TimeoutError(f"MiniMax H3 timed out after {timeout_s}s ({pid})")

    src_video = None
    for node in (entry.get("outputs") or {}).values():
        for key in ("videos", "gifs", "images"):
            for item in node.get(key, []):
                fn = item.get("filename", "")
                if fn.lower().endswith((".mp4", ".webm", ".mov")):
                    cand = comfy_out / item.get("subfolder", "") / fn
                    if cand.is_file():
                        src_video = cand
                        break
            if src_video:
                break
        if src_video:
            break
    if src_video is None:
        raise RuntimeError(f"MiniMax H3 produced no MP4 output in {comfy_out} ({pid})")

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pending = out_path.with_suffix(".pending.mp4")
    vf = f"scale={target_width}:{target_height}:force_original_aspect_ratio=increase:flags=lanczos,crop={target_width}:{target_height}"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src_video),
         "-an", "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(pending)],
        check=True,
    )
    pending.replace(out_path)
    return out_path


def generate_episode_loops(
    root: Path,
    *,
    comfy_url: str = "http://127.0.0.1:8188",
    procedural_fallback: bool = True,
    min_free_vram_mib: int = 19000,
    max_new_loops: int = schema.DEFAULT_MAX_NEW_LOOPS,
    register_reusable: bool = True,
    use_keyframe_ref: bool = False,
    engine: str = "",
) -> dict:
    root = Path(root)
    if not engine:
        try:
            import yaml as _yaml
            _cfg = _yaml.safe_load((root / "project.yaml").read_text(encoding="utf-8")) or {}
            engine = str((_cfg.get("video") or {}).get("h3_engine", "minimax"))
        except Exception:
            engine = "minimax"
    storyboard_path = root / "plan" / "storyboard.json"
    raw = json.loads(storyboard_path.read_text(encoding="utf-8"))
    storyboard = schema.validate_storyboard(
        raw, max_new_loops=max_new_loops, strict_overflow=False
    )

    visuals_loops_dir = root / "visuals" / "loops"
    visuals_loops_dir.mkdir(parents=True, exist_ok=True)

    reused: list[str] = []
    generated: list[str] = []
    cached: list[str] = []

    scenes = getattr(storyboard, "scenes", None) or raw.get("scenes", [])
    for sc in scenes:
        sc_id = getattr(sc, "id", None) or sc.get("id")
        if sc_id is None:
            continue
        bg_mode = getattr(sc, "bg_mode", None) or (
            sc.get("bg_mode") if isinstance(sc, dict) else None
        )
        if bg_mode != "video_loop":
            continue

        dst = visuals_loops_dir / f"{sc_id}.mp4"
        if dst.exists():
            cached.append(sc_id)
            continue

        generate_loop = bool(getattr(sc, "generate_loop", None) if not isinstance(sc, dict) else sc.get("generate_loop", False))
        loop_asset = getattr(sc, "loop_asset", "") or (sc.get("loop_asset", "") if isinstance(sc, dict) else "")
        loop_tag = getattr(sc, "loop_tag", "") or (sc.get("loop_tag", "") if isinstance(sc, dict) else "")
        loop_prompt = getattr(sc, "loop_prompt", "") or (sc.get("loop_prompt", "") if isinstance(sc, dict) else "")

        if not generate_loop:
            src = resolve_loop(loop_asset or "", tag=loop_tag)
            if src is not None and src.exists():
                shutil.copy2(src, dst)
                reused.append(sc_id)
                continue
            if procedural_fallback:
                generate_procedural_loop(dst, style=loop_tag or "thinking")
                generated.append(sc_id)
                continue
            raise RuntimeError(
                f"Scene '{sc_id}': no loop asset resolved and procedural fallback disabled"
            )

        # generate_loop == True
        if loop_prompt:
            validate_loop_prompt(loop_prompt)
        if procedural_fallback:
            generate_procedural_loop(dst, style=loop_tag or "thinking")
            generated.append(sc_id)
            continue

        # MiniMax H3 ComfyUI path. Default is pure T2V from loop_prompt only; the low-quality
        # retrieved stills in visuals/final/<scene>/ are NOT used as I2V references unless
        # use_keyframe_ref is explicitly enabled (they biased s01 toward barbed wire / sky / figures).
        first_frame = None
        if use_keyframe_ref:
            final_imgs = sorted((root / "visuals" / "final" / sc_id).glob("*.jpg")) if (root / "visuals" / "final" / sc_id).is_dir() else []
            first_frame = final_imgs[0] if final_imgs else None
        prompt_text = loop_prompt or f"Minimalist dark cinematic atmospheric background for {loop_tag or 'essay'}, slow subtle camera push-in, muted lighting, no text."
        generate_minimax_loop(
            dst,
            prompt_text,
            image_path=first_frame,
            comfy_url=comfy_url,
            min_free_vram_mib=min_free_vram_mib,
            engine=engine,
        )
        if register_reusable:
            loop_id = f"{root.name}-{sc_id}"
            gen_tag = "hyperflow-h3-flash" if engine == "hyperflow" else "minimax-h3"
            register_loop(
                loop_id,
                dst,
                tags=[t for t in (loop_tag, gen_tag) if t],
                prompt=prompt_text,
                generator=("hyperflow-h3-flash" if engine == "hyperflow" else "minimax-h3-turbo"),
            )
        generated.append(sc_id)

    return {"reused": reused, "generated": generated, "cached": cached}