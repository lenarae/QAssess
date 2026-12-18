import { useEffect, useState, type FormEvent } from "react";
import { dateLabel, type Page } from "../exams/examApi";
import { message, request, type Category } from "../questions/questionApi";
import "../questions/questionBank.css";
import "../exams/exams.css";
import "./grading.css";
import GradingDetail from "./GradingDetail";
import LiveIntegrity from "./LiveIntegrity";
import { evaluationStatuses, evaluationUrl, type EvaluationDetail, type EvaluationPermissions, type EvaluationRow } from "./evaluationApi";

const emptyFilters = { search: "", status: "", category: "" };
const countLabels = {
  total: "Submitted attempts", pending: "Pending evaluation", auto_graded: "Auto-graded",
  awaiting_manual: "Awaiting manual marking", in_progress: "In progress", completed: "Completed",
};
type Counts = Record<keyof typeof countLabels, number>;
const countTones: Record<keyof typeof countLabels, "positive" | "warning" | "info"> = {
  total: "info", pending: "warning", auto_graded: "positive",
  awaiting_manual: "warning", in_progress: "info", completed: "positive",
};

export default function EvaluationQueue({ csrf, permissions }: { csrf: string; permissions: EvaluationPermissions }) {
  const [counts, setCounts] = useState<Counts | null>(null);
  const [categories, setCategories] = useState<Category[]>([]);
  const [rows, setRows] = useState<Page<EvaluationRow> | null>(null);
  const [detail, setDetail] = useState<EvaluationDetail | null>(null);
  const [filters, setFilters] = useState(() => ({ ...emptyFilters, search: new URLSearchParams(location.search).get("search") ?? "" }));
  const [applied, setApplied] = useState(filters);
  const [page, setPage] = useState(1);
  const [reload, setReload] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [monitorOpen, setMonitorOpen] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    Promise.all([request<Counts>(evaluationUrl + "summary/", options), request<Category[]>("/api/categories/", options)])
      .then(([summary, catalogue]) => { if (!controller.signal.aborted) { setCounts(summary); setCategories(catalogue); } })
      .catch(failure => { if (!controller.signal.aborted) setError(message(failure)); });
    return () => controller.abort();
  }, [reload]);

  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams({ page: String(page) });
    Object.entries(applied).forEach(([key, value]) => { if (value) query.set(key, value); });
    setLoading(true);
    request<Page<EvaluationRow>>(`${evaluationUrl}?${query}`, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setRows(result); })
      .catch(failure => { if (!controller.signal.aborted) { setRows(null); setError(message(failure)); } })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [applied, page, reload]);

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setApplied({ ...filters, search: filters.search.trim() });
    setPage(1);
  }

  async function review(id: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      setDetail(await request<EvaluationDetail>(`${evaluationUrl}${id}/`));
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  return <div className="question-bank">
    {error && <p role="alert" className="form-error">{error}</p>}
    {notice && <p role="status" className="question-notice">{notice}</p>}
    {detail ? <GradingDetail detail={detail} csrf={csrf} permissions={permissions}
      onBack={() => { setDetail(null); setNotice(""); setReload(value => value + 1); }}
      onSaved={(updated, text) => { setDetail(updated); setNotice(text); }} /> : <>
      {counts && <section className="question-summary" aria-label="Evaluation totals">
        <div className="question-grid staff-metrics evaluation-metrics">{(Object.keys(countLabels) as (keyof Counts)[]).map(key =>
          <div key={key} className="staff-card question-summary-card" data-tone={countTones[key]}>
            <strong>{countLabels[key]}</strong><span>{counts[key]}</span>
          </div>,
        )}</div>
      </section>}
      <details className="staff-card question-panel" onToggle={event => setMonitorOpen(event.currentTarget.open)}>
        <summary>Live integrity monitoring</summary>
        {monitorOpen && <LiveIntegrity />}
      </details>
      <section className="staff-card question-panel">
        <h2>Evaluation queue</h2>
        <form onSubmit={filter} className="question-filters evaluation-filter-form">
          <label>Search evaluations<input type="search" maxLength={200} value={filters.search} placeholder="Candidate, employee ID, or exam"
            onChange={event => setFilters({ ...filters, search: event.target.value })} /></label>
          <label>Category<select value={filters.category} onChange={event => setFilters({ ...filters, category: event.target.value })}>
            <option value="">All categories</option>
            {categories.map(category => <option key={category.code} value={category.code}>{category.code}</option>)}
          </select></label>
          <label>Status<select value={filters.status} onChange={event => setFilters({ ...filters, status: event.target.value })}>
            <option value="">All statuses</option>
            {Object.entries(evaluationStatuses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select></label>
          <div className="question-actions">
            <button className="staff-primary">Apply filters</button>
            <button className="secondary-button" type="button" onClick={() => {
              setError(""); setFilters(emptyFilters); setApplied({ ...emptyFilters }); setPage(1);
            }}>Clear</button>
          </div>
        </form>
        {loading && <p role="status">Loading evaluations…</p>}
        {!loading && rows && !rows.count && <p>No submitted attempts match these filters.</p>}
        {!loading && rows && !!rows.count && <>
          <div className="question-table-wrap"><table className="question-table">
            <thead><tr>{["Candidate", "Exam", "Category", "Submitted", "Status", "Progress", "Actions"].map(label =>
              <th key={label} scope="col">{label}</th>,
            )}</tr></thead>
            <tbody>{rows.results.map(row => <tr key={row.id}>
              <td>{row.candidate}<br />{row.employee_id}</td><td>{row.exam}</td><td>{row.category}</td>
              <td><time dateTime={row.submitted_at}>{dateLabel(row.submitted_at)}</time></td>
              <td><span className="staff-status" data-tone={row.status === "completed" ? "positive" : row.status === "awaiting_manual" ? "warning" : "info"}>
                {evaluationStatuses[row.status]}
              </span></td><td>{row.evaluated_questions} / {row.total_questions}</td>
              <td><button className="secondary-button" disabled={busy} onClick={() => void review(row.id)}>Review attempt</button></td>
            </tr>)}</tbody>
          </table></div>
          <nav className="question-pagination" aria-label="Evaluation queue pages">
            <span>Page {page} · {rows.count} attempts</span>
            <button className="secondary-button" disabled={!rows.previous} onClick={() => setPage(page - 1)}>Previous</button>
            <button className="secondary-button" disabled={!rows.next} onClick={() => setPage(page + 1)}>Next</button>
          </nav>
        </>}
        {error && <button className="secondary-button" onClick={() => { setError(""); setReload(value => value + 1); }}>Retry</button>}
      </section>
    </>}
  </div>;
}
