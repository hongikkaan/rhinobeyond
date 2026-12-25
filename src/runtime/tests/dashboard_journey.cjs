const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { mkdirSync, mkdtempSync, rmSync } = require("node:fs");
const path = require("node:path");
const { createInterface } = require("node:readline");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");

const repo = path.resolve(__dirname, "../../..");

async function checkJourney(page, { url, plan, phase, launch }) {
  page.setDefaultTimeout(8_000);
  await page.goto(launch || url);
  if (launch) {
    await page.locator(".status-row").first().waitFor();
    assert.equal(page.url(), new URL(url).origin + "/");
    await page.reload();
  }
  const tabs = page.getByRole("navigation", { name: "조회 대상" });
  const taskTab = tabs.getByRole("button", { name: /Plan$/ });
  const statusTab = tabs.locator('[data-view="status"]');
  const rows = page.locator(".status-row");
  await rows.first().waitFor();
  assert.equal(await statusTab.getAttribute("aria-pressed"), "true");
  assert.equal(await rows.count(), 2);
  assert.equal(await page.locator(".status-row[open]").count(), 0);
  await rows.getByText("안뜰 작업", { exact: true }).waitFor();
  await rows.getByText("입구 설계", { exact: true }).waitFor();
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  const pdf = rows.locator("summary .artifact-link", { hasText: "로비_01.pdf" });
  await pdf.click();
  await page.getByRole("status").filter({ hasText: "로비_01.pdf" }).first().waitFor();
  const pdfPath = await page.evaluate(() => navigator.clipboard.readText());
  assert.ok(path.isAbsolute(pdfPath) && pdfPath.endsWith(path.join("produced", "로비_01.pdf")));
  assert.equal(await page.locator(".status-row[open]").count(), 0);
  await pdf.click({ modifiers: ["Control"] });
  await page.locator("#message.error").filter({ hasText: "존재하지 않습니다" }).waitFor();
  const lobby = rows.filter({ hasText: "Lobby.3dm" });
  await lobby.locator(".status-badge").click();
  await page.getByText("로비 메모").waitFor();
  const fields = lobby.locator(".status-fields");
  const note = fields.locator("dt:has-text('작업 메모') + dd");
  assert.equal(await note.locator("strong").innerText(), "로비 메모");
  await note.getByRole("button", { name: plan, exact: true }).waitFor();
  assert.equal(await fields.locator("dt:has-text('최근 제출 PDF') + dd").innerText(), "로비_01.pdf");
  const folder = fields.locator("dt:has-text('제출 폴더') + dd button");
  assert.equal(await folder.innerText(), ".almond/produced/");
  await folder.click();
  await page.locator("#message").filter({ hasText: /produced$/ }).waitFor();
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), path.dirname(pdfPath));
  await page.getByRole("button", { name: "제출 완료 1" }).click();
  await page.locator("#refresh").click();
  await page.locator("#refresh:enabled").waitFor();
  assert.equal(await page.locator(".status-row:visible").count(), 1);
  assert.ok(await page.getByText("로비 메모").isVisible());
  await page.getByRole("button", { name: "전체 2", exact: true }).click();
  const rounds = rows.locator(".progress-round");
  await rounds.first().locator(".progress-wrapper strong", { hasText: "입구 검토 지시" }).waitFor();
  assert.equal(await rounds.count(), 2);
  assert.equal(await rounds.first().innerText(), "Wrapper\n입구 검토 지시\n도면 전달\nCLI\n폭 확인\n높이 미확인");
  assert.equal(await rounds.last().innerText(), "Wrapper\n높이 재검토 지시");
  assert.equal(await rows.locator("dt").getByText("progress").count(), 0);
  const bounds = await rounds.first().boundingBox();
  for (const [role, offset] of [["wrapper", 0], ["cli", 0.3]]) {
    const box = await rounds.first().locator(".progress-" + role).boundingBox();
    assert.ok(Math.abs(box.width - bounds.width * 0.7) < 1);
    assert.ok(Math.abs(box.x - bounds.x - bounds.width * offset) < 1);
  }
  assert.equal(await page.getByText("안뜰 메모").isVisible(), false);
  const empty = rows.filter({ hasText: "안뜰 메모" });
  await empty.locator(".status-badge").click();
  assert.equal(await empty.locator(".status-progress").innerText(), "");
  for (const body of await rows.locator(".status-body").all()) {
    const area = await body.boundingBox();
    const history = await body.locator(".status-progress").boundingBox();
    assert.ok(history.height > 0);
    if (page.viewportSize().width > 800) {
      assert.ok(Math.abs(history.x - area.x - area.width * 0.3) < 1);
      assert.ok(Math.abs(history.width - area.width * 0.7) < 1);
    } else {
      assert.equal(history.width, area.width);
      assert.ok(history.y > area.y);
    }
  }
  await empty.locator(".status-badge").click();
  await page.getByRole("button", { name: "AGY 작업 중 1" }).click();
  assert.equal(await page.locator(".status-row:visible").count(), 1);
  await page.getByRole("button", { name: "전체 2", exact: true }).click();
  await taskTab.click();

  const file = page.locator("#filter-file");
  await page.getByText("파일을 선택하면 해당 파일의 Plan을 열 수 있습니다.").waitFor();
  assert.equal(await page.locator(".task-card").count(), 0);
  await file.selectOption("Courtyard.3dm");
  await page.locator("#task-select:enabled").waitFor();
  assert.deepEqual(await page.locator("#task-select option").allTextContents(), ["안뜰 검토"]);
  assert.equal(await page.locator('[data-outline-plan="' + plan + '"]').count(), 0);
  await statusTab.click();
  const beforeFileClick = await page.evaluate(() => navigator.clipboard.readText());
  await lobby.locator("summary").getByRole("button", { name: /Lobby\.3dm$/ }).click();
  await page.locator('[data-task-group="' + plan + '"]').waitFor();
  assert.equal(await taskTab.getAttribute("aria-pressed"), "true");
  assert.equal(await file.inputValue(), "Lobby.3dm");
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), beforeFileClick);
  assert.equal(await page.locator("#task-select option").first().getAttribute("value"), plan);
  assert.equal(await page.locator("#task-outline [aria-current=true]").getAttribute("data-outline-plan"), plan);
  assert.equal(await page.locator("#task-select").inputValue(), plan);
  assert.equal(await page.locator("#task-select option").count(), 2);
  await statusTab.click();
  assert.equal(await page.locator("#status-source").textContent(), ".orchestrate/state.json");
  assert.equal(page.url(), new URL(url).origin + "/");
  await lobby.locator("summary").getByRole("button", { name: "입구 설계", exact: true }).click();
  await page.locator("#project-status").waitFor({ state: "hidden" });
  assert.equal(await file.inputValue(), "Lobby.3dm");
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.locator(".task-group > .task-card .plan-id").first().click();
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), plan);
  const directory = page.locator(".task-group > .task-card .artifact-link").filter({ hasText: ".almond/produced" }).first();
  await page.locator(".task-group > .task-card summary").filter({ hasText: "Input Refs" }).click();
  await directory.click();
  await page.getByRole("status").filter({ hasText: "produced" }).first().waitFor();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  assert.equal(path.basename(copied), "produced");
  assert(!copied.includes('"'));
  if (process.env.DASHBOARD_SCREENSHOTS) {
    await statusTab.click();
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: path.join(repo, "data", "status-pdf-" + page.viewportSize().width + ".png") });
    await taskTab.click();
  }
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
  for (const label of ["Input Refs", "Output Refs", "Plan 상세"]) {
    const summary = card.locator("summary").filter({ hasText: label });
    assert.equal(await summary.evaluate(el => el.parentElement.open), false);
    await summary.click();
  }
  await card.getByText("named view: Entrance", { exact: true }).waitFor();
  await card.getByText("layout: A-101", { exact: true }).waitFor();
  assert.equal(await card.getByText("현재 버전 추가 항목", { exact: true }).count(), 0);

  const planDetails = card.locator("details").filter({ hasText: "Plan 상세" });
  await planDetails.getByText(plan, { exact: true }).waitFor();
  const review = planDetails.getByRole("link", { name: "https://example.com/entrance" });
  await review.waitFor();
  assert.equal(await review.getAttribute("href"), "https://example.com/entrance");
  assert.equal(await planDetails.getByRole("heading", { name: "status", exact: true }).count(), 0);
  assert.equal(await planDetails.getByRole("heading", { name: "snapshot_json", exact: true }).count(), 0);

  const comparison = page.locator(".adjacent-tasks");
  const comparisonPicker = comparison.locator(".comparison-grid select");
  const checkComparison = async () => {
    assert.equal(await comparison.evaluate(el => el.open), false);
    await comparison.locator(":scope > summary").click();
    assert.deepEqual(await comparisonPicker.evaluateAll(items => items.map(item => item.value)), Array(6).fill(""));
    assert.equal(await comparison.locator(".task-card").count(), 0);
  };
  await checkComparison();
  assert.equal(await comparisonPicker.count(), 6);
  const boxes = await comparisonPicker.evaluateAll(items => items.map(item => item.getBoundingClientRect().toJSON()));
  for (const i of [0, 2, 4]) {
    assert.equal(boxes[i].y, boxes[i + 1].y);
    assert.ok(boxes[i].right <= boxes[i + 1].left);
    if (i) assert.ok(boxes[i].y > boxes[i - 2].bottom);
  }
  for (const [index, title] of ["전체 배치", "입구 상세", "이전 설계", "안뜰 검토", "레벨 조사", "피난 검토"].entries()) {
    await comparisonPicker.nth(index).selectOption({ label: title }, { timeout: 3000 });
    await comparison.getByRole("heading", { name: title, exact: true }).waitFor();
    assert.equal(await comparison.locator('.comparison-grid option:checked:not([value=""])').count(), 1);
  }
  await comparisonPicker.nth(3).selectOption({ label: "안뜰 검토" });
  await comparison.getByText("안뜰을 검토한다.", { exact: true }).waitFor();
  assert.equal(await comparison.getByRole("link", { name: "https://example.com/entrance" }).count(), 0);

  await tabs.locator('[data-view="files"]').click();
  for (const [name, numberValue] of [["Lobby.3dm", "2"], ["Courtyard.3dm", "10"]]) {
    const row = page.getByRole("row").filter({ has: page.getByRole("button", { name, exact: true }) });
    const entry = row.locator(`[data-plan-entry="${plan}"]`);
    await row.waitFor();
    if (name === "Courtyard.3dm") assert.equal(await entry.count(), 0);
    else assert(!(await entry.innerText()).includes("직접 배정"));
    const number = row.getByRole("spinbutton");
    await number.fill(numberValue);
    await number.blur();
  }

  await statusTab.click();
  assert.equal(await rows.first().locator("summary > :first-child").innerText(), "2 · Lobby.3dm");
  await tabs.getByRole("button", { name: /Scene 조회$/ }).click();
  await taskTab.click();
  await page.reload();
  await rows.first().waitFor();
  await page.route("**/api/project-status?*", route => route.fulfill({
    json: { source: "status.json", status: { files: { "Lobby.3dm": { last_plan_id: plan } } } },
  }));
  await page.locator("#refresh").click();
  await page.getByText(".orchestrate/status.json", { exact: true }).waitFor();
  await rows.locator("summary").getByRole("button", { name: "입구 설계" }).waitFor();
  assert.ok(await rows.first().evaluate(row => row.open));
  await taskTab.click();
  await card.getByText("새 입구 검토", { exact: true }).waitFor();
  assert.equal(await file.locator("option").nth(1).textContent(), "2 · Lobby.3dm");
  assert.equal(await phasePicker.inputValue(), phase);
  assert.equal(await taskPicker.inputValue(), plan);

  await checkComparison();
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
      ["c", "01 · 학교에서 1F Grand Stair로 들어가는 진입부", ["b", "a", "b"], 9],
      ["d", "02 · 중간참–B1 연결과 어린이 도착 공간", ["b"], 1],
    ].map(([id, name, parents, version_no]) => ({
      id, name, parents, version_no, matches: true, status: "pending", file_relation: "assigned",
    }));
    items[3].previous = { id: "c", name: items[2].name };
    window.showTree = selected => document.body.replaceChildren(explorer.planOutline({ items }, { selected }));
    window.showTree("b");
  });
  const tree = page.locator(".plan-outline");
  const title = id => tree.locator(`[data-outline-plan="${id}"]`);
  assert.equal(await title("c").count(), 1);
  assert.equal(await tree.locator("[data-outline-plan]").count(), 4);
  assert.equal((await title("a").boundingBox()).x, (await title("b").boundingBox()).x);
  assert((await title("c").boundingBox()).x > (await title("b").boundingBox()).x);
  assert.equal(await tree.getByText("V8", { exact: true }).count(), 1);
  assert(!(await tree.innerText()).includes("직전 Plan"));
  assert(await tree.evaluate(el => el.scrollWidth <= el.clientWidth));
  const toggle = tree.getByRole("button", { name: /접기/ });
  await toggle.click();
  assert(await title("c").isHidden());
  await page.evaluate(() => window.showTree("a"));
  assert(await title("c").isHidden());
  await page.evaluate(() => window.showTree("c"));
  assert.equal(await title("c").getAttribute("aria-current"), "true");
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
    assert.equal(await row.locator(`[data-label="${label}"] strong`).innerText(), "검토");
    if (view === "files") await row.getByText("Assignment evidence", { exact: true }).waitFor();
    await record.click();
    await field(dialog, label + " detail").getByText(literal, { exact: true }).waitFor();
    assert.equal(await field(dialog, label + " detail").locator("strong").innerText(), "검토");
    assert.equal(await page.locator("[data-display-probe]").count(), 0);
    assert.equal(await dialog.getByText("Keep private", { exact: true }).count(), 0);
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
  }
  await navigate("files");
  await results.locator("tr").filter({ hasText: "Lobby.3dm" }).getByRole("button", { name: "입구 설계", exact: true }).click();
  const card = page.locator(`[data-task-group="${plan}"] > .task-card`);
  const versionEvidence = field(card, "Version list evidence");
  const revision = card.locator(".task-meta").getByText(/^Revision evidence \d+$/);
  await revision.waitFor();
  await card.getByText("Next evidence", { exact: true }).waitFor();
  const status = card.locator(".task-meta").getByText("Status evidence", { exact: true });
  assert.equal(await status.evaluate((badge) => getComputedStyle(badge).backgroundColor), "rgb(228, 238, 245)");
  await field(card, "Goal (설계 방향)").getByText("입구의 동선과 개구부를 검토한다.", { exact: true }).waitFor();
  await field(card, "Feedback").getByText("새 입구 검토", { exact: true }).waitFor();
  const grounding = field(card, "Grounding (현황)");
  await grounding.getByRole("heading", { name: "진입 동선" }).waitFor();
  assert.equal(await grounding.locator("strong").innerText(), "기존 입구");
  assert.equal(await grounding.locator("p").first().innerText(), "기존 입구 폭 1200mm\n1F~2F YM5~YM7");
  assert.equal(await grounding.locator("ol ul code").innerText(), "A-101");
  assert.equal(await grounding.locator("blockquote").innerText(), "보행 축 유지");
  await grounding.getByRole("columnheader", { name: "위치" }).waitFor();
  assert.equal(await grounding.getByRole("cell", { name: "1.2m" }).count(), 1);
  const link = grounding.getByRole("link", { name: "도면 검토" });
  assert.equal(await link.getAttribute("href"), "https://example.com/review");
  assert.equal(await link.getAttribute("rel"), "noopener noreferrer");
  const rationale = field(card, "Design Rationale");
  assert.equal(await rationale.locator("a, img").count(), 0);
  assert.equal(await rationale.locator("pre code").textContent(), "**원문**\n");
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  if (process.env.DASHBOARD_SCREENSHOTS) {
    await grounding.screenshot({ path: path.join(repo, "data", "markdown-" + page.viewportSize().width + ".png") });
  }
  await card.locator("summary").filter({ hasText: "Plan 상세" }).click();
  await field(card, "plan_evidence").getByText("Live plan only", { exact: true }).waitFor();
  await versionEvidence.locator("li strong", { hasText: "Live version only" }).waitFor();
  const versionPicker = card.getByRole("combobox", { name: "조회할 버전" });
  assert.equal(await versionPicker.locator("option:checked").textContent(), "Ver 2 · 현재");
  await versionPicker.selectOption("1");
  await field(card, "Feedback").getByText("기존 입구 검토", { exact: true }).waitFor();
  await versionEvidence.locator("li strong", { hasText: "Saved version only" }).waitFor();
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
    let fresh;
    if (check === checkJourney) {
      fresh = await browser.newPage();
      await fresh.goto(new URL(sample.url).origin + "/");
      await fresh.locator("#message.error").waitFor({ timeout: 5000 });
      assert.match(await fresh.locator("#message").innerText(), /서버에 연결.*인증/);
      assert.ok(await fresh.locator("#refresh").isEnabled());
      assert.ok(await fresh.locator("#open-button").isDisabled());
    }
    await check(browser.pages()[0], sample);
    if (fresh) {
      await fresh.locator(".status-row").first().waitFor({ timeout: 5000 });
      await fresh.route("**/api/schema", route => route.abort("connectionrefused"), { times: 1 });
      await fresh.locator("#refresh").click();
      await fresh.locator("#message.error").filter({ hasText: "서버에 연결할 수 없" }).waitFor();
      await fresh.locator("#refresh").click();
      await fresh.locator("#message.error").waitFor({ state: "hidden" });
      await fresh.goto(new URL(sample.url).origin + "/?test=expired#invalid");
      await fresh.locator("#message.error").filter({ hasText: "인증이 만료" }).waitFor({ timeout: 5000 });
      await fresh.locator("#refresh").click();
      await fresh.locator(".status-row").first().waitFor({ timeout: 5000 });
      await fresh.close();
    }
    const wide = await browser.newPage();
    await wide.setViewportSize({ width: 1280, height: 900 });
    // Type the plain address in an independent tab, without a fragment or opener.
    const url = check === checkJourney ? new URL(sample.url).origin + "/" : sample.url;
    await check(wide, { ...sample, url, launch: undefined });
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
