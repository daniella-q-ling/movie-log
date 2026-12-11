// spoilers.js: reviews marked "Contains spoilers" are blurred until
// someone presses "Show". (The blur itself is in style.css. If JavaScript
// is off, a <noscript> rule in base.html shows the text instead.)
document.querySelectorAll("[data-spoiler]").forEach(function (box) {
  const text = box.querySelector(".spoiler-text");
  const button = box.querySelector(".spoiler-reveal");
  if (!text || !button) {
    return;
  }
  button.addEventListener("click", function () {
    box.classList.add("revealed");          // CSS removes the blur
    text.removeAttribute("aria-hidden");     // screen readers can read it now
    text.setAttribute("tabindex", "-1");
    button.remove();
    text.focus();                            // keyboard users land on the review
  });
});
