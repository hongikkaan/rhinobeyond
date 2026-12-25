const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { mkdirSync, mkdtempSync, rmSync } = require("node:fs");
const path = require("node:path");
const { createInterface } = require("node:readline");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");

const repo = path.resolve(__dirname, "../../..");

async function checkJourney(page, { url, plan, phase }) {
  page.setDefaultTimeout(8_000);
  await page.goto(url);
  const tabs = page.getByRole("navigation", { name: "조회 대상" });
  const taskTab = tabs.getByRole("button", { name: /Plan$/ });
  await taskTab.click();

  const phasePicker = page.getByRole("combobox", { name: "Phase", exact: true });
  if (!(await phasePicker.isVisible())) await page.locator("#task-filters > summary").click();
  await phasePicker.selectOption(phase);
  const taskPicker = page.getByRole("combobox", { name: "Plan 선택" });
  await taskPicker.selectOption(plan);
  const card = page.locator(`[data-task-group="${plan}"] > .task-card`);
  await card.getByText("새 입구 검토", { exact: true }).waitFor();
  await card.getByText("기존 입구 폭 1200mm", { exact: true }).waitFor();
  await card.getByText("새 입구 확장", { exact: true }).waitFor();
  await card.getByText("배정 파일 · Lobby.3dm", { exact: true }).waitFor();
  await card.getByText("Scene·Holon 맥락 · Courtyard.3dm", { exact: true }).waitFor();
  await card.getByText("named view: Entrance", { exact: true }).waitFor();
  await card.getByText("layout: A-101", { exact: true }).waitFor();
  assert.equal(await card.getByText("현재 버전 추가 항목", { exact: true }).count(), 0);

  const planDetails = card.getByRole("region", { name: "Plan 상세" });
  await planDetails.getByText(plan, { exact: true }).waitFor();
  const review = planDetails.getByRole("link", { name: "https://example.com/entrance" });
  await review.waitFor();
  assert.equal(await review.getAttribute("href"), "https://example.com/entrance");
  assert.equal(await planDetails.getByRole("heading", { name: "status", exact: true }).count(), 0);
  assert.equal(await planDetails.getByRole("heading", { name: "snapshot_json", exact: true }).count(), 0);

  const comparison = page.locator(".adjacent-tasks");
  const comparisonPicker = comparison.getByRole("combobox", { name: /연결된 Plan 나란히 읽기/ });
  if (!(await comparisonPicker.isVisible())) {
    await comparison.getByText("연결된 Plan 비교", { exact: true }).click();
  }
  await comparison.getByRole("heading", { name: "안뜰 검토", exact: true }).waitFor();
  await comparison.getByText("안뜰을 검토한다.", { exact: true }).waitFor();
  assert.equal(await comparison.getByRole("link", { name: "https://example.com/entrance" }).count(), 0);

  await tabs.locator('[data-view="files"]').click();
  for (const [name, relation] of [["Lobby.3dm", "직접 배정"], ["Courtyard.3dm", "Scene·Holon 맥락"]]) {
    const row = page.getByRole("row").filter({ has: page.getByRole("button", { name, exact: true }) });
    await row.locator(`[data-plan-entry="${plan}"]`).getByText(relation, { exact: true }).waitFor();
  }

  await tabs.getByRole("button", { name: /Scene 조회$/ }).click();
  await taskTab.click();
  await page.reload();
  await card.getByText("새 입구 검토", { exact: true }).waitFor();
  assert.equal(await phasePicker.inputValue(), phase);
  assert.equal(await taskPicker.inputValue(), plan);

  await card.getByRole("button", { name: "이전 버전" }).click();
  await card.getByText("기존 입구 검토", { exact: true }).waitFor();
  await card.getByText("기존 입구 유지", { exact: true }).waitFor();
  await card.getByText("현재 연결된 Phase · 파일", { exact: true }).waitFor();
  assert.equal(await card.getByText("새 입구 검토", { exact: true }).count(), 0);
  assert.equal(await review.count(), 0);

  await card.getByRole("button", { name: /Plan 상세/ }).click();
  const detail = page.getByRole("dialog");
  await detail.getByText("drawings/old.pdf", { exact: true }).waitFor();
  await page.keyboard.press("Escape");
  await detail.waitFor({ state: "hidden" });
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
}

async function checkPlanTree(page) {
  await page.setViewportSize({ width: 480, height: 760 });
  await page.evaluate(() => {
    const items = [
      ["a", "공용 그리드 모듈 정합", [], 1],
      ["b", "유닛 배치 확정", [], 8],
      ["c", "01 · 학교에서 1F Grand Stair로 들어가는 진입부", ["b"], 9],
      ["d", "02 · 중간참–B1 연결과 어린이 도착 공간", ["b"], 1],
    ].map(([id, name, parents, version_no]) => ({
      id, name, parents, version_no, matches: true, status: "pending", file_relation: "assigned",
    }));
    items[3].previous = { id: "c", name: items[2].name };
    document.body.replaceChildren(explorer.planOutline({ items }, { selected: "b" }));
  });
  const tree = page.locator(".plan-outline");
  const title = id => tree.locator(`[data-outline-plan="${id}"]`);
  assert.equal((await title("a").boundingBox()).x, (await title("b").boundingBox()).x);
  assert((await title("c").boundingBox()).x > (await title("b").boundingBox()).x);
  assert.equal(await tree.getByText("V8", { exact: true }).count(), 1);
  assert(!(await tree.innerText()).includes("직전 Plan"));
  assert(await tree.evaluate(el => el.scrollWidth <= el.clientWidth));
  const toggle = tree.getByRole("button", { name: /접기/ });
  await toggle.click();
  assert(await title("c").isHidden());
  await toggle.click();
  assert(await title("c").isVisible());
}

