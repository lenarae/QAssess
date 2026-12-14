import { useEffect, useState, type FormEvent } from "react";
import { message, request, type Category } from "./questions/questionApi";
import "./questions/questionBank.css";

type Candidate = {
  id: number;
  name: string;
  employee_id: string;
  email: string;
  category__code: string;
  created_at: string;
};

type CandidatePage = {
  count: number;
  next: string | null;
  previous: string | null;
  results: Candidate[];
};

export default function StaffRecords({ kind }: { kind: "candidates" | "categories" }) {
  const candidates = kind === "candidates";
  const [draft, setDraft] = useState(() => new URLSearchParams(location.search).get("search") ?? "");
  const [search, setSearch] = useState(draft);
  const [page, setPage] = useState(1);
  const [records, setRecords] = useState<CandidatePage | null>(null);
  const [categories, setCategories] = useState<Category[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal, cache: "no-store" as const };
    setLoading(true);
    setError("");
    const query = new URLSearchParams({ page: String(page), search });
    const pending = candidates
      ? request<CandidatePage>(`/api/staff/candidates/?${query}`, options).then(result => {
        if (!controller.signal.aborted) setRecords(result);
      })
      : request<Category[]>("/api/staff/categories/", options).then(result => {
        if (!controller.signal.aborted) setCategories(result);
      });
    pending.catch(failure => {
      if (!controller.signal.aborted) setError(message(failure));
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [candidates, page, search]);

  function applySearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPage(1);
    setSearch(draft.trim());
  }

  return <div className="question-bank"><section className="staff-card question-panel">
    {candidates && <form className="question-filters" onSubmit={applySearch}>
      <label>Search candidates
        <input type="search" maxLength={254} value={draft} placeholder="Name, employee ID or email"
          onChange={event => setDraft(event.target.value)} />
      </label>
      <div className="question-actions">
        <button className="staff-primary" type="submit">Search</button>
        <button className="secondary-button" type="button" onClick={() => {
          setDraft(""); setSearch(""); setPage(1);
        }}>Clear</button>
      </div>
    </form>}
    {loading && <p role="status">Loading {kind}…</p>}
    {error && <p role="alert" className="form-error">{error}</p>}
    {!loading && !error && (candidates ? records && <>
      {!records.results.length ? <p>No candidates found.</p> : <div className="question-table-wrap">
        <table className="question-table">
          <thead><tr>{["Name", "Employee ID", "Email", "Category", "Registered"].map(text =>
            <th key={text} scope="col">{text}</th>)}</tr></thead>
          <tbody>{records.results.map(record => <tr key={record.id}>
            <td>{record.name}</td><td>{record.employee_id}</td><td>{record.email}</td>
            <td>{record.category__code}</td>
            <td><time dateTime={record.created_at}>{new Date(record.created_at).toLocaleDateString()}</time></td>
          </tr>)}</tbody>
        </table>
      </div>}
      {!!records.count && <nav className="question-pagination" aria-label="Candidate pages">
        <span>Page {page} · {records.count} candidates</span>
        <button className="secondary-button" disabled={!records.previous} onClick={() => setPage(page - 1)}>Previous</button>
        <button className="secondary-button" disabled={!records.next} onClick={() => setPage(page + 1)}>Next</button>
      </nav>}
    </> : categories.length ? <div className="question-table-wrap">
      <table className="question-table">
        <thead><tr><th scope="col">Code</th><th scope="col">Name</th></tr></thead>
        <tbody>{categories.map(category => <tr key={category.code}>
          <td>{category.code}</td><td>{category.label}</td>
        </tr>)}</tbody>
      </table>
    </div> : <p>No categories found.</p>)}
  </section></div>;
}
