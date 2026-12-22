"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowSquareOutIcon, CheckCircleIcon, ClockIcon, LockKeyIcon, PackageIcon, TruckIcon } from "@phosphor-icons/react";
import {
  api, ApiError, Badge, Brand, Composer, Empty, errorText, languageTags, requestId,
  terminal, Thread, type Message, type Proposal,
} from "../chat-ui";

type CustomerChat = {
  awb: string; brand: string; language: string; state: string; expires_at: number;
  managed_by_operator: boolean; messages: Message[]; proposal: Proposal | null; payment_url?: string | null;
};
const copy: Record<string, { field: string; confirm: string; yes: string; done: string; waiting: string; closed: string }> = {
  en: { field: "Write a message…", confirm: "Confirm this change", yes: "Yes", done: "Your shipment update has been recorded.", waiting: "We’re updating your shipment.", closed: "This conversation is closed." },
  hinglish: { field: "Message likhein…", confirm: "Yeh change confirm karein", yes: "Haan", done: "Aapka shipment update record ho gaya hai.", waiting: "Hum aapka shipment update kar rahe hain.", closed: "Yeh conversation band hai." },
  hi: { field: "अपना संदेश लिखें…", confirm: "इस बदलाव की पुष्टि करें", yes: "हाँ", done: "आपकी शिपमेंट का बदलाव दर्ज हो गया है।", waiting: "हम आपकी शिपमेंट अपडेट कर रहे हैं।", closed: "यह बातचीत बंद है।" },
  ta: { field: "செய்தியை எழுதுங்கள்…", confirm: "இந்த மாற்றத்தை உறுதிப்படுத்தவும்", yes: "ஆம்", done: "உங்கள் பார்சல் மாற்றம் பதிவு செய்யப்பட்டது.", waiting: "உங்கள் பார்சல் விவரங்களைப் புதுப்பிக்கிறோம்.", closed: "இந்த உரையாடல் முடிந்துவிட்டது." },
};

