"""Checked, versioned archive and portable restore."""
from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from .project import directory, layout, read_json, settings, write_json

MANIFEST = "manifest.sha256.json"


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def scan(base, *, archive=False):
    if archive:
        for rel in ("project.yaml", "source", "plan", "audio", "visuals/final", "deliverables"):
            if not (base / rel).exists():
                raise ValueError(f"归档缺少 {rel}")
        if not (base / "audio").is_dir():
            raise ValueError("归档缺少配音目录")
    contents = {}
    for file in sorted(base.rglob("*")):
        rel = file.relative_to(base)
        if file.is_symlink():
            raise ValueError(f"项目归档只接收实体文件：{file}")
        if file.is_file() and rel.as_posix() != MANIFEST:
            contents[rel.as_posix()] = {"bytes": file.stat().st_size, "sha256": checksum(file)}
    return contents


def check(path):
    manifest = read_json(path / MANIFEST)
    if manifest["files"] != scan(path, archive=True):
        raise ValueError(f"归档校验失败：{path}")
    return manifest


def copy_checked(source, target):
    if Path(source).is_symlink():
        raise ValueError(f"归档只接收实体文件：{source}")
    copied = shutil.copy2(source, target)
    if checksum(Path(source)) != checksum(Path(copied)):
        raise ValueError(f"归档复制校验失败：{source}")
    return copied


def filtered_copy(project, target):
    target.mkdir()
    copy_checked(project / "project.yaml", target / "project.yaml")
    for part in ("source", "plan", "deliverables"):
        shutil.copytree(project / part, target / part, symlinks=True, copy_function=copy_checked)
    visual = target / "visuals"
    visual.mkdir()
    shutil.copytree(project / "visuals" / "final", visual / "final", symlinks=True,
                    copy_function=copy_checked)
    for item in (project / "visuals").glob("credits.*"):
        copy_checked(item, visual / item.name)
    for lang in sorted((project / "audio").iterdir()):
        if not lang.is_dir():
            continue
        out = target / "audio" / lang.name
        for part, suffix in (("raw", ".mp3"), ("clean", ".wav")):
            src = lang / part
            if not src.is_dir():
                continue
            dst = out / part
            dst.mkdir(parents=True)
            for take in sorted(src.glob(f"S*{suffix}")):
                copy_checked(take, dst / take.name)


def publish(project, target=None):
    config = settings()
    if target is None:
        raw_target = config.get("archive")
        if not raw_target:
            raise ValueError("未配置 archive 目录（settings.yaml 的 archive 或传入 --root）")
        target = Path(os.path.expanduser(str(raw_target)))
        raw_mount = config.get("archive_mount")
        if raw_mount:
            mount = Path(os.path.expanduser(str(raw_mount)))
            if not mount.is_mount():
                raise ValueError(f"归档挂载点未就绪：{mount}")
    if not target.is_dir():
        raise ValueError(f"归档根目录不存在：{target}")
    if not any((project / "deliverables").glob("*.mp4")):
        raise ValueError("请先生成并校验成片")
    parent = target / "Projects" / project.name
    parent.mkdir(parents=True, exist_ok=True)
    (target / "Assets").mkdir(exist_ok=True)
    policy = target / "README.md"
    if not policy.exists():
        content = (
            "# EssayVideoStudio Archive\n\n"
            "Projects/<项目ID>/vNNN 保存定稿。通过 videoctl archive 归档，"
            "使用 verify-archive 校验、restore 恢复。发布文件在每个版本的 deliverables/。\n\n"
            "Assets/<素材ID>/ 用来长期保存可复用原件和 asset.json。"
            "asset.json 记录 title、creator、license、source。\n"
        )
        with policy.open("x", encoding="utf-8") as output:
            output.write(content)
    with TemporaryDirectory(prefix=".incoming-", dir=parent) as staging:
        candidate = Path(staging) / "payload"
        filtered_copy(project, candidate)
        files = scan(candidate, archive=True)
        versions = sorted((d for d in parent.iterdir()
                           if d.is_dir() and d.name[1:].isdigit() and d.name.startswith("v")),
                          key=lambda d: int(d.name[1:]))
        if versions and read_json(versions[-1] / MANIFEST)["files"] == files:
            check(versions[-1])
            print(f"ARCHIVE_CURRENT {versions[-1]}")
            return versions[-1]
        version = int(versions[-1].name[1:]) + 1 if versions else 1
        destination = parent / f"v{version:03d}"
        write_json(candidate / MANIFEST, {"schema": 1, "project": project.name, "files": files})
        check(candidate)
        if destination.exists():
            raise ValueError(f"归档版本已存在：{destination}")
        os.rename(candidate, destination)
    print(f"ARCHIVED {destination}")
    return destination


def restore(path, identifier=None):
    manifest = check(path)
    dest = directory(identifier or manifest["project"])
    if dest.exists():
        raise ValueError(f"目标项目已存在：{dest}，请使用新的 --id")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".restore-", dir=dest.parent) as staging:
        tmp = Path(staging) / dest.name
        shutil.copytree(path, tmp)
        check(tmp)
        (tmp / MANIFEST).rename(tmp / "RESTORE-SOURCE.json")
        layout(tmp)
        tmp.rename(dest)
    print(f"RESTORED {dest}")
    return dest
