// rows.js: left/right arrow buttons for the side-scrolling movie rows.
//
// Touch screens and trackpads can already swipe the rows sideways, so the
// arrows are only added for mouse users ("(hover: hover) and (pointer: fine)"
// means: a device with a mouse pointer that can hover).
// They're made here in JavaScript rather than in the HTML, so if JavaScript
// doesn't run, there are no buttons that don't work.

const hasMouse = window.matchMedia("(hover: hover) and (pointer: fine)").matches;
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

if (hasMouse) {
  document.querySelectorAll(".movie-row").forEach((row) => {
    const scroller = row.querySelector(".row-scroller");
    const title = row.querySelector("h2")?.textContent ?? "this row";

    // Wrap the scroller in a box the arrows can sit on top of
    const wrap = document.createElement("div");
    wrap.className = "row-wrap";
    scroller.before(wrap);
    wrap.append(scroller);

    // Make one arrow button. direction: -1 = left, 1 = right
    function makeArrow(direction) {
      const button = document.createElement("button");
      button.type = "button"; // a plain button, not a form submit
      button.className = `row-arrow ${direction < 0 ? "row-arrow-left" : "row-arrow-right"}`;
      button.textContent = direction < 0 ? "‹" : "›";
      button.setAttribute("aria-label",
        `Scroll ${direction < 0 ? "left" : "right"} in ${title}`);
      button.addEventListener("click", () => {
        // Move by about 80% of what's visible, so one poster stays in view
        // and you don't lose your place
        scroller.scrollBy({
          left: direction * scroller.clientWidth * 0.8,
          behavior: reduceMotion ? "auto" : "smooth",
        });
      });
      wrap.append(button);
      return button;
    }

    const left = makeArrow(-1);
    const right = makeArrow(1);

    // Hide the left arrow at the very start and the right arrow at the very end
    function updateArrows() {
      const atStart = scroller.scrollLeft <= 4;
      const atEnd = scroller.scrollLeft + scroller.clientWidth >= scroller.scrollWidth - 4;
      left.hidden = atStart;
      right.hidden = atEnd;
    }
    scroller.addEventListener("scroll", updateArrows, { passive: true });
    window.addEventListener("resize", updateArrows);
    updateArrows();
  });
}
