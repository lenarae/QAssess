import { useEffect, useState, type FormEvent } from "react";
import { ArrowRight, BarChart3, CalendarDays, ClipboardList, ListChecks, Mail, UsersRound } from "lucide-react";
import type { Dashboard } from "./StaffPortal";
import { EXAM_STATUSES, examUrl, type ExamSummary, type Page } from "./exams/examApi";
import { questionUrl, request, type BankSummary } from "./questions/questionApi";
import StaffDepartments from "./StaffDepartments";

export default function StaffHome({ dashboard }: { dashboard: Dashboard }) {
  const [questions, setQuestions] = useState<BankSummary>();
  const [exams, setExams] = useState<Page<ExamSummary>>();
  const [invitationCount, setInvitationCount] = useState<number>();
  const [pending, setPending] = useState<number>();
  const [submitted, setSubmitted] = useState<number>();
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [examError, setExamError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    if (dashboard.question_permissions.view) {
      request<BankSummary>(questionUrl + "summary/", { signal })
        .then(setQuestions).catch(() => {});
    }
    if (dashboard.invitation_permissions.view) {
      request<{ count: number }>("/api/staff/invitations/", { signal })
        .then(data => setInvitationCount(data.count)).catch(() => {});
    }
    if (dashboard.evaluation_permissions.view) {
      request<{ pending: number }>("/api/staff/evaluations/summary/", { signal })
        .then(data => setPending(data.pending)).catch(() => {});
    }
    if (dashboard.reporting_permissions.view) {
      request<{ submitted: number }>("/api/staff/reporting/overview/", { signal })
        .then(data => setSubmitted(data.submitted)).catch(() => {});
    }
    return () => controller.abort();
  }, [dashboard]);

  useEffect(() => {
    if (!dashboard.exam_permissions.view) return;
    const controller = new AbortController();
    setExamError(false);
    request<Page<ExamSummary>>(examUrl + "?" + new URLSearchParams({ search, default_departments: "1" }), { signal: controller.signal })
      .then(setExams).catch(() => { if (!controller.signal.aborted) setExamError(true); });
    return () => controller.abort();
  }, [dashboard, search]);

  const cards = [
    { title: "Candidates", url: "candidates", icon: UsersRound, count: dashboard.candidate_count,
      caption: "Find registered candidates", available: dashboard.candidate_count != null },
    { title: "Question Bank", url: "questions", icon: ClipboardList, count: questions?.total,
      caption: "Create, import and organize questions", available: dashboard.question_permissions.view || dashboard.question_permissions.add },
    { title: "Exam Management", url: "exams", icon: CalendarDays, count: search ? undefined : exams?.count,
      caption: "Configure and publish exams", available: dashboard.exam_permissions.view || dashboard.exam_permissions.add },
    { title: "Invitation Management", url: "invitations", icon: Mail, count: invitationCount,
      caption: "Issue and manage invitation links", available: Object.values(dashboard.invitation_permissions).some(Boolean) },
    { title: "Evaluation", url: "evaluations", icon: ListChecks, count: pending,
      caption: "Review submissions and grade answers", available: dashboard.evaluation_permissions.view },
    { title: "Analytics and Reports", url: "reporting", icon: BarChart3, count: submitted,
      caption: "View results and download reports", available: dashboard.reporting_permissions.view },
  ].filter(card => card.available);

  function findExams(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSearch(query.trim());
  }

  return <>
    {!cards.length && dashboard.category_count == null && !dashboard.category_permissions.add &&
      <p>Your account has no access to staff records.</p>}
    <div className="staff-cards" aria-label="Staff modules">
      {cards.map(({ title, url, icon: Icon, caption, count }) => <a className="staff-card staff-records" key={url} href={`/admin/${url}/`}>
        <span className="staff-icon"><Icon size={20} aria-hidden="true" /></span>
        <span className="staff-record-copy"><strong>{title}</strong>
          {count != null && <span>{count}</span>}<small>{caption}</small>
        </span>
        <ArrowRight size={16} aria-hidden="true" />
      </a>)}
    </div>
    <div className="staff-overview-grid question-bank">
      {dashboard.exam_permissions.view && <section className="staff-card question-panel">
        <div className="staff-panel-heading"><h2>Recent exams</h2><a href="/admin/exams/">Exam Management <ArrowRight size={14} aria-hidden="true" /></a></div>
        <form className="staff-compact-form" onSubmit={findExams}>
          <input aria-label="Search recent exams" type="search" placeholder="Search exams" value={query}
            maxLength={200} onChange={event => setQuery(event.target.value)} />
          <button type="submit" className="secondary-button">Search</button>
        </form>
        {examError ? <p role="alert">Exams could not be loaded.</p> : !exams ? <p role="status">Loading exams…</p>
          : !exams.results.length ? <p>No exams found.</p> : <div className="question-table-wrap">
            <table className="question-table">
              <thead><tr><th scope="col">Exam</th><th scope="col">Category</th><th scope="col">Status</th></tr></thead>
              <tbody>{exams.results.slice(0, 5).map(exam => <tr key={exam.id}>
                <td>{exam.title}</td><td>{exam.category}</td>
                <td><span className="staff-status" data-tone={exam.status === "published" ? "positive" : "neutral"}>{EXAM_STATUSES[exam.status]}</span></td>
              </tr>)}</tbody>
            </table>
          </div>}
      </section>}
      {(dashboard.category_count != null || dashboard.category_permissions.add || dashboard.category_permissions.change) &&
        <StaffDepartments dashboard={dashboard} counts={questions?.by_category} />}
    </div>
  </>;
}
