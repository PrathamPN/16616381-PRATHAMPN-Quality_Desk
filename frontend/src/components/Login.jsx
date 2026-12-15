import { useEffect, useState } from "react";
import { DEMO_PINS, ErrorBox, ROLE_LABEL } from "./ui.jsx";

export default function Login({ users, onLogin, error, busy }) {
  const [name, setName] = useState(users[0]?.name || "Deepa");
  const [pin, setPin] = useState("");

  useEffect(() => {
    if (users.length && !users.some((u) => u.name === name)) {
      setName(users[0].name);
    }
  }, [users, name]);

  function submit(event) {
    event.preventDefault();
    if (!pin) return;
    onLogin(name, pin);
  }

  const selected = users.find((u) => u.name === name);

  return (
    <div className="login-screen">
      <div className="login-card">
        <div className="login-brand">
          <div className="brand-mark">U2</div>
          <div>
            <h1>Quality Inspection &amp; Scrap Containment Desk</h1>
            <p>Unit-2 precision components · LAN-only terminal</p>
          </div>
        </div>

        <form onSubmit={submit} className="login-form">
          <div className="login-users">
            {users.map((user) => (
              <button
                type="button"
                key={user.name}
                className={`login-user ${user.name === name ? "selected" : ""}`}
                onClick={() => setName(user.name)}
              >
                <span className="login-user-name">{user.name}</span>
                <span className="login-user-role">{ROLE_LABEL[user.role] || user.role}</span>
              </button>
            ))}
          </div>

          <label className="field">
            <span className="field-label">PIN for {selected?.name || name}</span>
            <input
              type="password"
              inputMode="numeric"
              autoFocus
              maxLength={12}
              value={pin}
              onChange={(event) => setPin(event.target.value)}
              placeholder="••••"
            />
            <span className="field-hint">
              Demo PIN: {DEMO_PINS[name] || "see README"} · sessions expire after 12 h
            </span>
          </label>

          <ErrorBox error={error} />

          <button type="submit" className="button primary wide" disabled={busy || !pin}>
            {busy ? "Verifying…" : "Sign in"}
          </button>
        </form>

        <p className="login-foot">
          Dispatch gate uses the read-only <code>X-API-Key</code> instead of a PIN session.
        </p>
      </div>
    </div>
  );
}
