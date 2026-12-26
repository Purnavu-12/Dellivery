"use client";

import { useState, type FormEvent } from "react";
import { ArrowRightIcon, FlaskIcon, PaperPlaneRightIcon } from "@phosphor-icons/react";
import { api, Brand, errorText } from "../chat-ui";

type Reply = { text: string };
type Turn = Reply & { role: "Dellivery" | "Customer" };
const conversationsPath = "eval/conversations";

function assistantTurns(messages: Reply[]): Turn[] {
  return messages.map(({ text }) => ({ text, role: "Dellivery" }));
}

export function Evaluation() {
  const [conversation, setConversation] = useState("");
  const [token, setToken] = useState("");
  const [draft, setDraft] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const data = new FormData(event.currentTarget);
    const evaluatorToken = String(data.get("evaluator_token") ?? "").trim();
    const awb = String(data.get("awb") ?? "").trim();
    const tmsKey = String(data.get("tms_api_key") ?? "").trim();
    if (!awb || !tmsKey) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<{ conversation_id: string; messages: Reply[] }>(evaluatorToken, conversationsPath, "POST", {
        awb, tms_api_key: tmsKey,
      });
      setToken(evaluatorToken);
      setTurns(assistantTurns(result.messages));
      setConversation(result.conversation_id);
    } catch (problem) {
      setError(errorText(problem));
    } finally {
      setBusy(false);
    }
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<{ messages: Reply[] }>(token, `${conversationsPath}/${encodeURIComponent(conversation)}/messages`, "POST", { text });
      setTurns(current => [...current, { role: "Customer", text }, ...assistantTurns(result.messages)]);
      setDraft("");
    } catch (problem) {
      setError(errorText(problem));
    } finally {
      setBusy(false);
    }
  }

  function reset() {
    setConversation("");
    setToken("");
    setDraft("");
    setTurns([]);
    setError("");
  }

  return <main className="judge-page">
    <header className="judge-header"><Brand /><a href="https://github.com/Purnavu-12/Dellivery/blob/main/docs/api.md#evaluation-contract">API contract <ArrowRightIcon size={14} /></a></header>
    <div className="judge-intro">
      <FlaskIcon size={34} weight="duotone" />
      <h1>Shipment evaluator</h1>
      <p>Start with a failed delivery in the TMS sandbox. Send a customer reply and confirm a change to see how Dellivery records it.</p>
    </div>
    <div className="judge-layout">
      <section className="judge-console" aria-labelledby="judge-console-title">
        <div className="judge-console-header">
          <h2 id="judge-console-title">{conversation ? "Conversation" : "Start a conversation"}</h2>
          {conversation && <button className="secondary" disabled={busy} onClick={reset}>New conversation</button>}
        </div>
        {error && <p className="alert error" role="alert">{error}</p>}
        {conversation ? <>
          <ol className="judge-thread" role="log" aria-label="Evaluator conversation" aria-live="polite">
            {turns.map(({ role, text }, index) => <li key={index} data-speaker={role}><small>{role}</small><p>{text}</p></li>)}
          </ol>
          <form className="judge-message" onSubmit={send}>
            <label htmlFor="judge-message">Customer message</label>
            <div><input id="judge-message" value={draft} onChange={event => setDraft(event.target.value)} maxLength={2000} required autoComplete="off" />
              <button className="primary" disabled={busy || !draft.trim()} aria-label="Send message"><PaperPlaneRightIcon size={18} /></button></div>
          </form>
        </> : <form className="form judge-start" onSubmit={start}>
          <label>Shipment AWB<input name="awb" maxLength={100} autoComplete="off" required /></label>
          <label>TMS sandbox key<input name="tms_api_key" type="password" maxLength={512} autoComplete="off" required /></label>
          <details><summary>Evaluator bearer token, if provided</summary>
            <label>Evaluator bearer token<input name="evaluator_token" type="password" autoComplete="off" /></label>
          </details>
          <button className="primary" disabled={busy}>{busy ? "Opening shipment…" : "Open shipment"} <ArrowRightIcon size={16} /></button>
        </form>}
      </section>
      <section className="judge-walkthrough" aria-labelledby="judge-demo-title">
        <h2 id="judge-demo-title">Watch a delivery recovery</h2>
        <video controls preload="metadata" playsInline aria-label="Silent recording of the Dellivery sandbox workflow">
          <source src="/dellivery-sandbox-demo.mp4" type="video/mp4" />
        </video>
        <p>In this synthetic walkthrough, the customer confirms a reattempt and the operator sees the TMS update verified by reconciliation.</p>
      </section>
    </div>
  </main>;
}
