import { useEffect, useState } from "react";
import { ArrowRight, ClipboardList, Layers3, LogOut, ShieldCheck, UsersRound } from "lucide-react";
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

type Dashboard = {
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
const records = /^\/admin\/(candidates|categories)\/?$/.exec(window.location.pathname)?.[1] as "candidates" | "categories" | undefined;
const isModule = isQuestionBank || isExamManagement || isInvitationManagement || isEvaluation || isReporting || !!records;
const signInUrl = "/django-admin/login/?next=" + encodeURIComponent(isModule ? window.location.pathname + window.location.search : "/admin/");

export default function StaffPortal() {
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [status, setStatus] = useState<"loading" | "signed-out" | "ready" | "error">("loading");
  const [signingOut, setSigningOut] = useState(false);
  const [error, setError] = useState("");
  const [requestNumber, setRequestNumber] = useState(0);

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

  const items = [
    { title: "Candidates", count: dashboard?.candidate_count, icon: UsersRound, href: "/admin/candidates/" },
    { title: "Categories", count: dashboard?.category_count, icon: Layers3, href: "/admin/categories/" },
  ].filter(item => item.count != null);

  return (
    <main className="page-shell">
      <header className="topbar staff-topbar">
        <a className="brand" href="/admin/" aria-label="QAssess staff home">
          <img className="brand-mark" src={logo} alt="" />
          <span className="brand-copy">
            <strong>QAssess</strong>
            <small>Quadrant Assessment System</small>
          </span>
        </a>
        <nav className="header-links" aria-label="Portals">
          <a href="/">Candidate portal</a>
          {dashboard && (
            <button className="secondary-button staff-action" onClick={signOut} disabled={signingOut}>
              <LogOut size={16} aria-hidden="true" /> {signingOut ? "Signing out…" : "Sign out"}
            </button>
          )}
        </nav>
      </header>

      <section className={isModule ? "staff-content staff-question-content" : "staff-content"}
        aria-labelledby="staff-title" aria-busy={status === "loading"}>
        {status === "ready" && isModule && <a className="staff-admin-link" href="/admin/">Staff portal</a>}
        <h1 id="staff-title">{records === "candidates" ? "Candidates" : records === "categories" ? "Categories" : isReporting ? "Analytics and Results" : isEvaluation ? "Evaluation" : isInvitationManagement ? "Invitation Management" : isExamManagement ? "Exam Management" : isQuestionBank ? "Question Bank" : "Staff portal"}</h1>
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
            ? <InvitationManagement csrf={dashboard.csrf_token} permissions={dashboard.invitation_permissions} />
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
        {status === "ready" && !isModule && dashboard && (
          <>
            {!items.length && !dashboard.question_permissions.view && !dashboard.question_permissions.add &&
              !dashboard.exam_permissions?.view && !dashboard.exam_permissions?.add &&
              !Object.values(dashboard.invitation_permissions ?? {}).some(Boolean) && !dashboard.evaluation_permissions?.view &&
              !dashboard.reporting_permissions?.view && (
              <p>Your account has no access to staff records.</p>
            )}
            <div className="staff-cards">
              {items.map(({ title, count, icon: Icon, href }) => (
                <a className="staff-card staff-records" key={title} href={href}>
                  <span className="staff-icon"><Icon size={24} aria-hidden="true" /></span>
                  <span className="staff-record-copy"><strong>{title}</strong><span>{count}</span></span>
                  <ArrowRight size={20} aria-hidden="true" />
                </a>
              ))}
              {(dashboard?.question_permissions.view || dashboard?.question_permissions.add) && (
                <a className="staff-card staff-records" href="/admin/questions/">
                  <span className="staff-icon"><Layers3 size={24} aria-hidden="true" /></span>
                  <span className="staff-record-copy"><strong>Question Bank</strong></span>
                  <ArrowRight size={20} aria-hidden="true" />
                </a>
              )}
              {(dashboard.exam_permissions?.view || dashboard.exam_permissions?.add) && (
                <a className="staff-card staff-records" href="/admin/exams/">
                  <span className="staff-icon"><ClipboardList size={24} aria-hidden="true" /></span>
                  <span className="staff-record-copy"><strong>Exam Management</strong></span>
                  <ArrowRight size={20} aria-hidden="true" />
                </a>
              )}
              {Object.values(dashboard.invitation_permissions ?? {}).some(Boolean) && (
                <a className="staff-card staff-records" href="/admin/invitations/">
                  <span className="staff-icon"><ClipboardList size={24} aria-hidden="true" /></span>
                  <span className="staff-record-copy"><strong>Invitation Management</strong></span>
                  <ArrowRight size={20} aria-hidden="true" />
                </a>
              )}
              {dashboard.evaluation_permissions?.view && (
                <a className="staff-card staff-records" href="/admin/evaluations/">
                  <span className="staff-icon"><ClipboardList size={24} aria-hidden="true" /></span>
                  <span className="staff-record-copy"><strong>Evaluation</strong></span>
                  <ArrowRight size={20} aria-hidden="true" />
                </a>
              )}
              {dashboard.reporting_permissions?.view && (
                <a className="staff-card staff-records" href="/admin/reporting/">
                  <span className="staff-icon"><ClipboardList size={24} aria-hidden="true" /></span>
                  <span className="staff-record-copy"><strong>Analytics and Results</strong></span>
                  <ArrowRight size={20} aria-hidden="true" />
                </a>
              )}
            </div>
          </>
        )}
      </section>
      <footer className="footer"><span>© {new Date().getFullYear()} Quadrant IT Services</span></footer>
    </main>
  );
}
