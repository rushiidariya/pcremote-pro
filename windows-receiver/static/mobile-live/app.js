(() => {
  "use strict";

  const params = new URLSearchParams(window.location.search);
  const PIN = params.get("pin") || localStorage.getItem("rc_live_pin") || "";
  if (PIN) localStorage.setItem("rc_live_pin", PIN);

  const HOST = window.location.host;
  const WS_PROTO = window.location.protocol === "https:" ? "wss:" : "ws:";

  // Native iOS WKWebView bridge
  function callNative(action, payload = {}) {
    try {
      const handler = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.rcontrol;
      if (handler) {
        handler.postMessage({ action, ...payload });
        return true;
      }
    } catch (_) {}
    return false;
  }

  function haptic(style = "light") {
    callNative("haptic", { style });
  }

  // Persisted settings
  let sensitivity = parseFloat(localStorage.getItem("rc_live_sens") || "3.0");
  if (!Number.isFinite(sensitivity)) sensitivity = 3.0;

  const GESTURE_DEFS = [
    ["tapClick", "1-Finger Tap to Click", true],
    ["doubleTap", "1-Finger Double-Tap", true],
    ["twoFingerRightClick", "2-Finger / 2-Thumb Right-Click", true],
    ["twoFingerScroll", "2-Finger Smooth Scroll", true],
    ["twoFingerPinch", "2-Finger Pinch Zoom", true],
    ["threeFingerTap", "3-Finger Tap (Windows Search)", true],
    ["threeFingerSwipeUp", "3-Finger Swipe Up (Task View)", true],
    ["threeFingerSwipeDown", "3-Finger Swipe Down (Show Desktop)", true],
    ["threeFingerSwipeLR", "3-Finger Swipe Left/Right (Switch Apps)", true],
    ["fourFingerTap", "4-Finger Tap (Notification Center)", true],
    ["fourFingerSwipeLR", "4-Finger Swipe Left/Right (Virtual Desktops)", true],
  ];

  let gesturePrefs = {};
  try {
    gesturePrefs = JSON.parse(localStorage.getItem("rc_live_gestures") || "{}");
  } catch (_) {}
  for (const [k, , defVal] of GESTURE_DEFS) {
    if (typeof gesturePrefs[k] !== "boolean") gesturePrefs[k] = defVal;
  }

  function saveGestures() {
    localStorage.setItem("rc_live_gestures", JSON.stringify(gesturePrefs));
  }

  // WebSocket Control Connection
  let ws = null;
  let reconnectTimer = null;
  let pingTimer = null;
  const statusDot = document.getElementById("status-dot");
  const statusLabel = document.getElementById("status-label");

  function setStatus(online, text) {
    statusDot.className = "dot " + (online ? "online" : "offline");
    statusLabel.textContent = text;
  }

  function send(obj) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(obj));
    }
  }

  function connectWS() {
    if (!PIN) {
      setStatus(false, "Tap to Pair");
      return;
    }
    const url = `${WS_PROTO}//${HOST}/ws/control?pin=${encodeURIComponent(PIN)}`;
    try {
      ws = new WebSocket(url);
    } catch (_) {
      setStatus(false, "Offline");
      return;
    }

    ws.onopen = () => {
      setStatus(true, "Connected (Live)");
      if (pingTimer) clearInterval(pingTimer);
      pingTimer = setInterval(() => send({ type: "ping", ts: Date.now() }), 4000);
    };

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "pong" && msg.ts) {
          const ms = Math.max(1, Date.now() - Number(msg.ts));
          setStatus(true, `Live • ${ms} ms`);
        }
      } catch (_) {}
    };

    ws.onclose = () => {
      setStatus(false, "Reconnecting…");
      if (pingTimer) clearInterval(pingTimer);
      if (reconnectTimer) clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(connectWS, 1500);
    };

    ws.onerror = () => {
      try { ws.close(); } catch (_) {}
    };
  }

  // Multi-Touch Precision Trackpad (matching v3.3 two-thumb right-click & smooth scroll)
  const pad = document.getElementById("trackpad");
  let activeTouches = new Map();
  let maxTouchesInSession = 0;
  let sessionStartTime = 0;
  let sessionMoved = false;
  let isScrolling = false;
  let lastCentroid = null;
  let lastPinchDist = null;
  let multiStartCentroid = null;
  let multiSwipeFired = false;
  let lastTapTime = 0;

  function centroidOf(map) {
    let sx = 0, sy = 0, n = 0;
    for (const t of map.values()) {
      sx += t.x;
      sy += t.y;
      n++;
    }
    return n > 0 ? { x: sx / n, y: sy / n } : null;
  }

  function distTwo(map) {
    const arr = Array.from(map.values());
    if (arr.length < 2) return null;
    return Math.hypot(arr[0].x - arr[1].x, arr[0].y - arr[1].y);
  }

  pad.addEventListener("touchstart", (e) => {
    e.preventDefault();
    callNative("touchActivity");
    if (activeTouches.size === 0) {
      maxTouchesInSession = 0;
      sessionStartTime = performance.now();
      sessionMoved = false;
      isScrolling = false;
      multiSwipeFired = false;
      multiStartCentroid = null;
    }
    for (const t of e.changedTouches) {
      activeTouches.set(t.identifier, {
        x: t.clientX,
        y: t.clientY,
        startX: t.clientX,
        startY: t.clientY,
      });
    }
    if (activeTouches.size > maxTouchesInSession) {
      maxTouchesInSession = activeTouches.size;
    }
    lastCentroid = centroidOf(activeTouches);
    if (activeTouches.size >= 2) {
      multiStartCentroid = lastCentroid;
      lastPinchDist = distTwo(activeTouches);
    }
  }, { passive: false });

  pad.addEventListener("touchmove", (e) => {
    e.preventDefault();
    callNative("touchActivity");
    for (const t of e.changedTouches) {
      const rec = activeTouches.get(t.identifier);
      if (rec) {
        rec.x = t.clientX;
        rec.y = t.clientY;
      }
    }
    const count = activeTouches.size;
    const c = centroidOf(activeTouches);
    if (!c || !lastCentroid) return;

    const dx = c.x - lastCentroid.x;
    const dy = c.y - lastCentroid.y;

    let maxTravel = 0;
    for (const rec of activeTouches.values()) {
      const d = Math.hypot(rec.x - rec.startX, rec.y - rec.startY);
      if (d > maxTravel) maxTravel = d;
    }
    if (maxTravel > 8) sessionMoved = true;

    if (count === 1 && maxTouchesInSession === 1) {
      const speed = Math.hypot(dx, dy);
      const accel = speed > 18 ? 1.45 : speed > 8 ? 1.18 : 1.0;
      const mx = Math.round(dx * sensitivity * accel);
      const my = Math.round(dy * sensitivity * accel);
      if (mx !== 0 || my !== 0) {
        send({ type: "mouse_move", dx: mx, dy: my });
      }
    } else if (count === 2) {
      const dist = distTwo(activeTouches);
      if (!isScrolling && gesturePrefs.twoFingerPinch && dist !== null && lastPinchDist !== null) {
        const deltaDist = dist - lastPinchDist;
        if (Math.abs(deltaDist) > 26) {
          send({ type: "gesture", name: deltaDist > 0 ? "zoom_in" : "zoom_out" });
          haptic("light");
          lastPinchDist = dist;
          lastCentroid = c;
          return;
        }
      }
      if (gesturePrefs.twoFingerScroll && (Math.abs(dx) > 0.6 || Math.abs(dy) > 0.6)) {
        isScrolling = true;
        send({ type: "scroll", dx: Math.round(dx * 2.2), dy: Math.round(dy * 2.2) });
      }
    } else if ((count === 3 || count === 4) && !multiSwipeFired && multiStartCentroid) {
      const totalDx = c.x - multiStartCentroid.x;
      const totalDy = c.y - multiStartCentroid.y;
      if (Math.hypot(totalDx, totalDy) > 46) {
        multiSwipeFired = true;
        haptic("medium");
        if (Math.abs(totalDy) > Math.abs(totalDx)) {
          if (totalDy < 0 && gesturePrefs.threeFingerSwipeUp) {
            send({ type: "gesture", name: "task_view" });
          } else if (totalDy > 0 && gesturePrefs.threeFingerSwipeDown) {
            send({ type: "gesture", name: "show_desktop" });
          }
        } else {
          if (count === 3 && gesturePrefs.threeFingerSwipeLR) {
            send({ type: "gesture", name: totalDx > 0 ? "app_switch_next" : "app_switch_prev" });
          } else if (count === 4 && gesturePrefs.fourFingerSwipeLR) {
            send({ type: "gesture", name: totalDx > 0 ? "desktop_prev" : "desktop_next" });
          }
        }
      }
    }
    lastCentroid = c;
  }, { passive: false });

  function handleTouchEnd(e) {
    e.preventDefault();
    let maxTravel = 0;
    for (const rec of activeTouches.values()) {
      const d = Math.hypot(rec.x - rec.startX, rec.y - rec.startY);
      if (d > maxTravel) maxTravel = d;
    }
    for (const t of e.changedTouches) {
      activeTouches.delete(t.identifier);
    }
    lastCentroid = centroidOf(activeTouches);

    if (activeTouches.size === 0) {
      const elapsed = performance.now() - sessionStartTime;
      const isTap = !sessionMoved && maxTravel < 18 && elapsed < 380;

      if (isTap) {
        if (maxTouchesInSession === 1 && gesturePrefs.tapClick) {
          const now = performance.now();
          if (gesturePrefs.doubleTap && now - lastTapTime < 280) {
            send({ type: "mouse_click", button: "left", double: true });
            lastTapTime = 0;
          } else {
            send({ type: "mouse_click", button: "left", double: false });
            lastTapTime = now;
          }
          haptic("light");
        } else if (maxTouchesInSession === 2 && gesturePrefs.twoFingerRightClick) {
          send({ type: "mouse_click", button: "right", double: false });
          haptic("medium");
        } else if (maxTouchesInSession === 3 && gesturePrefs.threeFingerTap) {
          send({ type: "gesture", name: "win_search" });
          haptic("medium");
        } else if (maxTouchesInSession === 4 && gesturePrefs.fourFingerTap) {
          send({ type: "gesture", name: "notification_center" });
          haptic("medium");
        }
      }
      maxTouchesInSession = 0;
      isScrolling = false;
      lastPinchDist = null;
    }
  }

  pad.addEventListener("touchend", handleTouchEnd, { passive: false });
  pad.addEventListener("touchcancel", handleTouchEnd, { passive: false });

  // Top & Bottom Buttons
  document.getElementById("btn-devices").addEventListener("click", () => {
    haptic("light");
    callNative("openDevices");
  });

  document.getElementById("btn-reload").addEventListener("click", () => {
    haptic("light");
    if (!callNative("reload")) {
      window.location.reload();
    }
  });

  document.getElementById("btn-native").addEventListener("click", () => {
    haptic("medium");
    callNative("switchToNative");
  });

  document.getElementById("btn-snip").addEventListener("click", () => {
    haptic("medium");
    send({ type: "snipping_tool" });
  });

  // Drawer open/close + swipe-up on drawer pill
  const drawer = document.getElementById("drawer");
  document.getElementById("btn-drawer").addEventListener("click", () => {
    haptic("light");
    drawer.classList.remove("hidden");
  });
  document.getElementById("drawer-close").addEventListener("click", () => {
    drawer.classList.add("hidden");
  });

  // Drawer tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(btn.dataset.tab).classList.add("active");
    });
  });

  // Sliders: Sensitivity, Blur, Brightness
  const sensSlider = document.getElementById("sens-slider");
  const sensVal = document.getElementById("sens-val");
  sensSlider.value = String(sensitivity);
  sensVal.textContent = `${sensitivity.toFixed(1)}×`;
  sensSlider.addEventListener("input", () => {
    sensitivity = parseFloat(sensSlider.value);
    sensVal.textContent = `${sensitivity.toFixed(1)}×`;
    localStorage.setItem("rc_live_sens", String(sensitivity));
  });

  const wpLayer = document.getElementById("wallpaper-layer");
  const blurSlider = document.getElementById("blur-slider");
  const blurVal = document.getElementById("blur-val");
  const brightSlider = document.getElementById("bright-slider");
  const brightVal = document.getElementById("bright-val");

  function applyWallpaperFilters() {
    const b = blurSlider.value;
    const br = brightSlider.value;
    blurVal.textContent = `${b} px`;
    brightVal.textContent = `${br}%`;
    wpLayer.style.filter = `blur(${b}px) brightness(${br}%)`;
    localStorage.setItem("rc_live_blur", b);
    localStorage.setItem("rc_live_bright", br);
  }
  blurSlider.value = localStorage.getItem("rc_live_blur") || "0";
  brightSlider.value = localStorage.getItem("rc_live_bright") || "100";
  applyWallpaperFilters();
  blurSlider.addEventListener("input", applyWallpaperFilters);
  brightSlider.addEventListener("input", applyWallpaperFilters);

  // Build Gesture Toggles UI
  const toggleList = document.getElementById("gesture-toggle-list");
  for (const [key, label] of GESTURE_DEFS) {
    const row = document.createElement("label");
    row.className = "toggle-item";
    const span = document.createElement("span");
    span.textContent = label;
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = !!gesturePrefs[key];
    cb.addEventListener("change", () => {
      gesturePrefs[key] = cb.checked;
      saveGestures();
      haptic("selection");
    });
    row.appendChild(span);
    row.appendChild(cb);
    toggleList.appendChild(row);
  }

  // Action buttons in Drawer
  document.querySelectorAll("[data-mouse]").forEach((btn) => {
    btn.addEventListener("click", () => {
      haptic("light");
      send({ type: "mouse_click", button: btn.dataset.mouse, double: false });
    });
  });

  document.querySelectorAll("[data-gesture]").forEach((btn) => {
    btn.addEventListener("click", () => {
      haptic("medium");
      send({ type: "gesture", name: btn.dataset.gesture });
    });
  });

  document.querySelectorAll("[data-key]").forEach((btn) => {
    btn.addEventListener("click", () => {
      haptic("light");
      send({ type: "key_press", key: btn.dataset.key });
    });
  });

  document.querySelectorAll("[data-hotkey]").forEach((btn) => {
    btn.addEventListener("click", () => {
      haptic("medium");
      send({ type: "hotkey", keys: btn.dataset.hotkey.split(",") });
    });
  });

  document.querySelectorAll("[data-media]").forEach((btn) => {
    btn.addEventListener("click", () => {
      haptic("light");
      send({ type: "media", action: btn.dataset.media });
    });
  });

  document.querySelectorAll("[data-power]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      haptic("heavy");
      await fetch(`/api/power?pin=${encodeURIComponent(PIN)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: btn.dataset.power }),
      }).catch(() => {});
    });
  });

  const kbText = document.getElementById("kb-text");
  document.getElementById("kb-send").addEventListener("click", () => {
    if (!kbText.value) return;
    send({ type: "key_text", text: kbText.value });
    kbText.value = "";
  });

  // Cast Popup & Real-Time PC Screen Stream
  const castModal = document.getElementById("cast-modal");
  const streamOverlay = document.getElementById("pc-stream-overlay");
  const streamImg = document.getElementById("pc-stream-img");
  let screenWS = null;
  let lastBlobUrl = null;

  document.getElementById("btn-cast").addEventListener("click", () => {
    haptic("light");
    castModal.classList.remove("hidden");
  });

  document.getElementById("cast-cancel").addEventListener("click", () => {
    castModal.classList.add("hidden");
  });

  document.getElementById("cast-mirror-iphone").addEventListener("click", () => {
    castModal.classList.add("hidden");
    haptic("medium");
    if (!callNative("openCastMirror")) {
      fetch(`/api/airplay/start?pin=${encodeURIComponent(PIN)}`, { method: "POST" }).catch(() => {});
    }
  });

  document.getElementById("cast-pc-screen").addEventListener("click", () => {
    castModal.classList.add("hidden");
    streamOverlay.classList.remove("hidden");
    const url = `${WS_PROTO}//${HOST}/ws/screen?pin=${encodeURIComponent(PIN)}&fps=60&quality=55&scale=0.6&monitor=1`;
    screenWS = new WebSocket(url);
    screenWS.binaryType = "blob";
    screenWS.onmessage = (ev) => {
      const nextUrl = URL.createObjectURL(ev.data);
      streamImg.src = nextUrl;
      if (lastBlobUrl) URL.revokeObjectURL(lastBlobUrl);
      lastBlobUrl = nextUrl;
    };
  });

  document.getElementById("stream-close").addEventListener("click", () => {
    streamOverlay.classList.add("hidden");
    if (screenWS) {
      try { screenWS.close(); } catch (_) {}
      screenWS = null;
    }
  });

  streamImg.addEventListener("click", (e) => {
    const rect = streamImg.getBoundingClientRect();
    const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
    const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / Math.max(1, rect.height)));
    send({ type: "screen_tap", nx, ny, button: "left", monitor: 1 });
  });

  // Auto-Update Live Version Polling (reloads automatically when user edits files on Windows)
  let currentVersion = null;
  async function checkLiveVersion() {
    try {
      const res = await fetch(`/api/mobile-version?_=${Date.now()}`, { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      if (currentVersion === null) {
        currentVersion = data.version;
      } else if (data.version && data.version !== currentVersion) {
        currentVersion = data.version;
        if (!callNative("reload")) {
          window.location.reload();
        }
      }
    } catch (_) {}
  }

  connectWS();
  checkLiveVersion();
  setInterval(checkLiveVersion, 3500);
})();