export default function CustomerChatPage() {
  const [token, setToken] = useState<string | null>(null);
  const [detail, setDetail] = useState<CustomerChat | null>(null);
  const [draft, setDraft] = useState({ text: "", id: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [unavailable, setUnavailable] = useState(false);
  const [optOut, setOptOut] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const sequence = useRef(0);
  const currentToken = useRef("");
  const actionId = useRef({ text: "", id: "" });

  useEffect(() => {
    const readLink = () => {
      const key = window.location.hash.slice(1);
      if (key === currentToken.current && /^[\w-]{43}$/.test(key)) return;
      currentToken.current = /^[\w-]{43}$/.test(key) ? key : "";
      ++sequence.current;
      setUnavailable(false); setError(""); setDetail(null); setDraft({ text: "", id: "" });
      setBusy(false); setOptOut(false); actionId.current = { text: "", id: "" };
      setToken(currentToken.current);
    };
    readLink();
    window.addEventListener("hashchange", readLink);
    return () => window.removeEventListener("hashchange", readLink);
  }, []);

  useEffect(() => {
    if (!token || unavailable) return;
    const controller = new AbortController();
    async function refresh() {
      if (document.hidden || !token) return;
      const request = ++sequence.current;
      try {
        const data = await api<CustomerChat>(token, "chat", "GET", undefined, controller.signal);
        if (!controller.signal.aborted && sequence.current === request) setDetail(data);
      } catch (error) {
        if (controller.signal.aborted || sequence.current !== request) return;
        if (error instanceof ApiError && error.status === 404) {
          setUnavailable(true); setDetail(null);
        }
        setError(errorText(error));
      }
    }
    void refresh();
    const timer = window.setInterval(refresh, 9500);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [attempt, token, unavailable]);

  async function send(text: string, id: string) {
    if (!token || !text.trim() || busy) return;
    setBusy(true); setError(""); ++sequence.current;
    try {
      const data = await api<CustomerChat>(token, "chat/messages", "POST", { text: text.trim(), request_id: id });
      if (currentToken.current !== token) return;
      ++sequence.current;
      setDetail(data);
      setDraft(current => current.id === id ? { text: "", id: "" } : current);
      actionId.current = { text: "", id: "" };
      setOptOut(false);
    } catch (error) {
      if (currentToken.current !== token) return;
      if (error instanceof ApiError && error.status === 404) {
        setUnavailable(true); setDetail(null);
      }
      setError(errorText(error));
    } finally {
      if (currentToken.current === token) setBusy(false);
    }
  }
  function sendAction(text: string) {
    if (actionId.current.text !== text) actionId.current = { text, id: requestId() };
    void send(text, actionId.current.id);
  }

  const strings = copy[detail?.language ?? "en"] ?? copy.en;
  const language = languageTags[detail?.language ?? "en"] ?? "en";
  const closed = !!detail && terminal.includes(detail.state);
  const updating = detail?.state === "EXECUTING_WRITE";

  return <main className="customer-page">
    <header className="customer-top"><Brand /><Badge><LockKeyIcon size={14} /> Shipment-specific chat</Badge></header>
    <section className="customer-window">
      {detail ? <>
        <header className="customer-header">
          <span className="channel-icon purple"><TruckIcon size={26} weight="duotone" /></span>
          <div><h1>Delivery support</h1><p>{detail.brand || "Dellivery"} · {detail.awb}</p></div>
          <Badge tone={detail.managed_by_operator ? "green" : "purple"}>{detail.managed_by_operator ? "Delivery specialist" : "Assistant"}</Badge>
        </header>
        <Thread key={token} messages={detail.messages} perspective="customer" language={detail.language} />
        {error && <p role="alert" className="alert error">{error}</p>}
        {detail.proposal && <div className="customer-proposal" lang={language}>
          <div><strong>{strings.confirm}</strong><p>{Object.entries(detail.proposal.payload).filter(([key]) => key !== "note").map(([, value]) => value).join(" · ")}</p></div>
          <button className="primary" disabled={busy} onClick={() => sendAction(strings.yes)}>{strings.yes}<CheckCircleIcon size={18} /></button>
        </div>}
        {detail.payment_url && <div className="customer-proposal">
          <span>Prepaid payment</span>
          <a className="primary" href={detail.payment_url} target="_blank" rel="noopener noreferrer">Open payment link<ArrowSquareOutIcon size={16} /></a>
        </div>}
        {closed || updating ? <p className="chat-outcome" role="status" lang={language}>
          {updating ? <ClockIcon size={18} /> : <CheckCircleIcon size={18} />}
          {updating ? strings.waiting : ["RESOLVED", "RTO_CONFIRMED"].includes(detail.state) ? strings.done : strings.closed}
        </p> : <Composer text={draft.text} change={text => setDraft({ text, id: requestId() })} busy={busy}
          label="Customer message" placeholder={strings.field} guidance={detail.awb}
          send={event => { event.preventDefault(); void send(draft.text, draft.id); }} />}
        {detail.state !== "OPTED_OUT" && <div className="customer-footer">
          {optOut ? <><span>Stop messages about this shipment?</span><button className="text-button" disabled={busy} onClick={() => sendAction("STOP")}>Confirm opt-out</button>
            <button className="text-button" disabled={busy} onClick={() => setOptOut(false)}>Cancel</button></>
            : <button className="text-button" onClick={() => setOptOut(true)}>Stop messages</button>}
        </div>}
      </> : <div className="customer-empty">
        <PackageIcon size={26} weight="duotone" />
        <Empty heading={unavailable || token === "" ? "A shipment link is needed" : error ? "Can’t open chat" : "Opening delivery chat"}>
          {error || (token === "" ? "Open the customer link shared by your delivery team." : "We’re loading the conversation for your shipment.")}
        </Empty>
        {token && error && !unavailable && <button className="secondary" onClick={() => { setError(""); setAttempt(attempt + 1); }}>Try again</button>}
      </div>}
    </section>
  </main>;
}
