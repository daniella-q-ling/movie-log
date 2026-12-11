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

// ---------- Photo upload + cropper ----------
// Choosing a photo with the camera circle opens the cropper. The photo sits
// behind a round window (the frame) exactly the size of the avatar preview.
//   - drag (mouse or finger) or arrow keys: move the photo
//   - the slider, or + and -: zoom
// "Save photo" works out which square of the photo is in the window and
// sends it as fractions (crop_x, crop_y, crop_size) with the file.
// Without JavaScript, a plain Upload button sends it and the middle is used.

const photoInput = document.getElementById("photo-file");
const photoForm = document.getElementById("photo-upload");
const cropDialog = document.getElementById("crop-dialog");

if (photoInput && photoForm && cropDialog) {
  const frame = document.getElementById("crop-frame");
  const img = document.getElementById("crop-image");
  const zoomSlider = document.getElementById("crop-zoom");

  // The photo's real size (naturalWidth/Height), and how it's placed:
  //   scale = screen pixels per photo pixel
  //   left/top = where the photo's top-left corner is, inside the frame
  let natW = 0, natH = 0, baseScale = 1, scale = 1, left = 0, top = 0;
  let previewUrl = null;

  const frameSize = () => frame.clientWidth;

  // Keep the photo covering the whole window (no empty gaps at the edges)
  function keepInside() {
    const f = frameSize();
    left = Math.min(0, Math.max(f - natW * scale, left));
    top = Math.min(0, Math.max(f - natH * scale, top));
  }

  function draw() {
    keepInside();
    img.style.width = natW * scale + "px";
    img.style.height = natH * scale + "px";
    img.style.left = left + "px";
    img.style.top = top + "px";
  }

  // Zoom around the middle of the window, so the photo doesn't jump sideways
  function setZoom(zoom) {
    zoom = Math.min(4, Math.max(1, zoom));
    const f = frameSize();
    const middleX = (f / 2 - left) / scale;   // the photo pixel in the middle
    const middleY = (f / 2 - top) / scale;
    scale = baseScale * zoom;
    left = f / 2 - middleX * scale;
    top = f / 2 - middleY * scale;
    zoomSlider.value = zoom;
    draw();
  }

  function startCropper() {
    const f = frameSize();
    natW = img.naturalWidth;
    natH = img.naturalHeight;
    baseScale = f / Math.min(natW, natH);    // zoom 1 = the short side just fits
    scale = baseScale;
    left = (f - natW * scale) / 2;           // start in the middle
    top = (f - natH * scale) / 2;
    zoomSlider.value = 1;
    draw();
    frame.focus();
  }

  function closeCropper() {
    cropDialog.close();
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);       // free the preview's memory
      previewUrl = null;
    }
  }

  // 1. A photo was chosen: show it in the cropper
  photoInput.addEventListener("change", () => {
    const file = photoInput.files[0];
    if (!file) {
      return;
    }
    delete cropDialog.dataset.saving;        // a fresh start (e.g. after Back)
    previewUrl = URL.createObjectURL(file);  // a temporary address for the chosen file
    img.onload = startCropper;
    img.onerror = () => {
      // The browser can't show it (maybe not a photo): let the server explain why
      closeCropper();
      photoForm.requestSubmit();
    };
    cropDialog.showModal();                  // open first, so the frame has its size
    img.src = previewUrl;
  });

  // 2. Dragging, with a mouse or a finger (pointer events cover both)
  let dragging = false, startX = 0, startY = 0, startLeft = 0, startTop = 0;
  frame.addEventListener("pointerdown", (event) => {
    dragging = true;
    startX = event.clientX;
    startY = event.clientY;
    startLeft = left;
    startTop = top;
    frame.setPointerCapture(event.pointerId);  // keep following even outside the frame
  });
  frame.addEventListener("pointermove", (event) => {
    if (!dragging) {
      return;
    }
    left = startLeft + (event.clientX - startX);
    top = startTop + (event.clientY - startY);
    draw();
  });
  frame.addEventListener("pointerup", () => { dragging = false; });
  frame.addEventListener("pointercancel", () => { dragging = false; });

  // 3. Zooming: the slider, the mouse wheel, or + and - keys
  zoomSlider.addEventListener("input", () => setZoom(Number(zoomSlider.value)));
  frame.addEventListener("wheel", (event) => {
    event.preventDefault();
    setZoom(Number(zoomSlider.value) - event.deltaY * 0.002);
  }, { passive: false });

  // 4. Keyboard: arrows move, + and - zoom
  frame.addEventListener("keydown", (event) => {
    const step = 10;
    const moves = { ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] };
    if (moves[event.key]) {
      left += moves[event.key][0];
      top += moves[event.key][1];
      draw();
      event.preventDefault();
    } else if (event.key === "+" || event.key === "=") {
      setZoom(Number(zoomSlider.value) + 0.1);
      event.preventDefault();
    } else if (event.key === "-") {
      setZoom(Number(zoomSlider.value) - 0.1);
      event.preventDefault();
    }
  });

  // 5. Cancel (button, or the Escape key closing the dialog): send nothing
  document.getElementById("crop-cancel").addEventListener("click", closeCropper);
  cropDialog.addEventListener("close", () => {
    if (!cropDialog.dataset.saving) {
      photoInput.value = "";                 // forget the chosen file
    }
  });

  // 6. Save: which square of the photo is in the window, as fractions
  document.getElementById("crop-save").addEventListener("click", () => {
    const f = frameSize();
    // Between 0 and 1 (tiny rounding errors could give 1.0000000000000002)
    const fraction = (value) => Math.min(1, Math.max(0, value));
    document.getElementById("crop-x").value = fraction((-left / scale) / natW);
    document.getElementById("crop-y").value = fraction((-top / scale) / natH);
    document.getElementById("crop-size").value = fraction((f / scale) / natW);
    cropDialog.dataset.saving = "yes";
    closeCropper();
    photoForm.requestSubmit();
  });
}
