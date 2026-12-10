// Mochiroll animations: GSAP + Lenis.
// Everything here is skipped for people who asked their device for less motion.

const prefersReducedMotion = window.matchMedia(
  "(prefers-reduced-motion: reduce)"
).matches;

if (!prefersReducedMotion) {
  // Lenis: soft, smooth scrolling
  const lenis = new Lenis({
    duration: 1.0, // gentle, not slow
  });

  // Let GSAP's clock drive Lenis, and tell ScrollTrigger whenever we scroll,
  // so future scroll animations line up with the smooth scroll.
  gsap.registerPlugin(ScrollTrigger);
  lenis.on("scroll", ScrollTrigger.update);
  gsap.ticker.add((time) => {
    lenis.raf(time * 1000); // GSAP gives seconds, Lenis wants milliseconds
  });
  gsap.ticker.lagSmoothing(0);
}
