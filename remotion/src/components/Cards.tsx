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

export const TitleCard: React.FC<{ scene: SceneProps; theme: ThemeProps }> = ({
  scene,
  theme,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const enter = spring({ frame, fps, config: { damping: 18, stiffness: 120 } });
  const translateY = interpolate(enter, [0, 1], [18, 0]);
  const titleText = scene.card.headline || scene.card.quote;

  return (
    <div
      style={{
        opacity: enter,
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
              width: 36,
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
      {scene.card.caption && (
        <div style={{ color: theme.muted, fontSize: 26, lineHeight: 1.45 }}>
          {scene.card.caption}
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
  const { fps } = useVideoConfig();
  const enter = spring({ frame, fps, config: { damping: 20, stiffness: 120 } });

  return (
    <div style={{ opacity: enter, display: "flex", flexDirection: "column", gap: 20 }}>
      {scene.card.headline && (
        <div style={{ color: theme.text, fontSize: 36, fontWeight: 800 }}>
          {scene.card.headline}
        </div>
      )}
      <div style={{ display: "flex", gap: 24, width: "100%" }}>
        {[
          {
            title: scene.card.left_title,
            items: scene.card.left_items,
            accent: theme.muted,
          },
          {
            title: scene.card.right_title,
            items: scene.card.right_items,
            accent: theme.accent,
          },
        ].map((col, ci) => (
          <div
            key={ci}
            style={{
              flex: 1,
              backgroundColor: "rgba(19, 25, 36, 0.86)",
              border: `1px solid ${ci === 1 ? theme.accent : "rgba(255,255,255,0.12)"}`,
              borderRadius: 14,
              padding: "22px 24px",
              display: "flex",
              flexDirection: "column",
              gap: 12,
            }}
          >
            <div style={{ color: col.accent, fontSize: 24, fontWeight: 700 }}>
              {col.title}
            </div>
            {col.items.slice(0, 4).map((item, idx) => (
              <div
                key={idx}
                style={{
                  color: theme.text,
                  fontSize: 23,
                  lineHeight: 1.4,
                  display: "flex",
                  gap: 10,
                }}
              >
                <span style={{ color: col.accent }}>•</span>
                <span>{item}</span>
              </div>
            ))}
          </div>
        ))}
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
  const step = Math.max(12, Math.floor(durationInFrames / Math.max(2, items.length + 1)));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {(scene.card.headline || scene.card.kicker) && (
        <div style={{ color: theme.text, fontSize: 38, fontWeight: 800 }}>
          {scene.card.headline || scene.card.kicker}
        </div>
      )}
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        {items.map((item, idx) => {
          const itemReveal = spring({
            frame: Math.max(0, frame - idx * Math.min(step, 18)),
            fps,
            config: { damping: 20, stiffness: 140 },
          });
          return (
            <div
              key={idx}
              style={{
                opacity: itemReveal,
                transform: `translateX(${interpolate(itemReveal, [0, 1], [-14, 0])}px)`,
                backgroundColor: "rgba(19, 25, 36, 0.85)",
                borderLeft: `4px solid ${theme.accent}`,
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
  const { fps } = useVideoConfig();
  const bars = (scene.card.chart_bars ?? []).slice(0, 6);
  const maxVal = Math.max(1, ...bars.map((b) => Math.abs(b.value)));
  const grow = spring({ frame, fps, config: { damping: 18, stiffness: 90 } });

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {(scene.card.chart_title || scene.card.headline) && (
        <div style={{ color: theme.text, fontSize: 34, fontWeight: 800 }}>
          {scene.card.chart_title || scene.card.headline}
        </div>
      )}
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        {bars.map((bar, idx) => {
          const pct = Math.min(100, (Math.abs(bar.value) / maxVal) * 100 * grow);
          return (
            <div key={idx} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  fontSize: 22,
                  color: bar.highlight ? theme.accent : theme.text,
                  fontWeight: bar.highlight ? 700 : 500,
                }}
              >
                <span>{bar.label}</span>
                <span>
                  {bar.value}
                  {bar.unit ? ` ${bar.unit}` : ""}
                </span>
              </div>
              <div
                style={{
                  height: 16,
                  borderRadius: 8,
                  backgroundColor: "rgba(255,255,255,0.1)",
                  overflow: "hidden",
                }}
              >
                <div
                  style={{
                    width: `${pct}%`,
                    height: "100%",
                    borderRadius: 8,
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
        bottom: 52,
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
