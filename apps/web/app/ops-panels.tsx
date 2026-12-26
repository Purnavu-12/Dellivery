import { useState, type FormEvent, type ReactNode } from "react";
import {
  ArrowClockwiseIcon, ArrowSquareOutIcon, ChartLineUpIcon, ChatCircleTextIcon, CheckCircleIcon,
  ClockIcon, CopyIcon, DatabaseIcon, LinkIcon, PlugIcon, TruckIcon, WhatsappLogoIcon,
} from "@phosphor-icons/react";
import { api, Badge, currency, date, errorText, languages, percent, time, title, type Detail, type Gate, type IntegrationState, type Metrics } from "./chat-ui";

type Run = (task: () => Promise<void>) => void;

export function Intake({ access, gate, busy, run, open }: {
  access: string; gate: Gate | null; busy: boolean; run: Run; open: (id: string) => void;
}) {
  function submit(event: FormEvent<HTMLFormElement>, live: boolean) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const payload = live ? {
      awb: String(form.get("awb")).trim(), destination: form.get("destination"), opted_in: form.get("opt_in") === "on",
      approval_reference: form.get("approval"), language: form.get("language") || null,
    } : { awb: String(form.get("awb")).trim() };
    run(async () => {
      const result = await api<{ conversation_id: string }>(access, live ? "ops/live" : "ops/sandbox", "POST", payload);
      open(result.conversation_id);
    });
  }
  return <div className="page-grid">
    <section className="panel form-panel">
      <span className="panel-icon purple"><ChatCircleTextIcon size={22} weight="duotone" /></span>
      <h2>Open a web chat</h2><p>Start from a failed delivery in your TMS sandbox. Share the customer link from its conversation.</p>
      <form className="form" onSubmit={event => submit(event, false)}>
        <label>Sandbox AWB<input required name="awb" maxLength={100} placeholder="Enter shipment AWB" /></label>
        {gate?.sandbox_enabled === false && <p className="muted">Enable Web Chat in Integrations to open sandbox cases.</p>}
        <button className="primary" disabled={busy || gate?.sandbox_enabled === false}>Open sandbox</button>
      </form>
    </section>
    <section className="panel form-panel">
      <span className="panel-icon green"><WhatsappLogoIcon size={22} weight="duotone" /></span>
      <h2>Approve WhatsApp outreach</h2><p>Queue an approved opening message for an opted-in pilot shipment.</p>
      <form className="form" onSubmit={event => submit(event, true)}>
        <label>Shipment AWB<input required name="awb" maxLength={100} /></label>
        <label>Messaging destination<input required name="destination" type="tel" placeholder="+91…" /></label>
        <label>Approval reference<input required name="approval" maxLength={128} /></label>
        <label>Preferred language<select name="language"><option value="">From shipment</option>{Object.entries(languages).map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></label>
        <label className="check"><input required type="checkbox" name="opt_in" /> Customer opted in to delivery updates</label>
        {!gate?.configured && <p className="muted">Configure the live sender and TMS in Integrations.</p>}
        {gate?.can_manage_live === false && <p className="muted">A pilot lead must approve outreach.</p>}
        <button className="primary" disabled={busy || !gate?.configured || gate.can_manage_live === false}>Queue live shipment</button>
      </form>
    </section>
  </div>;
}

