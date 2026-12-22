"""项目配置：projects/<name>/project.yaml → Project 对象。

配置示例（最少字段即可跑）:
```yaml
name: my_essay_ml
master: zh                       # 主语言(定画面节奏的基准)
gap: 1.4                         # 段间空白(秒)
timeline: natural                # natural | scene_slot
images: visuals                  # 共享画面目录(final/<scene>/NN.jpg)
languages:
  zh:
    text_dir: texts/zh
    segments: ../../ComfyUI/output/xxx_segments   # 可直接复用已生成目录
    rate: 4.2                    # 期望语速(字/秒), 用于时长闸门
  en:
    text_dir: texts/en
    voice_audio: assets/voices/en_ref.wav   # 参考音频（本地或 ComfyUI/input 下）
    voice_text: Reference transcript text.
    rate: 13
    language: English
tts:
  url: http://127.0.0.1:8188
  model_size: 1.7B
video: {width: 1280, height: 720, fps: 30, crf: 18, motion: false}
scenes:
  - {id: s01, segments: {zh: [S01r], en: [S01r], ja: [S01r]}}
```
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DEFAULTS = {
    "gap": 1.4,
    "timeline": "scene_slot",
    "tts": {
        "url": "http://127.0.0.1:8188",
        "input_dir": "~/ComfyUI/input",
        "output_dir": "~/ComfyUI/output",
        "model_size": "1.7B",
        "quality": "V0",
        "node": "AILab_Qwen3TTSVoiceClone_Advanced",
        "precision": "bf16",
        "attention": "auto",
        "unload_models": True,
        "do_sample": True,
        "temperature": 0.85,
        "top_p": 0.95,
        "top_k": 50,
        "repetition_penalty": 1.05,
        "max_new_tokens": 0,
        "speaker": "Ryan",
        "instruct": "",
    },
    "video": {"width": 1280, "height": 720, "fps": 30, "crf": 18, "preset": "medium",
              "motion": False, "kenburns_zoom": 0.10},
}


@dataclass
class LangCfg:
    code: str
    dir: Path
    text_dir: Path
    segments_dir: Path
    rate: float = 5.0
    language: str = ""            # ComfyUI language param; 默认按 code 映射
    voice_audio: str = ""
    voice_text: str = ""
    asr_lang: str = ""
    asr_prompt: str = ""
    tts_backend: str = "comfy"   # comfy (ComfyUI Qwen3 TTS) = DEFAULT for all languages; breeze (Breeze-TTS-2) opt-in only, never default
    tts_node: str = ""           # optional per-language ComfyUI node override (e.g. AILab_Qwen3TTSCustomVoice_Advanced)
    speaker: str = ""            # CustomVoice speaker id (Aiden/Dylan/Eric/Ono_Anna/Ryan/Serena/Sohee/Uncle_Fu/Vivian)
    instruct: str = ""           # default style instruction for CustomVoice
    instructs: dict[str, str] = field(default_factory=dict)  # per-segment instruct overrides (e.g. S01_01: "...")

    def texts(self) -> dict[str, str]:
        out = {}
        for f in sorted(self.text_dir.glob("*.txt")):
            out[f.stem] = f.read_text(encoding="utf-8").strip()
        return out


@dataclass
class Project:
    cfg: dict
    dir: Path
    name: str
    langs: dict[str, LangCfg] = field(default_factory=dict)
    scenes: list[dict] = field(default_factory=list)

    # ── 路径 ──
    def p(self, rel: str) -> Path:
        p = Path(os.path.expanduser(str(rel)))
        return p if p.is_absolute() else (self.dir / p)

    @property
    def gap(self) -> float:
        return float(self.cfg.get("gap", DEFAULTS["gap"]))

    @property
    def timeline_policy(self) -> str:
        return str(self.cfg.get("timeline", DEFAULTS["timeline"]))

    @property
    def master(self) -> str:
        return str(self.cfg.get("master", next(iter(self.langs))))

    @property
    def images_dir(self) -> Path:
        return self.p(self.cfg.get("images", "images"))

    @property
    def tts(self) -> dict:
        return {**DEFAULTS["tts"], **self.cfg.get("tts", {})}

    @property
    def video(self) -> dict:
        return {**DEFAULTS["video"], **self.cfg.get("video", {})}

    def lang(self, code: str) -> LangCfg:
        return self.langs[code]

    def scene_ids(self) -> list[str]:
        return [s["id"] for s in self.scenes]

    def scene_segments(self, scene_id: str, lang: str) -> list[str]:
        for s in self.scenes:
            if s["id"] == scene_id:
                segs = s.get("segments", {})
                return segs.get(lang) or segs.get(self.master) or []
        raise KeyError(scene_id)


def load(path: str | Path) -> Project:
    path = Path(path).expanduser()
    if path.is_dir():
        path = path / "project.yaml"
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    proj_dir = path.parent
    proj = Project(cfg=cfg, dir=proj_dir, name=cfg.get("name", proj_dir.name))
    proj.scenes = cfg.get("scenes", [])
    for code, lc in (cfg.get("languages") or {}).items():
        proj.langs[code] = LangCfg(
            code=code,
            dir=proj_dir,
            text_dir=proj.p(lc.get("text_dir", f"texts/{code}")),
            segments_dir=proj.p(lc.get("segments", f"audio/{code}/segments")),
            rate=float(lc.get("rate", 5.0)),
            language=lc.get("language", ""),
            voice_audio=lc.get("voice_audio", ""),
            voice_text=lc.get("voice_text", ""),
            asr_lang=lc.get("asr_lang", code),
            asr_prompt=lc.get("asr_prompt", ""),
            tts_backend=lc.get("tts_backend", "comfy"),
            tts_node=str(lc.get("tts_node", "") or ""),
            speaker=str(lc.get("speaker", "") or ""),
            instruct=str(lc.get("instruct", "") or ""),
            instructs={str(k): str(v) for k, v in (lc.get("instructs") or {}).items()},
        )
    return proj
