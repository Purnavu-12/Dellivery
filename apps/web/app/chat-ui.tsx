import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { CheckIcon, ChecksIcon, ChatCircleDotsIcon, PackageIcon, PaperPlaneRightIcon, RobotIcon, UserCircleIcon } from "@phosphor-icons/react";

export type Message = { id: number; at: number; role: string; text: string; status: string };
export type Proposal = { action: string; payload: Record<string, string> };
export type QueueRow = {
  id: string; channel: string; awb: string; brand: string; reason: string; language: string;
  state: string; created_at: number; owner: string | null; lease_until: number | null;
};
export type Detail = QueueRow & {
  attempted_at: number; destination: string | null; proposal: Proposal | null;
  messages: Message[]; writes: { action: string; status: string }[];
  timeline: { id: number; at: number; kind: string; data: Record<string, unknown> }[];
  chat_link_expires_at?: number | null; reply_window_closed?: boolean;
};
export type Metrics = Record<string, number | null>;
export type Gate = { enabled: boolean; configured: boolean; sandbox_enabled?: boolean; actor?: string; can_manage_live?: boolean };
export type IntegrationState = {
  worker?: { healthy: boolean; last_success_at: number | null; due_jobs: number };
  web: { enabled: boolean; last_activity: number | null };
  tms: { configured: boolean; intake: string; last_activity: number | null };
  whatsapp: { configured: boolean; enabled: boolean; last_activity: number | null };
};
export const languages: Record<string, string> = { en: "English", hinglish: "Hinglish", hi: "Hindi", ta: "Tamil" };
export const languageTags: Record<string, string> = { en: "en", hinglish: "hi-Latn", hi: "hi", ta: "ta" };
export const terminal = ["RESOLVED", "RTO_CONFIRMED", "OPTED_OUT", "CLOSED_ABUSE"];
const labels: Record<string, string> = {
  awb: "AWB", rto: "Return to origin", rto_confirmed: "Return confirmed", cod_not_ready: "Cash not ready",
  handed_to_ops: "Needs attention", collecting_details: "In progress", executing_write: "TMS update pending",
  closed_abuse: "Closed", opted_out: "Opted out", address: "Address change", reattempt: "Delivery reattempt",
  prepaid: "Switch to prepaid", write_finished: "TMS update finished", ndr_ingested: "Failed delivery received",
  operator_take: "Operator took over", operator_release: "Returned to automation", operator_message: "Operator replied",
  customer_message_received: "Customer replied", provider_accepted: "Accepted by WhatsApp", provider_receipt: "WhatsApp receipt",
  reconciled: "Verified by reconciliation", applied: "Applied in TMS", uncertain: "Needs verification",
};
export const title = (value: string) => labels[value.toLowerCase()] ?? value.toLowerCase().replaceAll("_", " ").replace(/^./, char => char.toUpperCase());
export const time = (value: number) => new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit" }).format(value * 1000);
export const date = (value: number) => new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", year: "numeric" }).format(value * 1000);
export const currency = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
export const percent = (value: number | null | undefined) => value == null ? "—" : (value * 100).toFixed(1) + "%";

const errors: Record<string, string> = {
  unauthorized: "That access token didn’t work.",
  lead_required: "This action requires a pilot lead.",
  request_budget: "Too many requests. Try again in a moment.",
  reply_window_closed: "The WhatsApp reply window is closed.",
  operator_lease_required: "Your takeover expired. Take over again to send.",
  operator_message_rejected: "This message includes a promise Dellivery can’t make. Edit your draft and try again.",
  already_claimed: "Another operator has this conversation.",
  conversation_unavailable: "This shipment is closed or has a TMS update in progress.",
  sandbox_unconfigured: "Configure a sandbox tenant key before testing this connection.",
  chat_link_unavailable: "This chat link has expired or been replaced. Ask the delivery team for a fresh link.",
  ndr_not_found: "No failed-delivery case was found for this shipment.",
  tms_retry_exhausted: "The transport system is temporarily unavailable. Try again shortly.",
};
export class ApiError extends Error {
  constructor(readonly code: string, readonly status: number) {
    super(errors[code] ?? title(code));
  }
}

