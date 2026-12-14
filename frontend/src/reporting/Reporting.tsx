import { useEffect, useState, type FormEvent } from "react";
import { dateLabel, type Page } from "../exams/examApi";
import { evaluationStatuses } from "../evaluation/evaluationApi";
import { message, request, type Category } from "../questions/questionApi";
import "../questions/questionBank.css";
import "./reporting.css";

export type ReportingPermissions = { view: boolean; export: boolean };
type Row = Record<string, string | number | boolean | null>;
type Tab = "overview" | "exams" | "candidates" | "questions" | "results";
type Detail = { kind: "exam" | "candidate" | "result"; id: string | number };
type Overview = Record<(typeof stats)[number][0], Row[string]> & {
  categories: Row[]; trend: { day: string; average: string; finalized: number }[];
};
type DetailPage = Page<Row> & { exam?: Row; candidate?: Row };
type FinalResult = { attempt: Row; result: Row; questions: Row[]; previous_results: Row[] };
type Audit = { id: number; actor: string | null; action: string; revision: number; question_id: number | null;
  created_at: string; before: { marks?: string }; after: { marks?: string; reason?: string } };
type Job = { id: string; kind: string; format: string; status: string; error: string; created_at: string };
const root = "/api/staff/reporting/";
const tabs: Record<Tab, string> = { overview: "Analytics", exams: "Exams", candidates: "Candidates", questions: "Questions", results: "Results" };
const defaults = { start: "", end: "", category: "", exam: "", candidate: "", employee_id: "", status: "", outcome: "", mode: "", search: "" };
const stats = [
  ["registered", "Registered candidates"], ["candidates", "Candidates assessed"], ["published", "Published exams"],
  ["started", "Started attempts"], ["submitted", "Submitted attempts"], ["expired", "Expired attempts"], ["finalized", "Finalized results"],
  ["pending", "Awaiting evaluation"], ["average", "Average finalized score"], ["pass_rate", "Overall pass rate"],
  ["completion_rate", "Completion rate"],
] as const;
const examColumns = ["title", "category", "version", "invitations", "candidates", "started", "submitted", "expired", "finalized",
  "average", "highest", "lowest", "pass_rate", "completion_rate"];
const historyColumns = ["candidate", "employee_id", "exam", "version", "category", "started_at", "submitted_at",
  "submission_reason", "status", "obtained_marks", "maximum_marks", "percentage", "passed"];
const reportKinds: Record<string, string> = { candidate: "Candidate performance", exam: "Exam performance", category: "Category summary",
  question: "Question breakdown", evaluation: "Evaluation status", result: "Individual result" };

function label(key: string) {
  const names: Record<string, string> = { title: "Exam", started: "Started", candidate: "Candidate",
    average: "Average score", highest: "Highest score", lowest: "Lowest score", registered: "Registered candidates",
    evaluated: "Evaluated", pending: "Awaiting evaluation", correct_rate: "Fully correct", passed: "Outcome" };
  return names[key] ?? key.replace(/_/g, " ").replace(/^./, char => char.toUpperCase());
}

function display(key: string, value: Row[string] | undefined) {
  if (value == null || value === "") return "—";
  if (key.endsWith("_at")) return dateLabel(String(value));
  if (key === "passed") return value ? "Pass" : "Fail";
  if (key === "status") return evaluationStatuses[String(value) as keyof typeof evaluationStatuses] ?? String(value);
  if (["average", "highest", "lowest", "percentage", "passing_threshold"].includes(key) || key.endsWith("_rate")) return `${value}%`;
  return String(value).replace(key === "type" || key === "mode" || key === "submission_reason" ? /_/g : /$^/, " ");
}

