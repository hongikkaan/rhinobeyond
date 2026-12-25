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
      view: "tasks",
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
  storedValue(original, format = "value") {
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
          artifactPath = trimmed.replace(/^(?:file|파일)\s*:\s*/i, "").trim(),
          pre = this.node("pre");
        const isLocalArtifactPath =
          artifactPath.length > 0 &&
          !/^https?:\/\//i.test(artifactPath) &&
          !/[\r\n]/.test(artifactPath) &&
          (/^[A-Za-z]:[\\/]/.test(artifactPath) ||
            /^\.almond[\\/]/.test(artifactPath) ||
            /^produced[\\/]/.test(artifactPath) ||
            /^\.\.?[\\/]/.test(artifactPath) ||
            /\.(pdf|png|jpe?g|webp|svg|md|txt|csv|json|3dm|dwg|dxf)$/i.test(artifactPath));
        if (isLocalArtifactPath) {
          const btn = this.node("button", trimmed, "artifact-link");
          btn.type = "button";
          btn.title = "로컬 파일 또는 폴더 열기";
          btn.addEventListener("click", async () => {
            try {
              const res = await this.api("/api/open-artifact", { path: artifactPath });
              this.notify?.(`열기 요청: ${res.opened}`);
            } catch (err) {
              this.notify?.(err.message || "파일을 열지 못했습니다.", true);
            }
          });
          parent.append(btn);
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
  field(name, value, { className = "record-field", emptyLabel = "", format = "value" } = {}) {
    const field = this.node("section", undefined, className);
    const contents = value === "" && emptyLabel
      ? this.node("div", emptyLabel, "stored-value missing-value")
      : this.storedValue(value, format);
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
      host.append(this.field(spec?.label ?? key, value, { ...options, format: this.fieldFormat(spec, key) }));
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
  async setSchema(schema) {
    this.version++;
    const schemaVersion = ++this.schemaVersion;
    this.optionNotes = [];
    this.$("task-outline").replaceChildren();
    this.schema = schema;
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
    if (!schema.domain_views?.[this.view]) {
      this.state.view = this.tabs.find((tab) => schema.domain_views?.[tab.dataset.view])?.dataset.view || "tasks";
    }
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
    } catch (error) {
      if (schemaVersion === this.schemaVersion)
        this.notify(error.message, true);
    }
    if (schemaVersion === this.schemaVersion) {
      this.chrome();
      await this.load();
    }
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
        this.state.filters[key] = select.value;
        if (key === "file") {
          const queryFile = this.queryFile();
          if (queryFile) {
            this.writeFileDefault(this.schema?.path, {
              file: queryFile,
              overridden: true,
            });
          }
        }
        Object.assign(this.current, { offset: 0, focus: "" });
        this.save();
        this.chrome();
        this.load();
      });
      this.filters[key] = { spec, label, select };
      host.append(label);
    }
  }
  chrome() {
    const present = !!this.schema?.name;
    this.$("empty").hidden = present;
    this.$("domain-explorer").hidden = !present;
    this.tabs.forEach((b) => {
      b.disabled = !this.schema?.domain_views?.[b.dataset.view];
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
      select.value = this.state.filters[key] || "";
      select.disabled = !!this.current.focus || !!this.current.parent;
    }
    this.$("focus-bar").hidden = !this.current.focus && !this.current.parent;
    this.$("focus-label").textContent = "선택한 항목 · 전체 목록에서 저장된 검색·필터로 돌아갑니다.";
  }
  updateFilterPanel() {
    this.$("task-filters").open = this.state.filterPanelOpen ?? this.wideFilters.matches;
  }
  filterKeys() {
    return Object.keys(this.filters).filter((key) => this.filters[key].spec.views.includes(this.view));
  }
  select(view, focus = "", parent = "") {
    if (!this.schema?.domain_views?.[view]) return;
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
        const options = await this.api(
          this.path("domain-options", {
            ...filters,
            search: this.current.search,
          }),
        );
        if (version !== this.version || request !== this.request) return;
        const candidates = options.tasks || [];
        outline = options.plan_outline;
        taskNotes = options.notes || [];
        task =
          this.current.focus ||
          (candidates.some((item) => item.id === this.current.task)
            ? this.current.task
            : candidates[0]?.id || "");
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
        if (task && !candidates.some((item) => item.id === task))
          select.add(new Option("선택한 Plan", task));
        if (!task) select.add(new Option("조건에 맞는 Plan 없음", ""));
        select.value = task;
        select.disabled = !task;
        this.$("task-count").textContent = this.current.focus
          ? "직접 선택"
          : `${candidates.length}개`;
        if (!this.current.focus) {
          this.current.task = task;
          this.save();
        }
      }
      const data =
        this.view === "tasks" && !task
          ? { groups: [], offset: 0, has_more: false }
          : await this.api(
              this.path("domain", {
                ...this.current,
                ...filters,
                ...(selected ? { search: "", ...Object.fromEntries(Object.keys(filters).map((key) => [key, ""])) } : {}),
                ...(this.view === "tasks"
                  ? { focus: task, search: "", offset: 0 }
                  : {}),
                limit: this.view === "tasks" ? 1 : 20,
              }),
            );
      if (version !== this.version || request !== this.request) return;
      if (this.view === "tasks" && this.current.focus && data.groups[0])
        this.$("task-select").selectedOptions[0].textContent =
          data.groups[0].name;
      if (this.view === "tasks") {
        const active = outlineHost.contains(document.activeElement)
          ? document.activeElement.dataset.outlinePlan
          : "";
        outlineHost.replaceChildren(this.planOutline(outline, { selected: task }));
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
  button(title, action, className = "record-link") {
    const b = this.node("button", title, className);
    b.type = "button";
    b.addEventListener("click", (e) => {
      e.stopPropagation();
      action();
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
  planOutline(outline, { selected = "", showCount = false } = {}) {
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
          break;
        }
      }
      for (const parent of item.parents) {
        if (!records.has(parent) || parent === item.id) continue;
        if (!children.has(parent)) children.set(parent, []);
        children.get(parent).push(item.id);
      }
    }
    const rootIds = [...records.keys()].filter((id) => !parentOf.has(id));
    const pendingChildren = [];
    const appendPlan = (container, id, { nested = false, linked = false } = {}) => {
      const item = records.get(id);
      const entry = this.node(nested ? "li" : "div", undefined, "plan-outline-entry");
      entry.dataset.planEntry = id;
      const line = this.node("div", undefined, "plan-outline-line");
      const button = this.button(item.name, () => {
        if (this.view !== "tasks" || !item.matches) {
          this.select("tasks", id);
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
      const hasKids = !linked && children.has(id);
      if (hasKids) {
        const toggle = this.node("button", "▾", "plan-tree-toggle");
        toggle.type = "button";
        toggle.setAttribute("aria-expanded", "true");
        toggle.setAttribute("aria-label", `${item.name} 하위 Plan 접기/펼치기`);
        toggle.addEventListener("click", () => {
          const open = toggle.getAttribute("aria-expanded") === "true";
          toggle.setAttribute("aria-expanded", String(!open));
          toggle.textContent = open ? "▸" : "▾";
          entry.classList.toggle("is-collapsed", open);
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
      if (!item.matches) {
        const files = item.file_names?.join(" · ");
        line.append(this.node("span", [this.copy("ancestor"), files].filter(Boolean).join(" · "), "plan-context"));
      }
      if (linked) line.append(this.node("span", this.copy("shared_child"), "plan-context"));
      if (item.parents.some((parent) => parent === id || !records.has(parent)))
        line.append(this.node("span", this.copy("unavailable_parent"), "plan-context"));
      entry.append(line);
      container.append(entry);
      if (!linked && children.has(id)) pendingChildren.push([entry, id]);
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
            appendPlan(list, id, { nested: true, linked: parentOf.get(id) !== parent });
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
    const label = this.node("label", this.copy("comparison_choice"));
    const select = this.node("select");
    for (const [index, relation] of relations.entries())
      select.add(
        new Option(
          `${this.label("plan_relations", relation.type)} · ${relation.name}`,
          String(index),
        ),
      );
    const comparisons = (this.state.comparisons ||= {});
    const saved = String(comparisons[group.id] ?? "").replace(/^(depends_on|dependent):/, "related:");
    const remembered = relations.findIndex(
      (relation) => `${relation.type}:${relation.id}` === saved,
    );
    if (remembered >= 0) select.value = String(remembered);
    label.append(select);
    const content = this.node("div");
    side.append(
      label,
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
      const relation = relations[Number(select.value)];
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
    select.addEventListener("change", () => {
      const relation = relations[Number(select.value)];
      comparisons[group.id] = `${relation.type}:${relation.id}`;
      this.save();
      show();
    });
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
    identity.append(h);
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
        body.append(this.field(spec.label, val, { emptyLabel: "비어 있음", format: this.fieldFormat(spec, key) }));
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
    const value = this.value(group, spec);
    switch (spec.format) {
      case "detail":
        return group.id ? this.detailButton(value, this.view, group.id) : this.node("span", value);
      case "refs":
        return this.refs(Array.isArray(value) ? value : value ? [value] : [], spec.view);
      case "outline":
        return value ? this.planOutline(value, { showCount: true }) : this.refs(group[spec.fallback], spec.view);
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
    const columns = this.layout(this.view, "columns");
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
