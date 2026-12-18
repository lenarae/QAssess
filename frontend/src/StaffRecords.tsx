import { useEffect, useRef, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { Archive, Download, MoreHorizontal, Trash2, Upload, UserPlus } from "lucide-react";
import { message, request, type Category } from "./questions/questionApi";
import "./questions/questionBank.css";

type CandidateStatus = "testing" | "completed" | "evaluating" | "invited" | "registered";

type Candidate = {
  id: number;
  name: string;
  employee_id: string;
  email: string;
  category__code: string;
  is_archived: boolean;
  created_at: string;
  status: CandidateStatus;
  exam_title: string | null;
  exam_progress: string | null;
};

type CandidatePage = {
  count: number;
  next: string | null;
  previous: string | null;
  results: Candidate[];
  summary?: { total: number; invited: number; testing: number; evaluating: number };
};

const STATUS_META: Record<CandidateStatus, { label: string; tone: string }> = {
  testing: { label: "Testing", tone: "info" },
  completed: { label: "Completed", tone: "positive" },
  evaluating: { label: "Evaluating", tone: "warning" },
  invited: { label: "Invited", tone: "neutral" },
  registered: { label: "Registered", tone: "neutral" },
};

export default function StaffRecords({ canView, canRegister, csrf }: {
  kind?: "candidates" | "categories"; canView: boolean; canRegister: boolean; csrf: string;
}) {
  const [draft, setDraft] = useState(() => new URLSearchParams(location.search).get("search") ?? "");
  const [search, setSearch] = useState(draft);
  const [categoryFilter, setCategoryFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const [page, setPage] = useState(1);

  const [records, setRecords] = useState<CandidatePage | null>(null);
  const [categories, setCategories] = useState<Category[]>([]);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [openMenuId, setOpenMenuId] = useState<number | null>(null);
  const [menuPosition, setMenuPosition] = useState<{ top: number; right: number } | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);

  const [modalMode, setModalMode] = useState<"register" | "edit" | "import" | null>(() =>
    canRegister && new URLSearchParams(location.search).has("register") ? "register" : null
  );
  const [editingCandidate, setEditingCandidate] = useState<Candidate | null>(null);
  const [modalError, setModalError] = useState("");
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setPage(1);
      setSearch(draft.trim());
    }, 300);
    return () => window.clearTimeout(timer);
  }, [draft]);

  useEffect(() => {
    const controller = new AbortController();
    request<Category[]>("/api/categories/", { signal: controller.signal })
      .then(setCategories)
      .catch(() => {});
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!canView) { setLoading(false); return; }
    const controller = new AbortController();
    setLoading(true);
    setError("");
    const params = new URLSearchParams({
      page: String(page),
      search,
      category: categoryFilter,
      status: statusFilter,
      archived: showArchived ? "1" : "0",
    });
    request<CandidatePage>(`/api/staff/candidates/?${params}`, { signal: controller.signal, cache: "no-store" })
      .then(data => {
        if (!controller.signal.aborted) {
          setRecords(data);
          setSelectedIds([]);
          setOpenMenuId(null);
        }
      })
      .catch(failure => { if (!controller.signal.aborted) setError(message(failure)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [canView, page, search, categoryFilter, statusFilter, showArchived, refresh]);

  useEffect(() => {
    if (modalMode && !dialogRef.current?.open) dialogRef.current?.showModal();
  }, [modalMode]);

  useEffect(() => {
    if (openMenuId === null) return;
    const closeMenu = () => setOpenMenuId(null);
    window.addEventListener("scroll", closeMenu, true);
    window.addEventListener("resize", closeMenu);
    return () => {
      window.removeEventListener("scroll", closeMenu, true);
      window.removeEventListener("resize", closeMenu);
    };
  }, [openMenuId]);

  function closeModal() {
    dialogRef.current?.close();
    setModalMode(null);
    setEditingCandidate(null);
    setModalError("");
  }

  async function saveCandidate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setModalError("");
    const payload = Object.fromEntries(new FormData(event.currentTarget));
    try {
      const isEdit = modalMode === "edit" && editingCandidate;
      await request(isEdit ? `/api/staff/candidates/${editingCandidate.id}/` : "/api/staff/candidates/", {
        method: isEdit ? "PATCH" : "POST",
        headers: { "X-CSRFToken": csrf, "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setNotice(isEdit ? "Candidate updated." : "Candidate registered.");
      closeModal();
      setRefresh(v => v + 1);
    } catch (failure) {
      setModalError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  async function importCsv(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setModalError("");
    try {
      const result = await request<{ detail: string }>("/api/staff/candidates/import/", {
        method: "POST",
        headers: { "X-CSRFToken": csrf },
        body: new FormData(event.currentTarget),
      });
      setNotice(result.detail);
      closeModal();
      setPage(1);
      setRefresh(v => v + 1);
    } catch (failure) {
      setModalError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  async function toggleArchive(candidate: Candidate) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await request(`/api/staff/candidates/${candidate.id}/`, {
        method: "PATCH",
        headers: { "X-CSRFToken": csrf, "Content-Type": "application/json" },
        body: JSON.stringify({ is_archived: !candidate.is_archived }),
      });
      setNotice(candidate.is_archived ? `${candidate.name} restored.` : `${candidate.name} archived.`);
      setRefresh(v => v + 1);
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  async function deleteSingle(candidate: Candidate) {
    if (busy || !window.confirm(`Permanently delete ${candidate.name} (${candidate.employee_id})? This cannot be undone.`)) return;
    setBusy(true);
    setError("");
    try {
      await request(`/api/staff/candidates/${candidate.id}/`, {
        method: "DELETE",
        headers: { "X-CSRFToken": csrf },
      });
      setNotice(`${candidate.name} deleted.`);
      if (modalMode === "edit") closeModal();
      setRefresh(v => v + 1);
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  async function runBulkAction(action: "archive" | "unarchive" | "delete") {
    if (busy || !selectedIds.length) return;
    if (action === "delete" && !window.confirm(`Permanently delete ${selectedIds.length} selected candidate(s)? This cannot be undone.`)) return;
    setBusy(true);
    setError("");
    try {
      const res = await request<{ detail: string }>("/api/staff/candidates/bulk/", {
        method: "POST",
        headers: { "X-CSRFToken": csrf, "Content-Type": "application/json" },
        body: JSON.stringify({ action, ids: selectedIds }),
      });
      setNotice(res.detail);
      setSelectedIds([]);
      setRefresh(v => v + 1);
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  function downloadTemplate() {
    const csv = "name,employee_id,email,category\nRohan Sharma,U582,rohan.s@quadrantitservices.com,EDI\n";
    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "candidates_template.csv";
    a.click();
    URL.revokeObjectURL(url);
  }

  const rows = records?.results ?? [];
  const allSelected = rows.length > 0 && rows.every(r => selectedIds.includes(r.id));
  const summary = records?.summary;
  const openCandidate = rows.find(row => row.id === openMenuId);
  const portalTarget = document.querySelector(".staff-shell");

  return <div className="question-bank" onClick={() => openMenuId && setOpenMenuId(null)}>
    <div className="cand-header-bar">
      <h1 id="staff-title">Candidates</h1>
      <div className="question-actions">
        {canRegister && <button className="staff-primary" type="button" onClick={() => { setModalError(""); setModalMode("register"); }}>
          <UserPlus size={16} /> Register Candidate
        </button>}
        {canRegister && <button className="secondary-button" type="button" onClick={() => { setModalError(""); setModalMode("import"); }}>
          <Upload size={16} /> Bulk Import (CSV)
        </button>}
        {canView && <a className="secondary-button" href="/api/staff/candidates/export/">
          <Download size={16} /> Export Candidates
        </a>}
      </div>
    </div>

    {summary && <div className="cand-metrics">
      <div className="staff-card cand-metric-card">
        <strong>Total Candidates</strong><span>{summary.total}</span><small>Active in directory</small>
      </div>
      <div className="staff-card cand-metric-card">
        <strong>Awaiting Assessment</strong><span>{summary.invited}</span><small>Invited, pending start</small>
      </div>
      <div className="staff-card cand-metric-card">
        <strong>Active Testing</strong><span>{summary.testing}</span><small>Currently in progress</small>
      </div>
      <div className="staff-card cand-metric-card" data-tone="warning">
        <strong>Evaluations Pending</strong><span>{summary.evaluating}</span><small>Requires manual marking</small>
      </div>
    </div>}

    {notice && <p className="question-notice" role="status">{notice}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}

    <section className="staff-card question-panel">
      {canView && <div className="cand-toolbar">
        <input type="search" aria-label="Search candidates" value={draft} maxLength={254} placeholder="Search name, Employee ID, or email…"
          onChange={e => setDraft(e.target.value)} />
        <select aria-label="Filter by department" value={categoryFilter} onChange={e => { setPage(1); setCategoryFilter(e.target.value); }}>
          <option value="">Category: All</option>
          {categories.map(c => <option key={c.code} value={c.code}>{c.code} — {c.label}</option>)}
        </select>
        <select aria-label="Filter by status" value={statusFilter} onChange={e => { setPage(1); setStatusFilter(e.target.value); }}>
          <option value="">Status: All</option>
          <option value="testing">Testing</option>
          <option value="invited">Invited</option>
          <option value="evaluating">Evaluating</option>
          <option value="completed">Completed</option>
          <option value="registered">Registered</option>
        </select>
        <label className="question-check cand-archived-filter">
          <input type="checkbox" checked={showArchived} onChange={e => { setPage(1); setShowArchived(e.target.checked); }} /> Archived
        </label>
        {(draft || categoryFilter || statusFilter || showArchived) && (
          <button type="button" className="secondary-button" onClick={() => {
            setDraft(""); setSearch(""); setCategoryFilter(""); setStatusFilter(""); setShowArchived(false); setPage(1);
          }}>Clear Filters</button>
        )}
        {records && <span className="cand-count-label">Showing {records.count} candidate{records.count === 1 ? "" : "s"}</span>}
      </div>}

      {loading && <p role="status">Loading candidates…</p>}
      {!loading && records && (!rows.length ? <p>No candidates match the current filters.</p> : (
        <div className="question-table-wrap">
          <table className="question-table cand-table">
            <thead>
              <tr>
                <th scope="col" style={{ width: 32 }}>
                  <input type="checkbox" aria-label="Select all candidates" checked={allSelected}
                    onChange={e => setSelectedIds(e.target.checked ? rows.map(r => r.id) : [])} />
                </th>
                <th scope="col">Name &amp; Email</th>
                <th scope="col">Employee ID</th>
                <th scope="col">Department</th>
                <th scope="col">Active Exam / Progress</th>
                <th scope="col">Registered</th>
                <th scope="col">Status</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(row => {
                const meta = STATUS_META[row.status];
                return <tr key={row.id}>
                  <td>
                    <input type="checkbox" aria-label={`Select ${row.name}`} checked={selectedIds.includes(row.id)}
                      onChange={e => setSelectedIds(prev => e.target.checked ? [...prev, row.id] : prev.filter(id => id !== row.id))} />
                  </td>
                  <td>
                    <div className="cand-name-cell">
                      <strong>{row.name}</strong>
                      <small>{row.email}</small>
                    </div>
                  </td>
                  <td>{row.employee_id}</td>
                  <td><span className="staff-status">{row.category__code}</span></td>
                  <td>
                    {row.exam_title ? (
                      <div className="cand-exam-cell">
                        <span>{row.exam_title}</span>
                        {row.exam_progress && <small>{row.exam_progress}</small>}
                      </div>
                    ) : <span className="staff-subtext">None</span>}
                  </td>
                  <td><time dateTime={row.created_at}>{new Date(row.created_at).toLocaleDateString()}</time></td>
                  <td><span className="staff-status" data-tone={meta.tone}>{meta.label}</span></td>
                  <td>
                    <div className="cand-row-actions" onClick={e => e.stopPropagation()}>
                      <button type="button" className="secondary-button" onClick={() => {
                        setEditingCandidate(row); setModalError(""); setModalMode("edit");
                      }}>Edit</button>
                      {row.status === "evaluating" && (
                        <a className="secondary-button" href={`/admin/evaluations/?search=${encodeURIComponent(row.employee_id)}`}>Grade</a>
                      )}
                      {row.status === "completed" && (
                        <a className="secondary-button" href={`/admin/analytics/?search=${encodeURIComponent(row.employee_id)}`}>Results</a>
                      )}
                      {(row.status === "registered" || row.status === "invited") && (
                        <a className="secondary-button" href={`/admin/invitations/?email=${encodeURIComponent(row.email)}`}>
                          {row.status === "invited" ? "Resend" : "Invite"}
                        </a>
                      )}
                      <div className="cand-overflow-wrap">
                        <button type="button" className="secondary-button" aria-label={`More actions for ${row.name}`}
                          aria-haspopup="menu" aria-expanded={openMenuId === row.id}
                          onClick={event => {
                            if (openMenuId === row.id) {
                              setOpenMenuId(null);
                              return;
                            }
                            const bounds = event.currentTarget.getBoundingClientRect();
                            const menuHeight = 88;
                            const top = window.innerHeight - bounds.bottom < menuHeight + 8
                              ? Math.max(8, bounds.top - menuHeight - 4)
                              : bounds.bottom + 4;
                            setMenuPosition({ top, right: Math.max(8, window.innerWidth - bounds.right) });
                            setOpenMenuId(row.id);
                          }}>
                          <MoreHorizontal size={15} />
                        </button>
                      </div>
                    </div>
                  </td>
                </tr>;
              })}
            </tbody>
          </table>
        </div>
      ))}

      {openCandidate && menuPosition && portalTarget && createPortal(
        <div className="cand-overflow-menu" role="menu" style={menuPosition}>
          <button type="button" role="menuitem" onClick={() => { setOpenMenuId(null); void toggleArchive(openCandidate); }}>
            <Archive size={14} /> {openCandidate.is_archived ? "Restore Candidate" : "Archive Candidate"}
          </button>
          <button type="button" role="menuitem" className="danger-item" onClick={() => { setOpenMenuId(null); void deleteSingle(openCandidate); }}>
            <Trash2 size={14} /> Delete Candidate
          </button>
        </div>,
        portalTarget
      )}

      {records && records.count > 0 && (
        <div className="cand-footer-bar">
          <div className="cand-bulk-bar">
            <span>Selected ({selectedIds.length})</span>
            {selectedIds.length > 0 && <>
              <button type="button" className="secondary-button" disabled={busy}
                onClick={() => void runBulkAction(showArchived ? "unarchive" : "archive")}>
                <Archive size={14} /> {showArchived ? "Restore Selected" : "Archive"}
              </button>
              <button type="button" className="danger-button" disabled={busy} onClick={() => void runBulkAction("delete")}>
                <Trash2 size={14} /> Delete Selected
              </button>
            </>}
          </div>
          <nav className="question-pagination" aria-label="Candidate pages">
            <span>Page {page} · {records.count} total</span>
            <button type="button" className="secondary-button" disabled={!records.previous} onClick={() => setPage(page - 1)}>Previous</button>
            <button type="button" className="secondary-button" disabled={!records.next} onClick={() => setPage(page + 1)}>Next</button>
          </nav>
        </div>
      )}
    </section>

    {(modalMode === "register" || modalMode === "edit") && (
      <dialog ref={dialogRef} className="staff-card staff-modal" onClose={closeModal}>
        <h2>{modalMode === "edit" ? "Edit Candidate" : "Register Candidate"}</h2>
        <form onSubmit={saveCandidate}>
          <label>Full name
            <input name="name" maxLength={150} required defaultValue={editingCandidate?.name ?? ""} />
          </label>
          <label>Employee ID
            <input name="employee_id" maxLength={64} required defaultValue={editingCandidate?.employee_id ?? ""} />
          </label>
          <label>Email address
            <input name="email" type="email" maxLength={254} required defaultValue={editingCandidate?.email ?? ""} />
          </label>
          <label>Department Track
            <select name="category" required defaultValue={editingCandidate?.category__code ?? ""}>
              <option value="">Choose a department</option>
              {categories.map(c => <option key={c.code} value={c.code}>{c.code} — {c.label}</option>)}
            </select>
          </label>
          {modalError && <p className="form-error" role="alert">{modalError}</p>}
          <div className="question-actions" style={{ justifyContent: "space-between", marginTop: 12 }}>
            {modalMode === "edit" && editingCandidate ? (
              <button type="button" className="danger-button" disabled={busy} onClick={() => void deleteSingle(editingCandidate)}>
                <Trash2 size={14} /> Delete Candidate
              </button>
            ) : <span />}
            <div className="question-actions">
              <button type="submit" className="staff-primary" disabled={busy}>{busy ? "Saving…" : "Save"}</button>
              <button type="button" className="secondary-button" disabled={busy} onClick={closeModal}>Cancel</button>
            </div>
          </div>
        </form>
      </dialog>
    )}

    {modalMode === "import" && (
      <dialog ref={dialogRef} className="staff-card staff-modal" onClose={closeModal}>
        <h2>Bulk Import Candidates (CSV)</h2>
        <p className="staff-subtext">Upload a UTF-8 CSV file with columns: <code>name, employee_id, email, category</code>.</p>
        <form onSubmit={importCsv} style={{ marginTop: 12 }}>
          <label>CSV File
            <input name="file" type="file" accept=".csv,text/csv" required />
          </label>
          {modalError && <p className="form-error" role="alert">{modalError}</p>}
          <div className="question-actions" style={{ justifyContent: "space-between", marginTop: 12 }}>
            <button type="button" className="secondary-button" onClick={downloadTemplate}>Download Template</button>
            <div className="question-actions">
              <button type="submit" className="staff-primary" disabled={busy}>{busy ? "Importing…" : "Import CSV"}</button>
              <button type="button" className="secondary-button" disabled={busy} onClick={closeModal}>Cancel</button>
            </div>
          </div>
        </form>
      </dialog>
    )}
  </div>;
}