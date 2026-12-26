"use strict";

// Local to one explorer. Each new request invalidates only its own slot.
class DashboardRequests {
  slots = new Map();

  begin(slot) {
    const ticket = {};
    this.slots.set(slot, ticket);
    return () => this.slots.get(slot) === ticket;
  }

  closeDetail() {
    this.slots.delete("detail");
  }

  changePage() {
    for (const slot of ["link", "comparison", "comparison-version", "primary-version"])
      this.slots.delete(slot);
    return this.begin("page");
  }

  reset() {
    this.slots.clear();
  }
}

function dashboardContext(stored, views, initialView) {
  if (stored && views.includes(stored.view) && stored.views && stored.filters && Array.isArray(stored.expanded))
    return { ...stored, view: initialView };
  return { view: initialView, views: {}, filters: {}, expanded: [] };
}

function applyDocumentFile(state, file, saved, files) {
  if (!file || (file === saved?.file && saved.overridden)) return false;
  const changed = file !== saved?.file;
  if (changed) {
    for (const view of Object.values(state.views))
      Object.assign(view, { offset: 0, focus: "", parent: "" });
  }
  if (files.some(item => (typeof item === "string" ? item : item.id) === file))
    state.filters = state.filters.file && state.filters.file !== file ? { file } : { ...state.filters, file };
  else if (changed) delete state.filters.file;
  return true;
}

function selectPlanFile(state, file, plan, lastPlans) {
  // A specific Plan link starts a new search even within the same file.
  if (plan || state.filters.file !== file || (state.views.tasks && state.views.tasks.file !== file)) {
    state.filters = { file };
    delete state.views.tasks;
  }
  const tasks = state.views.tasks ||= { file, offset: 0, search: "", focus: "", parent: "", task: lastPlans.get(file) || "" };
  if (plan) tasks.task = plan;
}

function collectStatus(status, files, fileNumber) {
  const lastPlans = new Map();
  const names = new Map(files.map(({ id }) => [id.toLowerCase(), id]));
  const match = value => {
    if (typeof value !== "string") return "";
    const name = value.split(/[\\/]/).pop().toLowerCase();
    return names.get(name) || names.get(name + ".3dm") || "";
  };
  const rows = [];
  // Separate file records from shared metadata, including filename -> Plan maps.
  const collect = (entry, key, depth = 0) => {
    const path = entry?.rhino_file || entry?.file_name || entry?.file || entry?.model;
    const file = match(path) || match(key);
    if (file || typeof path === "string" && /\.3dm$/i.test(path)) {
      const record = typeof entry === "string" && /^plan_\w+$/i.test(entry)
        ? { plan_id: entry } : entry && typeof entry === "object" ? entry : { value: entry };
      const id = record.current_plan_id || record.active_plan_id || record.plan_id || record.last_plan_id;
      const last = record.last_plan_id || id;
      if (file && typeof last === "string" && last && (!lastPlans.has(file) || record.last_plan_id))
        lastPlans.set(file, last);
      rows.push({ file, name: file || path.split(/[\\/]/).pop(), key, record, id });
      return undefined;
    }
    if (!entry || typeof entry !== "object" || depth >= 12) return entry;
    const items = Object.entries(entry).map(([k, v]) => [k, collect(v, k, depth + 1)])
      .filter(([, value]) => value !== undefined);
    if (!items.length && Object.keys(entry).length) return undefined;
    return Array.isArray(entry) ? items.map(([, value]) => value) : Object.fromEntries(items);
  };
  const common = collect(status, "");
  const fileCounts = new Map();
  for (const { name } of rows) fileCounts.set(name, (fileCounts.get(name) || 0) + 1);
  rows.sort((a, b) => fileNumber(a.name) - fileNumber(b.name));
  return { rows, common, fileCounts, lastPlans };
}
