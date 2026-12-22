"""封面图：1280×720 YouTube 缩略图，逐语言文案。

languages.<code>.thumb:
  background: final/s01/01.jpg   # 相对 images_dir
  kicker: VIDEO ESSAY · 08:30
  title: "Main Video Title\nSecond Line"
  footer: Narrated by AI · Human Reviewed
  font: /path/to/font.ttf
  align: left                    # left | center
"""
from __future__ import annotations

import json
from pathlib import Path

from .config import Project

W, H = 1280, 720
# 字体按语言选（跨 Linux 与 macOS 自动探测，防止方块乱码）
FONT_CANDIDATES = {
    "zh": [
        str(Path.home() / ".local/share/fonts/NotoSansSC-VF.ttf"),
        "/mnt/c/Windows/Fonts/NotoSansSC-VF.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/mnt/c/Windows/Fonts/msyhbd.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ],
    "ja": [
        str(Path.home() / ".local/share/fonts/NotoSansJP-VF.ttf"),
        "/mnt/c/Windows/Fonts/NotoSansJP-VF.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/mnt/c/Windows/Fonts/YuGothB.ttc",
        "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
    ],
    "ko": [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ],
}
LATIN_CANDIDATES = [
    str(Path.home() / ".local/share/fonts/segoeuib.ttf"),
    "/mnt/c/Windows/Fonts/segoeuib.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
]


def _load_font(font_path: str, size: int, weight: int = 700):
    """Load a static or variable font, setting the Weight axis when available."""
    from PIL import ImageFont
    font = ImageFont.truetype(font_path, size)
    try:
        axes = font.get_variation_axes()
        if axes:
            vals = []
            for ax in axes:
                name = ax.get("name", b"").decode("utf-8", errors="ignore").lower()
                if "weight" in name or name == "wght":
                    lo = ax.get("minimum", 100)
                    hi = ax.get("maximum", 900)
                    vals.append(max(lo, min(hi, weight)))
                else:
                    vals.append(ax.get("default", 0))
            font.set_variation_by_axes(vals)
    except Exception:
        pass
    return font


def _pick_font(code: str, configured: str | None = None) -> str:
    if configured and Path(configured).expanduser().exists():
        return str(Path(configured).expanduser())
    for cand in FONT_CANDIDATES.get(code, []) + LATIN_CANDIDATES:
        if Path(cand).exists():
            return cand
    raise FileNotFoundError(f"未找到可用字体（请为 {code} 配置 thumb.font）")


def _fit(img, w, h):
    from PIL import Image
    r = max(w / img.width, h / img.height)
    nw, nh = int(img.width * r + 0.5), int(img.height * r + 0.5)
    img = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - w) // 2
    top = (nh - h) // 2
    return img.crop((left, top, left + w, top + h))


def _shade(img, side="left", *, minimal: bool = False):
    """左暗右亮的渐变，保证文字可读又不糊画面；minimal 模式下提高对比度适配手机小图。"""
    from PIL import Image, ImageDraw
    mask = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(mask)
    peak = 225 if minimal else 190
    reach = 0.88 if minimal else 0.78
    for x in range(W):
        v = int(peak * max(0.0, 1 - x / (W * reach)))
        d.line([(x, 0), (x, H)], fill=v)
    black = Image.new("RGB", (W, H), (8, 10, 14))
    return Image.composite(black, img, mask)


def _title_lines(title, font, width):
    lines = []
    for paragraph in title.splitlines():
        while font.getlength(paragraph) > width:
            cut = next(i for i in range(len(paragraph) - 1, 0, -1)
                       if font.getlength(paragraph[:i]) <= width)
            space = paragraph.rfind(" ", 0, cut + 1)
            if space > cut // 2:
                cut = space
            lines.append(paragraph[:cut].rstrip())
            paragraph = paragraph[cut:].lstrip()
        lines.append(paragraph)
    return lines


