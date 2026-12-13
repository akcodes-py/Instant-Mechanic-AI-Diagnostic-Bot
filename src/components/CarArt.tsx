/**
 * Inline SVG car illustrations for the hero showcase.
 * No external images: crisp at any size, works in both themes.
 * The sedan carries the Hindi slogan on its door.
 */

function Wheel({ cx, cy }: { cx: number; cy: number }) {
  return (
    <g>
      <circle cx={cx} cy={cy} r="15" fill="#111827" />
      <circle cx={cx} cy={cy} r="8" fill="#e5e7eb" />
      <circle cx={cx} cy={cy} r="3.5" fill="#374151" />
    </g>
  );
}

export function SedanHindi() {
  return (
    <svg viewBox="0 0 340 130" role="img" aria-label="Amber car with Hindi text: गाड़ी खराब? मैकेनिक तैयार!" className="h-auto w-full">
      {/* body */}
      <path d="M12 84 L34 78 L66 54 L118 42 L176 42 L216 56 L268 64 L312 72 L328 80 L328 94 L300 94 A20 20 0 0 0 260 94 L96 94 A20 20 0 0 0 56 94 L12 94 Z" fill="#f59e0b" />
      {/* windows */}
      <path d="M78 58 L122 48 L150 48 L150 66 L92 66 Z" fill="#bae6fd" />
      <path d="M158 48 L182 48 L208 60 L158 66 Z" fill="#bae6fd" />
      {/* door line + handle */}
      <path d="M150 48 L150 92" stroke="#92400e" strokeWidth="2" />
      <rect x="160" y="70" width="18" height="4" rx="2" fill="#92400e" />
      {/* headlight / tail light */}
      <rect x="314" y="78" width="12" height="7" rx="3" fill="#fef3c7" />
      <rect x="12" y="78" width="10" height="7" rx="3" fill="#ef4444" />
      {/* Hindi slogan on the door (two lines, clear of the wheel arches) */}
      <text x="178" y="76" textAnchor="middle" fontSize="13" fontWeight="800" fill="#451a03" fontFamily="'Noto Sans Devanagari', sans-serif">गाड़ी खराब?</text>
      <text x="178" y="91" textAnchor="middle" fontSize="13" fontWeight="800" fill="#451a03" fontFamily="'Noto Sans Devanagari', sans-serif">मैकेनिक तैयार!</text>
      <Wheel cx={76} cy={96} />
      <Wheel cx={280} cy={96} />
    </svg>
  );
}

export function SuvCar() {
  return (
    <svg viewBox="0 0 340 130" role="img" aria-label="White SUV" className="h-auto w-full">
      <path d="M20 88 L28 52 L44 44 L120 40 L210 40 L252 44 L286 58 L316 66 L324 76 L324 94 L296 94 A20 20 0 0 0 256 94 L100 94 A20 20 0 0 0 60 94 L20 94 Z" fill="#e2e8f0" stroke="#94a3b8" strokeWidth="2" />
      <rect x="52" y="48" width="52" height="22" rx="4" fill="#bae6fd" />
      <rect x="112" y="48" width="52" height="22" rx="4" fill="#bae6fd" />
      <rect x="172" y="48" width="44" height="22" rx="4" fill="#bae6fd" />
      <rect x="310" y="72" width="12" height="7" rx="3" fill="#fef3c7" />
      <rect x="20" y="72" width="10" height="7" rx="3" fill="#ef4444" />
      <rect x="120" y="78" width="20" height="4" rx="2" fill="#64748b" />
      <Wheel cx={80} cy={96} />
      <Wheel cx={276} cy={96} />
    </svg>
  );
}

export function HatchCar() {
  return (
    <svg viewBox="0 0 340 130" role="img" aria-label="Red hatchback car" className="h-auto w-full">
      <path d="M28 86 L52 62 L96 48 L176 44 L228 52 L272 66 L308 74 L318 84 L318 94 L292 94 A19 19 0 0 0 254 94 L104 94 A19 19 0 0 0 66 94 L28 94 Z" fill="#dc2626" />
      <path d="M104 54 L150 50 L150 68 L112 68 Z" fill="#bae6fd" />
      <path d="M158 50 L196 52 L224 64 L158 68 Z" fill="#bae6fd" />
      <rect x="304" y="78" width="12" height="7" rx="3" fill="#fef3c7" />
      <rect x="28" y="78" width="10" height="7" rx="3" fill="#7f1d1d" />
      <rect x="162" y="74" width="18" height="4" rx="2" fill="#7f1d1d" />
      <Wheel cx={85} cy={96} />
      <Wheel cx={273} cy={96} />
    </svg>
  );
}

/** Hero showcase: three cars on a road strip, Hindi sedan in the centre. */
export function CarShowcase() {
  return (
    <div className="glass mt-8 overflow-hidden rounded-2xl p-4" aria-label="Our cars: sedan, SUV and hatchback">
      <div className="grid items-end gap-2 sm:grid-cols-3">
        <div className="hidden sm:block"><SuvCar /></div>
        <div><SedanHindi /></div>
        <div className="hidden sm:block"><HatchCar /></div>
      </div>
      <div className="mt-1 border-t-4 border-dashed border-amber-400/60" aria-hidden="true" />
      <p className="mt-2 text-center text-xs font-bold text-neutral-400">
        🚗 Sedan · SUV · Hatchback — <span className="text-amber-300">गाड़ी खराब? मैकेनिक तैयार!</span>
      </p>
    </div>
  );
}
