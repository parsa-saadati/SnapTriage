import { useEffect, useState } from "react";
import { ScanLine } from "lucide-react";

export const cloud = import.meta.env.MODE === "cloud";
export const playground = import.meta.env.MODE === "playground";
export type Row = Record<string, any>;
export const statusNames: Record<string, string> = {
  Queued: "در صف",
  "Analyzing Log": "تحلیل لاگ",
  "Analyzing Image": "تحلیل تصویر",
  "Searching Docs": "جست‌وجوی سند",
  "Generating Triage": "تصمیم‌گیری",
  mine: "تیکت‌های من",
  unassigned: "بدون مسئول",
  open: "باز",
  resolved: "حل‌شده",
  claim: "قبول مسئولیت",
  release: "آزاد کردن",
  resolve: "ثبت حل مشکل",
  reopen: "بازگشایی",
  Ready: "آماده",
  "Needs Human Review": "بررسی انسانی",
  Critical: "بحرانی",
  Medium: "متوسط",
  Low: "کم",
  Backend: "بک‌اند",
  Frontend: "فرانت‌اند",
  Billing: "مالی",
  published: "منتشر شده",
  partial: "لیبل ناقص",
  failed: "ارسال ناموفق",
  uncertain: "نیازمند تطبیق",
  sending: "در حال ارسال",
  queued: "در صف ارسال",
  reconcile: "در حال تطبیق",
  repair: "ترمیم لیبل",
};
export const fa = (value: string) => statusNames[value] || value;
export const num = (value: number | null) =>
  value == null
    ? "—"
    : new Intl.NumberFormat("fa-IR", { maximumFractionDigits: 3 }).format(
        value,
      );
export const money = (value: number | string | null) =>
  value == null
    ? "—"
    : new Intl.NumberFormat("fa-IR", { maximumFractionDigits: 9 }).format(
        Number(value),
      );
export const stamp = (value: string) =>
  new Intl.DateTimeFormat("fa-IR", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
export const terminal = (v: string) =>
  ["Ready", "Needs Human Review"].includes(v);
export function go(path: string) {
  location.hash = path;
}
export function Brand() {
  return (
    <div className="brand" dir="ltr">
      <i>
        <ScanLine size={23} />
      </i>
      SnapTriage
    </div>
  );
}
export function Badge({ value }: { value: string }) {
  return (
    <span
      className={
        "badge " +
        ({
          Ready: "green",
          Critical: "red",
          "Needs Human Review": "amber",
          Medium: "amber",
          published: "green",
        }[value] || "neutral")
      }
    >
      <b />
      {fa(value)}
    </span>
  );
}
export async function api(path: string, opts: RequestInit = {}): Promise<any> {
  if (playground) return (await import("./playground")).local(path, opts);
  const headers = new Headers(opts.headers),
    token = !cloud && sessionStorage.getItem("snap-session");
  if (cloud && opts.method === "POST") {
    headers.set("X-SnapTriage", "guest");
    headers.set("Content-Type", "application/json");
    if (opts.body instanceof FormData) {
      const file = opts.body.get("image");
      const lines = file instanceof File ? await (await import("./ocr")).recognize(file) : [];
      opts = { ...opts, body: JSON.stringify({description: opts.body.get("description"),
        log: opts.body.get("log_text") || "", lines}) };
    }
  }
  if (token) headers.set("Authorization", "Bearer " + token);
  const r = await fetch(path, { ...opts, headers });
  if (!r.ok) {
    const data = await r.json().catch(() => ({}));
    if (!cloud && r.status === 401 && !path.endsWith("/login")) {
      sessionStorage.removeItem("snap-session");
      window.dispatchEvent(new Event("signed-out"));
    }
    throw new Error(
      (r.status === 429 && !data.message ? "تعداد درخواست‌ها زیاد است. یک دقیقه صبر کنید." : data.message || "پاسخ سرویس معتبر نیست.") +
        (data.request_id ? " · " + data.request_id.slice(0, 8) : ""),
    );
  }
  return r.status === 204 ? null : r.json();
}
export function useLoad(path: string, refresh = 0, poll?: (v: any) => boolean) {
  const [data, setData] = useState<any>(null),
    [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const ctrl = new AbortController();
    setData(null);
    setError("");
    async function read() {
      try {
        const v = await api(path, { signal: ctrl.signal });
        if (!alive) return;
        setData(v);
        setError("");
        if (poll?.(v)) timer = setTimeout(read, 2000);
      } catch (e) {
        if (alive) {
          setError((e as Error).message);
          if (!cloud && poll) timer = setTimeout(read, 3000);
        }
      }
    }
    void read();
    return () => {
      alive = false;
      ctrl.abort();
      clearTimeout(timer);
    };
  }, [path, refresh]);
  return { data, error };
}
export function Notice({ text }: { text: string }) {
  return text ? (
    <div role="alert" className="notice">
      {text}
    </div>
  ) : null;
}
