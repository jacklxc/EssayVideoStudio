"""图库检索源。统一返回契约:

    {source, provider, title, creator, license, license_url, landing,
     url, thumb, thumb2, w, h}

新增源：写一个函数并在 SOURCES 注册即可（例如 Pexels/Unsplash 需要 API key 时）。
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

UA = {"User-Agent": "essay-video-pipeline/1.0 (personal project)"}


def http_json(url: str, timeout: int = 25, headers: dict | None = None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def small_variant(url: str) -> str:
    """Flickr: 大尺寸后缀换 _b(1024px)，候选图下载快"""
    m = re.match(r"(https://live\.staticflickr\.com/[^/]+/[^_]+)_[a-z0-9]+\.jpg$", url)
    return (m.group(1) + "_b.jpg") if m else url


def download(urls, dest, timeout: int = 60) -> bool:
    """按顺序尝试多个 URL；429/424 重试一次；Flickr 加 Referer"""
    if isinstance(urls, str):
        urls = [urls]
    for url in urls:
        if not url:
            continue
        for attempt in (1, 2):
            try:
                headers = dict(UA)
                if "flickr" in url:
                    headers["Referer"] = "https://www.flickr.com/"
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    data = r.read()
                if len(data) < 8000:
                    break
                dest.write_bytes(data)
                return True
            except urllib.error.HTTPError as e:
                if e.code in (429, 424, 503) and attempt == 1:
                    time.sleep(2.5)
                    continue
                break
            except Exception:
                break
    return False


# ---------------------------------------------------------------- openverse
def openverse(q: str, n: int) -> list[dict]:
    """Openverse 聚合(CC 商业可用)。多词是 AND 关系，检索词保持 2-3 个。"""
    def _q(query):
        params = {"q": query, "license_type": "commercial", "size": "large",
                  "orientation": "landscape", "page_size": str(min(n * 3, 20))}
        url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(params)
        try:
            return http_json(url).get("results") or []
        except Exception as e:
            print(f"    ! openverse({query}): {e}")
            return []

    res = _q(q)
    if not res:  # 降级：逐步去掉末尾的词
        words = q.split()
        for k in range(len(words) - 1, 1, -1):
            res = _q(" ".join(words[:k]))
            if res:
                print(f"    (fallback: {' '.join(words[:k])})")
                break

    out = []
    for it in res:
        w, h = it.get("width") or 0, it.get("height") or 0
        if w and h and (h / max(w, 1)) > 0.75:
            continue
        out.append({
            "source": "openverse", "provider": it.get("source", ""),
            "title": (it.get("title") or "")[:120],
            "creator": it.get("creator") or "",
            "license": (it.get("license") or "").upper() +
                       (" " + it.get("license_version", "") if it.get("license_version") else ""),
            "license_url": it.get("license_url") or "",
            "landing": it.get("foreign_landing_url") or "",
            "url": it.get("url") or "",
            "thumb": small_variant(it.get("url") or ""),
            "thumb2": f"https://api.openverse.org/v1/images/{it['id']}/thumb/" if it.get("id") else "",
            "w": w, "h": h,
        })
    return out


# ---------------------------------------------------------------- wikimedia
def wikimedia(q: str, n: int) -> list[dict]:
    """Wikimedia Commons：intitle 严格匹配优先，无结果退回全文检索"""
    def _search(srch):
        params = {"action": "query", "generator": "search", "gsrsearch": srch, "gsrnamespace": "6",
                  "gsrlimit": str(min(n * 4, 40)), "prop": "imageinfo",
                  "iiprop": "url|size|extmetadata", "iiurlwidth": "1280", "format": "json"}
        url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
        try:
            return (http_json(url).get("query") or {}).get("pages") or {}
        except Exception as e:
            print(f"    ! wikimedia({srch}): {e}")
            return {}

    words = [w for w in q.split() if len(w) > 2][:3]
    pages = {}
    for attempt in (" ".join(f"intitle:{w}" for w in words),
                    " ".join(f"intitle:{w}" for w in words[:2]), q):
        if attempt:
            pages = _search(attempt)
            if pages:
                break

    out = []
    for _, p in pages.items():
        ii = (p.get("imageinfo") or [{}])[0]
        w, h = ii.get("width") or 0, ii.get("height") or 0
        if not w or not h or (h / max(w, 1)) > 0.75 or w < 1400:
            continue
        if re.search(r"\.(svg|gif|tif|tiff|pdf)$", ii.get("url") or "", re.I):
            continue
        md = ii.get("extmetadata") or {}

        def mv(k):
            v = (md.get(k) or {}).get("value") or ""
            return re.sub(r"<[^>]+>", "", str(v)).strip()

        out.append({
            "source": "wikimedia", "provider": "commons",
            "title": (p.get("title") or "").replace("File:", "")[:120],
            "creator": mv("Artist")[:80],
            "license": mv("LicenseShortName") or "PD/CC",
            "license_url": mv("LicenseUrl"),
            "landing": ii.get("descriptionurl") or "",
            "url": ii.get("url") or "",
            "thumb": ii.get("thumburl") or ii.get("url") or "",
            "thumb2": "",
            "w": w, "h": h,
        })
    return out


def _secret(*names: str) -> str:
    """从环境变量或项目根目录 .env 取 key"""
    import os
    from pathlib import Path
    for n in names:
        v = os.environ.get(n, "").strip()
        if v:
            return v
    root = Path(os.environ.get("ESSAY_VIDEO_ROOT") or Path(__file__).resolve().parents[2]).expanduser()
    for env in (root / ".env", Path.cwd() / ".env"):
        if env.is_file():
            for line in env.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                if k.strip() in names and v.strip():
                    return v.strip().strip('"').strip("'")
    return ""


# ---------------------------------------------------------------- pexels
def pexels(q: str, n: int) -> list[dict]:
    """Pexels 专业图库（需免费 key，放 PEXELS_API_KEY）。许可：免费商用、建议署名。"""
    key = _secret("PEXELS_API_KEY")
    if not key:
        print("    (pexels 未配置 PEXELS_API_KEY，跳过)")
        return []
    params = {"query": q, "per_page": str(min(n * 3, 40)), "orientation": "landscape", "size": "large"}
    url = "https://api.pexels.com/v1/search?" + urllib.parse.urlencode(params)
    try:
        data = http_json(url, headers={"Authorization": key})
    except Exception as e:
        print(f"    ! pexels({q}): {e}")
        return []
    out = []
    for p in data.get("photos", []):
        src = p.get("src") or {}
        out.append({
            "source": "pexels", "provider": "pexels",
            "title": (p.get("alt") or q)[:120],
            "creator": p.get("photographer") or "",
            "license": "Pexels License",
            "license_url": "https://www.pexels.com/license/",
            "landing": p.get("url") or "",
            "url": src.get("original") or src.get("large2x") or "",
            "thumb": src.get("medium") or src.get("large") or "",
            "thumb2": "",
            "w": p.get("width") or 0, "h": p.get("height") or 0,
        })
    return out


# ---------------------------------------------------------------- pixabay
def pixabay(q: str, n: int) -> list[dict]:
    """Pixabay（需免费 key，放 PIXABAY_API_KEY）。许可：Pixabay License（免费商用）。"""
    key = _secret("PIXABAY_API_KEY")
    if not key:
        print("    (pixabay 未配置 PIXABAY_API_KEY，跳过)")
        return []
    params = {"key": key, "q": q, "image_type": "photo", "orientation": "horizontal",
              "per_page": str(min(n * 3, 40)), "safesearch": "true", "order": "popular"}
    url = "https://pixabay.com/api/?" + urllib.parse.urlencode(params)
    try:
        data = http_json(url)
    except Exception as e:
        print(f"    ! pixabay({q}): {e}")
        return []
    out = []
    for p in data.get("hits", []):
        out.append({
            "source": "pixabay", "provider": "pixabay",
            "title": (p.get("tags") or q)[:120],
            "creator": p.get("user") or "",
            "license": "Pixabay License",
            "license_url": "https://pixabay.com/service/license-summary/",
            "landing": p.get("pageURL") or "",
            "url": p.get("largeImageURL") or "",
            "thumb": p.get("webformatURL") or "",
            "thumb2": "",
            "w": p.get("imageWidth") or 0, "h": p.get("imageHeight") or 0,
        })
    return out


# --------------------------------------------------- openverse(专业图库子集)
PRO_STOCK_SOURCES = ("stocksnap", "rawpixel")


def openverse_stock(q: str, n: int) -> list[dict]:
    """Openverse 里只取专业 CC0 图库（StockSnap/Rawpixel），质量远好于全库"""
    out = []
    for src in PRO_STOCK_SOURCES:
        params = {"q": q, "license_type": "commercial", "size": "large",
                  "orientation": "landscape", "page_size": str(min(n * 2, 20)), "source": src}
        url = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(params)
        try:
            res = http_json(url).get("results") or []
        except Exception as e:
            print(f"    ! openverse_stock({src}/{q}): {e}")
            continue
        for it in res:
            w, h = it.get("width") or 0, it.get("height") or 0
            if w and h and (h / max(w, 1)) > 0.75:
                continue
            out.append({
                "source": "openverse", "provider": src,
                "title": (it.get("title") or "")[:120],
                "creator": it.get("creator") or "",
                "license": (it.get("license") or "").upper() +
                           (" " + it.get("license_version", "") if it.get("license_version") else ""),
                "license_url": it.get("license_url") or "",
                "landing": it.get("foreign_landing_url") or "",
                "url": it.get("url") or "",
                "thumb": it.get("thumbnail") or small_variant(it.get("url") or ""),
                "thumb2": "",
                "w": w, "h": h,
            })
    return out


# ---------------------------------------------------------------- 档案库
def nasa(q: str, n: int) -> list[dict]:
    """NASA 影像库（公共领域）"""
    params = {"q": q, "media_type": "image", "page_size": str(min(n * 2, 30))}
    url = "https://images-api.nasa.gov/search?" + urllib.parse.urlencode(params)
    try:
        data = http_json(url)
    except Exception as e:
        print(f"    ! nasa({q}): {e}")
        return []
    out = []
    for it in (data.get("collection") or {}).get("items", [])[:n]:
        d = (it.get("data") or [{}])[0]
        links = it.get("links") or [{}]
        thumb = links[0].get("href", "")
        out.append({
            "source": "nasa", "provider": "nasa", "kind": "archive",
            "title": (d.get("title") or "")[:120],
            "creator": d.get("photographer") or d.get("center") or "NASA",
            "license": "Public Domain (NASA)",
            "license_url": "https://www.nasa.gov/nasa-brand-center/images-and-media/",
            "landing": f"https://images.nasa.gov/details-{d.get('nasa_id','')}",
            "url": thumb, "thumb": thumb, "thumb2": "",
            "w": 0, "h": 0,
        })
    return out


def loc(q: str, n: int) -> list[dict]:
    """美国国会图书馆照片档案（多为公共领域）"""
    params = {"q": q, "fo": "json", "c": str(min(n * 2, 40))}
    url = "https://www.loc.gov/photos/?" + urllib.parse.urlencode(params)
    try:
        data = http_json(url)
    except Exception as e:
        print(f"    ! loc({q}): {e}")
        return []
    out = []
    for r in (data.get("results") or [])[:n]:
        img = (r.get("image_url") or [""])
        img = img[-1] if isinstance(img, list) and img else (img if isinstance(img, str) else "")
        if not img:
            continue
        out.append({
            "source": "loc", "provider": "loc", "kind": "archive",
            "title": (r.get("title") or "")[:120],
            "creator": "Library of Congress",
            "license": "Public Domain / No known restrictions",
            "license_url": "https://www.loc.gov/legal/",
            "landing": r.get("id") or r.get("url") or "",
            "url": img, "thumb": img, "thumb2": "",
            "w": 0, "h": 0,
        })
    return out


def met(q: str, n: int) -> list[dict]:
    """大都会博物馆开放藏品（公共领域）"""
    url = ("https://collectionapi.metmuseum.org/public/collection/v1.1/search?"
           + urllib.parse.urlencode({"q": q, "hasImages": "true"}))
    try:
        ids = (http_json(url).get("objectIDs") or [])[: max(n * 2, 6)]
    except Exception as e:
        print(f"    ! met({q}): {e}")
        return []
    out = []
    for oid in ids[:n]:
        try:
            o = http_json(f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{oid}")
        except Exception:
            continue
        if not o.get("isPublicDomain") or not o.get("primaryImage"):
            continue
        out.append({
            "source": "met", "provider": "met", "kind": "archive",
            "title": (o.get("title") or "")[:120],
            "creator": o.get("artistDisplayName") or "The Met",
            "license": "Public Domain (CC0)",
            "license_url": "https://www.metmuseum.org/about-the-met/policies-and-documents/open-access",
            "landing": o.get("objectURL") or "",
            "url": o["primaryImage"], "thumb": o.get("primaryImageSmall") or o["primaryImage"], "thumb2": "",
            "w": 0, "h": 0,
        })
    return out


SOURCES = {"openverse": openverse, "openverse_stock": openverse_stock,
           "wikimedia": wikimedia, "pexels": pexels, "pixabay": pixabay,
           "nasa": nasa, "loc": loc, "met": met}


DEFAULT_KIND = {"openverse": "stock", "openverse_stock": "stock", "wikimedia": "archive",
                "pexels": "stock", "pixabay": "stock", "nasa": "archive", "loc": "archive", "met": "archive"}


def search(query: str, n: int, enabled: list[str] | None = None) -> list[dict]:
    """在启用的源里搜索，返回合并结果（每条带 kind: stock/archive）"""
    out: list[dict] = []
    for name, fn in SOURCES.items():
        if enabled and name not in enabled:
            continue
        try:
            res = fn(query, n)
        except Exception as e:
            print(f"    ! {name} 失败: {e}")
            res = []
        for it in res:
            it.setdefault("kind", DEFAULT_KIND.get(name, "stock"))
        print(f"    {name}: {len(res)}")
        out.extend(res)
    return out
