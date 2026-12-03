/* Optional browser QA. Supply PLAYWRIGHT_MODULE and PYTHON_EXECUTABLE locally. */
const fs = require("node:fs");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");

const root = path.resolve(__dirname, "..");
const work = path.join(root, "_work", "browser");
fs.mkdirSync(work, { recursive: true });
const results = [];
const errors = [];
const runDirectory = fs.mkdtempSync(path.join(work, "run-"));
const server = spawn(process.env.PYTHON_EXECUTABLE || "python", [path.join(__dirname, "browser_server.py"), path.join(runDirectory, "library.db")], {
  cwd: root,
  windowsHide: true,
  stdio: ["ignore", "pipe", "pipe"],
});
const serverLog = fs.createWriteStream(path.join(work, "server.log"));
server.stdout.pipe(serverLog);
server.stderr.pipe(serverLog);

async function waitForServer() {
  for (let count = 0; count < 60; count++) {
    try {
      const response = await fetch("http://127.0.0.1:5004/api/meta");
      if (response.ok) return;
    } catch {}
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error("Browser QA server failed to start");
}

async function check(name, callback) {
  await callback();
  results.push(name);
  process.stdout.write(`PASS ${name}\n`);
}

async function login(page, account, password) {
  await page.locator('[name="student_no"]').fill(account);
  await page.locator('[name="password"]').fill(password);
  await page.locator('#auth-form button[type="submit"]').click();
  await page.locator("#app-shell").waitFor({ state: "visible" });
  await page.locator(".page-heading").waitFor();
}

(async () => {
  let browser;
  try {
    await waitForServer();
    browser = await chromium.launch({
      headless: true,
      executablePath: process.env.BROWSER_EXECUTABLE || "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
    });
    const context = await browser.newContext({ viewport: { width: 1440, height: 1050 } });
    const page = await context.newPage();
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error" && !message.text().includes("401")) errors.push(message.text());
    });
    await page.goto("http://127.0.0.1:5004");
    await check("login screen and registration", async () => {
      await page.locator("#auth-screen").waitFor({ state: "visible" });
      await page.screenshot({ path: path.join(work, "login.png"), fullPage: true });
      await page.locator("#register-tab").click();
      const account = `browser${Date.now()}`;
      await page.locator('[name="display_name"]').fill("测试同学");
      await page.locator('[name="student_no"]').fill(account);
      await page.locator('[name="password"]').fill("Browser2026!");
      await page.locator('#auth-form button[type="submit"]').click();
      await page.locator("#auth-title").filter({ hasText: "欢迎来到栖阅" }).waitFor();
      await login(page, account, "Browser2026!");
    });
    await check("seat selection and full booking/check-in/finish workflow", async () => {
      await page.locator('[data-action="choose-room"][data-id="3"]').click();
      await page.locator(".seat-grid.cols-4").waitFor();
      await page.locator('.seat[data-action="choose-seat"]:enabled').first().click();
      await page.locator(".seat.selected").waitFor();
      await page.screenshot({ path: path.join(work, "student-desktop.png"), fullPage: true });
      await page.locator('[data-action="confirm-booking"]').click();
      await page.locator('[data-action="submit-booking"]').click();
      await page.locator(".next-booking").waitFor();
      await page.locator('.nav-item[data-page="records"]').click();
      await page.locator('[data-operation="checkin"]:enabled').click();
      await page.locator(".status.CHECKED_IN").waitFor();
      await page.locator('[data-operation="finish"]').click();
      await page.locator(".status.COMPLETED").waitFor();
    });
    await check("future booking", async () => {
      await page.locator('.nav-item[data-page="reserve"]').click();
      await page.locator("#booking-date").waitFor();
      const day = await page.locator("#booking-date").getAttribute("max");
      await page.locator("#booking-date").fill(day);
      await page.locator("#booking-date").dispatchEvent("change");
      await page.locator(".booking-strip p").filter({ hasText: day }).waitFor();
      await page.locator('.seat[data-action="choose-seat"]:enabled').first().click();
      await page.locator(".seat.selected").waitFor();
      await page.locator('[data-action="confirm-booking"]').click();
      await page.locator('[data-action="submit-booking"]').click();
      await page.locator(".next-booking").waitFor();
      await page.locator('.nav-item[data-page="records"]').click();
      await page.locator(".status.BOOKED").waitFor();
    });
    await check("change seats across rooms with a fixed date and slot", async () => {
      const move = page.locator('[data-action="change-seat"]');
      const bookingId = await move.getAttribute("data-id");
      await move.click();
      await page.getByRole("heading", { name: "更换座位", exact: true }).waitFor();
      if (!await page.locator("#booking-date").isDisabled() || !await page.locator("#booking-slot").isDisabled()) {
        throw new Error("Seat change must retain the original date and slot");
      }
      await page.locator('[data-action="choose-room"][data-id="2"]').click();
      await page.locator(".map-heading h3").filter({ hasText: "知行自习室" }).waitFor();
      await page.locator('.seat[data-action="choose-seat"]:enabled').first().click();
      await page.locator(".seat.selected").waitFor();
      await page.locator('[data-action="confirm-booking"]').click();
      await page.getByRole("heading", { name: "确认换座", exact: true }).waitFor();
      await page.screenshot({ path: path.join(work, "change-seat.png"), fullPage: true });
      await page.locator('[data-action="submit-booking"]').click();
      const moved = page.locator('tbody tr').filter({ has: page.locator(`[data-action="change-seat"][data-id="${bookingId}"]`) });
      await moved.getByText("知行自习室", { exact: true }).waitFor();
    });
    await check("cancellation confirmation and release", async () => {
      await page.locator('[data-action="confirm-cancel"]').click();
      await page.getByRole("button", { name: "保留预约", exact: true }).click();
      await page.locator(".status.BOOKED").waitFor();
      await page.locator('[data-action="confirm-cancel"]').click();
      await page.locator('[data-operation="cancel"]').click();
      await page.locator(".status.CANCELLED").waitFor();
    });
    await check("mobile seat map and layout", async () => {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.locator('.nav-item[data-page="reserve"]').click();
      await page.locator(".seat-grid").waitFor();
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
      if (overflow) throw new Error("Mobile page has horizontal overflow");
      await page.screenshot({ path: path.join(work, "student-mobile.png"), fullPage: true });
    });
    await check("administrator charts, resources and reservation search", async () => {
      await page.setViewportSize({ width: 1440, height: 1050 });
      await page.locator('#logout-button').click();
      await login(page, "admin", "Study2026!");
      await page.locator(".chart-bars").waitFor();
      await page.screenshot({ path: path.join(work, "admin-dashboard.png"), fullPage: true });
      await page.locator('.nav-item[data-page="resources"]').click();
      await page.locator('[data-action="new-room"]').click();
      await page.locator('#new-room-form [name="name"]').fill(`测试阅览室${Date.now()}`);
      await page.locator('#new-room-form button[type="submit"]').click();
      await page.locator(".resource-card").nth(3).waitFor();
      await page.locator('[data-action="manage-seats"]').last().click();
      await page.locator(".resource-seat").first().click();
      await page.locator(".resource-seat.paused").waitFor();
      await page.locator('.nav-item[data-page="management"]').click();
      await page.locator('#record-search [name="q"]').fill("测试同学");
      await page.locator('#record-search button[type="submit"]').click();
      await page.locator("tbody td strong").filter({ hasText: "测试同学" }).first().waitFor();
      await page.locator('.nav-item[data-page="audit"]').click();
      await page.locator("tbody tr").getByText("更换座位", { exact: true }).waitFor();
    });
    if (errors.length) throw new Error(`Browser errors: ${errors.join(" | ")}`);
    fs.mkdirSync(path.join(root, "evaluation"), { recursive: true });
    fs.writeFileSync(path.join(root, "evaluation", "browser.json"), JSON.stringify({ passed: true, checks: results, errors, viewports: ["1440x1050", "390x844"], generated_at: new Date().toISOString() }, null, 2));
  } catch (error) {
    fs.mkdirSync(path.join(root, "evaluation"), { recursive: true });
    fs.writeFileSync(path.join(root, "evaluation", "browser.json"), JSON.stringify({ passed: false, checks: results, errors, failure: error.message }, null, 2));
    process.stderr.write(`${error.stack}\n`);
    process.exitCode = 1;
  } finally {
    if (browser) await browser.close();
    server.kill();
    serverLog.end();
  }
})();
