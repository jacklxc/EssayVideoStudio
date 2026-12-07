"""Explicitly selected local artwork, reusable asset library, and provenance."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

from .project import ROOT, project_id, read_json, write, write_json

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def library_dir() -> Path:
    return ROOT / "assets" / "library"


def resolve_library_asset(spec: str | Path) -> tuple[Path, dict]:
    """Resolve an image path or an asset ID under assets/library/<id>/."""
    raw = Path(spec).expanduser()
    if raw.is_file():
        meta_path = raw.parent / "asset.json"
        meta = read_json(meta_path) if meta_path.is_file() else {}
        return raw, meta
    cand_dir = raw if raw.is_dir() else (library_dir() / str(spec))
    if not cand_dir.is_dir() and library_dir().is_dir():
        matches = [d for d in sorted(library_dir().iterdir()) if d.is_dir() and d.name.startswith(str(spec))]
        if len(matches) == 1:
            cand_dir = matches[0]
    if cand_dir.is_dir():
        meta_path = cand_dir / "asset.json"
        meta = read_json(meta_path) if meta_path.is_file() else {}
        for name in ("original.jpg", "original.jpeg", "original.png", "original.webp"):
            if (cand_dir / name).is_file():
                return cand_dir / name, meta
        imgs = sorted(p for p in cand_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS)
        if imgs:
            return imgs[0], meta
    raise FileNotFoundError(f"找不到图片或素材库 ID：{spec}")


def list_library() -> list[dict]:
    base = library_dir()
    if not base.is_dir():
        return []
    items = []
    for entry in sorted(base.iterdir()):
        if not entry.is_dir():
            continue
        meta_path = entry / "asset.json"
        meta = read_json(meta_path) if meta_path.is_file() else {}
        img = next((p for p in sorted(entry.iterdir()) if p.suffix.lower() in IMAGE_EXTS), None)
        if not img:
            continue
        items.append({
            "id": entry.name,
            "file": str(img),
            "title": meta.get("title", ""),
            "creator": meta.get("creator", ""),
            "license": meta.get("license", ""),
            "source": meta.get("source") or meta.get("landing", ""),
        })
    return items


def record_credit(root: Path, scene: str, filename: str, *, title: str, creator: str, license: str, landing: str) -> None:
    """Append or replace a provenance record in visuals/credits.json and visuals/credits.md."""
    project = root / "visuals"
    list_path = project / "credits.json"
    credits = read_json(list_path) if list_path.exists() else []
    credits = [c for c in credits if not (c.get("scene") == scene and c.get("file") == filename)]
    credits.append({
        "scene": scene, "file": filename, "title": title,
        "creator": creator, "license": license, "landing": landing,
    })
    write_json(list_path, credits)
    write(project / "credits.md", "# 图片来源与署名\n\n" + "\n".join(
        f"- {item['scene']}/{item['file']} · {item.get('title','')} · "
        f"{item.get('creator','')} · {item.get('license','')} · {item.get('landing','')}"
        for item in credits) + "\n")


def import_image(root, scene, source, title="", creator="", license="", landing=""):
    project_id(scene)
    src_path, meta = resolve_library_asset(source)
    title = title or meta.get("title", "")
    creator = creator or meta.get("creator", "")
    license = license or meta.get("license", "")
    landing = landing or meta.get("source") or meta.get("landing", "")
    if not all((title, creator, license, landing)):
        raise ValueError("素材须提供标题、作者、许可和出处（或放在带 asset.json 的 assets/library/<id>/ 中）")
    project = root / "visuals"
    list_path = project / "credits.json"
    credits = read_json(list_path) if list_path.exists() else []
    target = project / "final" / scene
    target.mkdir(parents=True, exist_ok=True)
    index = max((int(p.stem) for p in target.glob("*.jpg") if p.stem.isdecimal()), default=0) + 1
    path = target / f"{index:02d}.jpg"
    with Image.open(src_path) as raw:
        frame = ImageOps.fit(ImageOps.exif_transpose(raw).convert("RGB"), (2560, 1440),
                             method=Image.Resampling.LANCZOS)
        pending = path.with_suffix(".pending.jpg")
        frame.save(pending, quality=94)
        pending.rename(path)
    credits.append({"scene": scene, "file": path.name, "title": title,
                    "creator": creator, "license": license, "landing": landing})
    write_json(list_path, credits)
    write(project / "credits.md", "# 图片来源与署名\n\n" + "\n".join(
        f"- {item['scene']}/{item['file']} · {item.get('title','')} · "
        f"{item.get('creator','')} · {item.get('license','')} · {item.get('landing','')}"
        for item in credits) + "\n")
    print(f"IMAGE {path}")


def verify_credits(root, project, scene_images):
    path = root / "visuals" / "credits.json"
    entries = read_json(path) if path.exists() else []
    by_file = {(item["scene"], item["file"]): item for item in entries}
    missing = []
    for scene in project.scene_ids():
        for image in scene_images(project, scene):
            credit = by_file.get((scene, image.name))
            if credit and credit.get("license") and credit.get("landing"):
                continue
            missing.append(f"{scene}/{image.name}")
    if missing:
        if project.cfg.get("legacy_provenance"):
            print("LEGACY_CREDITS_CHECK " + ", ".join(missing))
        else:
            raise ValueError("素材缺许可或出处：" + ", ".join(missing))
