import React from "react";
import { Series } from "remotion";
import type { EpisodeProps, SceneClipProps } from "./types";
import { SceneRenderer } from "./components/Cards";

export const EssayComposition: React.FC<EpisodeProps> = ({
  lang,
  width,
  height,
  theme,
  scenes,
}) => {
  return (
    <Series>
      {scenes.map((scene, index) => (
        <Series.Sequence key={scene.id} durationInFrames={scene.durationInFrames}>
          <SceneRenderer
            scene={scene}
            lang={lang}
            theme={theme}
            width={width}
            height={height}
            sceneIndex={index}
            totalScenes={scenes.length}
          />
        </Series.Sequence>
      ))}
    </Series>
  );
};

export const SceneClipComposition: React.FC<SceneClipProps> = ({
  lang,
  width,
  height,
  sceneIndex,
  totalScenes,
  theme,
  scene,
}) => {
  return (
    <SceneRenderer
      scene={scene}
      lang={lang}
      theme={theme}
      width={width}
      height={height}
      sceneIndex={sceneIndex}
      totalScenes={totalScenes}
    />
  );
};
