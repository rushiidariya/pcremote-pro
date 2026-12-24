(() => {
  let DATA = null;
  let PHOTOS = [];
  let activePhotoIdx = -1;
  let activeSettingsTab = "general";

  const $ = (id) => document.getElementById(id);

  function toast(msg) {
    const t = $("toast");
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(t._tid);
    t._tid = setTimeout(() => t.classList.remove("show"), 2600);
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    return res.json();
  }

  // Load SVG filters for user's Liquid Glass Digital Clock
  async function initClock() {
    try {
      const svgText = await (await fetch("/static/desktop/clock_svgs.html")).text();
      $("clockSvgHost").innerHTML = svgText;
    } catch {}
    function tick() {
      const now = new Date();
      const h = String(now.getHours()).padStart(2, "0");
      const m = String(now.getMinutes()).padStart(2, "0");
      const setG = (sel, n) => {
        const el = document.querySelector(sel);
        if (el) el.className = `glass glass-${n}`;
      };
      setG(".hour-1 .glass", h[0]);
      setG(".hour-2 .glass", h[1]);
      setG(".minute-1 .glass", m[0]);
      setG(".minute-2 .glass", m[1]);
      $("clockDate").textContent = now.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
    }
    tick();
    setInterval(tick, 1000);
  }

  function switchView(view) {
    document.querySelectorAll(".nav-tab").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    document.querySelectorAll(".panel-view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
    if (view === "photos") loadPhotos();
    if (view === "settings") renderSettingsTab(activeSettingsTab);
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme || "Liquid Glass");
  }

  function renderQuickState() {
    const st = DATA.state || {};
    $("btnDnd").classList.toggle("active", !!st.dnd);
    $("btnAudio").classList.toggle("active", !!st.audio_player);
    const vm = st.volume_mode || "on";
    $("btnVolMode").textContent = vm === "on" ? "🔊 On" : vm === "vibrate" ? "📳 Vibrate" : "🔇 Off";
    $("volSlider").value = st.volume_level ?? 75;
    $("volValue").textContent = `${st.volume_level ?? 75}%`;
    const activeDev = (DATA.devices || []).find((d) => d.id === DATA.active_device_id) || DATA.devices?.[0];
    $("activeDeviceLabel").textContent = activeDev ? `${activeDev.name} (${activeDev.platform})` : "No device paired";
  }

  function renderNotifications() {
    const list = $("notifList");
    const items = DATA.notifications || [];
    if (!items.length) {
      list.innerHTML = `<p class="muted">No new notifications.</p>`;
      return;
    }
    list.innerHTML = items
      .map(
        (n) => `<div class="notif-item"><strong>${n.title}</strong><span class="muted">${n.body}</span></div>`
      )
      .join("");
  }

  async function bootstrap() {
    DATA = await api("/api/desktop/bootstrap");
    applyTheme(DATA.settings?.general?.theme);
    renderQuickState();
    renderNotifications();
    $("remoteUrl").textContent = DATA.url;
    $("remotePin").textContent = DATA.pin;
    $("remoteClients").textContent = String(DATA.connected_clients || 0);
    if ($("appVersionBadge") && DATA.version) $("appVersionBadge").textContent = "v" + DATA.version;
    refreshAirplayStatus();
    refreshSshStatus();
    checkSoftwareUpdate(false);
    renderCalls();
    renderMessages();
    if (!DATA.first_run_completed) {
      $("firstRunModal").classList.add("open");
    }
  }

  async function saveStatePatch(patch) {
    Object.assign(DATA.state, patch);
    renderQuickState();
    await api("/api/desktop/settings", { method: "POST", body: JSON.stringify({ state: DATA.state }) });
  }

  async function saveSettings() {
    await api("/api/desktop/settings", { method: "POST", body: JSON.stringify({ settings: DATA.settings }) });
    applyTheme(DATA.settings.general.theme);
    toast("Settings saved");
  }

  // Calls
  function renderCalls() {
    const el = $("callsList");
    if (!DATA.calls?.length) {
      el.innerHTML = `<p class="muted">No recent calls logged yet.</p>`;
      return;
    }
    el.innerHTML = DATA.calls
      .map((c) => `<div class="notif-item"><strong>${c.number}</strong><span class="muted">${c.time} • ${c.status}</span></div>`)
      .join("");
  }

  // Messages
  function renderMessages() {
    const el = $("msgThread");
    if (!DATA.messages?.length) {
      el.innerHTML = `<p class="muted">Messages sent or synced appear here. Press Ctrl+N to start a new message.</p>`;
      return;
    }
    el.innerHTML = DATA.messages
      .map((m) => `<div class="msg-bubble"><strong>${m.to}</strong><br/>${m.text.replace(/\n/g, "<br/>")}<div class="muted">${m.time}</div></div>`)
      .join("");
    el.scrollTop = el.scrollHeight;
  }

  // Photos
  async function loadPhotos() {
    const res = await api("/api/desktop/photos");
    PHOTOS = res.photos || [];
    const grid = $("photoGrid");
    if (!PHOTOS.length) {
      grid.innerHTML = `<p class="muted">No photos found in Shared Folder or Pictures yet.</p>`;
      return;
    }
    grid.innerHTML = PHOTOS.map(
      (p, idx) =>
        `<div class="photo-card" data-idx="${idx}"><img src="/api/desktop/photo-file?path=${encodeURIComponent(p.path)}" alt="${p.name}" loading="lazy"/></div>`
    ).join("");
    grid.querySelectorAll(".photo-card").forEach((c) => {
      c.addEventListener("click", () => openPhoto(parseInt(c.dataset.idx, 10)));
    });
  }

  function openPhoto(idx) {
    if (idx < 0 || idx >= PHOTOS.length) return;
    activePhotoIdx = idx;
    const p = PHOTOS[idx];
    $("photoModalTitle").textContent = `${p.name} (${idx + 1}/${PHOTOS.length})`;
    $("photoModalImg").src = `/api/desktop/photo-file?path=${encodeURIComponent(p.path)}`;
    $("photoModal").classList.add("open");
  }

  function closePhoto() {
    activePhotoIdx = -1;
    $("photoModal").classList.remove("open");
  }

  async function deleteActivePhoto() {
    if (activePhotoIdx < 0) return;
    const p = PHOTOS[activePhotoIdx];
    const res = await api("/api/desktop/photo-delete", { method: "POST", body: JSON.stringify({ path: p.path }) });
    if (res.ok) {
      toast(`Deleted ${p.name}`);
      closePhoto();
      loadPhotos();
    } else {
      toast(res.detail || "Enable 'Allow delete' in Features → Photos");
    }
  }

  // Settings Renderer (All 5 Requested Sections)
  function toggleRow(label, desc, checked, onChange) {
    const row = document.createElement("div");
    row.className = "s-row";
    row.innerHTML = `<div><strong>${label}</strong>${desc ? `<small>${desc}</small>` : ""}</div><input type="checkbox" ${checked ? "checked" : ""}/>`;
    row.querySelector("input").addEventListener("change", (e) => {
      onChange(e.target.checked);
      saveSettings();
    });
    return row;
  }

  function selectRow(label, desc, value, options, onChange) {
    const row = document.createElement("div");
    row.className = "s-row";
    row.innerHTML = `<div><strong>${label}</strong>${desc ? `<small>${desc}</small>` : ""}</div><select>${options
      .map((o) => `<option value="${o.v}" ${o.v === value ? "selected" : ""}>${o.l}</option>`)
      .join("")}</select>`;
    row.querySelector("select").addEventListener("change", (e) => {
      onChange(e.target.value);
      saveSettings();
    });
    return row;
  }

  function actionRow(label, desc, btnText, onClick) {
    const row = document.createElement("div");
    row.className = "s-row";
    row.innerHTML = `<div><strong>${label}</strong>${desc ? `<small>${desc}</small>` : ""}</div><button class="glass-btn">${btnText}</button>`;
    row.querySelector("button").addEventListener("click", onClick);
    return row;
  }

  function renderSettingsTab(tab) {
    activeSettingsTab = tab;
    document.querySelectorAll(".s-tab").forEach((b) => b.classList.toggle("active", b.dataset.stab === tab));
    const body = $("settingsBody");
    body.innerHTML = "";
    const S = DATA.settings;

    if (tab === "general") {
      const g1 = document.createElement("div");
      g1.className = "s-group";
      g1.innerHTML = "<h3>Notifications</h3>";
      g1.appendChild(
        selectRow("Banners", "Choose how to display your PC notification banners", S.general.banners_mode, [
          { v: "hide", l: "Hide all content" },
          { v: "sender", l: "Show with sender only" },
          { v: "previews", l: "Show with previews" },
        ], (v) => (S.general.banners_mode = v))
      );
      g1.appendChild(toggleRow("Badges", "Show badges for unread messages and notifications on your PC's taskbar", S.general.badges_on, (v) => (S.general.badges_on = v)));
      g1.appendChild(
        selectRow("Clear badges when I view", "", S.general.clear_badges_on, [
          { v: "unread", l: "Unread items" },
          { v: "open", l: "When opening R Control" },
        ], (v) => (S.general.clear_badges_on = v))
      );

      const g2 = document.createElement("div");
      g2.className = "s-group";
      g2.innerHTML = "<h3>System &amp; App Behavior</h3>";
      g2.appendChild(toggleRow("Start R Control when I sign in to Windows", "Runs automatically in the background at startup", S.general.start_on_signin, (v) => (S.general.start_on_signin = v)));
      g2.appendChild(toggleRow("Open R Control when I sign in to Windows", "Show main dashboard window after Windows sign-in", S.general.open_on_signin, (v) => (S.general.open_on_signin = v)));
      g2.appendChild(
        selectRow("Theme", "Choose a theme for R Control. This won't affect your Windows theme.", S.general.theme, [
          { v: "Liquid Glass", l: "Liquid Glass" },
          { v: "Dark", l: "Dark" },
          { v: "Light", l: "Light" },
        ], (v) => (S.general.theme = v))
      );
      body.append(g1, g2);
    } else if (tab === "devices") {
      const g = document.createElement("div");
      g.className = "s-group";
      g.innerHTML = "<h3>Mobile Devices</h3>";
      (DATA.devices || []).forEach((d) => {
        const row = document.createElement("div");
        row.className = "s-row";
        const isActive = d.id === DATA.active_device_id;
        row.innerHTML = `<div><strong>${d.name}</strong><small>${d.platform} • ${isActive ? "Active Device" : "Saved"}</small></div><div class="btn-row"><button class="glass-btn sel-btn">${isActive ? "Selected" : "Select"}</button><button class="danger-btn rem-btn">Remove</button></div>`;
        row.querySelector(".sel-btn").addEventListener("click", async () => {
          await api("/api/desktop/devices/select", { method: "POST", body: JSON.stringify({ id: d.id }) });
          DATA.active_device_id = d.id;
          renderQuickState();
          renderSettingsTab("devices");
        });
        row.querySelector(".rem-btn").addEventListener("click", async () => {
          const r = await api("/api/desktop/devices/remove", { method: "POST", body: JSON.stringify({ id: d.id }) });
          DATA.devices = r.devices;
          DATA.active_device_id = r.active_device_id;
          renderQuickState();
          renderSettingsTab("devices");
        });
        g.appendChild(row);
      });

      const addBox = document.createElement("div");
      addBox.className = "s-group";
      addBox.innerHTML = `<h3>Add Mobile Device</h3><div class="btn-row"><input id="newDevName" class="glass-input" placeholder="Device name (e.g. Rushi's iPhone)" style="flex:1"/><select id="newDevPlat" style="width:120px"><option value="iOS">iOS</option><option value="Android">Android</option></select><button class="gold-btn" id="btnAddDev">Add Device</button></div>`;
      addBox.querySelector("#btnAddDev").addEventListener("click", async () => {
        const r = await api("/api/desktop/devices/add", {
          method: "POST",
          body: JSON.stringify({ name: addBox.querySelector("#newDevName").value, platform: addBox.querySelector("#newDevPlat").value }),
        });
        DATA.devices = r.devices;
        DATA.active_device_id = r.active_device_id;
        renderQuickState();
        renderSettingsTab("devices");
        toast("Device added");
      });
      body.append(g, addBox);
    } else if (tab === "features") {
      const F = S.features;
      const gn = document.createElement("div");
      gn.className = "s-group";
      gn.innerHTML = "<h3>Notifications</h3>";
      gn.appendChild(toggleRow("Show notifications for all my apps", "", F.notifications.show_all, (v) => (F.notifications.show_all = v)));
      gn.appendChild(actionRow("Manage this PC's access to Notifications in Windows Settings", "", "Open", () => api("/api/desktop/windows-settings/privacy-notifications", { method: "POST" })));
      gn.appendChild(actionRow("Pause notifications for 24 hours", "Notification banners will be muted for 24 hours", "Mute for 1 day", async () => { await api("/api/desktop/notifications/mute-24h", { method: "POST" }); toast("Notifications muted for 24 hours"); }));
      gn.appendChild(toggleRow("Show badge on taskbar", "", F.notifications.show_badge, (v) => (F.notifications.show_badge = v)));
      gn.appendChild(toggleRow("Allow notifications to launch as desktop apps when available", "", F.notifications.launch_desktop_apps, (v) => (F.notifications.launch_desktop_apps = v)));
      gn.appendChild(toggleRow("Show notifications when my battery is low", "", F.notifications.low_battery_alerts, (v) => (F.notifications.low_battery_alerts = v)));
      gn.appendChild(toggleRow("Pause banners from apps when notifications are frequent", "", F.notifications.pause_frequent_banners, (v) => (F.notifications.pause_frequent_banners = v)));
      gn.appendChild(selectRow("Open notification banners in", "", F.notifications.open_banners_in, [{ v: "The mobile app", l: "The mobile app" }, { v: "R Control window", l: "R Control window" }], (v) => (F.notifications.open_banners_in = v)));
      gn.appendChild(actionRow("Manage app notification banners in Windows Settings", "", "Open", () => api("/api/desktop/windows-settings/notifications", { method: "POST" })));

      const gc = document.createElement("div");
      gc.className = "s-group";
      gc.innerHTML = "<h3>Calls</h3>";
      gc.appendChild(toggleRow("Make and manage calls from my mobile device", "", F.calls.enabled, (v) => (F.calls.enabled = v)));
      gc.appendChild(actionRow("Manage this PC's access to Calls in Windows Settings", "", "Open", () => api("/api/desktop/windows-settings/calls", { method: "POST" })));
      gc.appendChild(toggleRow("Show badge on taskbar", "", F.calls.show_badge, (v) => (F.calls.show_badge = v)));
      gc.appendChild(toggleRow("Show a notification on my PC when I'm in an active call", "", F.calls.active_call_notification, (v) => (F.calls.active_call_notification = v)));

      const gm = document.createElement("div");
      gm.className = "s-group";
      gm.innerHTML = "<h3>Messages</h3>";
      gm.appendChild(toggleRow("Show text messages from my mobile device", "", F.messages.enabled, (v) => (F.messages.enabled = v)));
      gm.appendChild(actionRow("Manage this PC's access to Messages in Windows Settings", "", "Open", () => api("/api/desktop/windows-settings/messages", { method: "POST" })));
      gm.appendChild(toggleRow("Allow R Control to send MMS attachments", "", F.messages.send_mms, (v) => (F.messages.send_mms = v)));
      gm.appendChild(toggleRow("Allow R Control to receive MMS attachments", "", F.messages.receive_mms, (v) => (F.messages.receive_mms = v)));
      gm.appendChild(toggleRow("Automatically download MMS attachments", "", F.messages.auto_download_mms, (v) => (F.messages.auto_download_mms = v)));
      gm.appendChild(toggleRow("Show notification banners", "", F.messages.show_banners, (v) => (F.messages.show_banners = v)));
      gm.appendChild(toggleRow("Show badge on taskbar", "", F.messages.show_badge, (v) => (F.messages.show_badge = v)));

      const gp = document.createElement("div");
      gp.className = "s-group";
      gp.innerHTML = "<h3>Photos</h3>";
      gp.appendChild(toggleRow("Allow R Control to show photos from my mobile device", "", F.photos.show_photos, (v) => (F.photos.show_photos = v)));
      gp.appendChild(toggleRow("Allow R Control to delete photos from my mobile device", "", F.photos.allow_delete, (v) => (F.photos.allow_delete = v)));

      const ga = document.createElement("div");
      ga.className = "s-group";
      ga.innerHTML = "<h3>Apps</h3>";
      ga.appendChild(toggleRow("Use apps from my mobile device", "", F.apps.enabled, (v) => (F.apps.enabled = v)));
      ga.appendChild(actionRow("Manage this PC's access to Apps in Windows Settings", "", "Open", () => api("/api/desktop/windows-settings/apps", { method: "POST" })));
      ga.appendChild(toggleRow("Hide my mobile screen while it's connected to my PC", "Protects privacy in shared environments", F.apps.hide_mobile_screen, (v) => (F.apps.hide_mobile_screen = v)));
      ga.appendChild(toggleRow("Optimize app window sizing on my PC", "", F.apps.optimize_sizing, (v) => (F.apps.optimize_sizing = v)));
      ga.appendChild(toggleRow("Show recently used apps and websites in the Windows notification area", "", F.apps.show_recent_in_tray, (v) => (F.apps.show_recent_in_tray = v)));
      ga.appendChild(toggleRow("Always open apps in expanded screen", "", F.apps.always_expanded, (v) => (F.apps.always_expanded = v)));
      ga.appendChild(selectRow("Hear audio from", "", F.apps.hear_audio_from, [{ v: "Computer", l: "Computer" }, { v: "Mobile device", l: "Mobile device" }], (v) => (F.apps.hear_audio_from = v)));

      body.append(gn, gc, gm, gp, ga);
    } else if (tab === "additional") {
      const A = S.additional;
      const g = document.createElement("div");
      g.className = "s-group";
      g.innerHTML = "<h3>Additional &amp; Cross-Device Settings</h3>";
      g.appendChild(toggleRow("Sync over mobile data", "Allow sync over mobile data when not connected to Wi-Fi", A.sync_mobile_data, (v) => (A.sync_mobile_data = v)));
      g.appendChild(toggleRow("Wallpaper", "Make app background match mobile device wallpaper", A.match_wallpaper, (v) => (A.match_wallpaper = v)));
      g.appendChild(actionRow("Turn on transparency effects in Windows Settings", "", "Open", () => api("/api/desktop/windows-settings/transparency", { method: "POST" })));
      g.appendChild(actionRow("Transferred files", "Manage transferred files under Windows Mobile devices", "Open", () => api("/api/desktop/windows-settings/mobile-devices", { method: "POST" })));
      g.appendChild(toggleRow("Instant Hotspot", "Allow this PC to use your mobile hotspot", A.instant_hotspot, (v) => (A.instant_hotspot = v)));
      g.appendChild(toggleRow("Audio player", "Show audio currently playing from my device", A.audio_player, (v) => (A.audio_player = v)));
      g.appendChild(toggleRow("Cross-device copy and paste", "Share clipboard text between Windows and your mobile device", A.cross_device_clipboard, (v) => (A.cross_device_clipboard = v)));
      body.append(g);
    } else if (tab === "startmenu") {
      const M = S.start_menu;
      const g1 = document.createElement("div");
      g1.className = "s-group";
      g1.innerHTML = "<h3>Start Menu Notifications</h3>";
      g1.appendChild(toggleRow("Badges", "Show badges for unread messages and notifications in the Start menu", M.badges, (v) => (M.badges = v)));
      g1.appendChild(toggleRow("Notification previews", "Show full notifications when hovering over them in the Start menu", M.notification_previews, (v) => (M.notification_previews = v)));

      const g2 = document.createElement("div");
      g2.className = "s-group";
      g2.innerHTML = "<h3>Recent Content in Start Menu</h3>";
      g2.appendChild(toggleRow("Recent content", "Show my recent mobile device content in the Start menu", M.recent_content, (v) => (M.recent_content = v)));
      g2.appendChild(toggleRow("Show recent photos in the Start menu", "", M.recent_photos, (v) => (M.recent_photos = v)));
      g2.appendChild(toggleRow("Show recent messages in the Start menu", "", M.recent_messages, (v) => (M.recent_messages = v)));
      g2.appendChild(toggleRow("Show recent notifications from mobile device apps in the Start menu", "", M.recent_notifications, (v) => (M.recent_notifications = v)));
      g2.appendChild(toggleRow("Show recent calls in the Start menu", "", M.recent_calls, (v) => (M.recent_calls = v)));
      g2.appendChild(actionRow("Open Windows Start Personalization", "Configure native Windows Start sidebar settings", "Open", () => api("/api/desktop/windows-settings/start", { method: "POST" })));
      body.append(g1, g2);
    }
  }

  // Event bindings
  document.querySelectorAll(".nav-tab").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));
  document.querySelectorAll(".s-tab").forEach((b) => b.addEventListener("click", () => renderSettingsTab(b.dataset.stab)));
  $("btnSettings").addEventListener("click", () => switchView("settings"));
  $("btnShortcuts").addEventListener("click", () => $("shortcutsModal").classList.add("open"));
  $("closeShortcutsBtn").addEventListener("click", () => $("shortcutsModal").classList.remove("open"));
  $("btnRefresh").addEventListener("click", () => { bootstrap(); toast("Refreshed"); });
  $("btnPhoneScreen").addEventListener("click", () => switchView("screen"));

  $("btnDnd").addEventListener("click", () => saveStatePatch({ dnd: !DATA.state.dnd }));
  $("btnAudio").addEventListener("click", () => saveStatePatch({ audio_player: !DATA.state.audio_player }));
  $("btnVolMode").addEventListener("click", () => {
    const order = ["on", "vibrate", "off"];
    const next = order[(order.indexOf(DATA.state.volume_mode || "on") + 1) % order.length];
    saveStatePatch({ volume_mode: next });
  });
  $("volSlider").addEventListener("input", (e) => {
    $("volValue").textContent = `${e.target.value}%`;
  });
  $("volSlider").addEventListener("change", (e) => saveStatePatch({ volume_level: parseInt(e.target.value, 10) }));

  $("btnClearNotifs").addEventListener("click", async () => {
    await api("/api/desktop/notifications/clear", { method: "POST" });
    DATA.notifications = [];
    renderNotifications();
    toast("Notifications cleared");
  });

  // Dialer
  document.querySelectorAll(".dial-key").forEach((k) => {
    k.addEventListener("click", () => ($("dialInput").value += k.textContent));
  });
  $("btnDial").addEventListener("click", async () => {
    const num = $("dialInput").value.trim();
    if (!num) return;
    const r = await api("/api/desktop/calls/dial", { method: "POST", body: JSON.stringify({ number: num }) });
    DATA.calls.unshift(r.call);
    renderCalls();
    toast(`Dialing ${num}...`);
  });
  $("btnMuteCall").addEventListener("click", () => {
    DATA.state.call_muted = !DATA.state.call_muted;
    toast(DATA.state.call_muted ? "Call Muted" : "Call Unmuted");
  });
  $("btnEndCall").addEventListener("click", () => toast("Call Ended"));

  // Messages
  async function sendMsg() {
    const text = $("msgInput").value.trim();
    if (!text) return;
    const to = $("msgToInput").value.trim() || "iPhone";
    const r = await api("/api/desktop/messages/send", { method: "POST", body: JSON.stringify({ to, text }) });
    DATA.messages.push(r.message);
    $("msgInput").value = "";
    renderMessages();
  }
  $("btnSendMsg").addEventListener("click", sendMsg);
  $("btnNewMessage").addEventListener("click", () => { $("msgToInput").focus(); });
  $("msgInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMsg();
    }
  });

  // Photos modal controls
  $("btnRefreshPhotos").addEventListener("click", loadPhotos);
  $("btnOpenShareFolder").addEventListener("click", () => api("/api/desktop/open-folder", { method: "POST" }));
  $("btnOpenShare2").addEventListener("click", () => api("/api/desktop/open-folder", { method: "POST" }));
  $("pmPrev").addEventListener("click", () => openPhoto(activePhotoIdx - 1));
  $("pmNext").addEventListener("click", () => openPhoto(activePhotoIdx + 1));
  $("pmClose").addEventListener("click", closePhoto);
  $("pmDelete").addEventListener("click", deleteActivePhoto);
  $("pmCopy").addEventListener("click", () => toast("Photo path copied"));
  $("pmSave").addEventListener("click", () => {
    if (activePhotoIdx >= 0) {
      const a = document.createElement("a");
      a.href = `/api/desktop/photo-file?path=${encodeURIComponent(PHOTOS[activePhotoIdx].path)}`;
      a.download = PHOTOS[activePhotoIdx].name;
      a.click();
    }
  });
  $("pmShare").addEventListener("click", () => toast("Opened share options"));

  // Apps tiles
  document.querySelectorAll(".app-tile").forEach((t) => {
    t.addEventListener("click", () => {
      if (t.dataset.openView) switchView(t.dataset.openView);
      else if (t.dataset.openUrl) window.open(t.dataset.openUrl, "_blank");
    });
  });
  document.querySelectorAll("[data-win-settings]").forEach((b) => {
    b.addEventListener("click", () => api(`/api/desktop/windows-settings/${b.dataset.winSettings}`, { method: "POST" }));
  });


  // In-App Software Version & 1-Click Update Installer
  let PENDING_UPDATE_URL = "";
  async function checkSoftwareUpdate(manual = false) {
    try {
      if (manual) toast("Checking for R Control updates…");
      const info = await api("/api/desktop/update/check");
      if ($("appVersionBadge") && info.current_version) {
        $("appVersionBadge").textContent = "v" + info.current_version;
      }
      if (info.ok && info.update_available && info.download_url) {
        PENDING_UPDATE_URL = info.download_url;
        const banner = $("updateBanner");
        if (banner) {
          $("updateBannerTitle").textContent = `✨ Update Available: R Control v${info.latest_version}`;
          $("updateBannerSub").textContent = `Installed: v${info.current_version} → Ready to install v${info.latest_version} automatically inside R Control.`;
          banner.style.display = "flex";
        }
        if (DATA && Array.isArray(DATA.notifications) && !DATA.notifications.some((n) => n.id === "app-update-" + info.latest_version)) {
          DATA.notifications.unshift({
            id: "app-update-" + info.latest_version,
            app: "R Control Update",
            title: `Update v${info.latest_version} available`,
            body: "Click 'Update & Install Now' at the top to install automatically.",
            time: "Just now",
            unread: true,
          });
          renderNotifications();
        }
      } else if (manual) {
        toast(info.ok ? `You're up to date (v${info.current_version})` : `Update check failed: ${info.error || "offline"}`);
      }
    } catch (_) {
      if (manual) toast("Could not reach update server");
    }
  }

  $("btnCheckUpdatesNow")?.addEventListener("click", () => checkSoftwareUpdate(true));
  $("btnDismissUpdate")?.addEventListener("click", () => {
    if ($("updateBanner")) $("updateBanner").style.display = "none";
  });
  $("btnInstallUpdateNow")?.addEventListener("click", async () => {
    const btn = $("btnInstallUpdateNow");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "⏳ Downloading & Installing…";
    }
    toast("Downloading update… R Control will restart automatically.");
    try {
      const r = await api("/api/desktop/update/apply", {
        method: "POST",
        body: JSON.stringify({ download_url: PENDING_UPDATE_URL }),
      });
      if (r && r.ok === false) {
        toast(r.error || "Update failed");
        if (btn) {
          btn.disabled = false;
          btn.textContent = "⬇ Update & Install Now";
        }
      }
    } catch (_) {
      // Expected when R Control.exe exits to swap itself and relaunch!
    }
  });


  // Automatically check & install updates whenever laptop connects to the internet (and every 10 mins)
  let autoUpdateTimer = null;
  const origCheck = checkSoftwareUpdate;
  checkSoftwareUpdate = async function(manual = false) {
    await origCheck(manual);
    if (!manual && PENDING_UPDATE_URL && navigator.onLine && !autoUpdateTimer) {
      const sub = $("updateBannerSub");
      if (sub) sub.textContent = "Internet connected — installing update automatically in 5 seconds (click Later to cancel)…";
      autoUpdateTimer = setTimeout(() => {
        autoUpdateTimer = null;
        if (PENDING_UPDATE_URL && $("updateBanner") && $("updateBanner").style.display !== "none") {
          $("btnInstallUpdateNow")?.click();
        }
      }, 5000);
    }
  };
  $("btnDismissUpdate")?.addEventListener("click", () => {
    if (autoUpdateTimer) { clearTimeout(autoUpdateTimer); autoUpdateTimer = null; }
  });
  window.addEventListener("online", () => checkSoftwareUpdate(false));
  setInterval(() => { if (navigator.onLine) checkSoftwareUpdate(false); }, 600000);

  // Built-in AirPlay & Bonjour (zero path setup)
  async function refreshAirplayStatus() {
    try {
      const st = await api("/api/desktop/airplay/status");
      const apBadge = $("badgeAirplayEngine");
      const bjBadge = $("badgeBonjourStatus");
      const bjBtn = $("btnInstallBonjour");
      if (apBadge) apBadge.textContent = st.airplay_ready ? "AirPlay Engine: Ready (Built-In)" : "AirPlay Engine: Auto-Downloads on Start";
      if (bjBadge) bjBadge.textContent = st.bonjour_installed ? `Bonjour Service: ${st.bonjour_status || "Running"}` : "Bonjour Service: Needs 1-Click Setup";
      if (bjBtn) bjBtn.style.display = st.bonjour_installed ? "none" : "inline-flex";
    } catch (_) {}
  }
  $("btnInstallBonjour")?.addEventListener("click", async () => {
    toast("Starting Apple Bonjour setup…");
    const r = await api("/api/desktop/airplay/bonjour", { method: "POST" });
    toast(r.message || "Bonjour setup launched");
    setTimeout(refreshAirplayStatus, 6000);
  });
  $("btnLaunchAirplay")?.addEventListener("click", async () => {
    toast("Starting built-in AirPlay receiver…");
    const r = await api("/api/desktop/airplay/launch", { method: "POST", body: JSON.stringify({}) });
    toast(r.message || "AirPlay status updated");
    refreshAirplayStatus();
    refreshSshStatus();
  });
  // SSH server (localhost-only API)
  let SSH = null;
  function renderSsh(st) {
    SSH = st;
    if ($("sshStatus")) $("sshStatus").textContent = !st.available ? "Unavailable in this build" : st.running ? `On (port ${st.port})` : "Off";
    if ($("sshConnect")) $("sshConnect").textContent = st.connect_command || "--";
    if ($("sshUser")) $("sshUser").textContent = st.username || "--";
    if ($("sshPassword")) $("sshPassword").textContent = st.password || "------";
    if ($("btnSshToggle")) $("btnSshToggle").textContent = st.running ? "Turn Off SSH" : "Turn On SSH";
  }
  async function refreshSshStatus() {
    try { renderSsh(await api("/api/desktop/ssh/status")); } catch (_) {}
  }
  $("btnSshToggle")?.addEventListener("click", async () => {
    const r = await api(SSH?.running ? "/api/desktop/ssh/disable" : "/api/desktop/ssh/enable", { method: "POST" });
    renderSsh(r);
    toast(r.message || (r.running ? "SSH on" : "SSH off"));
  });
  $("btnSshCopy")?.addEventListener("click", () => {
    navigator.clipboard?.writeText($("sshConnect").textContent);
    toast("Copied SSH command");
  });
  $("btnSshNewPassword")?.addEventListener("click", async () => {
    const r = await api("/api/desktop/ssh/regenerate-password", { method: "POST" });
    renderSsh(r);
    toast("New SSH password generated");
  });
  $("btnCopyUrl").addEventListener("click", () => {
    navigator.clipboard?.writeText($("remoteUrl").textContent);
    toast("Copied URL");
  });
  $("btnNewPin").addEventListener("click", async () => {
    const r = await api("/api/desktop/pin/regenerate", { method: "POST" });
    $("remotePin").textContent = r.pin;
    toast(`New PIN: ${r.pin}`);
  });

  // First-Run Setup Modal
  $("btnFinishFirstRun").addEventListener("click", async () => {
    await api("/api/desktop/first-run", {
      method: "POST",
      body: JSON.stringify({
        enable_startup: $("frStartup").checked,
        create_desktop_shortcut: $("frDesktop").checked,
        show_in_start: $("frStartMenu").checked,
      }),
    });
    $("firstRunModal").classList.remove("open");
    toast("R Control setup complete!");
  });

  // ALL REQUESTED KEYBOARD SHORTCUTS
  document.addEventListener("keydown", (e) => {
    const ctrl = e.ctrlKey || e.metaKey;
    const shift = e.shiftKey;
    const alt = e.altKey;
    const k = e.key.toLowerCase();

    // Photo lightbox shortcuts
    if ($("photoModal").classList.contains("open")) {
      if (e.key === "Escape") return closePhoto();
      if (e.key === "ArrowLeft" || e.key === "ArrowUp") { e.preventDefault(); return openPhoto(activePhotoIdx - 1); }
      if (e.key === "ArrowRight" || e.key === "ArrowDown") { e.preventDefault(); return openPhoto(activePhotoIdx + 1); }
      if (e.key === "Delete") { e.preventDefault(); return deleteActivePhoto(); }
      if (ctrl && k === "h") { e.preventDefault(); return toast("Photo Share"); }
      if (ctrl && k === "c") { e.preventDefault(); return toast("Photo Copied"); }
      if (ctrl && k === "o") { e.preventDefault(); return window.open($("photoModalImg").src, "_blank"); }
      if (ctrl && k === "s") { e.preventDefault(); return $("pmSave").click(); }
    }

    if (e.key === "F5" || (ctrl && !shift && k === "r")) { e.preventDefault(); bootstrap(); toast("Refreshed"); return; }
    if (ctrl && shift && k === "d") { e.preventDefault(); $("btnDnd").click(); return; }
    if (ctrl && shift && k === "a") { e.preventDefault(); $("btnAudio").click(); return; }
    if (ctrl && shift && k === "v") { e.preventDefault(); $("btnVolMode").click(); return; }
    if (ctrl && !shift && k === "p") { e.preventDefault(); switchView("screen"); return; }
    if (ctrl && alt && k === "k") { e.preventDefault(); $("btnClearNotifs").click(); return; }

    if (ctrl && k === "1") { e.preventDefault(); switchView("calls"); return; }
    if (ctrl && k === "2") { e.preventDefault(); switchView("messages"); return; }
    if (ctrl && k === "3") { e.preventDefault(); switchView("photos"); return; }
    if (ctrl && k === "4") { e.preventDefault(); switchView("apps"); return; }
    if (ctrl && e.key === ",") { e.preventDefault(); switchView("settings"); return; }
    if (ctrl && e.key === ".") { e.preventDefault(); $("shortcutsModal").classList.toggle("open"); return; }

    if (ctrl && k === "n") { e.preventDefault(); switchView("messages"); $("msgToInput").focus(); return; }
    if (ctrl && shift && k === "m") { e.preventDefault(); $("btnMuteCall").click(); return; }
    if (ctrl && shift && k === "h") { e.preventDefault(); $("btnEndCall").click(); return; }
    if (e.key === "Escape") { $("shortcutsModal").classList.remove("open"); }
  });

  // Startup sequence with Gold R Splash Screen
  initClock();
  bootstrap().finally(() => {
    setTimeout(() => $("splashScreen").classList.add("hidden"), 1350);
  });
})();
