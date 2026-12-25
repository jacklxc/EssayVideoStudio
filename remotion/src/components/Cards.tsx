import React from "react";
import {
  AbsoluteFill,
  Img,
  OffthreadVideo,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import type { SceneProps, ThemeProps } from "../types";
import { FONT_STACKS, safeContainerStyle } from "../theme";

function resolveAsset(src: string): string {
  if (!src) return "";
  if (src.startsWith("http://") || src.startsWith("https://") || src.startsWith("data:")) {
    return src;
  }
  return staticFile(src.replace(/^\/+/, ""));
}

// Loop a background clip by its OWN duration: OffthreadVideo seeks by local
// frame time, so wrapping it in <Loop> of the whole scene duration would seek
// past the file end and freeze on the last frame until the scene cut. Each
// Sequence restarts local time at 0, so the clip replays seamlessly.
const BgVideoLoop: React.FC<{
  src: string;
  durationInFrames: number;
  loopFrames?: number;
  baseFrame?: number;
  style: React.CSSProperties;
}> = ({ src, durationInFrames, loopFrames, baseFrame = 0, style }) => {
  const video = <OffthreadVideo src={src} muted style={style} />;
  if (!loopFrames || loopFrames <= 0 || loopFrames >= durationInFrames) {
    // Even single-playback needs the baseFrame Sequence: slots after the first
    // sit at absolute composition frames, and a bare OffthreadVideo would seek
    // by that absolute time instead of slot-local time.
    return (
      <Sequence from={baseFrame} durationInFrames={durationInFrames}>
        {video}
      </Sequence>
    );
  }
  const reps = Math.ceil(durationInFrames / loopFrames);
  return (
    <>
      {Array.from({ length: reps }).map((_, i) => (
        <Sequence
          key={i}
          from={baseFrame + i * loopFrames}
          durationInFrames={Math.min(loopFrames, durationInFrames - i * loopFrames)}
        >
          {video}
        </Sequence>
      ))}
    </>
  );
};

function renderHighlightedText(
  text: string,
  terms: string[] = [],
  accent: string,
): React.ReactNode {
  const safeTerms = Array.isArray(terms) ? terms : [];
  if (!safeTerms.length || !text) return text;
  const escaped = safeTerms
    .filter((t) => typeof t === "string" && t.trim().length > 0)
    .map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!escaped.length) return text;
  const re = new RegExp(`(${escaped.join("|")})`, "gi");
  const parts = text.split(re);
  return parts.map((part, idx) => {
    const hit = safeTerms.some((t) => t.toLowerCase() === part.toLowerCase());
    return hit ? (
      <span key={idx} style={{ color: accent, fontWeight: 700 }}>
        {part}
      </span>
    ) : (
      <React.Fragment key={idx}>{part}</React.Fragment>
    );
  });
}