def build(proj: Project, langs: list[str] | None = None) -> dict:
    from PIL import Image, ImageDraw, ImageFont

    out = {}
    for code in (langs or list(proj.langs)):
        cfg = (proj.cfg.get("languages", {}).get(code) or {}).get("thumb")
        if not cfg:
            continue
        bg = proj.images_dir / str(cfg.get("background", "final/s01/01.jpg"))
        if not bg.exists():
            cands = sorted((proj.images_dir).rglob("*.jpg"))
            if not cands:
                print(f"[thumb {code}] 没有可用背景图，跳过")
                continue
            bg = cands[0]
        layout = str(cfg.get("layout", "classic")).strip().lower()
        is_minimal = layout == "minimal"
        img = Image.open(bg).convert("RGB")
        img = _fit(img, W, H)
        img = _shade(img, minimal=is_minimal)

        font_path = _pick_font(code, cfg.get("font"))
        # 支持 {min}/{mmss} 自动填时长
        tl_file = proj.dir / f"timeline_{code}.json"
        secs = None
        if tl_file.exists():
            secs = json.loads(tl_file.read_text(encoding="utf-8")).get("total_s")
        elif (proj.dir / "timeline.json").exists():
            tj = json.loads((proj.dir / "timeline.json").read_text(encoding="utf-8"))
            secs = (tj.get("languages", {}).get(code) or {}).get("duration_s") or tj.get("total_s")
        subs_map = {}
        if secs:
            subs_map = {"min": str(round(secs / 60)), "mmss": f"{int(secs // 60)}:{int(secs % 60):02d}"}
        title = str(cfg.get("title", proj.cfg.get("title", "")))
        for key, value in subs_map.items():
            title = title.replace("{" + key + "}", value)
        # minimal 模式默认去掉 kicker/footer，只留 4-8 个超大高对比字
        kicker = "" if is_minimal else str(cfg.get("kicker", ""))
        if kicker and subs_map:
            kicker = kicker.format(**subs_map)
        footer = "" if is_minimal else str(cfg.get("footer", ""))
        if is_minimal and code in ("zh", "ja"):
            char_len = len("".join(title.split()))
            if char_len > 10:
                print(f"[thumb {code}] WARN: minimal 封面建议 4-8 个大字，当前 {char_len} 字")
        default_size = 112 if is_minimal else 84
        title_weight = int(cfg.get("title_weight", 900 if is_minimal else 700))
        tsize = int(cfg.get("title_size", default_size))
        f_title = _load_font(font_path, tsize, weight=title_weight)
        f_kick = _load_font(font_path, 30, weight=600)
        f_foot = _load_font(font_path, 24, weight=500)

        d = ImageDraw.Draw(img)
        margin = 72 if is_minimal else 78
        max_text_w = W - 2 * margin
        lines = _title_lines(title, f_title, max_text_w)
        while len(lines) * int(tsize * 1.22) > H - (120 if is_minimal else 180) and tsize > 26:
            tsize -= 4
            f_title = _load_font(font_path, tsize, weight=title_weight)
            lines = _title_lines(title, f_title, max_text_w)
        line_h = int(tsize * (1.18 if is_minimal else 1.22))
        block_h = line_h * len(lines) + (44 if kicker else 0) + (36 if footer else 0)
        y = (H - block_h) // 2

        if kicker:
            d.rectangle([margin, y + 4, margin + 46, y + 10], fill=(255, 178, 64))
            d.text((margin + 62, y - 8), kicker, font=f_kick, fill=(255, 198, 110))
            y += 44
        highlight = str(cfg.get("highlight", ""))
        accent = tuple(cfg.get("accent_color", (255, 196, 64)))
        stroke_w = max(4 if is_minimal else 2, tsize // (20 if is_minimal else 30))
        for ln in lines:
            # Optional highlight substring drawn in accent color (feed pop);
            # thick stroke keeps big type readable over bright backgrounds.
            segments = [(ln, (255, 255, 255))]
            if highlight and highlight in ln:
                i = ln.index(highlight)
                segments = [(ln[:i], (255, 255, 255)), (highlight, accent),
                            (ln[i + len(highlight):], (255, 255, 255))]
            x = margin
            for seg_text, seg_color in segments:
                if not seg_text:
                    continue
                d.text((x, y), seg_text, font=f_title, fill=seg_color,
                       stroke_width=stroke_w, stroke_fill=(0, 0, 0))
                x += d.textlength(seg_text, font=f_title)
            y += line_h
        if footer:
            y += 10
            d.text((margin, y), footer, font=f_foot, fill=(205, 210, 220))

        p = proj.dir / "video" / f"{proj.name}_{code}_thumb.jpg"
        p.parent.mkdir(exist_ok=True)
        img.save(p, quality=92, optimize=True)
        out[code] = str(p)
        print(f"[thumb {code}] {W}x{H} -> {p}")
    return out
