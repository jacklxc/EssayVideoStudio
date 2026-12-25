import { z } from "zod";

export const CardTypeSchema = z.enum([
  "TitleCard",
  "QuoteCard",
  "TwoColumnCompare",
  "BulletList",
  "StatChart",
  "ImageBackdrop",
  "BigNumberCard",
  "QuadrantChart",
  "FlowDiagram",
]);

export const BgModeSchema = z.enum(["solid", "video_loop", "image"]);

export const ChartBarSchema = z.object({
  label: z.string(),
  value: z.number(),
  unit: z.string().default(""),
  highlight: z.boolean().default(false),
});

export const BigStatItemSchema = z.object({
  value: z.string(),
  unit: z.string().default(""),
  label: z.string(),
  sublabel: z.string().default(""),
  highlight: z.boolean().default(false),
});

export const QuadrantPointSchema = z.object({
  label: z.string(),
  x: z.number().min(-1).max(1),
  y: z.number().min(-1).max(1),
  note: z.string().default(""),
  highlight: z.boolean().default(false),
});

export const QuadrantDataSchema = z.object({
  x_left: z.string().default(""),
  x_right: z.string().default(""),
  y_top: z.string().default(""),
  y_bottom: z.string().default(""),
  corners: z.array(z.string()).default([]),
  points: z.array(QuadrantPointSchema).default([]),
});

export const FlowStepSchema = z.object({
  label: z.string(),
  detail: z.string().default(""),
  highlight: z.boolean().default(false),
});

export const CueSchema = z.object({
  start: z.number(),
  end: z.number(),
  text: z.string(),
});

export const BgSlotSchema = z.object({
  kind: z.enum(["loop", "image"]),
  src: z.string(),
  startFrame: z.number(),
  durFrames: z.number(),
  loopFrames: z.number().int().positive().optional(),
});

export const TitleBeatSchema = z.object({
  at_s: z.number().nonnegative().nullable().optional(),
  kicker: z.string().default(""),
  headline: z.string().default(""),
  caption: z.string().default(""),
  secondary_headline: z.string().default(""),
  tone: z.enum(["accent", "danger"]).default("accent"),
});

export const CardPayloadSchema = z.object({
  kicker: z.string().default(""),
  headline: z.string().default(""),
  quote: z.string().default(""),
  attribution: z.string().default(""),
  highlight_terms: z.array(z.string()).default([]),
  left_title: z.string().default(""),
  left_items: z.array(z.string()).default([]),
  right_title: z.string().default(""),
  right_items: z.array(z.string()).default([]),
  bullets: z.array(z.string()).default([]),
  chart_title: z.string().default(""),
  chart_bars: z.array(ChartBarSchema).default([]),
  stats: z.array(BigStatItemSchema).default([]),
  quadrant: QuadrantDataSchema.nullable().optional(),
  flow_steps: z.array(FlowStepSchema).default([]),
  max_duration_s: z.number().positive().nullable().optional(),
  caption: z.string().default(""),
  secondary_headline: z.string().default(""),
  beat2_kicker: z.string().default(""),
  beat2_headline: z.string().default(""),
  beat2_caption: z.string().default(""),
  beats: z.array(TitleBeatSchema).default([]),
});

export const ScenePropsSchema = z.object({
  id: z.string(),
  chapter: z.string().default(""),
  durationInFrames: z.number().int().positive(),
  startSec: z.number().default(0),
  cardType: CardTypeSchema.default("QuoteCard"),
  card: CardPayloadSchema,
  bgMode: BgModeSchema.default("solid"),
  bgSrc: z.string().default(""),
  bgSrcs: z.array(z.string()).optional(),
  bgSlots: z.array(BgSlotSchema).optional(),
  bgLoopFrames: z.number().int().positive().optional(),
  motion: z.boolean().default(false),
  cues: z.array(CueSchema).default([]),
});

export const ThemePropsSchema = z.object({
  background: z.string().default("#0B0E14"),
  surface: z.string().default("#131924"),
  accent: z.string().default("#F5A623"),
  text: z.string().default("#EEF2F7"),
  muted: z.string().default("#94A3B8"),
  showSubtitles: z.boolean().default(true),
  showProgressBar: z.boolean().default(true),
});

export const EpisodePropsSchema = z.object({
  lang: z.enum(["zh", "en", "ja"]).default("zh"),
  title: z.string().default(""),
  fps: z.number().int().positive().default(30),
  width: z.number().int().positive().default(1280),
  height: z.number().int().positive().default(720),
  theme: ThemePropsSchema.default({}),
  scenes: z.array(ScenePropsSchema).min(1),
});

export const SceneClipPropsSchema = z.object({
  lang: z.enum(["zh", "en", "ja"]).default("zh"),
  fps: z.number().int().positive().default(30),
  width: z.number().int().positive().default(1280),
  height: z.number().int().positive().default(720),
  sceneIndex: z.number().int().nonnegative().default(0),
  totalScenes: z.number().int().positive().default(1),
  chapterLabels: z.array(z.string()).default([]),
  theme: ThemePropsSchema.default({}),
  scene: ScenePropsSchema,
});

export type CardPayload = z.infer<typeof CardPayloadSchema>;
export type SceneProps = z.infer<typeof ScenePropsSchema>;
export type ThemeProps = z.infer<typeof ThemePropsSchema>;
export type EpisodeProps = z.infer<typeof EpisodePropsSchema>;
export type SceneClipProps = z.infer<typeof SceneClipPropsSchema>;
