const state = {
  token: localStorage.getItem("zk_token") || "",
  doors: [],
  users: [],
  levels: [],
  timezones: [],
  eventSource: null,
};

const DAY_LABELS = {
  Sun: "Dom", Mon: "Lun", Tue: "Mar", Wed: "Mié", Thu: "Jue", Fri: "Vie", Sat: "Sáb",
};
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

// --- API HELPER ---
async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
  const res = await fetch(path, { ...opts, headers });
  if (res.status === 401) {
    logout();
    throw new Error("Sesión expirada");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Error HTTP ${res.status}`);
  return data;
}

function showToast(msg, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.borderColor = isError ? "#ef4444" : "#3b82f6";
  el.classList.remove("hidden");
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.add("hidden"), 4000);
}

// --- AUTH ---
async function checkAuth() {
  if (!state.token) {
    showLogin();
    return;
  }
  try {
    await api("/api/auth/me");
    showApp();
  } catch {
    showLogin();
  }
}

function showLogin() {
  document.getElementById("login-view").classList.remove("hidden");
  document.getElementById("app-view").classList.add("hidden");
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
}

function initTheme() {
  // Siempre inicia en Modo Claro (el botón permite cambiar a Oscuro cuando quieras)
  applyTheme("light");
}

function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  const btn = document.getElementById("btn-theme-toggle");
  if (btn) btn.textContent = theme === "dark" ? "☀️ Claro" : "🌙 Oscuro";
}

document.getElementById("btn-theme-toggle").addEventListener("click", () => {
  const curr = document.documentElement.getAttribute("data-theme") || "light";
  applyTheme(curr === "dark" ? "light" : "dark");
});

document.getElementById("topbar-update-pill").addEventListener("click", () => {
  const settingsBtn = document.querySelector('.nav-item[data-tab="settings"]');
  if (settingsBtn) settingsBtn.click();
  document.getElementById("btn-check-update").click();
});

function showApp() {
  document.getElementById("login-view").classList.add("hidden");
  document.getElementById("app-view").classList.remove("hidden");
  loadDashboard();
  connectSSE();
  checkUpdatesSilent();
}

function logout() {
  state.token = "";
  localStorage.removeItem("zk_token");
  showLogin();
}

document.getElementById("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errEl = document.getElementById("login-error");
  errEl.classList.add("hidden");
  try {
    const data = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        username: document.getElementById("login-user").value.trim(),
        password: document.getElementById("login-pass").value,
      }),
    });
    state.token = data.access_token;
    localStorage.setItem("zk_token", state.token);
    showApp();
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  }
});

document.getElementById("btn-logout").addEventListener("click", logout);

// --- NAVIGATION ---
const TAB_TITLES = {
  dashboard: "Monitoreo y Puertas",
  users: "Usuarios y Huellas",
  levels: "Niveles de Acceso",
  timezones: "Horarios (Timezones)",
  events: "Eventos y Reportes",
  sync: "Sincronización y Respaldos",
  settings: "Panel y Ajustes",
};

document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => {
    const tab = btn.dataset.tab;
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-section").forEach((s) => s.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${tab}`).classList.add("active");
    document.getElementById("page-title").textContent = TAB_TITLES[tab] || tab;

    if (tab === "dashboard") loadDashboard();
    if (tab === "users") loadUsers();
    if (tab === "levels") loadLevels();
    if (tab === "timezones") loadTimezones();
    if (tab === "events") loadEvents();
    if (tab === "sync") loadSyncAndBackups();
    if (tab === "settings") loadSettings();
  });
});

// --- DASHBOARD ---
async function loadDashboard() {
  try {
    const [status, doorsRes, evRes] = await Promise.all([
      api("/api/panel/status"),
      api("/api/doors"),
      api("/api/events?limit=20"),
    ]);

    const pill = document.getElementById("conn-pill");
    const label = document.getElementById("conn-label");
    if (status.connected) {
      pill.className = "conn-pill ok";
      label.textContent = `Online · ${status.host}`;
    } else {
      pill.className = "conn-pill err";
      label.textContent = `Offline · ${status.host}`;
    }

    document.getElementById("sidebar-panel-ip").textContent = `${status.host}:${status.port}`;
    if (status.app_version) {
      document.getElementById("app-version-badge").textContent = `v${status.app_version}`;
    }
    document.getElementById("kpi-serial").textContent = status.serial_number || "—";
    document.getElementById("kpi-fw").textContent = status.firmware_version || status.last_error || "—";
    document.getElementById("kpi-users").textContent = status.db_stats?.users ?? 0;
    document.getElementById("kpi-fps").textContent = status.db_stats?.fingerprints ?? 0;
    document.getElementById("kpi-events").textContent = status.db_stats?.events ?? 0;
    document.getElementById("settings-panel-meta").textContent =
      `IP: ${status.host}:${status.port} · Serie: ${status.serial_number || "—"} · FW: ${status.firmware_version || "—"}`;

    state.doors = doorsRes.doors || [];
    syncDoorLabelsAcrossUI();
    renderDoors();
    renderLiveEvents(evRes.events || []);
  } catch (err) {
    showToast(err.message, true);
  }
}

function getDoorName(doorId) {
  const id = Number(doorId);
  if (!id) return "—";
  const found = state.doors.find((d) => Number(d.door_id) === id);
  return found && found.name ? found.name : `Puerta ${id}`;
}

function syncDoorLabelsAcrossUI() {
  // Update door filter selects (Niveles de Acceso & Eventos)
  const lvlDoorSel = document.getElementById("lvl-filter-door");
  if (lvlDoorSel) {
    const prev = lvlDoorSel.value;
    lvlDoorSel.innerHTML =
      `<option value="">Todas las puertas</option>` +
      [1, 2, 3, 4]
        .map((id) => `<option value="${id}">Incluye ${escapeHtml(getDoorName(id))}</option>`)
        .join("");
    lvlDoorSel.value = prev;
  }
  const evDoorSel = document.getElementById("ev-door");
  if (evDoorSel) {
    const prev = evDoorSel.value;
    evDoorSel.innerHTML =
      `<option value="">Todas las puertas</option>` +
      [1, 2, 3, 4]
        .map((id) => `<option value="${id}">${escapeHtml(getDoorName(id))}</option>`)
        .join("");
    evDoorSel.value = prev;
  }
  // Update door checkboxes in modals (Access Level & User)
  document.querySelectorAll(".lvl-door-cb, .u-door-cb").forEach((cb) => {
    const id = Number(cb.value);
    const label = cb.closest("label");
    if (label && id) {
      const textNode = [...label.childNodes].find((n) => n.nodeType === Node.TEXT_NODE);
      const txt = ` ${getDoorName(id)}`;
      if (textNode) textNode.textContent = txt;
      else label.appendChild(document.createTextNode(txt));
    }
  });
}

