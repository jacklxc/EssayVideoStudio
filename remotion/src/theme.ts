import type { CSSProperties } from "react";

export const FONT_STACKS: Record<"zh" | "en" | "ja", string> = {
  zh: '"Noto Sans SC", "Noto Sans CJK SC", "PingFang SC", "Microsoft YaHei", "WenQuanYi Zen Hei", sans-serif',
  ja: '"Noto Sans JP", "Noto Sans CJK JP", "Hiragino Kaku Gothic ProN", "Yu Gothic", "TakaoGothic", sans-serif',
  en: '"Segoe UI", "Inter", "Helvetica Neue", "DejaVu Sans", Arial, sans-serif',
};

export function safeContainerStyle(
  lang: "zh" | "en" | "ja",
  width: number,
  height: number,
): CSSProperties {
  // Enforce >=10% horizontal/top safe margin and reserve bottom zone for subtitles + chapter bar
  const padX = Math.round(width * 0.1);
  const padTop = Math.round(height * 0.1);
  const padBottom = Math.round(height * 0.2);
  return {
    position: "absolute",
    inset: 0,
    padding: `${padTop}px ${padX}px ${padBottom}px ${padX}px`,
    boxSizing: "border-box",
    display: "flex",
    flexDirection: "column",
    justifyContent: "center",
    fontFamily: FONT_STACKS[lang] ?? FONT_STACKS.en,
    overflow: "hidden",
  };
}
