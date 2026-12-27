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


  /* ---------- R Drop Share (AirDrop / HarmonyOS-style) ----------
     Phone -> laptop: create offer (names+sizes only), wait for the
     laptop accept prompt, then upload with progress.
     Laptop -> phone: poll inbox, accept/decline here, then download. */
  const shareStatus = document.getElementById("share-status");
  const shareProgress = document.getElementById("share-progress");
  function shareSay(msg){ if (shareStatus) shareStatus.textContent = msg; }
  function fmtSize(n){
    if (n < 1024) return n + " B";
    if (n < 1048576) return (n/1024).toFixed(1) + " KB";
    if (n < 1073741824) return (n/1048576).toFixed(1) + " MB";
    return (n/1073741824).toFixed(2) + " GB";
  }
  async function sha256Hex(file){
    try {
      const buf = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
      return Array.from(new Uint8Array(buf)).map(b=>b.toString(16).padStart(2,"0")).join("");
    } catch (_) { return ""; }
  }
  function uploadWithProgress(url, file, onProgress){
    return new Promise((resolve, reject)=>{
      const xhr = new XMLHttpRequest();
      xhr.open("POST", url);
      xhr.upload.onprogress = (e)=>{ if (e.lengthComputable) onProgress(e.loaded/e.total); };
      xhr.onload = ()=> (xhr.status >= 200 && xhr.status < 300)
        ? resolve(JSON.parse(xhr.responseText || "{}"))
        : reject(new Error("HTTP " + xhr.status));
      xhr.onerror = ()=>reject(new Error("network"));
      const form = new FormData();
      form.append("file", file, file.name);
      xhr.send(form);
    });
  }
  const shareSendBtn = document.getElementById("share-send");
  if (shareSendBtn) shareSendBtn.addEventListener("click", async ()=>{
    const input = document.getElementById("share-files");
    const files = Array.from(input.files || []);
    const text = document.getElementById("share-text").value.trim();
    if (!files.length && !text){ shareSay("Pehla photo/file pasand kar bhai, ke text lakho 💧"); return; }
    shareSendBtn.disabled = true;
    try {
      shareSay("Laptop ne puchhu chhu… tya accept karje 👍🏻");
      const meta = [];
      for (const f of files) meta.push({name:f.name, size:f.size, sha256: await sha256Hex(f)});
      const res = await fetch(`/api/drop-share/offers?pin=${encodeURIComponent(PIN)}`, {
        method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify({sender_name:"Rushi's iPhone", sender_platform:"iOS", files:meta, text})
      });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const offer = await res.json();
      // Wait for laptop accept/decline (offer expires in 2 min).
      let status = offer.status;
      for (let i=0; i<60 && status === "pending"; i++){
        await new Promise(r=>setTimeout(r,2000));
        const st = await (await fetch(`/api/drop-share/offers/${offer.id}?pin=${encodeURIComponent(PIN)}`)).json();
        status = st.status;
      }
      if (status === "declined"){ shareSay("Laptop par decline thai gayu bhai 😅"); return; }
      if (status !== "accepted" && status !== "completed"){ shareSay("Accept no jawab na malyo bhai, farethi try karje ⏳"); return; }
      if (!files.length){ shareSay("Text laptop par pahonchi gayu bhai 🎉"); return; }
      shareProgress.style.display = "block";
      for (let i=0; i<files.length; i++){
        shareSay(`Moklu chhu: ${files[i].name} (${fmtSize(files[i].size)})…`);
        await uploadWithProgress(
          `/api/drop-share/offers/${offer.id}/files/${i}?pin=${encodeURIComponent(PIN)}`,
          files[i], (frac)=>{ shareProgress.value = (i + frac) / files.length; });
      }
      shareProgress.value = 1;
      shareSay("Badhu laptop par pahonchi gayu bhai 🎉 Photo Pictures\\R Control ma, file Downloads\\R Control ma.");
      haptic("success");
    } catch (e) {
      shareSay("Na gayu bhai 😅 Laptop chalu chhe ane same Wi-Fi par chhe ne joi le.");
    } finally {
      shareSendBtn.disabled = false;
      setTimeout(()=>{ shareProgress.style.display = "none"; shareProgress.value = 0; }, 3000);
    }
  });

  /* Laptop -> phone inbox: accept prompt + download */
  const shareInbox = document.getElementById("share-inbox");
  const seenInbox = new Set();
  async function pollShareInbox(){
    if (!shareInbox || !PIN) return;
    try {
      const data = await (await fetch(`/api/drop-share/inbox?pin=${encodeURIComponent(PIN)}`)).json();
      for (const share of (data.shares || [])){
        if (share.status !== "pending" || seenInbox.has(share.id)) continue;
        seenInbox.add(share.id);
        const card = document.createElement("div");
        card.className = "control-row";
        const names = share.files.map(f=>`${f.name} (${fmtSize(f.size)})`).join(", ");
        card.innerHTML = `<p class="live-hint">💧 <strong></strong> mathi share aavyu chhe: <span></span></p>`;
        card.querySelector("strong").textContent = share.sender_name;
        card.querySelector("span").textContent = names || share.text || "text";
        const row = document.createElement("div"); row.className = "btn-grid-2";
        const yes = document.createElement("button"); yes.className = "action-btn primary"; yes.textContent = "Accept";
        const no = document.createElement("button"); no.className = "action-btn"; no.textContent = "Decline";
        row.append(yes, no); card.appendChild(row);
        shareInbox.appendChild(card);
        haptic("success");
        no.addEventListener("click", async ()=>{
          await fetch(`/api/drop-share/inbox/${share.id}/decide?pin=${encodeURIComponent(PIN)}`,
            {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({accept:false})});
          card.remove();
        });
        yes.addEventListener("click", async ()=>{
          yes.disabled = no.disabled = true;
          await fetch(`/api/drop-share/inbox/${share.id}/decide?pin=${encodeURIComponent(PIN)}`,
            {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({accept:true})});
          if (share.text && !share.files.length){
            shareSay("Text malyu bhai: " + share.text);
            card.remove(); return;
          }
          for (let i=0; i<share.files.length; i++){
            shareSay(`Download thay chhe: ${share.files[i].name}…`);
            const blob = await (await fetch(
              `/api/drop-share/inbox/${share.id}/files/${i}?pin=${encodeURIComponent(PIN)}`)).blob();
            const a = document.createElement("a");
            a.href = URL.createObjectURL(blob);
            a.download = share.files[i].name;
            document.body.appendChild(a); a.click(); a.remove();
            setTimeout(()=>URL.revokeObjectURL(a.href), 10000);
          }
          shareSay("Download thai gayu bhai 🎉");
          card.remove();
        });
      }
    } catch (_) {}
  }
  pollShareInbox();
  setInterval(pollShareInbox, 6000);

  connectWS();
  checkLiveVersion();
  setInterval(checkLiveVersion, 3500);
})();
