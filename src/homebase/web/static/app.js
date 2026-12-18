// Home Base dashboard. Fetches /api/dashboard and renders it; every change is a JSON POST,
// followed by a fresh fetch so the page always shows what the database holds.

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let state = null;
let viewDay = null; // null = today

const fmtMs = (ms) => {
  const h = Math.floor(ms / 3.6e6), m = Math.floor((ms % 3.6e6) / 6e4);
  return h ? `${h}h ${m}m` : `${m}m`;
};
const fmtDur = (s) => fmtMs(s * 1000);
const fmtPace = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} /mi`;
const shortDay = (iso) => new Date(iso + "T12:00").toLocaleDateString(undefined, { weekday: "short", month: "numeric", day: "numeric" });
const ago = (iso) => {
  const mins = Math.round((Date.now() - new Date(iso)) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  if (mins < 1440) return `${Math.round(mins / 60)}h ago`;
  return `${Math.round(mins / 1440)}d ago`;
};
const addDays = (iso, n) => {
  const d = new Date(iso + "T12:00");
  d.setDate(d.getDate() + n);
  return d.toISOString().slice(0, 10);
};

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `${res.status} ${res.statusText}`);
  return data;
}

function banner(msg) {
  $("banner").hidden = !msg;
  $("banner").textContent = msg || "";
}

async function load() {
  try {
    state = await api(`/api/dashboard${viewDay ? `?day=${viewDay}` : ""}`);
    render();
  } catch (e) {
    banner(`Could not load: ${e.message}`);
  }
}

async function save(key, body) {
  try {
    const res = await api(`/api/habits/${encodeURIComponent(key)}`, { day: state.day.day, ...body });
    banner(res.note && !res.note.ok ? `Saved, but the Obsidian note was not updated: ${res.note.error}` : "");
  } catch (e) {
    banner(`Not saved: ${e.message}`);
  }
  await load();
}

// ---- rendering ----

function render() {
  const { day, today } = state;
  const isToday = day.day === today;
  $("day-label").textContent = isToday ? `Today · ${shortDay(day.day)}` : day.label;
  $("go-today").hidden = isToday;
  document.querySelector('[data-nav="1"]').disabled = isToday;
  renderSyncStatus();
  renderToday();
  renderGrid();
  renderSleep();
  renderActivities();
  renderGoals();
  renderBriefing();
  renderSchedule();
}

function renderBriefing() {
  const b = state.briefing;
  $("briefing").hidden = !b;
  if (!b) return;
  $("briefing-text").textContent = b.text;  // textContent: model output is never parsed as HTML
  $("briefing-model").textContent = `AI-generated · ${b.model}`;
}

function renderSyncStatus() {
  const runs = Object.entries(state.syncs).filter(([, r]) => r);
  const failed = runs.filter(([, r]) => !r.ok);
  if (failed.length) {
    $("sync-status").textContent = `⚠ ${failed.map(([s]) => s).join(", ")} failed`;
    $("sync-status").title = failed.map(([s, r]) => `${s}: ${r.error}`).join("\n");
  } else if (runs.length) {
    const latest = runs.map(([, r]) => r.started_at).sort().pop();
    $("sync-status").textContent = `Synced ${ago(latest)}`;
    $("sync-status").title = "";
  }
}

function renderToday() {
  const { workout, habits, todos } = state.day;
  $("workout-name").textContent = workout.kind === "rest" ? "Rest day" : workout.name;

  const items = todos.map((t) => `<li class="habit"><span class="label">${esc(t)}</span></li>`);
  for (const h of habits) {
    if (h.type === "check") {
      const label = h.is_workout ? `${esc(workout.name)}${workout.detail ? ` <small>${esc(workout.detail)}</small>` : ""}` : esc(h.label);
      const opt = h.optional && !h.is_workout ? "<small>optional</small>" : "";
      items.push(`<li class="habit"><input type="checkbox" class="check" data-key="${esc(h.key)}" ${h.value ? "checked" : ""}
        aria-label="${esc(h.label)}"><span class="label">${label}${opt}</span></li>`);
    } else if (h.type === "count") {
      const n = h.value || 0;
      items.push(`<li class="habit"><span class="label">${esc(h.label)}</span><span class="counter">
        <button data-key="${esc(h.key)}" data-delta="-1" ${n ? "" : "disabled"} aria-label="Remove one">−</button>
        <span class="n">${n}</span>
        <button data-key="${esc(h.key)}" data-delta="1" aria-label="Add one">+</button></span></li>`);
    } else if (h.type === "text") {
      items.push(`<li class="habit text"><span class="label">${esc(h.label)}</span>
        <textarea data-key="${esc(h.key)}" placeholder="Saved when you click away">${esc(h.text)}</textarea></li>`);
    } else if (h.type === "auto") {
      const v = h.value == null ? "no data" : h.value ? "✓ yes" : "✗ no";
      items.push(`<li class="habit auto"><span class="label">${esc(h.label)} <small>auto</small></span><span>${v}</span></li>`);
    }
  }
  $("habits").innerHTML = items.join("");

  const ex = workout.exercises || [];
  $("exercises-wrap").hidden = !ex.length;
  $("exercises").innerHTML = ex.map((e) => {
    const [name, ...rest] = e.split(" · ");
    return `<li>${esc(name)}${rest.length ? ` <span class="meta">· ${esc(rest.join(" · "))}</span>` : ""}</li>`;
  }).join("");
}

function renderGrid() {
  $("grid").innerHTML = state.grid.map((row) => {
    const cells = row.cells.map((c) =>
      `<i class="c ${c.state}${c.day === state.today ? " today" : ""}" title="${shortDay(c.day)}: ${c.state === "none" ? "no data" : c.state}"></i>`).join("");
    return `<div class="grow"><span class="name">${esc(row.label)}</span><div class="cells">${cells}</div>
      <span class="streak">${row.streak > 1 ? `🔥${row.streak}` : ""}</span></div>`;
  }).join("");
}

function renderSleep() {
  const { sleep, error } = state.whoop;
  const viewing = state.day.day;
  $("sleep-day").textContent = sleep ? (sleep.day === viewing ? "Last night" : `From ${shortDay(sleep.day)}`) : "";
  if (!sleep) {
    const msg = viewing !== state.today ? "No WHOOP data for this night."
      : error ? `WHOOP sync failed: ${esc(error)}` : "No WHOOP data yet.";
    $("sleep").innerHTML = `<p class="empty">${msg}</p>`;
    return;
  }
  const stat = (v, k, cls) => `<div class="stat ${cls}"><div class="v">${v}</div><div class="k">${k}</div></div>`;
  // WHOOP's own recovery colors and ranges (brand guidelines): never recolor their scores
  const recoveryZone = (v) => (v == null ? "" : v >= 67 ? "high" : v >= 34 ? "medium" : "low");
  const recovery = sleep.recovery == null ? "…"
    : `<span class="zone ${recoveryZone(sleep.recovery)}"></span>${sleep.recovery}%`;
  const row = (k, v) => `<div><span>${k}</span><span>${v}</span></div>`;
  $("sleep").innerHTML = `
    <div class="stats">
      ${stat(recovery, "Recovery", "")}
      ${stat(`${Math.round(sleep.performance)}%`, "Sleep", "whoop-sleep")}
      ${stat(sleep.hrv == null ? "…" : sleep.hrv, "HRV ms", "")}
    </div>
    <div class="rows">
      ${row("Asleep", fmtMs(sleep.asleep_ms))}${row("Resting HR", sleep.rhr == null ? "…" : `${sleep.rhr} bpm`)}
      ${row("REM", fmtMs(sleep.rem_ms))}${row("Deep", fmtMs(sleep.deep_ms))}
      ${row("Light", fmtMs(sleep.light_ms))}${row("Disturbances", sleep.disturbances)}
    </div>
    ${error ? `<p class="muted">Last sync failed: ${esc(error)}</p>` : ""}`;
}

// Strava's guidelines require this exact link text for links back to their data
const stravaLink = (id) => (/^\d+$/.test(id)
  ? ` · <a class="strava-link" href="https://www.strava.com/activities/${id}" target="_blank" rel="noopener">View on Strava</a>`
  : "");

function renderActivities() {
  const acts = state.activities;
  $("activities").innerHTML = acts.length ? acts.map((a) => `
    <li><span>${a.emoji}</span>
      <span>${esc(a.name)}<div class="sub">${shortDay(a.day)}${stravaLink(a.id)}</div></span>
      <span class="right">${fmtDur(a.moving_s)}${a.miles ? `<br>${a.miles.toFixed(2)} mi` : ""}${a.pace_s_per_mi ? `<br>${fmtPace(a.pace_s_per_mi)}` : ""}</span>
    </li>`).join("") : `<li class="empty">No activities in the last 7 days.</li>`;
}

function renderSchedule() {
  const events = state.calendar;
  $("schedule-card").hidden = events === null;  // null: Google Calendar isn't connected
  if (events === null) return;
  $("schedule").innerHTML = events.length ? events.map((e) => `
    <li><span class="time">${esc(e.time)}</span>
      <span>${esc(e.title)}${e.location ? `<div class="sub">${esc(e.location)}</div>` : ""}</span>
    </li>`).join("") : `<li class="empty">Nothing on the calendar.</li>`;
}

function renderGoals() {
  $("goals-card").hidden = !state.goals.length;
  $("goals").innerHTML = state.goals.map((g) => `<li class="${g.done ? "done" : ""}">${esc(g.text)}</li>`).join("");
}

// ---- events ----

$("habits").addEventListener("change", (e) => {
  if (e.target.matches("input.check")) save(e.target.dataset.key, { value: e.target.checked ? 1 : 0 });
});
$("habits").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-delta]");
  if (btn) { btn.disabled = true; save(btn.dataset.key, { delta: Number(btn.dataset.delta) }); }
});
$("habits").addEventListener("focusout", (e) => {
  if (!e.target.matches("textarea")) return;
  const h = state.day.habits.find((x) => x.key === e.target.dataset.key);
  if ((h.text || "") !== e.target.value) save(h.key, { text: e.target.value });
});
document.querySelectorAll("[data-nav]").forEach((b) => b.addEventListener("click", () => {
  const next = addDays(state.day.day, Number(b.dataset.nav));
  viewDay = next >= state.today ? null : next;
  load();
}));
$("go-today").addEventListener("click", () => { viewDay = null; load(); });
$("sync-btn").addEventListener("click", async () => {
  const btn = $("sync-btn");
  btn.disabled = true;
  btn.textContent = "Syncing…";
  try {
    const res = await api("/api/sync", {});
    const failed = res.results.filter((r) => r.error);
    banner(failed.length ? failed.map((r) => `${r.source}: ${r.error}`).join(" · ") : "");
  } catch (e) {
    banner(`Sync failed: ${e.message}`);
  }
  btn.disabled = false;
  btn.textContent = "Sync";
  load();
});

// Refresh when the tab comes back into view (e.g. after checking things off in Obsidian)
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });

load();
