// confirm.js: any form with a data-confirm="..." attribute asks
// "Are you sure?" (with that message) before it's sent.
// Used for buttons that delete things, so one mis-click can't remove them.
document.querySelectorAll("form[data-confirm]").forEach(function (form) {
  form.addEventListener("submit", function (event) {
    if (!window.confirm(form.dataset.confirm)) {
      event.preventDefault();   // they pressed Cancel: don't send the form
    }
  });
});
