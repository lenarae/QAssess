import { useEffect, useState, type MouseEvent } from "react";
import { ArrowRight, ChevronDown, LogOut, Moon, ShieldCheck, Sun, UserRound } from "lucide-react";
import logo from "./assets/quadrant-logo.png";
import StaffRecords from "./StaffRecords";
import ExamManagement from "./exams/ExamManagement";
import InvitationManagement, { type InvitationPermissions } from "./exams/InvitationManagement";
import EvaluationQueue from "./evaluation/EvaluationQueue";
import Reporting, { type ReportingPermissions } from "./reporting/Reporting";
import type { EvaluationPermissions } from "./evaluation/evaluationApi";
import type { ExamPermissions } from "./exams/examApi";
import QuestionBank from "./questions/QuestionBank";
import type { QuestionPermissions } from "./questions/questionApi";
import StaffHome from "./StaffHome";
import StaffSettings from "./StaffSettings";
import { StaffAlerts, StaffSearch } from "./StaffHeaderTools";
import "./staffTheme.css";

export type Dashboard = {
  username: string;
  can_register_candidate: boolean;
  avatar?: string;
  theme?: "light" | "dark" | "";
  is_superuser: boolean;
  category_permissions: { add: boolean; change: boolean };
  candidate_count: number | null;
  category_count: number | null;
  csrf_token: string;
  question_permissions: QuestionPermissions;
  exam_permissions: ExamPermissions;
  invitation_permissions: InvitationPermissions;
  evaluation_permissions: EvaluationPermissions;
  reporting_permissions: ReportingPermissions;
};

