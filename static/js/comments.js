// comments.js: tapping a post's speech bubble opens the comments in a panel
// over the page (like Instagram), instead of going to another page.
// In the panel you can read every comment, post your own, or delete one,
// and the panel just refreshes. Nothing reloads.
//
// The server sends the panel's HTML (templates/_comments.html) when asked
// with the header X-Requested-With: fetch. If JavaScript is off or anything
// fails, the bubble is a normal link to the post page's comments.

const sheet = document.getElementById("comments-sheet");

if (sheet && typeof sheet.showModal === "function") {
  const body = sheet.querySelector(".comments-sheet-body");
  const title = sheet.querySelector("#comments-sheet-title");
  let bubble = null;        // the speech bubble that opened the panel

  // Ask the server for the panel (or send a form), and put the answer in it
  async function loadPanel(url, options = {}) {
    const response = await fetch(url, {
      ...options,
      headers: { "X-Requested-With": "fetch" },
    });
    if (response.status === 404 || response.status >= 500) {
      throw new Error("couldn't load comments");
    }
    // The HTML comes from our own server, where Jinja already made every
    // comment safe to show (anything like <b> is shown as text)
    body.innerHTML = await response.text();
    updateCount();
  }

  // The number next to the bubble is only there on your own posts; keep it right
  function updateCount() {
    const panel = body.querySelector(".comments-panel");
    const number = bubble && bubble.querySelector("span");
    if (panel && number) {
      number.textContent = panel.dataset.count;
    }
  }

  // Tapping a speech bubble
  document.addEventListener("click", async function (event) {
    const link = event.target.closest("a[data-comments-url]");
    if (!link) {
      return;
    }
    // On the post page the comments are already there: just jump to them
    if (document.querySelector(`.comments[data-post-id="${link.dataset.postId}"]`)) {
      return;
    }
    event.preventDefault();
    bubble = link;
    try {
      await loadPanel(link.dataset.commentsUrl);
    } catch (error) {
      window.location.href = link.href;       // fall back to the post page
      return;
    }
    sheet.showModal();
    title.focus();                            // screen readers hear "Comments"
    sheet.dispatchEvent(new CustomEvent("mochi:sheet-opened"));   // animations.js slides it up
    const list = body.querySelector(".comments-list");
    if (list) {
      list.scrollTop = list.scrollHeight;     // newest comments are at the bottom
    }
  });

  // Posting or deleting a comment inside the panel
  sheet.addEventListener("submit", async function (event) {
    const form = event.target;
    event.preventDefault();
    if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
      return;                                 // pressed Cancel on "Delete this comment?"
    }
    const button = form.querySelector("button[type=submit]");
    if (button) {
      button.disabled = true;                 // no double posts
    }
    try {
      await loadPanel(form.action, { method: "POST", body: new FormData(form) });
    } catch (error) {
      form.submit();                          // fall back to the normal way
      return;
    }
    // Show the comment you just posted (or the message), and keep typing easy
    const fresh = body.querySelector(".comment-new, .comments-message");
    if (fresh) {
      fresh.scrollIntoView({ block: "nearest" });
    }
    const box = body.querySelector("textarea");
    if (box && form.classList.contains("comment-form")) {
      box.focus();
    }
  });

  // Closing: the ✕ button, tapping outside the panel, or Esc (built in)
  sheet.querySelector(".comments-sheet-close").addEventListener("click", () => sheet.close());
  sheet.addEventListener("click", function (event) {
    if (event.target === sheet) {
      sheet.close();                          // the dark area around the panel
    }
  });
  sheet.addEventListener("close", function () {
    body.replaceChildren();
    if (bubble) {
      bubble.focus();                         // keyboard users go back where they were
    }
  });
}
