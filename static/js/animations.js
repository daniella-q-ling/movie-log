// Mochiroll animations: GSAP + Lenis.
// Everything here is skipped for people who asked their device for less motion.

const prefersReducedMotion = window.matchMedia(
  "(prefers-reduced-motion: reduce)"
).matches;

// typeof ... !== "undefined" checks the libraries actually loaded from the CDN.
// Without it, a CDN hiccup would crash this whole file and skip everything below.
if (!prefersReducedMotion && typeof gsap !== "undefined" && typeof Lenis !== "undefined") {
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
// Home page: gentle fade-ins for the hero and the rows
// -----------------------------------------------------------------------------
// back.out(1.5) = moves into place, overshoots a tiny bit, then settles:
// that little bounce is what makes it feel soft and cute instead of stiff.
// clearProps: when each animation ends, GSAP removes the styles it added, so
// the CSS (like the poster hover-grow) works exactly as before.
if (!prefersReducedMotion && typeof gsap !== "undefined") {
  // Registering twice is harmless; this makes the row fade-ins work even if
  // Lenis (where it was registered first) failed to load
  if (typeof ScrollTrigger !== "undefined") gsap.registerPlugin(ScrollTrigger);

  // The hero's text floats up, one line after another, when the page opens
  if (document.querySelector(".hero")) {
    gsap.from(".hero-text > *", {
      y: 16,
      opacity: 0,
      duration: 0.6,
      ease: "back.out(1.5)",
      stagger: 0.08,
      clearProps: "transform,opacity",
    });
  }

  // Each row fades up the first time it scrolls into view: the heading first,
  // then the posters one after another. We move the picture INSIDE each card,
  // not the card itself, so we never get in the way of the hover-grow.
  document.querySelectorAll(".movie-row").forEach((row) => {
    gsap.from(row.querySelectorAll("h2, .row-card > *"), {
      y: 24,
      opacity: 0,
      duration: 0.55,
      ease: "back.out(1.5)",
      stagger: 0.04,
      clearProps: "transform,opacity",
      scrollTrigger: {
        trigger: row,
        start: "top 90%", // when the row's top reaches 90% down the screen
        once: true,       // only the first time, not every time you scroll past
      },
    });
  });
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

// -----------------------------------------------------------------------------
// Welcome page pixel intro
// Based on Osmo's "Pixelated Image Reveal" (https://osmo.supply/), changed from
// a hover effect on a card into a full-screen intro that plays on page load:
//   1. the cream splash with the logo shows for a moment
//   2. pink pixels pop on at random moments, each one stays a short while,
//      then pops off. The first ones leave before the last ones arrive, so the
//      screen goes smoothly from few pixels, to many, to none (never a still,
//      fully covered screen).
//   3. while the pixels are at their busiest, the splash fades away underneath
//   4. the Sign up / Log in buttons bounce in
// -----------------------------------------------------------------------------
const pixelIntro = document.querySelector(".pixel-intro");

if (pixelIntro) {
  if (prefersReducedMotion || typeof gsap === "undefined") {
    pixelIntro.remove(); // no intro: show the page straight away
  } else {
    const holdLogo = 0.5;   // seconds the logo shows before the pixels start
    const spread = 0.9;     // pixels start at random moments over this many seconds
    const life = 0.6;       // seconds each pixel stays on
    const fade = 0.25;      // soft fade in/out for each pixel (smoother than a snap)
    // Because life is shorter than spread, at the busiest moment about
    // life / spread = 2/3 of the screen is covered, never all of it.

    // Each pixel gets a random pink from this list, from pastel to deep
    const pinks = ["#f6c6d3", "#f0a9bc", "#e58aa3", "#d96c8a", "#c25475"];

    // Square pixels sized so the longer side of the screen is about 12 pixels
    // across (Osmo uses a fixed 7x7 grid, but a screen isn't square)
    const pixelSize = Math.ceil(Math.max(window.innerWidth, window.innerHeight) / 12);
    const columns = Math.ceil(window.innerWidth / pixelSize);
    const rows = Math.ceil(window.innerHeight / pixelSize);

    const grid = pixelIntro.querySelector(".pixel-intro-grid");
    for (let row = 0; row < rows; row++) {
      for (let col = 0; col < columns; col++) {
        const pixel = document.createElement("div");
        pixel.className = "pixel-intro-pixel";
        pixel.style.width = `${pixelSize}px`;
        pixel.style.height = `${pixelSize}px`;
        pixel.style.left = `${col * pixelSize}px`;
        pixel.style.top = `${row * pixelSize}px`;
        pixel.style.background = pinks[Math.floor(Math.random() * pinks.length)];
        grid.appendChild(pixel);
      }
    }
    const pixels = grid.querySelectorAll(".pixel-intro-pixel");

    // A timeline plays everything on one clock. The number after each step
    // says WHEN (in seconds from the start) it begins.
    const intro = gsap.timeline({
      paused: true,                          // started below, once the page has drawn
      onComplete: () => pixelIntro.remove(), // tidy up once it's finished
    });

    // 2. Every pixel gets its own random start time, stays on for `life`,
    //    then fades off.
    //    Slow start, then faster: Math.random() gives any number 0-1 equally
    //    often. Taking its square root pushes the numbers toward 1 (e.g. 0.25
    //    becomes 0.5), so FEW pixels start early and MORE and MORE start
    //    towards the end: the effect begins gently and speeds up to the finish.
    //    A bigger speedUp makes the slow start slower and the finish faster.
    const speedUp = 3;
    //    Quick finish: the later a pixel starts, the shorter it stays on
    //    (the very last ones stay only endShorten = 60% as long), so the
    //    clear-out at the end happens fast instead of trailing off.
    const endShorten = 0.6;
    pixels.forEach((pixel) => {
      const progress = Math.pow(Math.random(), 1 / speedUp); // 0 = first, 1 = last
      const on = holdLogo + spread * progress;
      const stay = life * (1 - (1 - endShorten) * progress);
      // sine.inOut = starts and ends gently. Each pixel also grows a tiny bit
      // as it appears and shrinks as it leaves, for a soft "breathing" feel.
      intro.fromTo(pixel,
        { opacity: 0, scale: 0.85 },
        { opacity: 1, scale: 1, duration: fade, ease: "sine.inOut" }, on);
      intro.to(pixel,
        { opacity: 0, scale: 0.85, duration: fade, ease: "sine.inOut" }, on + stay);
    });

    // 3. The pixels are busiest near the end of `spread` now (that's when the
    //    most are on at once), so fade the splash away around then, and the
    //    page shows through as the pixels leave
    intro.to(pixelIntro.querySelector(".pixel-intro-cover"), {
      opacity: 0,
      duration: 0.6,
      ease: "power1.inOut",
    }, holdLogo + spread - 0.35);

    // 4. The Sign up / Log in buttons bounce in as the last pixels leave
    intro.from(".welcome-buttons > *", {
      scale: 0.6,
      opacity: 0,
      duration: 0.5,
      ease: "back.out(2.5)", // overshoots a little, then settles: bouncy
      stagger: 0.08,
    }, holdLogo + spread + life * endShorten - 0.15);

    // Start once the browser has finished drawing the page (two frames from
    // now). Starting straight away can hit a slow first frame while the page
    // is still being laid out, and that makes the start look jumpy.
    requestAnimationFrame(() => requestAnimationFrame(() => intro.play()));
  }
}

// ---------- Match score meter: fills up with a small bounce ----------
// Skipped if the person asked for less motion (the meter is just shown full).
if (!prefersReducedMotion && typeof gsap !== "undefined") {
  const meterFill = document.querySelector(".match-meter span");
  if (meterFill) {
    gsap.from(meterFill, {
      width: 0,
      duration: 0.9,
      delay: 0.2,
      ease: "back.out(1.6)",
    });
  }
}

// -----------------------------------------------------------------------------
// Likes: a soft "pop" when you like a post
// -----------------------------------------------------------------------------
// likes.js sends "mochi:liked" from the heart button after a like goes through.
// The heart squishes small, then bounces back a little too big and settles
// (back.out), while a tiny pink heart floats up and fades away.
// Reduced motion: no pop (the heart still fills in, it just doesn't move).
document.addEventListener("mochi:liked", function (event) {
  if (prefersReducedMotion || typeof gsap === "undefined") {
    return;
  }
  const button = event.target;
  const heart = button.querySelector("svg");

  // The CSS hover-grow uses a transition; switch it off while GSAP animates,
  // so the two don't fight over the heart's size
  gsap.fromTo(heart,
    { scale: 0.6, transition: "none" },
    { scale: 1, duration: 0.5, ease: "back.out(3)", clearProps: "transform,transition" });

  // The little floating heart: made here, removed when it's done
  const floaty = document.createElement("span");
  floaty.className = "like-floaty";
  floaty.textContent = "♥";
  floaty.setAttribute("aria-hidden", "true");
  button.appendChild(floaty);
  gsap.fromTo(floaty,
    { y: 0, scale: 0.6, opacity: 1 },
    { y: -22, scale: 1.1, opacity: 0, duration: 0.7, ease: "power1.out",
      onComplete: () => floaty.remove() });
});

// -----------------------------------------------------------------------------
// Comments panel: slides up softly when it opens
// -----------------------------------------------------------------------------
// comments.js sends "mochi:sheet-opened". A little rise with a gentle settle.
document.addEventListener("mochi:sheet-opened", function (event) {
  if (prefersReducedMotion || typeof gsap === "undefined") {
    return;
  }
  gsap.from(event.target, {
    y: 40,
    opacity: 0,
    duration: 0.4,
    ease: "back.out(1.4)",
    clearProps: "transform,opacity",
  });
}, true);   // "true" (capture): the event starts on the panel and doesn't bubble up
