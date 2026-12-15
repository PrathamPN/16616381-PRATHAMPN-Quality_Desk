import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Chip, Empty, ErrorBox, Section, StatusChip, classificationTone, fmtTs } from "./ui.jsx";

export default function Dashboard({ session, onOpenLot }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.dashboard());
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const statusCounts = data?.status_counts || {};
  const quarantined = data?.quarantined_lots || [];

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Shift overview</h1>
          <p className="page-sub">Live lot state, containment holds and recent quality activity.</p>
        </div>
        <button type="button" className="button ghost" onClick={load} disabled={loading}>
          {loading ? "Refreshing…" : "Refresh"}
        </button>
      </header>

      <ErrorBox error={error} />

      <div className="stat-grid">
        <div className="stat-card">
          <span className="stat-label">Active parts in system</span>
          <strong className="stat-value">{data ? data.active_parts : "–"}</strong>
          <span className="stat-foot">sum of in-process quantities</span>
        </div>
        <div className="stat-card">
          <span className="stat-label">Quarantined lots</span>
          <strong className={`stat-value ${quarantined.length ? "danger" : "ok"}`}>
            {data ? quarantined.length : "–"}
          </strong>
          <span className="stat-foot">hard-blocked from dispatch</span>
        </div>
        <div className="stat-card">
          <span className="stat-label">Conservation check</span>
          <strong className={`stat-value ${data?.conservation_ok === false ? "danger" : "ok"}`}>
            {data ? (data.conservation_ok ? "BALANCED" : "VIOLATION") : "–"}
          </strong>
          <span className="stat-foot">
            {data?.conservation_ok === false
              ? `${data.conservation_issues.length} lot(s) do not add up`
              : "every lot accounts for all parts"}
          </span>
        </div>
      </div>

      <div className="chip-row">
        {Object.entries(statusCounts).map(([status, count]) => (
          <span key={status} className="status-count">
            <StatusChip status={status} />
            <strong>{count}</strong>
          </span>
        ))}
        {!data && <span className="muted">Loading lot states…</span>}
      </div>

      <div className="two-col">
        <Section
          title="Containment holds"
          subtitle="Quarantine propagates to child lots. Release requires Quality Head sign-off."
        >
          {quarantined.length === 0 && data ? (
            <Empty>No lots are quarantined.</Empty>
          ) : (
            <ul className="hold-list">
              {quarantined.map((lot) => (
                <li key={lot.lot_id}>
                  <button type="button" className="hold-row" onClick={() => onOpenLot(lot.lot_id)}>
                    <div>
                      <span className="mono strong">{lot.lot_id}</span>
                      <span className="muted"> · {lot.part_no}</span>
                      <div className="hold-reason">{lot.quarantine_reason || "Containment hold"}</div>
                    </div>
                    <div className="hold-side">
                      <Chip tone="danger">{lot.qty} pcs</Chip>
                      {lot.quarantine_terminal ? <Chip tone="muted">TERMINAL</Chip> : null}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="Recent readings" subtitle="Newest first, including voided rows.">
          {(data?.recent_inspections || []).length === 0 ? (
            <Empty>No inspections recorded yet.</Empty>
          ) : (
            <table className="table compact">
              <thead>
                <tr>
                  <th>Reading</th>
                  <th>Class</th>
                  <th>Lot</th>
                  <th>When</th>
                </tr>
              </thead>
              <tbody>
                {data.recent_inspections.map((row) => (
                  <tr key={row.insp_id} className={row.is_voided ? "row-voided" : ""}>
                    <td className="mono">{Number(row.measured_mm).toFixed(3)}</td>
                    <td>
                      <Chip tone={classificationTone(row.classification)}>{row.classification}</Chip>
                      {row.is_voided ? <Chip tone="muted">VOID</Chip> : null}
                    </td>
                    <td className="mono">{row.lot_id}</td>
                    <td className="muted">{fmtTs(row.ts)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Section>
      </div>

      <Section title="Recent audit events">
        {(data?.recent_audit || []).length === 0 ? (
          <Empty>No audit entries yet.</Empty>
        ) : (
          <ul className="audit-list">
            {data.recent_audit.map((entry) => (
              <li key={entry.id}>
                <span className="mono muted">{entry.ts}</span>
                <Chip tone="neutral">{entry.action}</Chip>
                <span>
                  {entry.actor} <span className="muted">({entry.role || "system"})</span>
                </span>
                <span className="muted mono">{entry.entity_id || ""}</span>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}
