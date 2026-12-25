const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { mkdirSync, mkdtempSync, rmSync } = require("node:fs");
const path = require("node:path");
const { createInterface } = require("node:readline");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");

const repo = path.resolve(__dirname, "../../..");

async function checkJourney(page, { url, plan, step, phase }) {
  page.setDefaultTimeout(8_000);
  await page.goto(url);
  const tabs = page.getByRole("navigation", { name: "조회 대상" });
  const taskTab = tabs.getByRole("button", { name: /Task$/ });
  await taskTab.click();

  const phasePicker = page.getByRole("combobox", { name: "Phase", exact: true });
  if (!(await phasePicker.isVisible())) await page.locator("#task-filters > summary").click();
  await phasePicker.selectOption(phase);
  const taskPicker = page.getByRole("combobox", { name: "Task 선택" });
  await taskPicker.selectOption(plan);
  const card = page.locator(`[data-task-group="${plan}"] > .task-card`);
  await card.getByText("새 입구 검토", { exact: true }).waitFor();
  await card.getByText("배정 파일 · Lobby.3dm", { exact: true }).waitFor();
  await card.getByText("Scene·Holon 맥락 · Courtyard.3dm", { exact: true }).waitFor();
  const currentStep = card.locator(`[data-step-id="${step}"]`);
  await currentStep.locator("summary").click();
  await currentStep.getByRole("heading", { name: "input_refs", exact: true }).waitFor();
  await currentStep.getByText("named view: Entrance", { exact: true }).waitFor();
  await currentStep.getByText("layout: A-101", { exact: true }).waitFor();
  assert.equal(await currentStep.getByText("현재 회차 추가 항목", { exact: true }).count(), 0);
  assert.equal(await currentStep.getByRole("heading", { name: /refs_json/ }).count(), 0);
  await currentStep.locator("summary").click();
  const planDetails = card.getByRole("region", { name: "Plan 상세" });
  await planDetails.getByText(plan, { exact: true }).waitFor();
  const review = planDetails.getByRole("link", { name: "https://example.com/entrance" });
  await review.waitFor();
  assert.equal(await review.getAttribute("href"), "https://example.com/entrance");
  assert.equal(await planDetails.getByRole("heading", { name: "status", exact: true }).count(), 0);
  assert.equal(await planDetails.getByRole("heading", { name: "snapshot_json", exact: true }).count(), 0);
  await planDetails.getByRole("heading", { name: "artifact_refs", exact: true })
    .locator("..").getByText("없음", { exact: true }).waitFor();
  await planDetails.getByRole("heading", { name: "artifact_dir", exact: true })
    .locator("..").getByText("비어 있음", { exact: true }).waitFor();
  await card.getByRole("heading", { name: "입구 설계", exact: true }).click();
  assert.equal(await page.getByRole("dialog").count(), 0);
  assert.equal(await card.getByText("새 입구 검토", { exact: true }).count(), 1);

  const comparison = page.locator(".adjacent-tasks");
  const comparisonPicker = comparison.getByRole("combobox", { name: /연결된 Task 나란히 읽기/ });
  if (!(await comparisonPicker.isVisible())) {
    await comparison.getByText("연결된 Plan 비교", { exact: true }).click();
  }
  await comparison.getByRole("heading", { name: "안뜰 검토", exact: true }).waitFor();
  await comparison.getByRole("region", { name: "Plan 상세" }).getByText("안뜰을 검토한다.", { exact: true }).waitFor();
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

  await card.getByRole("button", { name: "이전 회차" }).click();
  await card.getByText("기존 입구 검토", { exact: true }).waitFor();
  await card.getByText("현재 연결된 Phase · 파일", { exact: true }).waitFor();
  await planDetails.getByText(plan, { exact: true }).waitFor();
  await planDetails.getByRole("heading", { name: "loop_created_at", exact: true })
    .locator("..").getByText("미기록", { exact: true }).waitFor();
  assert.equal(await card.getByText("새 입구 검토", { exact: true }).count(), 0);
  assert.equal(await review.count(), 0);
  const panel = card.locator(`[data-step-id="${step}"]`);
  await panel.locator("summary").click();
  await panel.getByRole("button", { name: /Step 전체 기록/ }).click();
  const detail = page.getByRole("dialog");
  await detail.getByText("drawings/old.pdf", { exact: true }).waitFor();
  await page.keyboard.press("Escape");
  await detail.waitFor({ state: "hidden" });
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));

  await card.getByRole("button", { name: "이전 회차" }).click();
  await card.getByText(/일부 기록 · 이 회차/).waitFor();
  assert.equal(await planDetails.getByRole("heading", { name: "goal", exact: true }).count(), 0);
  assert.equal(await planDetails.getByRole("heading", { name: "feedback", exact: true }).count(), 0);
  assert.equal(await review.count(), 0);

  await card.getByRole("button", { name: "안뜰 검토", exact: true }).click();
  const related = page.locator("[data-task-group] > .task-card");
  await related.getByRole("heading", { name: "안뜰 검토", exact: true }).waitFor();
  const relatedDetails = related.getByRole("region", { name: "Plan 상세" });
  const relatedId = await taskPicker.inputValue();
  assert.notEqual(relatedId, plan);
  await relatedDetails.getByRole("heading", { name: "plan_id", exact: true })
    .locator("..").getByText(relatedId, { exact: true }).waitFor();
  assert.equal(await detail.count(), 0);
}

