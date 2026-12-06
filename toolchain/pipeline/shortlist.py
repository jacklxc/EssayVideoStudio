"""跨场景精选总览图：每场景按 VLM 分数取 Top-N，拼成一张大图供快速审阅"""

from __future__ import annotations

import json
from pathlib import Path

from .config import Project


def _meta(scene_dir: Path) -> list[dict]:
    p = scene_dir / "meta.json"
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text())
    except Exception:
        return []


def build(proj: Project, groups: list[list[str]], n: int = 3, thumb_w: int = 480,
          cols: int = 3):
    from PIL import Image, ImageDraw
    out_paths = []
    for gi, scenes in enumerate(groups):
        rows = []
        for sid in scenes:
            items = _meta(proj.candidates_dir / sid)
            items = [it for it in items if it.get("file")]
            items.sort(key=lambda x: -(x.get("vlm_score") or 0))
            rows.append((sid, items[:n]))

        pad, label_h = 10, 26
        cell_w = thumb_w
        cell_h = int(thumb_w * 9 / 16)
        w = (cell_w + pad) * cols + pad
        h = sum((cell_h + label_h + pad) for _ in rows) + pad
        sheet = Image.new("RGB", (w, h), (18, 20, 26))
        dr = ImageDraw.Draw(sheet)
        y = pad
        for sid, items in rows:
            x = pad
            for it in items:
                f = proj.candidates_dir / sid / it["file"]
                if not f.exists():
                    continue
                im = Image.open(f).convert("RGB")
                im.thumbnail((cell_w, cell_h))
                sheet.paste(im, (x, y))
                dr.text((x + 4, y + cell_h + 4),
                        f"{sid} {it['file']} {it.get('vlm_score')}", fill=(230, 230, 230))
                x += cell_w + pad
            y += cell_h + label_h + pad
        out = proj.candidates_dir / f"shortlist_{gi+1}.jpg"
        sheet.save(out, quality=88)
        print(f"-> {out}")
        out_paths.append(out)
    return out_paths
