// likes.js: pressing a heart likes/unlikes WITHOUT reloading the page.
// It sends the same form in the background (fetch), then updates the heart
// from the server's answer. The "pop" animation itself is in animations.js:
// this file just announces "mochi:liked" when a like goes through.
// If JavaScript is off, or anything goes wrong, the form is sent the normal
// way instead (the page reloads), so liking always works.

document.addEventListener("submit", async function (event) {
  const form = event.target.closest(".like-form");
  if (!form) {
    return;                              // some other form: leave it alone
  }
  event.preventDefault();                // we'll send it ourselves

  const button = form.querySelector(".like-button");
  if (button.dataset.busy) {
    return;                              // a double-click: wait for the first one
  }
  button.dataset.busy = "yes";

  try {
    const response = await fetch(form.action, {
      method: "POST",
      body: new FormData(form),          // includes the hidden csrf_token
      headers: { "X-Requested-With": "fetch" },
    });
    if (!response.ok) {
      form.submit();                     // e.g. "slow down": the normal way shows the message
      return;
    }
    showLike(form, button, await response.json());
  } catch (error) {
    form.submit();                       // network trouble: fall back to the normal way
  } finally {
    delete button.dataset.busy;
  }
});

function showLike(form, button, answer) {
  const liked = answer.liked;
  // Next press does the opposite
  form.action = liked ? form.dataset.unlikeUrl : form.dataset.likeUrl;

  button.classList.toggle("liked", liked);
  button.setAttribute("aria-pressed", liked ? "true" : "false");
  button.querySelector("svg").setAttribute("fill", liked ? "currentColor" : "none");

  // The number is only sent to the post's owner (null for everyone else)
  let label = liked ? "Unlike" : "Like";
  if (answer.like_count !== null) {
    const count = answer.like_count;
    label += ` (${count} ${count === 1 ? "like" : "likes"})`;
    let number = button.querySelector("span");
    if (number) {
      number.textContent = count;
    }
  }
  button.setAttribute("aria-label", label);

  if (liked) {
    // animations.js listens for this and plays the pop
    button.dispatchEvent(new CustomEvent("mochi:liked", { bubbles: true }));
  }
}
