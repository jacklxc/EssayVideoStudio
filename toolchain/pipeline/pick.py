"""选定图落地：下全尺寸 -> 裁 16:9 -> 记录署名"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .config import Project


def _find_meta(proj: Project, scene: str, fname: str) -> dict:
    mp = proj.candidates_dir / scene / "meta.json"
    if not mp.exists():
        raise SystemExit(f"{scene}: 没有 meta.json")
    for m in json.loads(mp.read_text()):
        if m["file"] == fname:
            return m
    raise SystemExit(f"{scene}: meta 里没有 {fname}（用 review 页核对文件名）")


def _crop(src: Path, dst: Path, w: int, h: int, bias: str):
    y = {"top": "0", "center": f"(ih-{h})/2", "bottom": f"ih-{h}"}[bias]
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
          f"crop={w}:{h}:(iw-{w})/2:{y},format=yuvj420p,unsharp=5:5:0.3:5:5:0.0")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", vf,
                    "-q:v", "2", str(dst)], check=True)


def run(proj: Project, picks: list[str], bias: str = "center"):
    w = int(proj.get("images", {}).get("target_width", 2560))
    h = int(proj.get("images", {}).get("target_height", 1440))
    credits = json.loads(proj.credits_path.read_text()) if proj.credits_path.exists() else []

    for pick in picks:
        if "=" not in pick:
            raise SystemExit(f"格式错: {pick}（应形如 s01=wm_ab12cd.jpg）")
        scene, files = pick.split("=", 1)
        outdir = proj.final_dir / scene
        outdir.mkdir(parents=True, exist_ok=True)
        for i, fname in enumerate([f.strip() for f in files.split(",") if f.strip()], 1):
            meta = _find_meta(proj, scene, fname)
            src = proj.candidates_dir / scene / fname
            if not src.exists():
                raise SystemExit(f"缺文件 {src}")
            dst = outdir / f"{i:02d}.jpg"
            print(f"[{scene}] {fname} -> {dst.name} ({meta['w']}x{meta['h']} {meta['license']})")
            _crop(src, dst, w, h, bias)
            credits = [c for c in credits if not (c["scene"] == scene and c["file"] == dst.name)]
            credits.append({"scene": scene, "file": dst.name, "title": meta.get("title", ""),
                            "creator": meta.get("creator", ""), "license": meta.get("license", ""),
                            "license_url": meta.get("license_url", ""),
                            "landing": meta.get("landing", ""), "provider": meta.get("provider", "")})

    credits.sort(key=lambda c: (c["scene"], c["file"]))
    proj.credits_path.parent.mkdir(parents=True, exist_ok=True)
    proj.credits_path.write_text(json.dumps(credits, ensure_ascii=False, indent=1))
    md = ["# 图片来源与署名", ""]
    for c in credits:
        md.append(f"- **{c['scene']}/{c['file']}** — {c['title'][:70]} · "
                  f"{c['creator'] or '未知作者'} · {c['license']} · [来源]({c['landing']})")
    (proj.images_dir / "credits.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"署名 -> {proj.credits_path}")
