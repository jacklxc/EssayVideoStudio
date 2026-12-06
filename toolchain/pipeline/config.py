"""项目配置：projects/<name>/project.yaml（或 .json）

一个项目 = 一份配置，描述音频、分段清单、分镜（场景->音频段+检索词/提示词）
以及输出规格。代码里不出现任何具体作品的内容。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent  # 仓库根

DEFAULTS: dict[str, Any] = {
    "segment_gap": 1.2,           # 分段之间的空白秒数
    "video": {
        "width": 1920, "height": 1080, "fps": 30,
        "kenburns_zoom": 0.10,    # 单张图总变焦比例
        "crf": 18, "preset": "medium",
        "transition": 0.0,        # 片段间交叉淡化秒数(0=硬切)
    },
    "images": {
        "target_width": 2560, "target_height": 1440,
        "min_brightness": 45,     # 低于此值判为"偏暗"
        "min_sharpness": 8.0,     # 低于此值判为"糊"
        "max_aspect": 2.4,        # 过宽/过窄的横幅排除
    },
    "sources": {"openverse": True, "wikimedia": True},
    "fetch": {"per_source": 6},
}


def deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _load_raw(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in (".yaml", ".yml"):
        try:
            import yaml  # 项目环境一般都有
        except ImportError as e:  # pragma: no cover
            raise SystemExit("需要 pyyaml：pip install pyyaml（或用 .json 配置）") from e
        return yaml.safe_load(text) or {}
    return json.loads(text)


@dataclass
class Shot:
    """一个镜头（专业流程里 3-8 秒一个画面）"""
    dur: float | None = None
    type: str = "stock"          # stock | archive | chart | t2i | motion | text
    query: str = ""
    prompt: str = ""
    note: str = ""


@dataclass
class Scene:
    id: str
    segments: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)   # 图库检索词
    prompt: str = ""                                   # 本地文生图提示词（可选备胎）
    note: str = ""
    shots: list[Shot] = field(default_factory=list)    # 镜头级分镜（可选）

    @property
    def has_queries(self) -> bool:
        return bool(self.queries)


@dataclass
class Project:
    name: str
    dir: Path
    cfg: dict[str, Any]
    scenes: list[Scene]

    # ---- 派生路径 ----
    @property
    def images_dir(self) -> Path: return self.dir / self.cfg.get("image_dir", "images")
    @property
    def candidates_dir(self) -> Path: return self.images_dir / "candidates"
    @property
    def final_dir(self) -> Path: return self.images_dir / "final"
    @property
    def video_dir(self) -> Path: return self.dir / "video"
    @property
    def credits_path(self) -> Path: return self.images_dir / "credits.json"

    # ---- 常用配置读取 ----
    def get(self, key: str, default=None):
        return self.cfg.get(key, default)

    @property
    def audio(self) -> Path: return Path(os.path.expanduser(self.cfg["audio"]))

    @property
    def manifest(self) -> Path: return Path(os.path.expanduser(self.cfg["segments_manifest"]))

    def scene(self, sid: str) -> Scene | None:
        return next((s for s in self.scenes if s.id == sid), None)


def load(project: str | Path) -> Project:
    """project 可为目录或配置文件路径"""
    p = Path(project).expanduser()
    if p.is_dir():
        for cand in ("project.yaml", "project.yml", "project.json"):
            if (p / cand).exists():
                p = p / cand
                break
        else:
            raise SystemExit(f"{p} 下没有 project.yaml/project.json")
    raw = _load_raw(p)
    cfg = deep_merge(DEFAULTS, {k: v for k, v in raw.items() if k != "scenes"})
    scenes = [Scene(
        id=s["id"],
        segments=list(s.get("segments") or []),
        queries=list(s.get("queries") or []),
        prompt=s.get("prompt", ""),
        note=s.get("note", ""),
        shots=[Shot(dur=sh.get("dur"), type=sh.get("type", "stock"),
                    query=sh.get("query", ""), prompt=sh.get("prompt", ""),
                    note=sh.get("note", "")) for sh in (s.get("shots") or [])],
    ) for s in (raw.get("scenes") or [])]
    if not scenes:
        raise SystemExit(f"{p}: 没有定义 scenes")
    return Project(name=raw.get("name") or p.parent.name, dir=p.parent, cfg=cfg, scenes=scenes)


def list_projects() -> list[Path]:
    return sorted([d for d in (ROOT / "projects").iterdir() if (d / "project.yaml").exists()]) \
        if (ROOT / "projects").exists() else []