export async function api<T>(token: string, path: string, method = "GET", body?: unknown, signal?: AbortSignal): Promise<T> {
  const headers = new Headers();
  if (token) headers.set("Authorization", "Bearer " + token);
  if (body !== undefined) headers.set("Content-Type", "application/json");
  const response = await fetch("/api/" + path, {
    method, headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store", signal,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(typeof data.detail === "string" ? data.detail : "Service unavailable. Try again.", response.status);
  return data;
}
export const errorText = (error: unknown) => error instanceof Error ? error.message : "Something went wrong. Try again.";
export const requestId = () => crypto.randomUUID();

export function Brand() {
  return <span className="brand"><span className="brand-mark"><PackageIcon size={22} weight="duotone" /></span><strong>Dellivery<span>.</span></strong></span>;
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: string }) {
  return <span className={"badge " + tone}>{children}</span>;
}

export function Empty({ heading, children }: { heading: string; children: ReactNode }) {
  return <div className="empty"><span className="empty-icon"><ChatCircleDotsIcon size={28} weight="duotone" /></span><h2>{heading}</h2><p>{children}</p></div>;
}

export function Thread({ messages, perspective = "operator", language = "en" }: { messages: Message[]; perspective?: "operator" | "customer"; language?: string }) {
  const scroll = useRef<HTMLDivElement>(null);
  const [away, setAway] = useState(false);
  const latest = messages.at(-1)?.id;
  useEffect(() => {
    if (!away && scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [latest, away]);
  return <div className="thread-wrap">
    <div className="thread" ref={scroll} role="log" aria-label="Conversation messages" aria-live="polite" tabIndex={0}
      onScroll={event => {
        const pane = event.currentTarget;
        setAway(pane.scrollHeight - pane.scrollTop - pane.clientHeight > 96);
      }}>
      {messages.map((message, index) => {
        const outgoing = perspective === "operator" ? message.role !== "customer" : message.role === "customer";
        const actor = message.role === "agent" ? "Dellivery Assistant" : message.role === "customer"
          ? (perspective === "customer" ? "You" : "Customer") : (perspective === "customer" ? "Delivery specialist" : "Operator");
        return <div className="message-group" key={message.id}>
          {(index === 0 || date(messages[index - 1].at) !== date(message.at)) && <div className="day-marker">{date(message.at)}</div>}
          <article className={"message " + (outgoing ? "outgoing" : "incoming")}>
            <div className="message-byline">
              {message.role === "agent" ? <RobotIcon size={15} aria-hidden /> : message.role === "operator" ? <UserCircleIcon size={15} aria-hidden /> : null}
              <strong>{actor}</strong>
            </div>
            <div className="bubble">
              <p lang={languageTags[language] ?? "en"}>{message.text}</p>
              <div className="message-meta"><time dateTime={new Date(message.at * 1000).toISOString()}>{time(message.at)}</time>
                {message.status !== "recorded" && <span className={["failed", "uncertain"].includes(message.status) ? "warning-text" : ""}>
                  {["read", "delivered"].includes(message.status) ? <ChecksIcon size={13} /> : message.status === "sent" ? <CheckIcon size={13} /> : null}
                  {title(message.status)}
                </span>}
              </div>
            </div>
          </article>
        </div>;
      })}
    </div>
    {away && <button className="secondary jump" onClick={() => setAway(false)}>Latest message</button>}
  </div>;
}

export function Composer({ text, change, send, label, placeholder, blocked, busy, guidance }: {
  text: string; change: (value: string) => void; send: (event: FormEvent<HTMLFormElement>) => void;
  label: string; placeholder: string; blocked?: string; busy: boolean; guidance?: ReactNode;
}) {
  return <div className="composer-area">
    {blocked && <p className="composer-block" role="status">{blocked}</p>}
    <form className="composer" onSubmit={send}>
      <textarea aria-label={label} rows={2} maxLength={2000} value={text} placeholder={placeholder}
        onChange={event => change(event.target.value)} onKeyDown={event => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            if (!busy && !blocked && text.trim()) event.currentTarget.form?.requestSubmit();
          }
        }} />
      <div className="composer-footer"><span>{guidance ?? "Shift + Enter for a new line"}</span>
        <button className="primary send" disabled={!text.trim() || busy || !!blocked}>
          {busy ? "Sending…" : "Send"}<PaperPlaneRightIcon size={17} weight="fill" />
        </button>
      </div>
    </form>
  </div>;
}
