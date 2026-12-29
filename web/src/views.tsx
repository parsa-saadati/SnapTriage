import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {
  BookOpen,
  UserRoundCheck,
  Check,
  Clipboard,
  Clock3,
  Code2,
  FileSearch,
  GitPullRequest,
  Layers3,
  Timer,
  Wallet,
  X,
} from "lucide-react";
import {
  api,
  cloud,
  playground,
  Badge,
  fa,
  Notice,
  money,
  num,
  Row,
  stamp,
  terminal,
  useLoad,
} from "./shared";

function elapsed(start?: string, end?: string) {
  if (!start || !end) return "—";
  const seconds = (Date.parse(end) - Date.parse(start)) / 1000;
  return Number.isFinite(seconds) && seconds >= 0 ? num(seconds) + " ثانیه" : "—";
}

function Publish({ id }: { id: string }) {
  const [refresh, update] = useState(0),
    [open, setOpen] = useState(false),
    [err, setErr] = useState(""),
    [busy, setBusy] = useState(false);
  const { data, error } = useLoad(
    "/v1/tickets/" + id + "/github-issue",
    refresh,
    (r) =>
      ["queued", "sending", "repair", "reconcile"].includes(r.delivery?.state),
  );
  if (!data?.eligible && !data?.delivery) return <Notice text={error} />;
  const state = data.delivery?.state;
  async function approve() {
    setBusy(true);
    setErr("");
    try {
      await api("/v1/tickets/" + id + "/github-issue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          digest: data.digest,
          confirm_retry: state === "uncertain",
        }),
      });
      setOpen(false);
      update(refresh + 1);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel block">
      <h3>
        <GitPullRequest />
        انتشار در GitHub
      </h3>
      <p dir="ltr" className="repo">
        {data.repo}
      </p>
      {state && <Badge value={state} />}{" "}
      {state === "published" && <p>از تأیید تا ثبت رسید: {elapsed(data.delivery.created_at, data.delivery.updated_at)}</p>}
      {data.delivery?.url && (
        <a href={data.delivery.url} target="_blank" rel="noreferrer">
          مشاهدهٔ Issue ↗
        </a>
      )}
      <p>{data.delivery?.labels?.join(" · ")}</p>
      {data.eligible &&
        (!state || ["partial", "uncertain", "failed"].includes(state)) && (
          <Dialog.Root open={open} onOpenChange={setOpen}>
            <Dialog.Trigger asChild>
              <button className="primary">
                {state === "partial" ? "ترمیم لیبل‌ها" : "مرور و انتشار"}
              </button>
            </Dialog.Trigger>
            <Dialog.Portal>
              <Dialog.Overlay className="overlay" />
              <Dialog.Content className="modal" dir="rtl">
                <Dialog.Close aria-label="بستن" className="close">
                  <X size={18} />
                </Dialog.Close>
                <Dialog.Title>تأیید انتشار</Dialog.Title>
                <Dialog.Description>
                  این متن در مخزن {data.repo} منتشر می‌شود.
                </Dialog.Description>
                <h3>{data.payload.title}</h3>
                <pre dir="auto">{data.payload.body.split("<!--")[0]}</pre>
                <p dir="ltr">{data.payload.labels.join(" · ")}</p>
                {state === "uncertain" && (
                  <p className="notice">
                    نتیجهٔ ارسال قبل قطعی نیست. پیش از ارسال مجدد مخزن را بررسی
                    کنید.
                  </p>
                )}
                <Notice text={err} />
                <button className="primary" disabled={busy} onClick={approve}>
                  {state === "partial"
                    ? "تأیید ترمیم"
                    : state === "uncertain"
                      ? "تأیید ارسال مجدد"
                      : "تأیید و ارسال"}
                </button>
              </Dialog.Content>
            </Dialog.Portal>
          </Dialog.Root>
        )}
    </section>
  );
}
const stages: Record<string, string> = {
  runtime: "آماده‌سازی موتور پایتون",
  rules: "تحلیل شواهد و قواعد تریاژ",
  log: "تحلیل لاگ",
  image: "تحلیل تصویر",
  search: "جست‌وجوی سند",
  merge: "تصمیم‌گیری",
};
function DocumentLink({ url }: { url: string }) {
  const [doc, setDoc] = useState<Row | null>(null);
  const [error, setError] = useState("");
  async function toggle() {
    if (doc) return setDoc(null);
    try {
      setError("");
      setDoc(await api(url, { headers: { Accept: "application/json" } }));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  if (!/^\/docs\/[a-z0-9-]+(?:#[a-z0-9-]+)?$/.test(url)) return null;
  return <>
    <button aria-expanded={!!doc} onClick={toggle}>
      <BookOpen size={16} />{doc ? "بستن مستند" : "باز کردن مستند محصول"}
    </button>
    <Notice text={error} />
    {doc && <div className="productdoc"><strong>{doc.title}</strong>
      <p>{doc.body.split("\n").filter((line: string) => !line.startsWith("#")).join("\n")}</p>
    </div>}
  </>;
}

function Ownership({ t, lead, username, reload }: {
  t: Row; lead: boolean; username: string; reload: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const allowed = !t.assignee || lead || t.assignee === username;
  const actions = t.resolved_at ? ["reopen"] : t.assignee ? ["resolve", "release"] : ["claim"];
  async function change(action: string) {
    setBusy(true);
    try {
      await api("/v1/tickets/" + t.id + "/actions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, revision: t.revision }),
      });
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return <section className="panel block ownership">
    <h3><UserRoundCheck /> پیگیری تیکت
      {t.resolved_at && <span className="closed">حل‌شده</span>}
    </h3>
    <p>{t.assignee ? <>مسئول پیگیری · <bdi>{t.assignee}</bdi></> : "بدون مسئول"}</p>
    <Notice text={error} />
    <div className="controls">
      {allowed && !error && actions.map((action, i) =>
        <button key={action} disabled={busy} className={i ? "" : "primary"}
          onClick={() => change(action)}>{fa(action)}</button>)}
      <button disabled={busy} className="quiet" onClick={reload}>بازخوانی</button>
    </div>
    {!!t.actions.length && <details>
      <summary>سابقهٔ پیگیری ({num(t.actions.length)})</summary>
      {t.actions.map((a: Row) => <small key={a.revision}>
        {fa(a.action)} · <bdi>{a.actor}</bdi> · {stamp(a.at)}
      </small>)}
    </details>}
  </section>;
}

export function Ticket({ id, lead, username }: { id: string; lead: boolean; username: string }) {
  const [version, refresh] = useState(0);
  const { data: t, error } = useLoad(
      "/v1/tickets/" + id,
      version,
      (r) => !terminal(r.status),
    ),
    [copied, copy] = useState(""),
    [usage, showUsage] = useState(false);
  if (!t)
    return (
      <>
        <Notice text={error} />
        {!error && "در حال دریافت تیکت…"}
      </>
    );
  const o = t.outcome || {},
    refs = o.evidence || [];
  return (
    <>
      <div className="heading">
        <div>
          <a className="back" href="#/tickets">
            تیکت‌ها / {id.slice(0, 8)}
          </a>
          <h1>{t.description}</h1>
          {(playground || cloud) && <a className="tryagain" href="#/new">تحلیل یک گزارش دیگر ←</a>}
        </div>
        <Badge value={t.status} />
      </div>
      <Notice text={error} />
      <div className="detailgrid">
        <div>
          {t.status === "Needs Human Review" && (
            <section className="panel block review">
              <h3>نیاز به اطلاعات بیشتر</h3>
              <p>{o.question || "ورودی طبق سیاست نگهداری حذف شده است."}</p>
              <small>
                {(
                  {
                    irrelevant_image: "تصویر نامرتبط",
                    insufficient_evidence: "شاهد ناکافی",
                    conflicting_evidence: "تعارض شواهد",
                    unverified_debits: "وضعیت برداشت تأیید نشده است",
                  } as Record<string, string>
                )[o.reason] || o.reason}
              </small>
            </section>
          )}
          {t.status === "Ready" && (
            <section className="panel block">
              <h3>
                <FileSearch />
                نتیجهٔ تریاژ
              </h3>
              <div className="facts">
                <div>
                  <small>شدت</small>
                  <Badge value={o.severity} />
                </div>
                <div>
                  <small>تیم مسئول</small>
                  <strong>{fa(o.owner_team)}</strong>
                </div>
              </div>
              <h4>فرضیهٔ علت</h4>
              <p>{o.root_cause_hypothesis || "متن حذف شده است."}</p>
              <h4>قدم بعدی</h4>
              <p>{o.next_action || "—"}</p>
              {o.related_doc_url && (
                <DocumentLink url={o.related_doc_url} />
              )}
            </section>
          )}
          <section className="panel block">
            <h3>
              <Code2 />
              شواهد ثبت‌شده
            </h3>
            {refs.length ? (
              refs.map((e: Row) => (
                <div className="evidence" key={e.id}>
                  <small dir="ltr">
                    {e.id} · {e.source}
                  </small>
                  <pre dir="auto">{e.quote}</pre>
                </div>
              ))
            ) : (
              <p>
                {terminal(t.status)
                  ? "شاهد قابل نمایش وجود ندارد."
                  : "نتیجهٔ پردازش اینجا نمایش داده می‌شود."}
              </p>
            )}
          </section>
          {o.customer_reply_draft && (
            <section className="panel block">
              <h3>پیش‌نویس پاسخ مشتری</h3>
              <p>{o.customer_reply_draft}</p>
              <button
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(o.customer_reply_draft);
                    copy("کپی شد");
                  } catch {
                    copy("متن را انتخاب و کپی کنید");
                  }
                }}
              >
                <Clipboard size={15} />
                {copied || "کپی پاسخ"}
              </button>
            </section>
          )}
        </div>
        <div>
          {terminal(t.status) && <Ownership t={t} lead={lead} username={username}
            reload={() => refresh((v) => v + 1)} />}
          <section className="panel block">
            <h3>
              <Clock3 />
              مسیر پردازش
            </h3>
            {!playground && !cloud && <p>انتظار تا اولین پردازش: {elapsed(t.created_at, t.history.find((e: Row) => e.event === "started")?.at)}</p>}
            {terminal(t.status) && <p>زمان ثبت تا نتیجه: {elapsed(t.created_at, t.updated_at)}</p>}
            <div className="timeline">
              {t.history.map((e: Row, i: number) => (
                <div key={i}>
                  <i>{e.event === "completed" ? <Check size={11} /> : null}</i>
                  <strong>{stages[e.stage] || e.stage}</strong>
                  <small>
                    {(
                      {
                        queued: "در صف",
                        started: "شروع",
                        completed: "تکمیل",
                        retry: "تلاش مجدد",
                        stopped: "توقف",
                        lease_expired: "انقضای مالکیت",
                      } as Row
                    )[e.event] || e.event}{" "}
                    · {stamp(e.at)}
                  </small>
                </div>
              ))}
            </div>
          </section>
          {!cloud && !playground && terminal(t.status) && <Publish id={id} />}
          {lead && terminal(t.status) && (
            <section className="panel block">
              <button onClick={() => showUsage(!usage)}>
                <Wallet size={16} />
                مصرف این تیکت
              </button>
              {usage && <Calls id={id} />}
            </section>
          )}
        </div>
      </div>
    </>
  );
}
function Calls({ id }: { id: string }) {
  const { data, error } = useLoad("/v1/tickets/" + id + "/usage");
  return (
    <>
      <Notice text={error} />
      {data?.map((r: Row, i: number) => (
        <div className="call" key={i}>
          <strong>
            {stages[r.stage]} · تلاش {num(r.attempt)}
          </strong>
          <small dir="ltr">
            {r.model} · {r.tariff}
          </small>
          <span>
            {!cloud && <>{r.cost_usd == null ? "هزینه نامعلوم" : money(r.cost_usd) + " دلار"}{" "}
            · {num(r.input_tokens)} ورودی / {num(r.output_tokens)} خروجی ·{" "}
            {num(r.cached_tokens)} کش‌شده ·{" "}</>}
            {r.ended_at
              ? num(
                  new Date(r.ended_at).getTime() -
                    new Date(r.started_at).getTime(),
                ) + " میلی‌ثانیه"
              : "زمان پایان نامعلوم"}
          </span>
        </div>
      ))}
    </>
  );
}
export function Dashboard() {
  const [days, setDays] = useState(7),
    { data: r, error } = useLoad("/v1/metrics?days=" + days);
  if (cloud) return <>
    <div className="heading"><h1>پایش سرویس</h1></div>
    <Notice text={error} />
    {r && <section className="panel block">
      <h3>فعالیت همین نشست</h3>
      <div className="facts">
        <span>ثبت‌شده · {num(r.tickets)}</span><span>حل‌شده · {num(r.resolved)}</span>
        <span>بررسی انسانی · {num(r.reviews)}</span>
      </div>
      <p>میانگین زمان تحلیل در سرور · {num(r.analysis_seconds * 1000)} میلی‌ثانیه</p>
      {r.stages.map((s: Row) => <div key={s.stage} className="pair">
        <span>{stages[s.stage]}</span><strong>{num(s.count)} اجرا</strong>
      </div>)}
      {!r.tickets && <a href="#/new">اولین گزارش را تحلیل کنید ←</a>}
    </section>}
  </>;
  return (
    <>
      <div className="heading">
        <h1>پایش سرویس</h1>
        <select
          aria-label="بازهٔ زمانی"
          value={days}
          onChange={(e) => setDays(+e.target.value)}
        >
          {[1, 7, 30].map((v) => (
            <option value={v} key={v}>
              {num(v)} روز اخیر
            </option>
          ))}
        </select>
      </div>
      <Notice text={error} />
      {r && (
        <>
          <div className="stats">
            {[
              [Layers3, "تیکت ثبت‌شده", num(r.tickets)],
              [Timer, "میانگین انتظار صف", num(r.queue_seconds) + " ثانیه"],
              [Clock3, "میانگین زمان کل", num(r.total_seconds) + " ثانیه"],
              [Wallet, "هزینهٔ معلوم", money(r.known_usd) + " دلار"],
            ].map(([Icon, title, value]: any) => (
              <section className="panel metric" key={title}>
                <Icon size={20} />
                <small>{title}</small>
                <strong>{value}</strong>
              </section>
            ))}
          </div>
          <div className="detailgrid">
            <section className="panel block">
              <h3>پایداری مراحل</h3>
              <table>
                <thead>
                  <tr>
                    <th>مرحله</th>
                    <th>تلاش مجدد</th>
                    <th>خطا</th>
                  </tr>
                </thead>
                <tbody>
                  {r.stages.map((s: Row) => (
                    <tr key={s.stage}>
                      <td>{stages[s.stage]}</td>
                      <td>{num(s.retries)}</td>
                      <td>{num(s.errors)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p>
                ارجاع انسانی: {num(r.reviews)} از {num(r.finished)} تیکت پایانی
                · {r.finished ? num((100 * r.reviews) / r.finished) + "٪" : "—"}
              </p>
              <p>میانگین زمان تحلیل: {num(r.analysis_seconds)} ثانیه</p>
            </section>
            <section className="panel block">
              <h3>مصرف مدل</h3>
              {[
                ["فراخوانی‌ها", r.calls],
                ["توکن ورودی عادی", r.input_tokens],
                ["توکن کش‌شده", r.cached_tokens],
                ["توکن خروجی", r.output_tokens],
                ["تماس با هزینهٔ نامعلوم", r.unknown_calls],
                ["توکن ایندکس مشترک", r.shared_index.tokens],
                ["هزینهٔ ایندکس مشترک (دلار)", r.shared_index.known_usd],
              ].map(([k, v]) => (
                <div className="pair" key={k}>
                  <span>{k}</span>
                  <strong>
                    {k === "هزینهٔ ایندکس مشترک (دلار)" ? money(v) : num(v)}
                  </strong>
                </div>
              ))}
            </section>
          </div>
        </>
      )}
    </>
  );
}
