/**
 * Real Indian vehicle photography, three cars in a single row:
 * new Tata Nexon, Mahindra Thar, and a broken-down car.
 * Photos: Wikimedia Commons (free licences), served locally from /cars/.
 * Motion (bob, moving road) lives in index.css and respects
 * prefers-reduced-motion.
 */

const PHOTOS = [
  {
    src: '/cars/new-nexon.jpg',
    alt: 'New Tata Nexon SUV, front view',
    label: 'नई · New',
    labelClass: 'bg-black/70 text-white',
    delay: '0s',
  },
  {
    src: '/cars/thar.jpg',
    alt: 'Mahindra Thar SUV',
    label: 'Thar · SUV',
    labelClass: 'bg-black/70 text-white',
    delay: '0.4s',
  },
  {
    src: '/cars/broken-roadside.jpg',
    alt: 'Broken-down car on the roadside',
    label: 'बंद · Broken',
    labelClass: 'bg-red-600/90 text-white',
    delay: '0.8s',
  },
] as const;

/** Hero showcase: three real cars in one row on a moving road. */
export function CarShowcase() {
  return (
    <div className="glass group mt-8 overflow-hidden rounded-2xl bg-gradient-to-b from-amber-400/10 to-transparent p-4" aria-label="Indian cars we service: new Tata Nexon, Mahindra Thar, and a broken-down car">
      <div className="grid grid-cols-3 items-end gap-2">
        {PHOTOS.map((p) => (
          <figure key={p.src} className="car-bob relative overflow-hidden rounded-xl" style={{ animationDelay: p.delay }}>
            <img
              src={p.src}
              alt={p.alt}
              loading="lazy"
              className="h-28 w-full object-cover transition-transform duration-500 group-hover:scale-105 sm:h-36 md:h-44"
            />
            <span className={`absolute bottom-2 left-2 rounded-full px-2.5 py-1 text-[11px] font-bold ${p.labelClass}`}>
              {p.label}
            </span>
          </figure>
        ))}
      </div>
      <div className="road-dashes mt-3" aria-hidden="true" />
      <p className="mt-2 text-center text-xs font-bold text-neutral-400">
        🚗 नई Nexon · Thar · बंद गाड़ी · <span className="text-amber-300">गाड़ी खराब? मैकेनिक तैयार!</span>
      </p>
    </div>
  );
}
