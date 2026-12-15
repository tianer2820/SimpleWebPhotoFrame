(() => {
  const stage = document.getElementById("stage");
  const slideLayers = [
    document.getElementById("slide-a"),
    document.getElementById("slide-b"),
  ];
  const emptyState = document.getElementById("empty-state");
  const emptyPortalLink = document.getElementById("empty-portal-link");
  const qrCard = document.getElementById("qr-card");
  const qrUrlEl = document.getElementById("qr-url");
  const clockEl = document.getElementById("clock");
  const dateEl = document.getElementById("date");
  const clockBlockEl = document.getElementById("clock-block");
  const titleEl = document.getElementById("photo-title");
  const topScrimEl = document.getElementById("top-scrim");
  const bottomScrimEl = document.getElementById("bottom-scrim");
  const overlayLayer = document.getElementById("overlay-layer");
  const toastEl = document.getElementById("toast");

  const btnPrev = document.getElementById("btn-prev");
  const btnPlay = document.getElementById("btn-play");
  const btnNext = document.getElementById("btn-next");
  const btnQr = document.getElementById("btn-qr");
  const btnFullscreen = document.getElementById("btn-fullscreen");

  const state = {
    rawPhotos: [],
    playlist: [],
    settings: {
      interval_seconds: 10,
      order: "newest",
      fit_mode: "fit",
      clock_format: "24h",
      show_qr: true,
      clock_position: "bottom-left",
      title_position: "bottom-right",
      clock_scale: 100,
      date_scale: 100,
      title_scale: 100,
    },
    portalUrl: "",
    currentIndex: -1,
    activeLayer: 0,
    paused: false,
    qrOverride: null,
    slideTimer: null,
    idleTimer: null,
    toastTimer: null,
    renderToken: 0,
  };

  function showToast(message) {
    toastEl.textContent = message;
    toastEl.classList.remove("hidden");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      toastEl.classList.add("hidden");
    }, 2800);
  }

  function updateClock() {
    const now = new Date();
    const use12h = state.settings.clock_format === "12h";
    clockEl.textContent = now.toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      hour12: use12h,
    });
    dateEl.textContent = now.toLocaleDateString([], {
      weekday: "long",
      month: "long",
      day: "numeric",
      year: "numeric",
    });
  }

  function isFullscreen() {
    return Boolean(
      document.fullscreenElement || document.webkitFullscreenElement
    );
  }

  function syncFullscreenButton() {
    btnFullscreen.textContent = isFullscreen()
      ? "Exit Fullscreen"
      : "Fullscreen";
  }

  async function toggleFullscreen() {
    try {
      if (isFullscreen()) {
        if (document.exitFullscreen) {
          await document.exitFullscreen();
        } else if (document.webkitExitFullscreen) {
          document.webkitExitFullscreen();
        }
      } else {
        const target = document.documentElement;
        if (target.requestFullscreen) {
          await target.requestFullscreen();
        } else if (target.webkitRequestFullscreen) {
          target.webkitRequestFullscreen();
        } else {
          showToast("Fullscreen is not supported by this browser.");
        }
      }
    } catch {
      showToast("Browser blocked fullscreen. Try clicking Fullscreen or pressing F.");
    }
    syncFullscreenButton();
  }

  function wakeHud(timeoutMs = 3500) {
    stage.classList.remove("idle");
    clearTimeout(state.idleTimer);
    state.idleTimer = setTimeout(() => {
      stage.classList.add("idle");
    }, timeoutMs);
  }

  function buildPlaylist(photos, order) {
    const copy = [...photos];
    if (order === "oldest") {
      copy.sort(
        (a, b) =>
          a.modified_at - b.modified_at ||
          a.filename.localeCompare(b.filename)
      );
    } else if (order === "name") {
      copy.sort((a, b) =>
        a.filename.localeCompare(b.filename, undefined, { numeric: true })
      );
    } else if (order === "shuffle") {
      for (let i = copy.length - 1; i > 0; i -= 1) {
        const j = Math.floor(Math.random() * (i + 1));
        [copy[i], copy[j]] = [copy[j], copy[i]];
      }
    } else {
      copy.sort(
        (a, b) =>
          b.modified_at - a.modified_at ||
          a.filename.localeCompare(b.filename)
      );
    }
    return copy;
  }

  function clampScale(value) {
    const num = Number(value);
    if (!Number.isFinite(num)) return 1;
    return Math.min(2.0, Math.max(0.5, num / 100));
  }

  function getSlot(position, fallback) {
    return (
      overlayLayer.querySelector(`[data-slot="${position}"]`) ||
      overlayLayer.querySelector(`[data-slot="${fallback}"]`)
    );
  }

  function applySettingsToDom() {
    document.body.classList.toggle(
      "fit-mode-cover",
      state.settings.fit_mode === "cover"
    );
    document.body.classList.toggle(
      "fit-mode-fit",
      state.settings.fit_mode !== "cover"
    );

    const clockPos = state.settings.clock_position || "bottom-left";
    const titlePos = state.settings.title_position || "bottom-right";

    const clockSlot = getSlot(clockPos, "bottom-left");
    const titleSlot = getSlot(titlePos, "bottom-right");
    if (clockSlot && clockBlockEl.parentElement !== clockSlot) {
      clockSlot.appendChild(clockBlockEl);
    }
    if (titleSlot && titleEl.parentElement !== titleSlot) {
      titleSlot.appendChild(titleEl);
    }
    const topRightSlot = getSlot("top-right", "top-right");
    if (topRightSlot && qrCard.parentElement === topRightSlot) {
      topRightSlot.prepend(qrCard);
    }

    stage.style.setProperty("--clock-scale", clampScale(state.settings.clock_scale));
    stage.style.setProperty("--date-scale", clampScale(state.settings.date_scale));
    stage.style.setProperty("--title-scale", clampScale(state.settings.title_scale));

    const hasTop =
      clockPos.startsWith("top-") || titlePos.startsWith("top-");
    const hasBottom =
      clockPos.startsWith("bottom-") || titlePos.startsWith("bottom-");
    topScrimEl.classList.toggle("hidden", !hasTop);
    bottomScrimEl.classList.toggle("hidden", !hasBottom);

    updateClock();
    updateQrVisibility();
  }

  function updateQrVisibility() {
    const hasPhotos = state.playlist.length > 0;
    const desired =
      state.qrOverride !== null ? state.qrOverride : state.settings.show_qr;
    qrCard.classList.toggle("hidden", !hasPhotos || !desired);
    qrUrlEl.textContent = state.portalUrl || `${window.location.origin}/portal`;
    emptyPortalLink.textContent = state.portalUrl
      ? `Open ${state.portalUrl}`
      : "Open Upload Portal";
  }

  function setTitleOverlay(photo) {
    if (photo && photo.title && photo.title.trim()) {
      titleEl.textContent = photo.title.trim();
      titleEl.classList.remove("hidden");
    } else {
      titleEl.textContent = "";
      titleEl.classList.add("hidden");
    }
  }

  function preloadAndShow(photo) {
    const token = ++state.renderToken;
    const preloader = new Image();
    preloader.onload = () => {
      if (token !== state.renderToken) return;
      const nextLayerIndex = state.activeLayer === 0 ? 1 : 0;
      const nextLayer = slideLayers[nextLayerIndex];
      const prevLayer = slideLayers[state.activeLayer];

      const bg = nextLayer.querySelector(".bg-blur");
      const fg = nextLayer.querySelector(".fg-photo");
      bg.src = photo.url;
      fg.src = photo.url;
      fg.alt = photo.title || photo.filename;

      nextLayer.classList.add("active");
      prevLayer.classList.remove("active");
      state.activeLayer = nextLayerIndex;
      setTitleOverlay(photo);
    };
    preloader.onerror = () => {
      if (token !== state.renderToken) return;
      showToast(`Could not load ${photo.filename}`);
    };
    preloader.src = photo.url;
  }

  function showSlideAt(index) {
    if (state.playlist.length === 0) {
      state.currentIndex = -1;
      slideLayers.forEach((layer) => layer.classList.remove("active"));
      emptyState.classList.remove("hidden");
      setTitleOverlay(null);
      updateQrVisibility();
      return;
    }

    emptyState.classList.add("hidden");
    updateQrVisibility();
    const wrapped =
      ((index % state.playlist.length) + state.playlist.length) %
      state.playlist.length;
    state.currentIndex = wrapped;
    preloadAndShow(state.playlist[wrapped]);
  }

  function scheduleNextSlide() {
    clearTimeout(state.slideTimer);
    if (state.paused || state.playlist.length <= 1) return;
    const delayMs = Math.max(3, Number(state.settings.interval_seconds) || 10) * 1000;
    state.slideTimer = setTimeout(() => {
      showSlideAt(state.currentIndex + 1);
      scheduleNextSlide();
    }, delayMs);
  }

  function stepSlide(delta) {
    if (state.playlist.length === 0) return;
    showSlideAt(state.currentIndex + delta);
    scheduleNextSlide();
  }

  function togglePause() {
    state.paused = !state.paused;
    btnPlay.textContent = state.paused ? "Play" : "Pause";
    scheduleNextSlide();
  }

  async function refreshState() {
    const res = await fetch("/api/state", { cache: "no-store" });
    if (!res.ok) {
      throw new Error(`Failed to fetch state (${res.status})`);
    }
    const data = await res.json();

    const prevPhoto =
      state.currentIndex >= 0 ? state.playlist[state.currentIndex] : null;
    const orderChanged = data.settings.order !== state.settings.order;

    state.rawPhotos = data.photos;
    state.settings = data.settings;
    state.portalUrl = data.portal_url;
    state.qrOverride = null;

    applySettingsToDom();

    if (
      orderChanged ||
      state.playlist.length === 0 ||
      state.settings.order !== "shuffle"
    ) {
      state.playlist = buildPlaylist(state.rawPhotos, state.settings.order);
    } else {
      // Preserve existing shuffle order for remaining photos and append new ones.
      const byName = new Map(state.rawPhotos.map((p) => [p.filename, p]));
      const kept = state.playlist
        .filter((p) => byName.has(p.filename))
        .map((p) => byName.get(p.filename));
      const keptNames = new Set(kept.map((p) => p.filename));
      const added = state.rawPhotos.filter((p) => !keptNames.has(p.filename));
      state.playlist = [...kept, ...added];
    }

    if (state.playlist.length === 0) {
      showSlideAt(-1);
      scheduleNextSlide();
      return;
    }

    if (prevPhoto) {
      const idx = state.playlist.findIndex(
        (p) => p.filename === prevPhoto.filename
      );
      if (idx !== -1) {
        state.currentIndex = idx;
        const current = state.playlist[idx];
        if (current.version !== prevPhoto.version) {
          preloadAndShow(current);
        } else {
          setTitleOverlay(current);
        }
        updateQrVisibility();
        scheduleNextSlide();
        return;
      }
    }

    const fallbackIndex =
      state.currentIndex >= 0
        ? Math.min(state.currentIndex, state.playlist.length - 1)
        : 0;
    showSlideAt(fallbackIndex);
    scheduleNextSlide();
  }

  function connectEvents() {
    const events = new EventSource("/api/events");
    events.addEventListener("update", () => {
      refreshState().catch(() => {});
    });
    events.onerror = () => {
      // EventSource reconnects automatically; refresh once back.
    };
  }

  btnPrev.addEventListener("click", () => stepSlide(-1));
  btnNext.addEventListener("click", () => stepSlide(1));
  btnPlay.addEventListener("click", togglePause);
  btnQr.addEventListener("click", () => {
    const currentVisible =
      state.qrOverride !== null ? state.qrOverride : state.settings.show_qr;
    state.qrOverride = !currentVisible;
    updateQrVisibility();
  });
  btnFullscreen.addEventListener("click", toggleFullscreen);

  stage.addEventListener("dblclick", (event) => {
    if (event.target.closest("#hud") || event.target.closest("#empty-state")) {
      return;
    }
    toggleFullscreen();
  });

  ["mousemove", "touchstart", "keydown"].forEach((evt) => {
    window.addEventListener(evt, () => wakeHud(3500), { passive: true });
  });

  window.addEventListener("keydown", (event) => {
    if (event.key === "ArrowRight") {
      stepSlide(1);
    } else if (event.key === "ArrowLeft") {
      stepSlide(-1);
    } else if (event.key === " ") {
      event.preventDefault();
      togglePause();
    } else if (event.key.toLowerCase() === "f") {
      toggleFullscreen();
    } else if (event.key.toLowerCase() === "q") {
      btnQr.click();
    }
  });

  document.addEventListener("fullscreenchange", syncFullscreenButton);
  document.addEventListener("webkitfullscreenchange", syncFullscreenButton);

  updateClock();
  setInterval(updateClock, 1000);
  wakeHud(4000);
  syncFullscreenButton();

  refreshState()
    .then(connectEvents)
    .catch((err) => showToast(err.message));
})();
