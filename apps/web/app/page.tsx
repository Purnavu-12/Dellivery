"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  ArrowClockwiseIcon, ArrowLeftIcon, ArrowRightIcon, ChartBarIcon, ChatCircleTextIcon, ChatsCircleIcon,
  ClockIcon, FunnelSimpleIcon, HandPalmIcon, LockKeyIcon, MagnifyingGlassIcon, PackageIcon,
  PauseIcon, PlayIcon, PlugsConnectedIcon, PlusIcon, SignOutIcon, SidebarSimpleIcon,
  TruckIcon, WhatsappLogoIcon, XIcon,
} from "@phosphor-icons/react";
import {
  api, Badge, Brand, Composer, Empty, errorText, languages, requestId, terminal, Thread, time, title,
  type Detail, type Gate, type IntegrationState, type Metrics, type QueueRow,
} from "./chat-ui";
import { Inspector, Intake, Integrations, Reporting } from "./ops-panels";

const navigation = [
  { id: "queue", label: "Inbox", icon: ChatsCircleIcon },
  { id: "intake", label: "Shipment intake", icon: PackageIcon },
  { id: "integrations", label: "Integrations", icon: PlugsConnectedIcon },
  { id: "reporting", label: "Pilot reporting", icon: ChartBarIcon },
] as const;
type Tab = typeof navigation[number]["id"];
const reasons = ["CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "ADDRESS_ISSUE", "COD_NOT_READY", "CUSTOMER_REFUSED", "NOT_ORDERED"];
const states = ["COLLECTING_DETAILS", "AWAITING_CONFIRMATION", "EXECUTING_WRITE", "RESOLVED", "HANDED_TO_OPS", "RTO_CONFIRMED", "OPTED_OUT", "CLOSED_ABUSE"];
const pageSize = 25;

function stateTone(value: string) {
  if (["HANDED_TO_OPS", "EXECUTING_WRITE", "AWAITING_CONFIRMATION"].includes(value)) return "amber";
  if (value === "RESOLVED") return "green";
  if (value === "COLLECTING_DETAILS") return "purple";
  return "neutral";
}

export default function Home() {
  const [token, setToken] = useState("");
  const [access, setAccess] = useState("");
  const [tab, setTab] = useState<Tab>("queue");
  const [gate, setGate] = useState<Gate | null>(null);
  const [rows, setRows] = useState<QueueRow[]>([]);
  const [metrics, setMetrics] = useState<Metrics>({});
  const [connections, setConnections] = useState<IntegrationState | null>(null);
  const [selected, setSelected] = useState("");
  const [snapshot, setSnapshot] = useState<Detail | null>(null);
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [pending, setPending] = useState(true);
  const [busy, setBusy] = useState(false);
  const [gateBusy, setGateBusy] = useState(false);
  const [fullFilters, setFullFilters] = useState(false);
  const [showInspector, setShowInspector] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, { text: string; id: string }>>({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [nextPage, setNextPage] = useState(false);
  const selection = useRef("");
  const refreshCurrentQueue = useRef<() => Promise<void>>(async () => {});
  const detailSequence = useRef(0);
  const queueSequence = useRef(0);
  const initializedQueue = useRef(false);
  const focusThread = useRef<HTMLHeadingElement>(null);
  const detail = snapshot?.id === selected ? snapshot : null;

  const choose = useCallback((id: string) => {
    if (id === selection.current) return;
    ++detailSequence.current;
    selection.current = id;
    setSelected(id);
    setShowInspector(false);
  }, []);

  const refreshQueue = useCallback(async (signal?: AbortSignal) => {
    if (!access) return;
    const sequence = ++queueSequence.current;
    const params = new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== ""));
    if (search.trim()) params.set("search", search.trim());
    params.set("limit", String(pageSize + 1));
    params.set("offset", String(offset));
    const items = await api<QueueRow[]>(access, "ops/conversations?" + params, "GET", undefined, signal);
    if (signal?.aborted || sequence !== queueSequence.current) return;
    setRows(items.slice(0, pageSize));
    setNextPage(items.length > pageSize);
    setPending(false);
    if (!initializedQueue.current && items.length) {
      initializedQueue.current = true;
      if (!selection.current && window.matchMedia("(min-width: 761px)").matches) choose(items[0].id);
    }
  }, [access, choose, filters, offset, search]);

  useEffect(() => { refreshCurrentQueue.current = refreshQueue; }, [refreshQueue]);

  const refreshDetail = useCallback(async (id: string, signal?: AbortSignal) => {
    if (!access || !id || selection.current !== id) return;
    const sequence = ++detailSequence.current;
    const result = await api<Detail>(access, "ops/conversations/" + id, "GET", undefined, signal);
    if (!signal?.aborted && selection.current === id && detailSequence.current === sequence) setSnapshot(result);
  }, [access]);

  const refreshMetrics = useCallback(async () => setMetrics(await api<Metrics>(access, "ops/metrics")), [access]);
  const refreshConnections = useCallback(async () => setConnections(await api<IntegrationState>(access, "ops/integrations")), [access]);

  useEffect(() => {
    if (!access || tab !== "queue") return;
    const controller = new AbortController();
    const refresh = () => {
      if (!document.hidden) void refreshQueue(controller.signal).catch(err => {
        if (!controller.signal.aborted) { setPending(false); setError(errorText(err)); }
      });
    };
    const initial = window.setTimeout(refresh, search ? 320 : 0);
    const interval = window.setInterval(refresh, 25000);
    return () => { controller.abort(); window.clearTimeout(initial); window.clearInterval(interval); };
  }, [access, refreshQueue, search, tab]);

  useEffect(() => {
    if (!access || !selected || tab !== "queue") return;
    const controller = new AbortController();
    const refresh = () => {
      if (!document.hidden) void refreshDetail(selected, controller.signal).catch(err => {
        if (!controller.signal.aborted) setError(errorText(err));
      });
    };
    refresh();
    const interval = window.setInterval(refresh, 8000);
    return () => { controller.abort(); window.clearInterval(interval); };
  }, [access, refreshDetail, selected, tab]);

  useEffect(() => {
    if (!access) return;
    const controller = new AbortController();
    const refresh = () => {
      if (!document.hidden && !gateBusy) void api<Gate>(access, "ops/messaging", "GET", undefined, controller.signal)
        .then(value => { if (!controller.signal.aborted) setGate(value); })
        .catch(err => { if (!controller.signal.aborted) setError(errorText(err)); });
    };
    const interval = window.setInterval(refresh, 20000);
    return () => { controller.abort(); window.clearInterval(interval); };
  }, [access, gateBusy]);

  useEffect(() => {
    if (!access || tab === "queue" || tab === "intake") return;
    void (tab === "reporting" ? refreshMetrics() : refreshConnections()).catch(err => setError(errorText(err)));
  }, [access, refreshConnections, refreshMetrics, tab]);

  function run(task: () => Promise<void>) {
    setError(""); setNotice(""); setBusy(true);
    void task().catch(err => setError(errorText(err))).finally(() => setBusy(false));
  }
  function filter(name: string, value: string) {
    setPending(true); setOffset(0); setFilters(current => ({ ...current, [name]: value }));
  }
  function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    run(async () => {
      setGate(await api<Gate>(token.trim(), "ops/messaging"));
      setAccess(token.trim()); setToken("");
    });
  }
  function signOut() {
    choose(""); ++queueSequence.current; initializedQueue.current = false;
    setTab("queue"); setAccess(""); setRows([]); setSnapshot(null); setGate(null); setConnections(null);
    setNotice(""); setError(""); setDrafts({}); setFilters({}); setSearch(""); setOffset(0); setPending(true);
  }
  function moveToThread(id: string) {
    choose(id);
    if (window.matchMedia("(max-width: 760px)").matches) window.requestAnimationFrame(() => focusThread.current?.focus());
  }
  function returnToInbox() {
    const id = selected;
    choose("");
    window.requestAnimationFrame(() => document.getElementById("thread-" + id)?.focus());
  }
  function toggleGate() {
    if (!gate || gateBusy || (!gate.enabled && gate.can_manage_live === false)) return;
    setGateBusy(true); setError(""); setNotice("");
    void api<{ enabled: boolean }>(access, "ops/messaging", "PUT", { enabled: !gate.enabled })
      .then(result => {
        setGate({ ...gate, ...result });
        setNotice(result.enabled ? "Live messaging enabled." : "Live messaging paused.");
      }).catch(err => setError(errorText(err))).finally(() => setGateBusy(false));
  }
  function changeDraft(key: string, text: string) {
    setDrafts(current => ({ ...current, [key]: { text, id: requestId() } }));
  }
  function act(action: "take" | "release" | "message" | "simulate", id: string, key: string) {
    const draft = drafts[key];
    const sends = action === "message" || action === "simulate";
    if (sends && !draft?.text.trim()) return;
    run(async () => {
      if (selection.current === id) ++detailSequence.current;
      if (action === "simulate") {
        await api(access, "ops/sandbox/" + id + "/messages", "POST", { text: draft.text.trim() });
        await refreshDetail(id);
      } else {
        const result = await api<Detail>(access, "ops/conversations/" + id + "/" + action, "POST",
          action === "message" ? { text: draft.text.trim(), request_id: draft.id } : undefined);
        if (selection.current === id) {
          ++detailSequence.current;
          setSnapshot(result);
        }
      }
      if (sends) setDrafts(current => current[key]?.id === draft.id ? { ...current, [key]: { text: "", id: "" } } : current);
      await refreshCurrentQueue.current();
    });
  }

  if (!access) return <main className="signin">
    <div className="signin-shell">
      <div className="signin-story">
        <Brand />
        <span className="signin-kicker"><TruckIcon size={18} /> Failed delivery operations</span>
        <h1>Help deliveries<br /> get there<span>.</span></h1>
        <p>Follow up with customers, recover failed deliveries, and verify the outcome in one workspace.</p>
        <div className="signin-footer"><LockKeyIcon size={15} /> Authorized operator access</div>
      </div>
      <div className="signin-panel">
        <span className="panel-icon purple"><ChatsCircleIcon size={26} weight="duotone" /></span>
        <h2>Operations sign-in</h2>
        <p>Enter your operations access token to open Dellivery.</p>
        <form className="form" onSubmit={login}>
          <label>Access token<input type="password" value={token} onChange={event => setToken(event.target.value)} required autoComplete="current-password" /></label>
          {error && <p className="alert error" role="alert">{error}</p>}
          <button className="primary" disabled={busy || !token.trim()}>Open operations<ArrowRightIcon size={17} /></button>
        </form>
      </div>
    </div>
  </main>;

  const headings = { queue: "Inbox", intake: "Shipment intake", reporting: "Pilot reporting", integrations: "Integrations" };
  const descriptions = {
    queue: "Review failed deliveries and pick up customer conversations.",
    intake: "Open a sandbox case or approve outreach for a pilot shipment.",
    reporting: "Track verified outcomes across the live pilot.",
    integrations: "Manage your customer channels and transport system connections.",
  };
  const held = !!detail?.owner && (detail.lease_until ?? 0) > Date.now() / 1000;
  const heldByOther = held && !!gate?.actor && detail?.owner !== gate.actor;
  const closed = !!detail && terminal.includes(detail.state);
  const final = closed || detail?.state === "EXECUTING_WRITE";
  const isLive = detail?.channel === "live";
  const draftKey = selected + (held ? ":operator" : ":customer");
  const blocked = final ? (detail?.state === "EXECUTING_WRITE" ? "A shipment update is in progress." : "This conversation is closed.")
    : heldByOther ? "This conversation is assigned to " + detail?.owner + "."
      : isLive && !gate?.enabled ? "Live messaging is paused."
      : isLive && detail?.reply_window_closed ? "The WhatsApp reply window has closed. A customer reply reopens it."
        : isLive && !held ? "Take over this conversation to send a reply."
          : !isLive && !held && gate?.sandbox_enabled === false ? "Web Chat is disabled." : undefined;

  return <div className={"app-shell " + (tab === "queue" && selected ? "mobile-thread-open" : "")}>
    <aside className="rail">
      <div className="rail-brand"><Brand /></div>
      <nav aria-label="Operations">{navigation.map(({ id, label, icon: Icon }) =>
        <button key={id} aria-label={label} title={label} aria-current={tab === id ? "page" : undefined} onClick={() => {
          setError(""); setNotice(""); setTab(id);
        }}><Icon size={22} weight={tab === id ? "duotone" : "regular"} /><span>{label}</span></button>)}</nav>
      <button className="rail-signout" aria-label="Sign out" title="Sign out" disabled={busy || gateBusy} onClick={signOut}><SignOutIcon size={21} /></button>
    </aside>
    <main className={"workspace view-" + tab}>
      <header className="topbar">
        <div className="workspace-name"><PackageIcon size={17} /><span>Dellivery Operations</span></div>
        <div className="gate">
          <Badge tone={gate?.enabled ? "green" : "amber"}><i className="status-dot" />{gate?.enabled ? "Live messaging on" : "Live messaging paused"}</Badge>
          <button className="secondary gate-button" disabled={gateBusy || !gate || (!gate.enabled && (!gate.configured || gate.can_manage_live === false))} onClick={toggleGate}>
            {gate?.enabled ? <PauseIcon size={15} /> : <PlayIcon size={15} />} {gate?.enabled ? "Pause all live sends" : "Enable live messaging"}
          </button>
        </div>
      </header>
      <div className="view-header">
        <div><h1>{headings[tab]}</h1><p>{descriptions[tab]}</p></div>
        {tab === "queue" && <button className="primary" onClick={() => setTab("intake")}><PlusIcon size={18} />New conversation</button>}
      </div>
      {(error || notice) && <div className={"alert " + (error ? "error" : "success")} role={error ? "alert" : "status"}>
        <span>{error || notice}</span><button className="icon-button" aria-label="Dismiss" onClick={() => { setError(""); setNotice(""); }}><XIcon size={16} /></button>
      </div>}
      {tab === "queue" && <div className="inbox">
        <section className="queue-panel" aria-label="Conversations">
          <div className="queue-heading"><div><h2>Conversations</h2><Badge>{rows.length}{nextPage ? "+" : ""}</Badge></div>
            <button className="icon-button" onClick={() => run(async () => { await refreshQueue(); await refreshDetail(selected); })} aria-label="Refresh" title="Refresh" disabled={busy}><ArrowClockwiseIcon size={18} /></button>
          </div>
          <div className="queue-tools">
            <label className="search"><MagnifyingGlassIcon size={17} /><input placeholder="Search AWB or brand" aria-label="Search AWB or brand" value={search} maxLength={100} onChange={event => {
              setOffset(0); setPending(true); setSearch(event.target.value);
            }} /></label>
            <button className={"icon-button filter-button " + (fullFilters ? "selected" : "")} aria-label="More filters" title="More filters" aria-expanded={fullFilters}
              onClick={() => setFullFilters(!fullFilters)}><FunnelSimpleIcon size={18} /></button>
          </div>
          <div className="segmented queue-tabs" aria-label="Conversation status">
            <button aria-pressed={!filters.status} onClick={() => { if (filters.status) filter("status", ""); }}>All conversations</button>
            <button aria-pressed={filters.status === "HANDED_TO_OPS"} onClick={() => { if (filters.status !== "HANDED_TO_OPS") filter("status", "HANDED_TO_OPS"); }}>Needs attention</button>
          </div>
          {fullFilters && <div className="filters">
            <Filter label="Channel" values={["live", "sandbox"]} value={filters.channel} change={value => filter("channel", value)} names={{ live: "WhatsApp", sandbox: "Web chat" }} />
            <Filter label="State" values={states} value={filters.status} change={value => filter("status", value)} />
            <Filter label="Reason" values={reasons} value={filters.reason} change={value => filter("reason", value)} />
            <Filter label="Language" values={Object.keys(languages)} value={filters.language} change={value => filter("language", value)} names={languages} />
            <input aria-label="Brand" placeholder="Exact brand" value={filters.brand ?? ""} onChange={event => filter("brand", event.target.value)} />
            <input type="number" min="0" aria-label="Minimum age in minutes" placeholder="Min age (min)" value={filters.minimum_age_minutes ?? ""} onChange={event => filter("minimum_age_minutes", event.target.value)} />
            <Filter label="TMS write" values={["pending", "failed", "uncertain", "applied", "reconciled"]} value={filters.write_status} change={value => filter("write_status", value)} />
            <Filter label="Takeover" values={["true", "false"]} value={filters.takeover} change={value => filter("takeover", value)} names={{ true: "Taken over", false: "No takeover" }} />
            <Filter label="Resolution" values={["true", "false"]} value={filters.resolved} change={value => filter("resolved", value)} names={{ true: "Resolved", false: "Unresolved" }} />
            <button className="text-button" onClick={() => { setFilters({}); setOffset(0); }}>Clear filters</button>
          </div>}
          <ul className="queue-list" aria-busy={pending}>{rows.map(row =>
            <li key={row.id}><button id={"thread-" + row.id} aria-pressed={selected === row.id} className={selected === row.id ? "selected" : ""} onClick={() => moveToThread(row.id)}>
              <span className={"channel-icon " + (row.channel === "live" ? "green" : "purple")}>
                {row.channel === "live" ? <WhatsappLogoIcon size={20} weight="duotone" /> : <ChatCircleTextIcon size={20} weight="duotone" />}
              </span>
              <span className="row-content"><span className="row-top"><strong>{row.awb}</strong><time>{time(row.created_at)}</time></span>
                <span className="row-description">{row.brand || "Unassigned"} · {title(row.reason)}</span>
                <Badge tone={stateTone(row.state)}>{row.lease_until && row.lease_until > Date.now() / 1000 ? "With operator" : title(row.state)}</Badge>
              </span>
            </button></li>)}
            {!rows.length && <li className="queue-empty">{pending ? "Loading conversations…" : "No conversations match this view."}</li>}
          </ul>
          {(offset > 0 || nextPage) && <div className="pagination">
            <button className="secondary" disabled={offset === 0} onClick={() => { setPending(true); setOffset(Math.max(0, offset - pageSize)); }}><ArrowLeftIcon size={15} />Previous</button>
            <button className="secondary" disabled={!nextPage} onClick={() => { setPending(true); setOffset(offset + pageSize); }}>Next<ArrowRightIcon size={15} /></button>
          </div>}
        </section>
        <section className="conversation" aria-label="Conversation detail">
          {detail ? <>
            <div className="conversation-header">
              <button className="icon-button mobile-back" aria-label="Back to inbox" onClick={returnToInbox}><ArrowLeftIcon size={20} /></button>
              <span className={"channel-icon " + (isLive ? "green" : "purple")}>{isLive ? <WhatsappLogoIcon size={24} weight="duotone" /> : <ChatCircleTextIcon size={24} weight="duotone" />}</span>
              <div><h2 ref={focusThread} tabIndex={-1}>{detail.awb}</h2><p>{isLive ? "WhatsApp" : "Web chat · Sandbox"}{detail.destination && " · " + detail.destination} · {languages[detail.language] ?? detail.language}</p></div>
              <div className="conversation-actions">
                {!final && !heldByOther && <button className={held ? "secondary" : "secondary takeover"} disabled={busy} onClick={() => act(held ? "release" : "take", selected, draftKey)}>
                  <HandPalmIcon size={16} />{held ? "Release takeover" : "Take over"}</button>}
                <button className="icon-button inspector-toggle" aria-label={showInspector ? "Hide shipment details" : "Show shipment details"} title="Shipment details" aria-expanded={showInspector} onClick={() => setShowInspector(!showInspector)}>
                  <SidebarSimpleIcon size={20} /></button>
              </div>
            </div>
            <div className="thread-status">
              <Badge tone={held ? "purple" : stateTone(detail.state)}><i className="status-dot" />{held ? "Operator in control" : title(detail.state)}</Badge>
              <span>{title(detail.reason)}</span>
            </div>
            <Thread key={selected} messages={detail.messages} language={detail.language} />
            {detail.proposal && <div className="proposal"><ClockIcon size={18} /><div><strong>{title(detail.proposal.action)} · Awaiting confirmation</strong>
              <span>{Object.entries(detail.proposal.payload).filter(([key]) => key !== "note").map(([, value]) => value).join(" · ")}</span></div></div>}
            {closed ? <p className="closed-thread">{blocked}</p> : <Composer text={drafts[draftKey]?.text ?? ""} change={value => changeDraft(draftKey, value)} busy={busy} blocked={blocked}
              label={held || isLive ? "Operator reply" : "Sandbox customer reply"} placeholder={held || isLive ? "Write an operator reply…" : "Type a simulated customer reply…"}
              guidance={isLive ? "WhatsApp · Operator reply" : held ? "Web chat · Operator reply" : "Sandbox · Simulating the customer"}
              send={event => { event.preventDefault(); if (!blocked && !busy) act(held ? "message" : "simulate", selected, draftKey); }} />}
          </> : <>
            <div className="conversation-header mobile-loading"><button className="icon-button mobile-back" aria-label="Back to inbox" onClick={returnToInbox}><ArrowLeftIcon size={20} /></button></div>
            <Empty heading={selected ? "Opening conversation…" : "Select a conversation"}>Customer replies and shipment updates will appear here.</Empty>
          </>}
        </section>
        <div className={"inspector-slot " + (showInspector ? "open" : "")}>
          {showInspector && <button className="secondary inspector-dismiss" onClick={() => setShowInspector(false)}><XIcon size={16} />Close shipment details</button>}
          {detail ? <Inspector key={selected} detail={detail} access={access} busy={busy} run={run} refresh={() => refreshDetail(selected)} notify={setNotice} webEnabled={gate?.sandbox_enabled !== false} />
            : <aside className="inspector inspector-placeholder"><div className="inspector-heading"><TruckIcon size={20} /><h2>Shipment details</h2></div><p>Open a conversation to see shipment information and the timeline.</p></aside>}
        </div>
      </div>}
      {tab === "intake" && <Intake access={access} gate={gate} busy={busy} run={run} open={id => {
        setTab("queue"); setFilters({}); setSearch(""); setOffset(0); moveToThread(id);
      }} />}
      {tab === "reporting" && <Reporting access={access} metrics={metrics} busy={busy} canRecordCost={gate?.can_manage_live !== false} run={run} refresh={refreshMetrics} />}
      {tab === "integrations" && <Integrations access={access} data={connections} busy={busy} run={run} refresh={refreshConnections} openIntake={() => setTab("intake")} />}
    </main>
  </div>;
}

function Filter({ label, values, value, change, names }: {
  label: string; values: string[]; value?: string; change: (value: string) => void; names?: Record<string, string>;
}) {
  return <select aria-label={label} value={value ?? ""} onChange={event => change(event.target.value)}>
    <option value="">{label}</option>{values.map(item => <option key={item} value={item}>{names?.[item] ?? title(item)}</option>)}
  </select>;
}
