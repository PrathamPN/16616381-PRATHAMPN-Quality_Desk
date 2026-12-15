export const ROLE_LABEL = {
  inspector: "Quality Inspector",
  production_lead: "Production Lead",
  quality_head: "Quality Head",
  dispatch: "Dispatch Scanner",
};

export const DEMO_PINS = { Deepa: "1111", Sanjay: "2222", Vikram: "3333" };

export function statusTone(status) {
  switch (status) {
    case "READY":
      return "ok";
    case "QUARANTINED":
      return "danger";
    case "SCRAPPED":
      return "muted";
    case "DISPATCHED":
      return "info";
    case "REWORK":
      return "warn";
    default:
      return "neutral";
  }
}

export function classificationTone(value) {
  if (value === "PASS") return "ok";
  if (value === "REWORK") return "warn";
  if (value === "SCRAP") return "danger";
  return "neutral";
}

export function Chip({ children, tone = "neutral", title, className = "" }) {
  return (
    <span className={`chip chip-${tone} ${className}`} title={title}>
      {children}
    </span>
  );
}

export function StatusChip({ status }) {
  if (!status) return null;
  return (
    <Chip tone={statusTone(status)} title={`Lot status: ${status}`}>
      {String(status).replaceAll("_", " ")}
    </Chip>
  );
}

export function Field({ label, hint, children, className = "" }) {
  return (
    <label className={`field ${className}`}>
      <span className="field-label">{label}</span>
      {children}
      {hint ? <span className="field-hint">{hint}</span> : null}
    </label>
  );
}

export function Section({ title, actions, children, className = "", subtitle }) {
  return (
    <section className={`panel ${className}`}>
      {(title || actions) && (
        <header className="panel-head">
          <div>
            <h2>{title}</h2>
            {subtitle ? <p className="panel-subtitle">{subtitle}</p> : null}
          </div>
          <div className="panel-actions">{actions}</div>
        </header>
      )}
      {children}
    </section>
  );
}

export function ErrorBox({ error }) {
  if (!error) return null;
  return <div className="error-box">{error}</div>;
}

export function Empty({ children }) {
  return <div className="empty">{children}</div>;
}

export function fmtTs(ts) {
  if (!ts) return "–";
  const date = new Date(ts);
  return Number.isNaN(date.getTime()) ? ts : date.toLocaleString();
}

export function fmtNum(value, digits = 3) {
  if (value === null || value === undefined || value === "") return "–";
  const number = Number(value);
  return Number.isFinite(number) ? number.toFixed(digits) : String(value);
}

export function shortHash(hash, length = 12) {
  if (!hash) return "–";
  return hash.length > length ? `${hash.slice(0, length)}…` : hash;
}

export function Modal({ title, onClose, children, footer }) {
  return (
    <div className="modal-overlay" onMouseDown={onClose} role="presentation">
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header className="modal-head">
          <h3>{title}</h3>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close">
            ×
          </button>
        </header>
        <div className="modal-body">{children}</div>
        {footer ? <footer className="modal-foot">{footer}</footer> : null}
      </div>
    </div>
  );
}
