"""Unified reusable asset library under ROOT/assets/ (images, loops, music, channel) + catalog/sync."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from . import loops, project as proj_mod, visuals

AUDIO_EXTS = (".flac", ".mp3", ".wav", ".m4a")


def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def assets_root() -> Path:
    return proj_mod.ROOT / "assets"


def music_dir() -> Path:
    return assets_root() / "music"


def channel_dir() -> Path:
    return assets_root() / "channel"


def _find_audio(entry: Path) -> Path | None:
    for base in (entry, entry / "listen"):
        if not base.is_dir():
            continue
        for ext in AUDIO_EXTS:
            cand = base / f"audio{ext}"
            if cand.is_file():
                return cand
        for p in sorted(base.iterdir()):
            if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
                return p
    return None


def list_music() -> list[dict[str, Any]]:
    base = music_dir()
    if not base.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for entry in sorted(base.iterdir()):
        if not entry.is_dir() or entry.name == "bak":
            continue
        audio = _find_audio(entry)
        if not audio:
            continue
        meta_path = entry / "meta.json"
        meta = proj_mod.read_json(meta_path) if meta_path.is_file() else {}
        out.append({
            "id": entry.name,
            "file": str(audio),
            "title": meta.get("title", entry.name),
            "generator": meta.get("generator", ""),
            "bpm": meta.get("bpm"),
            "keyscale": meta.get("keyscale", ""),
            "duration_s": meta.get("duration_s"),
            "tags": meta.get("tags") or [],
            "prompt": meta.get("prompt", ""),
        })
    return out


def _copy_verified(src: Path, dst: Path) -> str:
    src_hash = _sha256(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file() and dst.stat().st_size == src.stat().st_size and _sha256(dst) == src_hash:
        return src_hash
    tmp = dst.with_name(f".{dst.name}.pending{dst.suffix}")
    shutil.copy2(src, tmp)
    if _sha256(tmp) != src_hash:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"Asset copy checksum mismatch: {src}")
    tmp.replace(dst)
    return src_hash


def _existing_hashes(base_dir: Path, meta_name: str) -> dict[str, Path]:
    found: dict[str, Path] = {}
    if not base_dir.is_dir():
        return found
    for entry in base_dir.iterdir():
        mp = entry / meta_name
        if entry.is_dir() and mp.is_file():
            try:
                sha = proj_mod.read_json(mp).get("sha256")
            except Exception:
                sha = None
            if sha:
                found[sha] = entry
    return found


def register_image(
    src: Path,
    asset_id: str,
    *,
    title: str,
    creator: str,
    license: str,
    landing: str,
    tags: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> Path:
    src = Path(src)
    sha = _sha256(src)
    existing = _existing_hashes(visuals.library_dir(), "asset.json")
    if sha in existing:
        return existing[sha]
    entry = visuals.library_dir() / asset_id
    dst = entry / f"original{src.suffix.lower()}"
    _copy_verified(src, dst)
    meta = {
        "id": asset_id,
        "title": title,
        "creator": creator,
        "license": license,
        "source": landing,
        "sha256": sha,
        "bytes": dst.stat().st_size,
        "tags": list(tags or []),
    }
    if extra:
        meta.update(extra)
    proj_mod.write_json(entry / "asset.json", meta)
    return entry


def register_loop(
    src: Path,
    asset_id: str,
    *,
    prompt: str = "",
    generator: str = "",
    tags: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> Path:
    src = Path(src)
    sha = _sha256(src)
    existing = _existing_hashes(loops.loops_dir(), "loop.json")
    if sha in existing:
        return existing[sha]
    entry = loops.loops_dir() / asset_id
    dst = entry / f"loop{src.suffix.lower()}"
    _copy_verified(src, dst)
    meta = {
        "id": asset_id,
        "prompt": prompt,
        "generator": generator,
        "sha256": sha,
        "bytes": dst.stat().st_size,
        "tags": list(tags or []),
    }
    if extra:
        meta.update(extra)
    proj_mod.write_json(entry / "loop.json", meta)
    return entry


def register_music(
    src: Path,
    track_id: str,
    *,
    title: str = "",
    generator: str = "",
    prompt: str = "",
    bpm: int | float | None = None,
    keyscale: str = "",
    duration_s: float | None = None,
    license: str = "Author-generated",
    tags: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> Path:
    src = Path(src)
    sha = _sha256(src)
    existing = _existing_hashes(music_dir(), "meta.json")
    if sha in existing:
        return existing[sha]
    entry = music_dir() / track_id
    dst = entry / f"audio{src.suffix.lower()}"
    _copy_verified(src, dst)
    meta: dict[str, Any] = {
        "id": track_id,
        "title": title or track_id,
        "generator": generator,
        "prompt": prompt,
        "bpm": bpm,
        "keyscale": keyscale,
        "duration_s": duration_s,
        "license": license,
        "sha256": sha,
        "bytes": dst.stat().st_size,
        "tags": list(tags or []),
    }
    if extra:
        meta.update(extra)
    proj_mod.write_json(entry / "meta.json", meta)
    return entry


def build_catalog() -> dict[str, Any]:
    channel_files = (
        sorted(p.name for p in channel_dir().iterdir() if p.is_file())
        if channel_dir().is_dir() else []
    )
    catalog = {
        "library": visuals.list_library(),
        "loops": loops.list_loops(),
        "music": list_music(),
        "channel": channel_files,
    }
    proj_mod.write_json(assets_root() / "catalog.json", catalog)
    return catalog


def sync_to_dir(dest_root: Path) -> dict[str, int]:
    """Copy missing or updated asset files from ROOT/assets to dest_root (additive, verified)."""
    src_root = assets_root()
    dest_root = Path(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    copied = 0
    skipped = 0
    total_bytes = 0
    for src in sorted(src_root.rglob("*")):
        if not src.is_file() or src.is_symlink():
            continue
        rel = src.relative_to(src_root)
        # Skip transient staging/bak inside assets/
        if "bak" in rel.parts or src.name.startswith("."):
            continue
        dst = dest_root / rel
        sz = src.stat().st_size
        total_bytes += sz
        if dst.is_file() and dst.stat().st_size == sz and _sha256(dst) == _sha256(src):
            skipped += 1
            continue
        _copy_verified(src, dst)
        copied += 1
    return {"copied": copied, "skipped": skipped, "total_files": copied + skipped, "total_bytes": total_bytes}