function Table({ rows, columns, action }: { rows: Row[]; columns: string[]; action?: (row: Row) => React.ReactNode }) {
  if (!rows.length) return <p>No records match these filters.</p>;
  return <div className="question-table-wrap"><table className="question-table report-table">
    <thead><tr>{columns.map(key => <th scope="col" key={key}>{label(key)}</th>)}{action && <th scope="col">Actions</th>}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={String(row.version_id ?? "") + "/" + String(row.question_id ?? row.id ?? index)}>
      {columns.map(key => <td key={key}>{display(key, row[key])}</td>)}{action && <td>{action(row)}</td>}</tr>)}</tbody>
  </table></div>;
}

function OverviewPanels({ data }: { data: Overview }) {
  const trend = data.trend;
  const headlineMetrics = new Set(["registered", "candidates", "published", "average", "pass_rate"]);
  const points = trend.map((row, index) =>
    `${trend.length === 1 ? 300 : 36 + index * 528 / (trend.length - 1)},${164 - Number(row.average) * 1.4}`);
  return <>
    <section className="question-summary" aria-label="Analytics totals"><div className="question-grid staff-metrics">
      {stats.filter(([key]) => headlineMetrics.has(key)).map(([key, title]) => <div className="staff-card question-summary-card" key={key}>
        <strong>{title}</strong><span>{display(key, data[key])}</span>
      </div>)}
    </div></section>
    <div className="staff-overview-grid">
    <section className="staff-card question-panel"><h2>Category performance comparison</h2>
      {data.categories.map(row => <div className="report-bar" key={String(row.category)}>
        <span>{row.category}</span><meter min={0} max={100} value={Number(row.pass_rate ?? 0)}
          aria-label={`${row.category} pass rate`} /><strong>{display("pass_rate", row.pass_rate)}</strong>
      </div>)}
      <Table rows={data.categories} columns={["category", "registered", "candidates", "started", "finalized", "average", "pass_rate", "fail_rate", "pending"]} />
    </section>
    <section className="staff-card question-panel"><h2>Assessment insights</h2>
      <dl className="staff-mini-stats">{stats.filter(([key]) => !headlineMetrics.has(key)).map(([key, title]) => (
        <div key={key}><dt>{title}</dt><dd>{display(key, data[key])}</dd></div>
      ))}</dl>
      <h2>Finalized score trend</h2>
      {!trend.length ? <p>No finalized scores for this period.</p> : <>
        <svg viewBox="0 0 600 185" className="report-trend" role="img" aria-label="Average finalized percentage by attempt start date">
          {[0, 50, 100].map(value => <g key={value}>
            <line x1="36" x2="564" y1={164 - value * 1.4} y2={164 - value * 1.4} />
            <text x="4" y={169 - value * 1.4}>{value}%</text>
          </g>)}
          <polyline points={points.join(" ")} />
          {trend.length <= 60 && points.map((point, index) => {
            const [x, y] = point.split(",");
            return <circle key={trend[index].day} cx={x} cy={y} r="3"><title>{trend[index].day}: {trend[index].average}%</title></circle>;
          })}
        </svg>
        <p>{trend[0].day} to {trend[trend.length - 1].day}</p>
        <details><summary>View trend data</summary><Table rows={trend} columns={["day", "average", "finalized"]} /></details>
      </>}
    </section>
    </div>
  </>;
}