export function Reporting({ access, metrics, busy, canRecordCost, run, refresh }: {
  access: string; metrics: Metrics; busy: boolean; canRecordCost: boolean; run: Run; refresh: () => Promise<void>;
}) {
  const measures = [
    ["Contacted", metrics.contacted, "Distinct shipments reached"],
    ["Resolved", metrics.resolved, "Verified TMS outcomes"],
    ["Rescue rate", percent(metrics.rescue_rate), (metrics.rescued ?? 0) + " verified rescues"],
    ["Median time to resolve", metrics.median_resolution_seconds == null ? null : Math.round(metrics.median_resolution_seconds / 60) + " min", "Failed attempt to verified outcome"],
    ["RTO rate", percent(metrics.rto_rate), (metrics.rto_confirmed ?? 0) + " returns confirmed"],
    ["Completed returns", metrics.rto_completed, "Carrier-confirmed returns to origin"],
    ["Reattempt success", percent(metrics.reattempt_success), (metrics.successful_reattempts ?? 0) + " delivered of " + (metrics.confirmed_reattempts ?? 0) + " confirmed"],
    ["Cost per rescue", metrics.cost_per_rescue_inr == null ? null : currency.format(metrics.cost_per_rescue_inr), "Pilot cost per verified rescue"],
    ["Takeover rate", percent(metrics.takeover_rate), (metrics.responded ?? 0) + " shipments responded to outreach"],
  ];
  return <>
    <section className="metric-grid" aria-label="Live pilot metrics">{measures.map(([label, value, note]) =>
      <article className="panel metric" key={label}><h2>{label}</h2><strong>{value ?? "—"}</strong><p>{note}</p></article>)}</section>
    <section className="panel form-panel cost-panel">
      <span className="panel-icon purple"><ChartLineUpIcon size={22} weight="duotone" /></span>
      <h2>Pilot operating cost</h2><p>{metrics.pilot_cost_paise == null ? "No operating cost recorded." : "Total recorded " + currency.format(metrics.pilot_cost_paise / 100)}</p>
      {canRecordCost && <form className="form" onSubmit={event => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        run(async () => {
          await api(access, "ops/pilot-cost", "PUT", { paise: Math.round(Number(data.get("cost")) * 100) });
          await refresh();
        });
      }}>
        <label>Total pilot cost (INR)<input name="cost" type="number" min="0" max="1000000000" step="0.01" required /></label>
        <button className="primary" disabled={busy}>Update cost</button>
      </form>}
    </section>
  </>;
}

