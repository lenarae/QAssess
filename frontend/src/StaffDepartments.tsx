import { useEffect, useRef, useState, type FormEvent } from "react";
import { message, request } from "./questions/questionApi";
import type { Dashboard } from "./StaffPortal";

type Department = { id: number; code: string; label: string; default_passing_score: string; is_archived: boolean };

function displayLabel({ code, label }: Department) {
  const prefix = label.slice(0, code.length);
  if (prefix.toLowerCase() !== code.toLowerCase()) return label;
  return label.slice(code.length).replace(/^\s*[-–—]\s*/, "") || label;
}

export default function StaffDepartments({ dashboard, counts }: { dashboard: Dashboard; counts?: Record<string, number> }) {
  const [rows, setRows] = useState<Department[]>([]);
  const [editing, setEditing] = useState<Department | null>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const dialog = useRef<HTMLDialogElement>(null);
  const permissions = dashboard.category_permissions;

  useEffect(() => {
    const controller = new AbortController();
    if (dashboard.category_count != null) {
      request<Department[]>("/api/staff/categories/", { signal: controller.signal })
        .then(setRows).catch(failure => { if (!controller.signal.aborted) setError(message(failure)); })
        .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    } else setLoading(false);
    return () => controller.abort();
  }, [dashboard.category_count]);

  useEffect(() => {
    if (editing !== undefined && !dialog.current?.open) dialog.current?.showModal();
  }, [editing]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const data = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError("");
    try {
      const path = editing ? `/api/staff/categories/${editing.id}/` : "/api/staff/categories/create/";
      const saved = await request<Department>(path, {
        method: editing ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": dashboard.csrf_token },
        body: JSON.stringify(data),
      });
      setRows(current => editing ? current.map(row => row.id === saved.id ? saved : row) : [...current, saved]);
      dialog.current?.close();
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }

  return <section className="staff-card question-panel" id="categories">
    <div className="staff-panel-heading"><h2>Categories and Departments</h2>
      {permissions.add && <button type="button" className="secondary-button" onClick={() => { setError(""); setEditing(null); }}>+ Add Category</button>}
    </div>
    {error && editing === undefined && <p className="form-error" role="alert">{error}</p>}
    {loading && <p role="status">Loading categories…</p>}
    <ul className="staff-departments">{rows.map(row => <li key={row.id}>
      <span className="staff-status staff-department-code">{row.code}</span>
      <span className="staff-department-name">
        <span className="staff-department-code-text">{row.code} - </span>{displayLabel(row)}
        {row.is_archived && <span className="staff-status">Archived</span>}
      </span>
      <div className="staff-department-actions">
        {counts && <small>{counts[row.code] ?? 0} questions</small>}
        {permissions.change && <button type="button" className="secondary-button"
          aria-label={`Edit ${row.code}`} onClick={() => { setError(""); setEditing(row); }}>Edit</button>}
      </div>
    </li>)}</ul>
    {editing !== undefined && <dialog ref={dialog} className="staff-card staff-modal" onClose={() => setEditing(undefined)}>
      <h2>{editing ? "Edit category" : "Add category"}</h2>
      <form onSubmit={save}>
        <label>Department code<input name="code" defaultValue={editing?.code} disabled={!!editing}
          required maxLength={16} pattern="[A-Z0-9][A-Z0-9_\-]*" /></label>
        <label>Full label<input name="label" defaultValue={editing?.label} required maxLength={100} /></label>
        <label>Default passing score (%)<input name="default_passing_score" type="number" min="0" max="100" step="0.01"
          defaultValue={editing?.default_passing_score ?? "70.00"} required /></label>
        <label>Status<select name="is_archived" defaultValue={String(editing?.is_archived ?? false)}>
          <option value="false">Active</option><option value="true">Archived</option>
        </select></label>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="question-actions"><button className="staff-primary" disabled={busy}>Save category</button>
          <button className="secondary-button" type="button" disabled={busy} onClick={() => dialog.current?.close()}>Cancel</button></div>
      </form>
    </dialog>}
  </section>;
}
