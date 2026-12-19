(() => {
  const photoCountEl = document.getElementById("photo-count");
  const errorBanner = document.getElementById("error-banner");
  const statusBanner = document.getElementById("status-banner");
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("file-input");
  const uploadProgress = document.getElementById("upload-progress");

  const settingsForm = document.getElementById("settings-form");
  const settingInterval = document.getElementById("setting-interval");
  const settingOrder = document.getElementById("setting-order");
  const settingFit = document.getElementById("setting-fit");
  const settingClock = document.getElementById("setting-clock");
  const settingQr = document.getElementById("setting-qr");
  const settingClockPos = document.getElementById("setting-clock-position");
  const settingTitlePos = document.getElementById("setting-title-position");
  const settingClockScale = document.getElementById("setting-clock-scale");
  const settingDateScale = document.getElementById("setting-date-scale");
  const settingTitleScale = document.getElementById("setting-title-scale");
  const settingClockScaleVal = document.getElementById("setting-clock-scale-value");
  const settingDateScaleVal = document.getElementById("setting-date-scale-value");
  const settingTitleScaleVal = document.getElementById("setting-title-scale-value");
  const settingAutoBrightness = document.getElementById("setting-auto-brightness");
  const settingDayStart = document.getElementById("setting-day-start");
  const settingNightStart = document.getElementById("setting-night-start");
  const settingDayBrightness = document.getElementById("setting-day-brightness");
  const settingNightBrightness = document.getElementById("setting-night-brightness");
  const settingDayBrightnessVal = document.getElementById("setting-day-brightness-value");
  const settingNightBrightnessVal = document.getElementById("setting-night-brightness-value");
  const btnTestDay = document.getElementById("btn-test-day");
  const btnTestNight = document.getElementById("btn-test-night");
  const resetTextLayoutBtn = document.getElementById("btn-reset-text-layout");

  const emptyGallery = document.getElementById("empty-gallery");
  const galleryGrid = document.getElementById("gallery-grid");
  const galleryRangeEl = document.getElementById("gallery-range");
  const pageSizeSelect = document.getElementById("page-size-select");
  const paginationTop = document.getElementById("pagination-top");
  const paginationBottom = document.getElementById("pagination-bottom");

  const editDialog = document.getElementById("edit-dialog");
  const editForm = document.getElementById("edit-form");
  const editTitleInput = document.getElementById("edit-title");
  const editFilenameInput = document.getElementById("edit-filename");
  const editCancelBtn = document.getElementById("edit-cancel");

  let editingFilename = null;
  let statusTimer = null;
  let currentPage = 1;
  let pageSize = Number(pageSizeSelect.value) || 24;

  function showError(message) {
    errorBanner.textContent = message;
    errorBanner.classList.remove("hidden");
  }

  function clearError() {
    errorBanner.textContent = "";
    errorBanner.classList.add("hidden");
  }

  function showStatus(message) {
    statusBanner.textContent = message;
    statusBanner.classList.remove("hidden");
    clearTimeout(statusTimer);
    statusTimer = setTimeout(() => {
      statusBanner.classList.add("hidden");
    }, 3000);
  }

  async function apiJson(url, options = {}) {
    const res = await fetch(url, options);
    const contentType = res.headers.get("content-type") || "";
    const payload = contentType.includes("application/json")
      ? await res.json()
      : null;

    if (!res.ok) {
      const detail =
        payload && typeof payload.detail === "string"
          ? payload.detail
          : `Request failed (${res.status})`;
      throw new Error(detail);
    }
    return payload;
  }

  function syncScaleReadouts() {
    settingClockScaleVal.textContent = `${settingClockScale.value}%`;
    settingDateScaleVal.textContent = `${settingDateScale.value}%`;
    settingTitleScaleVal.textContent = `${settingTitleScale.value}%`;
  }

  function syncBrightnessReadouts() {
    settingDayBrightnessVal.textContent = `${settingDayBrightness.value}%`;
    settingNightBrightnessVal.textContent = `${settingNightBrightness.value}%`;
  }

  function populateSettings(settings) {
    settingInterval.value = settings.interval_seconds;
    settingOrder.value = settings.order;
    settingFit.value = settings.fit_mode;
    settingClock.value = settings.clock_format;
    settingQr.checked = Boolean(settings.show_qr);
    settingClockPos.value = settings.clock_position || "bottom-left";
    settingTitlePos.value = settings.title_position || "bottom-right";
    settingClockScale.value = settings.clock_scale ?? 100;
    settingDateScale.value = settings.date_scale ?? 100;
    settingTitleScale.value = settings.title_scale ?? 100;
    settingAutoBrightness.checked = Boolean(settings.auto_brightness);
    settingDayStart.value = settings.day_start || "07:00";
    settingNightStart.value = settings.night_start || "21:00";
    settingDayBrightness.value = settings.day_brightness ?? 80;
    settingNightBrightness.value = settings.night_brightness ?? 20;
    syncScaleReadouts();
    syncBrightnessReadouts();
  }

  function createActionButton(label, className, onClick) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = className;
    btn.textContent = label;
    btn.addEventListener("click", onClick);
    return btn;
  }

  function buildPageNumbers(page, totalPages) {
    const pages = new Set([1, totalPages]);
    for (let p = page - 1; p <= page + 1; p += 1) {
      if (p >= 1 && p <= totalPages) {
        pages.add(p);
      }
    }
    const sorted = Array.from(pages).sort((a, b) => a - b);
    const tokens = [];
    for (let i = 0; i < sorted.length; i += 1) {
      if (i > 0 && sorted[i] - sorted[i - 1] > 1) {
        tokens.push("...");
      }
      tokens.push(sorted[i]);
    }
    return tokens;
  }

  function renderPaginationBar(container, page, totalPages) {
    container.replaceChildren();
    if (totalPages <= 1) {
      container.classList.add("hidden");
      return;
    }
    container.classList.remove("hidden");

    const prevBtn = document.createElement("button");
    prevBtn.type = "button";
    prevBtn.className = "page-btn";
    prevBtn.textContent = "Prev";
    prevBtn.disabled = page <= 1;
    prevBtn.addEventListener("click", () => loadPhotosPage(page - 1));
    container.appendChild(prevBtn);

    buildPageNumbers(page, totalPages).forEach((token) => {
      if (token === "...") {
        const span = document.createElement("span");
        span.className = "page-ellipsis";
        span.textContent = "…";
        container.appendChild(span);
        return;
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = token === page ? "page-btn active" : "page-btn";
      btn.textContent = String(token);
      btn.disabled = token === page;
      btn.addEventListener("click", () => loadPhotosPage(token));
      container.appendChild(btn);
    });

    const nextBtn = document.createElement("button");
    nextBtn.type = "button";
    nextBtn.className = "page-btn";
    nextBtn.textContent = "Next";
    nextBtn.disabled = page >= totalPages;
    nextBtn.addEventListener("click", () => loadPhotosPage(page + 1));
    container.appendChild(nextBtn);
  }

  function renderGallery(pageData) {
    const { items, page, page_size: size, total, total_pages: totalPages } = pageData;
    currentPage = page;

    photoCountEl.textContent = total === 1 ? "1 photo" : `${total} photos`;
    if (total > 0) {
      const start = (page - 1) * size + 1;
      const end = start + items.length - 1;
      galleryRangeEl.textContent = `Showing ${start}–${end} of ${total}`;
    } else {
      galleryRangeEl.textContent = "";
    }

    emptyGallery.classList.toggle("hidden", total > 0);
    renderPaginationBar(paginationTop, page, totalPages);
    renderPaginationBar(paginationBottom, page, totalPages);
    galleryGrid.replaceChildren();

    items.forEach((photo) => {
      const card = document.createElement("article");
      card.className = "photo-card";

      const thumbLink = document.createElement("a");
      thumbLink.className = "thumb-link";
      thumbLink.href = photo.url;
      thumbLink.target = "_blank";
      thumbLink.rel = "noopener";

      const img = document.createElement("img");
      img.src = photo.thumb_url;
      img.alt = photo.title || photo.filename;
      img.loading = "lazy";
      thumbLink.appendChild(img);

      const meta = document.createElement("div");
      meta.className = "photo-meta";

      if (photo.title) {
        const titleEl = document.createElement("div");
        titleEl.className = "photo-title-text";
        titleEl.textContent = photo.title;
        meta.appendChild(titleEl);
      }

      const nameEl = document.createElement("div");
      nameEl.className = "photo-filename";
      nameEl.textContent = photo.filename;
      meta.appendChild(nameEl);

      const actions = document.createElement("div");
      actions.className = "photo-actions";

      actions.appendChild(
        createActionButton("Edit", "btn btn-secondary btn-sm", () => {
          editingFilename = photo.filename;
          editTitleInput.value = photo.title || "";
          editFilenameInput.value = photo.filename;
          editDialog.showModal();
        })
      );

      actions.appendChild(
        createActionButton("Rotate L", "btn btn-secondary btn-sm", () =>
          rotatePhoto(photo.filename, "ccw")
        )
      );

      actions.appendChild(
        createActionButton("Rotate R", "btn btn-secondary btn-sm", () =>
          rotatePhoto(photo.filename, "cw")
        )
      );

      actions.appendChild(
        createActionButton("Delete", "btn btn-danger btn-sm", () =>
          deletePhoto(photo.filename)
        )
      );

      card.append(thumbLink, meta, actions);
      galleryGrid.appendChild(card);
    });
  }

  async function loadSettings() {
    const settings = await apiJson("/api/settings", { cache: "no-store" });
    populateSettings(settings);
  }

  async function loadPhotosPage(page = currentPage) {
    const data = await apiJson(
      `/api/photos/page?page=${encodeURIComponent(page)}&page_size=${encodeURIComponent(pageSize)}`,
      { cache: "no-store" }
    );
    renderGallery(data);
  }

  async function loadAll() {
    await Promise.all([loadSettings(), loadPhotosPage(currentPage)]);
  }

  async function uploadFiles(fileList) {
    const files = Array.from(fileList || []);
    if (files.length === 0) return;

    clearError();
    uploadProgress.textContent = `Uploading ${files.length} photo${files.length === 1 ? "" : "s"}...`;
    uploadProgress.classList.remove("hidden");

    const formData = new FormData();
    files.forEach((file) => formData.append("files", file));

    try {
      const uploaded = await apiJson("/api/photos", {
        method: "POST",
        body: formData,
      });
      showStatus(
        `Uploaded ${uploaded.length} photo${uploaded.length === 1 ? "" : "s"}.`
      );
      await loadPhotosPage(1);
    } catch (err) {
      showError(err.message);
    } finally {
      uploadProgress.classList.add("hidden");
      fileInput.value = "";
    }
  }

  async function rotatePhoto(filename, direction) {
    clearError();
    try {
      await apiJson(`/api/photos/${encodeURIComponent(filename)}/rotate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ direction }),
      });
      await loadPhotosPage(currentPage);
    } catch (err) {
      showError(err.message);
    }
  }

  async function deletePhoto(filename) {
    if (!window.confirm(`Delete "${filename}"?`)) return;
    clearError();
    try {
      await apiJson(`/api/photos/${encodeURIComponent(filename)}`, {
        method: "DELETE",
      });
      showStatus(`Deleted ${filename}.`);
      await loadPhotosPage(currentPage);
    } catch (err) {
      showError(err.message);
    }
  }

  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      fileInput.click();
    }
  });
  fileInput.addEventListener("change", () => uploadFiles(fileInput.files));

  dropzone.addEventListener("dragover", (event) => {
    event.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => {
    dropzone.classList.remove("dragover");
  });
  dropzone.addEventListener("drop", (event) => {
    event.preventDefault();
    dropzone.classList.remove("dragover");
    uploadFiles(event.dataTransfer.files);
  });

  document.querySelectorAll(".chip[data-interval]").forEach((chip) => {
    chip.addEventListener("click", () => {
      settingInterval.value = chip.dataset.interval;
    });
  });

  [settingClockScale, settingDateScale, settingTitleScale].forEach((input) => {
    input.addEventListener("input", syncScaleReadouts);
  });

  [settingDayBrightness, settingNightBrightness].forEach((input) => {
    input.addEventListener("input", syncBrightnessReadouts);
  });

  async function testBrightness(percent, label) {
    clearError();
    try {
      const res = await apiJson("/api/brightness/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ percent: Number(percent) }),
      });
      showStatus(`Applied ${label} brightness (${res.brightness}%).`);
    } catch (err) {
      showError(err.message);
    }
  }

  btnTestDay.addEventListener("click", () => {
    testBrightness(settingDayBrightness.value, "day");
  });

  btnTestNight.addEventListener("click", () => {
    testBrightness(settingNightBrightness.value, "night");
  });

  resetTextLayoutBtn.addEventListener("click", () => {
    settingClockPos.value = "bottom-left";
    settingTitlePos.value = "bottom-right";
    settingClockScale.value = 100;
    settingDateScale.value = 100;
    settingTitleScale.value = 100;
    syncScaleReadouts();
  });

  pageSizeSelect.addEventListener("change", () => {
    pageSize = Number(pageSizeSelect.value) || 24;
    loadPhotosPage(1).catch((err) => showError(err.message));
  });

  settingsForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearError();
    try {
      const payload = {
        interval_seconds: Number(settingInterval.value),
        order: settingOrder.value,
        fit_mode: settingFit.value,
        clock_format: settingClock.value,
        show_qr: settingQr.checked,
        clock_position: settingClockPos.value,
        title_position: settingTitlePos.value,
        clock_scale: Number(settingClockScale.value),
        date_scale: Number(settingDateScale.value),
        title_scale: Number(settingTitleScale.value),
        auto_brightness: settingAutoBrightness.checked,
        day_start: settingDayStart.value,
        night_start: settingNightStart.value,
        day_brightness: Number(settingDayBrightness.value),
        night_brightness: Number(settingNightBrightness.value),
      };
      const saved = await apiJson("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      populateSettings(saved);
      showStatus("Settings saved.");
    } catch (err) {
      showError(err.message);
    }
  });

  editCancelBtn.addEventListener("click", () => {
    editDialog.close();
  });

  editForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!editingFilename) return;
    clearError();
    try {
      await apiJson(`/api/photos/${encodeURIComponent(editingFilename)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: editTitleInput.value,
          new_filename: editFilenameInput.value,
        }),
      });
      editDialog.close();
      showStatus("Photo updated.");
      await loadPhotosPage(currentPage);
    } catch (err) {
      showError(err.message);
    }
  });

  function connectEvents() {
    const events = new EventSource("/api/events");
    events.addEventListener("update", () => {
      loadAll().catch(() => {});
    });
  }

  loadAll()
    .then(connectEvents)
    .catch((err) => showError(err.message));
})();
