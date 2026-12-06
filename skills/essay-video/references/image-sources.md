# 图源接口与坑（免 key 优先）

所有源统一返回：`{source, provider, kind, title, creator, license, license_url, landing, url,
thumb, thumb2, w, h}`；`kind` ∈ `stock` | `archive`。新增源只需写一个函数并注册。

## Openverse（聚合）

```
GET https://api.openverse.org/v1/images/?q=&license_type=commercial&size=large
    &orientation=landscape&page_size=20&source=<provider>
```

- 无需 key；多词是 **AND**，4 个词常常 0 结果 → 降级重试（逐步去词）。
- `source=stocksnap` / `source=rawpixel` 是专业 CC0 图库，质量远高于全库（全库以 Flickr 业余照、
  Wikimedia 档案为主，做商业视频观感差）。
- `source=pxhere` 返回 400；`source=flickr` 配 `license_type=commercial` 常返回 0。
- 缩略图 `/v1/images/<id>/thumb/` 常 424/429，不可依赖；用原图或 Flickr 的 `_b.jpg`。
- 字段：`url`(原图) `thumbnail` `foreign_landing_url` `creator` `license`+`license_version`。

## Wikimedia Commons

```
GET https://commons.wikimedia.org/w/api.php?action=query&generator=search
    &gsrsearch=<intitle:word ...>&gsrnamespace=6&gsrlimit=40
    &prop=imageinfo&iiprop=url|size|extmetadata&iiurlwidth=1280&format=json
```

- 免 key；全文检索噪声极大，`intitle:` 严格匹配优先，无结果再退回全文。
- 过滤竖图（h/w > 0.75）与 svg/gif/tif/pdf；`extmetadata` 里 `Artist`/`LicenseShortName`
  带 HTML 标签，需 strip。

## NASA Images（公共领域）

```
GET https://images-api.nasa.gov/search?q=&media_type=image&page_size=30
```

- 无需 key，直接可用；结果 `collection.items[].links[0].href` 是缩略图 URL。
- 适合航天/地球/历史任务影像，做慢速 Ken Burns 很好看。

## Library of Congress

```
GET https://www.loc.gov/photos/?q=&fo=json&c=40
```

- 无需 key；`results[].image_url` 是 list，取最后一项（最大尺寸）。
- 20 世纪新闻/城市/工业档案，多为公共领域。

## The Met Open Access

```
GET https://collectionapi.metmuseum.org/public/collection/v1.1/search?q=&hasImages=true
GET https://collectionapi.metmuseum.org/public/collection/v1/objects/<id>
```

- `/public/collection/v1/search` 已于 2026 退役（410 Gone），必须用 **v1.1**。
- 对象接口逐条查，只有 `isPublicDomain: true` 且 `primaryImage` 非空的能用；每次取 5 条以内。

## Pexels / Pixabay（需免费 key）

```
GET https://api.pexels.com/v1/search?query=&per_page=15&orientation=landscape   # Header: Authorization: <key>
GET https://pixabay.com/api/?key=&q=&image_type=photo&orientation=horizontal&per_page=20
```

- 质量最好、量大；key 放仓库根目录 `.env` 或环境变量（`PEXELS_API_KEY` / `PIXABAY_API_KEY`），不要提交进 Git。
- Pexels 会暂停新 key 发放，报到 403/空结果时先确认是 key 问题而不是代码问题。
- Pexels 许可：免费商用、建议署名；Pixabay 许可：免费商用、无需署名。
- `src.original` 可能很大，候选阶段用 `src.medium`。

## 不可用：搜索页抓取

`pexels.com/search/...` 返回 403（Cloudflare），`unsplash.com/s/photos/...` 返回 307。
不要在这上面浪费时间——走 API key，或用 `openverse_stock` 作为免 key 替代。

## 署名

`credits.json` 每条记 `scene / file / title / creator / license / license_url / landing / provider`，
同步导出 `credits.md`。YouTube 简介与版权申诉都靠这份表。
