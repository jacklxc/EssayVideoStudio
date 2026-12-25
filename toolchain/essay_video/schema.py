"""Typed storyboard contract, anti-overflow validators, and scene cache keys."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CardType = Literal[
    "TitleCard",
    "QuoteCard",
    "TwoColumnCompare",
    "BulletList",
    "StatChart",
    "ImageBackdrop",
    "BigNumberCard",
    "QuadrantChart",
    "FlowDiagram",
]
BgMode = Literal["solid", "video_loop", "image"]

# Card types that render structured visual/infographic motion automatically
INFOGRAPHIC_CARD_TYPES = {
    "TwoColumnCompare",
    "BulletList",
    "StatChart",
    "BigNumberCard",
    "QuadrantChart",
    "FlowDiagram",
}

# Physical anti-overflow limits (per card, per Gemini 4 Neon architecture spec)
CARD_LIMITS: dict[str, dict[str, int]] = {
    "zh": {"primary_chars": 30, "bullet_items": 4, "bullet_chars": 18, "title_chars": 24},
    "en": {"primary_words": 20, "bullet_items": 4, "bullet_words": 10, "title_words": 12},
    "ja": {"primary_chars": 35, "bullet_items": 4, "bullet_chars": 22, "title_chars": 28},
}

DEFAULT_MAX_NEW_LOOPS = 5


def count_text_units(text: str, lang: str) -> int:
    """Count words for English, or non-whitespace characters for CJK."""
    clean = " ".join(str(text or "").split())
    if not clean:
        return 0
    if lang == "en":
        return len(re.findall(r"\S+", clean))
    return len(re.sub(r"\s+", "", clean))


def limit_for(lang: str, field: str) -> int:
    rules = CARD_LIMITS.get(lang, CARD_LIMITS["en"])
    if lang == "en":
        key = {
            "primary": "primary_words",
            "bullet": "bullet_words",
            "title": "title_words",
        }.get(field, field)
    else:
        key = {
            "primary": "primary_chars",
            "bullet": "bullet_chars",
            "title": "title_chars",
        }.get(field, field)
    return int(rules.get(key, 30))


def check_text_budget(text: str, lang: str, *, field: str = "primary") -> tuple[bool, int, int]:
    """Return (within_budget, actual_units, limit_units)."""
    limit = limit_for(lang, field)
    used = count_text_units(text, lang)
    return used <= limit, used, limit


class ChartBar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(..., min_length=1, max_length=48)
    value: float
    unit: str = ""
    highlight: bool = False


class BigStatItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str = Field(..., min_length=1, max_length=16)
    unit: str = Field(default="", max_length=16)
    label: str = Field(..., min_length=1, max_length=32)
    sublabel: str = Field(default="", max_length=48)
    highlight: bool = False


class QuadrantPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(..., min_length=1, max_length=32)
    x: float = Field(..., ge=-1.0, le=1.0)
    y: float = Field(..., ge=-1.0, le=1.0)
    note: str = Field(default="", max_length=48)
    highlight: bool = False


class QuadrantData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x_left: str = Field(default="", max_length=24)
    x_right: str = Field(default="", max_length=24)
    y_top: str = Field(default="", max_length=24)
    y_bottom: str = Field(default="", max_length=24)
    corners: list[str] = Field(default_factory=list)
    points: list[QuadrantPoint] = Field(default_factory=list)


class FlowStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(..., min_length=1, max_length=28)
    detail: str = Field(default="", max_length=48)
    highlight: bool = False


class TitleBeat(BaseModel):
    model_config = ConfigDict(extra="allow")

    at_s: float | None = Field(default=None, ge=0.0)
    kicker: str = ""
    headline: str = ""
    caption: str = ""
    secondary_headline: str = ""
    tone: Literal["accent", "danger"] = "accent"


class LocalizedCardContent(BaseModel):
    """Per-language display payload for a single Remotion scene card."""

    model_config = ConfigDict(extra="allow")

    kicker: str = ""
    headline: str = ""
    quote: str = ""
    attribution: str = ""
    highlight_terms: list[str] = Field(default_factory=list)
    left_title: str = ""
    left_items: list[str] = Field(default_factory=list)
    right_title: str = ""
    right_items: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)
    chart_title: str = ""
    chart_bars: list[ChartBar] = Field(default_factory=list)
    stats: list[BigStatItem] = Field(default_factory=list)
    quadrant: QuadrantData | None = None
    flow_steps: list[FlowStep] = Field(default_factory=list)
    max_duration_s: float | None = None
    caption: str = ""
    secondary_headline: str = ""
    beat2_kicker: str = ""
    beat2_headline: str = ""
    beat2_caption: str = ""
    beats: list[TitleBeat] = Field(default_factory=list)


class SceneCard(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: CardType = "QuoteCard"
    # Mapping lang -> LocalizedCardContent (or single shared dict)
    content: dict[str, LocalizedCardContent] = Field(default_factory=dict)


class SceneSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str = Field(..., pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    text: dict[str, str]
    queries: list[str] = Field(default_factory=list)
    note: str = ""
    chapter: str = ""
    bg_mode: BgMode = "solid"
    loop_tag: str = ""
    loop_prompt: str = ""
    loop_asset: str = ""
    generate_loop: bool = False
    card: SceneCard | None = None

    @model_validator(mode="after")
    def _validate_bg(self) -> "SceneSpec":
        if self.generate_loop and self.bg_mode != "video_loop":
            raise ValueError(f"{self.id}: generate_loop=True requires bg_mode='video_loop'")
        return self


class Storyboard(BaseModel):
    model_config = ConfigDict(extra="allow")

    master: str
    titles: dict[str, str]
    scenes: list[SceneSpec]
    theme: dict[str, Any] = Field(default_factory=dict)


def validate_card_budgets(
    storyboard: Storyboard,
    *,
    strict: bool = True,
) -> list[str]:
    """Validate anti-overflow budgets on every scene card across all languages."""
    violations: list[str] = []
    for sc in storyboard.scenes:
        if sc.card is None:
            continue
        for lang, c in sc.card.content.items():
            primary = c.quote or c.headline
            if primary:
                ok, used, cap = check_text_budget(primary, lang, field="primary")
                if not ok:
                    violations.append(
                        f"{sc.id}/{lang} ({sc.card.type}) primary text {used} > limit {cap}: {primary[:40]!r}"
                    )
            for col_name, items in (
                ("bullets", c.bullets),
                ("left_items", c.left_items),
                ("right_items", c.right_items),
            ):
                max_items = CARD_LIMITS.get(lang, CARD_LIMITS["en"])["bullet_items"]
                if len(items) > max_items:
                    violations.append(
                        f"{sc.id}/{lang} {col_name} count {len(items)} > {max_items}"
                    )
                for item in items:
                    ok, used, cap = check_text_budget(item, lang, field="bullet")
                    if not ok:
                        violations.append(
                            f"{sc.id}/{lang} {col_name} item {used} > limit {cap}: {item[:30]!r}"
                        )
            if len(c.stats) > 3:
                violations.append(f"{sc.id}/{lang} stats count {len(c.stats)} > 3")
            if len(c.flow_steps) > 5:
                violations.append(f"{sc.id}/{lang} flow_steps count {len(c.flow_steps)} > 5")
            if c.quadrant is not None:
                if len(c.quadrant.corners) not in (0, 4):
                    violations.append(
                        f"{sc.id}/{lang} quadrant.corners must have 0 or 4 items"
                    )
                if len(c.quadrant.points) > 6:
                    violations.append(
                        f"{sc.id}/{lang} quadrant.points count {len(c.quadrant.points)} > 6"
                    )
    if strict and violations:
        raise ValueError("Card overflow violations:\n  " + "\n  ".join(violations))
    return violations


def validate_loop_budget(
    storyboard: Storyboard,
    *,
    max_new_loops: int = DEFAULT_MAX_NEW_LOOPS,
    strict: bool = True,
) -> int:
    """Count newly triggered video_loop generations and enforce episode cap."""
    new_count = sum(
        1 for sc in storyboard.scenes if sc.bg_mode == "video_loop" and sc.generate_loop
    )
    if strict and new_count > max_new_loops:
        raise ValueError(
            f"Episode requests {new_count} new video_loop generations, exceeding cap {max_new_loops}. "
            "Reuse existing assets/loops/ entries or set bg_mode='solid'."
        )
    return new_count


def validate_storyboard(
    raw: dict[str, Any],
    *,
    max_new_loops: int = DEFAULT_MAX_NEW_LOOPS,
    strict_overflow: bool = True,
) -> Storyboard:
    """Parse and validate a storyboard dict against schema, overflow, and loop caps."""
    sb = Storyboard.model_validate(raw)
    validate_card_budgets(sb, strict=strict_overflow)
    validate_loop_budget(sb, max_new_loops=max_new_loops, strict=True)
    return sb


def scene_content_hash(
    *,
    scene_id: str,
    lang: str,
    duration_frames: int,
    fps: int,
    width: int,
    height: int,
    card_type: str,
    card_payload: dict[str, Any],
    bg_mode: str,
    bg_assets: list[str],
    cues: list[dict[str, Any]],
    theme: dict[str, Any],
    chapter: str = "",
) -> str:
    """Deterministic 12-char SHA256 cache key for per-scene Remotion rendering."""
    blob = json.dumps(
        {
            "v": 3,
            "scene_id": scene_id,
            "lang": lang,
            "duration_frames": duration_frames,
            "fps": fps,
            "width": width,
            "height": height,
            "card_type": card_type,
            "card_payload": card_payload,
            "chapter": chapter,
            "bg_mode": bg_mode,
            "bg_assets": bg_assets,
            "cues": cues,
            "theme": theme,
        },
        ensure_ascii=False,
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:12]