export default function StaffPortal() {
  const [route, setRoute] = useState(() => location.pathname + location.search);
  const [profileOpen, setProfileOpen] = useState(false);
  const path = route.split("?")[0].replace(/\/?$/, "/");
  const isQuestionBank = path === "/admin/questions/";
  const isExamManagement = path === "/admin/exams/";
  const isInvitationManagement = path === "/admin/invitations/";
  const isEvaluation = path === "/admin/evaluations/";
  const isReporting = path === "/admin/analytics/" || path === "/admin/reporting/";
  const isSettings = path === "/admin/settings/";
  const records = path === "/admin/candidates/" ? "candidates" : undefined;
  const isModule = path !== "/admin/";
  const signInUrl = "/django-admin/login/?next=" + encodeURIComponent(route);
  const pageTitle = records ? "Candidates" : isReporting ? "Analytics and Results" : isEvaluation ? "Evaluation"
    : isInvitationManagement ? "Invitation Hub" : isExamManagement ? "Exam Management"
    : isQuestionBank ? "Question Bank" : isSettings ? "Profile & Account Settings" : "Staff portal";

  useEffect(() => {
    const sync = () => { setRoute(location.pathname + location.search); setProfileOpen(false); };
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, []);

  function navigate(event: MouseEvent<HTMLElement>) {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey ||
        !(event.target instanceof Element)) return;
    const anchor = event.target.closest("a");
    if (!anchor || anchor.target || anchor.hasAttribute("download") || anchor.origin !== location.origin ||
        !/^\/admin(?:\/(?:exams|questions|candidates|evaluations|invitations|reporting|analytics|settings))?\/?$/.test(anchor.pathname)) return;
    event.preventDefault();
    history.pushState(null, "", anchor.href);
    setRoute(anchor.pathname + anchor.search);
    setProfileOpen(false);
    window.scrollTo(0, 0);
    if (anchor.hash) requestAnimationFrame(() => document.getElementById(anchor.hash.slice(1))?.scrollIntoView());
  }
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    try {
      const saved = localStorage.getItem("qassess-staff-theme");
      if (saved === "light" || saved === "dark") return saved;
    } catch { /* The switch still works when storage is unavailable. */ }
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  });
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [status, setStatus] = useState<"loading" | "signed-out" | "ready" | "error">("loading");
  const [signingOut, setSigningOut] = useState(false);
  const [error, setError] = useState("");
  const [requestNumber, setRequestNumber] = useState(0);
  const [alertRefresh, setAlertRefresh] = useState(0);

  useEffect(() => {
    document.title = "Staff Portal | QAssess";
    const controller = new AbortController();
    fetch("/api/staff/dashboard/", { signal: controller.signal, cache: "no-store" })
      .then(async response => {
        if (controller.signal.aborted) return;
        if (response.status === 401 || response.status === 403) {
          window.location.replace(signInUrl);
          return;
        }
        if (!response.ok) throw new Error("Dashboard request failed");
        const data: Dashboard = await response.json();
        if (!controller.signal.aborted) {
          setDashboard(data);
          if (data.theme) setTheme(data.theme);
          setStatus("ready");
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setStatus("error");
      });
    return () => controller.abort();
  }, [requestNumber]);

  async function signOut() {
    if (!dashboard || signingOut) return;
    setSigningOut(true);
    setError("");
    try {
      const response = await fetch("/api/staff/logout/", {
        method: "POST",
        headers: { "X-CSRFToken": dashboard.csrf_token },
      });
      if (!response.ok) throw new Error("Sign-out failed");
      window.location.assign(signInUrl);
    } catch {
      setError("Sign-out failed. Refresh this page and try again.");
    } finally {
      setSigningOut(false);
    }
  }

  function toggleTheme() {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    try { localStorage.setItem("qassess-staff-theme", next); } catch { /* Optional persistence. */ }
    if (dashboard) void fetch("/api/staff/settings/", { method: "PATCH",
      headers: { "Content-Type": "application/json", "X-CSRFToken": dashboard.csrf_token }, body: JSON.stringify({ theme: next }),
    }).then(response => { if (!response.ok) throw new Error(); }).catch(() => setError("Theme changed in this browser. Account preference could not be saved."));
  }

  return (
    <main className="page-shell staff-shell" data-theme={theme} onClick={navigate} onKeyDown={e => { if (e.key === "Escape") setProfileOpen(false); }}>
      <header className="topbar staff-topbar">
        <a className="brand" href="/admin/" aria-label="QAssess staff home">
          <img className="brand-mark" src={logo} alt="" />
          <span className="brand-copy">
            <strong>QAssess</strong>
            <small>Quadrant Assessment System</small>
          </span>
        </a>
        <div className="header-links">
          {dashboard && <>
            <StaffSearch dashboard={dashboard} />
            <div className="staff-header-actions">
              <StaffAlerts refresh={alertRefresh} />
              <button type="button" role="switch" aria-checked={theme === "dark"}
                aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
                title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
                className="secondary-button staff-theme-toggle" onClick={toggleTheme}>
                {theme === "dark" ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
              </button>
            </div>
            <div className="staff-profile-menu">
              <button className="secondary-button staff-profile-trigger" type="button" aria-expanded={profileOpen}
                onClick={() => setProfileOpen(value => !value)}>
                {dashboard.avatar ? <img className="staff-avatar" src={dashboard.avatar} alt="" /> : <span className="staff-avatar"><UserRound size={17} /></span>}
                <span><small>Staff Portal</small><strong>{dashboard.username}</strong></span><ChevronDown size={15} aria-hidden="true" />
              </button>
              {profileOpen && <div className="staff-card staff-popup" aria-label="Profile menu">
                <a className="staff-profile-menu-item" href="/admin/settings/">
                  <UserRound size={16} aria-hidden="true" /> Profile &amp; Preferences
                </a>
                <a className="staff-profile-menu-item" href="/">
                  <ArrowRight size={16} aria-hidden="true" /> Switch to Candidate Portal
                </a>
                <button className="staff-profile-menu-item staff-profile-signout" onClick={signOut} disabled={signingOut}>
                  <LogOut size={16} aria-hidden="true" /> {signingOut ? "Signing out…" : "Sign out"}
                </button>
              </div>}
            </div>
          </>}
        </div>
      </header>
      {dashboard && <nav className="staff-workspace-nav" aria-label="Staff workspace">
        {[
          { name: "Dashboard", href: "/admin/", show: true },
          { name: "Exams", href: "/admin/exams/", show: dashboard.exam_permissions.view || dashboard.exam_permissions.add },
          { name: "Question Bank", href: "/admin/questions/", show: dashboard.question_permissions.view || dashboard.question_permissions.add },
          { name: "Candidates", href: "/admin/candidates/", show: dashboard.candidate_count != null || dashboard.can_register_candidate },
          { name: "Evaluations", href: "/admin/evaluations/", show: dashboard.evaluation_permissions.view },
          { name: "Invitation Hub", href: "/admin/invitations/", show: Object.values(dashboard.invitation_permissions).some(Boolean) },
          { name: "Analytics & Reports", href: "/admin/analytics/", show: dashboard.reporting_permissions.view },
        ].filter(tab => tab.show).map(tab => <a key={tab.href} href={tab.href}
          aria-current={(isReporting && tab.href === "/admin/analytics/" || path === tab.href) ? "page" : undefined}>{tab.name}</a>)}
      </nav>}

      <section key={route} className={isModule ? "staff-content staff-question-content" : "staff-content"}
        aria-labelledby="staff-title" aria-busy={status === "loading"}>
        {!records && <h1 id="staff-title">{pageTitle}</h1>}
        {error && <p className="form-error" role="alert">{error}</p>}
        {status === "loading" && <p role="status">Loading staff portal…</p>}
        {status === "error" && (
          <div className="staff-card">
            <p role="alert">The staff portal could not connect to the server.</p>
            <button className="secondary-button" onClick={() => {
              setStatus("loading");
              setRequestNumber(number => number + 1);
            }}>Retry</button>
          </div>
        )}
        {status === "signed-out" && (
          <div className="staff-card staff-sign-in">
            <span className="staff-icon"><ShieldCheck size={26} aria-hidden="true" /></span>
            <h2>Staff sign in</h2>
            <p>Use your QAssess staff account to access the dashboard.</p>
            <a className="staff-primary" href={signInUrl}>Sign in <ArrowRight size={18} aria-hidden="true" /></a>
          </div>
        )}
        {status === "ready" && isQuestionBank && dashboard && (
          <QuestionBank csrfToken={dashboard.csrf_token} permissions={dashboard.question_permissions} />
        )}
        {status === "ready" && isExamManagement && dashboard && (
          <ExamManagement csrfToken={dashboard.csrf_token} permissions={dashboard.exam_permissions} />
        )}
        {status === "ready" && isInvitationManagement && dashboard && (
          Object.values(dashboard.invitation_permissions).some(Boolean)
            ? <InvitationManagement csrf={dashboard.csrf_token} permissions={dashboard.invitation_permissions}
              canViewCandidates={dashboard.candidate_count != null} />
            : <p>Your account does not have invitation permissions.</p>
        )}
        {status === "ready" && isEvaluation && dashboard && (
          dashboard.evaluation_permissions?.view
            ? <EvaluationQueue csrf={dashboard.csrf_token} permissions={dashboard.evaluation_permissions} />
            : <p>Your account does not have evaluation viewing permission.</p>
        )}
        {status === "ready" && isReporting && dashboard && (
          dashboard.reporting_permissions?.view
            ? <Reporting csrf={dashboard.csrf_token} permissions={dashboard.reporting_permissions} />
            : <p>Your account does not have reporting permission.</p>
        )}
        {status === "ready" && records && dashboard && (
          (dashboard.candidate_count != null || dashboard.can_register_candidate)
            ? <StaffRecords kind={records} canView={dashboard.candidate_count != null}
              canRegister={dashboard.can_register_candidate} csrf={dashboard.csrf_token} />
            : <p>Your account does not have permission to view {records}.</p>
        )}
        {status === "ready" && isSettings && dashboard && <StaffSettings csrf={dashboard.csrf_token} theme={theme} toggleTheme={toggleTheme} canEditEmployee={dashboard.is_superuser} onAvatar={avatar => setDashboard(previous => previous ? { ...previous, avatar } : previous)}
          onSaved={() => setAlertRefresh(value => value + 1)} />}
        {status === "ready" && !isModule && dashboard && <StaffHome dashboard={dashboard} />}
      </section>
      <footer className="footer"><span>© {new Date().getFullYear()} Quadrant IT Services</span>
        {dashboard?.is_superuser && <a className="staff-admin-link" href="/django-admin/">Django administration</a>}
      </footer>
    </main>
  );
}