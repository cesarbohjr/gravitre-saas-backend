import { currentPlatform } from "../lib/platform"

/*
 * Icons drawn in the app, so nothing is fetched from a font service. iOS glyphs are line icons in
 * the style of SF Symbols (from the founder's design). Android glyphs follow Material Symbols' shapes.
 */
const IOS: Record<string, string> = {
  shield: "M12 3l7.5 3v5.2c0 4.6-3.1 8.4-7.5 9.8-4.4-1.4-7.5-5.2-7.5-9.8V6z|M8.6 12.1l2.4 2.4 4.4-4.7",
  list: "M10 6.5h10|M10 12h10|M10 17.5h10|M3.8 6.4l1.4 1.4 2.4-2.6|M3.8 11.9l1.4 1.4 2.4-2.6|M4 17.5h3",
  pulse: "M2.5 12.5h4l2.3-6.5 4.4 13 2.6-7.5 1.4 1h4.3",
  bubble: "M12 3.8c4.9 0 8.6 3.2 8.6 7.3s-3.7 7.3-8.6 7.3c-1 0-2-.1-2.9-.4L4.8 20l1.3-3.7c-1.7-1.4-2.7-3.2-2.7-5.2 0-4.1 3.7-7.3 8.6-7.3z",
  chevUD: "M8 9l4-4 4 4|M8 15l4 4 4-4",
  chevD: "M6 9.5l6 6 6-6",
  check: "M5 12.5l4.5 4.5L19 7.5",
  lock: "M7 11V8a5 5 0 0 1 10 0v3|M5.5 11h13v9h-13z",
  search: "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13z|M15.5 15.5L20 20",
  warn: "M12 4l9 16H3z|M12 10v4.5|M12 17.5h.01",
  back: "M14.5 5l-7 7 7 7",
  ext: "M14 4.5h5.5V10|M19.5 4.5l-8 8|M17 13.5v5a1 1 0 0 1-1 1H5.5a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1h5",
  x: "M6 6l12 12|M18 6L6 18",
}

/** Material Symbols shapes (filled), Apache 2.0. */
const ANDROID: Record<string, string> = {
  shield: "M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm-2 16l-4-4 1.41-1.41L10 14.17l6.59-6.59L18 9l-8 8z",
  list: "M19 3h-4.18C14.4 1.84 13.3 1 12 1c-1.3 0-2.4.84-2.82 2H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm-7 0c.55 0 1 .45 1 1s-.45 1-1 1-1-.45-1-1 .45-1 1-1zm2 14H7v-2h7v2zm3-4H7v-2h10v2zm0-4H7V7h10v2z",
  pulse: "M23 8c0 1.1-.9 2-2 2-.18 0-.35-.02-.51-.07l-3.56 3.55c.05.16.07.34.07.52 0 1.1-.9 2-2 2s-2-.9-2-2c0-.18.02-.36.07-.52l-2.55-2.55c-.16.05-.34.07-.52.07s-.36-.02-.52-.07l-4.55 4.56c.05.16.07.33.07.51 0 1.1-.9 2-2 2s-2-.9-2-2 .9-2 2-2c.18 0 .35.02.51.07l4.56-4.55C8.02 9.36 8 9.18 8 9c0-1.1.9-2 2-2s2 .9 2 2c0 .18-.02.36-.07.52l2.55 2.55c.16-.05.34-.07.52-.07s.36.02.52.07l3.55-3.56C19.02 8.35 19 8.18 19 8c0-1.1.9-2 2-2s2 .9 2 2z",
  bubble: "M21 6h-2v9H6v2c0 .55.45 1 1 1h11l4 4V7c0-.55-.45-1-1-1zm-4 6V3c0-.55-.45-1-1-1H3c-.55 0-1 .45-1 1v14l4-4h10c.55 0 1-.45 1-1z",
  chevUD: "M7 10l5 5 5-5z",
  chevD: "M7 10l5 5 5-5z",
  check: "M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z",
  lock: "M18 8h-1V6c0-2.76-2.24-5-5-5S7 3.24 7 6v2H6c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V10c0-1.1-.9-2-2-2zm-6 9c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2zm3.1-9H8.9V6c0-1.71 1.39-3.1 3.1-3.1 1.71 0 3.1 1.39 3.1 3.1v2z",
  search: "M15.5 14h-.79l-.28-.27C15.41 12.59 16 11.11 16 9.5 16 5.91 13.09 3 9.5 3S3 5.91 3 9.5 5.91 16 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z",
  warn: "M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z",
  back: "M20 11H7.83l5.59-5.59L12 4l-8 8 8 8 1.41-1.41L7.83 13H20v-2z",
  ext: "M19 19H5V5h7V3H5c-1.11 0-2 .9-2 2v14c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2v-7h-2v7zM14 3v2h3.59l-9.83 9.83 1.41 1.41L19 6.41V10h2V3h-7z",
  x: "M19 6.41L17.59 5 12 10.59 6.41 5 5 6.41 10.59 12 5 17.59 6.41 19 12 13.41 17.59 19 19 17.59 13.41 12z",
}

export type IconName = keyof typeof IOS

/** A decorative icon: always hidden from screen readers, so its button or row must say what it is. */
export function Icon({ name, size = 24, className }: { name: IconName; size?: number; className?: string }) {
  const android = currentPlatform() === "android"
  const d = (android ? ANDROID : IOS)[name]
  return (
    <svg
      className={`ic ${android ? "filled" : "line"}${className ? ` ${className}` : ""}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      aria-hidden="true"
      focusable="false"
    >
      {d.split("|").map((p) => <path key={p} d={p} />)}
    </svg>
  )
}

/** The Gravitre mark: three stacked bars. */
export function Mark({ size = 20 }: { size?: number }) {
  return (
    <svg viewBox="0 0 30 22" width={size} height={Math.round((size * 22) / 30)} aria-hidden="true" focusable="false">
      <path d="M7 0h23l-4 6H3z M5 8h22l-4 6H1z M3 16h20l-4 6H0z" fill="currentColor" />
    </svg>
  )
}
