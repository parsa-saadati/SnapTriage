// Run on a disposable environment with a lead account. Never publishes an Issue.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import { chromium, expect } from "@playwright/test";

const root = new URL("../../", import.meta.url);
const credentials = {
  username: process.env.SNAPTRIAGE_TEST_USER,
  password: process.env.SNAPTRIAGE_TEST_PASSWORD,
};
assert.ok(credentials.username && credentials.password,
  "Provide SNAPTRIAGE_TEST_USER and SNAPTRIAGE_TEST_PASSWORD for a test lead.");
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ viewport: { width: 1280, height: 850 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
try {
  await page.goto("http://127.0.0.1:18764/");
  await page.getByLabel("نام کاربری").fill(credentials.username);
  await page.getByLabel("رمز عبور").fill(credentials.password);
  await page.getByRole("button", { name: "ورود به محیط کاری" }).click();
  await expect(
    page.getByRole("heading", { name: "تیکت‌ها", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "ثبت تیکت", exact: true }).click();
  await page.getByLabel("شرح مشکل").fill("رسید سفارش آزمایشی باز نمی‌شود.");
  await page
    .getByLabel("لاگ فنی")
    .fill("order=browser-check GET /receipt -> 500 error=template_read");
  await page.getByRole("button", { name: "ثبت و تحلیل" }).click();
  await page.waitForURL("**/#/tickets/*");
  const detailPath = new URL(page.url()).hash.slice(1);
  const endpoint = "http://127.0.0.1:18764/v1" + detailPath;
  await page.route(endpoint, (route) => route.abort("internetdisconnected"), {
    times: 1,
  });
  await page.reload();
  await expect(page.getByRole("alert").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "نتیجهٔ تریاژ" })).toBeVisible({
    timeout: 30000,
  });
  let terminalRequests = 0;
  await expect(page.getByText(/زمان ثبت تا نتیجه:.*ثانیه/)).toBeVisible();
  await expect(page.getByText(/انتظار تا اولین پردازش:.*ثانیه/)).toBeVisible();
  page.on("request", (request) => {
    if (request.url() === endpoint) terminalRequests++;
  });
  await page
    .context()
    .grantPermissions(["clipboard-read", "clipboard-write"], {
      origin: "http://127.0.0.1:18764",
    });
  await page.getByRole("button", { name: "کپی پاسخ" }).click();
  await expect(page.getByRole("button", { name: "کپی شد" })).toBeVisible();
  const draft = await page
    .locator("section")
    .filter({ has: page.getByRole("heading", { name: "پیش‌نویس پاسخ مشتری" }) })
    .locator("p")
    .innerText();
  assert.equal(
    await page.evaluate(() => navigator.clipboard.readText()),
    draft,
  );
  await page.waitForTimeout(2400);
  assert.equal(terminalRequests, 0, "A finished ticket should stop polling");
  await expect(
    page.getByText(
      "order=browser-check GET /receipt -> 500 error=template_read",
      { exact: true },
    ),
  ).toBeVisible();
  for (const name of ["قبول مسئولیت", "ثبت حل مشکل", "بازگشایی", "قبول مسئولیت", "آزاد کردن"]) {
    await page.getByRole("button", { name, exact: true }).click();
  }
  await expect(page.getByText("بدون مسئول", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "مصرف این تیکت" }).click();
  await expect(page.getByText(/multilingual-MiniLM/)).toBeVisible();
  await page.getByRole("link", { name: "پایش سرویس" }).click();
  await expect(page.getByText("هزینهٔ معلوم", { exact: true })).toBeVisible();
  await page.getByLabel("بازهٔ زمانی").selectOption("1");
  await expect(page.getByRole("heading", { name: "مصرف مدل" })).toBeVisible();
  await page.getByRole("link", { name: "تیکت‌ها", exact: true }).click();
  const filtered = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return url.pathname === "/v1/tickets" && url.searchParams.get("severity") === "Critical";
  });
  await page.getByLabel("شدت", { exact: true }).selectOption("Critical");
  const filteredList = await (await filtered).json();
  assert.ok(filteredList.items.every((ticket) => ticket.severity === "Critical"));
  if (filteredList.items.length) {
    await expect(page.locator("tbody tr").first()).toBeVisible();
  } else {
    await expect(page.getByText("تیکتی با این شرایط پیدا نشد")).toBeVisible();
  }
  await fs.mkdir(new URL('.local/', root), { recursive: true });
  await page.screenshot({
    path: new URL(".local/workbench-list.png", root).pathname.replace(
      /^\/(\w:)/,
      "$1",
    ),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    true,
  );
  const ticket = process.env.SNAPTRIAGE_BROWSER_TICKET;
  if (ticket) {
    assert.match(ticket, /^[\da-f-]{36}$/);
    await page.goto("http://127.0.0.1:18764/#/tickets/" + ticket);
    if (process.argv.includes("--verify-link")) {
      const issue = page.getByRole("link", { name: /مشاهدهٔ Issue/ });
      await expect(page.getByText(/از تأیید تا ثبت رسید:.*ثانیه/)).toBeVisible();
      await expect(issue).toBeVisible();
      assert.match(
        await issue.getAttribute("href"),
        /^https:\/\/github\.com\/[^/]+\/[^/]+\/issues\/\d+$/,
      );
      await expect(page.getByText("منتشر شده", { exact: true })).toBeVisible();
      await expect(
        page.getByText(
          /severity:critical.*team:backend|team:backend.*severity:critical/,
        ),
      ).toBeVisible();
    }
  }
  assert.deepEqual(errors, []);
  console.log(
    "Browser passed: login, submit, refresh, polling, evidence, usage, range, filters and mobile layout.",
  );
} finally {
  await browser.close();
}
