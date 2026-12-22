"""ComfyUI Qwen3-TTS client. Wait for an idle queue and identify outputs by prompt ID."""
from __future__ import annotations

import json
import os
import shutil
import time
import urllib.request
from pathlib import Path

LANG_MAP = {"zh": "Chinese", "en": "English", "ja": "Japanese", "ko": "Korean",
            "fr": "French", "de": "German", "es": "Spanish", "pt": "Portuguese",
            "ru": "Russian", "it": "Italian"}

CUSTOM_VOICE_NODES = {
    "AILab_Qwen3TTSCustomVoice",
    "AILab_Qwen3TTSCustomVoice_Advanced",
}

CUSTOM_VOICE_SPEAKERS = (
    "Aiden",
    "Dylan",
    "Eric",
    "Ono_Anna",
    "Ryan",
    "Serena",
    "Sohee",
    "Uncle_Fu",
    "Vivian",
)


def _auto_max_tokens(expected_s: float) -> int:
    """Estimate a safe codec token cap (12.5 Hz) to prevent 163s runaway loops."""
    raw = max(512, int((max(expected_s, 4.0) * 3.5 + 6.0) * 12.5))
    stepped = ((raw + 255) // 256) * 256
    return min(4096, max(512, stepped))


class ComfyTTS:
    def __init__(self, url: str = "http://127.0.0.1:8188",
                 output_dir: str | None = None,
                 input_dir: str | None = None,
                 model_size: str = "1.7B", quality: str = "V0",
                 node: str = "AILab_Qwen3TTSVoiceClone_Advanced",
                 precision: str = "bf16", attention: str = "auto",
                 unload_models: bool = True,
                 do_sample: bool = True, temperature: float = 0.85,
                 top_p: float = 0.95, top_k: int = 50,
                 repetition_penalty: float = 1.05,
                 max_new_tokens: int = 0,
                 speaker: str = "Ryan",
                 instruct: str = ""):
        self.url = url.rstrip("/")
        self.out = os.path.expanduser(
            output_dir or os.environ.get("COMFYUI_OUTPUT", "~/ComfyUI/output"))
        self.input_dir = os.path.expanduser(
            input_dir or os.environ.get("COMFYUI_INPUT", "~/ComfyUI/input"))
        self.model_size = model_size
        self.quality = quality
        self.node = node
        self.precision = precision
        self.attention = attention
        self.unload_models = bool(unload_models)
        self.do_sample = bool(do_sample)
        self.temperature = float(temperature)
        self.top_p = float(top_p)
        self.top_k = int(top_k)
        self.repetition_penalty = float(repetition_penalty)
        self.max_new_tokens = int(max_new_tokens or 0)
        self.speaker = str(speaker or "Ryan")
        self.instruct = str(instruct or "")

    @property
    def is_custom_voice(self) -> bool:
        return self.node in CUSTOM_VOICE_NODES

    def _resolve_voice_audio(self, voice_audio: str) -> str:
        """Resolve local voice sample paths (e.g. assets/voices/...) and sync to ComfyUI input/."""
        root = Path(os.environ.get("ESSAY_VIDEO_ROOT") or Path(__file__).resolve().parents[2]).expanduser()
        candidates = [
            Path(voice_audio).expanduser(),
            root / voice_audio,
            root / "assets" / "voices" / voice_audio,
        ]
        src = next((p for p in candidates if p.is_file()), None)
        if src and os.path.isdir(self.input_dir):
            dst = Path(self.input_dir) / src.name
            if not dst.exists() or dst.stat().st_size != src.stat().st_size or dst.stat().st_mtime < src.stat().st_mtime:
                shutil.copy2(src, dst)
            return src.name
        if os.path.isdir(self.input_dir) and (Path(self.input_dir) / Path(voice_audio).name).is_file():
            return Path(voice_audio).name
        return voice_audio

    # ── 基础设施 ──
    def health(self) -> dict:
        return json.loads(urllib.request.urlopen(self.url + "/system_stats", timeout=10).read())

    def alive(self) -> bool:
        try:
            self.health()
            return True
        except Exception:
            return False

    def _post(self, path: str, payload: dict, timeout: int = 15):
        req = urllib.request.Request(self.url + path, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=timeout).read()

    def queue_state(self) -> tuple[int, int]:
        q = json.loads(urllib.request.urlopen(self.url + "/queue", timeout=5).read())
        return len(q.get("queue_running", [])), len(q.get("queue_pending", []))

    def idle(self, timeout: float = 180) -> bool:
        """Wait for running and pending jobs to finish naturally."""
        t0 = time.time()
        while time.time() - t0 < timeout:
            running, pending = self.queue_state()
            if running == 0 and pending == 0:
                return True
            time.sleep(2)
        return False

    def build_workflow(
        self,
        text: str,
        lang_code: str,
        seed: int,
        prefix: str,
        voice_audio: str = "",
        voice_text: str = "",
        *,
        x_vector_only: bool = False,
        language: str = "",
        max_new_tokens: int | None = None,
        speaker: str = "",
        instruct: str = "",
    ) -> dict:
        """Build a ComfyUI workflow dict for VoiceClone (default) or CustomVoice (+ instruct)."""
        target_lang = language or LANG_MAP.get(lang_code, "Auto")
        token_cap = int(max_new_tokens or self.max_new_tokens or 2048)

        if self.is_custom_voice:
            chosen_speaker = str(speaker or self.speaker or "Ryan").strip()
            if chosen_speaker not in CUSTOM_VOICE_SPEAKERS:
                raise ValueError(
                    f"Unknown CustomVoice speaker {chosen_speaker!r}; "
                    f"choose one of {CUSTOM_VOICE_SPEAKERS}"
                )
            chosen_instruct = str(instruct if instruct != "" else self.instruct).strip()
            cv_inputs: dict = {
                "text": text,
                "speaker": chosen_speaker,
                "model_size": self.model_size,
                "language": target_lang,
                "instruct": chosen_instruct,
                "unload_models": self.unload_models,
                "seed": seed,
            }
            if self.node == "AILab_Qwen3TTSCustomVoice_Advanced":
                cv_inputs.update({
                    "device": "auto",
                    "precision": self.precision,
                    "max_new_tokens": token_cap,
                    "do_sample": self.do_sample,
                    "top_p": self.top_p,
                    "top_k": self.top_k,
                    "temperature": self.temperature,
                    "repetition_penalty": self.repetition_penalty,
                    "attention": self.attention,
                })
            return {
                "20": {"class_type": self.node, "inputs": cv_inputs},
                "30": {"class_type": "SaveAudioMP3", "inputs": {
                    "audio": ["20", 0], "filename_prefix": prefix, "quality": self.quality}},
            }

        voice_name = self._resolve_voice_audio(voice_audio)
        clone_inputs: dict = {
            "reference_audio": ["10", 0],
            "target_text": text,
            "model_size": self.model_size,
            "language": target_lang,
            "reference_text": voice_text,
            "x_vector_only": x_vector_only,
            "unload_models": self.unload_models,
            "seed": seed,
        }
        if self.node == "AILab_Qwen3TTSVoiceClone_Advanced":
            clone_inputs.update({
                "device": "auto",
                "precision": self.precision,
                "max_new_tokens": token_cap,
                "do_sample": self.do_sample,
                "top_p": self.top_p,
                "top_k": self.top_k,
                "temperature": self.temperature,
                "repetition_penalty": self.repetition_penalty,
                "attention": self.attention,
            })
        return {
            "10": {"class_type": "LoadAudio", "inputs": {"audio": voice_name}},
            "20": {"class_type": self.node, "inputs": clone_inputs},
            "30": {"class_type": "SaveAudioMP3", "inputs": {
                "audio": ["20", 0], "filename_prefix": prefix, "quality": self.quality}},
        }

    def submit(self, text: str, lang_code: str, seed: int,
               voice_audio: str, voice_text: str, prefix: str,
               x_vector_only: bool = False, language: str = "",
               max_new_tokens: int | None = None,
               speaker: str = "", instruct: str = "") -> str:
        wf = self.build_workflow(
            text, lang_code, seed, prefix, voice_audio, voice_text,
            x_vector_only=x_vector_only, language=language,
            max_new_tokens=max_new_tokens, speaker=speaker, instruct=instruct,
        )
        resp = self._post("/prompt", {"prompt": wf}, timeout=30)
        return json.loads(resp)["prompt_id"]

    def wait(self, prompt_id: str, timeout: float = 600) -> str:
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                h = json.loads(urllib.request.urlopen(
                    f"{self.url}/history/{prompt_id}", timeout=10).read())
            except Exception:
                time.sleep(3)
                continue
            if prompt_id in h:
                st = h[prompt_id].get("status", {}).get("status_str")
                if st in ("success", "error"):
                    return st
            time.sleep(3)
        return "timeout"

    def generate(self, text: str, lang_code: str, seed: int, prefix: str,
                 voice_audio: str, voice_text: str, expected_s: float,
                 x_vector_only: bool = False, language: str = "",
                 speaker: str = "", instruct: str = "") -> str | None:
        """生成一个片段，返回文件路径；超时/失败返回 None。"""
        if not self.idle():
            raise RuntimeError("ComfyUI 队列仍在使用，请稍后续跑")
        timeout = max(120, expected_s * 4 + 120)
        token_cap = self.max_new_tokens or _auto_max_tokens(expected_s)
        pid = self.submit(text, lang_code, seed, voice_audio, voice_text, prefix,
                          x_vector_only=x_vector_only, language=language,
                          max_new_tokens=token_cap, speaker=speaker, instruct=instruct)
        st = self.wait(pid, timeout=timeout)
        if st == "timeout":
            raise RuntimeError(f"ComfyUI 仍未完成 {pid}，请检查队列后续跑")
        url = f"{self.url}/history/{pid}"
        with urllib.request.urlopen(url, timeout=10) as response:
            entry = json.load(response)[pid]
        if st != "success":
            msgs = entry.get("status", {}).get("messages", [])
            print(f"      ComfyUI error ({pid}): {msgs[-1] if msgs else st}", flush=True)
            return None
        outputs = entry["outputs"]
        for node in outputs.values():
            for item in node.get("audio", []):
                path = os.path.join(self.out, item["subfolder"], item["filename"])
                if item["type"] == "output" and os.path.isfile(path):
                    return path
        return None
