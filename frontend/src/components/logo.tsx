import { useId } from "react";

/**
 * InsightBI mark: the HST tile (blue, rounded top-right corner, light-blue swoosh,
 * bold white letters) with a gold AI sparkle. Plain SVG, so it stays sharp at any size
 * and looks the same in light and dark mode.
 */
export function LogoMark({ size = 32, className = "" }: { size?: number; className?: string }) {
  const id = useId().replace(/:/g, ""); // unique gradient ids when the logo appears twice
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      className={className}
      role="img"
      aria-label="InsightBI logo"
    >
      <defs>
        <linearGradient id={`tile-${id}`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#2f55d4" />
          <stop offset="1" stopColor="#1a2c94" />
        </linearGradient>
        <linearGradient id={`swoosh-${id}`} x1="0" y1="1" x2="1" y2="0">
          <stop offset="0" stopColor="#5b8cff" stopOpacity="0.2" />
          <stop offset="1" stopColor="#8fb4ff" />
        </linearGradient>
      </defs>
      {/* tile: small radius on three corners, a large sweep on the top-right */}
      <path
        d="M9 2h28c14.4 0 25 10.6 25 25v26c0 5-4 9-9 9H9c-3.9 0-7-3.1-7-7V9c0-3.9 3.1-7 7-7z"
        fill={`url(#tile-${id})`}
      />
      {/* swoosh along the bottom-right */}
      <path d="M14 62c19-3 36-14 48-31v9C52 52 38 59 26 62z" fill={`url(#swoosh-${id})`} />
      <path d="M30 62c14-4 25-12 32-22v4c-6 9-15 15-26 18z" fill="#c7d8ff" opacity="0.55" />
      {/* letters */}
      <text
        x="29"
        y="40"
        textAnchor="middle"
        fontFamily="'Arial Black', 'Helvetica Neue', Arial, sans-serif"
        fontWeight={900}
        fontSize="19"
        letterSpacing="-0.5"
        fill="#ffffff"
      >
        HST
      </text>
      {/* AI sparkle: a four-point star with a small companion */}
      <path d="M51 5c.9 4.6 2.8 6.6 7.4 7.5-4.6.9-6.5 2.9-7.4 7.5-.9-4.6-2.8-6.6-7.4-7.5C48.2 11.6 50.1 9.6 51 5z" fill="#ffd166" />
      <path d="M43.5 3c.4 1.8 1.1 2.6 2.9 3-1.8.4-2.5 1.1-2.9 2.9-.4-1.8-1.1-2.5-2.9-2.9 1.8-.4 2.5-1.2 2.9-3z" fill="#ffe7a3" />
    </svg>
  );
}

/** Logo + product name, as used in the sidebar and on the sign-in pages. */
export function Logo({ size = 32 }: { size?: number }) {
  return (
    <span className="inline-flex items-center gap-2 font-semibold">
      <LogoMark size={size} />
      InsightBI
    </span>
  );
}
