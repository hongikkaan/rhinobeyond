"use strict";
function planSequences(ids, records) {
  const siblings = new Set(ids);
  const children = new Map(ids.map((id) => [id, []]));
  const roots = [];
  for (const id of ids) {
    const previous = records.get(id).previous?.id;
    if (previous !== id && siblings.has(previous)) children.get(previous).push(id);
    else roots.push(id);
  }
  const seen = new Set();
  const sequences = [];
  for (const root of roots) {
    const levels = [];
    for (let level = [root]; level.length; level = level.flatMap((id) => children.get(id))) {
      levels.push(level);
      for (const id of level) seen.add(id);
    }
    sequences.push(levels);
  }
  // Following cyclic references has no starting point. Keep each item and show its saved reference.
  for (const id of ids)
    if (!seen.has(id)) sequences.push([[id]]);
  return sequences;
}

window.DomainExplorer = class {
  constructor({ api, node, notify }) {
    Object.assign(this, { api, node, notify });
    this.schema = null;
    this.schemaVersion = 0;
    this.optionNotes = [];
    this.version = 0;
    this.request = 0;
    this.detailRequest = 0;
    this.linkRequest = 0;
    this.tabs = [...document.querySelectorAll("[data-view]")];
    this.reset();
    for (const tab of this.tabs) {
      tab.addEventListener("click", () => this.select(tab.dataset.view));
    }
    this.$("domain-search-form").addEventListener("submit", (e) => {
      e.preventDefault();
      this.current.search = this.$("domain-search").value;
      this.current.offset = 0;
      this.save();
      this.load();
    });
    for (const [id, n] of [
      ["domain-previous", -20],
      ["domain-next", 20],
    ])
      this.$(id).addEventListener("click", () => {
        this.current.offset = Math.max(0, this.current.offset + n);
        this.save();
        this.load();
      });
    this.$("domain-show-all").addEventListener("click", () => {
      Object.assign(this.current, { focus: "", parent: "", offset: 0 });
      this.save();
      this.chrome();
      this.load();
    });
    this.$("clear-context").addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      this.state.filters = {};
      delete this.state.views.tasks;
      const queryFile = this.queryFile();
      if (queryFile) {
        this.writeFileDefault(this.schema?.path, {
          file: queryFile,
          overridden: true,
        });
      }
      Object.assign(this.current, { offset: 0, focus: "", parent: "" });
      this.save();
      this.chrome();
      this.load();
    });
    this.$("task-filters")
      .querySelector("summary")
      .addEventListener("click", () => {
        this.state.filterPanelOpen = !this.$("task-filters").open;
        this.save();
      });
    this.wideFilters = window.matchMedia("(min-width: 901px)");
    this.wideFilters.addEventListener("change", () => this.updateFilterPanel());
    this.$("task-select").addEventListener("change", () => {
      Object.assign(this.current, {
        task: this.$("task-select").value,
        focus: "",
        parent: "",
        offset: 0,
      });
      this.save();
      this.chrome();
      this.load();
    });
  }
  $(id) {
    return document.getElementById(id);
  }
  reset() {
    this.state = {
      view: "status",
      views: {},
      filters: {},
      expanded: [],
      comparisons: {},
    };
  }
  get view() {
    return this.state.view;
  }
  get current() {
    return (this.state.views[this.view] ||= {
      offset: 0,
      search: "",
      focus: "",
      parent: "",
    });
  }
  plain(value) {
    if (value === null || value === undefined || value === "") return "미기록";
    if (typeof value === "object" && Object.hasOwn(value, "value"))
      return String(value.value) + (value.truncated ? "… [일부 표시]" : "");
    return typeof value === "object"
      ? JSON.stringify(value, null, 2)
      : String(value);
  }
  storedValue(original, format = "value", fieldKey = "") {
    const box = this.node("div", undefined, "stored-value");
    let value = original;
    const wrapped =
      value &&
      typeof value === "object" &&
      Object.hasOwn(value, "value") &&
      ["text", "integer", "number"].includes(value.kind);
    if (wrapped) value = value.value;
    if (format === "json" && typeof value === "string") {
      try {
        value = JSON.parse(value);
      } catch {
        /* Keep malformed stored text visible. */
      }
    }
    const pending = [[box, value]];
    while (pending.length) {
      const [parent, entry] = pending.pop();
      if (entry === null || entry === undefined || entry === "") {
        parent.append(this.node("span", "미기록", "missing-value"));
      } else if (Array.isArray(entry)) {
        if (!entry.length)
          parent.append(this.node("span", "없음", "missing-value"));
        else {
          const list = this.node("ul");
          parent.append(list);
          for (const item of entry) {
            const li = this.node("li");
            list.append(li);
            pending.push([li, item]);
          }
        }
      } else if (typeof entry === "object") {
        const fields = Object.entries(entry),
          list = this.node("dl");
        if (!fields.length)
          parent.append(this.node("span", "없음", "missing-value"));
        else {
          parent.append(list);
          for (const [key, item] of fields) {
            const detail = this.node("dd");
            list.append(this.node("dt", key), detail);
            pending.push([detail, item]);
          }
        }
      } else {
        const text = String(entry),
          trimmed = text.trim(),
          artifactPath = trimmed.replace(/^(?:file|파일)\s*:\s*/i, "").trim().replace(/^"(.+)"$/, "$1"),
          pre = this.node("pre");
        const isLocalArtifactPath =
          artifactPath.length > 0 &&
          !/^https?:\/\//i.test(artifactPath) &&
          !/[\r\n]/.test(artifactPath) &&
          (/^[A-Za-z]:[\\/]/.test(artifactPath) ||
            /^\.almond[\\/]/.test(artifactPath) ||
            /^produced[\\/]/.test(artifactPath) ||
            /^\.\.?[\\/]/.test(artifactPath) ||
            /^(?:file|파일)\s*:/i.test(trimmed) ||
            (/_refs(?:_json)?$/.test(fieldKey) && /^[^:<>|?*]+\.[^\s.\\/]+$/u.test(artifactPath)) ||
            /\.(pdf|png|jpe?g|webp|svg|md|txt|csv|json|3dm|dwg|dxf)$/i.test(artifactPath));
        if (isLocalArtifactPath) {
          parent.append(this.artifactButton(artifactPath, trimmed));
        } else {
          let end = 0;
          const links = /^https?:\/\/\S+$/.test(text)
            ? [{ 0: text, index: 0 }]
            : text.matchAll(/https?:\/\/[^\s<>"]+/g);
          for (const match of links) {
            pre.append(document.createTextNode(text.slice(end, match.index)));
            try {
              new URL(match[0]);
              const link = this.node("a", match[0]);
              link.href = match[0];
              link.target = "_blank";
              link.rel = "noopener noreferrer";
              pre.append(link);
            } catch {
              pre.append(document.createTextNode(match[0]));
            }
            end = match.index + match[0].length;
          }
          pre.append(document.createTextNode(text.slice(end)));
          parent.append(pre);
        }
      }
    }
    if (wrapped && original.truncated)
      box.append(
        this.node(
          "p",
          "일부 표시 · 저장값이 표시 한도를 초과했습니다.",
          "hint",
        ),
      );
    return box;
  }
  field(name, value, { className = "record-field", emptyLabel = "", format = "value", key } = {}) {
    const field = this.node("section", undefined, className);
    const contents = value === "" && emptyLabel
      ? this.node("div", emptyLabel, "stored-value missing-value")
      : this.storedValue(value, format, key);
    field.append(
      this.node("h3", name),
      contents,
    );
    return field;
  }
  label(group, key, fallback = key) {
    const labels = this.schema?.display?.labels?.[group];
    return labels && Object.hasOwn(labels, key) ? labels[key] : fallback;
  }
  copy(key) {
    return this.label("copy", key);
  }
  layout(view, slot) {
    return this.schema?.display?.views?.[view]?.[slot] || [];
  }
  value(record, spec) {
    if (Object.hasOwn(record, spec.key)) { return record[spec.key]; }
    if (spec.alias && Object.hasOwn(record, spec.alias)) { return record[spec.alias]; }
  }
  fieldFormat(spec, key) {
    return spec?.alias && spec.alias === key ? spec.alias_format ?? spec.format : spec?.format;
  }
  slotText(record, spec) {
    let value = this.value(record, spec);
    if (spec.format === "joined") { value = value?.join(" · "); }
    if (spec.format === "name") { value = value?.name; }
    if (value === "" || value == null) { value = spec.empty; }
    if (value == null) { return; }
    const label = spec.labels ? this.label(spec.labels, spec.label) : spec.label;
    return label ? label + (spec.separator || " · ") + this.plain(value) : this.plain(value);
  }
  appendSlot(host, view, slot, record) {
    for (const spec of this.layout(view, slot)) {
      if (spec.format === "status") {
        host.append(this.status(this.value(record, spec)));
        continue;
      }
      const text = this.slotText(record, spec);
      if (text != null) { host.append(this.node("span", text, spec.style)); }
    }
  }
  appendFields(host, fields, options = {}, specs = []) {
    const definitions = new Map();
    for (const spec of specs) {
      definitions.set(spec.key, spec);
      if (spec.alias) { definitions.set(spec.alias, spec); }
    }
    for (const [key, value] of Object.entries(fields)) {
      const spec = definitions.get(key);
      if (spec && key !== spec.key && Object.hasOwn(fields, spec.key)) { continue; }
      host.append(this.field(spec?.label ?? key, value, { ...options, key, format: this.fieldFormat(spec, key) }));
    }
  }
  queryFile() {
    return new URLSearchParams(location.search).get("file") || "";
  }
  fileDefaultKey(path) {
    return "dashboard-file-default:" + path;
  }
  readFileDefault(path) {
    if (!path) return null;
    try {
      return JSON.parse(sessionStorage.getItem(this.fileDefaultKey(path)) || "null");
    } catch {
      return null;
    }
  }
  writeFileDefault(path, data) {
    if (!path) return;
    try {
      sessionStorage.setItem(this.fileDefaultKey(path), JSON.stringify(data));
    } catch {}
  }
  save() {
    if (this.schema?.path) {
      try {
        sessionStorage.setItem(
          "dashboard-context:" + this.schema.path,
          JSON.stringify(this.state),
        );
      } catch {}
    }
  }
  artifactButton(path, label = path.split(/[\\/]/).pop() || path) {
    const database = this.schema.path;
    const button = this.button(label, async (event) => {
      event.preventDefault();
      try {
        const action = event.ctrlKey ? "open" : "copy";
        const result = await this.api("/api/open-artifact", { path, database, action });
        if (result.copy) await this.copyText(result.copy);
        else this.notify("열기 요청 · " + result.opened);
      } catch (error) {
        this.notify(error.message, true);
      }
    }, "record-link artifact-link");
    button.title = path + "\n클릭 · 절대경로 복사 / Ctrl+클릭 · 열기";
    return button;
  }
  async setSchema(schema) {
    this.version++;
    const schemaVersion = ++this.schemaVersion;
    this.optionNotes = [];
    this.$("task-outline").replaceChildren();
    const sameDatabase = this.schema?.path === schema.path;
    const scroll = sameDatabase ? window.scrollY : 0;
    const initialView = sameDatabase ? this.view : "status";
    this.schema = schema;
    this.lastPlans = new Map();
    this.$("status-content").replaceChildren();
    this.$("domain-results").replaceChildren();
    this.filters = {};
    this.$("domain-filters").replaceChildren();
    this.$("detail").close();
    this.reset();
    try {
      const stored = JSON.parse(
        sessionStorage.getItem("dashboard-context:" + schema.path) || "null",
      );
      if (
        stored &&
        this.tabs.some((tab) => tab.dataset.view === stored.view) &&
        stored.views &&
        stored.filters &&
        Array.isArray(stored.expanded)
      )
        this.state = stored;
    } catch {}
    this.state.view = schema.domain_views?.[initialView] ? initialView : "status";
    this.$("status-source").textContent = "현황을 읽고 있습니다…";
    this.chrome();
    if (!schema.name) return;
    try {
      const options = await this.api(
        "/api/domain-options?" + new URLSearchParams({ database: schema.path }),
      );
      if (schemaVersion !== this.schemaVersion) return;
      this.optionNotes = options.notes || [];
      const queryFile = this.queryFile();
      if (queryFile) {
        const storedDefault = this.readFileDefault(schema.path);
        const lastAppliedDefaultFile = storedDefault?.file || "";
        const overridden = Boolean(storedDefault?.overridden);
        if (queryFile !== lastAppliedDefaultFile || !overridden) {
          if (queryFile !== lastAppliedDefaultFile) {
            for (const viewState of Object.values(this.state.views)) {
              Object.assign(viewState, { offset: 0, focus: "", parent: "" });
            }
          }
          const availableFiles = (options.files || []).map((item) =>
            typeof item === "string" ? item : item.id,
          );
          if (availableFiles.includes(queryFile)) {
            this.state.filters.file = queryFile;
          } else if (queryFile !== lastAppliedDefaultFile) {
            delete this.state.filters.file;
          }
          this.writeFileDefault(schema.path, {
            file: queryFile,
            overridden: false,
          });
          this.save();
        }
      }
      this.buildFilters(options);
      const status = await this.api(this.path("project-status"));
      if (schemaVersion !== this.schemaVersion) return;
      this.renderStatus(status, options.files || []);
      const file = this.state.filters.file;
      if (file && (!this.state.views.tasks?.task || this.state.views.tasks.file !== file)) {
        this.chooseFile(file, "", false);
      }
    } catch (error) {
      if (schemaVersion === this.schemaVersion) {
        this.$("status-source").textContent = "현황을 읽지 못했습니다.";
        this.notify(error.message, true);
      }
    }
    if (schemaVersion === this.schemaVersion) {
      this.chrome();
      await this.load();
      if (schemaVersion === this.schemaVersion && this.view === initialView)
        window.scrollTo(0, scroll);
    }
  }
  renderStatus({ status, message, source }, files) {
    this.$("status-source").textContent = source?.includes("/") ? source : ".orchestrate/" + (source || "");
    const host = this.$("status-content");
    if (!status) {
      host.append(this.node("p", message, "hint"));
      return;
    }
    const names = new Map(files.map(({ id }) => [id.toLowerCase(), id]));
    const match = value => {
      if (typeof value !== "string") return "";
      const name = value.split(/[\\/]/).pop().toLowerCase();
      return names.get(name) || names.get(name + ".3dm") || "";
    };
    const linkText = (text, file) => {
      const line = this.node("span");
      let start = 0;
      for (const match of text.matchAll(/\bplan_[a-z0-9]+\b/gi)) {
        const id = match[0];
        line.append(text.slice(start, match.index), this.button(id, () => this.openLinkedPlan(file, id)));
        start = match.index + id.length;
      }
      line.append(text.slice(start));
      return line;
    };
    const labels = new Map(Object.entries({
      project_root: "프로젝트 폴더", scene_db: "DB 경로", active_coordinator_session: "총괄 세션",
      plan_id: "Plan ID", file_id: "파일 ID", rhino_file: "모델 경로", dispatch_mode: "배정 방식",
      subagent_id: "작업 에이전트", agy_conversation_id: "AGY 대화", proc_id: "프로세스 ID",
      note: "작업 메모", last_pdf_path: "최근 제출 PDF", plan_title: "Plan 이름",
      version_no: "회차", status: "상태", project_slug: "프로젝트", updated_at: "갱신 시각",
    }));
    const fields = (entry, file = "", depth = 0) => {
      if (typeof entry === "string" && entry) return linkText(entry, file);
      if (!entry || typeof entry !== "object" || depth > 12 || !Object.keys(entry).length)
        return this.node("span", this.plain(entry));
      const box = this.node("dl", undefined, "status-fields");
      for (const [key, value] of Object.entries(entry)) {
        const label = this.node("dt");
        label.append(Array.isArray(entry) ? String(Number(key) + 1) : linkText(labels.get(key) || key, file));
        const body = this.node("dd");
        box.append(label, body);
        if (typeof value === "string" && value.trim() && /(_path|_root|scene_db|rhino_file)$/.test(key)) {
          const path = value.trim().replace(/^"(.+)"$/, "$1");
          const short = key === "last_pdf_path" || key === "rhino_file";
          body.append(this.artifactButton(path, short ? undefined : path));
          if (key === "last_pdf_path") {
            const folder = path.slice(0, Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\")) + 1);
            const directory = this.node("dd");
            directory.append(this.artifactButton(folder || ".", folder || "프로젝트 폴더"));
            box.append(this.node("dt", "제출 폴더"), directory);
          }
        }
        else body.append(fields(value, file, depth + 1));
      }
      return box;
    };
    const renderProgress = (rounds, file) => {
      const history = this.node("div", undefined, "status-progress");
      for (const round of rounds) {
        const pair = this.node("div", undefined, "progress-round");
        for (const [role, label] of [["wrapper", "Wrapper"], ["cli", "CLI"]]) {
          if (!Array.isArray(round?.[role])) continue;
          const lines = round[role].filter(line => typeof line === "string" && line.trim());
          if (!lines.length) continue;
          const box = this.node("div", undefined, "progress-" + role);
          box.append(this.node("strong", label));
          for (const line of lines) box.append(linkText(line, file));
          pair.append(box);
        }
        if (pair.childElementCount) history.append(pair);
      }
      return history;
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
        if (file && typeof last === "string" && last && (!this.lastPlans.has(file) || record.last_plan_id))
          this.lastPlans.set(file, last);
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
    const heading = this.node("div", undefined, "status-heading");
    heading.append(this.node("h2", status.project_slug || "프로젝트 현황"));
    if (status.updated_at) heading.append(this.node("span", "갱신 " + status.updated_at, "hint"));
    host.append(heading);
    const counts = new Map(), cards = [];
    const filters = this.node("div", undefined, "status-filters");
    host.append(filters);
    const namesByState = new Map([["AGY_RUNNING", "AGY 작업 중"], ["SUBMITTED", "제출 완료"]]);
    const stateName = (state) => namesByState.get(state) || state;
    const missing = new Map();
    const rememberOpen = (element, key, fallback = false) => {
      const saved = this.state.statusOpen ||= {};
      element.open = saved[key] ?? fallback;
      element.addEventListener("toggle", () => {
        if (!element.isConnected) return;
        saved[key] = element.open;
        this.save();
      });
    };
    const fileCounts = new Map();
    for (const { name } of rows) fileCounts.set(name, (fileCounts.get(name) || 0) + 1);
    rows.sort((a, b) => this.fileNumber(a.name) - this.fileNumber(b.name));
    for (const { file, name, key, record, id } of rows) {
      const { note, last_pdf_path, status: code, version_no, plan_title, progress, ...rest } = record;
      const state = String(code || "상태 미기록");
      counts.set(state, (counts.get(state) || 0) + 1);
      const card = this.node("details", undefined, "status-row");
      card.dataset.file = name;
      // A file's building key or array position can change between snapshots.
      const rowKey = fileCounts.get(name) === 1 ? [name] : [record.file_id || name, key];
      rememberOpen(card, JSON.stringify(rowKey));
      const summary = this.node("summary");
      const title = plan_title || record.current_plan_title || record.plan_name;
      const plan = typeof id === "string" && id && file
        ? this.button(title || "Plan 열기", () => this.openLinkedPlan(file, id))
        : this.node("span", title || "Plan 미기록");
      if (!title && plan.tagName === "BUTTON") {
        if (!missing.has(id)) missing.set(id, []);
        missing.get(id).push(plan);
      }
      const badge = this.node("span", stateName(state), "status-badge");
      badge.title = state;
      badge.dataset.state = state;
      const label = this.fileLabel(name);
      const fileLink = file && this.schema.domain_views?.tasks
        ? this.button(label, () => {
            this.chooseFile(file);
            this.notify();
            this.select("tasks");
          })
        : this.node("strong", label);
      summary.append(fileLink, plan,
        this.node("span", version_no == null ? "" : version_no + "회차", "hint"), badge,
        typeof last_pdf_path === "string" && last_pdf_path.trim()
          ? this.artifactButton(last_pdf_path.trim().replace(/^"(.+)"$/, "$1"))
          : this.node("span", "PDF 미기록", "hint"));
      card.append(summary);
      const detail = {};
      if (note !== undefined) detail.note = note;
      if (last_pdf_path !== undefined) detail.last_pdf_path = last_pdf_path;
      if (key && key !== name) detail["기록 키"] = key;
      if (!file) detail["DB 연결"] = "등록 파일을 찾을 수 없습니다.";
      if (progress !== undefined && !Array.isArray(progress)) detail.progress = progress;
      const body = this.node("div", undefined, "status-body");
      body.append(fields({ ...detail, ...rest }, file),
        renderProgress(Array.isArray(progress) ? progress : [], file));
      card.append(body);
      cards.push({ card, state });
      host.append(card);
    }
    if (cards.length) {
      const active = counts.has(this.state.statusFilter) ? this.state.statusFilter : "";
      for (const item of cards) item.card.hidden = !!active && active !== item.state;
      for (const [state, count] of [["", cards.length], ...counts]) {
        const button = this.button((state ? stateName(state) : "전체") + " " + count, () => {
          this.state.statusFilter = state;
          this.save();
          for (const item of cards) item.card.hidden = !!state && state !== item.state;
          for (const chip of filters.children) chip.setAttribute("aria-pressed", String(chip === button));
        }, "secondary");
        button.setAttribute("aria-pressed", String(state === active));
        filters.append(button);
      }
    }
    if (common !== undefined) {
      const info = this.node("details", undefined, "status-info");
      info.append(this.node("summary", "프로젝트 정보"), fields(common));
      rememberOpen(info, "project", !cards.length);
      host.append(info);
    }
    // Limit concurrent reads when older records only contain IDs.
    const queue = missing.entries();
    const resolveTitles = async () => {
      for (const [id, buttons] of queue) {
        if (!buttons[0].isConnected) return;
        try {
          const data = await this.api(this.path("domain", { view: "tasks", focus: id, limit: 1 }));
          const name = data.groups[0]?.name;
          for (const button of buttons) button.textContent = name && name !== id ? name : "제목 미기록";
        } catch {
          for (const button of buttons) button.textContent = "제목 조회 실패";
        }
      }
    };
    for (let i = 0; i < Math.min(3, missing.size); i++) resolveTitles();
  }
  async openLinkedPlan(file, id) {
    const version = this.version, request = ++this.linkRequest;
    try {
      const data = await this.api(this.path("domain", { view: "tasks", focus: id, limit: 1 }));
      if (version !== this.version || request !== this.linkRequest) return;
      const plan = data.groups[0];
      if (!plan) return this.notify("현재 DB에 없는 Plan입니다 · " + id, true);
      const linked = plan.file_names || [];
      const target = (file ? [file] : [this.state.filters.file, ...(plan.assigned_file_names || []), ...linked])
        .find(name => linked.includes(name) && [...this.filters.file.select.options].some(o => o.value === name));
      if (!target) return this.notify(file ? file + "에 연결된 Plan이 아닙니다." : "이 Plan에 연결된 등록 파일이 없습니다.", true);
      this.chooseFile(target, id);
      this.notify();
      this.select("tasks");
    } catch (error) {
      if (version === this.version && request === this.linkRequest) this.notify(error.message, true);
    }
  }
  chooseFile(file, plan = "", override = true) {
    this.state.filters = { file };
    this.state.views.tasks = { file, offset: 0, search: "", focus: "", parent: "", task: plan || this.lastPlans?.get(file) || "" };
    const query = this.queryFile();
    if (query && override) this.writeFileDefault(this.schema.path, { file: query, overridden: true });
  }
  fileNumber(name) {
    try {
      return Number(localStorage.getItem(this.numberKey(name))) || Infinity;
    } catch {
      return Infinity;
    }
  }
  numberKey(name) {
    return JSON.stringify(["dashboard-file-number", this.schema.path, name]);
  }
  fileLabel(name) {
    const number = this.fileNumber(name);
    return Number.isFinite(number) ? number + " · " + name : name;
  }
  sortFiles() {
    const host = this.$("status-content");
    const info = host.querySelector(".status-info");
    const cards = [...host.querySelectorAll(".status-row")];
    cards.sort((a, b) => this.fileNumber(a.dataset.file) - this.fileNumber(b.dataset.file));
    for (const card of cards) {
      card.querySelector("summary").firstElementChild.textContent = this.fileLabel(card.dataset.file);
      host.insertBefore(card, info);
    }
    const select = this.filters.file?.select;
    if (!select) return;
    const selected = select.value;
    const files = [...select.options].slice(1);
    files.sort((a, b) => this.fileNumber(a.value) - this.fileNumber(b.value)
      || a.value.localeCompare(b.value, "ko", { numeric: true }));
    for (const option of files) {
      option.textContent = this.fileLabel(option.value);
      select.append(option);
    }
    select.value = selected;
  }
  numberInput(name) {
    const input = this.node("input", undefined, "file-number");
    Object.assign(input, { type: "number", min: "1", max: "999999", step: "1", placeholder: "—" });
    input.setAttribute("aria-label", name + " 번호");
    input.title = "이 브라우저에 저장 · 비우면 번호 해제";
    const number = this.fileNumber(name);
    if (Number.isFinite(number)) input.value = number;
    input.addEventListener("change", () => {
      if (!input.reportValidity()) return;
      try {
        if (input.value) localStorage.setItem(this.numberKey(name), String(input.valueAsNumber));
        else localStorage.removeItem(this.numberKey(name));
        this.sortFiles();
      } catch {
        this.notify("이 브라우저에 번호를 저장하지 못했습니다.", true);
      }
    });
    return input;
  }
  buildFilters(options) {
    const host = this.$("domain-filters");
    for (const [key, spec] of Object.entries(this.schema.display.filters)) {
      if (spec.requires && !options[spec.requires]) {
        delete this.state.filters[key];
        continue;
      }
      const label = this.node("label", spec.label);
      const select = this.node("select");
      select.id = "filter-" + key;
      select.add(new Option(spec.all, ""));
      for (const option of options[spec.options] || []) {
        const [id, name] = typeof option === "string" ? [option, this.label(spec.labels, option)] : [option.id, option.name];
        select.add(new Option(name, id));
      }
      for (const [id, name] of Object.entries(spec.choices || {})) { select.add(new Option(name, id)); }
      const selected = this.state.filters[key];
      if (selected && ![...select.options].some((o) => o.value === selected)) {
        select.add(new Option("현재 DB에 없는 선택: " + selected, selected));
      }
      label.append(select);
      if (spec.help) {
        const hint = this.node("span", spec.help, "filter-help");
        hint.id = select.id + "-help";
        select.setAttribute("aria-describedby", hint.id);
        label.append(hint);
      }
      select.addEventListener("change", () => {
        if (key === "file") this.chooseFile(select.value);
        else this.state.filters[key] = select.value;
        Object.assign(this.current, { offset: 0, focus: "" });
        this.save();
        this.chrome();
        this.load();
      });
      this.filters[key] = { spec, label, select };
      host.append(label);
    }
    this.sortFiles();
  }
  chrome() {
    const present = !!this.schema?.name;
    this.$("empty").hidden = present;
    this.$("domain-explorer").hidden = !present || this.view === "status";
    this.$("project-status").hidden = !present || this.view !== "status";
    this.tabs.forEach((b) => {
      b.disabled = b.dataset.view === "status" ? !present : !this.schema?.domain_views?.[b.dataset.view];
      b.setAttribute("aria-pressed", String(b.dataset.view === this.view));
    });
    const tab = this.tabs.find((button) => button.dataset.view === this.view);
    this.$("domain-title").textContent = tab?.querySelector(".tab-label")?.textContent || "Dashboard";
    this.$("domain-description").textContent = this.schema?.display?.views?.[this.view]?.description || "";
    this.$("domain-search").value = this.current.search;
    const keys = this.filterKeys();
    this.$("task-filters").hidden = !keys.length;
    this.$("filter-title").textContent =
      keys
        .map((key) => this.filters[key].spec.short || this.filters[key].spec.label)
        .join("·") + " 필터";
    this.$("task-chooser").hidden = this.view !== "tasks";
    this.$("task-outline").hidden = this.view !== "tasks";
    document.querySelector(".pagination").hidden = this.view === "tasks";
    this.updateFilterPanel();
    const activeFilters = keys.filter((key) => this.state.filters[key]).length;
    this.$("filter-summary").textContent = activeFilters
      ? `${activeFilters}개 적용`
      : "전체";
    for (const [key, { label, select }] of Object.entries(this.filters)) {
      label.hidden = !keys.includes(key);
      if (key === "file") select.options[0].textContent = this.view === "tasks" ? "파일 선택" : this.filters.file.spec.all;
      select.value = this.state.filters[key] || "";
      select.disabled = !!this.current.focus || !!this.current.parent;
    }
    this.$("focus-bar").hidden = !this.current.focus && !this.current.parent;
    this.$("focus-label").textContent = "선택한 항목 · 전체 목록에서 저장된 검색·필터로 돌아갑니다.";
  }
  updateFilterPanel() {
    this.$("task-filters").open = (this.view === "tasks" && !this.state.filters.file) ||
      (this.state.filterPanelOpen ?? this.wideFilters.matches);
  }
  filterKeys() {
    return Object.keys(this.filters).filter((key) => this.filters[key].spec.views.includes(this.view));
  }
  select(view, focus = "", parent = "") {
    if (view !== "status" && !this.schema?.domain_views?.[view]) return;
    if (view === "tasks" && focus) {
      return this.openLinkedPlan("", focus);
    }
    this.version++;
    this.$("detail").close();
    this.state.view = view;
    if (focus || parent)
      Object.assign(this.current, { focus, parent, offset: 0 });
    this.save();
    this.chrome();
    this.load();
  }
  path(route, extra = {}) {
    return (
      "/api/" +
      route +
      "?" +
      new URLSearchParams({
        database: this.schema.path,
        view: this.view,
        ...extra,
      })
    );
  }
  async load() {
    this.linkRequest++;
    if (this.view === "status") return;
    const version = this.version,
      request = ++this.request,
      result = this.$("domain-results");
    const outlineHost = this.$("task-outline");
    result.replaceChildren();
    result.setAttribute("aria-busy", "true");
    this.$("domain-note").textContent = "자료를 읽고 있습니다…";
    this.$("domain-previous").disabled = this.$("domain-next").disabled = true;
    this.$("domain-page-info").textContent = "";
    try {
      const filters = Object.fromEntries(
        this.filterKeys().map((key) => [key, this.state.filters[key] || ""]),
      );
      const selected = this.current.focus || this.current.parent;
      let task = "",
        outline = null,
        taskNotes = [];
      if (this.view === "tasks") {
        const select = this.$("task-select");
        select.disabled = true;
        outlineHost.replaceChildren();
        if (!filters.file) {
          select.replaceChildren(new Option("파일을 먼저 선택하세요", ""));
          this.$("task-count").textContent = "";
          this.$("domain-note").textContent = "파일을 선택하면 해당 파일의 Plan을 열 수 있습니다.";
          return;
        }
        const options = await this.api(
          this.path("domain-options", {
            ...filters,
            search: this.current.search,
          }),
        );
        if (version !== this.version || request !== this.request) return;
        const candidates = options.tasks || [];
        const last = this.lastPlans.get(filters.file);
        const index = candidates.findIndex(item => item.id === last);
        if (index > 0) candidates.unshift(...candidates.splice(index, 1));
        outline = options.plan_outline;
        taskNotes = options.notes || [];
        this.current.focus = "";
        task = candidates.some((item) => item.id === this.current.task)
            ? this.current.task
            : candidates[0]?.id || "";
        const names = new Map();
        for (const item of candidates)
          names.set(item.name, (names.get(item.name) || 0) + 1);
        select.replaceChildren(
          ...candidates.map((item) => {
            const fileRelation = this.label("file_relations", item.file_relation, "");
            const option = new Option(
              item.name + (names.get(item.name) > 1 ? ` · ${item.id}` : "") + (fileRelation ? ` · ${fileRelation}` : ""),
              item.id,
            );
            option.title = item.id;
            return option;
          }),
        );
        if (!task) select.add(new Option("조건에 맞는 Plan 없음", ""));
        select.value = task;
        select.disabled = !task;
        this.$("task-count").textContent = `${candidates.length}개`;
        this.current.file = filters.file;
        this.current.task = task;
        this.save();
      }
      const data =
        this.view === "tasks" && !task
          ? { groups: [], offset: 0, has_more: false }
          : await this.api(
              this.path("domain", {
                ...this.current,
                ...filters,
                ...(selected && this.view !== "tasks" ? { search: "", ...Object.fromEntries(Object.keys(filters).map((key) => [key, ""])) } : {}),
                ...(this.view === "tasks"
                  ? { focus: task, search: "", offset: 0 }
                  : {}),
                limit: this.view === "tasks" ? 1 : 20,
              }),
            );
      if (version !== this.version || request !== this.request) return;
      if (this.view === "tasks") {
        const active = outlineHost.contains(document.activeElement)
          ? document.activeElement.dataset.outlinePlan
          : "";
        outlineHost.replaceChildren(this.planOutline(outline, { selected: task }));
        const current = outlineHost.querySelector("[aria-current=true]");
        if (current && current.getBoundingClientRect().bottom > window.innerHeight)
          current.scrollIntoView({ block: "center", inline: "nearest" });
        if (active)
          [...outlineHost.querySelectorAll("[data-outline-plan]")]
            .find((button) => button.dataset.outlinePlan === active)
            ?.focus({ preventScroll: true });
      }
      this.render(data);
      this.$("domain-note").textContent = [
        ...new Set([...this.optionNotes, ...taskNotes, ...(data.notes || [])]),
      ].join("\n");
      this.$("domain-page-info").textContent = data.groups.length
        ? `${data.offset + 1}번부터 ${data.groups.length}개 항목 · ${data.has_more ? "다음 자료 있음" : "마지막 페이지"}`
        : "조건에 맞는 항목이 없습니다.";
      this.$("domain-previous").disabled = data.offset === 0;
      this.$("domain-next").disabled = !data.has_more;
    } catch (error) {
      if (version === this.version && request === this.request)
        this.$("domain-note").textContent = error.message;
    } finally {
      if (version === this.version && request === this.request)
        result.setAttribute("aria-busy", "false");
    }
  }
  async copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      this.notify("복사했습니다 · " + text);
    } catch {
      this.notify("클립보드 권한을 확인해 주세요. 복사할 값 · " + text, true);
    }
  }
  button(title, action, className = "record-link") {
    const b = this.node("button", title, className);
    b.type = "button";
    b.addEventListener("click", (e) => {
      e.stopPropagation();
      action(e);
    });
    return b;
  }
  detailButton(title, kind, id, parent = "", version = null) {
    const b = this.button(title, () => this.detail(kind, id, parent, version));
    b.dataset.detail = kind;
    return b;
  }
  refs(values, view) {
    const box = this.node("div", undefined, "record-links");
    if (!values?.length) box.append(this.node("span", "—", "missing-value"));
    for (const v of values || [])
      box.append(this.button(v.name, () => this.select(view, v.id)));
    return box;
  }
  status(value) {
    const b = this.node(
      "span",
      this.label("statuses", value, this.plain(value)),
      "status-label",
    );
    const tones = this.schema?.display?.status_tones;
    if (tones && Object.hasOwn(tones, value)) { b.dataset.tone = tones[value]; }
    return b;
  }
  planOutline(outline, { selected = "", showCount = false, showCountFile = "" } = {}) {
    const box = this.node("div", undefined, "plan-outline");
    const records = new Map((outline?.items || []).map((item) => [item.id, item]));
    if (!records.size) {
      box.append(this.node("span", "표시할 Plan 없음", "missing-value"));
      return box;
    }
    if (showCount) {
      const matches = [...records.values()].filter((item) => item.matches).length;
      box.append(this.node("p", `${matches}개 Plan`, "plan-context"));
    }

    const parentOf = new Map(), children = new Map();
    for (const item of records.values()) {
      for (const parent of item.parents) {
        if (!records.has(parent)) continue;
        let ancestor = parent;
        while (ancestor && ancestor !== item.id) ancestor = parentOf.get(ancestor);
        if (!ancestor) {
          parentOf.set(item.id, parent);
          if (!children.has(parent)) children.set(parent, []);
          children.get(parent).push(item.id);
          break;
        }
      }
    }
    const rootIds = [...records.keys()].filter((id) => !parentOf.has(id));
    const collapsed = this.state.collapsedPlans ||= {};
    const scope = JSON.stringify([this.view, showCountFile || this.state.filters.file]);
    const folded = new Set(collapsed[scope]);
    for (let parent = parentOf.get(selected); parent; parent = parentOf.get(parent))
      folded.delete(parent);
    const pendingChildren = [];
    const appendPlan = (container, id, { nested = false } = {}) => {
      const item = records.get(id);
      const entry = this.node(nested ? "li" : "div", undefined, "plan-outline-entry");
      entry.dataset.planEntry = id;
      const line = this.node("div", undefined, "plan-outline-line");
      const button = this.button(item.name, () => {
        if (this.view === "files") {
          this.chooseFile(showCountFile, id);
          this.select("tasks");
        } else {
          Object.assign(this.current, { task: id, focus: "", parent: "", offset: 0 });
          this.save();
          this.chrome();
          this.load();
        }
      });
      button.dataset.outlinePlan = id;
      if (selected === id) {
        button.setAttribute("aria-current", "true");
        entry.classList.add("is-selected");
      }
      const hasKids = children.has(id);
      if (hasKids) {
        const toggle = this.node("button", folded.has(id) ? "▸" : "▾", "plan-tree-toggle");
        toggle.type = "button";
        toggle.setAttribute("aria-expanded", String(!folded.has(id)));
        entry.classList.toggle("is-collapsed", folded.has(id));
        toggle.setAttribute("aria-label", `${item.name} 하위 Plan 접기/펼치기`);
        toggle.addEventListener("click", () => {
          const open = toggle.getAttribute("aria-expanded") === "true";
          toggle.setAttribute("aria-expanded", String(!open));
          toggle.textContent = open ? "▸" : "▾";
          entry.classList.toggle("is-collapsed", open);
          if (open) folded.add(id);
          else folded.delete(id);
          collapsed[scope] = [...folded];
          this.save();
        });
        line.append(toggle);
      }
      line.append(button);
      if (Number.isInteger(item.version_no) && item.version_no >= 1) {
        line.append(this.node("span", `V${item.version_no}`, "plan-version-pill"));
      }
      line.append(this.status(item.status));
      const fileRelation = this.label("file_relations", item.file_relation, "");
      if (fileRelation) line.append(this.node("span", fileRelation, "plan-context"));
      if (item.parents.some((parent) => parent === id || !records.has(parent)))
        line.append(this.node("span", this.copy("unavailable_parent"), "plan-context"));
      entry.append(line);
      container.append(entry);
      if (hasKids) pendingChildren.push([entry, id]);
    };
    for (const sequence of planSequences(rootIds, records)) {
      const strip = this.node("div", undefined, "plan-sequence");
      for (const ids of sequence) {
        const level = this.node("div", undefined, "plan-sequence-level");
        for (const id of ids) appendPlan(level, id);
        strip.append(level);
      }
      box.append(strip);
    }
    for (const [entry, parent] of pendingChildren) {
      const list = this.node("ul", undefined, "plan-children");
      for (const sequence of planSequences(children.get(parent), records))
        for (const ids of sequence)
          for (const id of ids)
            appendPlan(list, id, { nested: true });
      entry.append(list);
    }
    if (outline.truncated)
      box.append(this.node("p", "조회 한도로 일부 상위 관계가 표시되지 않을 수 있습니다.", "plan-context"));
    return box;
  }
  render(data) {
    if (!data.groups.length) {
      this.$("domain-results").append(
        this.node("p", "조건에 맞는 기록이 없습니다.", "no-records"),
      );
      return;
    }
    const renderer = this.schema.display.views[this.view]?.renderer;
    const host = this.$("domain-results");
    if (renderer === "table") {
      this.table(data.groups);
      return;
    }
    for (const group of data.groups) {
      if (renderer === "task") { host.append(this.taskGroup(group)); }
    }
  }
  taskGroup(group) {
    const frame = this.node("section", undefined, "task-group");
    frame.dataset.taskGroup = group.id;
    frame.append(this.task(group));
    const relations = (group.relations || []).filter(
      (item) => !item.missing && item.id !== group.id,
    );
    if (!relations.length) return frame;
    const side = this.node("details", undefined, "adjacent-tasks");
    const toggle = this.node("summary", this.copy("comparison"));
    side.open =
      this.state.comparisonOpen?.[group.id] ??
      window.matchMedia("(min-width: 901px)").matches;
    toggle.addEventListener("click", () => {
      (this.state.comparisonOpen ||= {})[group.id] = !side.open;
      this.save();
    });
    side.append(toggle);
    const grid = this.node("div", undefined, "comparison-grid");
    grid.setAttribute("role", "group");
    grid.setAttribute("aria-label", this.copy("comparison_choice"));
    const comparisons = (this.state.comparisons ||= {});
    const saved = comparisons[group.id];
    const key = relation => relation.type + ":" + relation.id;
    // Older dashboards stored both dependency directions as related.
    let active = relations.find(r => key(r) === saved) ||
      relations.find(r => ["depends_on", "dependent"].includes(r.type) && saved === "related:" + r.id) ||
      relations[0];
    const pickers = [];
    for (const type of ["parent", "child", "previous", "next", "depends_on", "dependent"]) {
      const options = relations.filter(r => r.type === type);
      const label = this.node("label", this.label("plan_relations", type));
      const select = this.node("select");
      const placeholder = new Option(options.length ? "선택 · " + options.length : "없음", "");
      placeholder.disabled = true;
      select.add(placeholder);
      for (const relation of options) select.add(new Option(relation.name, relation.id));
      select.disabled = !options.length;
      select.addEventListener("change", () => {
        active = options.find(r => r.id === select.value);
        comparisons[group.id] = key(active);
        this.save();
        show();
      });
      pickers.push({ type, select });
      label.append(select);
      grid.append(label);
    }
    const content = this.node("div");
    side.append(
      grid,
      this.node(
        "p",
        this.copy("comparison_hint"),
        "hint",
      ),
      content,
    );
    frame.append(side);
    const version = this.version,
      request = this.request;
    let selection = 0;
    const show = async () => {
      const own = ++selection;
      const relation = active;
      for (const { type, select } of pickers) {
        select.value = type === active.type ? active.id : "";
        select.title = type === active.type ? active.name : "";
      }
      content.replaceChildren(
        this.node("p", "연결된 작업을 읽고 있습니다…", "hint"),
      );
      try {
        const data = await this.api(
          this.path("domain", { view: "tasks", focus: relation.id, limit: 1 }),
        );
        if (
          version !== this.version ||
          request !== this.request ||
          own !== selection ||
          !frame.isConnected
        )
          return;
        content.replaceChildren(
          data.groups.length
            ? this.task(data.groups[0], true, "adjacent:" + group.id)
            : this.node("p", "연결된 작업이 현재 DB에 없습니다.", "hint"),
        );
        if (data.notes?.length)
          content.append(this.node("p", data.notes.join("\n"), "hint"));
      } catch (error) {
        if (
          version === this.version &&
          request === this.request &&
          own === selection &&
          frame.isConnected
        )
          content.replaceChildren(this.node("p", error.message, "hint"));
      }
    };
    // One bounded neighbour per visible Task; never recursively expand the graph.
    queueMicrotask(show);
    return frame;
  }
  versionName(number) {
    return this.copy("version_number").replace("{value}", String(number));
  }
  versionPicker(group, card, adjacent, location) {
    const numbers = group.version_numbers || [];
    if (!numbers.length)
      return this.node("span", this.copy("version_missing"), "task-version");
    const controls = this.node("div", undefined, "task-version");
    const select = this.node("select");
    select.setAttribute("aria-label", this.copy("version_choice"));
    for (const n of numbers) {
      const title = this.versionName(n);
      select.add(new Option(title + (n === group.current_version ? " · " + this.copy("version_live") : ""), String(n)));
    }
    select.value = String(group.version_no);
    let serial = 0;
    const previous = this.button("←", () => change(select.selectedIndex - 1, "previous"), "version-arrow");
    const next = this.button("→", () => change(select.selectedIndex + 1, "next"), "version-arrow");
    previous.setAttribute("aria-label", this.copy("previous_version"));
    next.setAttribute("aria-label", this.copy("next_version"));
    const sync = () => {
      previous.disabled = select.selectedIndex <= 0;
      next.disabled = select.selectedIndex >= numbers.length - 1;
    };
    const change = async (index, trigger) => {
      if (index < 0 || index >= numbers.length) return;
      const own = ++serial;
      this.$("detail").close();
      const version = this.version, request = this.request;
      select.selectedIndex = index;
      sync();
      const active = () => card.isConnected && own === serial && version === this.version && request === this.request;
      card.setAttribute("aria-busy", "true");
      try {
        const data = await this.api(this.path("domain", { view: "tasks", focus: group.id, version_no: numbers[index], limit: 1 }));
        if (!active()) return;
        const selected = data.groups[0];
        if (!selected || selected.id !== group.id || selected.version_no !== numbers[index])
          throw new Error("선택한 Plan 또는 버전 기록이 없습니다.");
        const replacement = this.task(selected, adjacent, location);
        if (data.notes?.length) replacement.append(this.node("p", data.notes.join("\n"), "hint"));
        const hadFocus = controls.contains(document.activeElement);
        card.replaceWith(replacement);
        if (hadFocus) {
          const arrows = replacement.querySelectorAll(".version-arrow");
          const button = trigger === "previous" ? arrows[0] : trigger === "next" ? arrows[1] : null;
          (button && !button.disabled ? button : replacement.querySelector(".task-version select"))?.focus();
        }
      } catch (error) {
        if (!active()) return;
        select.value = String(group.version_no);
        sync();
        card.removeAttribute("aria-busy");
        this.notify(error.message, true);
      }
    };
    select.addEventListener("change", () => change(select.selectedIndex, "select"));
    sync();
    controls.append(previous, select, next);
    return controls;
  }
  task(group, adjacent = false, location = "") {
    const card = this.node("article", undefined, "task-card");
    card.dataset.taskId = group.id;
    const selectedVersion = group.version_numbers?.includes(group.version_no) ? group.version_no : null;
    card.dataset.version = group.version_no ?? "";
    const header = this.node("div", undefined, "task-heading"),
      identity = this.node("div", undefined, "task-identity"),
      meta = this.node("div", undefined, "task-meta"),
      h = this.node("h2");
    h.textContent = group.name;
    const top = this.node("div", undefined, "task-meta-top");
    top.append(this.versionPicker(group, card, adjacent, location));
    this.appendSlot(top, "tasks", "badges", group);
    meta.append(top);
    this.appendSlot(meta, "tasks", "meta", group);
    if (group.history) { identity.append(this.node("span", this.copy("current_identity"), "hint")); }
    this.appendSlot(identity, "tasks", "identity", group);
    const id = this.button(group.id, () => this.copyText(group.id), "record-link plan-id");
    id.title = "Plan ID 복사";
    identity.append(id, h);
    header.append(identity, meta);
    card.append(header);
    const context = this.node("div", undefined, "task-context");
    if (group.history) {
      card.append(this.node("p", this.label("history", group.history), "history-kind"));
      context.append(this.node("span", this.copy("current_scenes"), "hint"));
    }
    context.append(this.refs(group.scenes, "scenes"));
    if (group.scenes?.length) card.append(context);

    const bodySpecs = this.layout("tasks", "body");
    const bodyKeys = new Set();
    if (bodySpecs.length) {
      const body = this.node("div", undefined, "version-body");
      for (const spec of bodySpecs) {
        bodyKeys.add(spec.key);
        if (spec.alias) bodyKeys.add(spec.alias);
        const key = Object.hasOwn(group, spec.key) ? spec.key : spec.alias;
        const val = this.value(group, spec);
        if (val === undefined) continue;
        body.append(this.field(spec.label, val, { key, emptyLabel: "비어 있음", format: this.fieldFormat(spec, key) }));
      }
      if (body.childElementCount) card.append(body);
    }

    if (group.detail_fields) {
      const extra = Object.fromEntries(
        Object.entries(group.detail_fields).filter(([k]) => !bodyKeys.has(k)),
      );
      if (Object.keys(extra).length) {
        const details = this.node("section");
        details.setAttribute("aria-label", this.copy("plan_detail"));
        details.append(this.node("h3", this.copy("plan_detail")));
        this.appendFields(details, extra, { emptyLabel: "비어 있음" }, this.layout("tasks", "detail"));
        card.append(details);
      }
    }
    if (!adjacent && group.relations?.length) {
      const related = this.node("div", undefined, "task-relations");
      if (group.history) related.append(this.node("span", this.copy("current_relations"), "hint"));
      for (const r of group.relations) {
        const item = this.node("div", undefined, "relation-item");
        item.append(
          this.node("span", this.label("plan_relations", r.type), "relation-type"),
          r.missing
            ? this.node("span", `미등록 · ${r.id}`, "missing-value")
            : this.button(r.name, () => this.select("tasks", r.id)),
        );
        related.append(item);
      }
      card.append(related);
    }
    const footer = this.node("div", undefined, "task-footer");
    footer.append(this.detailButton(this.copy("plan_detail_button"), "tasks", group.id, "", selectedVersion));
    card.append(footer);
    return card;
  }
  tableCell(group, spec) {
    if (spec.format === "file-number") return this.numberInput(group.id);
    const value = this.value(group, spec);
    switch (spec.format) {
      case "detail":
        return group.id ? this.detailButton(value, this.view, group.id) : this.node("span", value);
      case "refs":
        return this.refs(Array.isArray(value) ? value : value ? [value] : [], spec.view);
      case "outline":
        return value ? this.planOutline(value, { showCount: true, showCountFile: group.id }) : this.refs(group[spec.fallback], spec.view);
      case "joined":
        return this.node("span", this.plain(value?.join(" · ")));
      case "json":
      case "value":
        return this.storedValue(value, spec.format);
      default:
        return this.node("span", this.plain(value));
    }
  }
  table(groups) {
    const columns = [...this.layout(this.view, "columns")];
    if (this.view === "files") columns.unshift({ label: "번호", format: "file-number" });
    const wrap = this.node("div", undefined, "table-scroll"),
      table = this.node("table"),
      head = this.node("thead"),
      tr = this.node("tr"),
      body = this.node("tbody");
    for (const spec of columns) {
      const header = this.node("th", spec.label);
      header.scope = "col";
      tr.append(header);
    }
    head.append(tr);
    table.append(head, body);
    for (const group of groups) {
      const row = this.node("tr");
      for (const spec of columns) {
        const cell = this.node("td");
        cell.dataset.label = spec.label;
        cell.append(this.tableCell(group, spec));
        row.append(cell);
      }
      body.append(row);
    }
    wrap.append(table);
    this.$("domain-results").append(wrap);
  }
  async detail(kind, id, parent = "", versionNo = null) {
    const version = this.version,
      request = ++this.detailRequest,
      dialog = this.$("detail");
    this.$("detail-title").textContent = "상세 조회";
    this.$("detail-fields").replaceChildren(
      this.node("p", "자료를 읽고 있습니다…"),
    );
    if (!dialog.open) dialog.showModal();
    try {
      const data = await this.api(
        this.path("domain-detail", { view: kind, id, parent, ...(versionNo == null ? {} : { version_no: versionNo }) }),
      );
      if (
        version !== this.version ||
        request !== this.detailRequest ||
        !dialog.open
      )
        return;
      this.$("detail-title").textContent = data.title;
      this.$("detail-fields").replaceChildren();
      if (versionNo != null)
        this.$("detail-fields").append(this.node("p",
          this.versionName(versionNo) + (data.history === "partial" ? " · " + this.copy("partial") : ""), "hint"));
      if (data.notes?.length) this.$("detail-fields").append(this.node("p", data.notes.join("\n"), "hint"));
      this.appendFields(this.$("detail-fields"), data.fields,
        { className: "detail-field record-field" }, [...this.layout(kind, "detail"), ...this.layout(kind, "body")]);
    } catch (error) {
      if (
        version === this.version &&
        request === this.detailRequest &&
        dialog.open
      )
        this.$("detail-fields").replaceChildren(this.node("p", error.message));
    }
  }
};
