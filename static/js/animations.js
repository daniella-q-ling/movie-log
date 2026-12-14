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
// Comments panel: the post flies in (Flip), the comments pop in beside it
// -----------------------------------------------------------------------------
// Flip ("First, Last, Invert, Play"): remember where something is
// (Flip.getState), move it somewhere new, then Flip.from() makes it glide
// from the old spot to the new one, so it looks like the SAME thing travelled.
// Wide screens: the post you tapped lifts off the page and lands in the left
// half of the panel, then the comments pop out from behind it on the right.
// Closing plays it backwards: the comments tuck away and the post flies home.
if (typeof Flip !== "undefined") {
  gsap.registerPlugin(Flip);
}
let flipFrom = null;        // where the post was on the page
let openTimeline = null;    // the opening animation (so closing can finish it first)

// comments.js sends this just BEFORE the panel opens
document.addEventListener("mochi:sheet-will-open", function (event) {
  flipFrom = null;
  const card = event.detail.card;
  if (prefersReducedMotion || typeof Flip === "undefined" || !card) {
    return;
  }
  // The copy in the panel is made from this card, so it gets the same
  // flip id: that's how Flip knows the two are "the same" post
  card.dataset.flipId = "open-post";
  flipFrom = Flip.getState(card);
}, true);
// comments.js sends "mochi:sheet-opened".
//   Wide screens: the panel fades in, the post drifts in from the left, and
//   the comments glide in from the right, like Instagram.
//   Then the comments inside float up one after another.
// "expo.out" starts quick and settles very slowly: a smooth glide with no
// bounce (a bounce can look jumpy on something this big). One timeline keeps
// every piece in step.
document.addEventListener("mochi:sheet-opened", function (event) {
  if (prefersReducedMotion || typeof gsap === "undefined") {
    return;
  }
  const sheet = event.target;
  const { card, copy } = event.detail || {};
  const side = sheet.querySelector(".comments-sheet-side");
  const post = sheet.querySelector(".comments-sheet-post");
  const comments = sheet.querySelectorAll(".comments-list > *");
  const done = { clearProps: "transform,opacity" };   // hand the styles back to the CSS

  const timeline = gsap.timeline({ defaults: { ease: "expo.out" } });
  openTimeline = timeline;
  if (sheet.classList.contains("with-post") && flipFrom && copy) {
    // 1. The post on the page disappears: it "is" the one flying into the panel
    card.style.visibility = "hidden";
    sheet.classList.add("is-flipping");      // CSS: don't clip the post mid-flight
    // Smooth = every step overlaps the next and uses soft "sine"/"power"
    // curves (no bounces), so it reads as one continuous movement.
    timeline.eventCallback("onComplete", () => sheet.classList.remove("is-flipping"));
    timeline
      // 2. It glides from its spot on the page into the left half
      .add(Flip.from(flipFrom, { targets: copy, scale: true, duration: 0.7, ease: "power3.inOut" }), 0)
      // 3. The panel's one shared box fades in around it, the whole time it travels
      .from(sheet, { backgroundColor: "rgba(255, 248, 243, 0)",
                     duration: 0.7, ease: "sine.inOut", clearProps: "backgroundColor" }, 0.05)
      // 4. The comments drift in beside it as it settles
      .from(side, { opacity: 0, x: -30, duration: 0.7, ease: "power2.out", ...done }, 0.35);
    flipFrom = null;
  } else if (sheet.classList.contains("with-post")) {
    // Wide screen but no Flip (didn't load): a soft fade and glide instead
    timeline
      .from(post, { opacity: 0, x: -24, duration: 0.7, ...done }, 0)
      .from(side, { opacity: 0, x: 90, duration: 0.8, ...done }, 0.08);
  } else {
    // (Only if a speech bubble is ever outside a post card): a soft fade in
    timeline.from(sheet, { opacity: 0, duration: 0.4, ease: "sine.out", ...done });
  }
  // The comments float up softly, a moment after the panel arrives
  if (comments.length) {
    timeline.from(comments, {
      opacity: 0, y: 10, duration: 0.5, ease: "power2.out",
      stagger: Math.min(0.04, 0.4 / comments.length),   // long lists don't take ages
      ...done,
    }, sheet.classList.contains("is-flipping") ? 0.6 : 0.25);
  }
}, true);   // "true" (capture): the event starts on the panel and doesn't bubble up

