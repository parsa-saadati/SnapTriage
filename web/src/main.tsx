import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowLeft,
  BarChart3,
  Check,
  ChevronLeft,
  FileText,
  FolderOpen,
  Inbox,
  Layers3,
  LogOut,
  Plus,
  Send,
  ShieldCheck,
  Upload,
  UserRound,
  GitBranch,
  LockKeyhole,
  PlayCircle,
  Sparkles,
} from "lucide-react";
import "@fontsource-variable/vazirmatn";
import {
  api,
  playground,
  cloud,
  Badge,
  Brand,
  fa,
  go,
  Notice,
  num,
  Row,
  stamp,
  useLoad,
} from "./shared";
import { Ticket, Dashboard } from "./views";
import "./style.css";

function Login({ done }: { done: () => void }) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function login(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError("");
    const f = new FormData(e.currentTarget);
    try {
      const data = await api("/v1/auth/login", {
        method: "POST",
        body: new URLSearchParams({
          username: String(f.get("username")),
          password: String(f.get("password")),
        }),
      });
      sessionStorage.setItem("snap-session", data.access_token);
      done();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="signin">
      <section className="signin-form">
        <Brand />
        <div className="loginbox">
          <div className="iconbox">
            <ShieldCheck />
          </div>
          <h1>ورود به میز تریاژ</h1>
          <p>با حساب اپراتور وارد محیط کاری خود شوید.</p>
          <form onSubmit={login}>
            <label>
              نام کاربری
              <input
                autoFocus
                name="username"
                autoComplete="username"
                required
                dir="auto"
              />
            </label>
            <label>
              رمز عبور
              <input
                name="password"
                type="password"
                autoComplete="current-password"
                required
                dir="ltr"
              />
            </label>
            <Notice text={error} />
            <button className="primary" disabled={busy}>
              ورود به محیط کاری <ArrowLeft size={18} />
            </button>
          </form>
        </div>
        <a className="mutedlink" href="/docs">
          مستندات API <ChevronLeft size={15} />
        </a>
      </section>
      <section className="loginboard">
        <div className="sample">
          <header>
            <span>
              <Layers3 size={17} /> نمونهٔ تریاژ
            </span>
            <span dir="ltr">ST / 018</span>
          </header>
          <h2>رسید باز نمی‌شود</h2>
          <div className="sample-row">
            <Badge value="Ready" />
            <span>تیم بک‌اند</span>
          </div>
          <div className="signal">
            <label>شاهد لاگ</label>
            <code dir="ltr">
              GET /receipt → 500
              <br />
              error=template_read
            </code>
          </div>
          <footer>
            <Check size={17} /> شاهد ثبت شد <span /> بررسی بارگذاری قالب رسید
          </footer>
        </div>
      </section>
    </main>
  );
}
const guest = playground || cloud;
const repo = "https://github.com/parsa-saadati/SnapTriage";
const scenarios = [
  ["پرداخت ناموفق", "پس از پرداخت، بیشتر سفارش‌ها با خطا مواجه می‌شوند.",
   "window=5m distinct_customers=76 total_orders=100 callback_failed_orders=92 endpoint=/payment/callback status=500"],
  ["صورتحساب", "هنگام ارتقای طرح، اعتبار روزهای باقی‌مانده اعمال نشد.",
   "account=a-84 upgrade_charge=600000 unused_days=8 daily_credit=10000\naccount=a-84 expected_credit=80000 applied_credit=0 invoice_total=600000"],
  ["رابط کاربری", "دکمهٔ دانلود فاکتور واکنشی ندارد.",
   "page=invoices action=download target=menu-overlay request_started=false"],
  ["گزارش مبهم", "صفحهٔ سفارش‌ها گاهی دیر باز می‌شود.", "request=ord-81 status=200"],
  ["ورودی خودم", "", ""],
];

