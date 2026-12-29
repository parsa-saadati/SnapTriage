import assert from "node:assert/strict";
import { chromium, expect } from "../web/node_modules/@playwright/test/index.mjs";

const base = process.env.GUEST_URL;
assert.ok(base?.startsWith("https://") && base.endsWith("/"), "Set GUEST_URL to the HTTPS root with a trailing slash");
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ viewport: { width: 1366, height: 850 } });
const issues = [];
page.on("pageerror", e => issues.push(e.message));
page.on("console", m => { if (m.type() === "error") console.error(m.text().slice(0, 240)); });
page.on("request", r => {
  if (!r.url().startsWith(base) || r.url().includes("/github-issue")) issues.push("Unexpected request " + new URL(r.url()).pathname);
  if (r.method() === "POST") assert.match(r.headers()["content-type"], /^application\/json/);
});
const button = name => page.getByRole("button", { name, exact: true });
const visible = text => expect(page.getByText(text, { exact: true }).first()).toBeVisible({ timeout: 20000 });
async function submit() {
  await button("ثبت و تحلیل").click();
  await page.waitForURL("**/#/tickets/*", {timeout: 20000});
}
try {
  await page.goto(base);
  await visible("انتخاب سناریو");
  await submit();
  await visible("بحرانی");
  await visible("بک‌اند");
  await button("باز کردن مستند محصول").click();
  await expect(page.locator(".productdoc")).toBeVisible();
  await button("قبول مسئولیت").click();
  await button("ثبت حل مشکل").click();
  await visible("حل‌شده");
  await button("بازگشایی").click();
  await expect(button("قبول مسئولیت")).toBeVisible();
  await page.locator('nav a[href="#/new"]').click();
  await button("گزارش مبهم").click();
  await submit();
  await visible("بررسی انسانی");
  await page.locator('nav a[href="#/new"]').click();
  await button("ورودی خودم").click();
  await page.getByLabel("شرح مشکل").fill("Attachments unavailable");
  await page.getByLabel("لاگ فنی").fill('{"service":"storage","code":"QUOTA_EXCEEDED"}');
  await submit();
  await visible("متوسط");
  await page.locator('nav a[href="#/new"]').click();
  await button("ورودی خودم").click();
  await page.getByLabel("شرح مشکل").fill("بررسی تصویر");
  await page.locator('input[type="file"]').setInputFiles("fixtures/images/13.png");
  await submit();
  await expect(page.locator(".evidence").first()).toContainText("image:");
  await page.locator('nav a[href="#/tickets"]').click();
  await expect(page.locator("tbody tr")).toHaveCount(4);
  await page.reload();
  await expect(page.locator("tbody tr")).toHaveCount(4);
  await page.locator('nav a[href="#/metrics"]').click();
  await visible("فعالیت همین نشست");
  const guest = await browser.newPage();
  await guest.goto(base + "#/tickets");
  await expect(guest.getByText("تیکتی با این شرایط پیدا نشد")).toBeVisible();
  await guest.close();
  await page.setViewportSize({width: 390, height: 844});
  await page.locator('nav a[href="#/new"]').click();
  await expect(button("ثبت و تحلیل")).toBeVisible();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.deepEqual(issues, []);
  console.log("Passed live triage, documents, workflow, OCR, inbox, persistence, metrics, isolation and mobile.");
} finally {
  await browser.close();
}