// Cute extras when the panel opens: little movie-night things (popcorn, a
// drink, candy, a film reel, a ticket...) float softly up through it, and the
// speech bubble by "Comments" gives a tiny happy wiggle. They're drawn like
// the site's other icons: pink outlines, no fill, on a 24x24 grid.
// Only decoration (aria-hidden, can't be clicked).
const FLOATY_ICONS = {
  popcorn: '<path d="M5 10h14l-1.5 11h-11Z"/><path d="M9.6 10l.4 11M14.4 10l-.4 11"/>'
         + '<path d="M5 10a2.5 2.5 0 0 1 2.2-4 3 3 0 0 1 4.8-2 3 3 0 0 1 4.8 2A2.5 2.5 0 0 1 19 10"/>',
  drink:   '<path d="M6.5 9h11l-1.4 12H7.9Z"/><path d="M5.5 6.5h13V9h-13Z"/>'
         + '<path d="M12.5 6.5 14 2.5h3"/><path d="M7.2 14h9.6"/>',
  candy:   '<circle cx="12" cy="12" r="3.6"/>'
         + '<path d="M8.7 10.5 4 7.5v9l4.7-3M15.3 10.5l4.7-3v9l-4.7-3"/>',
  candyBox:'<path d="M7 7h10l-1 14H8Z"/><path d="M7 7l1.5-3h7L17 7"/>'
         + '<circle cx="12" cy="13" r="2.2"/>',
  reel:    '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="7.5" r="1.6"/>'
         + '<circle cx="16.5" cy="12" r="1.6"/><circle cx="12" cy="16.5" r="1.6"/>'
         + '<circle cx="7.5" cy="12" r="1.6"/><circle cx="12" cy="12" r=".4"/>',
  ticket:  '<path d="M3 7h18v3a2 2 0 0 0 0 4v3H3v-3a2 2 0 0 0 0-4Z"/>'
         + '<path d="M15 7v10" stroke-dasharray="1.5 2"/>',
  clapper: '<path d="M4 10h16v9a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1Z"/>'
         + '<path d="M3.6 6.9 19 4.1l.6 3L4 10Z"/><path d="m8.2 6.1 2.3 3M13.4 5.2l2.3 3"/>',
  heart:   '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2'
         + '-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/>',
};
const FLOATIES = Object.values(FLOATY_ICONS);
const SVG_START = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"'
                + ' stroke-linecap="round" stroke-linejoin="round">';
let popcornBob = null;      // the forever-bobbing popcorn (stopped when the panel closes)

function floatCuteThings(sheet) {
  const count = FLOATIES.length;     // one of each
  const order = gsap.utils.shuffle([...FLOATIES]);   // a different mix every time
  for (let i = 0; i < count; i++) {
    const bit = document.createElement("span");
    bit.className = "sheet-floaty";
    bit.setAttribute("aria-hidden", "true");
    bit.innerHTML = SVG_START + order[i] + "</svg>";   // our own fixed drawings, nothing from users
    // Spread them across the panel, starting near the bottom
    bit.style.left = `${8 + (84 / (count - 1)) * i + gsap.utils.random(-4, 4)}%`;
    bit.style.top = `${gsap.utils.random(72, 88)}%`;
    sheet.appendChild(bit);
    gsap.timeline({ delay: 0.45 + i * 0.07, onComplete: () => bit.remove() })
      .fromTo(bit, { opacity: 0, scale: 0.4 },
                   { opacity: 0.9, scale: 1, duration: 0.35, ease: "sine.out" })
      .to(bit, { y: gsap.utils.random(-140, -220), x: gsap.utils.random(-20, 20),
                 rotation: gsap.utils.random(-25, 25),
                 duration: 1.6, ease: "sine.inOut" }, 0)
      .to(bit, { opacity: 0, duration: 0.5, ease: "sine.in" }, 1.1);
  }
}

