import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Chip, Empty, ErrorBox, Field, Section, StatusChip, fmtTs } from "./ui.jsx";

const STATUSES = ["IN_PRODUCTION", "INSPECTION", "REWORK", "QUARANTINED", "READY", "DISPATCHED", "SCRAPPED"];

export default function LotList({ session, specs, onOpenLot, notify }) {
  const [lots, setLots] = useState([]);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [onlyHeld, setOnlyHeld] = useState(false);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [form, setForm] = useState({ lot_id: "", part_no: "", machine: "", qty: 100 });
  const [creating, setCreating] = useState(false);

  const canCreate = ["production_lead", "quality_head"].includes(session.role);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setLots(
        await api.lots({
          search: search.trim() || undefined,
          status: status || undefined,
          quarantined: onlyHeld ? true : undefined,
        })
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [search, status, onlyHeld]);

  useEffect(() => {
    const timer = setTimeout(load, search ? 250 : 0);
    return () => clearTimeout(timer);
  }, [load, search]);

  async function createLot(event) {
    event.preventDefault();
    setCreating(true);
    setError(null);
    try {
      const lot = await api.createLot({
        lot_id: form.lot_id.trim(),
        part_no: form.part_no || specs[0]?.part_no,
        machine: form.machine.trim() || null,
        qty: Number(form.qty),
      });
      notify("success", `Lot ${lot.lot_id} created with ${lot.origin_qty} parts`);
      setForm({ lot_id: "", part_no: "", machine: "", qty: 100 });
      setShowCreate(false);
      await load();
    } catch (err) {
      setError(err.message);
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Lots &amp; inspection</h1>
          <p className="page-sub">
            Scan a lot, record a measurement, split quantities. Every split is conservation-checked.
          </p>
        </div>
        {canCreate ? (
          <button type="button" className="button primary" onClick={() => setShowCreate((v) => !v)}>
            {showCreate ? "Close" : "+ New lot"}
          </button>
        ) : null}
      </header>

      {showCreate && canCreate ? (
        <Section title="Create production lot">
          <form className="form-grid" onSubmit={createLot}>
            <Field label="Lot ID">
              <input
                required
                value={form.lot_id}
                onChange={(e) => setForm({ ...form, lot_id: e.target.value })}
                placeholder="LOT-903"
                pattern="[A-Za-z0-9_-]+"
              />
            </Field>
            <Field label="Part number">
              <select
                value={form.part_no || specs[0]?.part_no || ""}
                onChange={(e) => setForm({ ...form, part_no: e.target.value })}
              >
                {specs.map((spec) => (
                  <option key={spec.part_no} value={spec.part_no}>
                    {spec.part_no} · {spec.description}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Machine">
              <input
                value={form.machine}
                onChange={(e) => setForm({ ...form, machine: e.target.value })}
                placeholder="M05"
              />
            </Field>
            <Field label="Quantity">
              <input
                type="number"
                min="1"
                max="100000"
                required
                value={form.qty}
                onChange={(e) => setForm({ ...form, qty: e.target.value })}
              />
            </Field>
            <div className="form-actions">
              <button type="submit" className="button primary" disabled={creating}>
                {creating ? "Creating…" : "Create lot"}
              </button>
            </div>
          </form>
        </Section>
      ) : null}

      <Section
        title={`${lots.length} lot${lots.length === 1 ? "" : "s"}`}
        actions={
          <div className="filters">
            <input
              className="filter-input"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search lot / part…"
            />
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All statuses</option>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s.replaceAll("_", " ")}
                </option>
              ))}
            </select>
            <label className="inline-check">
              <input type="checkbox" checked={onlyHeld} onChange={(e) => setOnlyHeld(e.target.checked)} />
              Held only
            </label>
          </div>
        }
      >
        <ErrorBox error={error} />
        {loading ? (
          <p className="muted">Loading lots…</p>
        ) : lots.length === 0 ? (
          <Empty>No lots match the filters.</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Lot</th>
                <th>Part</th>
                <th>Machine</th>
                <th>Status</th>
                <th className="num">In process</th>
                <th className="num">Origin</th>
                <th>Rework</th>
                <th>Updated</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {lots.map((lot) => (
                <tr key={lot.lot_id} className={lot.quarantined ? "row-held" : ""}>
                  <td className="mono strong">
                    {lot.lot_id}
                    {lot.parent_lot ? <span className="muted"> ← {lot.parent_lot}</span> : null}
                  </td>
                  <td>{lot.part_no}</td>
                  <td>{lot.machine || "–"}</td>
                  <td>
                    <StatusChip status={lot.status} />
                    {lot.quarantined ? <Chip tone="danger">HOLD</Chip> : null}
                  </td>
                  <td className="num mono">{lot.qty}</td>
                  <td className="num mono">{lot.origin_qty}</td>
                  <td>{lot.rework_cycle ? <Chip tone="warn">cycle {lot.rework_cycle}/2</Chip> : "–"}</td>
                  <td className="muted small">{fmtTs(lot.updated_at)}</td>
                  <td>
                    <button type="button" className="button tiny" onClick={() => onOpenLot(lot.lot_id)}>
                      Open
                    </button>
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