export function Integrations({ access, data, busy, run, refresh, openIntake }: {
  access: string; data: IntegrationState | null; busy: boolean; run: Run; refresh: () => Promise<void>; openIntake: () => void;
}) {
  const [verified, setVerified] = useState<number | null>(null);
  const [expanded, setExpanded] = useState("");
  if (!data) return <div className="panel form-panel"><h2>Connection status</h2><button className="secondary" disabled={busy} onClick={() => run(refresh)}><ArrowClockwiseIcon size={17} />Refresh status</button></div>;
  function setup(name: string, instructions: ReactNode) {
    return <><button className="secondary" aria-expanded={expanded === name} onClick={() => setExpanded(expanded === name ? "" : name)}>Setup details</button>
      {expanded === name && <div className="integration-setup">{instructions}</div>}</>;
  }
  return <div className="integration-view">
    <div className="integration-toolbar"><span><PlugIcon size={16} /> {Number(data.web.enabled) + Number(data.tms.configured) + Number(data.whatsapp.configured)} of 3 configured</span><button className="secondary" disabled={busy} onClick={() => run(refresh)}><ArrowClockwiseIcon size={16} />Refresh status</button></div>
    {data.worker && <p role="status" className="muted">
      {data.worker.healthy ? "Background worker active." : "Background worker has not checked in. Queued work may be delayed."}
      {data.worker.due_jobs > 0 && " Jobs due: " + data.worker.due_jobs + "."}
    </p>}
    <div className="integration-grid">
      <section className="panel form-panel integration-card">
        <div className="integration-head"><span className="panel-icon purple"><ChatCircleTextIcon size={24} weight="duotone" /></span><Badge tone={data.web.enabled ? "green" : "neutral"}>{data.web.enabled ? "Enabled" : "Disabled"}</Badge></div>
        <h2>Web Chat</h2><p>Shipment-specific customer chat with four languages and operator takeover. Runs against the sandbox.</p>
        <div className="connection-meta">{data.web.last_activity ? "Last link · " + date(data.web.last_activity) + " at " + time(data.web.last_activity) : "No customer links generated"}</div>
        <div className="integration-actions">{data.web.enabled ? <button className="primary" onClick={openIntake}>Open a shipment<ArrowSquareOutIcon size={15} /></button> :
          setup("web", <p>Set <code>SANDBOX_ENABLED=true</code> on the API and restart it. Configure TMS Sandbox before opening a shipment.</p>)}</div>
      </section>
      <section className="panel form-panel integration-card">
        <div className="integration-head"><span className="panel-icon blue"><DatabaseIcon size={24} weight="duotone" /></span><Badge tone={data.tms.configured ? "green" : "neutral"}>{data.tms.configured ? "Configured" : "Setup needed"}</Badge></div>
        <h2>TMS Sandbox</h2><p>Read failed deliveries and write confirmed shipment outcomes into the test tenant.</p>
        <div className="connection-meta">{verified ? <span><CheckCircleIcon size={16} /> Verified at {time(verified)}</span> : "Intake · " + data.tms.intake}
          {data.tms.last_activity && <span>Last intake · {date(data.tms.last_activity)}</span>}</div>
        <div className="integration-actions">
          {data.tms.configured && <button className="primary" disabled={busy} onClick={() => run(async () => {
            const result = await api<{ verified_at: number }>(access, "ops/integrations/tms/check", "POST");
            setVerified(result.verified_at);
          })}>Test connection</button>}
          {setup("tms", <p>Set <code>TMS_SANDBOX_KEY</code> in the server environment. Set <code>POLL_SANDBOX=true</code> and run the worker for automatic intake.</p>)}
        </div>
      </section>
      <section className="panel form-panel integration-card">
        <div className="integration-head"><span className="panel-icon green"><WhatsappLogoIcon size={24} weight="duotone" /></span><Badge tone={data.whatsapp.enabled ? "green" : data.whatsapp.configured ? "amber" : "neutral"}>
          {data.whatsapp.enabled ? "Sending enabled" : data.whatsapp.configured ? "Paused" : "Setup needed"}</Badge></div>
        <h2>WhatsApp Business</h2><p>Send approved outreach and receive replies and delivery receipts through the existing business adapter.</p>
        <div className="connection-meta">{data.whatsapp.last_activity ? "Last receipt · " + date(data.whatsapp.last_activity) + " at " + time(data.whatsapp.last_activity) : "No provider receipts recorded"}</div>
        <div className="integration-actions">{setup("whatsapp", <>
          <p>Configure the registered sender, localized templates, app secret, verify token, and live TMS in the server environment. Set <code>LIVE_CONFIGURED=true</code> after setup.</p>
          <p>Provider callback <code>/api/whatsapp/webhook</code></p>
        </>)}</div>
      </section>
    </div>
  </div>;
}

