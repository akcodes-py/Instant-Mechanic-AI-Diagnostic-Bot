/**
 * Inline SVG car illustrations for the hero showcase, in a single row.
 * No external images: crisp at any size, works in both themes.
 * The amber sedan carries the Hindi slogan on its door.
 * Animations (wheels, road, exhaust, glow) live in index.css and
 * respect prefers-reduced-motion.
 */

function Wheel({ cx, cy }: { cx: number; cy: number }) {
  return (
    <g className="wheel-spin">
      <circle cx={cx} cy={cy} r="15" fill="#111827" />
      <circle cx={cx} cy={cy} r="9" fill="#e5e7eb" />
      <circle cx={cx} cy={cy} r="3.5" fill="#374151" />
      <path d={`M${cx - 7} ${cy} H${cx + 7} M${cx} ${cy - 7} V${cy + 7}`} stroke="#9ca3af" strokeWidth="2" />
    </g>
  );
}

function Shadow() {
  return <ellipse cx="170" cy="112" rx="150" ry="7" fill="#000000" opacity="0.18" />;
}

export function SedanHindi() {
  return (
    <svg viewBox="0 0 340 130" role="img" aria-label="Amber car with Hindi text: गाड़ी खराब? मैकेनिक तैयार!" className="h-auto w-full">
      <defs>
        <linearGradient id="sedanBody" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#fbbf24" />
          <stop offset="55%" stopColor="#f59e0b" />
          <stop offset="100%" stopColor="#d97706" />
        </linearGradient>
        <linearGradient id="glass" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#e0f2fe" />
          <stop offset="100%" stopColor="#7dd3fc" />
        </linearGradient>
      </defs>
      <Shadow />
      {/* exhaust puffs */}
      <circle className="puff" cx="10" cy="94" r="4" fill="#d1d5db" />
      <circle className="puff puff-2" cx="10" cy="94" r="3" fill="#d1d5db" />
      <circle className="puff puff-3" cx="10" cy="94" r="2.5" fill="#d1d5db" />
      <path d="M12 84 L34 78 L66 54 L118 42 L176 42 L216 56 L268 64 L312 72 L328 80 L328 94 L300 94 A20 20 0 0 0 260 94 L96 94 A20 20 0 0 0 56 94 L12 94 Z" fill="url(#sedanBody)" />
      <path d="M78 58 L122 48 L150 48 L150 66 L92 66 Z" fill="url(#glass)" />
      <path d="M158 48 L182 48 L208 60 L158 66 Z" fill="url(#glass)" />
      <path d="M96 62 L122 50 L134 50 L112 62 Z" fill="#ffffff" opacity="0.55" />
      <path d="M150 48 L150 92" stroke="#92400e" strokeWidth="2" />
      <path d="M206 58 L206 92" stroke="#92400e" strokeWidth="1.5" opacity="0.6" />
      <rect x="160" y="70" width="18" height="4" rx="2" fill="#92400e" />
      <rect x="12" y="88" width="316" height="4" fill="#92400e" opacity="0.35" />
      <circle className="headlight-pulse" cx="320" cy="81" r="7" fill="#fef3c7" opacity="0.5" />
      <rect x="314" y="78" width="12" height="7" rx="3" fill="#fef3c7" />
      <rect x="12" y="78" width="10" height="7" rx="3" fill="#ef4444" />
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
      <defs>
        <linearGradient id="suvBody" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#f8fafc" />
          <stop offset="100%" stopColor="#cbd5e1" />
        </linearGradient>
      </defs>
      <Shadow />
      <path d="M20 88 L28 52 L44 44 L120 40 L210 40 L252 44 L286 58 L316 66 L324 76 L324 94 L296 94 A20 20 0 0 0 256 94 L100 94 A20 20 0 0 0 60 94 L20 94 Z" fill="url(#suvBody)" stroke="#94a3b8" strokeWidth="2" />
      <rect x="52" y="48" width="52" height="22" rx="4" fill="#bae6fd" />
      <rect x="112" y="48" width="52" height="22" rx="4" fill="#bae6fd" />
      <rect x="172" y="48" width="44" height="22" rx="4" fill="#bae6fd" />
      <path d="M60 66 L96 50 L108 50 L76 66 Z" fill="#ffffff" opacity="0.6" />
      <path d="M104 44 L104 92 M164 44 L164 92" stroke="#94a3b8" strokeWidth="1.5" />
      <rect x="310" y="72" width="12" height="7" rx="3" fill="#fef3c7" />
      <rect x="20" y="72" width="10" height="7" rx="3" fill="#ef4444" />
      <rect x="120" y="78" width="20" height="4" rx="2" fill="#64748b" />
      <rect x="20" y="88" width="304" height="4" fill="#94a3b8" opacity="0.5" />
      <Wheel cx={80} cy={96} />
      <Wheel cx={276} cy={96} />
    </svg>
  );
}

export function HatchCar() {
  return (
    <svg viewBox="0 0 340 130" role="img" aria-label="Red hatchback car" className="h-auto w-full">
      <defs>
        <linearGradient id="hatchBody" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#f87171" />
          <stop offset="100%" stopColor="#b91c1c" />
        </linearGradient>
      </defs>
      <Shadow />
      <path d="M28 86 L52 62 L96 48 L176 44 L228 52 L272 66 L308 74 L318 84 L318 94 L292 94 A19 19 0 0 0 254 94 L104 94 A19 19 0 0 0 66 94 L28 94 Z" fill="url(#hatchBody)" />
      <path d="M104 54 L150 50 L150 68 L112 68 Z" fill="#bae6fd" />
      <path d="M158 50 L196 52 L224 64 L158 68 Z" fill="#bae6fd" />
      <path d="M112 64 L138 52 L148 52 L126 64 Z" fill="#ffffff" opacity="0.55" />
      <path d="M150 50 L150 92" stroke="#7f1d1d" strokeWidth="2" />
      <rect x="162" y="74" width="18" height="4" rx="2" fill="#7f1d1d" />
      <rect x="28" y="88" width="290" height="4" fill="#7f1d1d" opacity="0.4" />
      <rect x="304" y="78" width="12" height="7" rx="3" fill="#fef3c7" />
      <rect x="28" y="78" width="10" height="7" rx="3" fill="#7f1d1d" />
      <Wheel cx={85} cy={96} />
      <Wheel cx={273} cy={96} />
    </svg>
  );
}

/** Hero showcase: three cartoon cars in a single row on a moving road. */
export function CarShowcase() {
  return (
    <div className="glass group mt-8 overflow-hidden rounded-2xl bg-gradient-to-b from-amber-400/10 to-transparent p-4" aria-label="Our cars: sedan, SUV and hatchback">
      <div className="grid items-end gap-2 sm:grid-cols-3">
        <div className="car-bob hidden sm:block" style={{ animationDelay: '0.4s' }}><SuvCar /></div>
        <div className="car-bob"><SedanHindi /></div>
        <div className="car-bob hidden sm:block" style={{ animationDelay: '0.8s' }}><HatchCar /></div>
      </div>
      <div className="road-dashes mt-1" aria-hidden="true" />
      <p className="mt-2 text-center text-xs font-bold text-neutral-400">
        🚗 Sedan · SUV · Hatchback · <span className="text-amber-300">गाड़ी खराब? मैकेनिक तैयार!</span>
      </p>
    </div>
  );
}
