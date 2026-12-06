"""生成候选图对比页（HTML，浏览器里挑图）"""
from __future__ import annotations

import json

from . import quality
from .config import Project


def build_index(proj: Project) -> str:
    min_b = int(proj.get("images", {}).get("min_brightness", 45))
    min_s = float(proj.get("images", {}).get("min_sharpness", 8.0))
    blocks = []
    total = 0
    for sc in proj.scenes:
        d = proj.candidates_dir / sc.id
        mp = d / "meta.json"
        if not mp.exists():
            continue
        items = json.loads(mp.read_text())
        if not items:
            continue
        items.sort(key=lambda x: (x.get("vlm_score", -1), quality.usable(x, min_b, min_s), x.get("sharpness", 0)),
                   reverse=True)
        ok_n = sum(1 for i in items if quality.usable(i, min_b, min_s))
        total += len(items)
        cards = []
        for it in items:
            rel = f"{sc.id}/{it['file']}"
            ok = quality.usable(it, min_b, min_s)
            border = "border:2px solid #444" if ok else "border:2px solid #b33;opacity:.7"
            flag = "" if ok else ' <span style="color:#f77">⚠偏暗/糊</span>'
            cards.append(f"""
<figure style="margin:6px;width:420px;display:inline-block;vertical-align:top">
 <a href="{rel}" target="_blank"><img src="{rel}" style="width:420px;height:236px;object-fit:cover;border-radius:6px;{border}"></a>
 <figcaption style="font:12px/1.45 sans-serif;color:#ccc">
  <b>{it['file']}</b>{flag}<br>
  亮{it.get('brightness',-1)} 对{it.get('contrast',-1)} 锐{it.get('sharpness',-1)} 彩{it.get('colorful',-1)} ·
  {it['w']}×{it['h']} · {it['license']}<br>
  {(it.get('title') or '')[:60]}<br>
  {it['creator'][:48]} · {it['provider']} · <a href="{it['landing']}" target="_blank" style="color:#8ab4f8">source</a>
 </figcaption>
</figure>""")
        note = f" — {sc.note}" if sc.note else ""
        blocks.append(f"<h2 style='color:#eee;font:16px sans-serif;margin:26px 0 4px'>{sc.id}{note} "
                      f"<span style='color:#888;font:12px'>({len(items)} 张, 可用 {ok_n})</span></h2>{''.join(cards)}")

    html = f"""<!doctype html><meta charset="utf-8"><title>{proj.name} 候选图挑选</title>
<body style="background:#161616;margin:24px">
<h1 style="color:#eee;font:20px sans-serif">{proj.name} — 候选图挑选（共 {total} 张）</h1>
<p style="color:#999;font:13px sans-serif">
排序 = 可用性 + 清晰度；红框 = 偏暗/糊，基本别选。点图看原图。<br>
挑好后回终端：<code style="color:#8f8">python3 -m pipeline pick --project {proj.dir} s01=wm_ab12cd.jpg,s01=...</code>
（多图用逗号：s03=ov_1.jpg,wm_2.jpg）
</p>
{''.join(blocks)}
</body>"""
    out = proj.candidates_dir / "index.html"
    out.write_text(html, encoding="utf-8")
    print(f"审图页 -> {out}")
    return str(out)
