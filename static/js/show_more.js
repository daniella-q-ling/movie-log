// show_more.js: long lists show only a few rows at first, with a
// "Show more" button that reveals more each time it's pressed.
//
// Use it on a list:  <ol data-show-first="5" data-show-step="10">
// Without JavaScript nothing is hidden, so every row still shows.
document.querySelectorAll("[data-show-first]").forEach(function (list) {
  const rows = Array.from(list.children);
  const step = Number(list.dataset.showStep) || 10;
  let shown = Number(list.dataset.showFirst) || 5;
  if (rows.length <= shown) {
    return; // short list: nothing to hide
  }

  const button = document.createElement("button");
  button.type = "button";
  button.className = "secondary outline show-more";
  list.after(button);

  function update() {
    rows.forEach(function (row, i) {
      row.hidden = i >= shown;
    });
    const left = rows.length - shown;
    if (left <= 0) {
      button.remove(); // everything is showing
    } else {
      button.textContent = "Show more";
    }
  }

  button.addEventListener("click", function () {
    const firstNew = rows[shown];
    shown += step;
    update();
    // Keyboard users land on the new rows. The row may BE the link (the
    // posts grid's tiles) or hold one (list rows).
    const target = firstNew.matches("a") ? firstNew : firstNew.querySelector("a");
    if (target) {
      target.focus();
    }
  });

  update();
});
