import React from "react";
import { Composition } from "remotion";
import { EssayComposition, SceneClipComposition } from "./EssayComposition";
import {
  EpisodePropsSchema,
  SceneClipPropsSchema,
  type EpisodeProps,
  type SceneClipProps,
} from "./types";

const DEFAULT_SCENE: EpisodeProps["scenes"][number] = {
  id: "s01",
  chapter: "Preview",
  durationInFrames: 90,
  startSec: 0,
  cardType: "TitleCard",
  card: {
    kicker: "VIDEO ESSAY",
    headline: "EssayVideoStudio",
    quote: "",
    attribution: "",
    highlight_terms: [],
    left_title: "",
    left_items: [],
    right_title: "",
    right_items: [],
    bullets: [],
    chart_title: "",
    chart_bars: [],
    stats: [],
    flow_steps: [],
    caption: "Programmatic Motion Graphics",
    secondary_headline: "",
    beat2_kicker: "",
    beat2_headline: "",
    beat2_caption: "",
    beats: [],
  },
  bgMode: "solid",
  bgSrc: "",
  motion: false,
  cues: [],
};

const DEFAULT_THEME: EpisodeProps["theme"] = {
  background: "#0B0E14",
  surface: "#131924",
  accent: "#F5A623",
  text: "#EEF2F7",
  muted: "#94A3B8",
  showSubtitles: true,
  showProgressBar: false,
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="EssayVideo"
        component={EssayComposition}
        schema={EpisodePropsSchema}
        defaultProps={{
          lang: "zh",
          title: "EssayVideoStudio",
          fps: 30,
          width: 1280,
          height: 720,
          theme: DEFAULT_THEME,
          scenes: [DEFAULT_SCENE],
        }}
        calculateMetadata={({ props }) => {
          const total = props.scenes.reduce((acc, s) => acc + s.durationInFrames, 0);
          return {
            durationInFrames: Math.max(1, total),
            fps: props.fps,
            width: props.width,
            height: props.height,
          };
        }}
      />
      <Composition
        id="SceneClip"
        component={SceneClipComposition}
        schema={SceneClipPropsSchema}
        defaultProps={{
          lang: "zh",
          fps: 30,
          width: 1280,
          height: 720,
          sceneIndex: 0,
          totalScenes: 1,
          chapterLabels: ["Preview"],
          theme: DEFAULT_THEME,
          scene: DEFAULT_SCENE,
        }}
        calculateMetadata={({ props }: { props: SceneClipProps }) => ({
          durationInFrames: Math.max(1, props.scene.durationInFrames),
          fps: props.fps,
          width: props.width,
          height: props.height,
        })}
      />
    </>
  );
};
