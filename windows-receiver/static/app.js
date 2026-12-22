(() => {
  const state = {
    host: localStorage.getItem("pcremote_host") || window.location.origin,
    pin: new URLSearchParams(window.location.search).get("pin") || localStorage.getItem("pcremote_pin") || "",
    sensitivity: parseFloat(localStorage.getItem("pcremote_sens") || "1.8"),
    ws: null,
    screenWs: null,
    dragLocked: false,
    gyroEnabled: false,
    lastGyroSent: 0,
    reconnectTimer: null,
    reconnectDelay: 1500,
    pingTimer: null,
    shouldReconnect: false,
  };

  const $ = (id) => document.getElementById(id);
  const statusDot = $("statusDot");
  const statusText = $("statusText");
  const pingBadge = $("pingBadge");
  const connectModal = $("connectModal");
  const hostInput = $("hostInput");
  const pinInput = $("pinInput");
  const connectError = $("connectError");
  const sensRange = $("sensRange");
  const sensVal = $("sensVal");
  const monitorSelect = $("monitorSelect");

  sensRange.value = String(state.sensitivity);
  sensVal.textContent = `${state.sensitivity.toFixed(1)}x`;
  sensRange.addEventListener("input", () => {
    state.sensitivity = parseFloat(sensRange.value);
    sensVal.textContent = `${state.sensitivity.toFixed(1)}x`;
    localStorage.setItem("pcremote_sens", String(state.sensitivity));
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/static/sw.js").catch(() => {});
  }

  function wsUrl(path) {
    const cleanHost = state.host.replace(/\/+$/, "");
    const proto = cleanHost.startsWith("https://") ? "wss://" : "ws://";
    const stripped = cleanHost.replace(/^https?:\/\//, "");
    return `${proto}${stripped}${path}`;
  }

  function setStatus(online, text) {
    statusDot.classList.toggle("online", online);
    statusText.textContent = text;
    if (!online) pingBadge.textContent = "-- ms";
  }

  function send(payload) {
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify(payload));
    }
  }

  function startHeartbeat() {
    clearInterval(state.pingTimer);
    state.pingTimer = setInterval(() => {
      if (state.ws && state.ws.readyState === WebSocket.OPEN) {
        send({ type: "ping", ts: Date.now() });
      }
    }, 4000);
  }

  function scheduleReconnect() {
    if (!state.shouldReconnect || !state.pin) return;
    clearTimeout(state.reconnectTimer);
    setStatus(false, `Reconnecting in ${Math.round(state.reconnectDelay / 1000)}s...`);
    state.reconnectTimer = setTimeout(() => {
      state.reconnectDelay = Math.min(state.reconnectDelay * 1.5, 10000);
      connect(true);
    }, state.reconnectDelay);
  }

  async function connect(silent = false) {
    const host = (silent ? state.host : (hostInput.value || window.location.origin)).trim().replace(/\/+$/, "");
    const pin = (silent ? state.pin : pinInput.value).trim();
    if (!silent) connectError.textContent = "";
    if (!pin) {
      if (!silent) connectError.textContent = "Enter the 6-digit PIN shown on your PC.";
      return;
    }

    try {
      const res = await fetch(`${host}/api/auth?pin=${encodeURIComponent(pin)}`);
      if (!res.ok) throw new Error("Invalid PIN or unreachable PC");
      const info = await res.json();

      state.host = host;
      state.pin = pin;
      state.shouldReconnect = true;
      state.reconnectDelay = 1500;
      localStorage.setItem("pcremote_host", host);
      localStorage.setItem("pcremote_pin", pin);

      // Populate monitors
      const count = info.monitor_count || 1;
      monitorSelect.innerHTML = "";
      for (let i = 1; i <= count; i++) {
        const opt = document.createElement("option");
        opt.value = String(i);
        opt.textContent = `Monitor ${i}`;
        monitorSelect.appendChild(opt);
      }

      if (state.ws) {
        state.ws.onclose = null;
        state.ws.close();
      }
      state.ws = new WebSocket(wsUrl(`/ws/control?pin=${encodeURIComponent(pin)}`));
      state.ws.onopen = () => {
        setStatus(true, `Connected to ${info.hostname}`);
        connectModal.classList.remove("open");
        startHeartbeat();
        refreshStats();
        refreshFiles();
      };
      state.ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "pong" && msg.ts) {
            pingBadge.textContent = `${Math.max(1, Date.now() - msg.ts)} ms`;
          }
        } catch {}
      };
      state.ws.onclose = () => {
        clearInterval(state.pingTimer);
        scheduleReconnect();
      };
      state.ws.onerror = () => {
        if (state.ws) state.ws.close();
      };
    } catch (err) {
      if (!silent) connectError.textContent = err.message || "Could not connect";
      else scheduleReconnect();
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && state.shouldReconnect) {
      if (!state.ws || state.ws.readyState !== WebSocket.OPEN) {
        state.reconnectDelay = 1500;
        connect(true);
      }
    }
  });

  // Tabs
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
      document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
      btn.classList.add("active");
      $(`view-${btn.dataset.tab}`).classList.add("active");
    });
  });

  // Pairing modal
  $("openConnectBtn").addEventListener("click", () => {
    hostInput.value = state.host;
    pinInput.value = state.pin;
    connectModal.classList.add("open");
  });
  $("closeConnectBtn").addEventListener("click", () => connectModal.classList.remove("open"));
  $("connectBtn").addEventListener("click", () => connect(false));

  // Trackpad touch gestures
  const pad = $("trackpad");
  let lastTouch = null;
  let touchStartTime = 0;
  let moved = false;

  pad.addEventListener("touchstart", (e) => {
    e.preventDefault();
    touchStartTime = Date.now();
    moved = false;
    const t = e.touches[0];
    lastTouch = { x: t.clientX, y: t.clientY, count: e.touches.length };
  }, { passive: false });

  pad.addEventListener("touchmove", (e) => {
    e.preventDefault();
    if (!lastTouch) return;
    const t = e.touches[0];
    const dx = t.clientX - lastTouch.x;
    const dy = t.clientY - lastTouch.y;
    if (Math.abs(dx) > 1.5 || Math.abs(dy) > 1.5) moved = true;

    if (e.touches.length >= 2) {
      send({ type: "mouse_scroll", dx: Math.round(dx * 2), dy: Math.round(dy * 5) });
    } else {
      send({ type: "mouse_move", dx: dx * state.sensitivity, dy: dy * state.sensitivity });
    }
    lastTouch = { x: t.clientX, y: t.clientY, count: e.touches.length };
  }, { passive: false });

  pad.addEventListener("touchend", (e) => {
    e.preventDefault();
    const elapsed = Date.now() - touchStartTime;
    if (!moved && elapsed < 220) {
      send({ type: "mouse_click", button: lastTouch && lastTouch.count >= 2 ? "right" : "left" });
    }
    if (e.touches.length === 0) lastTouch = null;
  }, { passive: false });

  $("leftClickBtn").addEventListener("click", () => send({ type: "mouse_click", button: "left" }));
  $("rightClickBtn").addEventListener("click", () => send({ type: "mouse_click", button: "right" }));
  $("dragLockBtn").addEventListener("click", (e) => {
    state.dragLocked = !state.dragLocked;
    e.target.classList.toggle("active", state.dragLocked);
    e.target.textContent = state.dragLocked ? "Drag: On" : "Drag: Off";
    send({ type: state.dragLocked ? "mouse_down" : "mouse_up", button: "left" });
  });

  // Keyboard & shortcuts
  const kbInput = $("kbInput");
  $("sendTextBtn").addEventListener("click", () => {
    if (!kbInput.value) return;
    send({ type: "key_text", text: kbInput.value });
    kbInput.value = "";
  });
  kbInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      if (kbInput.value) {
        send({ type: "key_text", text: kbInput.value });
        kbInput.value = "";
      } else {
        send({ type: "key_press", key: "enter" });
      }
    }
  });

  document.querySelectorAll("[data-key]").forEach((btn) => {
    btn.addEventListener("click", () => send({ type: "key_press", key: btn.dataset.key }));
  });
  document.querySelectorAll("[data-hotkey]").forEach((btn) => {
    btn.addEventListener("click", () => send({ type: "hotkey", keys: btn.dataset.hotkey.split(",") }));
  });

  // Screen mirror
  const screenImg = $("screenImg");
  const screenPlaceholder = $("screenPlaceholder");
  const toggleStreamBtn = $("toggleStreamBtn");
  let prevBlobUrl = null;

  function stopStream() {
    if (state.screenWs) {
      state.screenWs.close();
      state.screenWs = null;
    }
    toggleStreamBtn.textContent = "Start Stream";
    screenImg.style.display = "none";
    screenPlaceholder.style.display = "block";
  }

  function startStream() {
    if (!state.pin) {
      connectModal.classList.add("open");
      return;
    }
    const fps = $("fpsRange").value;
    const quality = $("qualityRange").value;
    const monitor = monitorSelect.value || "1";
    const url = wsUrl(`/ws/screen?pin=${encodeURIComponent(state.pin)}&fps=${fps}&quality=${quality}&scale=0.55&monitor=${monitor}`);
    state.screenWs = new WebSocket(url);
    state.screenWs.binaryType = "blob";
    toggleStreamBtn.textContent = "Stop Stream";
    screenPlaceholder.style.display = "none";
    screenImg.style.display = "block";

    state.screenWs.onmessage = (ev) => {
      if (prevBlobUrl) URL.revokeObjectURL(prevBlobUrl);
      prevBlobUrl = URL.createObjectURL(ev.data);
      screenImg.src = prevBlobUrl;
    };
    state.screenWs.onclose = stopStream;
  }

  toggleStreamBtn.addEventListener("click", () => {
    if (state.screenWs) stopStream();
    else startStream();
  });

  monitorSelect.addEventListener("change", () => {
    if (state.screenWs) {
      stopStream();
      startStream();
    }
  });

  screenImg.addEventListener("click", (e) => {
    const rect = screenImg.getBoundingClientRect();
    const nx = (e.clientX - rect.left) / rect.width;
    const ny = (e.clientY - rect.top) / rect.height;
    send({ type: "screen_tap", nx, ny, button: "left", monitor: parseInt(monitorSelect.value || "1", 10) });
  });

  // Gamepad buttons
  document.querySelectorAll("[data-gp]").forEach((btn) => {
    const code = btn.dataset.gp;
    const press = (e) => { e.preventDefault(); send({ type: "gamepad_button", button: code, pressed: true }); };
    const release = (e) => { e.preventDefault(); send({ type: "gamepad_button", button: code, pressed: false }); };
    btn.addEventListener("touchstart", press, { passive: false });
    btn.addEventListener("touchend", release, { passive: false });
    btn.addEventListener("mousedown", press);
    btn.addEventListener("mouseup", release);
  });

  // iOS Gyroscope
  function onDeviceOrientation(e) {
    if (!state.gyroEnabled) return;
    const now = performance.now();
    if (now - state.lastGyroSent < 33) return;
    state.lastGyroSent = now;
    send({
      type: "gyro",
      beta: e.beta || 0,
      gamma: e.gamma || 0,
      mode: $("gyroMode").value,
    });
  }

  $("toggleGyroBtn").addEventListener("click", async (e) => {
    if (state.gyroEnabled) {
      state.gyroEnabled = false;
      window.removeEventListener("deviceorientation", onDeviceOrientation);
      e.target.textContent = "Enable Gyro";
      return;
    }
    if (typeof DeviceOrientationEvent !== "undefined" && typeof DeviceOrientationEvent.requestPermission === "function") {
      try {
        const perm = await DeviceOrientationEvent.requestPermission();
        if (perm !== "granted") return alert("Gyroscope permission denied.");
      } catch (err) {
        return alert("Gyroscope requires HTTPS on iOS (use Tailscale Funnel or the SwiftUI .ipa).");
      }
    }
    state.gyroEnabled = true;
    window.addEventListener("deviceorientation", onDeviceOrientation);
    e.target.textContent = "Disable Gyro";
  });

  // Media & Power
  document.querySelectorAll("[data-media]").forEach((btn) => {
    btn.addEventListener("click", () => send({ type: "media", action: btn.dataset.media }));
  });

  document.querySelectorAll("[data-power]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const action = btn.dataset.power;
      if ((action === "restart" || action === "shutdown") && !confirm(`Confirm ${action.toUpperCase()} on your PC?`)) {
        return;
      }
      await fetch(`${state.host}/api/power/${action}?pin=${encodeURIComponent(state.pin)}`, { method: "POST" });
    });
  });

  async function refreshStats() {
    if (!state.pin) return;
    try {
      const res = await fetch(`${state.host}/api/system?pin=${encodeURIComponent(state.pin)}`);
      if (!res.ok) return;
      const d = await res.json();
      $("statCpu").textContent = `${d.cpu_percent}%`;
      $("statRam").textContent = `${d.ram_percent}% (${d.ram_used_gb}/${d.ram_total_gb} GB)`;
      $("statDisk").textContent = `${d.disk_percent}%`;
      $("statBatt").textContent = d.battery_percent !== null ? `${d.battery_percent}%${d.battery_plugged ? " ⚡" : ""}` : "AC";
    } catch {}
  }
  $("refreshStatsBtn").addEventListener("click", refreshStats);

  // File transfer
  async function refreshFiles() {
    if (!state.pin) return;
    try {
      const res = await fetch(`${state.host}/api/files?pin=${encodeURIComponent(state.pin)}`);
      if (!res.ok) return;
      const data = await res.json();
      const list = $("fileList");
      list.innerHTML = "";
      if (!data.files.length) {
        list.innerHTML = `<li class="muted">No files in ${data.directory}</li>`;
        return;
      }
      data.files.forEach((f) => {
        const li = document.createElement("li");
        li.className = "file-item";
        const kb = (f.size / 1024).toFixed(1);
        const dl = `${state.host}/api/files/download/${encodeURIComponent(f.name)}?pin=${encodeURIComponent(state.pin)}`;
        li.innerHTML = `<span>${f.name} (${kb} KB)</span><a href="${dl}" download>Download</a>`;
        list.appendChild(li);
      });
    } catch {}
  }

  $("refreshFilesBtn").addEventListener("click", refreshFiles);
  $("uploadBtn").addEventListener("click", async () => {
    const file = $("filePicker").files[0];
    if (!file || !state.pin) return;
    const form = new FormData();
    form.append("file", file);
    $("uploadStatus").textContent = "Uploading...";
    const res = await fetch(`${state.host}/api/files/upload?pin=${encodeURIComponent(state.pin)}`, {
      method: "POST",
      body: form,
    });
    if (res.ok) {
      $("uploadStatus").textContent = `Uploaded ${file.name}`;
      $("filePicker").value = "";
      refreshFiles();
    } else {
      $("uploadStatus").textContent = "Upload failed.";
    }
  });

  hostInput.value = state.host;
  pinInput.value = state.pin;
  if (state.pin) {
    connect(false);
  } else {
    connectModal.classList.add("open");
  }
})();
