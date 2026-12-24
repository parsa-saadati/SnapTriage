/** Local adapter for the public Pages build. Ticket data never goes to the network. */
import type { Row } from "./shared";

const root = new URL("./runtime/", document.baseURI).href;
const tickets = new Map<string, Row>();
const documents = new Map<string, Row>();
const now = () => new Date().toISOString();
const actor = "Guest";
const unavailable = "بارگذاری موتور تحلیل کامل نشد. اتصال را بررسی و صفحه را بازخوانی کنید.";
const stale = "تیکت در این صفحه موجود نیست. برای شروع دوباره ثبت تیکت را بزنید.";
let worker: Worker;
let busy = false;

function initialize() {
  return new Promise<boolean>((resolve) => {
    worker = new Worker(root + "worker.mjs", { type: "module" });
    const timer = setTimeout(() => resolve(false), 90000);
    worker.onmessage = ({ data }) => {
      clearTimeout(timer);
      resolve(!!data.ready);
    };
    worker.onerror = () => resolve(false);
  }).catch(() => false);
}
const ready = initialize();

async function recognize(file: File): Promise<string[]> {
  if (file.size > 5 * 1024 ** 2 || !["image/png", "image/jpeg"].includes(file.type))
    throw new Error("فقط PNG یا JPEG تا ۵ مگابایت قابل‌پردازش است.");
  const bmp = await createImageBitmap(file).catch(() => null);
  if (!bmp) throw new Error("تصویر خوانده نشد.");
  const pixels = bmp.width * bmp.height;
  bmp.close();
  if (pixels > 8_000_000) throw new Error("برای مرورگر تصویری زیر ۸ میلیون پیکسل انتخاب کنید.");
  let recognizer;
  try {
    recognizer = await (window as any).Tesseract.createWorker(["fas","eng"], 1, {
      workerPath: root + "worker.min.js",
      workerBlobURL: false,
      corePath: root + "tesseract-core-lstm.wasm.js",
      langPath: root.slice(0, -1),
      cacheMethod: "none",
      gzip: false,
    });
    const { data } = await recognizer.recognize(file);
    return data.text.split(/\r?\n/).filter((line: string) => line.trim()).slice(0, 24);
  } catch {
    throw new Error("خواندن تصویر انجام نشد. از لاگ متنی یا تصویر دیگری استفاده کنید.");
  } finally {
    await recognizer?.terminate();
  }
}

async function submit(form: FormData) {
  const description = String(form.get("description") || "").trim();
  const log = String(form.get("log_text") || "");
  const file = form.get("image");
  if (!description || (!log.trim() && !file)) throw new Error("شرح مشکل و یک لاگ یا تصویر لازم است.");
  if (new Blob([log]).size > 32768 || new Blob([description]).size > 8192)
    throw new Error("شرح تا ۸ و لاگ تا ۳۲ کیلوبایت پذیرفته می‌شود.");
  if (busy) throw new Error("منتظر پایان تحلیل قبلی بمانید.");
  busy = true;
  try {
    const id = crypto.randomUUID();
    const history: Row[] = [];
    const start = now();
    const event = (stage: string, event: string) => history.push({ stage, event, at: now(), attempt: 1 });
    event("runtime", "started");
    if (!await ready) throw new Error(unavailable);
    event("runtime", "completed");
    let lines: string[] = [];
    if (file instanceof File) {
      event("image", "started");
      lines = await recognize(file);
      event("image", "completed");
    }
    event("rules", "started");
    const result = await new Promise<Row>((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error(unavailable)), 15000);
      worker.onmessage = ({ data }) => {
        clearTimeout(timer);
        if (data.result) resolve(data.result);
        else reject(new Error("تحلیل انجام نشد. لاگ را بررسی کنید."));
      };
      worker.onerror = () => reject(new Error(unavailable));
      worker.postMessage({ description, log, image: !!file, lines });
    });
    event("rules", "completed");
    if (result.document) documents.set(result.document.url, result.document);
    tickets.set(id, { ...result, id, created_at: start, updated_at: now(), history,
      severity: result.outcome.severity, owner_team: result.outcome.owner_team,
      assignee: null, resolved_at: null, revision: 0, actions: [] });
    if (tickets.size > 50) tickets.delete(tickets.keys().next().value!);
    return { id };
  } finally {
    busy = false;
  }
}

function update(t: Row, { action, revision }: Row) {
  const allowed = t.resolved_at ? ["reopen"] : t.assignee ? ["resolve","release"] : ["claim"];
  if (revision !== t.revision || !allowed.includes(action)) throw new Error("ابتدا تیکت را بازخوانی کنید.");
  t.assignee = ["claim", "resolve"].includes(action) ? actor : null;
  t.resolved_at = action === "resolve" ? now() : null;
  t.actions.push({ actor, action, at: now(), revision: ++t.revision });
  return { revision: t.revision };
}

export async function local(path: string, opts: RequestInit) {
  if (documents.has(path)) return documents.get(path);
  const url = new URL(path, location.origin);
  if (url.pathname === "/v1/tickets") {
    if (opts.method === "POST") return submit(opts.body as FormData);
    const p = url.searchParams, offset = Number(p.get("offset")), limit = Number(p.get("limit")) || 12;
    const q = (p.get("q") || "").toLowerCase(), scope = p.get("scope");
    const list = [...tickets.values()].reverse().filter(t =>
      (t.description.toLowerCase().includes(q) || t.id.startsWith(q)) &&
      ["status","severity","owner_team"].every(k => !p.get(k) || p.get(k) === t[k]) &&
      (!scope || (scope === "resolved" ? !!t.resolved_at : !t.resolved_at &&
        (scope === "open" || (scope === "mine" ? !!t.assignee : !t.assignee)))));
    return { items: list.slice(offset, offset+limit), next_offset: list.length > offset+limit ? offset+limit : null };
  }
  const match = /^\/v1\/tickets\/([\da-f-]+)(\/actions)?$/.exec(url.pathname);
  const t = match && tickets.get(match[1]);
  if (!t) throw new Error(stale);
  if (match[2] && opts.method === "POST") return update(t, JSON.parse(String(opts.body)));
  return structuredClone(t);
}
