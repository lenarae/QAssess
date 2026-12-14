import { useEffect, useState, type FormEvent } from "react";
import { Bell, Search } from "lucide-react";
import { request } from "./questions/questionApi";
import type { Dashboard } from "./StaffPortal";

type Hit = { title: string; section: string; href: string };
type Alert = { label: string; count: number; href: string };

export function StaffSearch({ dashboard }: { dashboard: Dashboard }) {
  const [term, setTerm] = useState("");
  const [results, setResults] = useState<Hit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !term.trim()) return;
    const query = new URLSearchParams({ search: term.trim() });
    setBusy(true);
    const sources: { enabled: boolean; path: string; section: string; title: "name" | "title" | "text" }[] = [
      { enabled: dashboard.exam_permissions.view, path: "exams", section: "Exams", title: "title" },
      { enabled: dashboard.candidate_count != null, path: "candidates", section: "Candidates", title: "name" },
      { enabled: dashboard.question_permissions.view, path: "questions", section: "Question Bank", title: "text" },
    ];
    const responses = await Promise.allSettled(sources.filter(source => source.enabled).map(async source => {
      const page = await request<{ results: Record<string, string>[] }>(`/api/staff/${source.path}/?${query}`);
      return page.results.slice(0, 4).map(row => ({
        title: row[source.title], section: source.section, href: `/admin/${source.path}/?${query}`,
      }));
    }));
    setResults(responses.flatMap(response => response.status === "fulfilled" ? response.value : []));
    setFailed(responses.some(response => response.status === "rejected"));
    setBusy(false);
  }

  return <div className="staff-search">
    <form onSubmit={search}>
      <input type="search" aria-label="Search exams, candidates and questions" placeholder="Search exams, candidates, questions…"
        value={term} maxLength={200} disabled={busy} onChange={event => { setTerm(event.target.value); setResults(null); }} />
      <button type="submit" className="secondary-button" aria-label="Search" disabled={busy || !term.trim()}><Search size={15} /></button>
    </form>
    {results && <section className="staff-card staff-popup" aria-label="Search results">
      <button type="button" className="secondary-button" onClick={() => setResults(null)}>Close</button>
      {failed && <p role="alert">Some search results could not be loaded.</p>}
      {results.length ? <ul>{results.map((hit, index) => <li key={index}><a href={hit.href}>{hit.title}</a><small>{hit.section}</small></li>)}</ul>
        : <p>No matches found.</p>}
    </section>}
  </div>;
}

export function StaffAlerts({ refresh }: { refresh: number }) {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    request<Alert[]>("/api/staff/alerts/", { signal: controller.signal, cache: "no-store" })
      .then(items => { if (!controller.signal.aborted) { setAlerts(items); setError(false); } })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [refresh, open]);
  const count = alerts.reduce((sum, alert) => sum + alert.count, 0);
  return <div className="staff-alerts">
    <button type="button" className="secondary-button" aria-expanded={open} aria-label={`Notifications (${count})`}
      onClick={() => setOpen(!open)}><Bell size={17} />{count > 0 && <span>{count}</span>}</button>
    {open && <section className="staff-card staff-popup" aria-label="Notifications">
      <h2>Notifications</h2>
      {error ? <p role="alert">Alerts could not be loaded.</p> : count ? <ul>{alerts.filter(alert => alert.count > 0).map(alert =>
        <li key={alert.href}><a href={alert.href}>{alert.label} ({alert.count})</a></li>,
      )}</ul> : <p>No pending alerts.</p>}
      <a href="/admin/settings/">Alert preferences</a>
    </section>}
  </div>;
}