export const BackdropLayer: React.FC<{
  scene: SceneProps;
  theme: ThemeProps;
}> = ({ scene, theme }) => {
  const frame = useCurrentFrame();
  const { durationInFrames, fps } = useVideoConfig();
  const src = resolveAsset(scene.bgSrc);

  // Subtle ambient gradient base (used for solid and as scrim fallback)
  const ambientGradient = `radial-gradient(circle at 20% 20%, ${theme.surface} 0%, ${theme.background} 72%)`;

  if (scene.bgMode === "video_loop") {
    const isProminent = scene.cardType === "ImageBackdrop";
    const slots = scene.bgSlots ?? [];
    const overlay = (
      <AbsoluteFill
        style={{
          background: isProminent
            ? "linear-gradient(180deg, rgba(11,14,20,0.04) 0%, rgba(11,14,20,0.36) 100%)"
            : "linear-gradient(180deg, rgba(11,14,20,0.10) 0%, rgba(11,14,20,0.28) 100%)",
        }}
      />
    );
    if (slots.length > 0) {
      // Slot-based: animation slot + image slots, sentence-aligned, crossfade on top.
      return (
        <AbsoluteFill style={{ backgroundColor: theme.background }}>
          {slots.map((slot, i) => {
            const s = resolveAsset(slot.src);
            if (!s) return null;
            const start = slot.startFrame;
            const dur = Math.max(1, slot.durFrames);
            const xf = Math.min(fps, Math.max(6, Math.round(dur * 0.3)));
            const end = start + dur;
            const isLast = i === slots.length - 1;
            // Proper crossfade: each slot fades IN at its start, holds, then fades
            // OUT at its end. Previously slots only faded IN and stayed at opacity
            // 1, so the previous image lingered at full opacity underneath the next
            // one -> that lingering was the ghosting (残影). Now the outgoing slot
            // dissolves out exactly as the incoming one fades in.
            let opacity;
            if (i === 0 && isLast) {
              opacity = 1;
            } else if (i === 0) {
              opacity = interpolate(frame, [end, end + xf], [1, 0], {
                extrapolateLeft: "clamp",
                extrapolateRight: "clamp",
              });
            } else if (isLast) {
              opacity = interpolate(frame, [start, start + xf], [0, 1], {
                extrapolateLeft: "clamp",
                extrapolateRight: "clamp",
              });
            } else {
              opacity = interpolate(
                frame,
                [start, start + xf, end, end + xf],
                [0, 1, 1, 0],
                { extrapolateLeft: "clamp", extrapolateRight: "clamp" },
              );
            }
            const scale = interpolate(frame, [start, start + dur], [1.0, 1.06], {
              extrapolateLeft: "clamp",
              extrapolateRight: "clamp",
            });
            return (
              <AbsoluteFill key={i} style={{ opacity }}>
                {slot.kind === "loop" ? (
                  <BgVideoLoop
                    src={s}
                    durationInFrames={dur}
                    loopFrames={slot.loopFrames ?? scene.bgLoopFrames}
                    baseFrame={start}
                    style={{
                      width: "100%",
                      height: "100%",
                      objectFit: "cover",
                      opacity: isProminent ? 0.88 : 0.85,
                    }}
                  />
                ) : (
                  <Img
                    src={s}
                    style={{
                      width: "100%",
                      height: "100%",
                      objectFit: "cover",
                      transform: `scale(${scale})`,
                      opacity: isProminent ? 0.88 : 0.85,
                    }}
                  />
                )}
              </AbsoluteFill>
            );
          })}
          {overlay}
        </AbsoluteFill>
      );
    }
    if (src) {
      // Fallback: no slots — legacy full-scene loop.
      return (
        <AbsoluteFill style={{ backgroundColor: theme.background }}>
          <BgVideoLoop
            src={src}
            durationInFrames={durationInFrames}
            loopFrames={scene.bgLoopFrames}
            style={{
              width: "100%",
              height: "100%",
              objectFit: "cover",
              opacity: isProminent ? 0.88 : 0.85,
            }}
          />
          {overlay}
        </AbsoluteFill>
      );
    }
    // no slots and no src — fall through to ambient gradient
  }

  if (scene.bgMode === "image") {
    const rawSrcs = scene.bgSrcs && scene.bgSrcs.length
      ? scene.bgSrcs
      : scene.bgSrc
        ? [scene.bgSrc]
        : [];
    const srcs = rawSrcs.map(resolveAsset).filter(Boolean);
    if (srcs.length > 0) {
      const N = srcs.length;
      const seg = durationInFrames / N;
      const xf = Math.min(fps, seg * 0.5);
      const isCardImage = scene.cardType === "ImageBackdrop";
      const baseOpacity = isCardImage ? 0.88 : 0.85;
      const scale = scene.motion
        ? interpolate(frame, [0, Math.max(1, durationInFrames - 1)], [1.0, 1.06], {
            extrapolateRight: "clamp",
          })
        : 1.0;
      return (
        <AbsoluteFill style={{ backgroundColor: theme.background }}>
          {srcs.map((s, i) => {
            // Proper crossfade: fade IN centered on this image's start, hold, then
            // fade OUT centered on the NEXT boundary, so the previous image never
            // lingers at full opacity underneath (that lingering = ghosting/残影).
            const inC = i * seg;
            const outC = (i + 1) * seg;
            let fade;
            if (i === 0 && N === 1) {
              fade = 1;
            } else if (i === 0) {
              fade = interpolate(frame, [outC - xf / 2, outC + xf / 2], [1, 0], {
                extrapolateLeft: "clamp",
                extrapolateRight: "clamp",
              });
            } else if (i === N - 1) {
              fade = interpolate(frame, [inC - xf / 2, inC + xf / 2], [0, 1], {
                extrapolateLeft: "clamp",
                extrapolateRight: "clamp",
              });
            } else {
              fade = interpolate(
                frame,
                [inC - xf / 2, inC + xf / 2, outC - xf / 2, outC + xf / 2],
                [0, 1, 1, 0],
                { extrapolateLeft: "clamp", extrapolateRight: "clamp" },
              );
            }
            return (
              <AbsoluteFill key={i} style={{ opacity: fade * baseOpacity }}>
                <Img
                  src={s}
                  style={{
                    width: "100%",
                    height: "100%",
                    objectFit: "cover",
                    transform: `scale(${scale})`,
                  }}
                />
              </AbsoluteFill>
            );
          })}
          <AbsoluteFill
            style={{
              background: isCardImage
                ? "linear-gradient(180deg, rgba(11,14,20,0.28) 0%, rgba(11,14,20,0.10) 45%, rgba(11,14,20,0.48) 100%)"
                : "linear-gradient(180deg, rgba(11,14,20,0.30) 0%, rgba(11,14,20,0.38) 55%, rgba(11,14,20,0.62) 100%)",
            }}
          />
        </AbsoluteFill>
      );
    }
  }

  return (
    <AbsoluteFill style={{ background: ambientGradient }}>
      <div
        style={{
          position: "absolute",
          inset: 0,
          backgroundImage:
            "radial-gradient(rgba(255,255,255,0.035) 1px, transparent 1px)",
          backgroundSize: "36px 36px",
        }}
      />
    </AbsoluteFill>
  );
};

// Compute staggered beat frame spacing so items reveal progressively across the
// scene (keeping the first 30s visually alive every ~3-4s while ensuring all
// items settle before the scene ends).
function beatStepFrames(durationInFrames: number, itemCount: number, fps: number): number {
  if (itemCount <= 1) return Math.max(1, fps);
  const usable = Math.max(fps, Math.floor(durationInFrames * 0.68));
  const raw = Math.floor(usable / itemCount);
  const minStep = Math.round(fps * 0.6);
  const maxStep = Math.round(fps * 4.5);
  return Math.max(minStep, Math.min(maxStep, raw));
}

