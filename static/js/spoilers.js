// spoilers.js: reviews marked "Contains spoilers" are blurred until
// someone presses "Show". (The blur itself is in style.css. If JavaScript
// is off, a <noscript> rule in base.html shows the text instead.)
//
// One listener on the whole page (instead of one per button), so it also
// works for spoilers added later, like the copy of a post in the comments panel.
document.addEventListener("click", function (event) {
  const button = event.target.closest(".spoiler-reveal");
  const box = button && button.closest("[data-spoiler]");
  const text = box && box.querySelector(".spoiler-text");
  if (!text) {
    return;
  }
  box.classList.add("revealed");          // CSS removes the blur
  text.removeAttribute("aria-hidden");     // screen readers can read it now
  text.setAttribute("tabindex", "-1");
  button.remove();
  text.focus();                            // keyboard users land on the review
});
