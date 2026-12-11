// settings.js: checks the "type your username" box on the Delete account
// card BEFORE the form is sent. If it doesn't match, the page doesn't reload:
// a red message shows right under the box instead.
// (The server checks too, in case JavaScript is off.)

const deleteForm = document.querySelector(".delete-form");

if (deleteForm) {
  const input = deleteForm.querySelector('input[name="confirm"]');
  const error = document.getElementById("delete-error");
  const username = deleteForm.dataset.username; // from data-username="..."

  deleteForm.addEventListener("submit", (event) => {
    // Capitals don't matter, same as on the server
    if (input.value.trim().toLowerCase() !== username.toLowerCase()) {
      event.preventDefault();               // stop the form from being sent
      error.hidden = false;                 // show the red message
      input.setAttribute("aria-invalid", "true"); // Pico draws the box in red
      input.focus();
    }
  });

  // As soon as they start fixing it, clear the red
  input.addEventListener("input", () => {
    error.hidden = true;
    input.removeAttribute("aria-invalid");
  });
}
