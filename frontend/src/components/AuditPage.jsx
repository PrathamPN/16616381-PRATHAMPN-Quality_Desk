import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Chip, Empty, ErrorBox, Section, fmtTs, shortHash } from "./ui.jsx";

export default function AuditPage({ session }) {
  const [entries, setEntries] = useState([]);
  const [verification, setVerification] = useState(null);
  const [conservation, setConservation] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [audit, chain, parts] = await Promise.all([
        api.audit(200),
        api.verifyAudit(),
        api.conservation(),
      ]);
      setEntries(audit);
      setVerification(chain);
      setConservation(parts);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (session.role !== "quality_head") {
    return (
      <div className="page">
        <ErrorBox error="The audit log and integrity checks are restricted to the Quality Head." />
      </div>
    );
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Audit &amp; integrity</h1>
          <p className="page-sub">
            Append-only, hash-chained audit trail plus a full part-conservation reconciliation.
          </p>
        </div>
        <button type="button" className="button ghost" onClick={load} disabled={loading}>
          {loading ? "Checking…" : "Re-run checks"}
        </button>
      </header>

      <ErrorBox error={error} />

      <div className="integrity-grid">
        <div className={`integrity-card ${verification?.ok ? "ok" : "bad"}`}>
          <span className="stat-label">Audit hash chain</span>
          <strong>{verification ? (verification.ok ? "INTACT" : "BROKEN") : "–"}</strong>
          <span className="stat-foot">
            {verification
              ? verification.ok
                ? `${verification.checked} entries verified end to end`
                : `Chain broken at entry #${verification.broken_at}`
              : "not checked"}
          </span>
        </div>
        <div className={`integrity-card ${conservation?.ok ? "ok" : "bad"}`}>
          <span className="stat-label">Part conservation</span>
          <strong>{conservation ? (conservation.ok ? "BALANCED" : "VIOLATION") : "–"}</strong>
          <span className="stat-foot">
            {conservation
              ? conservation.ok
                ? `${conservation.lots_checked} lots reconcile to their original quantities`
                : `${conservation.issues.length} lot(s) do not reconcile`
              : "not checked"}
          </span>
        </div>
      </div>

      {conservation && !conservation.ok ? (
        <Section title="Conservation violations">
          <table className="table compact">
            <thead>
              <tr>
                <th>Lot</th>
                <th className="num">Origin</th>
                <th className="num">In process</th>
                <th className="num">Scrap</th>
                <th className="num">Shipped</th>
                <th className="num">Children</th>
                <th className="num">Total</th>
                <th className="num">Delta</th>
              </tr>
            </thead>
            <tbody>
              {conservation.issues.map((issue) => (
                <tr key={issue.lot_id}>
                  <td className="mono">{issue.lot_id}</td>
                  <td className="num">{issue.origin_qty}</td>
                  <td className="num">{issue.qty}</td>
                  <td className="num">{issue.scrapped_qty}</td>
                  <td className="num">{issue.dispatched_qty}</td>
                  <td className="num">{issue.child_qty}</td>
                  <td className="num">{issue.total}</td>
                  <td className="num danger-text">{issue.delta}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>
      ) : null}

      <Section
        title="Audit log"
        subtitle={`Showing the newest ${entries.length} entries. Each hash includes the previous hash.`}
      >
        {entries.length === 0 ? (
          <Empty>No audit entries.</Empty>
        ) : (
          <table className="table compact audit-table">
            <thead>
              <tr>
                <th>#</th>
                <th>When</th>
                <th>Actor</th>
                <th>Action</th>
                <th>Entity</th>
                <th>Details</th>
                <th>Hash</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.id}>
                  <td className="mono">{entry.id}</td>
                  <td className="muted small">{fmtTs(entry.ts)}</td>
                  <td>
                    {entry.actor}
                    <div className="muted small">{entry.role || "system"}</div>
                  </td>
                  <td>
                    <Chip tone="neutral">{entry.action}</Chip>
                  </td>
                  <td className="mono small">
                    {entry.entity_type ? `${entry.entity_type}:` : ""}
                    {entry.entity_id || "–"}
                  </td>
                  <td>
                    <code className="details-json" title={entry.details || ""}>
                      {entry.details || "{}"}
                    </code>
                  </td>
                  <td className="mono small" title={entry.hash}>
                    {shortHash(entry.hash)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>
    </div>
  );
}
