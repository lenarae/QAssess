import { useEffect, useState } from "react";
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

  useEffect(() => {
    if (!term.trim()) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
    const query = new URLSearchParams({ search: term.trim() });
    setBusy(true);
    const sources: { enabled: boolean; path: string; section: string; title: "name" | "title" | "text" }[] = [
      { enabled: dashboard.exam_permissions.view, path: "exams", section: "Exams", title: "title" },
      { enabled: dashboard.candidate_count != null, path: "candidates", section: "Candidates", title: "name" },
      { enabled: dashboard.question_permissions.view, path: "questions", section: "Question Bank", title: "text" },
    ];
    const responses = await Promise.allSettled(sources.filter(source => source.enabled).map(async source => {
      const page = await request<{ results: Record<string, string>[] }>(`/api/staff/${source.path}/?${query}`, { signal: controller.signal });
      return page.results.slice(0, 4).map(row => ({
        title: row[source.title], section: source.section, href: `/admin/${source.path}/?${query}`,
      }));
    }));
    if (controller.signal.aborted) return;
    setResults(responses.flatMap(response => response.status === "fulfilled" ? response.value : []));
    setFailed(responses.some(response => response.status === "rejected"));
    setBusy(false);
    }, 300);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [term, dashboard]);

  return <div className="staff-search">
    <div className="staff-search-field">
      <Search size={15} aria-hidden="true" />
      <input type="search" aria-label="Search exams, candidates and questions" placeholder="Search exams, candidates, questions…"
        value={term} maxLength={200} onChange={event => { setTerm(event.target.value); setResults(null); setBusy(false); }} />
    </div>
    {busy && <span className="staff-search-loading" role="status">Searching…</span>}
    {results && <section className="staff-card staff-popup" aria-label="Search results">
      <button type="button" className="secondary-button" onClick={() => setResults(null)}>Close</button>
      {failed && <p role="alert">Some search results could not be loaded.</p>}
      {results.length ? [...new Set(results.map(hit => hit.section))].map(section => <div key={section}>
        <h2>{section}</h2><ul>{results.filter(hit => hit.section === section).map((hit, index) => (
          <li key={index}><a href={hit.href} onClick={() => { setTerm(""); setResults(null); }}>{hit.title}</a></li>
        ))}</ul>
      </div>)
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
    const load = () => request<Alert[]>("/api/staff/alerts/", { signal: controller.signal, cache: "no-store" })
      .then(items => { if (!controller.signal.aborted) { setAlerts(items); setError(false); } })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    void load();
    const timer = window.setInterval(load, 30000);
    return () => { window.clearInterval(timer); controller.abort(); };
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
