/** Small stroke icons, drawn inline so no icon library is needed. Always decorative: the text next to them carries the meaning. */
const PATHS = {
  wallet: "M3 7.5A2.5 2.5 0 0 1 5.5 5H18a2 2 0 0 1 2 2v1 M3 7.5V17a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7a2 2 0 0 0-2-2H5.5A2.5 2.5 0 0 1 3 5.5 M16 13.5h.01",
  alert: "M12 3.5l9.5 16.5h-19L12 3.5z M12 10v4.5 M12 17.5h.01",
  review: "M9 6h12 M9 12h12 M9 18h12 M3 6l1.5 1.5L7 5 M3 12l1.5 1.5L7 10.5 M3 18l1.5 1.5L7 16.5",
  ready: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M8 12l3 3 5-6",
  download: "M12 4v11 M7.5 11l4.5 4.5 4.5-4.5 M4 20h16",
  chevron: "M9 6l6 6-6 6",
  arrow: "M5 12h14 M13 6l6 6-6 6",
  where: "M12 21s7-6.2 7-12a7 7 0 1 0-14 0c0 5.8 7 12 7 12z M12 11.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
  why: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M9.5 9.2a2.5 2.5 0 1 1 3.6 2.2c-.7.4-1.1.9-1.1 1.8 M12 16.8h.01",
  quality: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z M8.5 12l2.5 2.5 5-5",
  numbers: "M4 9h16 M4 15h16 M10 3L8 21 M16 3l-2 18",
  claim: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5z M14 3v5h5 M9 13h6 M9 17h6",
  risk: "M3.5 17a9 9 0 1 1 17 0 M12 14l4-4",
  info: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 11v6 M12 7.5h.01",
  outcome: "M9 4h6v3H9z M7 5.5H6a2 2 0 0 0-2 2V20a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5a2 2 0 0 0-2-2h-1 M9 15l2 2 4-4",
  model: "M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2L12 3z",
  rule: "M4 6h16 M4 12h10 M4 18h16 M17 10l2 2 3-4",
  data: "M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z M4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6 M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6",
  payer: "M3 21h18 M5 21V9l7-5 7 5v12 M9 12h2 M13 12h2 M9 16h2 M13 16h2",
  tag: "M20 12l-8 8-9-9V3h8l9 9z M7.5 7.5h.01",
  ok: "M5 12.5l4.5 4.5L19 7.5",
  warn: "M12 7v6 M12 17h.01",
} as const;

export type IconName = keyof typeof PATHS;

/** `flip` mirrors the icon in right-to-left layouts (arrows and chevrons point the reading direction). */
export function Icon({ name, size = 18, flip = false }: { name: IconName; size?: number; flip?: boolean }) {
  return (
    <svg
      className={`icon${flip ? " icon-flip" : ""}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {PATHS[name].split(" M").map((d, i) => <path key={i} d={i === 0 ? d : `M${d}`} />)}
    </svg>
  );
}
