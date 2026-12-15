import { useState } from "react";
import { api } from "../api";
import { Chip, Empty, ErrorBox, Field, Section, StatusChip, fmtTs } from "./ui.jsx";

export default function DispatchGate({ session }) {
  const [lotId, setLotId] = useState("LOT-901");
  const [apiKey, setApiKey] = useState("");
  const [result, setResult] = useState(null);
  const [history, setHistory] = useState([]);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  async function check(event) {
    event.preventDefault();
    if (!lotId.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const response = await api.dispatchCheck(lotId.trim(), apiKey.trim() || null);
      setResult(response);
      setHistory((items) =>
        [
          { ...response, checked_by: session.name, checked_at: new Date().toISOString() },
          ...items,
        ].slice(0, 12)
      );
    } catch (err) {
      setResult(null);
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Dispatch gate</h1>
          <p className="page-sub">
            Read-only check used by the shipping-label PC. It fails closed: any doubt is a DENY.
          </p>
        </div>
      </header>

      <Section
        title="Check a lot"
        subtitle="Gate PC: GET /api/dispatch/check/{lot_id} with the read-only X-API-Key."
      >
        <form onSubmit={check} className="inline-form">
          <Field label="Lot ID">
            <input value={lotId} onChange={(e) => setLotId(e.target.value)} placeholder="LOT-901" />
          </Field>
          <Field label="API key" hint="optional; empty = your signed-in session">
            <input
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="X-API-Key"
            />
          </Field>
          <button type="submit" className="button primary" disabled={busy || !lotId.trim()}>
            {busy ? "Checking…" : "Check gate"}
          </button>
        </form>
        <div className="quick-lots">
          {["LOT-901", "LOT-902"].map((id) => (
            <button key={id} type="button" className="chip chip-neutral as-button" onClick={() => setLotId(id)}>
              {id}
            </button>
          ))}
        </div>
        <ErrorBox error={error} />
      </Section>

      {result ? (
        <div className={`gate-result ${result.allowed ? "allow" : "deny"}`}>
          <div className="gate-decision">
            <span className="gate-icon">{result.allowed ? "✓" : "✕"}</span>
            <div>
              <h2>{result.decision}</h2>
              <p className="mono">{result.lot_id}</p>
            </div>
          </div>
          <div className="gate-facts">
            <div><span>Reason</span><strong className="mono">{result.reason}</strong></div>
            <div><span>Lot status</span><strong>{result.lot_status ? <StatusChip status={result.lot_status} /> : "unknown"}</strong></div>
            <div><span>Server latency</span><strong className={result.latency_ms < 50 ? "ok-text" : "danger-text"}>{result.latency_ms} ms</strong></div>
            <div><span>Server time</span><strong className="mono small">{fmtTs(result.server_ts)}</strong></div>
          </div>
        </div>
      ) : null}

      <Section title="Recent checks (this browser)">
        {history.length === 0 ? (
          <Empty>No checks yet in this session.</Empty>
        ) : (
          <table className="table compact">
            <thead>
              <tr>
                <th>Decision</th>
                <th>Lot</th>
                <th>Reason</th>
                <th className="num">Latency</th>
                <th>Checked by</th>
                <th>When</th>
              </tr>
            </thead>
            <tbody>
              {history.map((row, index) => (
                <tr key={`${row.lot_id}-${row.at}-${index}`}>
                  <td>
                    <Chip tone={row.allowed ? "ok" : "danger"}>{row.decision}</Chip>
                  </td>
                  <td className="mono">{row.lot_id}</td>
                  <td className="mono small">{row.reason}</td>
                  <td className="num mono">{row.latency_ms} ms</td>
                  <td>{row.checked_by}</td>
                  <td className="muted small">{fmtTs(row.checked_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>

      <div className="banner neutral">
        <strong>Why DENY by default?</strong>
        <span className="banner-sub">
          Unknown lot, missing approval, quarantined lineage, database lock or any unexpected error all
          return <code>allowed: false</code>. The gate never assumes a lot is good.
        </span>
      </div>
    </div>
  );
}
