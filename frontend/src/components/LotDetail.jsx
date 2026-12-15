import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import {
  Chip,
  Empty,
  ErrorBox,
  Field,
  Modal,
  Section,
  StatusChip,
  classificationTone,
  fmtNum,
  fmtTs,
} from "./ui.jsx";

export default function LotDetail({ lotId, session, specs, onBack, notify }) {
  const [detail, setDetail] = useState(null);
  const [tree, setTree] = useState(null);
  const [error, setError] = useState(null);
  const [voidTarget, setVoidTarget] = useState(null);

  const load = useCallback(async () => {
    try {
      const [d, g] = await Promise.all([api.lot(lotId), api.genealogy(lotId)]);
      setDetail(d);
      setTree(g?.tree || null);
      setError(null);
    } catch (err) {
      setError(err.message);
    }
  }, [lotId]);

  useEffect(() => {
    setDetail(null);
    setTree(null);
    load();
  }, [load]);

  if (error && !detail) {
    return (
      <div className="page">
        <button type="button" className="link-button" onClick={onBack}>
          ← All lots
        </button>
        <ErrorBox error={error} />
      </div>
    );
  }
  if (!detail) {
    return (
      <div className="page">
        <p className="muted">Loading {lotId}…</p>
      </div>
    );
  }

  const lot = detail.lot;
  const spec = detail.spec || specs.find((s) => s.part_no === lot.part_no) || null;
  const role = session.role;
  const canInspect = ["inspector", "quality_head"].includes(role);
  const canSplit = ["production_lead", "quality_head"].includes(role);
  const canDispatch = ["production_lead", "quality_head"].includes(role);
  const canQuarantine = ["inspector", "quality_head"].includes(role);
  const isQuality = role === "quality_head";
  const terminal = ["DISPATCHED", "SCRAPPED"].includes(lot.status);

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <button type="button" className="link-button" onClick={onBack}>
            ← All lots
          </button>
          <h1 className="mono">{lot.lot_id}</h1>
          <div className="chip-row">
            <StatusChip status={lot.status} />
            <Chip tone="neutral">{lot.part_no}</Chip>
            {lot.machine ? <Chip tone="neutral">Machine {lot.machine}</Chip> : null}
            {lot.rework_cycle ? <Chip tone="warn">Rework cycle {lot.rework_cycle}/2</Chip> : null}
            {lot.quarantined ? <Chip tone="danger">CONTAINMENT HOLD</Chip> : null}
            {lot.quarantine_terminal ? <Chip tone="muted">TERMINAL</Chip> : null}
          </div>
        </div>
        <button type="button" className="button ghost" onClick={load}>
          Refresh
        </button>
      </header>

      <ErrorBox error={error} />

      {lot.quarantined ? (
        <div className="banner danger">
          <strong>Quarantined:</strong> {lot.quarantine_reason || "Containment hold"}
          <span className="banner-sub">
            Descendants were held when containment fired. Dispatch is hard-blocked until a Quality
            Head signs a 100% containment sort.
          </span>
        </div>
      ) : null}

      {lot.containment_signed_by ? (
        <div className="banner ok">
          <strong>Containment signed off</strong> by {lot.containment_signed_by} at{" "}
          {fmtTs(lot.containment_signed_at)}
          {lot.containment_note ? <span className="banner-sub">{lot.containment_note}</span> : null}
        </div>
      ) : null}

      <div className="lot-meta">
        <Meta label="Origin qty" value={lot.origin_qty} />
        <Meta label="In process" value={lot.qty} />
        <Meta label="Scrapped" value={lot.scrapped_qty} />
        <Meta label="Dispatched" value={lot.dispatched_qty} />
        <Meta label="Parent" value={lot.parent_lot || "—"} mono />
        <Meta label="Root" value={lot.root_lot} mono />
        <Meta label="Created by" value={lot.created_by || "seed"} />
        <Meta label="Created" value={fmtTs(lot.created_at)} />
      </div>

      <Conservation data={detail.conservation} />

      <div className="two-col wide-left">
        <div className="stack">
          <InspectForm
            lotId={lot.lot_id}
            spec={spec}
            canInspect={canInspect}
            terminal={terminal || lot.qty <= 0}
            notify={notify}
            onDone={load}
          />
          <SplitForm
            lot={lot}
            detail={detail}
            canSplit={canSplit}
            notify={notify}
            onDone={load}
          />
        </div>
        <LotActions
          lot={lot}
          isQuality={isQuality}
          canDispatch={canDispatch}
          canQuarantine={canQuarantine}
          notify={notify}
          onDone={load}
        />
      </div>

      <Section
        title="Inspection history"
        subtitle="Readings are immutable. Voiding keeps the original row and requires a reason."
      >
        <InspectionsTable
          inspections={detail.inspections}
          canVoid={canInspect}
          onVoid={setVoidTarget}
        />
      </Section>

      <Section title="Lot genealogy" subtitle="Parent → children across splits and rework passes.">
        {tree ? (
          <div className="tree">
            <TreeNode node={tree} currentId={lot.lot_id} />
          </div>
        ) : (
          <Empty>No genealogy available.</Empty>
        )}
      </Section>

      <div className="two-col">
        <Section title="Quantity ledger">
          {detail.ledger.length === 0 ? (
            <Empty>No quantity movements yet.</Empty>
          ) : (
            <table className="table compact">
              <thead>
                <tr>
                  <th>Kind</th>
                  <th className="num">Qty</th>
                  <th>Counterpart</th>
                  <th>Actor</th>
                  <th>When</th>
                </tr>
              </thead>
              <tbody>
                {detail.ledger.map((row) => (
                  <tr key={row.id}>
                    <td>
                      <Chip
                        tone={
                          row.kind === "SCRAP"
                            ? "danger"
                            : row.kind === "DISPATCH"
                              ? "info"
                              : "neutral"
                        }
                      >
                        {row.kind}
                      </Chip>
                    </td>
                    <td className="num mono">{row.qty}</td>
                    <td className="mono">{row.counterparty_lot || "–"}</td>
                    <td>{row.actor}</td>
                    <td className="muted small">{fmtTs(row.ts)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Section>

        <Section title="Audit trail (this lot)">
          {detail.audit.length === 0 ? (
            <Empty>No audit entries for this lot.</Empty>
          ) : (
            <ul className="audit-list tight">
              {detail.audit.map((entry) => (
                <li key={entry.id}>
                  <Chip tone="neutral">{entry.action}</Chip>
                  <span>{entry.actor}</span>
                  <span className="muted small">{fmtTs(entry.ts)}</span>
                </li>
              ))}
            </ul>
          )}
        </Section>
      </div>

      {voidTarget ? (
        <VoidModal
          inspection={voidTarget}
          onClose={() => setVoidTarget(null)}
          notify={notify}
          onDone={() => {
            setVoidTarget(null);
            load();
          }}
        />
      ) : null}
    </div>
  );
}

function Meta({ label, value, mono }) {
  return (
    <div className="meta-item">
      <span>{label}</span>
      <strong className={mono ? "mono" : ""}>{value}</strong>
    </div>
  );
}

function Conservation({ data }) {
  return (
    <div className={`conservation ${data.ok ? "ok" : "bad"}`}>
      <div className="conservation-eq">
        <EqPart value={data.in_process} label="in process" />
        <span className="eq-op">+</span>
        <EqPart value={data.scrapped} label="scrapped" />
        <span className="eq-op">+</span>
        <EqPart value={data.dispatched} label="dispatched" />
        <span className="eq-op">+</span>
        <EqPart value={data.children} label="children" />
        <span className="eq-op">=</span>
        <EqPart value={data.total} label={`of ${data.origin_qty} original`} strong />
      </div>
      <Chip tone={data.ok ? "ok" : "danger"}>
        {data.ok ? "PARTS BALANCED" : `DELTA ${data.delta}`}
      </Chip>
    </div>
  );
}

function EqPart({ value, label, strong }) {
  return (
    <span className={`eq-part ${strong ? "strong" : ""}`}>
      <strong>{value}</strong>
      <small>{label}</small>
    </span>
  );
}

function InspectForm({ lotId, spec, canInspect, terminal, notify, onDone }) {
  const [measured, setMeasured] = useState("");
  const [sampleNo, setSampleNo] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);

  const preview = useMemo(() => {
    if (measured === "" || !spec) return null;
    const value = Number(measured);
    if (!Number.isFinite(value) || value < 0) return null;
    const v = Math.round(value * 1000) / 1000;
    if (v < spec.scrap_below || v > spec.scrap_above) return "SCRAP";
    if (v >= spec.rework_min && v <= spec.rework_max) return "REWORK";
    if (v >= spec.pass_min && v <= spec.pass_max) return "PASS";
    return "SCRAP";
  }, [measured, spec]);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await api.inspect(lotId, {
        measured_mm: Number(measured),
        sample_no: sampleNo ? Number(sampleNo) : null,
      });
      setResult(response);
      setMeasured("");
      setSampleNo("");
      notify("success", `Reading recorded: ${response.inspection.classification}`);
      onDone();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section
      title="Record measurement"
      subtitle={
        spec
          ? `${spec.part_no} · ${spec.description} · ${spec.dimension} · nominal ${fmtNum(spec.nominal)} mm`
          : "No part specification found"
      }
    >
      {spec ? (
        <div className="band-legend">
          <span className="band pass">PASS {fmtNum(spec.pass_min)}–{fmtNum(spec.pass_max)}</span>
          <span className="band rework">REWORK {fmtNum(spec.rework_min)}–{fmtNum(spec.rework_max)}</span>
          <span className="band scrap">
            SCRAP &lt;{fmtNum(spec.scrap_below)} or &gt;{fmtNum(spec.scrap_above)}
          </span>
        </div>
      ) : null}

      {canInspect && !terminal ? (
        <form onSubmit={submit}>
          <div className="inline-form">
            <Field label="Measured (mm)">
              <input
                inputMode="decimal"
                required
                value={measured}
                onChange={(e) => setMeasured(e.target.value)}
                placeholder="24.972"
              />
            </Field>
            <Field label="Sample #" hint="optional">
              <input
                type="number"
                min="1"
                value={sampleNo}
                onChange={(e) => setSampleNo(e.target.value)}
                placeholder="1"
              />
            </Field>
            <button type="submit" className="button primary" disabled={busy || measured === ""}>
              {busy ? "Recording…" : "Record reading"}
            </button>
          </div>
          {preview ? (
            <p className="preview-line">
              Preview: <Chip tone={classificationTone(preview)}>{preview}</Chip>{" "}
              <span className="muted">server re-classifies on save</span>
            </p>
          ) : null}
        </form>
      ) : (
        <p className="muted">
          {terminal ? "This lot is terminal and cannot be inspected." : "Your role cannot record readings."}
        </p>
      )}

      <ErrorBox error={error} />

      {result ? (
        <div className={`result-banner tone-${classificationTone(result.inspection.classification)}`}>
          <div className="result-head">
            <Chip tone={classificationTone(result.inspection.classification)}>
              {result.inspection.classification}
            </Chip>
            <span className="mono">{fmtNum(result.inspection.measured_mm)} mm</span>
            {result.inspection.raw_classification !== result.inspection.classification ? (
              <span className="muted">raw: {result.inspection.raw_classification}</span>
            ) : null}
          </div>
          {result.classification.forced_reason ? (
            <p className="danger-text">{result.classification.forced_reason}</p>
          ) : null}
          {result.inspection.suspect_reason ? (
            <p className="warn-text">Typo check: {result.inspection.suspect_reason}</p>
          ) : null}
          {result.auto_quarantine?.triggered ? (
            <p className="danger-text">
              Quarantine applied to: {result.auto_quarantine.affected_lots.join(", ")}
            </p>
          ) : null}
        </div>
      ) : null}
    </Section>
  );
}

function SplitForm({ lot, detail, canSplit, notify, onDone }) {
  const [good, setGood] = useState("0");
  const [rework, setRework] = useState("0");
  const [scrap, setScrap] = useState("0");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const g = Number(good) || 0;
  const rw = Number(rework) || 0;
  const sc = Number(scrap) || 0;
  const total = g + rw + sc;
  const remaining = lot.qty - total;
  const reworkBlocked = rw > 0 && lot.rework_cycle >= 2;
  const locked = lot.quarantined || ["DISPATCHED", "SCRAPPED"].includes(lot.status);
  const invalid = total <= 0 || total > lot.qty || reworkBlocked;
  const conserved =
    detail.conservation.children + g + rw + (detail.conservation.scrapped + sc) + remaining ===
    detail.conservation.origin_qty;

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await api.split(lot.lot_id, {
        good_qty: g,
        rework_qty: rw,
        scrap_qty: sc,
        note: note.trim() || null,
      });
      const count = response.children?.length || 0;
      notify("success", `Split recorded: ${count} child lot${count === 1 ? "" : "s"}, ${sc} scrapped`);
      setGood("0");
      setRework("0");
      setScrap("0");
      setNote("");
      onDone();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section
      title="Split lot"
      subtitle="Good and rework parts become child lots; scrap is disposed on this lot. Conservation is enforced in one transaction."
    >
      <form onSubmit={submit}>
        <div className="split-grid">
          <Field label="Good child">
            <input type="number" min="0" value={good} onChange={(e) => setGood(e.target.value)} disabled={locked} />
          </Field>
          <Field
            label={`Rework child${rw ? ` (cycle ${Math.min(lot.rework_cycle + 1, 2)}/2)` : ""}`}
            hint={lot.rework_cycle >= 2 ? "cap reached" : undefined}
          >
            <input
              type="number"
              min="0"
              value={rework}
              onChange={(e) => setRework(e.target.value)}
              disabled={locked || lot.rework_cycle >= 2}
            />
          </Field>
          <Field label="Scrap">
            <input type="number" min="0" value={scrap} onChange={(e) => setScrap(e.target.value)} disabled={locked} />
          </Field>
          <Field label="Note" hint="optional">
            <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Tool wear on M05…" />
          </Field>
        </div>

        <div className="split-preview">
          <div><span>Available</span><strong>{lot.qty}</strong></div>
          <div><span>Moved</span><strong>{total}</strong></div>
          <div className={remaining >= 0 ? "" : "bad"}><span>Remaining</span><strong>{remaining}</strong></div>
          <div className={conserved ? "ok" : "bad"}>
            <span>Conservation</span>
            <strong>{conserved ? "balanced" : "invalid"}</strong>
          </div>
        </div>

        {reworkBlocked ? (
          <p className="danger-text">Rework cap reached (2 passes). Scrap or pass the lot instead.</p>
        ) : null}
        {lot.quarantined ? (
          <p className="danger-text">Quarantined lots cannot be split. Resolve containment first.</p>
        ) : null}
        <ErrorBox error={error} />

        <div className="form-actions">
          <button
            type="submit"
            className="button primary"
            disabled={!canSplit || locked || invalid || busy}
          >
            {busy ? "Splitting…" : "Split lot"}
          </button>
          {!canSplit ? <span className="muted small">Requires production lead or quality head.</span> : null}
        </div>
      </form>
    </Section>
  );
}

function LotActions({ lot, isQuality, canDispatch, canQuarantine, notify, onDone }) {
  const [reason, setReason] = useState("");
  const [decision, setDecision] = useState("RELEASE");
  const [containmentNote, setContainmentNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const terminal = ["DISPATCHED", "SCRAPPED"].includes(lot.status);

  async function run(action, successMessage) {
    setBusy(true);
    setError(null);
    try {
      await action();
      notify("success", successMessage);
      setReason("");
      setContainmentNote("");
      onDone();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section title="Disposition & dispatch" className="stack">
      <div className="action-group">
        <span className="action-label">Final inspection</span>
        <div className="button-row">
          <button
            type="button"
            className="button ok"
            disabled={busy || !canDispatch || lot.quarantined || terminal || lot.qty <= 0}
            onClick={() => run(() => api.finalize(lot.lot_id, "PASS", "Final inspection passed"), "Lot marked READY")}
          >
            PASS → READY
          </button>
          <button
            type="button"
            className="button danger"
            disabled={busy || !canDispatch || lot.quarantined || terminal}
            onClick={() => run(() => api.finalize(lot.lot_id, "FAIL", "Final inspection failed"), "Lot quarantined")}
          >
            FAIL → QUARANTINE
          </button>
        </div>
      </div>

      <div className="action-group">
        <span className="action-label">Dispatch release</span>
        <button
          type="button"
          className="button primary"
          disabled={busy || !canDispatch || lot.quarantined || lot.status !== "READY" || lot.qty <= 0}
          onClick={() => run(() => api.dispatch(lot.lot_id, "Dispatch release"), "Lot dispatched")}
        >
          Release to dispatch
        </button>
        <p className="hint">Gate requires status READY, no hold, qty &gt; 0.</p>
      </div>

      {canQuarantine ? (
        <div className="action-group">
          <span className="action-label">Manual quarantine</span>
          <div className="inline-form">
            <input
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Reason (min 5 chars)"
            />
            <button
              type="button"
              className="button danger"
              disabled={busy || lot.quarantined || terminal || reason.trim().length < 5}
              onClick={() => run(() => api.quarantine(lot.lot_id, reason.trim()), "Quarantine applied to lot and children")}
            >
              Quarantine
            </button>
          </div>
        </div>
      ) : null}

      {isQuality && lot.quarantined ? (
        <div className="action-group containment-box">
          <span className="action-label">Containment sign-off (Quality Head)</span>
          <div className="inline-form">
            <select value={decision} onChange={(e) => setDecision(e.target.value)}>
              <option value="RELEASE">RELEASE (100% sort done)</option>
              <option value="SCRAP">SCRAP</option>
            </select>
            <input
              value={containmentNote}
              onChange={(e) => setContainmentNote(e.target.value)}
              placeholder="Containment note (min 5 chars)"
            />
            <button
              type="button"
              className="button"
              disabled={busy || containmentNote.trim().length < 5}
              onClick={() =>
                run(
                  () => api.containment(lot.lot_id, decision, containmentNote.trim()),
                  decision === "RELEASE" ? "Containment released to READY" : "Lot scrapped"
                )
              }
            >
              Sign off
            </button>
          </div>
          {lot.quarantine_terminal ? (
            <p className="hint danger-text">Terminal quarantine from the rework cap: only SCRAP is allowed.</p>
          ) : null}
        </div>
      ) : null}

      <ErrorBox error={error} />
    </Section>
  );
}

function InspectionsTable({ inspections, canVoid, onVoid }) {
  if (!inspections.length) return <Empty>No readings recorded.</Empty>;
  return (
    <table className="table compact">
      <thead>
        <tr>
          <th>ID</th>
          <th>Sample</th>
          <th className="num">Measured</th>
          <th>Class</th>
          <th>Flags</th>
          <th>Inspector</th>
          <th>When</th>
          <th>Void</th>
        </tr>
      </thead>
      <tbody>
        {inspections.map((i) => (
          <tr key={i.insp_id} className={i.is_voided ? "row-voided" : ""}>
            <td className="mono">{i.insp_id}</td>
            <td>{i.sample_no ?? "–"}</td>
            <td className="num mono">{fmtNum(i.measured_mm)}</td>
            <td>
              <Chip tone={classificationTone(i.classification)}>{i.classification}</Chip>
            </td>
            <td>
              {i.forced ? (
                <Chip tone="warn" title="Classification coerced by the rework cap">
                  FORCED
                </Chip>
              ) : null}
              {i.suspect ? (
                <Chip tone="danger" title={i.suspect_reason}>
                  SUSPECT TYPO
                </Chip>
              ) : null}
              {i.is_voided ? <Chip tone="muted">VOID: {i.void_reason}</Chip> : null}
            </td>
            <td>{i.inspector}</td>
            <td className="muted small">{fmtTs(i.ts)}</td>
            <td>
              {canVoid && !i.is_voided ? (
                <button type="button" className="button tiny ghost" onClick={() => onVoid(i)}>
                  Void…
                </button>
              ) : null}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function VoidModal({ inspection, onClose, onDone, notify }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.voidInspection(inspection.insp_id, reason.trim());
      notify("success", `Reading ${inspection.insp_id} voided`);
      onDone();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={`Void reading ${inspection.insp_id}`} onClose={onClose}>
      <p className="muted">
        The reading {fmtNum(inspection.measured_mm)} mm ({inspection.classification}) is kept in the
        audit trail. Voiding excludes it from the consecutive-SCRAP streak, but it does{" "}
        <strong>not</strong> release an existing quarantine.
      </p>
      <form onSubmit={submit}>
        <Field label="Mandatory reason" hint="Minimum 5 characters. Be specific: typo, probe error, wrong unit…">
          <textarea rows="3" value={reason} onChange={(e) => setReason(e.target.value)} autoFocus />
        </Field>
        <ErrorBox error={error} />
        <div className="form-actions">
          <button type="button" className="button ghost" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="button danger" disabled={busy || reason.trim().length < 5}>
            {busy ? "Voiding…" : "Void reading"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function TreeNode({ node, currentId }) {
  return (
    <div className="tree-node">
      <div className={`tree-row ${node.lot_id === currentId ? "current" : ""}`}>
        <span className="mono strong">{node.lot_id}</span>
        <StatusChip status={node.status} />
        {node.quarantined ? <Chip tone="danger">HOLD</Chip> : null}
        {node.rework_cycle > 0 ? <Chip tone="warn">RW{node.rework_cycle}</Chip> : null}
        <span className="muted">
          {node.qty}/{node.origin_qty} pcs
        </span>
      </div>
      {node.children?.length ? (
        <div className="tree-children">
          {node.children.map((child) => (
            <TreeNode key={child.lot_id} node={child} currentId={currentId} />
          ))}
        </div>
      ) : null}
    </div>
  );
}