async function renameDoor(doorId) {
  const current = getDoorName(doorId);
  const next = prompt(`Nuevo nombre para la Puerta ${doorId}:`, current);
  if (next === null) return;
  const trimmed = next.trim();
  if (!trimmed) {
    showToast("El nombre de la puerta no puede estar vacío", true);
    return;
  }
  try {
    const res = await api(`/api/doors/${doorId}/settings`, {
      method: "PUT",
      body: JSON.stringify({ name: trimmed }),
    });
    const d = state.doors.find((x) => Number(x.door_id) === Number(doorId));
    if (d) d.name = res.door?.name || trimmed;
    syncDoorLabelsAcrossUI();
    renderDoors();
    showToast(`Puerta ${doorId} renombrada a "${trimmed}"`);
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderDoors() {
  const grid = document.getElementById("doors-grid");
  grid.innerHTML = state.doors
    .map((d) => {
      const sensor = d.live_state?.sensor || "Desconocido";
      const alarm = d.live_state?.alarm || "Ninguna";
      const sensorBadge =
        sensor === "Abierta" ? "badge-warning" : sensor === "Cerrada" ? "badge-success" : "badge-info";
      const alarmBadge = alarm !== "Ninguna" ? `<span class="badge badge-danger">🚨 ${alarm}</span>` : "";
      return `
        <div class="door-card" id="door-card-${d.door_id}">
          <div class="door-head">
            <div class="door-name-wrap">
              <span class="door-name">🚪 ${escapeHtml(d.name)}</span>
              <button type="button" class="btn-icon-edit" title="Cambiar nombre" onclick="renameDoor(${d.door_id})">✏️</button>
            </div>
            <div>
              <span class="badge ${sensorBadge}" id="door-sensor-${d.door_id}">${sensor}</span>
              ${alarmBadge}
            </div>
          </div>
          <div class="door-meta">
            <span>Relé #${d.door_id} · ${d.lock_drive_time}s</span>
            <span>Alarma: ${d.door_alarm_timeout}s</span>
            <span>Horario: #${d.valid_tz}</span>
          </div>
          <div class="door-actions">
            <button class="btn btn-success btn-sm" onclick="openDoor(${d.door_id}, ${d.lock_drive_time || 5})">🔓 Abrir (${d.lock_drive_time || 5}s)</button>
            <button class="btn btn-secondary btn-sm" onclick="normalOpen(${d.door_id}, true)">Mantener Abierta</button>
            <button class="btn btn-ghost btn-sm" onclick="normalOpen(${d.door_id}, false)">Normal</button>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderLiveEvents(events) {
  const tbody = document.getElementById("live-events-body");
  if (!events.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty">Aún no hay eventos registrados. Pasa una tarjeta o huella para verlos en vivo.</td></tr>`;
    return;
  }
  tbody.innerHTML = events.map(eventRowHtml).join("");
}

function eventRowHtml(ev) {
  const badgeClass = `badge-${ev.severity || "info"}`;
  const who = ev.user_name ? `${ev.pin} · ${escapeHtml(ev.user_name)}` : ev.pin || "—";
  return `
    <tr>
      <td>${escapeHtml(ev.event_time)}</td>
      <td>${escapeHtml(getDoorName(ev.door_id))}</td>
      <td>${who}</td>
      <td>${escapeHtml(ev.card_no || "—")}</td>
      <td><span class="badge ${badgeClass}">${escapeHtml(ev.event_label)}</span></td>
      <td>${escapeHtml(ev.verify_label || "—")}</td>
    </tr>
  `;
}

function connectSSE() {
  if (state.eventSource) state.eventSource.close();
  const es = new EventSource(`/api/events/stream?token=${encodeURIComponent(state.token)}`);
  state.eventSource = es;

  es.onmessage = (e) => {
    try {
      const msg = JSON.parse(e.data);
      if (msg.type === "event" && msg.data) {
        const tbody = document.getElementById("live-events-body");
        if (tbody.querySelector(".empty")) tbody.innerHTML = "";
        tbody.insertAdjacentHTML("afterbegin", eventRowHtml(msg.data));
        while (tbody.children.length > 30) tbody.removeChild(tbody.lastChild);
        const kpi = document.getElementById("kpi-events");
        kpi.textContent = String(Number(kpi.textContent || 0) + 1);
      } else if (msg.type === "doors" && Array.isArray(msg.data)) {
        msg.data.forEach((st) => {
          const el = document.getElementById(`door-sensor-${st.door_id}`);
          if (el) {
            el.textContent = st.sensor;
            el.className =
              "badge " +
              (st.sensor === "Abierta" ? "badge-warning" : st.sensor === "Cerrada" ? "badge-success" : "badge-info");
          }
        });
      }
    } catch {}
  };
  es.onerror = () => {
    document.getElementById("sse-status").textContent = "Reconectando...";
  };
  es.onopen = () => {
    document.getElementById("sse-status").textContent = "En vivo";
  };
}

// --- DOOR ACTIONS ---
async function openDoor(doorId, duration = 5) {
  try {
    await api(`/api/doors/${doorId}/open`, {
      method: "POST",
      body: JSON.stringify({ duration }),
    });
    showToast(`Puerta ${doorId} abierta por ${duration}s`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function normalOpen(doorId, enable) {
  try {
    await api(`/api/doors/${doorId}/normal-open`, {
      method: "POST",
      body: JSON.stringify({ enable }),
    });
    showToast(`Puerta ${doorId}: ${enable ? "Modo Normal Abierto ACTIVADO" : "Modo Normal restaurado"}`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function triggerAux(auxId) {
  try {
    await api(`/api/doors/aux/${auxId}`, { method: "POST", body: JSON.stringify({ duration: 5 }) });
    showToast(`Salida auxiliar ${auxId} activada (5s)`);
  } catch (err) {
    showToast(err.message, true);
  }
}

document.getElementById("btn-cancel-alarm").addEventListener("click", async () => {
  try {
    await api("/api/doors/cancel-alarm", { method: "POST" });
    showToast("Alarma cancelada en el panel");
  } catch (err) {
    showToast(err.message, true);
  }
});

async function syncPanel() {
  showToast("Sincronizando datos desde el inBio460...");
  try {
    const res = await api("/api/panel/sync-all", { method: "POST" });
    const c = res.counts || {};
    showToast(`Sincronizado: ${c.users ?? 0} usuarios, ${c.authorizations ?? 0} permisos, ${c.timezones ?? 0} horarios`);
    loadDashboard();
  } catch (err) {
    showToast(err.message, true);
  }
}

document.getElementById("btn-sync-panel").addEventListener("click", syncPanel);
document.getElementById("btn-sync-all-2").addEventListener("click", syncPanel);

// --- USERS & FINGERPRINTS ---
let userStatusFilter = "all";

async function loadUsers(q = null) {
  const query = q !== null ? q : (document.getElementById("user-search")?.value || "");
  try {
    const params = new URLSearchParams();
    if (query.trim()) params.set("q", query.trim());
    if (userStatusFilter !== "all") params.set("status", userStatusFilter);
    const data = await api(`/api/users${params.toString() ? `?${params.toString()}` : ""}`);
    state.users = data.users || [];

    document.getElementById("cnt-usr-all").textContent = String(data.all_count ?? state.users.length);
    document.getElementById("cnt-usr-active").textContent = String(data.active_count ?? 0);
    document.getElementById("cnt-usr-inactive").textContent = String(data.inactive_count ?? 0);

    const tbody = document.getElementById("users-body");
    if (!state.users.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="empty">No se encontraron usuarios para este filtro.</td></tr>`;
      return;
    }
    tbody.innerHTML = state.users
      .map((u) => {
        const active = u.is_active !== false;
        const statusBadge = active
          ? `<span class="badge badge-success">Activo</span>`
          : `<span class="badge badge-danger">Inactivo</span>`;
        const lvlBadges = (u.levels || []).length
          ? u.levels.map((l) => `<span class="badge badge-info">${escapeHtml(l.name)}</span>`).join(" ")
          : `<span class="muted">Sin nivel</span>`;
        const authSummary = (u.authorizations || []).length
          ? u.authorizations
              .map((a) => `${a.doors.map((d) => `P${d}`).join(",")} (H#${a.timezone_id})`)
              .join(" · ")
          : "Sin acceso";
        return `
          <tr class="${active ? "" : "row-inactive"}">
            <td><strong>${escapeHtml(u.pin)}</strong></td>
            <td>${escapeHtml(u.name || "—")} <div class="muted">${escapeHtml(u.department || "")}</div></td>
            <td>${statusBadge}</td>
            <td>${u.card_no || "—"}</td>
            <td>${lvlBadges}</td>
            <td><span class="muted">${authSummary}</span></td>
            <td><span class="badge badge-info">👆 ${u.fingerprint_count}</span></td>
            <td>
              <button class="btn ${active ? "btn-ghost" : "btn-success"} btn-sm" onclick="toggleUserActive('${escapeAttr(u.pin)}', ${!active})">${active ? "Desactivar" : "Activar"}</button>
              <button class="btn btn-secondary btn-sm" onclick="editUser('${escapeAttr(u.pin)}')">Editar</button>
              <button class="btn btn-secondary btn-sm" onclick="openFpModal('${escapeAttr(u.pin)}', '${escapeAttr(u.name || u.pin)}')">Huellas</button>
              <button class="btn btn-danger btn-sm" onclick="deleteUser('${escapeAttr(u.pin)}')">Eliminar</button>
            </td>
          </tr>
        `;
      })
      .join("");
  } catch (err) {
    showToast(err.message, true);
  }
}

async function toggleUserActive(pin, nextActive) {
  const actionTxt = nextActive ? "activar (restaurar permisos en el inBio460)" : "desactivar (revocar acceso en el inBio460)";
  if (!confirm(`¿Seguro que deseas ${actionTxt} al usuario PIN ${pin}?`)) return;
  try {
    const res = await api(`/api/users/${encodeURIComponent(pin)}/status`, {
      method: "PATCH",
      body: JSON.stringify({ is_active: nextActive, push_to_panel: true }),
    });
    showToast(
      res.warning || `Usuario ${pin} marcado como ${nextActive ? "Activo" : "Inactivo"}`,
      Boolean(res.warning)
    );
    loadUsers();
  } catch (err) {
    showToast(err.message, true);
  }
}

document.getElementById("user-search").addEventListener("input", (e) => loadUsers(e.target.value));
document.querySelectorAll("#user-status-filter .seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#user-status-filter .seg-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    userStatusFilter = btn.dataset.status;
    loadUsers();
  });
});

async function renderUserLevelsPicker(selectedIds = []) {
  if (!state.levels.length) {
    try {
      const res = await api("/api/access/levels");
      state.levels = res.levels || [];
    } catch {}
  }
  const box = document.getElementById("u-levels-box");
  if (!state.levels.length) {
    box.innerHTML = `<span class="muted">No hay niveles creados aún. Puedes crearlos en "Niveles de Acceso".</span>`;
    return;
  }
  box.innerHTML = state.levels
    .map(
      (l) => `
      <label>
        <input type="checkbox" class="u-lvl-cb" value="${l.id}" ${selectedIds.includes(l.id) ? "checked" : ""} />
        ${escapeHtml(l.name)}
      </label>`
    )
    .join("");
}

document.getElementById("btn-new-user").addEventListener("click", async () => {
  document.getElementById("modal-user-title").textContent = "Nuevo Usuario";
  document.getElementById("u-pin").value = "";
  document.getElementById("u-pin").readOnly = false;
  document.getElementById("u-name").value = "";
  document.getElementById("u-card").value = "0";
  document.getElementById("u-pass").value = "";
  document.getElementById("u-tz").value = "1";
  document.getElementById("u-active").checked = true;
  document.querySelectorAll(".u-door-cb").forEach((cb) => (cb.checked = true));
  await renderUserLevelsPicker([]);
  openModal("modal-user");
});

async function editUser(pin) {
  const u = state.users.find((x) => x.pin === pin);
  if (!u) return;
  document.getElementById("modal-user-title").textContent = `Editar Usuario #${pin}`;
  document.getElementById("u-pin").value = u.pin;
  document.getElementById("u-pin").readOnly = true;
  document.getElementById("u-name").value = u.name || "";
  document.getElementById("u-card").value = u.card_no || 0;
  document.getElementById("u-pass").value = u.password || "";
  document.getElementById("u-active").checked = u.is_active !== false;
  const auth = u.authorizations?.[0];
  document.getElementById("u-tz").value = auth?.timezone_id || 1;
  const doors = auth?.doors || [];
  document.querySelectorAll(".u-door-cb").forEach((cb) => {
    cb.checked = doors.includes(Number(cb.value));
  });
  await renderUserLevelsPicker(u.level_ids || []);
  openModal("modal-user");
}

document.getElementById("user-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const doors = [...document.querySelectorAll(".u-door-cb:checked")].map((cb) => Number(cb.value));
  const selectedLevels = [...document.querySelectorAll(".u-lvl-cb:checked")].map((cb) => Number(cb.value));
  const payload = {
    pin: document.getElementById("u-pin").value.trim(),
    name: document.getElementById("u-name").value.trim(),
    card_no: Number(document.getElementById("u-card").value || 0),
    password: document.getElementById("u-pass").value.trim(),
    timezone_id: Number(document.getElementById("u-tz").value || 1),
    is_active: document.getElementById("u-active").checked,
    doors,
    push_to_panel: document.getElementById("u-push").checked,
  };
  if (selectedLevels.length > 0) {
    payload.level_ids = selectedLevels;
  }
  try {
    const res = await api("/api/users", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    closeModal("modal-user");
    showToast(res.warning || `Usuario ${res.pin} guardado correctamente`, Boolean(res.warning));
    loadUsers(document.getElementById("user-search").value);
  } catch (err) {
    showToast(err.message, true);
  }
});

async function deleteUser(pin) {
  if (!confirm(`¿Eliminar al usuario PIN ${pin} de la base local y del panel inBio460?`)) return;
  try {
    const res = await api(`/api/users/${encodeURIComponent(pin)}`, { method: "DELETE" });
    showToast(res.warning || `Usuario ${pin} eliminado`, Boolean(res.warning));
    loadUsers(document.getElementById("user-search").value);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function openFpModal(pin, label) {
  document.getElementById("modal-fp-title").textContent = `Huellas de ${label} (PIN ${pin})`;
  document.getElementById("fp-pin").value = pin;
  document.getElementById("fp-b64").value = "";
  openModal("modal-fp");
  await refreshFpList(pin);
}

async function refreshFpList(pin) {
  const data = await api(`/api/users/${encodeURIComponent(pin)}/fingerprints`);
  const list = document.getElementById("fp-list");
  if (!data.fingerprints.length) {
    list.innerHTML = `<p class="muted">Sin templates guardados en BD local para este usuario.</p>`;
    return;
  }
  list.innerHTML = data.fingerprints
    .map(
      (f) => `
      <div class="fp-item">
        <div>
          <strong>Dedo #${f.finger_id}</strong> · ${f.template_size} bytes
          <div class="muted">Actualizado: ${f.updated_at}</div>
        </div>
        <button class="btn btn-danger btn-sm" onclick="deleteFp('${escapeAttr(pin)}', ${f.finger_id})">Eliminar</button>
      </div>`
    )
    .join("");
}

document.getElementById("fp-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const pin = document.getElementById("fp-pin").value;
  try {
    const res = await api(`/api/users/${encodeURIComponent(pin)}/fingerprints`, {
      method: "POST",
      body: JSON.stringify({
        finger_id: Number(document.getElementById("fp-finger-id").value),
        valid: Number(document.getElementById("fp-valid").value),
        template_b64: document.getElementById("fp-b64").value.trim(),
        push_to_panel: true,
      }),
    });
    document.getElementById("fp-b64").value = "";
    showToast(res.warning || "Huella guardada", Boolean(res.warning));
    await refreshFpList(pin);
    loadUsers(document.getElementById("user-search").value);
  } catch (err) {
    showToast(err.message, true);
  }
});

async function deleteFp(pin, fingerId) {
  if (!confirm(`¿Eliminar huella dedo #${fingerId} del usuario ${pin}?`)) return;
  try {
    const res = await api(`/api/users/${encodeURIComponent(pin)}/fingerprints/${fingerId}`, { method: "DELETE" });
    showToast(res.warning || "Huella eliminada", Boolean(res.warning));
    await refreshFpList(pin);
    loadUsers(document.getElementById("user-search").value);
  } catch (err) {
    showToast(err.message, true);
  }
}

// --- ACCESS LEVELS ---
let levelsViewMode = "cards";
let assignStatusFilter = "all";

async function loadLevels() {
  try {
    const [lvlRes, tzRes] = await Promise.all([
      api("/api/access/levels"),
      api("/api/access/timezones"),
    ]);
    state.levels = lvlRes.levels || [];
    state.timezones = tzRes.timezones || [];

    // Populate timezone filter dropdown
    const tzFilter = document.getElementById("lvl-filter-tz");
    const prevTz = tzFilter.value;
    tzFilter.innerHTML =
      `<option value="">Todos los horarios</option>` +
      state.timezones
        .map((tz) => `<option value="${tz.timezone_id}">#${tz.timezone_id} · ${escapeHtml(tz.name)}</option>`)
        .join("");
    tzFilter.value = prevTz;

    renderLevels();
  } catch (err) {
    showToast(err.message, true);
  }
}

function renderDoorMatrixHtml(doorsList) {
  const set = new Set(doorsList || []);
  return `<div class="door-matrix">${[1, 2, 3, 4]
    .map((d) => `<span class="door-pill ${set.has(d) ? "on" : ""}" title="${escapeAttr(getDoorName(d))}">P${d}</span>`)
    .join("")}</div>`;
}

function renderLevels() {
  const wrap = document.getElementById("levels-list");
  const summaryEl = document.getElementById("levels-summary");
  const q = (document.getElementById("lvl-search")?.value || "").trim().toLowerCase();
  const tzId = document.getElementById("lvl-filter-tz")?.value || "";
  const doorId = document.getElementById("lvl-filter-door")?.value || "";

  const filtered = state.levels.filter((lvl) => {
    if (tzId && String(lvl.timezone_id) !== tzId) return false;
    if (doorId && !(lvl.doors || []).includes(Number(doorId))) return false;
    if (q) {
      const hay = [
        lvl.name,
        lvl.description,
        lvl.timezone_name,
        ...(lvl.users || []).map((u) => `${u.pin} ${u.name}`),
      ]
        .join(" ")
        .toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  summaryEl.textContent = `Mostrando ${filtered.length} de ${state.levels.length} niveles de acceso`;

  if (!filtered.length) {
    wrap.className = "";
    wrap.innerHTML = `<div class="card empty">No hay niveles que coincidan con el filtro.</div>`;
    return;
  }

  if (levelsViewMode === "table") {
    wrap.className = "card";
    wrap.innerHTML = `
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Nivel</th>
              <th>Horario</th>
              <th>Puertas (1–4)</th>
              <th>Usuarios</th>
              <th>Acciones</th>
            </tr>
          </thead>
          <tbody>
            ${filtered
              .map(
                (lvl) => `
              <tr>
                <td><strong>🔑 ${escapeHtml(lvl.name)}</strong><div class="muted">${escapeHtml(lvl.description || "")}</div></td>
                <td><span class="badge badge-info">🕒 #${lvl.timezone_id} · ${escapeHtml(lvl.timezone_name)}</span></td>
                <td>${renderDoorMatrixHtml(lvl.doors)}</td>
                <td><span class="badge badge-warning">👥 ${lvl.user_count}</span></td>
                <td>
                  <button class="btn btn-primary btn-sm" onclick="openAssignModal(${lvl.id})">👥 Usuarios</button>
                  <button class="btn btn-secondary btn-sm" onclick="editLevel(${lvl.id})">Editar</button>
                  <button class="btn btn-danger btn-sm" onclick="deleteLevel(${lvl.id})">🗑️</button>
                </td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>`;
    return;
  }

  wrap.className = "tz-grid";
  wrap.innerHTML = filtered
    .map((lvl) => {
      const preview = (lvl.users || [])
        .slice(0, 5)
        .map((u) => `<span class="badge badge-info">${escapeHtml(u.name || `PIN ${u.pin}`)}</span>`)
        .join(" ");
      const extra =
        lvl.user_count > 5 ? `<span class="muted">+${lvl.user_count - 5} más</span>` : "";

      return `
        <div class="card">
          <div class="card-header">
            <div>
              <h3>🔑 ${escapeHtml(lvl.name)}</h3>
              <div class="muted">${escapeHtml(lvl.description || "")}</div>
            </div>
            <span class="badge badge-warning">👥 ${lvl.user_count}</span>
          </div>
          <div style="margin-bottom:10px; display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap;">
            <span class="badge badge-info">🕒 #${lvl.timezone_id} · ${escapeHtml(lvl.timezone_name)}</span>
            ${renderDoorMatrixHtml(lvl.doors)}
          </div>
          <div class="level-users-preview">${preview || '<span class="muted">Sin usuarios asignados</span>'} ${extra}</div>
          <div class="door-actions" style="margin-top:14px;">
            <button class="btn btn-primary btn-sm" onclick="openAssignModal(${lvl.id})">👥 Asignar Usuarios</button>
            <button class="btn btn-secondary btn-sm" onclick="editLevel(${lvl.id})">Editar</button>
            <button class="btn btn-danger btn-sm" onclick="deleteLevel(${lvl.id})">Eliminar</button>
          </div>
        </div>
      `;
    })
    .join("");
}

document.getElementById("lvl-search").addEventListener("input", renderLevels);
document.getElementById("lvl-filter-tz").addEventListener("change", renderLevels);
document.getElementById("lvl-filter-door").addEventListener("change", renderLevels);
document.querySelectorAll("#lvl-view-toggle .seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#lvl-view-toggle .seg-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    levelsViewMode = btn.dataset.view;
    renderLevels();
  });
});

function populateLevelTzSelect(selectedId = 1) {
  const sel = document.getElementById("lvl-tz");
  const list = state.timezones.length
    ? state.timezones
    : [{ timezone_id: 1, name: "24/7 (Acceso Total)" }];
  sel.innerHTML = list
    .map(
      (tz) =>
        `<option value="${tz.timezone_id}" ${tz.timezone_id === selectedId ? "selected" : ""}>#${tz.timezone_id} · ${escapeHtml(tz.name)}</option>`
    )
    .join("");
}

document.getElementById("btn-new-level").addEventListener("click", () => {
  document.getElementById("modal-level-title").textContent = "Nuevo Nivel de Acceso";
  document.getElementById("lvl-id").value = "";
  document.getElementById("lvl-name").value = "";
  document.getElementById("lvl-desc").value = "";
  populateLevelTzSelect(1);
  document.querySelectorAll(".lvl-door-cb").forEach((cb) => (cb.checked = true));
  openModal("modal-level");
});

function editLevel(levelId) {
  const lvl = state.levels.find((l) => l.id === levelId);
  if (!lvl) return;
  document.getElementById("modal-level-title").textContent = `Editar Nivel: ${lvl.name}`;
  document.getElementById("lvl-id").value = lvl.id;
  document.getElementById("lvl-name").value = lvl.name;
  document.getElementById("lvl-desc").value = lvl.description || "";
  populateLevelTzSelect(lvl.timezone_id);
  document.querySelectorAll(".lvl-door-cb").forEach((cb) => {
    cb.checked = (lvl.doors || []).includes(Number(cb.value));
  });
  openModal("modal-level");
}

document.getElementById("level-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const doors = [...document.querySelectorAll(".lvl-door-cb:checked")].map((cb) => Number(cb.value));
  const rawId = document.getElementById("lvl-id").value;
  try {
    const res = await api("/api/access/levels", {
      method: "POST",
      body: JSON.stringify({
        id: rawId ? Number(rawId) : null,
        name: document.getElementById("lvl-name").value.trim(),
        description: document.getElementById("lvl-desc").value.trim(),
        timezone_id: Number(document.getElementById("lvl-tz").value),
        doors,
        push_to_panel: document.getElementById("lvl-push").checked,
      }),
    });
    closeModal("modal-level");
    showToast(res.warning || "Nivel de acceso guardado", Boolean(res.warning));
    loadLevels();
  } catch (err) {
    showToast(err.message, true);
  }
});

async function deleteLevel(levelId) {
  if (!confirm("¿Eliminar este Nivel de Acceso? Se recalcularán los permisos de los usuarios asignados.")) return;
  try {
    const res = await api(`/api/access/levels/${levelId}`, { method: "DELETE" });
    showToast(res.warning || "Nivel de acceso eliminado", Boolean(res.warning));
    loadLevels();
  } catch (err) {
    showToast(err.message, true);
  }
}

function applyAssignFilters() {
  const q = document.getElementById("assign-search").value.trim().toLowerCase();
  const items = document.querySelectorAll("#assign-users-list .assign-item");
  let total = 0;
  let active = 0;

  items.forEach((el) => {
    const cb = el.querySelector(".assign-pin-cb");
    const checked = cb.checked;
    el.classList.toggle("is-active", checked);
    total += 1;
    if (checked) active += 1;

    const matchText = !q || el.dataset.search.includes(q);
    const matchStatus =
      assignStatusFilter === "all" ||
      (assignStatusFilter === "active" && checked) ||
      (assignStatusFilter === "inactive" && !checked);

    el.classList.toggle("hidden", !(matchText && matchStatus));
  });

  document.getElementById("cnt-assign-all").textContent = String(total);
  document.getElementById("cnt-assign-active").textContent = String(active);
  document.getElementById("cnt-assign-inactive").textContent = String(total - active);
  document.getElementById("assign-counter").textContent =
    `Activos en este nivel: ${active} de ${total} usuarios`;
}

async function openAssignModal(levelId) {
  const lvl = state.levels.find((l) => l.id === levelId);
  if (!lvl) return;
  if (!state.users.length) {
    const uRes = await api("/api/users");
    state.users = uRes.users || [];
  }
  document.getElementById("modal-assign-title").textContent = `Asignar Usuarios · ${lvl.name}`;
  document.getElementById("assign-lvl-id").value = levelId;
  document.getElementById("assign-search").value = "";

  // Reset filter to "all"
  assignStatusFilter = "all";
  document.querySelectorAll("#assign-status-filter .seg-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.filter === "all");
  });

  const assignedSet = new Set(lvl.pins || []);
  const listEl = document.getElementById("assign-users-list");
  listEl.innerHTML = state.users
    .map((u) => {
      const isChecked = assignedSet.has(u.pin);
      return `
      <label class="assign-item ${isChecked ? "is-active" : ""}" data-search="${escapeAttr((u.pin + " " + (u.name || "") + " " + (u.department || "")).toLowerCase())}">
        <input type="checkbox" class="assign-pin-cb" value="${escapeAttr(u.pin)}" ${isChecked ? "checked" : ""} />
        <span><strong>${escapeHtml(u.pin)}</strong> · ${escapeHtml(u.name || "Sin nombre")}</span>
      </label>`;
    })
    .join("");

  listEl.querySelectorAll(".assign-pin-cb").forEach((cb) => {
    cb.addEventListener("change", applyAssignFilters);
  });

  applyAssignFilters();
  openModal("modal-level-assign");
}

document.getElementById("assign-search").addEventListener("input", applyAssignFilters);

document.querySelectorAll("#assign-status-filter .seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#assign-status-filter .seg-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    assignStatusFilter = btn.dataset.filter;
    applyAssignFilters();
  });
});

document.getElementById("btn-assign-all").addEventListener("click", () => {
  document.querySelectorAll("#assign-users-list .assign-item:not(.hidden) .assign-pin-cb").forEach((cb) => (cb.checked = true));
  applyAssignFilters();
});

document.getElementById("btn-assign-none").addEventListener("click", () => {
  document.querySelectorAll("#assign-users-list .assign-item:not(.hidden) .assign-pin-cb").forEach((cb) => (cb.checked = false));
  applyAssignFilters();
});

document.getElementById("btn-save-assign").addEventListener("click", async () => {
  const levelId = Number(document.getElementById("assign-lvl-id").value);
  const pins = [...document.querySelectorAll(".assign-pin-cb:checked")].map((cb) => cb.value);
  try {
    const res = await api(`/api/access/levels/${levelId}/assign`, {
      method: "POST",
      body: JSON.stringify({
        pins,
        push_to_panel: document.getElementById("assign-push").checked,
      }),
    });
    closeModal("modal-level-assign");
    showToast(res.warning || `Asignados ${res.assigned_count} usuarios al nivel`, Boolean(res.warning));
    loadLevels();
  } catch (err) {
    showToast(err.message, true);
  }
});

// --- TIMEZONES ---
function timeToMinutes(hhmm) {
  const [h, m] = String(hhmm || "00:00").split(":").map(Number);
  return (h || 0) * 60 + (m || 0);
}

async function loadTimezones() {
  const [tzRes, lvlRes] = await Promise.all([
    api("/api/access/timezones"),
    api("/api/access/levels"),
  ]);
  state.timezones = tzRes.timezones || [];
  state.levels = lvlRes.levels || [];
  renderTimezones();
}

function renderTimezones() {
  const wrap = document.getElementById("timezones-list");
  const q = (document.getElementById("tz-search")?.value || "").trim().toLowerCase();
  const filtered = state.timezones.filter((tz) => {
    if (!q) return true;
    return `${tz.timezone_id} ${tz.name}`.toLowerCase().includes(q);
  });

  if (!filtered.length) {
    wrap.innerHTML = `<div class="card empty">No hay horarios que coincidan. Pulsa "Sincronizar Panel" o crea uno nuevo.</div>`;
    return;
  }

  wrap.innerHTML = filtered
    .map((tz) => {
      const usedBy = state.levels.filter((l) => l.timezone_id === tz.timezone_id);
      const usedBadge = usedBy.length
        ? `<span class="badge badge-success">Usado en ${usedBy.length} nivel(es)</span>`
        : `<span class="badge badge-info">Sin niveles</span>`;

      const rows = DAYS.map((d) => {
        const activeSlots = (tz.days[d] || []).filter((s) => s.enabled);
        const bars = activeSlots
          .map((s) => {
            const startMin = timeToMinutes(s.start);
            const endMin = Math.max(startMin + 15, timeToMinutes(s.end));
            const left = (startMin / 1440) * 100;
            const width = Math.min(100 - left, ((endMin - startMin) / 1440) * 100);
            return `<div class="tz-bar" style="left:${left.toFixed(1)}%; width:${width.toFixed(1)}%;" title="${s.start} - ${s.end}"></div>`;
          })
          .join("");
        const txt = activeSlots.length
          ? activeSlots.map((s) => `${s.start}-${s.end}`).join(", ")
          : "Sin acceso";
        return `
          <div class="tz-row">
            <span class="tz-day-lbl">${DAY_LABELS[d]}</span>
            <div class="tz-track">${bars}</div>
            <span class="tz-hours-txt ${activeSlots.length ? "" : "off"}">${txt}</span>
          </div>`;
      }).join("");

      return `
        <div class="card">
          <div class="card-header">
            <div>
              <h3>🕒 #${tz.timezone_id} · ${escapeHtml(tz.name)}</h3>
              <div style="margin-top:4px;">${usedBadge}</div>
            </div>
            <button class="btn btn-secondary btn-sm" onclick="editTimezone(${tz.timezone_id})">✏️ Editar</button>
          </div>
          <div class="tz-timeline">
            <div class="tz-scale"><span>00h</span><span>06h</span><span>12h</span><span>18h</span><span>24h</span></div>
            ${rows}
          </div>
        </div>
      `;
    })
    .join("");
}

document.getElementById("tz-search").addEventListener("input", renderTimezones);

function applyTzPreset(preset) {
  if (preset === "247") {
    DAYS.forEach((d) => {
      document.getElementById(`tz-${d}-start`).value = "00:00";
      document.getElementById(`tz-${d}-end`).value = "23:59";
      document.getElementById(`tz-${d}-en`).checked = true;
    });
  } else if (preset === "lv_office") {
    DAYS.forEach((d) => {
      const work = ["Mon", "Tue", "Wed", "Thu", "Fri"].includes(d);
      document.getElementById(`tz-${d}-start`).value = "08:00";
      document.getElementById(`tz-${d}-end`).value = "18:00";
      document.getElementById(`tz-${d}-en`).checked = work;
    });
  } else if (preset === "ls_morning") {
    DAYS.forEach((d) => {
      const work = d !== "Sun";
      document.getElementById(`tz-${d}-start`).value = "08:00";
      document.getElementById(`tz-${d}-end`).value = "14:00";
      document.getElementById(`tz-${d}-en`).checked = work;
    });
  } else if (preset === "copy_mon") {
    const ms = document.getElementById("tz-Mon-start").value;
    const me = document.getElementById("tz-Mon-end").value;
    const men = document.getElementById("tz-Mon-en").checked;
    ["Tue", "Wed", "Thu", "Fri"].forEach((d) => {
      document.getElementById(`tz-${d}-start`).value = ms;
      document.getElementById(`tz-${d}-end`).value = me;
      document.getElementById(`tz-${d}-en`).checked = men;
    });
  } else if (preset === "off_weekend") {
    ["Sat", "Sun"].forEach((d) => {
      document.getElementById(`tz-${d}-en`).checked = false;
    });
  }
}

function renderTzEditor(daysObj) {
  const el = document.getElementById("tz-days-editor");
  el.innerHTML = DAYS.map((d) => {
    const s = daysObj?.[d]?.[0] || { start: "00:00", end: "23:59", enabled: true };
    return `
      <div class="tz-day-row">
        <strong>${DAY_LABELS[d]}</strong>
        <input type="time" id="tz-${d}-start" value="${s.start}" />
        <input type="time" id="tz-${d}-end" value="${s.end}" />
        <label class="checkbox-inline"><input type="checkbox" id="tz-${d}-en" ${s.enabled ? "checked" : ""} /> Activo</label>
      </div>
    `;
  }).join("");
}

document.getElementById("btn-new-tz").addEventListener("click", () => {
  document.getElementById("tz-id").value = Math.max(2, state.timezones.length + 1);
  document.getElementById("tz-name").value = "";
  renderTzEditor(null);
  openModal("modal-tz");
});

function editTimezone(tzId) {
  const tz = state.timezones.find((t) => t.timezone_id === tzId);
  if (!tz) return;
  document.getElementById("tz-id").value = tz.timezone_id;
  document.getElementById("tz-name").value = tz.name;
  renderTzEditor(tz.days);
  openModal("modal-tz");
}

document.getElementById("tz-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const days = {};
  DAYS.forEach((d) => {
    days[d] = [{
      start: document.getElementById(`tz-${d}-start`).value,
      end: document.getElementById(`tz-${d}-end`).value,
      enabled: document.getElementById(`tz-${d}-en`).checked,
    }];
  });
  try {
    const res = await api("/api/access/timezones", {
      method: "POST",
      body: JSON.stringify({
        timezone_id: Number(document.getElementById("tz-id").value),
        name: document.getElementById("tz-name").value.trim(),
        days,
        push_to_panel: true,
      }),
    });
    closeModal("modal-tz");
    showToast(res.warning || "Horario guardado", Boolean(res.warning));
    loadTimezones();
  } catch (err) {
    showToast(err.message, true);
  }
});

// --- EVENTS & CSV ---
async function loadEvents() {
  const params = new URLSearchParams();
  const q = document.getElementById("ev-q").value.trim();
  const door = document.getElementById("ev-door").value;
  const from = document.getElementById("ev-from").value;
  const to = document.getElementById("ev-to").value;
  if (q) params.set("q", q);
  if (door) params.set("door_id", door);
  if (from) params.set("date_from", from);
  if (to) params.set("date_to", to);
  params.set("limit", "200");

  const data = await api(`/api/events?${params.toString()}`);
  const tbody = document.getElementById("events-body");
  if (!data.events.length) {
    tbody.innerHTML = `<tr><td colspan="8" class="empty">Sin eventos para los filtros seleccionados.</td></tr>`;
    return;
  }
  tbody.innerHTML = data.events
    .map(
      (ev) => `
      <tr>
        <td>${escapeHtml(ev.event_time)}</td>
        <td>${escapeHtml(getDoorName(ev.door_id))}</td>
        <td>${escapeHtml(ev.pin || "—")}</td>
        <td>${escapeHtml(ev.user_name || "—")}</td>
        <td>${escapeHtml(ev.card_no || "—")}</td>
        <td><span class="badge badge-${ev.severity || "info"}">${escapeHtml(ev.event_label)}</span></td>
        <td>${escapeHtml(ev.verify_label || "—")}</td>
        <td>${escapeHtml(ev.direction_label || "—")}</td>
      </tr>`
    )
    .join("");
}

document.getElementById("btn-filter-events").addEventListener("click", loadEvents);
document.getElementById("btn-export-csv").addEventListener("click", () => {
  const params = new URLSearchParams({ token: state.token });
  const q = document.getElementById("ev-q").value.trim();
  const door = document.getElementById("ev-door").value;
  const from = document.getElementById("ev-from").value;
  const to = document.getElementById("ev-to").value;
  if (q) params.set("q", q);
  if (door) params.set("door_id", door);
  if (from) params.set("date_from", from);
  if (to) params.set("date_to", to);
  window.location.href = `/api/events/export.csv?${params.toString()}`;
});

// --- SYNC & BACKUPS ---
let uploadedBackupDoc = null;

async function loadSyncAndBackups() {
  await loadBackupsList();
}

function showSyncLog(obj) {
  document.getElementById("sync-log-box").classList.remove("hidden");
  document.getElementById("sync-log-pre").textContent = JSON.stringify(obj, null, 2);
}

document.getElementById("btn-check-diff").addEventListener("click", async () => {
  const box = document.getElementById("sync-diff-box");
  box.textContent = "Consultando tablas del inBio460...";
  try {
    const d = await api("/api/panel/sync/diff");
    const badge = d.in_sync
      ? `<span class="badge badge-success">✅ Sistema y Dispositivo sincronizados</span>`
      : `<span class="badge badge-warning">⚠️ Hay diferencias detectadas</span>`;
    box.innerHTML = `
      <div style="margin-bottom:8px;">${badge} <span class="muted">(${d.checked_at})</span></div>
      <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap:10px; font-size:0.86rem;">
        <div><strong>Sistema (SQLite):</strong> ${d.system_counts.users} usuarios, ${d.system_counts.timezones} horarios, ${d.system_counts.authorizations} permisos</div>
        <div><strong>Dispositivo (inBio460):</strong> ${d.panel_counts.users} usuarios, ${d.panel_counts.timezones} horarios, ${d.panel_counts.authorizations} permisos</div>
        <div><strong>Solo en Sistema:</strong> ${d.users_diff.only_in_system.length} usuarios · <strong>Solo en Panel:</strong> ${d.users_diff.only_in_panel.length} usuarios · <strong>Modificados:</strong> ${d.users_diff.modified.length}</div>
      </div>
    `;
  } catch (err) {
    box.innerHTML = `<span class="error-msg">${escapeHtml(err.message)}</span>`;
  }
});

document.getElementById("btn-pull-device").addEventListener("click", async () => {
  const mode = document.getElementById("pull-mode").value;
  if (mode === "replace" && !confirm("Modo Espejo reemplazará usuarios y niveles locales con lo que tiene el panel. ¿Continuar?")) return;
  showToast("Trayendo información del inBio460...");
  try {
    const res = await api("/api/panel/sync/pull", { method: "POST", body: JSON.stringify({ mode }) });
    showSyncLog(res);
    showToast(`Pull completado (${res.counts?.users ?? 0} usuarios, ${res.counts?.access_levels ?? 0} niveles)`);
  } catch (err) {
    showToast(err.message, true);
  }
});

document.getElementById("btn-push-device").addEventListener("click", async () => {
  if (!confirm("¿Enviar la configuración seleccionada del Sistema al panel inBio460?")) return;
  showToast("Enviando configuración al inBio460...");
  try {
    const res = await api("/api/panel/sync/push", {
      method: "POST",
      body: JSON.stringify({
        include_doors: document.getElementById("push-doors").checked,
        include_timezones: document.getElementById("push-tz").checked,
        include_holidays: document.getElementById("push-hol").checked,
        include_users: document.getElementById("push-users").checked,
        include_authorizations: document.getElementById("push-auth").checked,
        include_fingerprints: document.getElementById("push-fp").checked,
      }),
    });
    showSyncLog(res);
    const hasWarn = (res.warnings || []).length > 0;
    showToast(
      hasWarn ? `Push finalizado con ${res.warnings.length} advertencia(s)` : "Push al inBio460 completado sin errores",
      hasWarn
    );
  } catch (err) {
    showToast(err.message, true);
  }
});

async function loadBackupsList() {
  const tbody = document.getElementById("backups-body");
  try {
    const res = await api("/api/panel/backups");
    const list = res.backups || [];
    if (!list.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="empty">No hay respaldos guardados todavía.</td></tr>`;
      return;
    }
    tbody.innerHTML = list
      .map((b) => {
        const c = b.counts || {};
        const kb = (b.size_bytes / 1024).toFixed(1);
        return `
          <tr>
            <td>${escapeHtml(b.created_at)}</td>
            <td><strong>${escapeHtml(b.label)}</strong><div class="muted">${escapeHtml(b.filename)}</div></td>
            <td>${escapeHtml(b.serial_number || "—")}</td>
            <td><span class="muted">${c.users ?? 0} usr · ${c.access_levels ?? 0} niv · ${c.timezones ?? 0} hor · ${c.fingerprints ?? 0} hue</span></td>
            <td>${kb} KB</td>
            <td>
              <button class="btn btn-secondary btn-sm" onclick="downloadBackup('${escapeAttr(b.filename)}')">⬇️ Descargar</button>
              <button class="btn btn-primary btn-sm" onclick="restoreServerBackup('${escapeAttr(b.filename)}', false)">♻️ Restaurar BD</button>
              <button class="btn btn-success btn-sm" onclick="restoreServerBackup('${escapeAttr(b.filename)}', true)">♻️+⬆️ Al Panel</button>
              <button class="btn btn-danger btn-sm" onclick="deleteBackupFile('${escapeAttr(b.filename)}')">🗑️</button>
            </td>
          </tr>
        `;
      })
      .join("");
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="6" class="empty">${escapeHtml(err.message)}</td></tr>`;
  }
}

document.getElementById("btn-refresh-backups").addEventListener("click", loadBackupsList);

document.getElementById("btn-create-backup").addEventListener("click", async () => {
  showToast("Generando respaldo completo...");
  try {
    const res = await api("/api/panel/backups", {
      method: "POST",
      body: JSON.stringify({
        source: document.getElementById("bkp-source").value,
        label: document.getElementById("bkp-label").value.trim(),
      }),
    });
    document.getElementById("bkp-label").value = "";
    showSyncLog(res);
    showToast(`Respaldo creado: ${res.filename}`);
    loadBackupsList();
  } catch (err) {
    showToast(err.message, true);
  }
});

function downloadBackup(filename) {
  window.location.href = `/api/panel/backups/${encodeURIComponent(filename)}/download?token=${encodeURIComponent(state.token)}`;
}

async function restoreServerBackup(filename, pushToDevice) {
  const msg = pushToDevice
    ? `¿Restaurar '${filename}' en el Sistema Y enviar todos los datos al panel inBio460? (Se creará un auto-respaldo previo)`
    : `¿Restaurar '${filename}' en la base de datos local del Sistema? (No modificará el inBio460 hasta que hagas Push)`;
  if (!confirm(msg)) return;
  showToast("Restaurando respaldo...");
  try {
    const res = await api(`/api/panel/backups/${encodeURIComponent(filename)}/restore`, {
      method: "POST",
      body: JSON.stringify({ push_to_device: pushToDevice }),
    });
    showSyncLog(res);
    showToast("Respaldo restaurado correctamente");
    loadBackupsList();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function deleteBackupFile(filename) {
  if (!confirm(`¿Eliminar el respaldo '${filename}' del servidor?`)) return;
  try {
    await api(`/api/panel/backups/${encodeURIComponent(filename)}`, { method: "DELETE" });
    showToast("Respaldo eliminado");
    loadBackupsList();
  } catch (err) {
    showToast(err.message, true);
  }
}

document.getElementById("bkp-upload-file").addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  const prev = document.getElementById("bkp-upload-preview");
  const btn = document.getElementById("btn-upload-restore");
  uploadedBackupDoc = null;
  btn.disabled = true;
  if (!file) {
    prev.textContent = "";
    return;
  }
  try {
    const text = await file.text();
    const doc = JSON.parse(text);
    const val = await api("/api/panel/backups/upload-restore", {
      method: "POST",
      body: JSON.stringify({ backup_doc: doc, dry_run: true }),
    });
    uploadedBackupDoc = doc;
    btn.disabled = false;
    const c = val.counts || {};
    prev.innerHTML = `<span class="badge ${val.checksum_ok ? "badge-success" : "badge-warning"}">${val.checksum_ok ? "SHA-256 OK" : "Checksum modificado"}</span> Serie: <strong>${escapeHtml(val.serial_number)}</strong> · ${c.users ?? 0} usuarios, ${c.access_levels ?? 0} niveles, ${c.timezones ?? 0} horarios, ${c.fingerprints ?? 0} huellas`;
  } catch (err) {
    prev.innerHTML = `<span class="error-msg">Archivo inválido: ${escapeHtml(err.message)}</span>`;
  }
});

document.getElementById("btn-upload-restore").addEventListener("click", async () => {
  if (!uploadedBackupDoc) return;
  const push = document.getElementById("bkp-upload-push").checked;
  if (!confirm(push ? "¿Restaurar este archivo al Sistema Y enviarlo al inBio460?" : "¿Restaurar este archivo al Sistema local?")) return;
  showToast("Restaurando desde archivo...");
  try {
    const res = await api("/api/panel/backups/upload-restore", {
      method: "POST",
      body: JSON.stringify({ backup_doc: uploadedBackupDoc, push_to_device: push, dry_run: false }),
    });
    showSyncLog(res);
    showToast("Restauración completada");
    loadBackupsList();
  } catch (err) {
    showToast(err.message, true);
  }
});

// --- SETTINGS ---
async function loadSettings() {
  const doorsRes = await api("/api/doors");
  state.doors = doorsRes.doors || [];
  document.getElementById("btn-check-update")?.click();
  const grid = document.getElementById("door-settings-grid");
  grid.innerHTML = state.doors
    .map(
      (d) => `
      <div class="card">
        <h4>Puerta ${d.door_id}</h4>
        <label>Nombre</label>
        <input type="text" id="ds-name-${d.door_id}" value="${escapeAttr(d.name)}" />
        <div class="form-row">
          <div>
            <label>Tiempo de relé (s)</label>
            <input type="number" id="ds-drive-${d.door_id}" value="${d.lock_drive_time}" min="0" max="255" />
          </div>
          <div>
            <label>Timeout alarma (s)</label>
            <input type="number" id="ds-alarm-${d.door_id}" value="${d.door_alarm_timeout}" min="0" max="255" />
          </div>
        </div>
        <label>Sensor de puerta</label>
        <select id="ds-sensor-${d.door_id}">
          <option value="0" ${d.sensor_type === 0 ? "selected" : ""}>Sin sensor</option>
          <option value="1" ${d.sensor_type === 1 ? "selected" : ""}>Normal Abierto (NO)</option>
          <option value="2" ${d.sensor_type === 2 ? "selected" : ""}>Normal Cerrado (NC)</option>
        </select>
        <button class="btn btn-primary btn-sm" style="margin-top:12px;" onclick="saveDoorSettings(${d.door_id})">Guardar Puerta ${d.door_id}</button>
      </div>`
    )
    .join("");
}

async function saveDoorSettings(doorId) {
  const newName = document.getElementById(`ds-name-${doorId}`).value.trim() || `Puerta ${doorId}`;
  try {
    const res = await api(`/api/doors/${doorId}/settings`, {
      method: "PUT",
      body: JSON.stringify({
        name: newName,
        lock_drive_time: Number(document.getElementById(`ds-drive-${doorId}`).value),
        door_alarm_timeout: Number(document.getElementById(`ds-alarm-${doorId}`).value),
        sensor_type: Number(document.getElementById(`ds-sensor-${doorId}`).value),
      }),
    });
    const d = state.doors.find((x) => Number(x.door_id) === Number(doorId));
    if (d && res.door) Object.assign(d, res.door);
    syncDoorLabelsAcrossUI();
    showToast(res.warning || `Puerta ${doorId} ("${newName}") actualizada`, Boolean(res.warning));
  } catch (err) {
    showToast(err.message, true);
  }
}

document.getElementById("btn-sync-time").addEventListener("click", async () => {
  try {
    const res = await api("/api/panel/sync-time", { method: "POST" });
    showToast(`Fecha y hora sincronizadas: ${res.datetime}`);
  } catch (err) {
    showToast(err.message, true);
  }
});

document.getElementById("btn-reboot").addEventListener("click", async () => {
  if (!confirm("¿Seguro que deseas reiniciar el panel inBio460?")) return;
  try {
    await api("/api/panel/reboot", { method: "POST" });
    showToast("Panel inBio460 reiniciándose...");
  } catch (err) {
    showToast(err.message, true);
  }
});

document.getElementById("pw-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({
        current_password: document.getElementById("pw-current").value,
        new_password: document.getElementById("pw-new").value,
      }),
    });
    e.target.reset();
    showToast("Contraseña actualizada correctamente");
  } catch (err) {
    showToast(err.message, true);
  }
});

