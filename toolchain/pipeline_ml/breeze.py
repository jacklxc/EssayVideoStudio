"""Breeze-TTS-2 client: persistent streaming API server (model loaded once).

Drop-in replacement for ComfyTTS behind the same generate() signature used
by tts.gen_with_fallback. Server is spawned on demand with the configured
python (the breeze-tts repo env) and reused across segments.
"""
from __future__ import annotations

import json
import subprocess
import time
import urllib.request
import wave
from pathlib import Path


class BreezeTTS:
    def __init__(self, model_dir: str, repo_dir: str,
                 python: str = "~/anaconda3/envs/comfyui/bin/python",
                 port: int = 7860, output_dir: str | None = None,
                 input_dir: str | None = None, cfg_scale: float = 1.0,
                 start_timeout_s: float = 600.0):
        self.model_dir = str(Path(model_dir).expanduser())
        self.repo_dir = str(Path(repo_dir).expanduser())
        self.python = str(Path(python).expanduser())
        self.url = f"http://127.0.0.1:{port}"
        self.output_dir = Path(output_dir).expanduser() if output_dir else Path("~/ComfyUI/output").expanduser()
        self.input_dir = Path(input_dir).expanduser() if input_dir else Path("~/ComfyUI/input").expanduser()
        self.cfg_scale = cfg_scale
        self.start_timeout_s = start_timeout_s
        self._proc: subprocess.Popen | None = None

    # -- server lifecycle -------------------------------------------------
    def alive(self) -> bool:
        try:
            with urllib.request.urlopen(self.url + "/health", timeout=5) as r:
                return r.status == 200
        except Exception:
            return False

    def ensure_server(self) -> bool:
        if self.alive():
            return True
        if self._proc is not None and self._proc.poll() is None:
            pass  # still starting; fall through to wait loop
        else:
            self._proc = subprocess.Popen(
                [self.python, "-m", "breeze_infer.api", self.model_dir,
                 "--host", "127.0.0.1", "--port", self.url.rsplit(":", 1)[-1]],
                cwd=self.repo_dir,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        deadline = time.time() + self.start_timeout_s
        while time.time() < deadline:
            if self.alive():
                return True
            if self._proc is not None and self._proc.poll() is not None:
                return False
            time.sleep(3)
        return self.alive()

    def stop(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            self._proc = None

    # -- helpers ----------------------------------------------------------
    def _resolve_ref(self, voice_audio: str) -> Path | None:
        p = Path(voice_audio).expanduser()
        candidates = [p, self.input_dir / p.name]
        if not p.is_absolute():
            candidates.insert(0, Path.cwd() / p)
        for c in candidates:
            if c.is_file():
                return c
        return None

    # -- ComfyTTS-compatible generate ------------------------------------
    def generate(self, text: str, lang: str = "", seed: int = 42,
                 prefix: str = "breeze", voice_audio: str = "",
                 voice_text: str = "", expected_s: float = 0.0,
                 x_vector_only: bool = False, language: str = "") -> str | None:
        if not self.ensure_server():
            print("  [breeze] server failed to start", flush=True)
            return None
        ref = self._resolve_ref(voice_audio) if voice_audio else None
        if voice_audio and ref is None:
            print(f"  [breeze] reference audio not found: {voice_audio}", flush=True)
            return None
        try:
            import requests
            files = {}
            data = {"text": text, "seed": str(int(seed) % 100000000),
                    "cfg_scale": str(self.cfg_scale)}
            if ref is not None:
                files["ref_audio"] = (ref.name, open(ref, "rb").read(), "audio/wav")
                data["ref_text"] = voice_text
            resp = requests.post(self.url + "/v1/audio/speech",
                                 data=data, files=files, timeout=900)
            resp.raise_for_status()
        except Exception as e:
            print(f"  [breeze] request failed: {e}", flush=True)
            return None
        sr = int(resp.headers.get("X-Sample-Rate", "24000"))
        pcm = resp.content
        if len(pcm) < sr * 2 * 0.2:  # <0.2s of s16 mono
            print("  [breeze] suspiciously short response", flush=True)
            return None
        self.output_dir.mkdir(parents=True, exist_ok=True)
        wav_out = self.output_dir / f"{prefix}.wav"
        with wave.open(str(wav_out), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
            w.writeframes(pcm)
        # Downstream steps expect mp3 files (ComfyTTS parity); encode and
        # return the mp3 path, keeping the wav alongside.
        mp3_out = self.output_dir / f"{prefix}.mp3"
        rc = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav_out),
             "-c:a", "libmp3lame", "-b:a", "192k", str(mp3_out)]).returncode
        return str(mp3_out) if rc == 0 else str(wav_out)
