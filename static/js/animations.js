// Mochiroll animations: GSAP + Lenis.
// Everything here is skipped for people who asked their device for less motion.

const prefersReducedMotion = window.matchMedia(
  "(prefers-reduced-motion: reduce)"
).matches;

if (!prefersReducedMotion) {
  // Lenis: soft, smooth scrolling
  const lenis = new Lenis({
    // How fast the page catches up to where you scrolled, each frame (0 to 1).
    // 0.3 is still smooth, but settles about 0.15 seconds after you stop.
    // (Before, "duration: 1.0" made every scroll glide for a full second, so the
    // page kept drifting after you stopped. Don't add duration back: when it's
    // set, Lenis uses it instead of lerp.)
    lerp: 0.3,
    // Lets boxes that scroll on their own (like the sideways movie rows) keep
    // their own scrolling direction: sideways swipes move the row, while
    // up/down still scrolls the whole page, wherever the mouse is.
    allowNestedScroll: true,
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

// -----------------------------------------------------------------------------
// Poster-colored hover cards (home page rows)
// This isn't motion, just color, so it runs for everyone.
// -----------------------------------------------------------------------------

// Shrink the poster to 16x16 pixels on a hidden canvas, then average the
// red, green and blue of those 256 pixels: that's the poster's "main" color.
function averageColor(img) {
  const size = 16;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(img, 0, 0, size, size);
  const pixels = ctx.getImageData(0, 0, size, size).data; // r, g, b, a, r, g, b, a, ...

  let r = 0, g = 0, b = 0;
  for (let i = 0; i < pixels.length; i += 4) {
    r += pixels[i];
    g += pixels[i + 1];
    b += pixels[i + 2];
  }
  const count = pixels.length / 4;
  return [Math.round(r / count), Math.round(g / count), Math.round(b / count)];
}

document.querySelectorAll(".row-card").forEach((card) => {
  // Work out the color the first time the mouse touches the card
  card.addEventListener("pointerenter", () => {
    if (card.dataset.colorStarted) return; // already done (or on its way)
    const poster = card.querySelector("img");
    if (!poster) return; // no poster: keep the cream card
    card.dataset.colorStarted = "yes";

    // Don't read the poster on the page: browsers only let JavaScript read an
    // image's pixels if it was loaded in "cross-origin" mode, and loading the
    // visible posters that way breaks ones the browser saved from other pages.
    // Instead, load a separate tiny copy (TMDB's 92px size, used nowhere else)
    // in cross-origin mode, just for the color.
    const tiny = new Image();
    tiny.crossOrigin = "anonymous";
    tiny.onload = () => {
      try {
        const [r, g, b] = averageColor(tiny);
        card.style.setProperty("--card-bg", `rgb(${r}, ${g}, ${b})`);
      } catch (error) {
        // If the browser won't let us read the image, keep the cream card
      }
    };
    tiny.src = poster.src.replace("/w500/", "/w92/");
  });
});
