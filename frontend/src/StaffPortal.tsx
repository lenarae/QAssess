import { useEffect, useState } from "react";
import { ArrowRight, LogOut, Moon, ShieldCheck, Sun } from "lucide-react";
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

const isQuestionBank = /^\/admin\/questions\/?$/.test(window.location.pathname);
const isExamManagement = /^\/admin\/exams\/?$/.test(window.location.pathname);
const isInvitationManagement = /^\/admin\/invitations\/?$/.test(window.location.pathname);
const isEvaluation = /^\/admin\/evaluations\/?$/.test(window.location.pathname);
const isReporting = /^\/admin\/reporting\/?$/.test(window.location.pathname);
const isSettings = /^\/admin\/settings\/?$/.test(window.location.pathname);
const records = /^\/admin\/(candidates|categories)\/?$/.exec(window.location.pathname)?.[1] as "candidates" | "categories" | undefined;
const isModule = isQuestionBank || isExamManagement || isInvitationManagement || isEvaluation || isReporting || isSettings || !!records;
const signInUrl = "/django-admin/login/?next=" + encodeURIComponent(isModule ? window.location.pathname + window.location.search : "/admin/");
const pageTitle = records === "candidates" ? "Candidates" : records === "categories" ? "Categories"
  : isReporting ? "Analytics and Results" : isEvaluation ? "Evaluation" : isInvitationManagement ? "Invitation Management"
  : isExamManagement ? "Exam Management" : isQuestionBank ? "Question Bank" : isSettings ? "Settings" : "Staff portal";

export default function StaffPortal() {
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
      setDashboard(null);
      setStatus("signed-out");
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
  }

  return (
    <main className="page-shell staff-shell" data-theme={theme}>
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
            <StaffAlerts refresh={alertRefresh} />
            <span className="staff-account">{dashboard.username}</span>
          </>}
          <a href="/">Candidate portal</a>
          <button type="button" className="secondary-button staff-action" aria-pressed={theme === "dark"} onClick={toggleTheme}>
            {theme === "dark" ? <Sun size={16} aria-hidden="true" /> : <Moon size={16} aria-hidden="true" />}
            {theme === "dark" ? "Light mode" : "Dark mode"}
          </button>
          {dashboard && (
            <button className="secondary-button staff-action" onClick={signOut} disabled={signingOut}>
              <LogOut size={16} aria-hidden="true" /> {signingOut ? "Signing out…" : "Sign out"}
            </button>
          )}
        </div>
      </header>
      {dashboard && <nav className="staff-workspace-nav" aria-label="Staff workspace">
        {[
          { name: "Dashboard", href: "/admin/", show: true },
          { name: "Exams", href: "/admin/exams/", show: dashboard.exam_permissions.view || dashboard.exam_permissions.add },
          { name: "Question Bank", href: "/admin/questions/", show: dashboard.question_permissions.view || dashboard.question_permissions.add },
          { name: "Candidates", href: "/admin/candidates/", show: dashboard.candidate_count != null },
          { name: "Evaluations", href: "/admin/evaluations/", show: dashboard.evaluation_permissions.view },
          { name: "Invitation Hub", href: "/admin/invitations/", show: Object.values(dashboard.invitation_permissions).some(Boolean) },
          { name: "Analytics", href: "/admin/reporting/", show: dashboard.reporting_permissions.view },
          { name: "Settings", href: "/admin/settings/", show: true },
        ].filter(tab => tab.show).map(tab => <a key={tab.href} href={tab.href}
          aria-current={window.location.pathname.replace(/\/?$/, "/") === tab.href ? "page" : undefined}>{tab.name}</a>)}
      </nav>}

      <section className={isModule ? "staff-content staff-question-content" : "staff-content"}
        aria-labelledby="staff-title" aria-busy={status === "loading"}>
        <h1 id="staff-title">{pageTitle}</h1>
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
          (records === "candidates" ? dashboard.candidate_count : dashboard.category_count) != null
            ? <StaffRecords kind={records} />
            : <p>Your account does not have permission to view {records}.</p>
        )}
        {status === "ready" && isSettings && dashboard && <StaffSettings csrf={dashboard.csrf_token}
          onSaved={() => setAlertRefresh(value => value + 1)} />}
        {status === "ready" && !isModule && dashboard && <StaffHome dashboard={dashboard} />}
      </section>
      <footer className="footer"><span>© {new Date().getFullYear()} Quadrant IT Services</span>
        {dashboard?.is_superuser && <a className="staff-admin-link" href="/django-admin/">Django administration</a>}
      </footer>
    </main>
  );
}