async function checkDisplay(page, { url, plan }) {
  page.setDefaultTimeout(8_000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error));
  await page.goto(url);
  const navigate = (view) => page.locator(`[data-view="${view}"]`).click();
  const results = page.locator("#domain-results");
  const dialog = page.getByRole("dialog");
  const field = (parent, label) => parent.getByRole("heading", { name: label, exact: true }).locator("..");
  const literal = '<b data-display-probe>literal</b>';

  for (const [view, title, label] of [
    ["files", "Lobby.3dm", "File evidence"],
    ["scenes", "로비 입구", "Scene evidence"],
    ["holons", "Entry wall", "Holon evidence"],
    ["phases", "기본 설계", "Phase evidence"],
  ]) {
    await navigate(view);
    if (page.viewportSize().width > 900) {
      await results.getByRole("columnheader", { name: label, exact: true }).waitFor();
    }
    const record = results.getByRole("button", { name: title, exact: true });
    const row = results.locator("tbody tr").filter({ has: page.getByRole("button", { name: title, exact: true }) });
    await row.locator(`[data-label="${label}"]`).getByText(literal, { exact: true }).waitFor();
    if (view === "files") await row.getByText("Assignment evidence", { exact: true }).waitFor();
    await record.click();
    await field(dialog, label + " detail").getByText(literal, { exact: true }).waitFor();
    assert.equal(await page.locator("[data-display-probe]").count(), 0);
    assert.equal(await dialog.getByText("Keep private", { exact: true }).count(), 0);
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
  }
  await results.getByRole("button", { name: "입구 설계", exact: true }).click();
  const card = page.locator(`[data-task-group="${plan}"] > .task-card`);
  const versionEvidence = field(card, "Version list evidence");
  const revision = card.locator(".task-meta").getByText(/^Revision evidence \d+$/);
  await revision.waitFor();
  await card.getByText("Next evidence", { exact: true }).waitFor();
  const status = card.locator(".task-meta").getByText("Status evidence", { exact: true });
  assert.equal(await status.evaluate((badge) => getComputedStyle(badge).backgroundColor), "rgb(228, 238, 245)");
  await field(card, "Goal (설계 방향)").getByText("입구의 동선과 개구부를 검토한다.", { exact: true }).waitFor();
  await field(card, "Feedback").getByText("새 입구 검토", { exact: true }).waitFor();
  await field(card, "plan_evidence").getByText("Live plan only", { exact: true }).waitFor();
  await versionEvidence.getByRole("listitem").getByText("Live version only", { exact: true }).waitFor();
  const versionPicker = card.getByRole("combobox", { name: "조회할 버전" });
  assert.equal(await versionPicker.locator("option:checked").textContent(), "Ver 2 · 현재");
  await versionPicker.selectOption("1");
  await field(card, "Feedback").getByText("기존 입구 검토", { exact: true }).waitFor();
  await versionEvidence.getByRole("listitem").getByText("Saved version only", { exact: true }).waitFor();
  assert.equal(await card.getByText("Live plan only", { exact: true }).count(), 0);
  assert.deepEqual(errors, []);
}

async function main(fixtureName, check, report) {
  const data = path.join(repo, "data");
  mkdirSync(data, { recursive: true });
  const scratch = mkdtempSync(path.join(data, "dashboard-"));
  const python = process.env.DASHBOARD_TEST_PYTHON ||
    path.join(repo, "data", "development", ".venv", "Scripts", "python.exe");
  const fixture = spawn(python, [
    "-B", "-X", "utf8", path.join(__dirname, fixtureName), path.join(scratch, "design.sqlite3"),
  ], {
    stdio: ["pipe", "pipe", "inherit"],
    env: { ...process.env, PYTHONPATH: [path.resolve(__dirname, ".."), process.env.PYTHONPATH]
      .filter(Boolean).join(path.delimiter) },
  });
  const closed = once(fixture, "close");
  const lines = createInterface({ input: fixture.stdout });
  let browser;
  try {
    const [line] = await Promise.race([
      once(lines, "line", { signal: AbortSignal.timeout(15_000) }),
      closed.then(([code]) => { throw new Error(`Dashboard fixture exited with code ${code}`); }),
    ]);
    browser = await chromium.launchPersistentContext(path.join(scratch, "profile"), {
      channel: "chrome", viewport: { width: 360, height: 760 },
    });
    const sample = JSON.parse(line);
    await check(browser.pages()[0], sample);
    const wide = await browser.newPage();
    await wide.setViewportSize({ width: 1280, height: 900 });
    await check(wide, sample);
    if (check === checkJourney) await checkPlanTree(wide);
  } finally {
    if (!fixture.stdin.destroyed) {
      fixture.stdin.end();
    }
    const results = await Promise.allSettled([browser?.close(), closed]);
    lines.close();
    rmSync(scratch, { recursive: true, force: true });
    for (const result of results) {
      if (result.status === "rejected") {
        throw result.reason;
      }
    }
    assert.equal((await closed)[0], 0);
  }
  console.log(report);
}

main("dashboard_sample.py", checkJourney, "Dashboard Plan/Version journey passed at 360px and 1280px, Plan tree at 480px.")
  .then(() => main("dashboard_display_sample.py", checkDisplay,
    "Dashboard display definitions and stored values passed at 360px and 1280px."))
  .catch((error) => { console.error(error); process.exitCode = 1; });