document.addEventListener("mochi:sheet-opened", function (event) {
  if (prefersReducedMotion || typeof gsap === "undefined") {
    return;
  }
  floatCuteThings(event.target);
  const emoji = event.target.querySelector(".comments-sheet-emoji");
  if (emoji) {
    gsap.fromTo(emoji, { rotation: 0 }, {
      keyframes: { rotation: [0, -14, 10, -6, 0] },   // a little "hello" wiggle
      duration: 0.9, delay: 0.5, ease: "sine.inOut", transformOrigin: "50% 80%",
    });
  }
  const popcorn = event.target.querySelector(".comments-empty-icon");
  if (popcorn) {
    popcornBob = gsap.fromTo(popcorn, { y: 0 }, {
      y: -6, duration: 1.2, ease: "sine.inOut", yoyo: true, repeat: -1,   // a gentle bob while it waits
    });
  }
}, true);

// Closing: comments.js asks first. preventDefault() = "I'll animate it,
// then call finish() to really close it".
document.addEventListener("mochi:sheet-closing", function (event) {
  if (prefersReducedMotion || typeof gsap === "undefined") {
    return;                                   // comments.js closes it straight away
  }
  event.preventDefault();
  const sheet = event.target;
  const { card, copy, finish } = event.detail;
  if (openTimeline) {
    openTimeline.progress(1);                 // closed mid-opening: jump to the end first
    openTimeline = null;
  }

  if (!sheet.classList.contains("with-post")) {
    // (No post in the panel): a soft fade out
    gsap.to(sheet, {
      opacity: 0, duration: 0.25, ease: "sine.in",
      onComplete() { finish(); gsap.set(sheet, { clearProps: "opacity" }); },
    });
    return;
  }

  // The opening played backwards: the comments drift back
  // and the box fades away around the post...
  const side = sheet.querySelector(".comments-sheet-side");
  const closeTimeline = gsap.timeline({
    onComplete() {
      // ...then the post flies home to its spot on the page
      // Only fly if the panel is still open with the copy in it. (Pressing Esc
      // twice quickly can close it early; measuring a removed copy would make
      // the post fly in from the corner of the screen.)
      const canFly = typeof Flip !== "undefined" && copy && copy.isConnected && sheet.open
                     && card && card.isConnected;
      const state = canFly ? Flip.getState(copy) : null;   // where it is in the panel
      gsap.set(side, { clearProps: "transform,opacity" });
      gsap.set(sheet, { clearProps: "backgroundColor" });
      finish();                               // the panel closes; the page card is back
      if (state) {
        card.style.visibility = "";
        Flip.from(state, {
          targets: card, scale: true, duration: 0.5, ease: "power3.inOut",
          zIndex: 50,                         // fly over the posts around it
          onComplete: () => card.removeAttribute("data-flip-id"),
        });
      }
    },
  });
  closeTimeline
    .to(side, { opacity: 0, x: -20, duration: 0.25, ease: "power2.in" }, 0)
    .to(sheet, { backgroundColor: "rgba(255, 248, 243, 0)",
                 duration: 0.3, ease: "sine.inOut" }, 0.05);
}, true);

// When the panel closes, stop its cute animations (like the bobbing popcorn)
const commentsSheet = document.getElementById("comments-sheet");
if (commentsSheet && typeof gsap !== "undefined") {
  commentsSheet.addEventListener("close", function () {
    if (popcornBob) {
      popcornBob.kill();
      popcornBob = null;
    }
    gsap.killTweensOf(commentsSheet.querySelectorAll(".comments-sheet-emoji, .sheet-floaty"));
    commentsSheet.querySelectorAll(".sheet-floaty").forEach((bit) => bit.remove());
  });
}
