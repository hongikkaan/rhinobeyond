"use strict";
const $ = (id) => document.getElementById(id);
const node = (tag, text, className) => {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  if (className) result.className = className;
  return result;
};
const channelId = document.querySelector('meta[name="dashboard-channel"]')?.content;
const tokenKey = channelId ? "dashboard-token:" + channelId : "dashboard-token";
function readLaunchToken() {
  const launch = document.querySelector('meta[name="dashboard-token"]');
  const fragment = location.hash.slice(1);
  history.replaceState(null, "", location.pathname + location.search);
  launch?.remove();
  return launch?.content || fragment || sessionStorage.getItem(tokenKey) || "";
}
let token = readLaunchToken();

// Only standalone windows in the same origin and browser profile can join.
const tabs = channelId && window.BroadcastChannel
  ? new BroadcastChannel("dashboard:" + channelId)
  : null;

let authenticated = false;
let retryTimer;

function startDashboard() {
  if (token || !tabs) return loadSchema();
  $("open-button").disabled = true;
  tabs.postMessage("request-token");
  // Probe the server if no peer answers. Keep listening after a 403.
  retryTimer = setTimeout(() => loadSchema(), 1500);
}

if (tabs) {
  tabs.onmessage = ({ data }) => {
    if (authenticated && data === "request-token") tabs.postMessage({ token });
    if (token) return;
    if (data === "ready") tabs.postMessage("request-token");
    if (typeof data?.token === "string" && data.token) {
      clearTimeout(retryTimer);
      token = data.token;
      if (!loading) loadSchema();
    }
  };
}

async function api(path, body) {
  const probing = !token;
  const response = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      "X-Dashboard-Token": token,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  }).catch(() => {
    throw new Error("대시보드 서버에 연결할 수 없습니다. 실행기가 켜져 있는지 확인한 뒤 새로고침하세요.");
  });
  const result = await response.json();
  if (response.status === 403 && result.error_code === "dashboard_auth" && channelId && !probing) {
    authenticated = false;
    sessionStorage.removeItem(tokenKey);
    token = "";
    $("open-button").disabled = true;
    $("refresh").disabled = false;
    throw new Error("현재 서버에서 이 탭의 인증이 만료되었습니다. 새로고침을 눌러 다시 연결하세요.");
  }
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
  const probing = !token;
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
    if (!authenticated) {
      authenticated = true;
      tabs?.postMessage("ready");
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
    $("open-button").disabled = !authenticated;
    $("refresh").disabled = false;
    // A peer may have answered while the unauthenticated probe was in flight.
    if (probing && token) loadSchema();
  }
}
$("open-button").addEventListener("click", () => loadSchema(true));
$("refresh").addEventListener("click", () => {
  if (channelId && !token) return location.replace(location.pathname + location.search);
  loadSchema();
});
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