// Bilingual secondary headline (scheme 2): small muted line under the main
// title, injected by remotion_render.py from `video.secondary_lang` content.
export const SecondaryHeadline: React.FC<{ scene: SceneProps; theme: ThemeProps }> = ({
  scene,
  theme,
}) => {
  const text = scene.card.secondary_headline;
  if (!text) return null;
  // Secondary line may be in any language (e.g. Chinese under an English
  // primary picture) — pick the font stack by script, not the render lang.
  const stack = /[\u3040-\u30ff]/.test(text)
    ? FONT_STACKS.ja
    : /[\u4e00-\u9fff]/.test(text)
      ? FONT_STACKS.zh
      : FONT_STACKS.en;
  return (
    <div
      style={{
        color: theme.muted,
        opacity: 0.62,
        fontSize: 19,
        lineHeight: 1.4,
        fontWeight: 600,
        fontFamily: stack,
      }}
    >
      {text}
    </div>
  );
};

export const TitleCard: React.FC<{ scene: SceneProps; theme: ThemeProps }> = ({
  scene,
  theme,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames, fps } = useVideoConfig();
  const enter = spring({ frame, fps, config: { damping: 18, stiffness: 120 } });
  const translateY = interpolate(enter, [0, 1], [18, 0]);
  const titleText = scene.card.headline || scene.card.quote;

  // Multi-beat mode: progressive beats prevent static 20-30s opening freezes.
  const rawBeats = scene.card.beats ?? [];
  if (rawBeats.length > 0) {
    const n = rawBeats.length;
    const starts = rawBeats.map((b, i) =>
      b.at_s != null
        ? Math.round(b.at_s * fps)
        : Math.round((durationInFrames * i) / n),
    );
    const xf = Math.max(8, Math.round(fps * 0.45));
    return (
      <div style={{ position: "relative", width: "100%", minHeight: 280 }}>
        {rawBeats.map((beat, i) => {
          const st = starts[i];
          const en = i < n - 1 ? starts[i + 1] : durationInFrames;
          const isFirst = i === 0;
          const isLast = i === n - 1;
          const fadeIn = isFirst
            ? spring({ frame, fps, config: { damping: 18, stiffness: 130 } })
            : interpolate(frame, [st, st + xf], [0, 1], {
                extrapolateLeft: "clamp",
                extrapolateRight: "clamp",
              });
          const fadeOut = isLast
            ? 1
            : interpolate(frame, [en - Math.round(xf * 0.6), en], [1, 0], {
                extrapolateLeft: "clamp",
                extrapolateRight: "clamp",
              });
          const opacity = fadeIn * fadeOut;
          if (opacity <= 0.01) return null;
          const ty = interpolate(fadeIn, [0, 1], [20, 0]);
          const accentColor = beat.tone === "danger" ? "#EF4444" : theme.accent;
          const barW = interpolate(Math.max(0, frame - st), [0, Math.round(fps * 0.6)], [0, 72], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          });
          const secText = beat.secondary_headline || (isFirst ? scene.card.secondary_headline : "");
          const secStack = /[\u3040-\u30ff]/.test(secText)
            ? FONT_STACKS.ja
            : /[\u4e00-\u9fff]/.test(secText)
              ? FONT_STACKS.zh
              : FONT_STACKS.en;
          return (
            <div
              key={i}
              style={{
                position: "absolute",
                inset: 0,
                opacity,
                transform: `translateY(${ty}px)`,
                display: "flex",
                flexDirection: "column",
                gap: 16,
                justifyContent: "center",
              }}
            >
              {(beat.kicker || scene.chapter) && (
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 12,
                    color: accentColor,
                    fontSize: 22,
                    fontWeight: 700,
                    letterSpacing: "0.08em",
                    textTransform: "uppercase",
                  }}
                >
                  <span
                    style={{
                      width: barW,
                      height: 4,
                      backgroundColor: accentColor,
                      borderRadius: 2,
                      display: "inline-block",
                    }}
                  />
                  <span>{beat.kicker || scene.chapter}</span>
                </div>
              )}
              <div
                style={{
                  color: beat.tone === "danger" ? "#FCA5A5" : theme.text,
                  fontSize: isFirst ? 56 : 52,
                  lineHeight: 1.24,
                  fontWeight: 800,
                  wordBreak: "break-word",
                }}
              >
                {renderHighlightedText(
                  beat.headline,
                  scene.card.highlight_terms,
                  accentColor,
                )}
              </div>
              {secText && (
                <div
                  style={{
                    color: theme.muted,
                    opacity: 0.72,
                    fontSize: 20,
                    lineHeight: 1.4,
                    fontWeight: 600,
                    fontFamily: secStack,
                  }}
                >
                  {secText}
                </div>
              )}
              {beat.caption && (
                <div style={{ color: theme.muted, fontSize: 25, lineHeight: 1.45 }}>
                  {beat.caption}
                </div>
              )}
              {/* Subtle step-progress dots so viewers feel forward momentum */}
              <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                {rawBeats.map((_, di) => (
                  <span
                    key={di}
                    style={{
                      width: di === i ? 28 : 8,
                      height: 6,
                      borderRadius: 3,
                      backgroundColor:
                        di === i ? accentColor : di < i ? "rgba(255,255,255,0.42)" : "rgba(255,255,255,0.16)",
                    }}
                  />
                ))}
              </div>
            </div>
          );
        })}
      </div>
    );
  }

  // Auto-fade long TitleCards (default 4.0s) so an English/title card never squats over a 30s intro
  const maxSec = scene.card.max_duration_s ?? (scene.bgMode === "solid" ? null : 4.0);
  let exitOpacity = 1;
  if (maxSec && durationInFrames > Math.round(maxSec * fps)) {
    const fadeStart = Math.max(Math.round(fps * 0.6), Math.round((maxSec - 0.5) * fps));
    const fadeEnd = Math.round(maxSec * fps);
    exitOpacity = interpolate(frame, [fadeStart, fadeEnd], [1, 0], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
  }
  const barWidth = interpolate(frame, [0, Math.round(fps * 0.8)], [0, 72], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  // Optional second beat (slide 2): after the title fades, a follow-up
  // headline fades in and holds for the rest of a long scene slot.
  const beat2Start = maxSec
    ? Math.round((maxSec + 0.5) * fps)
    : Math.round(durationInFrames * 0.5);
  const beat2Opacity = interpolate(frame, [beat2Start, beat2Start + fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const beat2Y = interpolate(beat2Opacity, [0, 1], [16, 0]);

  return (
    <div style={{ position: "relative", width: "100%" }}>
    <div
      style={{
        opacity: enter * exitOpacity,
        transform: `translateY(${translateY}px)`,
        display: "flex",
        flexDirection: "column",
        gap: 18,
      }}
    >
      {(scene.card.kicker || scene.chapter) && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 12,
            color: theme.accent,
            fontSize: 22,
            fontWeight: 700,
            letterSpacing: "0.08em",
            textTransform: "uppercase",
          }}
        >
          <span
            style={{
              width: barWidth,
              height: 4,
              backgroundColor: theme.accent,
              borderRadius: 2,
              display: "inline-block",
            }}
          />
          <span>{scene.card.kicker || scene.chapter}</span>
        </div>
      )}
      <div
        style={{
          color: theme.text,
          fontSize: 56,
          lineHeight: 1.24,
          fontWeight: 800,
          wordBreak: "break-word",
        }}
      >
        {renderHighlightedText(titleText, scene.card.highlight_terms, theme.accent)}
      </div>
      <SecondaryHeadline scene={scene} theme={theme} />
      {scene.card.caption && (
        <div style={{ color: theme.muted, fontSize: 26, lineHeight: 1.45 }}>
          {scene.card.caption}
        </div>
      )}
    </div>
      {scene.card.beat2_headline && (
        <div
          style={{
            position: "absolute",
            inset: 0,
            opacity: beat2Opacity,
            transform: `translateY(${beat2Y}px)`,
            display: "flex",
            flexDirection: "column",
            gap: 18,
            justifyContent: "center",
          }}
        >
          {(scene.card.beat2_kicker || scene.chapter) && (
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 12,
                color: theme.accent,
                fontSize: 22,
                fontWeight: 700,
                letterSpacing: "0.08em",
              }}
            >
              <span
                style={{
                  width: 72,
                  height: 4,
                  backgroundColor: theme.accent,
                  borderRadius: 2,
                  display: "inline-block",
                }}
              />
              <span>{scene.card.beat2_kicker || scene.chapter}</span>
            </div>
          )}
          <div
            style={{
              color: theme.text,
              fontSize: 52,
              lineHeight: 1.28,
              fontWeight: 800,
              wordBreak: "break-word",
            }}
          >
            {scene.card.beat2_headline}
          </div>
          {scene.card.beat2_caption && (
            <div style={{ color: theme.muted, fontSize: 26, lineHeight: 1.45 }}>
              {scene.card.beat2_caption}
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export const QuoteCard: React.FC<{ scene: SceneProps; theme: ThemeProps }> = ({
  scene,
  theme,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const enter = spring({ frame, fps, config: { damping: 20, stiffness: 130 } });
  const quoteText = scene.card.quote || scene.card.headline;

  return (
    <div
      style={{
        opacity: enter,
        borderLeft: `6px solid ${theme.accent}`,
        paddingLeft: 32,
        display: "flex",
        flexDirection: "column",
        gap: 18,
      }}
    >
      {(scene.card.kicker || scene.chapter) && (
        <div style={{ color: theme.accent, fontSize: 20, fontWeight: 700 }}>
          {scene.card.kicker || scene.chapter}
        </div>
      )}
      <div
        style={{
          color: theme.text,
          fontSize: 44,
          lineHeight: 1.38,
          fontWeight: 700,
          wordBreak: "break-word",
        }}
      >
        {renderHighlightedText(quoteText, scene.card.highlight_terms, theme.accent)}
      </div>
      <SecondaryHeadline scene={scene} theme={theme} />
      {scene.card.attribution && (
        <div style={{ color: theme.muted, fontSize: 24 }}>
          — {scene.card.attribution}
        </div>
      )}
    </div>
  );
};

export const TwoColumnCompare: React.FC<{
  scene: SceneProps;
  theme: ThemeProps;
}> = ({ scene, theme }) => {
  const frame = useCurrentFrame();
  const { durationInFrames, fps } = useVideoConfig();
  const enter = spring({ frame, fps, config: { damping: 20, stiffness: 120 } });
  const leftItems = (scene.card.left_items ?? []).slice(0, 4);
  const rightItems = (scene.card.right_items ?? []).slice(0, 4);
  const totalItems = Math.max(1, leftItems.length + rightItems.length);
  const step = beatStepFrames(durationInFrames, totalItems, fps);
  const rightDelay = Math.min(Math.round(fps * 1.2), Math.floor(step * Math.max(1, leftItems.length * 0.6)));
  const activeGlobalIdx = Math.min(totalItems - 1, Math.floor(frame / step));

  return (
    <div style={{ opacity: enter, display: "flex", flexDirection: "column", gap: 20 }}>
      {scene.card.headline && (
        <div style={{ color: theme.text, fontSize: 36, fontWeight: 800 }}>
          {renderHighlightedText(scene.card.headline, scene.card.highlight_terms, theme.accent)}
        </div>
      )}
      <SecondaryHeadline scene={scene} theme={theme} />
      <div style={{ display: "flex", gap: 24, width: "100%" }}>
        {[
          {
            title: scene.card.left_title,
            items: leftItems,
            accent: theme.muted,
            baseDelay: 0,
            indexOffset: 0,
          },
          {
            title: scene.card.right_title,
            items: rightItems,
            accent: theme.accent,
            baseDelay: rightDelay,
            indexOffset: leftItems.length,
          },
        ].map((col, ci) => {
          const colEnter = spring({
            frame: Math.max(0, frame - col.baseDelay),
            fps,
            config: { damping: 20, stiffness: 120 },
          });
          return (
            <div
              key={ci}
              style={{
                flex: 1,
                opacity: colEnter,
                transform: `translateY(${interpolate(colEnter, [0, 1], [16, 0])}px)`,
                backgroundColor: "rgba(19, 25, 36, 0.9)",
                border: `1.5px solid ${ci === 1 ? theme.accent : "rgba(255,255,255,0.14)"}`,
                borderRadius: 14,
                padding: "22px 24px",
                display: "flex",
                flexDirection: "column",
                gap: 12,
              }}
            >
              <div style={{ color: col.accent, fontSize: 25, fontWeight: 800 }}>
                {col.title}
              </div>
              {col.items.map((item, idx) => {
                const gIdx = col.indexOffset + idx;
                const itemReveal = spring({
                  frame: Math.max(0, frame - gIdx * step),
                  fps,
                  config: { damping: 20, stiffness: 140 },
                });
                const isActive = gIdx === activeGlobalIdx;
                return (
                  <div
                    key={idx}
                    style={{
                      opacity: itemReveal,
                      transform: `translateX(${interpolate(itemReveal, [0, 1], [-10, 0])}px)`,
                      color: theme.text,
                      fontSize: 23,
                      lineHeight: 1.4,
                      display: "flex",
                      gap: 10,
                      padding: "6px 8px",
                      borderRadius: 6,
                      backgroundColor: isActive ? "rgba(245, 166, 35, 0.12)" : "transparent",
                    }}
                  >
                    <span style={{ color: col.accent, fontWeight: 800 }}>•</span>
                    <span>{renderHighlightedText(item, scene.card.highlight_terms, theme.accent)}</span>
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
    </div>
  );
};

export const BulletList: React.FC<{ scene: SceneProps; theme: ThemeProps }> = ({
  scene,
  theme,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames, fps } = useVideoConfig();
  const items = (scene.card.bullets ?? []).slice(0, 4);
  const step = beatStepFrames(durationInFrames, Math.max(1, items.length), fps);
  const activeIdx = Math.min(Math.max(0, items.length - 1), Math.floor(frame / step));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {(scene.card.headline || scene.card.kicker) && (
        <div style={{ color: theme.text, fontSize: 38, fontWeight: 800 }}>
          {renderHighlightedText(scene.card.headline || scene.card.kicker, scene.card.highlight_terms, theme.accent)}
        </div>
      )}
      <SecondaryHeadline scene={scene} theme={theme} />
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        {items.map((item, idx) => {
          const itemReveal = spring({
            frame: Math.max(0, frame - idx * step),
            fps,
            config: { damping: 20, stiffness: 140 },
          });
          const isActive = idx === activeIdx;
          return (
            <div
              key={idx}
              style={{
                opacity: itemReveal,
                transform: `translateX(${interpolate(itemReveal, [0, 1], [-16, 0])}px)`,
                backgroundColor: isActive
                  ? "rgba(29, 39, 56, 0.96)"
                  : "rgba(19, 25, 36, 0.84)",
                border: `1px solid ${isActive ? theme.accent : "rgba(255,255,255,0.08)"}`,
                borderLeft: `5px solid ${theme.accent}`,
                borderRadius: 10,
                padding: "14px 20px",
                color: theme.text,
                fontSize: 27,
                lineHeight: 1.38,
              }}
            >
              {renderHighlightedText(item, scene.card.highlight_terms, theme.accent)}
            </div>
          );
        })}
      </div>
    </div>
  );
};

export const StatChart: React.FC<{ scene: SceneProps; theme: ThemeProps }> = ({
  scene,
  theme,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames, fps } = useVideoConfig();
  const bars = (scene.card.chart_bars ?? []).slice(0, 6);
  const maxVal = Math.max(1, ...bars.map((b) => Math.abs(b.value)));
  const step = beatStepFrames(durationInFrames, Math.max(1, bars.length), fps);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {(scene.card.chart_title || scene.card.headline) && (
        <div style={{ color: theme.text, fontSize: 34, fontWeight: 800 }}>
          {renderHighlightedText(scene.card.chart_title || scene.card.headline, scene.card.highlight_terms, theme.accent)}
        </div>
      )}
      <SecondaryHeadline scene={scene} theme={theme} />
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        {bars.map((bar, idx) => {
          const grow = spring({
            frame: Math.max(0, frame - idx * step),
            fps,
            config: { damping: 18, stiffness: 90 },
          });
          const pct = Math.min(100, (Math.abs(bar.value) / maxVal) * 100 * grow);
          const shownVal = Number.isInteger(bar.value)
            ? Math.round(bar.value * grow)
            : (bar.value * grow).toFixed(1);
          return (
            <div key={idx} style={{ display: "flex", flexDirection: "column", gap: 6, opacity: grow }}>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  fontSize: 23,
                  color: bar.highlight ? theme.accent : theme.text,
                  fontWeight: bar.highlight ? 800 : 500,
                }}
              >
                <span>{bar.label}</span>
                <span>
                  {shownVal}
                  {bar.unit ? ` ${bar.unit}` : ""}
                </span>
              </div>
              <div
                style={{
                  height: 18,
                  borderRadius: 9,
                  backgroundColor: "rgba(255,255,255,0.1)",
                  overflow: "hidden",
                }}
              >
                <div
                  style={{
                    width: `${pct}%`,
                    height: "100%",
                    borderRadius: 9,
                    backgroundColor: bar.highlight ? theme.accent : "#5B8DEF",
                  }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};

export const BigNumberCard: React.FC<{ scene: SceneProps; theme: ThemeProps }> = ({
  scene,
  theme,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames, fps } = useVideoConfig();
  const stats = (scene.card.stats ?? []).slice(0, 3);
  const step = beatStepFrames(durationInFrames, Math.max(1, stats.length), fps);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 26, width: "100%" }}>
      {(scene.card.headline || scene.card.kicker) && (
        <div style={{ color: theme.text, fontSize: 38, fontWeight: 800 }}>
          {renderHighlightedText(scene.card.headline || scene.card.kicker, scene.card.highlight_terms, theme.accent)}
        </div>
      )}
      <SecondaryHeadline scene={scene} theme={theme} />
      <div style={{ display: "flex", gap: 24, width: "100%", alignItems: "stretch" }}>
        {stats.map((item, idx) => {
          const reveal = spring({
            frame: Math.max(0, frame - idx * step),
            fps,
            config: { damping: 16, stiffness: 120 },
          });
          const scale = interpolate(reveal, [0, 1], [0.88, 1]);
          return (
            <div
              key={idx}
              style={{
                flex: 1,
                opacity: reveal,
                transform: `scale(${scale})`,
                backgroundColor: item.highlight
                  ? "rgba(245, 166, 35, 0.14)"
                  : "rgba(19, 25, 36, 0.9)",
                border: `2px solid ${item.highlight ? theme.accent : "rgba(255,255,255,0.14)"}`,
                borderRadius: 16,
                padding: "28px 24px",
                display: "flex",
                flexDirection: "column",
                justifyContent: "center",
                gap: 10,
                textAlign: "center",
              }}
            >
              <div
                style={{
                  color: item.highlight ? theme.accent : theme.text,
                  fontSize: stats.length >= 3 ? 64 : 82,
                  fontWeight: 900,
                  lineHeight: 1.05,
                }}
              >
                {item.value}
                {item.unit && (
                  <span style={{ fontSize: 28, fontWeight: 700, marginLeft: 6, opacity: 0.9 }}>
                    {item.unit}
                  </span>
                )}
              </div>
              <div style={{ color: theme.text, fontSize: 26, fontWeight: 700 }}>
                {item.label}
              </div>
              {item.sublabel && (
                <div style={{ color: theme.muted, fontSize: 20, lineHeight: 1.35 }}>
                  {item.sublabel}
                </div>
              )}
            </div>
          );
        })}
      </div>
      {scene.card.caption && (
        <div style={{ color: theme.muted, fontSize: 22 }}>{scene.card.caption}</div>
      )}
    </div>
  );
};

export const QuadrantChart: React.FC<{ scene: SceneProps; theme: ThemeProps }> = ({
  scene,
  theme,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames, fps } = useVideoConfig();
  const q = scene.card.quadrant;
  if (!q) return null;
  const points = (q.points ?? []).slice(0, 6);
  const step = beatStepFrames(durationInFrames, Math.max(1, points.length), fps);
  const axisProgress = spring({ frame, fps, config: { damping: 20, stiffness: 100 } });
  const boxW = 860;
  const boxH = 340;
  const cx = boxW / 2;
  const cy = boxH / 2;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14, width: "100%", alignItems: "center" }}>
      {(scene.card.chart_title || scene.card.headline) && (
        <div style={{ color: theme.text, fontSize: 34, fontWeight: 800, alignSelf: "flex-start" }}>
          {renderHighlightedText(scene.card.chart_title || scene.card.headline, scene.card.highlight_terms, theme.accent)}
        </div>
      )}
      <SecondaryHeadline scene={scene} theme={theme} />
      <div style={{ position: "relative", width: boxW, height: boxH }}>
        <svg width={boxW} height={boxH} style={{ display: "block" }}>
          <rect
            x={2}
            y={2}
            width={boxW - 4}
            height={boxH - 4}
            rx={14}
            fill="rgba(19, 25, 36, 0.88)"
            stroke="rgba(255,255,255,0.12)"
            strokeWidth={2}
          />
          <line
            x1={cx}
            y1={cy - (cy - 18) * axisProgress}
            x2={cx}
            y2={cy + (cy - 18) * axisProgress}
            stroke="rgba(255,255,255,0.28)"
            strokeWidth={2}
            strokeDasharray="6 6"
          />
          <line
            x1={cx - (cx - 24) * axisProgress}
            y1={cy}
            x2={cx + (cx - 24) * axisProgress}
            y2={cy}
            stroke="rgba(255,255,255,0.28)"
            strokeWidth={2}
            strokeDasharray="6 6"
          />
        </svg>
        {/* Axis labels */}
        {q.y_top && (
          <div style={{ position: "absolute", top: 8, left: 0, right: 0, textAlign: "center", color: theme.muted, fontSize: 18, fontWeight: 700 }}>
            ↑ {q.y_top}
          </div>
        )}
        {q.y_bottom && (
          <div style={{ position: "absolute", bottom: 8, left: 0, right: 0, textAlign: "center", color: theme.muted, fontSize: 18, fontWeight: 700 }}>
            ↓ {q.y_bottom}
          </div>
        )}
        {q.x_left && (
          <div style={{ position: "absolute", left: 14, top: cy - 12, color: theme.muted, fontSize: 18, fontWeight: 700 }}>
            ← {q.x_left}
          </div>
        )}
        {q.x_right && (
          <div style={{ position: "absolute", right: 14, top: cy - 12, color: theme.muted, fontSize: 18, fontWeight: 700 }}>
            {q.x_right} →
          </div>
        )}
        {/* Optional corner labels: TL, TR, BL, BR */}
        {q.corners && q.corners.length === 4 && (
          <>
            <div style={{ position: "absolute", top: 14, left: 18, color: "rgba(148,163,184,0.7)", fontSize: 16 }}>{q.corners[0]}</div>
            <div style={{ position: "absolute", top: 14, right: 18, color: "rgba(245,166,35,0.85)", fontSize: 16, fontWeight: 700 }}>{q.corners[1]}</div>
            <div style={{ position: "absolute", bottom: 14, left: 18, color: "rgba(148,163,184,0.7)", fontSize: 16 }}>{q.corners[2]}</div>
            <div style={{ position: "absolute", bottom: 14, right: 18, color: "rgba(148,163,184,0.7)", fontSize: 16 }}>{q.corners[3]}</div>
          </>
        )}
        {/* Data points revealed sequentially */}
        {points.map((pt, idx) => {
          const reveal = spring({
            frame: Math.max(0, frame - Math.round(fps * 0.4) - idx * step),
            fps,
            config: { damping: 14, stiffness: 150 },
          });
          const px = cx + pt.x * (cx - 110);
          const py = cy - pt.y * (cy - 68);
          const color = pt.highlight ? theme.accent : "#5B8DEF";
          return (
            <div
              key={idx}
              style={{
                position: "absolute",
                left: px,
                top: py,
                transform: `translate(-50%, -50%) scale(${reveal})`,
                opacity: reveal,
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                gap: 4,
              }}
            >
              <div
                style={{
                  padding: "6px 14px",
                  borderRadius: 999,
                  backgroundColor: pt.highlight ? theme.accent : "#1F2A3E",
                  border: `2px solid ${color}`,
                  color: pt.highlight ? "#0B0E14" : theme.text,
                  fontSize: 20,
                  fontWeight: 800,
                  whiteSpace: "nowrap",
                  boxShadow: pt.highlight ? "0 0 18px rgba(245,166,35,0.45)" : "none",
                }}
              >
                {pt.label}
              </div>
              {pt.note && (
                <div style={{ color: theme.muted, fontSize: 15, whiteSpace: "nowrap" }}>
                  {pt.note}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};

export const FlowDiagram: React.FC<{ scene: SceneProps; theme: ThemeProps }> = ({
  scene,
  theme,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames, fps } = useVideoConfig();
  const steps = (scene.card.flow_steps ?? []).slice(0, 5);
  const stepDur = beatStepFrames(durationInFrames, Math.max(1, steps.length), fps);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 26, width: "100%" }}>
      {(scene.card.headline || scene.card.kicker) && (
        <div style={{ color: theme.text, fontSize: 36, fontWeight: 800 }}>
          {renderHighlightedText(scene.card.headline || scene.card.kicker, scene.card.highlight_terms, theme.accent)}
        </div>
      )}
      <SecondaryHeadline scene={scene} theme={theme} />
      <div style={{ display: "flex", alignItems: "center", gap: 10, width: "100%" }}>
        {steps.map((node, idx) => {
          const reveal = spring({
            frame: Math.max(0, frame - idx * stepDur),
            fps,
            config: { damping: 18, stiffness: 130 },
          });
          return (
            <React.Fragment key={idx}>
              <div
                style={{
                  flex: 1,
                  opacity: reveal,
                  transform: `translateY(${interpolate(reveal, [0, 1], [16, 0])}px)`,
                  backgroundColor: node.highlight
                    ? "rgba(245, 166, 35, 0.16)"
                    : "rgba(19, 25, 36, 0.9)",
                  border: `2px solid ${node.highlight ? theme.accent : "rgba(255,255,255,0.16)"}`,
                  borderRadius: 14,
                  padding: "20px 14px",
                  textAlign: "center",
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                  minHeight: 120,
                  justifyContent: "center",
                }}
              >
                <div style={{ color: node.highlight ? theme.accent : theme.muted, fontSize: 16, fontWeight: 800 }}>
                  {String(idx + 1).padStart(2, "0")}
                </div>
                <div style={{ color: theme.text, fontSize: 24, fontWeight: 800, lineHeight: 1.25 }}>
                  {node.label}
                </div>
                {node.detail && (
                  <div style={{ color: theme.muted, fontSize: 17, lineHeight: 1.35 }}>
                    {node.detail}
                  </div>
                )}
              </div>
              {idx < steps.length - 1 && (
                <div
                  style={{
                    opacity: reveal,
                    color: theme.accent,
                    fontSize: 30,
                    fontWeight: 900,
                    flexShrink: 0,
                  }}
                >
                  →
                </div>
              )}
            </React.Fragment>
          );
        })}
      </div>
    </div>
  );
};

export const ImageBackdrop: React.FC<{ scene: SceneProps; theme: ThemeProps }> = ({
  scene,
  theme,
}) => {
  const caption = scene.card.caption || scene.card.headline || scene.card.quote;
  if (!caption) return null;
  return (
    <div style={{ marginTop: "auto", paddingBottom: 12 }}>
      <div
        style={{
          display: "inline-block",
          backgroundColor: "rgba(11,14,20,0.72)",
          borderLeft: `4px solid ${theme.accent}`,
          padding: "10px 18px",
          borderRadius: 8,
          color: theme.text,
          fontSize: 26,
          fontWeight: 600,
        }}
      >
        {caption}
      </div>
    </div>
  );
};

export const SubtitleOverlay: React.FC<{
  cues: SceneProps["cues"];
  lang: "zh" | "en" | "ja";
  theme: ThemeProps;
  width: number;
}> = ({ cues, lang, theme, width }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const safeCues = Array.isArray(cues) ? cues : [];
  if (!theme.showSubtitles || !safeCues.length) return null;
  const t = frame / fps;
  const active = safeCues.find((c) => t >= c.start && t <= c.end + 0.08);
  if (!active || !active.text) return null;

  return (
    <div
      style={{
        position: "absolute",
        left: Math.round(width * 0.08),
        right: Math.round(width * 0.08),
        // Sit above YouTube's default CC zone (bottom-center) so burned-in
        // subtitles never stack/fight with player captions when CC is on.
        bottom: 128,
        display: "flex",
        justifyContent: "center",
        pointerEvents: "none",
      }}
    >
      <div
        style={{
          backgroundColor: "rgba(8, 10, 14, 0.82)",
          color: "#FFFFFF",
          padding: "8px 18px",
          borderRadius: 8,
          fontSize: lang === "en" ? 24 : 26,
          lineHeight: 1.35,
          textAlign: "center",
          fontFamily: FONT_STACKS[lang] ?? FONT_STACKS.en,
          maxWidth: "100%",
        }}
      >
        {active.text}
      </div>
    </div>
  );
};

export const ChapterProgressBar: React.FC<{
  sceneIndex: number;
  totalScenes: number;
  chapter: string;
  theme: ThemeProps;
  lang: "zh" | "en" | "ja";
}> = ({ sceneIndex, totalScenes, chapter, theme, lang }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  if (!theme.showProgressBar) return null;
  const intra = Math.min(1, frame / Math.max(1, durationInFrames));
  const pct = ((sceneIndex + intra) / Math.max(1, totalScenes)) * 100;

  return (
    <div
      style={{
        position: "absolute",
        left: 0,
        right: 0,
        bottom: 0,
        height: 36,
        backgroundColor: "rgba(8, 10, 14, 0.9)",
        display: "flex",
        flexDirection: "column",
        justifyContent: "space-between",
        fontFamily: FONT_STACKS[lang] ?? FONT_STACKS.en,
      }}
    >
      <div
        style={{
          padding: "4px 28px",
          display: "flex",
          justifyContent: "space-between",
          fontSize: 15,
          color: theme.muted,
        }}
      >
        <span>{chapter}</span>
        <span>
          {sceneIndex + 1} / {totalScenes}
        </span>
      </div>
      <div style={{ height: 4, width: "100%", backgroundColor: "rgba(255,255,255,0.12)" }}>
        <div
          style={{
            height: "100%",
            width: `${pct.toFixed(2)}%`,
            backgroundColor: theme.accent,
          }}
        />
      </div>
    </div>
  );
};

export const SceneRenderer: React.FC<{
  scene: SceneProps;
  lang: "zh" | "en" | "ja";
  theme: ThemeProps;
  width: number;
  height: number;
  sceneIndex: number;
  totalScenes: number;
}> = ({ scene, lang, theme, width, height, sceneIndex, totalScenes }) => {
  let CardComponent: React.FC<{ scene: SceneProps; theme: ThemeProps }> = QuoteCard;
  if (scene.cardType === "TitleCard") CardComponent = TitleCard;
  else if (scene.cardType === "TwoColumnCompare") CardComponent = TwoColumnCompare;
  else if (scene.cardType === "BulletList") CardComponent = BulletList;
  else if (scene.cardType === "StatChart") CardComponent = StatChart;
  else if (scene.cardType === "BigNumberCard") CardComponent = BigNumberCard;
  else if (scene.cardType === "QuadrantChart") CardComponent = QuadrantChart;
  else if (scene.cardType === "FlowDiagram") CardComponent = FlowDiagram;
  else if (scene.cardType === "ImageBackdrop") CardComponent = ImageBackdrop;

  return (
    <AbsoluteFill style={{ backgroundColor: theme.background }}>
      <BackdropLayer scene={scene} theme={theme} />
      <div style={safeContainerStyle(lang, width, height)}>
        <CardComponent scene={scene} theme={theme} />
      </div>
      <SubtitleOverlay cues={scene.cues} lang={lang} theme={theme} width={width} />
      <ChapterProgressBar
        sceneIndex={sceneIndex}
        totalScenes={totalScenes}
        chapter={scene.chapter || scene.id}
        theme={theme}
        lang={lang}
      />
    </AbsoluteFill>
  );
};