function NewTicket() {
  const [sample, selectSample] = useState(0);
  const [attempt, reset] = useState(0);
  const [name, setName] = useState(""),
    [err, setErr] = useState(""),
    [busy, setBusy] = useState(false);
  const [key, setKey] = useState(() => crypto.randomUUID());
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget),
      file = f.get("image") as File;
    if (!file?.size) f.delete("image");
    if (!String(f.get("log_text") || "").trim()) f.delete("log_text");
    if (!f.has("image") && !f.has("log_text")) {
      setErr("یک تصویر یا لاگ اضافه کنید.");
      return;
    }
    setBusy(true);
    setErr("");
    try {
      const row = await api("/v1/tickets", {
        method: "POST",
        headers: { "Idempotency-Key": key },
        body: f,
      });
      go("/tickets/" + row.id);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      {guest ? (
        <div className="intro">
          <h1>از گزارش مشتری تا تشخیص مشکل</h1>
          <p>یک نمونه را انتخاب کنید یا گزارش خودتان را بنویسید. با «ثبت و تحلیل» شدت، تیم مسئول و شواهد را ببینید.</p>
        </div>
      ) : <Heading title="ثبت تیکت" />}
      <div className={guest ? "sandbox" : ""}>
      {guest && (
        <div className="choices">
          <h3><Sparkles size={18} /> انتخاب سناریو</h3>
          <div className="cases">
            {scenarios.map(([title], i) => <button key={title} disabled={busy}
              aria-pressed={sample === i} onClick={() => {
                selectSample(i); reset(attempt+1); setName(""); setErr(""); setKey(crypto.randomUUID());
              }}>{title}</button>)}
          </div>
          <p><LockKeyhole size={15} /> {cloud ? "فقط دادهٔ ساختگی وارد کنید. متن گزارش، لاگ و متن استخراج‌شده از تصویر به سرور می‌روند. هر نشست یک ساعت و حداکثر ۵ تیکت است. پاک‌سازی روزانه انجام می‌شود." : "پردازش در همین مرورگر انجام می‌شود. با بازخوانی صفحه، گزارش‌ها پاک می‌شوند."}</p>
        </div>
      )}
      <form
        key={attempt}
        className="panel inputform"
        onSubmit={submit}
        onChange={() => setKey(crypto.randomUUID())}
      >
        <label>
          شرح مشکل
          <textarea
            required
            defaultValue={guest ? scenarios[sample][1] : ""}
            maxLength={cloud ? 600 : undefined}
            name="description"
            placeholder="کاربر چه مشکلی را در کدام مرحله دیده است؟"
            rows={3}
          />
        </label>
        <label>
          لاگ فنی
          <textarea
            dir="ltr"
            defaultValue={guest ? scenarios[sample][2] : ""}
            maxLength={cloud ? 4096 : undefined}
            name="log_text"
            rows={5}
            placeholder="Paste log lines…"
          />
        </label>
        <label className="drop">
          <Upload />
          <strong>{name || "انتخاب تصویر"}</strong>
          <small>PNG یا JPEG · تا ۵ MiB</small>
          <input
            type="file"
            name="image"
            accept="image/png,image/jpeg"
            onChange={(e) => setName(e.target.files?.[0]?.name || "")}
          />
        </label>
        <Notice text={err} />
        <button className="primary" disabled={busy}>
          <Send size={16} />
          {busy ? (guest ? "در حال تحلیل…" : "در حال ثبت…") : "ثبت و تحلیل"}
        </button>
        {guest && busy && <p className="progress" role="status">
          {name ? "در حال آماده‌سازی تشخیص متن تصویر…" : cloud ? "تحلیل روی سرور و ذخیرهٔ تیکت…" : "موتور پایتون در حال اجراست. بار اول کمی زمان می‌برد."}
        </p>}
      </form>
      </div>
    </>
  );
}
export function Heading({
  title,
  action,
}: {
  title: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="heading">
      <h1>{title}</h1>
      {action}
    </div>
  );
}
function Tickets() {
  const [filters, setFilters] = useState<Record<string, string>>({
      status: "",
      severity: "",
      owner_team: "",
      scope: "",
    }),
    [offset, setOffset] = useState(0),
    [v, setV] = useState(0);
  const [query, setQuery] = useState("");
  useEffect(() => {
    if (cloud) return;
    const timer = setTimeout(() => {
      setOffset(0);
      setFilters((prev) => ({ ...prev, q: query.trim() }));
    }, 300);
    return () => clearTimeout(timer);
  }, [query]);
  const q = new URLSearchParams({ limit: "12", offset: String(offset) });
  for (const [k, val] of Object.entries(filters)) if (val) q.set(k, val);
  const { data: inbox, error } = useLoad("/v1/tickets?" + q, v);
  const needle = query.trim().toLowerCase();
  const data = cloud && inbox && needle ? {
    ...inbox, items: inbox.items.filter((item: Row) =>
      item.description.toLowerCase().includes(needle) || item.id.startsWith(needle)),
  } : inbox;
  return (
    <>
      <Heading
        title="تیکت‌ها"
        action={
          <button className="primary" onClick={() => go("/new")}>
            <Plus size={18} />
            ثبت تیکت
          </button>
        }
      />
      <section className="panel">
        <div className="filters">
          <label className="searchbox">
            جست‌وجو
            <input type="search" value={query} maxLength={128}
              placeholder="متن گزارش یا شناسه" onChange={(e) => setQuery(e.target.value)} />
          </label>
          {Object.entries({
            scope: ["پیگیری", "open", "mine", "unassigned", "resolved"],
            status: cloud ? ["وضعیت", "Ready", "Needs Human Review"] : [
              "وضعیت",
              "Queued",
              "Analyzing Log",
              "Analyzing Image",
              "Searching Docs",
              "Generating Triage",
              "Ready",
              "Needs Human Review",
            ],
            severity: ["شدت", "Critical", "Medium", "Low"],
            owner_team: ["تیم", "Backend", "Frontend", "Billing"],
          }).map(([k, [label, ...options]]) => (
            <label key={k}>
              {label}
              <select
                aria-label={label}
                value={filters[k]}
                onChange={(e) => {
                  setOffset(0);
                  setFilters({ ...filters, [k]: e.target.value });
                }}
              >
                <option value="">همه</option>
                {options.map((s) => (
                  <option key={s} value={s}>
                    {fa(s)}
                  </option>
                ))}
              </select>
            </label>
          ))}
          <button className="quiet" onClick={() => setV(v + 1)}>
            به‌روزرسانی
          </button>
        </div>
        <Notice text={error} />
        <div className="tablewrap">
          <table>
            <thead>
              <tr>
                <th>گزارش</th>
                <th>وضعیت</th>
                <th>شدت</th>
                <th>تیم</th>
                <th>پیگیری</th>
                <th>زمان ثبت</th>
              </tr>
            </thead>
            <tbody>
              {data?.items.map((r: Row) => (
                <tr key={r.id}>
                  <td>
                    <a href={"#/tickets/" + r.id}>{r.description}</a>
                    <small className="id">{r.id.slice(0, 8)}</small>
                  </td>
                  <td>
                    <Badge value={r.status} />
                  </td>
                  <td>{r.severity ? fa(r.severity) : "—"}</td>
                  <td>{r.owner_team ? fa(r.owner_team) : "—"}</td>
                  <td>{r.resolved_at ? <span className="closed">حل‌شده</span> : <bdi>{r.assignee || "بدون مسئول"}</bdi>}</td>
                  <td>{stamp(r.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {data?.items.length === 0 && (
          <div className="empty">
            <FolderOpen />
            <h3>تیکتی با این شرایط پیدا نشد</h3>
          </div>
        )}
        {!data && !error && <p className="pad">در حال دریافت تیکت‌ها…</p>}
        <div className="pager">
          <span>صفحهٔ {num(offset / 12 + 1)}</span>
          <button disabled={!offset} onClick={() => setOffset(offset - 12)}>
            قبلی
          </button>
          <button
            disabled={data?.next_offset == null}
            onClick={() => setOffset(data.next_offset)}
          >
            بعدی
          </button>
        </div>
      </section>
    </>
  );
}
function App() {
  const [me, setMe] = useState<Row | null>(null),
    [loaded, setLoaded] = useState(false),
    [authErr, setAuthErr] = useState(""),
    [path, setPath] = useState(location.hash.slice(1) || (guest ? "/new" : "/tickets"));
  async function identify() {
    try {
      setAuthErr("");
      if (cloud) setMe(await api("/v1/me"));
      else if (playground) {
        setMe({ username: "Guest", role: "operator", environment: "Playground" });
        void import("./playground");
      } else if (sessionStorage.getItem("snap-session")) setMe(await api("/v1/me"));
    } catch (e) {
      setAuthErr((e as Error).message);
    } finally {
      setLoaded(true);
    }
  }
  useEffect(() => {
    void identify();
    const route = () => {
      setPath(location.hash.slice(1) || (guest ? "/new" : "/tickets"));
      window.scrollTo(0, 0);
    },
      out = () => setMe(null);
    addEventListener("hashchange", route);
    addEventListener("signed-out", out);
    return () => {
      removeEventListener("hashchange", route);
      removeEventListener("signed-out", out);
    };
  }, []);
  if (!loaded) return <main className="pad">در حال اتصال…</main>;
  if (!me && cloud) return (
    <main className="pad">
      <Brand /><Notice text={authErr} />
      <button onClick={identify}>تلاش دوباره</button>{" "}
      <a href="https://parsa-saadati.github.io/SnapTriage/">نسخهٔ مرورگری</a>
    </main>
  );
  if (!me)
    return (
      <>
        <Notice text={authErr} />
        <Login done={identify} />
      </>
    );
  const canMeasure = cloud || me.role === "lead";
  const detail = /^\/tickets\/[a-f0-9-]{36}$/i.test(path),
    dash = path === "/metrics" && canMeasure,
    isNew = path === "/new";
  return (
    <div className={guest ? "shell public" : "shell"}>
      <aside>
        <Brand />
        <div className="env">
          <i />
          {me.environment}
        </div>
        <nav>
          <a className={!dash && !isNew ? "active" : ""} href="#/tickets">
            <Inbox />
            تیکت‌ها
          </a>
          <a className={isNew ? "active" : ""} href="#/new">
            <Plus />
            ثبت تیکت
          </a>
          {canMeasure && (
            <a className={dash ? "active" : ""} href="#/metrics">
              <BarChart3 />
              پایش سرویس
            </a>
          )}
        </nav>
        {guest ? <div className="sidebottom resources">
          <a href={repo} target="_blank" rel="noreferrer"><GitBranch size={17} /> GitHub</a>
          <a href="https://raw.githubusercontent.com/parsa-saadati/SnapTriage/main/docs/media/snaptriage.mp4"
            target="_blank" rel="noreferrer"><PlayCircle size={17} /> ویدئوی معرفی</a>
        </div> : <div className="sidebottom">
          <a href="/docs">
            <FileText size={16} />
            مستندات API
          </a>
          <div className="profile">
            <UserRound size={20} />
            <span>
              {me.username}
              <small>{me.role === "lead" ? "مسئول فنی" : "اپراتور"}</small>
            </span>
            <button
              aria-label="خروج"
              onClick={async () => {
                try {
                  await api("/v1/auth/logout", { method: "POST" });
                } finally {
                  sessionStorage.removeItem("snap-session");
                  setMe(null);
                }
              }}
            >
              <LogOut size={16} />
            </button>
          </div>
        </div>}
      </aside>
      <main className="workspace">
        <header className="top">
          <span>
            <Activity size={15} /> میز تریاژ <ChevronLeft size={14} />{" "}
            {dash
              ? "پایش سرویس"
              : isNew
                ? "ثبت تیکت"
                : detail
                  ? "جزئیات تیکت"
                  : "تیکت‌ها"}
          </span>
          <span className="envtag" dir="ltr">
            {cloud ? "FastAPI · Guest" : guest ? "On-device · Python + OCR" : me.environment}
          </span>
        </header>
        <div className="content">
          {cloud && <div className="cloud-note">
            <span>نشست مهمان · {me.expires_at ? "دسترسی تا " + new Date(me.expires_at * 1000).toLocaleTimeString("fa-IR", {hour:"2-digit", minute:"2-digit"}) : ""}</span>
            <a href="https://parsa-saadati.github.io/SnapTriage/">نسخهٔ مرورگری بدون ارسال داده ↗</a>
          </div>}
          {dash ? (
            <Dashboard />
          ) : isNew ? (
            <NewTicket />
          ) : detail ? (
            <Ticket
              key={path}
              id={path.split("/")[2]}
              username={me.username}
              lead={canMeasure}
            />
          ) : (
            <Tickets />
          )}
        </div>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