export function Inspector({ detail, access, busy, run, refresh, notify, webEnabled }: {
  detail: Detail; access: string; busy: boolean; run: Run; refresh: () => Promise<void>; notify: (message: string) => void; webEnabled: boolean;
}) {
  const [tab, setTab] = useState<"overview" | "timeline">("overview");
  const [issued, setIssued] = useState<{ url: string; expiresAt: number } | null>(null);
  const expiry = detail.chat_link_expires_at;
  const link = issued?.expiresAt === expiry ? issued : null;
  return <aside className="inspector" aria-label="Shipment details">
    <div className="inspector-heading"><TruckIcon size={20} weight="duotone" /><h2>Shipment details</h2></div>
    <div className="segmented" aria-label="Shipment view">
      <button aria-pressed={tab === "overview"} onClick={() => setTab("overview")}>Overview</button>
      <button aria-pressed={tab === "timeline"} onClick={() => setTab("timeline")}>Timeline</button>
    </div>
    <div className="inspector-scroll">
      {tab === "timeline" ? <ol className="timeline">{detail.timeline.map(item =>
        <li key={item.id}><span className="timeline-dot" /><div><strong>{title(item.kind)}</strong>
          <time>{date(item.at)} · {time(item.at)}</time>
          {typeof item.data.status === "string" && <p>{title(item.data.status)}</p>}
          {typeof item.data.reason === "string" && <p>{title(item.data.reason)}</p>}
        </div></li>)}</ol> : <>
        <dl className="shipment-data">
          <div><dt>Tracking ID</dt><dd className="code-value">{detail.awb}</dd></div>
          <div><dt>Brand</dt><dd>{detail.brand || "Unassigned"}</dd></div>
          <div><dt>Failed attempt</dt><dd>{date(detail.attempted_at)} · {time(detail.attempted_at)}</dd></div>
          <div><dt>Language</dt><dd>{languages[detail.language] ?? detail.language}</dd></div>
          {detail.destination && <div><dt>Recipient</dt><dd>{detail.destination}</dd></div>}
        </dl>
        <section className="inspector-section"><h3>TMS updates</h3>
          {detail.writes.length ? <ul className="write-list">{detail.writes.map((write, index) => <li key={index}>{title(write.action)}<Badge tone={["applied", "reconciled"].includes(write.status) ? "green" : "amber"}>{title(write.status)}</Badge></li>)}</ul> : <p className="muted">No shipment changes recorded.</p>}
        </section>
        {detail.channel === "sandbox" && webEnabled && <section className="inspector-section"><h3><LinkIcon size={16} /> Customer link</h3>
          <p className="muted">{expiry ? "Active until " + date(expiry) + " at " + time(expiry) : "Open this shipment in a separate customer chat."}</p>
          {link && <div className="link-field"><input aria-label="Customer chat link" readOnly value={link.url} onFocus={event => event.target.select()} />
            <button className="icon-button" title="Copy customer link" aria-label="Copy customer link" onClick={async () => {
              try { await navigator.clipboard.writeText(link.url); notify("Customer link copied."); }
              catch (error) { notify(errorText(error)); }
            }}><CopyIcon size={17} /></button></div>}
          <div className="link-actions">
            {link && <a className="secondary" href={link.url} target="_blank" rel="noreferrer">Open chat<ArrowSquareOutIcon size={15} /></a>}
            {!link && <button className="secondary" disabled={busy} onClick={() => run(async () => {
              const result = await api<{ token: string; expires_at: number }>(access, "ops/conversations/" + detail.id + "/chat-link", "POST");
              setIssued({ url: window.location.origin + "/chat#" + result.token, expiresAt: result.expires_at });
              await refresh();
            })}>{expiry ? "Replace link" : "Generate link"}</button>}
            {expiry && <button className="text-button" disabled={busy} onClick={() => run(async () => {
              await api(access, "ops/conversations/" + detail.id + "/chat-link", "DELETE");
              setIssued(null); await refresh(); notify("Customer link revoked.");
            })}>Revoke</button>}
          </div>
        </section>}
        {detail.channel === "live" && <details className="inspector-section outcome">
          <summary>Record delivery outcome</summary>
          <form className="form" onSubmit={event => {
            event.preventDefault();
            const values = new FormData(event.currentTarget);
            run(async () => {
              await api(access, "ops/conversations/" + detail.id + "/outcome", "PUT", {
                outcome: values.get("outcome"), evidence_reference: values.get("reference"), rescued: values.get("rescued") === "on",
              });
              notify("Delivery outcome recorded."); await refresh();
            });
          }}>
            <label>Outcome<select name="outcome" aria-label="Delivery outcome"><option value="reattempt_delivered">Reattempt delivered</option><option value="delivered">Delivered</option><option value="delivery_failed">Delivery failed</option><option value="rto_completed">Return completed</option></select></label>
            <label>Evidence reference<input name="reference" required maxLength={128} /></label>
            <label className="check"><input type="checkbox" name="rescued" />Successfully rescued</label>
            <button className="secondary" disabled={busy}>Record outcome</button>
          </form>
        </details>}
      </>}
    </div>
    <div className="inspector-foot"><ClockIcon size={14} /> Times shown in IST</div>
  </aside>;
}
