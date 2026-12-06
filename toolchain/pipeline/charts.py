"""图表素材生成（matplotlib，无 GPU）

专业频道的"数据镜头"通常自己画，不用网图。这里按统一视觉风格出图，
输出 2560x1440 PNG，直接进 images/final/<scene>/。

项目里在 charts.yaml 描述:
  - scene: s06
    title: 同一次理发，两个价格
    subtitle: 2026 年市场价
    type: bar            # bar | line | number | compare
    labels: [北京, 纽约]
    values: [30, 30]
    units: [CNY, USD]
    accent: "#e0a458"
"""
from __future__ import annotations

import os
from pathlib import Path

from .config import Project

THEMES = {
    "dark": {"bg": "#12141a", "fg": "#e8e6e3", "muted": "#8b8f98", "grid": "#262a33", "accent": "#e0a458"},
    "light": {"bg": "#f5f2ec", "fg": "#1c1e24", "muted": "#6b6f78", "grid": "#d9d4c9", "accent": "#b5651d"},
}


def _style(ax, th):
    ax.set_facecolor(th["bg"])
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(colors=th["muted"], labelsize=18)
    ax.grid(axis="y", color=th["grid"], linewidth=1)
    ax.set_axisbelow(True)


def _apply_cjk_font():
    """matplotlib 默认字体没有中文，自动挑一个可用的 CJK 字体"""
    import matplotlib
    from matplotlib import font_manager
    for name in ("PingFang SC", "Hiragino Sans GB", "STHeiti",
                 "Noto Sans CJK SC", "Noto Sans SC", "WenQuanYi Zen Hei",
                 "Source Han Sans SC", "Microsoft YaHei", "SimHei", "Noto Serif CJK SC"):
        try:
            path = font_manager.findfont(name, fallback_to_default=False)
        except Exception:
            continue
        if path and Path(path).exists():
            matplotlib.rcParams["font.family"] = [name]
            matplotlib.rcParams["axes.unicode_minus"] = False
            return name
    # 退路：直接扫常见字体文件（macOS / Linux）
    for f in ("/System/Library/Fonts/PingFang.ttc",
              "/System/Library/Fonts/STHeiti Medium.ttc",
              "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"):
        if Path(f).exists():
            font_manager.fontManager.addfont(f)
            fam = font_manager.FontProperties(fname=f).get_name()
            matplotlib.rcParams["font.family"] = [fam]
            matplotlib.rcParams["axes.unicode_minus"] = False
            return fam
    print("  ! 没找到中文字体，中文会显示成方框")
    return ""


def render(spec: dict, out: Path, w: int = 2560, h: int = 1440, theme: str = "dark"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    _apply_cjk_font()

    th = THEMES.get(theme, THEMES["dark"])
    accent = spec.get("accent") or th["accent"]
    fig = plt.figure(figsize=(w / 100, h / 100), dpi=100)
    fig.patch.set_facecolor(th["bg"])
    kind = spec.get("type", "bar")

    if kind in ("number", "compare"):
        ax = fig.add_axes([0, 0, 1, 1])
        ax.axis("off")
        items = list(zip(spec.get("labels", []), spec.get("values", []), spec.get("units", [""] * 99)))
        n = max(len(items), 1)
        for i, (label, val, unit) in enumerate(items):
            x = 0.5 if n == 1 else 0.5 + (i - (n - 1) / 2) * 0.34
            ax.text(x, 0.60, f"{val:g}", color=accent, fontsize=190, ha="center", va="center", weight="bold")
            ax.text(x, 0.42, str(unit), color=th["muted"], fontsize=54, ha="center", va="center")
            ax.text(x, 0.29, str(label), color=th["fg"], fontsize=64, ha="center", va="center")
        if spec.get("title"):
            ax.text(0.5, 0.88, spec["title"], color=th["fg"], fontsize=78, ha="center", va="center", weight="bold")
        if spec.get("subtitle"):
            ax.text(0.5, 0.13, spec["subtitle"], color=th["muted"], fontsize=44, ha="center", va="center")
    else:
        ax = fig.add_axes([0.09, 0.16, 0.84, 0.66])
        _style(ax, th)
        labels = spec.get("labels", [])
        values = spec.get("values", [])
        if kind == "line":
            ax.plot(range(len(values)), values, color=accent, linewidth=6, solid_capstyle="round")
            ax.set_xticks(range(len(labels)))
            ax.set_xticklabels(labels)
            ax.fill_between(range(len(values)), values, min(values or [0]),
                            color=accent, alpha=0.12)
        else:
            bars = ax.bar(range(len(values)), values, color=accent, width=0.45)
            ax.set_xticks(range(len(labels)))
            ax.set_xticklabels(labels, fontsize=34, color=th["muted"])
            ax.yaxis.set_visible(False)
            ax.grid(False)
            hi = spec.get("highlight")
            for i, (b, v) in enumerate(zip(bars, values)):
                if hi is not None and i == hi:
                    b.set_color(th["fg"])
                ax.text(b.get_x() + b.get_width() / 2, b.get_height() * 1.02, f"{v:g}",
                        color=th["fg"], fontsize=48, ha="center", va="bottom", weight="bold")
            ax.set_ylim(0, max(values or [1]) * 1.18)
        if spec.get("title"):
            fig.text(0.09, 0.90, spec["title"], color=th["fg"], fontsize=62, weight="bold")
        if spec.get("subtitle"):
            fig.text(0.09, 0.845, spec["subtitle"], color=th["muted"], fontsize=36)
        if spec.get("source"):
            fig.text(0.91, 0.06, spec["source"], color=th["muted"], fontsize=26, ha="right")

    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=th["bg"], dpi=100)
    plt.close(fig)
    print(f"chart -> {out}")


def _cjk_warn(spec: dict, i: int):
    """语言中立检查：图表里出现中文/日文/韩文文字，换语言版本时要重做"""
    import re
    raw = " ".join(str(v) for v in spec.values() if isinstance(v, (str, list)))
    if re.search(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]", raw):
        print(f"  ! 第 {i+1} 个图表含 CJK 文字，语言版本切换时需重做")


def run(proj: Project, only: list[str] | None = None):
    """读取项目里的 charts.yaml 并批量出图"""
    spec_path = proj.dir / "charts.yaml"
    if not spec_path.exists():
        raise SystemExit(f"{spec_path} 不存在")
    import yaml
    specs = yaml.safe_load(spec_path.read_text()) or []
    theme = proj.get("charts", {}).get("theme", "dark")
    for i, spec in enumerate(specs):
        scene = spec.get("scene")
        if only and scene not in only:
            continue
        _cjk_warn(spec, i)
        d = proj.final_dir / scene
        n = len(list(d.glob("*.jpg"))) + 1 if d.is_dir() else 1
        render(spec, d / f"{n:02d}.jpg", theme=theme)
