"""把某场景的候选图拼成一张联系表（便于快速浏览/审图）"""
from __future__ import annotations

from pathlib import Path

from .config import Project

THUMB_W, THUMB_H, COLS, PAD = 320, 180, 5, 6


def build(proj: Project, scene: str, out: Path | None = None, cols: int = COLS,
          thumb_w: int = THUMB_W) -> Path:
    from PIL import Image, ImageDraw, ImageFont
    d = proj.candidates_dir / scene
    files = sorted([p for p in d.glob("*.jpg")])
    if not files:
        raise SystemExit(f"{scene}: 没有候选图")
    THUMB_W, THUMB_H = thumb_w, int(thumb_w * 9 / 16)
    rows = (len(files) + cols - 1) // cols
    W = cols * (THUMB_W + PAD) + PAD
    H = rows * (THUMB_H + 26 + PAD) + PAD
    sheet = Image.new("RGB", (W, H), (20, 20, 22))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.load_default()
    except Exception:
        font = None
    for i, f in enumerate(files):
        r, c = divmod(i, cols)
        x = PAD + c * (THUMB_W + PAD)
        y = PAD + r * (THUMB_H + 26 + PAD)
        try:
            im = Image.open(f).convert("RGB")
            im.thumbnail((THUMB_W, THUMB_H))
            sheet.paste(im, (x + (THUMB_W - im.width) // 2, y))
        except Exception:
            pass
        draw.text((x + 2, y + THUMB_H + 4), f.stem, fill=(210, 210, 210), font=font)
    out = out or (proj.candidates_dir / f"sheet_{scene}.jpg")
    sheet.save(out, quality=88)
    print(f"{scene}: {len(files)} 张 -> {out}")
    return out


def all_scenes(proj: Project) -> list[Path]:
    outs = []
    for sc in proj.scenes:
        d = proj.candidates_dir / sc.id
        if d.is_dir() and list(d.glob("*.jpg")):
            outs.append(build(proj, sc.id))
    return outs
