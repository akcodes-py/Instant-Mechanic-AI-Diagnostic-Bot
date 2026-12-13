/**
 * Real Indian vehicle photography for the hero showcase.
 * Three cars only: a new Tata Nexon, an old Hindustan Ambassador,
 * and a broken-down car on the roadside. Photos: Wikimedia Commons
 * (free licences), served locally from /cars/.
 */

const PHOTOS = {
  main: { src: '/cars/new-nexon.jpg', alt: 'New Tata Nexon SUV, front view' },
  old: { src: '/cars/old-ambassador.jpg', alt: 'Old Hindustan Ambassador car in Jaipur' },
  broken: { src: '/cars/broken-roadside.jpg', alt: 'Broken-down car on the roadside' },
} as const;

/** Hero showcase: new, old and broken Indian cars, Hindi slogan badge. */
export function CarShowcase() {
  return (
    <div className="glass group mt-8 overflow-hidden rounded-2xl p-3" aria-label="Indian cars we service: new Tata Nexon, old Hindustan Ambassador, and a broken-down car">
      <div className="grid gap-2 md:grid-cols-3">
        <figure className="relative overflow-hidden rounded-xl md:col-span-2">
          <img
            src={PHOTOS.main.src}
            alt={PHOTOS.main.alt}
            loading="eager"
            className="h-52 w-full object-cover transition-transform duration-500 group-hover:scale-105 md:h-72"
          />
          <figcaption className="absolute bottom-3 left-3 rounded-full bg-amber-400 px-3 py-1.5 text-sm font-extrabold text-black shadow-lg">
            गाड़ी खराब? मैकेनिक तैयार!
          </figcaption>
          <span className="absolute right-3 top-3 rounded-full bg-black/70 px-2.5 py-1 text-[11px] font-bold text-white">
            नई · New
          </span>
        </figure>
        <div className="grid grid-cols-2 gap-2 md:grid-cols-1">
          <figure className="relative overflow-hidden rounded-xl">
            <img
              src={PHOTOS.old.src}
              alt={PHOTOS.old.alt}
              loading="lazy"
              className="h-28 w-full object-cover transition-transform duration-500 group-hover:scale-105 md:h-[8.5rem]"
            />
            <span className="absolute bottom-2 left-2 rounded-full bg-black/70 px-2.5 py-1 text-[11px] font-bold text-white">
              पुरानी · Old
            </span>
          </figure>
          <figure className="relative overflow-hidden rounded-xl">
            <img
              src={PHOTOS.broken.src}
              alt={PHOTOS.broken.alt}
              loading="lazy"
              className="h-28 w-full object-cover transition-transform duration-500 group-hover:scale-105 md:h-[8.5rem]"
            />
            <span className="absolute bottom-2 left-2 rounded-full bg-red-600/90 px-2.5 py-1 text-[11px] font-bold text-white">
              बंद · Broken
            </span>
          </figure>
        </div>
      </div>
      <p className="mt-3 text-center text-xs font-bold text-neutral-400">
        🚗 नई Nexon · पुरानी Ambassador · बंद गाड़ी — <span className="text-amber-300">गाड़ी खराब? मैकेनिक तैयार!</span>
      </p>
    </div>
  );
}
