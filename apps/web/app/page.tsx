"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";

type QueueRow = {
  id: string; channel: string; awb: string; brand: string; reason: string; language: string;
  state: string; created_at: number; owner: string | null; lease_until: number | null;
};
type Detail = QueueRow & {
  attempted_at: number; destination: string | null;
  proposal: { action: string; payload: Record<string, string> } | null;
  messages: { id: number; at: number; role: string; text: string; status: string }[];
  writes: { action: string; status: string }[];
  timeline: { id: number; at: number; kind: string; data: Record<string, unknown> }[];
};
type Metrics = Record<string, number | null>;
type Gate = { enabled: boolean; configured: boolean };
type Tab = "queue" | "intake" | "reporting";

const reasons = ["CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "ADDRESS_ISSUE", "COD_NOT_READY", "CUSTOMER_REFUSED", "NOT_ORDERED"];
const states = ["COLLECTING_DETAILS", "AWAITING_CONFIRMATION", "EXECUTING_WRITE", "RESOLVED", "HANDED_TO_OPS", "RTO_CONFIRMED", "OPTED_OUT", "CLOSED_ABUSE"];
const languages = { en: "English", hinglish: "Hinglish", hi: "Hindi", ta: "Tamil" };
const title = (value: string) => value.toLowerCase().replaceAll("_", " ").replace(/^./, char => char.toUpperCase());
const time = (value: number) => new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit" }).format(value * 1000);
const currency = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
const percent = (value: number | null | undefined) => value == null ? "—" : (value * 100).toFixed(1) + "%";

async function api<T>(token: string, path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch("/api/" + path, {
    method, headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? title(data.detail) : "Request failed");
  return data;
}

export default function Home() {
  const [token, setToken] = useState("");
  const [access, setAccess] = useState("");
  const [tab, setTab] = useState<Tab>("queue");
  const [rows, setRows] = useState<QueueRow[]>([]);
  const [metrics, setMetrics] = useState<Metrics>({});
  const [gate, setGate] = useState<Gate | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [selected, setSelected] = useState("");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [offset, setOffset] = useState(0);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [toggling, setToggling] = useState(false);
  const [showTimeline, setShowTimeline] = useState(false);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    if (!access) return;
    const params = new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== ""));
    params.set("limit", "25");
    params.set("offset", String(offset));
    const [items, counts, messaging] = await Promise.all([
      api<QueueRow[]>(access, "ops/conversations?" + params),
      api<Metrics>(access, "ops/metrics"),
      api<Gate>(access, "ops/messaging"),
    ]);
    setRows(items);
    setMetrics(counts);
    setGate(messaging);
    if (selected && tab === "queue") setDetail(await api<Detail>(access, "ops/conversations/" + selected));
    setLoading(false);
  }, [access, filters, offset, selected, tab]);

  useEffect(() => {
    if (!access) return;
    const update = () => void refresh().catch(err => setError(err.message));
    const initial = window.setTimeout(update, 0);
    const interval = window.setInterval(update, 15000);
    return () => { window.clearTimeout(initial); window.clearInterval(interval); };
  }, [access, refresh]);

  async function run(action: () => Promise<void>) {
    setError("");
    setNotice("");
    setBusy(true);
    try { await action(); }
    catch (err) { setError(err instanceof Error ? err.message : "Request failed"); }
    finally { setBusy(false); }
  }

  function login(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      setGate(await api<Gate>(token, "ops/messaging"));
      setAccess(token);
      setToken("");
    });
  }

  async function toggle() {
    if (!gate || toggling) return;
    setToggling(true);
    setError("");
    try {
      const next = await api<{ enabled: boolean }>(access, "ops/messaging", "PUT", { enabled: !gate.enabled });
      setGate({ ...gate, ...next });
      setNotice(next.enabled ? "Live messaging enabled." : "Live messaging paused.");
    } catch (err) { setError(err instanceof Error ? err.message : "Could not change messaging state"); }
    finally { setToggling(false); }
  }

  function filter(name: string, value: string) {
    setFilters(current => ({ ...current, [name]: value }));
    setOffset(0);
  }

  function choose(id: string) {
    setDetail(null);
    setSelected(id);
    setMessage("");
    setShowTimeline(false);
  }

  function operator(action: "take" | "release" | "message") {
    if (!detail) return;
    void run(async () => {
      setDetail(await api<Detail>(access, "ops/conversations/" + detail.id + "/" + action, "POST", action === "message" ? { text: message } : undefined));
      if (action === "message") setMessage("");
      await refresh();
    });
  }

  function intake(event: FormEvent<HTMLFormElement>, live: boolean) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void run(async () => {
      const payload = live ? {
        awb: data.get("awb"), destination: data.get("destination"), opted_in: data.get("opt_in") === "on",
        approval_reference: data.get("approval"), language: data.get("language") || null,
      } : { awb: data.get("awb") };
      const result = await api<{ conversation_id: string }>(access, live ? "ops/live" : "ops/sandbox", "POST", payload);
      choose(result.conversation_id);
      setTab("queue");
      setNotice(live ? "Approved shipment queued." : "Sandbox conversation opened.");
    });
  }

  function sandboxReply(event: FormEvent) {
    event.preventDefault();
    if (!detail) return;
    void run(async () => {
      await api(access, "ops/sandbox/" + detail.id + "/messages", "POST", { text: message });
      setMessage("");
      await refresh();
    });
  }

  if (!access) return <main className="signin">
    <div className="signin-panel">
      <Brand />
      <h1>Operations sign-in</h1>
      <p>Enter your operations access token to open Dellivery.</p>
      <form onSubmit={login} className="form">
        <label>Access token<input type="password" autoComplete="off" value={token} onChange={event => setToken(event.target.value)} required /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>Open operations</button>
      </form>
    </div>
  </main>;

  const headline = tab === "queue" ? "Failed delivery queue" : tab === "intake" ? "Shipment intake" : "Pilot reporting";
  const inLease = !!detail?.owner && (detail.lease_until ?? 0) > Date.now() / 1000;
  const final = detail && ["RESOLVED", "RTO_CONFIRMED", "OPTED_OUT", "CLOSED_ABUSE", "EXECUTING_WRITE"].includes(detail.state);

  return <div className="shell">
    <aside className="sidebar">
      <Brand />
      <nav aria-label="Operations">
        {([["queue", "Delivery queue", "▤"], ["intake", "Shipment intake", "＋"], ["reporting", "Pilot reporting", "▥"]] as const).map(([key, label, icon]) =>
          <button key={key} aria-current={tab === key ? "page" : undefined} onClick={() => setTab(key)}><span aria-hidden="true">{icon}</span>{label}</button>
        )}
      </nav>
      <button className="signout" onClick={() => {
        setAccess(""); setRows([]); setMetrics({}); setDetail(null); setSelected(""); setGate(null); setNotice("");
      }}>Sign out</button>
    </aside>
    <main className="workspace">
      <header className="topline">
        <div><div className="eyebrow">Last-mile operations</div><h1>{headline}</h1></div>
        <div className="gate">
          <span className={gate?.enabled ? "active-dot" : "paused-dot"} aria-hidden="true" />
          <span>{gate?.enabled ? "Live messaging on" : "Live messaging paused"}</span>
          <button className={gate?.enabled ? "danger" : "secondary"} onClick={() => void toggle()}
            disabled={toggling || !gate || (!gate.enabled && !gate.configured)}>
            {gate?.enabled ? "Pause all live sends" : "Enable live messaging"}
          </button>
        </div>
      </header>
      {error && <p className="error alert" role="alert">{error} <button onClick={() => setError("")}>Dismiss</button></p>}
      {notice && <p className="notice alert" role="status">{notice}</p>}
      {tab !== "intake" && <section className="metric-grid" aria-label="Live pilot metrics">
        <Metric label="Shipments contacted" value={metrics.contacted ?? "—"} detail={`${metrics.contacted_within_30m ?? 0} contacted within 30 min`} />
        <Metric label="RTO rate" value={percent(metrics.rto_rate)} detail={`${metrics.rto_confirmed ?? 0} RTO confirmed / ${metrics.contacted ?? 0} contacted`} />
        <Metric label="Reattempt success" value={percent(metrics.reattempt_success)} detail={`${metrics.successful_reattempts ?? 0} delivered / ${metrics.confirmed_reattempts ?? 0} confirmed`} />
        <Metric label="Cost per rescue" value={metrics.cost_per_rescue_inr == null ? "—" : currency.format(metrics.cost_per_rescue_inr)} detail={`${metrics.rescued ?? 0} successful rescues`} />
      </section>}
      {tab === "queue" && <section className="queue-layout">
        <div className="panel queue-panel">
          <div className="panel-heading"><h2>Conversations</h2><button className="secondary" onClick={() => void run(refresh)}>Refresh</button></div>
          <div className="filters">
            <Filter label="Channel" values={["live", "sandbox"]} change={value => filter("channel", value)} value={filters.channel} />
            <Filter label="State" values={states} change={value => filter("status", value)} value={filters.status} />
            <Filter label="Reason" values={reasons} change={value => filter("reason", value)} value={filters.reason} />
            <Filter label="Language" values={Object.keys(languages)} change={value => filter("language", value)} value={filters.language} names={languages} />
            <details className="more-filters"><summary>More filters</summary>
              <div className="filters">
                <input aria-label="Brand" placeholder="Brand" value={filters.brand ?? ""} onChange={event => filter("brand", event.target.value)} />
                <input type="number" min="0" aria-label="Minimum age in minutes" placeholder="Min age (min)" value={filters.minimum_age_minutes ?? ""} onChange={event => filter("minimum_age_minutes", event.target.value)} />
                <Filter label="TMS write" values={["pending", "failed", "uncertain", "applied", "reconciled"]} change={value => filter("write_status", value)} value={filters.write_status} />
                <Filter label="Takeover" values={["true", "false"]} change={value => filter("takeover", value)} value={filters.takeover} names={{ true: "Taken over", false: "No takeover" }} />
                <Filter label="Resolution" values={["true", "false"]} change={value => filter("resolved", value)} value={filters.resolved} names={{ true: "Resolved", false: "Unresolved" }} />
              </div>
            </details>
          </div>
          {rows.length === 0 && <p className="empty-inline">{loading ? "Loading conversations…" : "No conversations match these filters."}</p>}
          <ul className="queue-list">
            {rows.map(row => <li key={row.id}>
              <button className={selected === row.id ? "selected" : ""} onClick={() => choose(row.id)}>
                <span><strong>{row.awb}</strong><small>{row.brand || "Unassigned brand"} · {title(row.channel)}</small></span>
                <span className="row-state"><b>{title(row.state)}</b><small>{title(row.reason)}</small></span>
              </button>
            </li>)}
          </ul>
          <div className="pagination">
            <button className="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 25))}>Previous</button>
            <button className="secondary" disabled={rows.length < 25} onClick={() => setOffset(offset + 25)}>Next</button>
          </div>
        </div>
        <section className="panel detail-panel" aria-label="Conversation detail">
          {detail ? <>
            <div className="panel-heading">
              <div><h2>{detail.awb}</h2><p className="muted">{title(detail.reason)} · {languages[detail.language as keyof typeof languages] ?? detail.language}{detail.destination ? " · " + detail.destination : ""}</p></div>
              <button className="secondary" onClick={() => setShowTimeline(!showTimeline)}>{showTimeline ? "Messages" : "Timeline"}</button>
            </div>
            {detail.proposal && <div className="proposal"><strong>Proposed {title(detail.proposal.action).toLowerCase()}</strong><span>{Object.entries(detail.proposal.payload).filter(([key]) => key !== "note").map(([, value]) => value).join(" · ")}</span></div>}
            {detail.writes.length > 0 && <div className="write-list">{detail.writes.map((write, index) => <span key={index}>{title(write.action)} · {title(write.status)}</span>)}</div>}
            {showTimeline ? <ol className="timeline">{detail.timeline.map(item => <li key={item.id}><time>{time(item.at)}</time><div>{title(item.kind)}{typeof item.data.status === "string" && <small>{title(item.data.status)}</small>}</div></li>)}</ol>
              : <div className="thread">{detail.messages.map(item => <article key={item.id} className={"bubble " + item.role}><small>{title(item.role)} · {time(item.at)}{item.status !== "recorded" ? " · " + title(item.status) : ""}</small><p>{item.text}</p></article>)}</div>}
            {!final && <div className="composer">
              <button className="secondary" disabled={busy} onClick={() => operator(inLease ? "release" : "take")}>{inLease ? "Release takeover" : "Take over"}</button>
              {inLease && <form onSubmit={event => { event.preventDefault(); operator("message"); }}><input aria-label="Operator reply" required maxLength={2000} value={message} onChange={event => setMessage(event.target.value)} placeholder="Write an operator reply" /><button className="primary" disabled={busy || (detail.channel === "live" && !gate?.enabled)}>Send</button></form>}
              {!inLease && detail.channel === "sandbox" && <form onSubmit={sandboxReply}><input aria-label="Sandbox customer reply" required maxLength={2000} value={message} onChange={event => setMessage(event.target.value)} placeholder="Simulate a customer reply" /><button className="primary" disabled={busy}>Send</button></form>}
            </div>}
            {detail.channel === "live" && <details className="outcome">
              <summary>Record delivery outcome</summary>
              <form className="form" onSubmit={event => {
                event.preventDefault();
                const data = new FormData(event.currentTarget);
                void run(async () => {
                  await api(access, "ops/conversations/" + detail.id + "/outcome", "PUT", {
                    outcome: data.get("outcome"), rescued: data.get("rescued") === "on", evidence_reference: data.get("reference"),
                  });
                  setNotice("Delivery outcome recorded.");
                  await refresh();
                });
              }}>
                <select name="outcome" aria-label="Delivery outcome"><option value="reattempt_delivered">Reattempt delivered</option><option value="delivered">Delivered</option><option value="delivery_failed">Delivery failed</option></select>
                <label>Evidence reference<input name="reference" required maxLength={128} /></label>
                <label className="check"><input type="checkbox" name="rescued" /> Successfully rescued</label>
                <button className="secondary" disabled={busy}>Record outcome</button>
              </form>
            </details>}
          </> : <div className="empty-detail"><span aria-hidden="true">▤</span><h2>{selected ? "Loading conversation…" : "Select a conversation"}</h2><p>Customer messages, shipment updates, and the audit timeline appear here.</p></div>}
        </section>
      </section>}
      {tab === "intake" && <section className="intake-grid">
        <div className="panel form-panel"><h2>Approve live outreach</h2><p className="muted">Add an opted-in shipment from the pilot list.</p>
          <form className="form" onSubmit={event => intake(event, true)}>
            <label>Shipment AWB<input required name="awb" maxLength={100} /></label>
            <label>Messaging destination<input required name="destination" type="tel" placeholder="+91…" /></label>
            <label>Approval reference<input required name="approval" maxLength={128} /></label>
            <label>Preferred language<select name="language"><option value="">From shipment</option>{Object.entries(languages).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
            <label className="check"><input required type="checkbox" name="opt_in" /> The customer opted in to delivery updates</label>
            <button className="primary" disabled={busy || !gate?.configured}>Queue live shipment</button>
          </form>
          {!gate?.configured && <p className="muted">Configure the live sender and TMS to enable this form.</p>}
        </div>
        <div className="panel form-panel"><h2>Open sandbox conversation</h2><p className="muted">Use an AWB from the configured TMS sandbox tenant.</p>
          <form className="form" onSubmit={event => intake(event, false)}>
            <label>Sandbox AWB<input required name="awb" maxLength={100} /></label>
            <button className="primary" disabled={busy}>Open sandbox</button>
          </form>
        </div>
      </section>}
      {tab === "reporting" && <section className="intake-grid">
        <div className="panel form-panel"><h2>Live pilot activity</h2><dl className="stat-list">
          <div><dt>Responded</dt><dd>{metrics.responded ?? "—"}</dd></div><div><dt>Resolved</dt><dd>{metrics.resolved ?? "—"}</dd></div>
          <div><dt>Rescued</dt><dd>{metrics.rescued ?? "—"}</dd></div><div><dt>Rescue rate</dt><dd>{percent(metrics.rescue_rate)}</dd></div>
          <div><dt>Median time to resolve</dt><dd>{metrics.median_resolution_seconds == null ? "—" : Math.round(metrics.median_resolution_seconds / 60) + " min"}</dd></div>
          <div><dt>Human takeover rate</dt><dd>{percent(metrics.takeover_rate)}</dd></div>
        </dl></div>
        <div className="panel form-panel"><h2>Pilot operating cost</h2><p className="muted">{metrics.pilot_cost_paise == null ? "No operating cost recorded." : "Total recorded: " + currency.format(metrics.pilot_cost_paise / 100)}</p>
          <form className="form" onSubmit={event => {
            event.preventDefault();
            const value = Number(new FormData(event.currentTarget).get("cost"));
            void run(async () => {
              await api(access, "ops/pilot-cost", "PUT", { paise: Math.round(value * 100) });
              setNotice("Pilot cost recorded.");
              await refresh();
            });
          }}>
            <label>Total pilot cost (INR)<input type="number" name="cost" min="0" step="0.01" required /></label>
            <button className="primary" disabled={busy}>Update cost</button>
          </form>
          <p className="muted">Cost per rescue is total pilot operating cost divided by successfully rescued shipments.</p>
        </div>
      </section>}
    </main>
  </div>;
}

function Brand() {
  return <div className="brand"><span className="brand-mark" aria-hidden="true">D</span><strong>Dellivery</strong></div>;
}

function Metric({ label, value, detail }: { label: string; value: string | number; detail: string }) {
  return <article className="metric"><h2>{label}</h2><strong>{value}</strong><p>{detail}</p></article>;
}

function Filter({ label, values, change, value, names }: {
  label: string; values: readonly string[]; change: (value: string) => void; value?: string; names?: Record<string, string>;
}) {
  return <select aria-label={label} value={value ?? ""} onChange={event => change(event.target.value)}>
    <option value="">{label}</option>{values.map(item => <option key={item} value={item}>{names?.[item] ?? title(item)}</option>)}
  </select>;
}
