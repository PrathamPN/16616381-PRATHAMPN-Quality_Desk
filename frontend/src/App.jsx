import { useEffect, useState } from "react";
import { api, loadSession, persistSession } from "./api";
import AuditPage from "./components/AuditPage.jsx";
import Dashboard from "./components/Dashboard.jsx";
import DispatchGate from "./components/DispatchGate.jsx";
import Login from "./components/Login.jsx";
import LotDetail from "./components/LotDetail.jsx";
import LotList from "./components/LotList.jsx";
import { ROLE_LABEL } from "./components/ui.jsx";

const NAV = [
  { key: "dashboard", label: "Overview", icon: "▦" },
  { key: "lots", label: "Lots & Inspection", icon: "◫" },
  { key: "dispatch", label: "Dispatch Gate", icon: "⇥" },
  { key: "audit", label: "Audit & Integrity", icon: "⌘", roles: ["quality_head"] },
];

export default function App() {
  const [session, setSession] = useState(() => loadSession());
  const [users, setUsers] = useState([]);
  const [specs, setSpecs] = useState([]);
  const [view, setView] = useState("dashboard");
  const [selectedLot, setSelectedLot] = useState(null);
  const [busy, setBusy] = useState(false);
  const [loginError, setLoginError] = useState(null);
  const [toast, setToast] = useState(null);

  useEffect(() => {
    api.users().then(setUsers).catch(() => setUsers([]));
  }, []);

  useEffect(() => {
    if (!session) return;
    api.specs().then(setSpecs).catch(() => setSpecs([]));
  }, [session]);

  useEffect(() => {
    if (!toast) return undefined;
    const timer = setTimeout(() => setToast(null), 4500);
    return () => clearTimeout(timer);
  }, [toast]);

  function notify(type, message) {
    setToast({ type, message, id: Date.now() });
  }

  async function handleLogin(name, pin) {
    setBusy(true);
    setLoginError(null);
    try {
      const result = await api.login(name, pin);
      const next = { token: result.token, user: result.user };
      persistSession(next);
      setSession(next);
      setView("dashboard");
      setSelectedLot(null);
    } catch (error) {
      setLoginError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleLogout() {
    try {
      await api.logout();
    } catch {
      /* token may already be gone - local logout still wins */
    }
    persistSession(null);
    setSession(null);
    setSelectedLot(null);
    setView("dashboard");
  }

  function openLot(lotId) {
    setSelectedLot(lotId);
    setView("lots");
  }

  function navigate(key) {
    if (key === "lots") setSelectedLot(null);
    setView(key);
  }

  if (!session) {
    return <Login users={users} onLogin={handleLogin} error={loginError} busy={busy} />;
  }

  const role = session.user.role;
  const navItems = NAV.filter((item) => !item.roles || item.roles.includes(role));

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark small">U2</div>
          <div>
            <strong>Containment Desk</strong>
            <span>Unit-2 Quality</span>
          </div>
        </div>

        <nav className="sidebar-nav">
          {navItems.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`nav-item ${view === item.key ? "active" : ""}`}
              onClick={() => navigate(item.key)}
            >
              <span className="nav-icon" aria-hidden="true">{item.icon}</span>
              {item.label}
            </button>
          ))}
        </nav>

        <div className="sidebar-foot">
          <div className="signed-in">
            <span className="signed-in-name">{session.user.name}</span>
            <span className="signed-in-role">{ROLE_LABEL[role] || role}</span>
          </div>
          <button type="button" className="button ghost small" onClick={handleLogout}>
            Sign out
          </button>
        </div>
      </aside>

      <main className="main">
        {view === "dashboard" && <Dashboard session={session.user} onOpenLot={openLot} notify={notify} />}
        {view === "lots" &&
          (selectedLot ? (
            <LotDetail
              lotId={selectedLot}
              session={session.user}
              specs={specs}
              onBack={() => setSelectedLot(null)}
              notify={notify}
            />
          ) : (
            <LotList session={session.user} specs={specs} onOpenLot={openLot} notify={notify} />
          ))}
        {view === "dispatch" && <DispatchGate session={session.user} notify={notify} />}
        {view === "audit" && <AuditPage session={session.user} />}
      </main>

      {toast ? (
        <div key={toast.id} className={`toast toast-${toast.type}`} role="status">
          {toast.message}
        </div>
      ) : null}
    </div>
  );
}