async function checkDisplay(page, { url, legacyUrl, plan, step, phase }) {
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
  // Phase's navigation reference must still open the exact stored Plan.
  await results.getByRole("button", { name: "입구 설계", exact: true }).click();
  const card = page.locator(`[data-task-group="${plan}"] > .task-card`);
  const details = card.getByRole("region", { name: "Plan 상세" });
  const goal = field(details, "Plan goal evidence");
  const feedback = field(details, "Loop feedback evidence");
  const loopEvidence = field(details, "Loop list evidence");
  const revision = card.locator(".task-meta").getByText(/^Revision evidence \d+$/);
  await revision.waitFor();
  await card.getByText("Next evidence", { exact: true }).waitFor();
  const status = card.locator(".task-meta").getByText("Status evidence", { exact: true });
  assert.equal(await status.evaluate((badge) => getComputedStyle(badge).backgroundColor), "rgb(228, 238, 245)");
  await goal.getByText("입구의 동선과 개구부를 검토한다.", { exact: true }).waitFor();
  await feedback.getByText("새 입구 검토", { exact: true }).waitFor();
  await field(details, "plan_evidence").getByText("Live plan only", { exact: true }).waitFor();
  await loopEvidence.getByRole("listitem").getByText("Live loop only", { exact: true }).waitFor();
  const loop = card.getByRole("combobox", { name: "조회할 회차" });
  assert.equal(await loop.locator("option:checked").textContent(), "Cycle 2 · 현재");
  const liveRevision = await revision.textContent();
  const panel = card.locator(`[data-step-id="${step}"]`);
  await panel.locator("summary").click();
  await field(panel, "Step evidence").getByText("Live step only", { exact: true }).waitFor();
  await field(panel, "output_refs").locator("li").getByText("file: drawings/new.pdf", { exact: true }).waitFor();
  await loop.selectOption("1");
  await feedback.getByText("기존 입구 검토", { exact: true }).waitFor();
  await goal.getByText("입구의 동선과 개구부를 검토한다.", { exact: true }).waitFor();
  assert.equal(await card.getByText("Live plan only", { exact: true }).count(), 0);
  assert.equal(await loopEvidence.count(), 0);
  await panel.locator("summary").click();
  await field(panel, "Step evidence").getByText("Saved step only", { exact: true }).waitFor();
  await panel.getByRole("button", { name: /Step 전체 기록/ }).click();
  await dialog.getByText("Cycle 1", { exact: true }).waitFor();
  await field(dialog, "Step evidence").getByText("Saved step only", { exact: true }).waitFor();
  await field(dialog, "depends_on").locator("li").getByText("saved-predecessor", { exact: true }).waitFor();
  await field(dialog, "output_refs").locator("li").getByText("drawings/old.pdf", { exact: true }).waitFor();
  assert.equal(await dialog.getByText("Keep private", { exact: true }).count(), 0);
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "hidden" });

  await loop.selectOption("0");
  await card.getByText(/일부 기록 · 이 회차/).waitFor();
  assert.equal(await goal.count(), 0);
  assert.equal(await feedback.count(), 0);

  await navigate("steps");
  const filter = page.getByRole("combobox", { name: "Phase filter evidence", exact: true });
  if (!(await filter.isVisible())) await page.locator("#task-filters > summary").click();
  assert.equal(await filter.locator("option:checked").textContent(), "Any phase evidence");
  await filter.selectOption(phase);
  const standalone = results.locator(`[data-step-id="${step}"]`);
  await standalone.locator("summary").click();
  await field(standalone, "Step evidence").getByText("Live step only", { exact: true }).waitFor();
  await standalone.getByRole("button", { name: /Step 전체 기록/ }).click();
  await field(dialog, "Step evidence").getByText("Live step only", { exact: true }).waitFor();
  await dialog.getByText(`Task · 입구 설계 | ${liveRevision}`, { exact: true }).waitFor();
  assert.equal(await dialog.getByText("Not Loop evidence", { exact: true }).count(), 0);
  assert.equal(await dialog.getByText("Keep private", { exact: true }).count(), 0);

  await page.goto(legacyUrl);
  await results.getByRole("heading", { name: "Old plan", exact: true }).waitFor();
  assert.equal(await page.locator('[data-view="files"]').isDisabled(), true);
  await navigate("steps");
  const old = results.locator('[data-step-id="old-step"]');
  await old.locator("summary").click();
  await field(old, "Step evidence").getByText("미기록", { exact: true }).waitFor();
  await field(old, "input_refs").getByText("unparsed legacy text", { exact: true }).waitFor();
  await old.getByRole("button", { name: /Step 전체 기록/ }).click();
  await field(dialog, "output_refs").getByRole("link", { name: "https://example.com/legacy.pdf" }).waitFor();
  await dialog.getByText("Task · Old plan | Revision evidence 미기록", { exact: true }).waitFor();
  assert.equal(await dialog.getByRole("heading", { name: "Step evidence", exact: true }).count(), 0);
  assert.equal(await dialog.getByText("Keep private", { exact: true }).count(), 0);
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

main("dashboard_sample.py", checkJourney, "Dashboard Plan/Loop journey passed at 360px and 1280px.")
  .then(() => main("dashboard_display_sample.py", checkDisplay,
    "Dashboard display definitions, stored values and legacy DB passed at 360px and 1280px."))
  .catch((error) => { console.error(error); process.exitCode = 1; });
