(() => {
  const canvas = document.getElementById("mapCanvas");
  const ctx = canvas.getContext("2d");
  const panel = document.getElementById("panel");
  const fab = document.getElementById("fab");
  const statusBadge = document.getElementById("statusBadge");
  const coordText = document.getElementById("coordText");
  const headingText = document.getElementById("headingText");
  const progressText = document.getElementById("progressText");
  const nearbyList = document.getElementById("nearbyList");
  const toast = document.getElementById("toast");
  const toastText = document.getElementById("toastText");
  const confirmBox = document.getElementById("confirmBox");
  const confirmText = document.getElementById("confirmText");

  let markers = [];
  let collected = new Set();
  let pose = { state: "idle", map_x: null, map_y: null, heading_deg: null };
  let trail = [];
  let cam = { x: 0, y: 0, zoom: 1.0 };
  let batchMode = false;
  let dragStart = null;
  let selectRect = null;
  let lastUndoId = null;
  let pendingConfirmId = null;
  let toastTimer = null;
  let ws = null;

  if (window.innerWidth < 680) panel.classList.add("collapsed");

  function resize() {
    canvas.width = window.innerWidth * devicePixelRatio;
    canvas.height = window.innerHeight * devicePixelRatio;
    ctx.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
    draw();
  }
  window.addEventListener("resize", resize);

  function toScreen(wx, wy) {
    return [
      window.innerWidth / 2 + (wx - cam.x) * cam.zoom,
      window.innerHeight / 2 + (wy - cam.y) * cam.zoom,
    ];
  }
  function toWorld(sx, sy) {
    return [
      cam.x + (sx - window.innerWidth / 2) / cam.zoom,
      cam.y + (sy - window.innerHeight / 2) / cam.zoom,
    ];
  }

  function updateUI() {
    const mapState = { idle: "待机", tracking: "追踪中", lost: "失锁", paused: "暂停" };
    statusBadge.textContent = mapState[pose.state] || pose.state;
    statusBadge.className = "badge " + (pose.state || "idle");
    coordText.textContent =
      pose.map_x != null ? `${Math.round(pose.map_x)}, ${Math.round(pose.map_y)}` : "--";
    headingText.textContent = pose.heading_deg != null ? `${Math.round(pose.heading_deg)}°` : "--";
    progressText.textContent = `${collected.size} / ${markers.length}`;
  }

  function renderNearby(items) {
    nearbyList.innerHTML = "";
    if (!items || !items.length) {
      nearbyList.innerHTML = '<li class="empty">暂无未清附近点位</li>';
      return;
    }
    for (const item of items) {
      const li = document.createElement("li");
      li.innerHTML = `<span>${item.name}</span><span>${Math.round(item.distance_px)}px</span>`;
      li.onclick = () => {
        cam.x = item.x;
        cam.y = item.y;
        draw();
      };
      nearbyList.appendChild(li);
    }
  }

  function showToast(text, undoId) {
    toastText.textContent = text;
    lastUndoId = undoId || null;
    toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.add("hidden"), 6000);
  }

  function draw() {
    const w = window.innerWidth, h = window.innerHeight;
    ctx.fillStyle = "#101217";
    ctx.fillRect(0, 0, w, h);

    // 轻微参考网格
    const step = 100 * cam.zoom;
    if (step > 18) {
      ctx.strokeStyle = "rgba(255,255,255,0.04)";
      ctx.lineWidth = 1;
      const ox = (w / 2 - cam.x * cam.zoom) % step;
      const oy = (h / 2 - cam.y * cam.zoom) % step;
      ctx.beginPath();
      for (let x = ox; x < w; x += step) { ctx.moveTo(x, 0); ctx.lineTo(x, h); }
      for (let y = oy; y < h; y += step) { ctx.moveTo(0, y); ctx.lineTo(w, y); }
      ctx.stroke();
    }

    // 轨迹线
    if (trail.length > 1) {
      ctx.strokeStyle = "rgba(212, 175, 55, 0.45)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      trail.forEach((pt, idx) => {
        const [sx, sy] = toScreen(pt[0], pt[1]);
        if (idx === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
      });
      ctx.stroke();
    }

    // 宝箱与探索点
    for (const m of markers) {
      const [sx, sy] = toScreen(m.x, m.y);
      if (sx < -20 || sy < -20 || sx > w + 20 || sy > h + 20) continue;
      const done = collected.has(m.id);
      ctx.beginPath();
      ctx.arc(sx, sy, done ? 5 : 7, 0, Math.PI * 2);
      ctx.fillStyle = done ? "rgba(113,113,122,0.55)" : "#f59e0b";
      ctx.fill();
      ctx.strokeStyle = done ? "#3f3f46" : "#fff7ed";
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }

    // 实时金色方向箭头
    if (pose.map_x != null && pose.map_y != null) {
      const [px, py] = toScreen(pose.map_x, pose.map_y);
      const rad = ((pose.heading_deg || 0) * Math.PI) / 180;
      ctx.save();
      ctx.translate(px, py);
      ctx.rotate(rad);
      ctx.beginPath();
      ctx.moveTo(0, -14);
      ctx.lineTo(9, 10);
      ctx.lineTo(0, 5);
      ctx.lineTo(-9, 10);
      ctx.closePath();
      ctx.fillStyle = pose.state === "tracking" ? "#f5d97e" : "#a1a1aa";
      ctx.fill();
      ctx.strokeStyle = "#111";
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.restore();
    }

    if (selectRect) {
      ctx.fillStyle = "rgba(212, 175, 55, 0.16)";
      ctx.strokeStyle = "#d4af37";
      ctx.lineWidth = 1.5;
      ctx.fillRect(selectRect.x, selectRect.y, selectRect.w, selectRect.h);
      ctx.strokeRect(selectRect.x, selectRect.y, selectRect.w, selectRect.h);
    }
  }

  async function api(url, method = "GET", body = null) {
    const opt = { method, headers: {} };
    if (body !== null) {
      opt.headers["Content-Type"] = "application/json";
      opt.body = JSON.stringify(body);
    }
    const res = await fetch(url, opt);
    return res.json();
  }

  function connectWs() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    ws = new WebSocket(`${proto}//${location.host}/ws`);
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "snapshot") {
        pose = msg.snapshot.pose || pose;
        renderNearby(msg.snapshot.nearby || []);
        updateUI(); draw();
      } else if (msg.type === "pose") {
        pose = msg.pose || pose;
        if (pose.map_x != null && pose.map_y != null && pose.state === "tracking") {
          trail.push([pose.map_x, pose.map_y]);
          if (trail.length > 200) trail.shift();
        }
        renderNearby(msg.nearby || []);
        updateUI(); draw();
      } else if (msg.type === "progress") {
        collected = new Set(msg.collected || []);
        updateUI(); draw();
      } else if (msg.type === "auto_mark") {
        showToast(`已自动标清：${msg.event.name}`, msg.event.undo_entry_id);
      } else if (msg.type === "auto_mark_confirm") {
        pendingConfirmId = msg.event.marker_id;
        confirmText.textContent = `确认已清「${msg.event.name}」？（${msg.event.reason}）`;
        confirmBox.classList.remove("hidden");
      }
    };
    ws.onclose = () => setTimeout(connectWs, 2000);
  }

  canvas.addEventListener("pointerdown", (e) => {
    dragStart = { x: e.clientX, y: e.clientY, camX: cam.x, camY: cam.y, moved: false };
    if (batchMode) selectRect = { x: e.clientX, y: e.clientY, w: 0, h: 0 };
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!dragStart) return;
    const dx = e.clientX - dragStart.x, dy = e.clientY - dragStart.y;
    if (Math.hypot(dx, dy) > 4) dragStart.moved = true;
    if (batchMode && selectRect) {
      selectRect.w = dx; selectRect.h = dy;
      draw();
    } else {
      cam.x = dragStart.camX - dx / cam.zoom;
      cam.y = dragStart.camY - dy / cam.zoom;
      draw();
    }
  });
  canvas.addEventListener("pointerup", async (e) => {
    if (batchMode && selectRect) {
      const x1 = Math.min(selectRect.x, selectRect.x + selectRect.w);
      const y1 = Math.min(selectRect.y, selectRect.y + selectRect.h);
      const x2 = Math.max(selectRect.x, selectRect.x + selectRect.w);
      const y2 = Math.max(selectRect.y, selectRect.y + selectRect.h);
      const ids = markers
        .filter((m) => {
          const [sx, sy] = toScreen(m.x, m.y);
          return sx >= x1 && sx <= x2 && sy >= y1 && sy <= y2 && !collected.has(m.id);
        })
        .map((m) => m.id);
      if (ids.length) {
        const res = await api("/api/progress/batch", "POST", { marker_ids: ids, collected: true });
        if (res.ok) showToast(`已批清 ${ids.length} 个点位`, res.entry.entry_id);
      }
      selectRect = null;
    } else if (dragStart && !dragStart.moved) {
      for (const m of markers) {
        const [sx, sy] = toScreen(m.x, m.y);
        if (Math.hypot(sx - e.clientX, sy - e.clientY) <= 12) {
          const url = collected.has(m.id) ? "/api/progress/unmark" : "/api/progress/mark";
          await api(url, "POST", { marker_id: m.id });
          break;
        }
      }
    }
    dragStart = null;
    draw();
  });
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.15 : 0.87;
    cam.zoom = Math.max(0.2, Math.min(6.0, cam.zoom * factor));
    draw();
  }, { passive: false });

  document.getElementById("collapseBtn").onclick = () => panel.classList.add("collapsed");
  fab.onclick = () => panel.classList.toggle("collapsed");
  document.getElementById("centerBtn").onclick = () => {
    if (pose.map_x != null) { cam.x = pose.map_x; cam.y = pose.map_y; draw(); }
  };
  document.getElementById("batchBtn").onclick = (e) => {
    batchMode = !batchMode;
    e.target.classList.toggle("active", batchMode);
    canvas.classList.toggle("batch", batchMode);
  };
  document.getElementById("undoBtn").onclick = () => api("/api/progress/undo", "POST", {});
  document.getElementById("toastUndoBtn").onclick = () => {
    api("/api/progress/undo", "POST", { entry_id: lastUndoId });
    toast.classList.add("hidden");
  };
  document.getElementById("confirmOkBtn").onclick = () => {
    if (pendingConfirmId) api("/api/progress/mark", "POST", { marker_id: pendingConfirmId });
    pendingConfirmId = null;
    confirmBox.classList.add("hidden");
  };
  document.getElementById("confirmDismissBtn").onclick = () => {
    pendingConfirmId = null;
    confirmBox.classList.add("hidden");
  };
  document.getElementById("pairBtn").onclick = async () => {
    const st = await api("/api/state");
    document.getElementById("qrImg").src = "/qr.svg?card=1&t=" + Date.now();
    document.getElementById("pairInfo").textContent = st.lan_enabled
      ? `局域网地址：${(st.lan_urls || []).join(" / ") || "未检测到"} · 配对码：${st.pair_code}`
      : "当前未开启手机无线副屏（局域网监听已关闭）";
    document.getElementById("qrModal").classList.remove("hidden");
  };
  document.getElementById("closeQrBtn").onclick = () =>
    document.getElementById("qrModal").classList.add("hidden");

  (async () => {
    resize();
    const [mRes, pRes] = await Promise.all([api("/api/markers"), api("/api/progress")]);
    markers = mRes.markers || [];
    collected = new Set(pRes.collected || []);
    updateUI(); draw();
    connectWs();
  })();
})();
