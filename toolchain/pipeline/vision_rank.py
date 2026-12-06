"""可选：用远程视觉模型给候选图打分（不占本地显存）

用途：候选图太多时先让模型按场景语义打分，人只看高分图。
API 配置：通过环境变量或仓库根目录 .env 设置 VISION_BASE_URL / VISION_API_KEY / VISION_MODEL
（也兼容 OPENAI_BASE_URL / OPENAI_API_KEY 或 DEEPSEEK_API_KEY）。

用法:
  python3 -m pipeline rank -p projects/<name>            # 全部场景
  python3 -m pipeline rank -p projects/<name> --only s01 # 单场景
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import urllib.request
from pathlib import Path

from .config import Project
from .sources import _secret

API = (_secret("VISION_BASE_URL", "OPENAI_BASE_URL", "LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
MODEL = _secret("VISION_MODEL", "OPENAI_VISION_MODEL") or "gpt-4o-mini"
MAX_PX = 448  # 送模型的缩略图边长


def _key() -> str:
    k = _secret("VISION_API_KEY", "OPENAI_API_KEY", "LLM_API_KEY", "DEEPSEEK_API_KEY")
    if k:
        return k
    raise SystemExit("未配置视觉模型 API key（VISION_API_KEY / OPENAI_API_KEY，可在环境变量或 .env 中设置）")


def _b64(path: Path) -> str:
    from PIL import Image
    im = Image.open(path).convert("RGB")
    im.thumbnail((MAX_PX, MAX_PX))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def score_scene(proj: Project, scene_id: str) -> int:
    sc = proj.scene(scene_id)
    d = proj.candidates_dir / scene_id
    mp = d / "meta.json"
    if not mp.exists():
        print(f"  {scene_id}: 无候选，跳过")
        return 0
    meta = json.loads(mp.read_text())
    if not meta:
        return 0

    content = [{"type": "text", "text":
                f"这些是视频分镜「{sc.note or scene_id}」的候选背景图。"
                "请给每张图打 0-10 分：作为该场景的视频背景是否合适"
                "（主题相关、构图适合 16:9、亮度足够、有电影感）。"
                "只输出 JSON：{\"文件名\": 分数, ...}，不要解释。"}]
    files = []
    for m in meta:
        f = d / m["file"]
        if not f.exists():
            continue
        files.append(m["file"])
        content.append({"type": "text", "text": m["file"]})
        content.append({"type": "image_url", "image_url": {"url": _b64(f)}})

    body = json.dumps({"model": MODEL, "temperature": 0,
                       "messages": [{"role": "user", "content": content}]}).encode()
    req = urllib.request.Request(API + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + _key()})
    with urllib.request.urlopen(req, timeout=180) as r:
        resp = json.load(r)
    text = resp["choices"][0]["message"].get("content") or ""
    m = re.search(r"\{.*\}", text, re.S)
    scores = {}
    if m:
        try:
            scores = json.loads(m.group(0))
        except Exception:
            scores = {}
    if not scores:
        print(f"  {scene_id}: 解析失败: {text[:120]}")
        return 0

    n = 0
    for item in meta:
        if item["file"] in scores:
            try:
                item["vlm_score"] = float(scores[item["file"]])
                n += 1
            except Exception:
                pass
    mp.write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    top = sorted([(i.get("vlm_score", 0), i["file"]) for i in meta], reverse=True)[:3]
    print(f"  {scene_id}: {n} 张已打分, top: " + ", ".join(f"{f}={s:g}" for s, f in top))
    return n


def run(proj: Project, only: list[str] | None = None):
    for sc in proj.scenes:
        if only and sc.id not in only:
            continue
        print(f"=== {sc.id} ===")
        score_scene(proj, sc.id)