export default function Reporting({ csrf, permissions }: { csrf: string; permissions: ReportingPermissions }) {
  const [tab, setTab] = useState<Tab>("overview");
  const [detail, setDetail] = useState<Detail | null>(null);
  const [returnDetail, setReturnDetail] = useState<Detail | null>(null);
  const [draft, setDraft] = useState(defaults);
  const [applied, setApplied] = useState(defaults);
  const [page, setPage] = useState(1);
  const [reload, setReload] = useState(0);
  const [categories, setCategories] = useState<Category[]>([]);
  const [data, setData] = useState<Overview | DetailPage | FinalResult | null>(null);
  const [audit, setAudit] = useState<Page<Audit> | null>(null);
  const [auditPage, setAuditPage] = useState(1);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [kind, setKind] = useState("category");
  const [format, setFormat] = useState("csv");
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState("");
  const [exportError, setExportError] = useState("");
  const [auditError, setAuditError] = useState("");
  const [exportBusy, setExportBusy] = useState(false);
  const query = new URLSearchParams(Object.entries(applied).filter(([, value]) => value !== ""));
  const queryKey = query.toString();
  const endpoint = detail
    ? `${detail.kind === "result" ? "results" : detail.kind === "exam" ? "exams" : "candidates"}/${detail.id}/`
    : `${tab}/`;

  useEffect(() => {
    const controller = new AbortController();
    request<Category[]>("/api/categories/", { signal: controller.signal })
      .then(rows => { if (!controller.signal.aborted) setCategories(rows); }).catch(() => {});
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setWaiting(true); setData(null); setError("");
    const params = new URLSearchParams(queryKey);
    params.set("page", String(page));
    request<Overview | DetailPage | FinalResult>(`${root}${endpoint}?${params}`, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setData(result); })
      .catch(failure => { if (!controller.signal.aborted) setError(message(failure)); })
      .finally(() => { if (!controller.signal.aborted) setWaiting(false); });
    return () => controller.abort();
  }, [endpoint, queryKey, page, reload]);

  useEffect(() => {
    if (detail?.kind !== "result") return;
    const controller = new AbortController();
    setAudit(null); setAuditError("");
    const params = new URLSearchParams(queryKey);
    params.set("page", String(auditPage));
    request<Page<Audit>>(`${root}results/${detail.id}/audit/?${params}`, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setAudit(result); })
      .catch(failure => { if (!controller.signal.aborted) setAuditError(message(failure)); });
    return () => controller.abort();
  }, [detail, auditPage, queryKey]);

  useEffect(() => {
    if (!permissions.export) return;
    const controller = new AbortController();
    async function refresh() {
      try {
        const result = await request<Page<Job>>(`${root}exports/`, { signal: controller.signal });
        if (!controller.signal.aborted) setJobs(result.results);
      } catch (failure) {
        if (!controller.signal.aborted) setExportError(message(failure));
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 4000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [permissions.export]);

  function open(next: Detail) {
    if (next.kind === "result" && detail && detail.kind !== "result") setReturnDetail(detail);
    setDetail(next); setPage(1); setAuditPage(1);
    setKind(next.kind);
    setFormat(next.kind === "result" ? "pdf" : "csv");
  }

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setApplied(draft); setPage(1); setAuditPage(1);
  }

  async function exportReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (exportBusy) return;
    const filters: Record<string, string> = Object.fromEntries(query);
    if (detail?.kind === "candidate") filters.candidate = String(detail.id);
    if (detail?.kind === "exam") filters.version = String(detail.id);
    if (detail?.kind === "result") filters.attempt = String(detail.id);
    setExportBusy(true); setExportError("");
    try {
      const job = await request<Job>(`${root}exports/`, { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify({ kind, file_format: format, filters }) });
      setJobs(previous => [job, ...previous]);
    } catch (failure) { setExportError(message(failure)); }
    finally { setExportBusy(false); }
  }

  const resultButton = (row: Row) => row.revision == null ? null :
    <button className="secondary-button" onClick={() => open({ kind: "result", id: String(row.id) })}>View result</button>;
  const formats = kind === "result" ? ["pdf"] : ["csv", "xlsx", ...(["exam", "category"].includes(kind) ? ["pdf"] : [])];
  const candidate = data && "candidate" in data ? data.candidate : null;
  const version = data && "exam" in data ? data.exam : null;
  return <div className="question-bank">
    <nav className="question-actions staff-tabs" aria-label="Reporting sections">{Object.entries(tabs).map(([key, title]) =>
      <button key={key} className="secondary-button" aria-current={tab === key ? "page" : undefined} onClick={() => {
        setTab(key as Tab); setDetail(null); setReturnDetail(null); setPage(1); setFormat("csv");
        setKind(({ overview: "category", exams: "exam", candidates: "candidate", questions: "question", results: "candidate" })[key as Tab]);
      }}>{title}</button>)}</nav>
    <section className="staff-card question-panel"><h2>Report filters</h2>
      <p>Date filters use attempt start dates in India Standard Time.</p>
      <form onSubmit={filter}>
        <div className="question-grid">
          <label>From<input type="date" value={draft.start} onChange={event => setDraft({ ...draft, start: event.target.value })} /></label>
          <label>Through<input type="date" min={draft.start || undefined} value={draft.end} onChange={event => setDraft({ ...draft, end: event.target.value })} /></label>
          <label>Category<select value={draft.category} onChange={event => setDraft({ ...draft, category: event.target.value })}>
            <option value="">All categories</option>{categories.map(item => <option key={item.code}>{item.code}</option>)}
          </select></label>
          {([["exam", "Exam ID"], ["candidate", "Candidate ID"], ["employee_id", "Employee ID"], ["search", "Search"]] as const).map(([key, title]) =>
            <label key={key}>{title}<input value={draft[key]} type={key === "exam" || key === "candidate" ? "number" : "text"}
              min={1} onChange={event => setDraft({ ...draft, [key]: event.target.value })} /></label>)}
          <label>Evaluation status<select value={draft.status} onChange={event => setDraft({ ...draft, status: event.target.value })}>
            <option value="">All statuses</option>{Object.entries(evaluationStatuses).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
          </select></label>
          <label>Outcome<select value={draft.outcome} onChange={event => setDraft({ ...draft, outcome: event.target.value })}>
            <option value="">All outcomes</option><option value="pass">Pass</option><option value="fail">Fail</option>
          </select></label>
          <label>Access mode<select value={draft.mode} onChange={event => setDraft({ ...draft, mode: event.target.value })}>
            <option value="">All modes</option><option value="open_portal">Open Portal</option><option value="invitation_only">Invitation Only</option>
          </select></label>
        </div>
        <div className="question-actions"><button className="staff-primary">Apply filters</button>
          <button type="button" className="secondary-button" onClick={() => { setDraft(defaults); setApplied(defaults); setPage(1); }}>Clear filters</button></div>
      </form>
    </section>
    {error && <div><p role="alert" className="form-error">{error}</p><button className="secondary-button" onClick={() => setReload(value => value + 1)}>Retry report</button></div>}
    {detail && <div><button className="secondary-button" onClick={() => {
      setDetail(detail.kind === "result" ? returnDetail : null); setReturnDetail(null); setPage(1);
      setKind(detail.kind === "result" && returnDetail ? returnDetail.kind : "candidate"); setFormat("csv");
    }}>Back to report</button></div>}
    {waiting && <p role="status">Loading report…</p>}
    {data && "categories" in data && <OverviewPanels data={data} />}
    {data && "results" in data && <section className="staff-card question-panel">
      <h2>{candidate ? String(candidate.candidate) : version ? `${version.title} · Version ${version.version}` : tabs[tab]}</h2>
      {candidate && <p>{candidate.employee_id} · {candidate.email} · {candidate.category}</p>}
      {version && <Table rows={[version]} columns={examColumns} />}
      {detail ? <Table rows={data.results} columns={historyColumns} action={resultButton} />
        : tab === "exams" ? <Table rows={data.results} columns={["id", ...examColumns]} action={row =>
          <button className="secondary-button" onClick={() => open({ kind: "exam", id: Number(row.version_id) })}>View exam report</button>} />
        : tab === "candidates" ? <Table rows={data.results} columns={["id", "candidate", "employee_id", "email", "category"]} action={row =>
          <button className="secondary-button" onClick={() => open({ kind: "candidate", id: Number(row.id) })}>View assessment history</button>} />
        : tab === "questions" ? <Table rows={data.results} columns={["exam", "version", "question_id", "text", "type", "category", "difficulty",
          "method", "responses", "correct_rate", "average_awarded", "maximum_marks"]} />
        : <Table rows={data.results} columns={historyColumns} action={resultButton} />}
      <Pagination page={page} next={data.next} previous={data.previous} onPage={setPage} />
    </section>}
    {data && "attempt" in data && <section className="staff-card question-panel">
      <h2>{data.attempt.exam} · Final result</h2>
      <p>{data.attempt.candidate} · {data.attempt.employee_id} · {data.attempt.email} · Version {data.attempt.version}</p>
      <Table rows={[data.result]} columns={["revision", "automatic_marks", "manual_marks", "obtained_marks", "maximum_marks",
        "percentage", "passing_threshold", "passed", "finalized_at"]} />
      <h3>Question marks</h3>
      <Table rows={data.questions} columns={["question_id", "text", "method", "marks", "maximum_marks", "evaluator", "comments"]} />
      {!!data.previous_results.length && <><h3>Previous finalized revisions</h3>
        <Table rows={data.previous_results} columns={["revision", "obtained_marks", "percentage", "passed", "finalized_at"]} /></>}
      <h3>Evaluation history</h3>
      {auditError && <p role="alert" className="form-error">{auditError}</p>}
      {audit && <><Table rows={audit.results.map(item => ({ id: item.id, actor: item.actor ?? "System", action: item.action,
        question_id: item.question_id, revision: item.revision, created_at: item.created_at,
        previous_marks: item.before.marks ?? null, awarded_marks: item.after.marks ?? null, reason: item.after.reason ?? null }))}
        columns={["action", "actor", "question_id", "revision", "created_at", "previous_marks", "awarded_marks", "reason"]} />
        <Pagination page={auditPage} next={audit.next} previous={audit.previous} onPage={setAuditPage} /></>}
    </section>}
    {permissions.export && <section className="staff-card question-panel"><h2>Export reports</h2>
      <p>Exports use the applied filters and are kept for 24 hours.</p>
      <form onSubmit={exportReport}><div className="question-grid">
        <label>Report<select value={kind} onChange={event => { setKind(event.target.value); setFormat(event.target.value === "result" ? "pdf" : "csv"); }}>
          {Object.entries(reportKinds).filter(([key]) => key !== "result" || detail?.kind === "result").map(([key, title]) => <option key={key} value={key}>{title}</option>)}
        </select></label>
        <label>Format<select value={format} onChange={event => setFormat(event.target.value)}>
          {formats.map(item => <option key={item} value={item}>{item.toUpperCase()}</option>)}
        </select></label>
      </div><div><button className="staff-primary" disabled={exportBusy}>Generate report</button></div></form>
      {exportError && <p role="alert" className="form-error">{exportError}</p>}
      {jobs.length > 0 && <ul className="report-jobs">{jobs.map(job => <li key={job.id}>
        <span>{reportKinds[job.kind]} · {job.format.toUpperCase()} · {job.status} · {dateLabel(job.created_at)}</span>
        {job.status === "ready" && <a className="staff-admin-link" href={`${root}exports/${job.id}/download/`}>Download {job.format.toUpperCase()}</a>}
        {job.error && <span>{job.error}</span>}
      </li>)}</ul>}
    </section>}
  </div>;
}

function Pagination({ page, next, previous, onPage }: { page: number; next: string | null; previous: string | null; onPage: (page: number) => void }) {
  if (!next && !previous) return null;
  return <nav className="question-pagination" aria-label="Report pages"><span>Page {page}</span>
    <button className="secondary-button" disabled={!previous} onClick={() => onPage(page - 1)}>Previous</button>
    <button className="secondary-button" disabled={!next} onClick={() => onPage(page + 1)}>Next</button></nav>;
}
