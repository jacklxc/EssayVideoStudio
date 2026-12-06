"""批量抓候选图（增量、可重复跑）"""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import quality, sources
from .config import Project


def fetch_scene(proj: Project, scene_id: str, per_source: int | None = None) -> int:
    sc = proj.scene(scene_id)
    if sc is None:
        raise SystemExit(f"场景 {scene_id} 不存在")
    if not sc.queries:
        print(f"  [{scene_id}] 没有检索词，跳过")
        return 0

    per = per_source or int(proj.get("fetch", {}).get("per_source", 6))
    enabled = [k for k, v in (proj.get("sources") or {}).items() if v]
    outdir = proj.candidates_dir / scene_id
    outdir.mkdir(parents=True, exist_ok=True)
    mpath = outdir / "meta.json"

    meta = json.loads(mpath.read_text()) if mpath.exists() else []
    for m in meta:  # 老条目补指标
        if "sharpness" not in m and (outdir / m["file"]).exists():
            m.update(quality.metrics(outdir / m["file"]))
    have = {m["url"] for m in meta}
    seen: set[str] = set()
    items = []

    for q in sc.queries:
        print(f"  [{scene_id}] query: {q}")
        for it in sources.search(q, per, enabled):
            u = it.get("url")
            if not u or u in seen or u in have:
                continue
            seen.add(u)
            items.append(it)

    added = 0
    todo = []
    for it in items:
        src = "ov" if it["source"] == "openverse" else "wm"
        name = f"{src}_{hashlib.md5(it['url'].encode()).hexdigest()[:6]}.jpg"
        dest = outdir / name
        if not dest.exists():
            todo.append((it, name, dest))
        else:  # 文件已在但清单里没有（上次中断）-> 补登记
            it.update({"file": name, "scene": scene_id, **quality.metrics(dest)})
            meta.append(it)
            have.add(it["url"])
            added += 1

    if todo:
        print(f"    {len(todo)} 张待下载（并发 8）...")
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = {pool.submit(sources.download,
                                [it.get("thumb"), it.get("thumb2"), it.get("url")], dest): (it, name)
                    for it, name, dest in todo}
            for fut in as_completed(futs):
                it, name = futs[fut]
                try:
                    ok = fut.result()
                except Exception:
                    ok = False
                if not ok:
                    print(f"    ✗ {name}")
                    continue
                it.update({"file": name, "scene": scene_id, **quality.metrics(outdir / name)})
                meta.append(it)
                have.add(it["url"])
                added += 1
        print(f"    下载完成 {added}/{len(todo)}")

    # 近重复清理（只从清单里剔除，文件保留）
    dups = set(quality.find_duplicates(meta, proj.candidates_dir, scene_id))
    if dups:
        meta = [m for m in meta if m["file"] not in dups]
        print(f"    (去重剔除 {len(dups)} 张近重复)")

    mpath.write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print(f"  -> {scene_id}: +{added} 新增, 共 {len(meta)}")
    return added


def run(proj: Project, only: list[str] | None = None, per_source: int | None = None):
    targets = [s.id for s in proj.scenes if not only or s.id in only]
    total = 0
    for sid in targets:
        print(f"=== {sid} ===")
        total += fetch_scene(proj, sid, per_source)
    print(f"\n完成: {total} 张新候选，位于 {proj.candidates_dir}")
