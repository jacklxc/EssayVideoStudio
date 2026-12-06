"""图片质量指标 + 近重复检测（全部确定性、无模型、零显存）"""
from __future__ import annotations

from pathlib import Path


def metrics(path: Path) -> dict:
    try:
        from PIL import Image, ImageFilter, ImageStat
        im = Image.open(path).convert("RGB")
        g = im.convert("L").resize((320, 180))
        st = ImageStat.Stat(g)
        sharp = ImageStat.Stat(g.filter(ImageFilter.FIND_EDGES)).stddev[0]
        rgb = im.resize((160, 90))
        means = [ImageStat.Stat(rgb.getchannel(c)).mean for c in range(3)]
        return {"brightness": int(st.mean[0]), "contrast": int(st.stddev[0]),
                "sharpness": round(sharp, 1),
                "colorful": int(max(means) - min(means))}
    except Exception:
        return {"brightness": -1, "contrast": -1, "sharpness": -1, "colorful": -1}


def usable(m: dict, min_brightness: int = 45, min_sharpness: float = 8.0) -> bool:
    return m.get("brightness", -1) >= min_brightness and m.get("sharpness", -1) >= min_sharpness


def dhash(path: Path, size: int = 8) -> str:
    """差值哈希：用于近重复图去重"""
    try:
        from PIL import Image
        im = Image.open(path).convert("L").resize((size + 1, size))
        px = list(im.getdata())
        bits = []
        for row in range(size):
            for col in range(size):
                left = px[row * (size + 1) + col]
                right = px[row * (size + 1) + col + 1]
                bits.append("1" if left > right else "0")
        return "".join(bits)
    except Exception:
        return ""


def hamming(a: str, b: str) -> int:
    return sum(1 for x, y in zip(a, b) if x != y) if a and b else 999


def find_duplicates(items: list[dict], base: Path, scene: str, threshold: int = 6) -> list[str]:
    """返回与已存在图片近重复的文件名（保留第一个）"""
    seen: list[tuple[str, str]] = []
    dups = []
    for it in items:
        f = base / scene / it["file"]
        h = dhash(f) if f.exists() else ""
        if not h:
            continue
        if any(hamming(h, other) <= threshold for _, other in seen):
            dups.append(it["file"])
        else:
            seen.append((it["file"], h))
    return dups