async function checkUpdatesSilent() {
  try {
    const info = await api("/api/panel/update/check");
    if (info.local_version) {
      document.getElementById("app-version-badge").textContent = `v${info.local_version}`;
    }
    const pill = document.getElementById("topbar-update-pill");
    if (info.update_available) {
      pill.textContent = `⬆️ Nueva versión v${info.remote_version} (${info.behind_count})`;
      pill.classList.remove("hidden");
    } else {
      pill.classList.add("hidden");
    }
  } catch {}
}

document.getElementById("btn-check-update").addEventListener("click", async () => {
  const box = document.getElementById("upd-status-box");
  const applyBtn = document.getElementById("btn-apply-update");
  box.textContent = "Consultando versiones en GitHub...";
  applyBtn.disabled = true;
  try {
    const info = await api("/api/panel/update/check");
    if (info.local_version) {
      document.getElementById("app-version-badge").textContent = `v${info.local_version}`;
    }
    if (!info.git_enabled) {
      box.innerHTML = `Versión local: <strong>v${escapeHtml(info.local_version || "—")}</strong><br>${escapeHtml(info.message)}`;
      return;
    }
    const timerBadge = info.auto_update_timer_active
      ? `<span class="badge badge-success">Autoactualizador CT activo (15 min)</span>`
      : `<span class="badge badge-info">Modo manual / dev</span>`;
    if (!info.remote_ok) {
      box.innerHTML = `Versión local: <strong>v${escapeHtml(info.local_version)}</strong> (<code>${escapeHtml(info.local_rev)}</code>) ${timerBadge}<br><span class="error-msg">No se pudo consultar GitHub: ${escapeHtml(info.remote_error || "")}</span>`;
      return;
    }
    if (info.update_available) {
      const commitsHtml = (info.pending_commits || []).length
        ? `<ul class="commit-list">${info.pending_commits.map((c) => `<li><code>${escapeHtml(c)}</code></li>`).join("")}</ul>`
        : "";
      box.innerHTML = `
        <div style="display:flex; gap:6px; flex-wrap:wrap; margin-bottom:6px;">
          <span class="badge badge-warning">⬆️ Actualización disponible (${info.behind_count})</span>
          ${timerBadge}
        </div>
        Instalada: <strong>v${escapeHtml(info.local_version)}</strong> (<code>${escapeHtml(info.local_rev)}</code>) → GitHub: <strong>v${escapeHtml(info.remote_version)}</strong> (<code>${escapeHtml(info.remote_rev)}</code>)
        ${commitsHtml}
      `;
      applyBtn.disabled = !info.can_apply_from_web;
    } else {
      box.innerHTML = `
        <div style="display:flex; gap:6px; flex-wrap:wrap; margin-bottom:6px;">
          <span class="badge badge-success">✅ Al día · v${escapeHtml(info.local_version)}</span>
          ${timerBadge}
        </div>
        Commit <code>${escapeHtml(info.local_rev)}</code> (${escapeHtml(info.branch)}): ${escapeHtml(info.local_message)}
      `;
      applyBtn.disabled = true;
    }
  } catch (err) {
    box.innerHTML = `<span class="error-msg">${escapeHtml(err.message)}</span>`;
  }
});

document.getElementById("btn-apply-update").addEventListener("click", async () => {
  if (!confirm("¿Descargar la última versión de GitHub y reiniciar el servicio zkpanel? (Se crea un respaldo automático de la BD)")) return;
  try {
    const res = await api("/api/panel/update/apply", { method: "POST" });
    showToast(res.message);
    setTimeout(() => window.location.reload(), 6000);
  } catch (err) {
    showToast(err.message, true);
  }
});

// --- UTILS ---
function openModal(id) { document.getElementById(id).classList.remove("hidden"); }
function closeModal(id) { document.getElementById(id).classList.add("hidden"); }
function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function escapeAttr(s) { return escapeHtml(s); }

initTheme();
checkAuth();
