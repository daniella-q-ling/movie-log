// comments.js: tapping a post's speech bubble opens the comments in a panel
// over the page (like Instagram), instead of going to another page.
// In the panel you can read every comment, post your own, or delete one,
// and the panel just refreshes. Nothing reloads.
//
// The server sends the panel's HTML (templates/_comments.html) when asked
// with the header X-Requested-With: fetch. If JavaScript is off or anything
// fails, the bubble is a normal link to the post page's comments.

//
// Where the post goes while the panel is open (like Instagram): a COPY of
// the post sits inside the full-screen panel, next to the comments.
//   Wide screens (900px+): post on the left, comments on the right (50/50).
//   Phones: post on top (a quarter of the screen), comments below.

const sheet = document.getElementById("comments-sheet");

if (sheet && typeof sheet.showModal === "function") {
  const body = sheet.querySelector(".comments-sheet-body");
  const title = sheet.querySelector("#comments-sheet-title");
  const postSpot = sheet.querySelector(".comments-sheet-post");
  let bubble = null;        // the speech bubble that opened the panel
  let card = null;          // the post it belongs to (on the page)

  // Put a copy of the post in the panel (left on wide screens, top on phones)
  function showPostCopy() {
    postSpot.replaceChildren();
    sheet.classList.remove("with-post");
    if (!card) {
      return;
    }
    const copy = card.cloneNode(true);
    // ids must be unique on the page, so the copy's are removed
    copy.removeAttribute("id");
    copy.querySelectorAll("[id]").forEach((el) => el.removeAttribute("id"));
    postSpot.appendChild(copy);
    sheet.classList.add("with-post");
  }

  // When the panel closes, the post on the page catches up with any like
  // made on the copy (same heart, same form)
  function syncLikeBack() {
    const copied = postSpot.querySelector(".like-form");
    const pageCard = card;
    if (!copied || !pageCard) {
      return;
    }
    const copyAcross = function () {
      const original = pageCard.querySelector(".like-form");
      if (original) {
        original.replaceWith(copied.cloneNode(true));
      }
    };
    copyAcross();
    // If the like is still on its way (likes.js marks the heart data-busy),
    // copy it across again once the answer arrives
    const heart = copied.querySelector(".like-button");
    if (heart && heart.dataset.busy) {
      const watcher = new MutationObserver(function () {
        if (!heart.dataset.busy) {
          watcher.disconnect();
          copyAcross();
        }
      });
      watcher.observe(heart, { attributes: true, attributeFilter: ["data-busy"] });
    }
  }

  // Ask the server for the panel (or send a form), and put the answer in it
  async function loadPanel(url, options = {}) {
    const response = await fetch(url, {
      ...options,
      headers: { "X-Requested-With": "fetch" },
    });
    // Only show real panel answers. Anything else (a login page after a
    // redirect, an error page, "not found") means: fall back to the post page.
    if (response.headers.get("X-Mochi-Panel") !== "1") {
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
    // The bubble on the post copy inside the panel: just go to the comment box
    if (sheet.contains(link)) {
      event.preventDefault();
      const box = body.querySelector("textarea");
      if (box) {
        box.focus();
      }
      return;
    }
    // On the post page the comments are already there: just jump to them
    if (document.querySelector(`.comments[data-post-id="${link.dataset.postId}"]`)) {
      return;
    }
    event.preventDefault();
    bubble = link;
    card = link.closest(".post-card");
    try {
      await loadPanel(link.dataset.commentsUrl);
    } catch (error) {
      window.location.href = link.href;       // fall back to the post page
      return;
    }
    // animations.js remembers where the post is on the page (for the Flip)
    sheet.dispatchEvent(new CustomEvent("mochi:sheet-will-open", { detail: { card } }));
    showPostCopy();
    sheet.showModal();
    title.focus();                            // screen readers hear "Comments"
    // animations.js flies the post in (wide screens) or slides the sheet up (phones)
    sheet.dispatchEvent(new CustomEvent("mochi:sheet-opened", {
      detail: { card, copy: postSpot.querySelector(".post-card") },
    }));
    const list = body.querySelector(".comments-list");
    if (list) {
      list.scrollTop = list.scrollHeight;     // newest comments are at the bottom
    }
  });

  // Posting or deleting a comment inside the panel. (Other forms, like the
  // heart on the post copy, are left to their own scripts: likes.js.)
  sheet.addEventListener("submit", async function (event) {
    const form = event.target;
    if (!body.contains(form)) {
      return;
    }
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
      // Fall back to the post page. (Not sending the form again: it may
      // already have worked, and a second send could post it twice.)
      window.location.href = bubble ? bubble.href : window.location.href;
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

  // Closing: the ✕ button, tapping outside the panel, or Esc.
  // animations.js can say "wait, I'll animate it closed first" (by calling
  // preventDefault on mochi:sheet-closing), then calls finish() when done.
  // If it doesn't (reduced motion, GSAP didn't load), it closes straight away.
  let closing = false;
  function requestClose() {
    if (!sheet.open || closing) {
      return;
    }
    closing = true;
    const finish = function () {
      closing = false;
      if (sheet.open) {
        sheet.close();
      }
    };
    const event = new CustomEvent("mochi:sheet-closing", {
      cancelable: true,
      detail: { card, copy: postSpot.querySelector(".post-card"), finish },
    });
    if (sheet.dispatchEvent(event)) {
      finish();                               // nobody is animating: close now
    }
  }
  sheet.querySelector(".comments-sheet-close").addEventListener("click", requestClose);
  sheet.addEventListener("click", function (event) {
    if (event.target === sheet) {
      requestClose();                         // the dark area around the panel
    }
  });
  sheet.addEventListener("cancel", function (event) {
    event.preventDefault();                   // Esc: close the gentle way too
    requestClose();
  });
  sheet.addEventListener("close", function () {
    closing = false;
    if (card) {
      card.style.visibility = "";             // safety: the post is always back on the page
    }
    syncLikeBack();
    body.replaceChildren();
    postSpot.replaceChildren();
    sheet.classList.remove("with-post");
    if (bubble) {
      bubble.focus();                         // keyboard users go back where they were
    }
  });
}
