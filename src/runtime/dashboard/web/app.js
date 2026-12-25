"use strict";
const $ = (id) => document.getElementById(id);
const node = (tag, text, className) => {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  if (className) result.className = className;
  return result;
};
const launch = document.querySelector('meta[name="dashboard-token"]');
const channelId = document.querySelector('meta[name="dashboard-channel"]')?.content;
const tokenKey = channelId ? "dashboard-token:" + channelId : "dashboard-token";
let token = launch?.content || location.hash.slice(1) || sessionStorage.getItem(tokenKey) || "";
launch?.remove();
history.replaceState(null, "", location.pathname + location.search);

// Only standalone windows in the same origin and browser profile can join.
const tabs = channelId && window.BroadcastChannel
  ? new BroadcastChannel("dashboard:" + channelId)
  : null;

async function startDashboard() {
  if (!token && tabs) {
    token = await new Promise((resolve) => {
      // The launcher may still be loading its first schema.
      const retry = setTimeout(() => tabs.postMessage("request-token"), 750);
      const timeout = setTimeout(() => resolve(""), 2000);
      tabs.onmessage = ({ data }) => {
        if (typeof data?.token !== "string") return;
        clearTimeout(retry);
        clearTimeout(timeout);
        resolve(data.token);
      };
      tabs.postMessage("request-token");
    });
    tabs.onmessage = null;
  }
  await loadSchema();
}
async function api(path, body) {
  const response = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      "X-Dashboard-Token": token,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "조회하지 못했습니다.");
  return result;
}
function message(text = "", error = false) {
  $("message").textContent = text;
  $("message").hidden = !text;
  $("message").classList.toggle("error", error);
}
const explorer = new DomainExplorer({ api, node, notify: message });
let loading = false;
async function loadSchema(pick = false) {
  if (loading) return;
  loading = true;
  $("open-button").disabled = $("refresh").disabled = true;
  try {
    const schema = await api(
      pick ? "/api/pick" : "/api/schema",
      pick ? {} : undefined,
    );
    if (schema.cancelled) return;
    // Share only credentials accepted by this server.
    sessionStorage.setItem(tokenKey, token);
    if (tabs) {
      tabs.onmessage = ({ data }) => {
        if (data === "request-token") tabs.postMessage({ token });
      };
    }
    message();
    $("database-name").textContent = schema.name || "DB를 선택하세요";
    $("database-name").title = schema.path || "";
    $("database-meta").textContent = schema.name
      ? `${schema.name} · ${schema.path}`
      : "로컬 읽기 전용";
    await explorer.setSchema(schema);
  } catch (error) {
    message(error.message, true);
  } finally {
    loading = false;
    $("open-button").disabled = false;
    $("refresh").disabled = !explorer.schema?.name;
  }
}
$("open-button").addEventListener("click", () => loadSchema(true));
$("refresh").addEventListener("click", () => loadSchema());
$("close-detail").addEventListener("click", () => $("detail").close());
$("detail").addEventListener("click", (event) => {
  const rect = $("detail").getBoundingClientRect();
  if (
    event.target === $("detail") &&
    (event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom)
  )
    $("detail").close();
});
startDashboard();
