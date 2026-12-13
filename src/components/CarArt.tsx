/**
 * Real vehicle photography for the hero showcase.
 * Photos: Unsplash (free to use), served locally from /cars/.
 * The Hindi slogan sits on the main photo as an amber badge.
 */

const PHOTOS = {
  main: { src: '/cars/sports.jpg', alt: 'Yellow sports car on the road' },
  side1: { src: '/cars/mustang.jpg', alt: 'Classic muscle car front view' },
  side2: { src: '/cars/night.jpg', alt: 'Car driving at night in the city' },
} as const;

/** Hero showcase: real car photos with the Hindi slogan badge. */
export function CarShowcase() {
  return (
    <div className="glass group mt-8 overflow-hidden rounded-2xl p-3" aria-label="Cars we service: sports car, muscle car and city driving">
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
        </figure>
        <div className="grid grid-cols-2 gap-2 md:grid-cols-1">
          <img
            src={PHOTOS.side1.src}
            alt={PHOTOS.side1.alt}
            loading="lazy"
            className="h-28 w-full rounded-xl object-cover transition-transform duration-500 group-hover:scale-105 md:h-[8.5rem]"
          />
          <img
            src={PHOTOS.side2.src}
            alt={PHOTOS.side2.alt}
            loading="lazy"
            className="h-28 w-full rounded-xl object-cover transition-transform duration-500 group-hover:scale-105 md:h-[8.5rem]"
          />
        </div>
      </div>
      <p className="mt-3 text-center text-xs font-bold text-neutral-400">
        🚗 On-road help for every car · <span className="text-amber-300">गाड़ी खराब? मैकेनिक तैयार!</span>
      </p>
    </div>
  );
}
