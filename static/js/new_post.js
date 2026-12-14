// new_post.js: on the New post page, shows little previews of the photos
// you picked, and stops you picking more than the limit (4). The server
// checks everything again; this just helps before you press Share.

const postPhotoInput = document.querySelector(".new-post-form .photo-input");

if (postPhotoInput) {
  const previews = document.querySelector(".photo-previews");
  const message = document.querySelector(".photo-message");
  const max = Number(postPhotoInput.dataset.max) || 4;
  let previewUrls = [];

  postPhotoInput.addEventListener("change", function () {
    // Free the old previews' temporary addresses
    previewUrls.forEach((url) => URL.revokeObjectURL(url));
    previewUrls = [];
    previews.replaceChildren();
    message.textContent = "";

    const files = Array.from(postPhotoInput.files);
    if (files.length > max) {
      message.textContent = `You can add up to ${max} photos. Please pick again.`;
      postPhotoInput.value = "";             // clears the choice
      return;
    }
    if (files.length > 0) {
      message.textContent = files.length === 1 ? "1 photo chosen." : `${files.length} photos chosen.`;
    }
    files.forEach(function (file) {
      const url = URL.createObjectURL(file);   // a temporary address for the chosen file
      previewUrls.push(url);
      const img = document.createElement("img");
      img.src = url;
      img.alt = "";
      previews.appendChild(img);
    });
  });
}
