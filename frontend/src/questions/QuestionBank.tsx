import { useEffect, useState, type FormEvent } from "react";
import QuestionCsv from "./QuestionCsv";
import QuestionForm from "./QuestionForm";
import {
  DIFFICULTIES, LANGUAGES, QUESTION_TYPES, message, questionUrl, request,
  type BankSummary, type Category, type Question, type QuestionPage, type QuestionPermissions,
} from "./questionApi";
import "./questionBank.css";

type Screen = { type: "list" | "create" | "import" } | { type: "preview" | "edit"; question: Question };
const listFilters = { search: "", category: "", question_type: "", difficulty: "", is_active: "", is_demo: "" };

export default function QuestionBank({ csrfToken, permissions }: {
  csrfToken: string;
  permissions: QuestionPermissions;
}) {
  const [screen, setScreen] = useState<Screen>({ type: "list" });
  const [categories, setCategories] = useState<Category[]>([]);
  const [categoriesError, setCategoriesError] = useState("");
  const [summary, setSummary] = useState<BankSummary | null>(null);
  const [summaryError, setSummaryError] = useState("");
  const [draft, setDraft] = useState(() => ({ ...listFilters, search: new URLSearchParams(location.search).get("search") ?? "" }));
  const [filters, setFilters] = useState(draft);
  const [page, setPage] = useState(1);
  const [list, setList] = useState<QuestionPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [requestNumber, setRequestNumber] = useState(0);
  const [notice, setNotice] = useState("");
  const [operationError, setOperationError] = useState("");
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState<number[]>([]);
  const [bulkAction, setBulkAction] = useState("");
  const canSelect = permissions.change || permissions.delete;
  const visibleIds = list?.results.map(question => question.id) ?? [];
  const allSelected = visibleIds.length > 0 && visibleIds.every(id => selected.includes(id));

  useEffect(() => {
    if (!permissions.view && !permissions.add) return;
    const controller = new AbortController();
    request<Category[]>("/api/categories/", { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) { setCategories(result); setCategoriesError(""); } })
      .catch(error => { if (!controller.signal.aborted) setCategoriesError(message(error)); });
    return () => controller.abort();
  }, [permissions.view, permissions.add, requestNumber]);

  useEffect(() => {
    if (!permissions.view) return;
    const controller = new AbortController();
    request<BankSummary>(`${questionUrl}summary/`, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) { setSummary(result); setSummaryError(""); } })
      .catch(error => { if (!controller.signal.aborted) setSummaryError(message(error)); });
    return () => controller.abort();
  }, [permissions.view, requestNumber]);

  useEffect(() => {
    if (!permissions.view) return;
    const controller = new AbortController();
    const query = new URLSearchParams({ page: String(page) });
    for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value);
    setLoading(true);
    setSelected([]);
    setListError("");
    request<QuestionPage>(`${questionUrl}?${query}`, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setList(result); })
      .catch(error => { if (!controller.signal.aborted) { setList(null); setListError(message(error)); } })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [permissions.view, page, filters, requestNumber]);

  function refresh() {
    setRequestNumber(current => current + 1);
  }

  function show(next: Screen) {
    setOperationError("");
    setScreen(next);
  }

  async function openQuestion(id: number, type: "preview" | "edit") {
    setBusy(true);
    setOperationError("");
    try {
      show({ type, question: await request<Question>(`${questionUrl}${id}/`) });
    } catch (error) {
      setOperationError(message(error));
    } finally {
      setBusy(false);
    }
  }

  async function deleteQuestion(id: number) {
    if (!window.confirm("Permanently delete this question?")) return;
    setBusy(true);
    setOperationError("");
    try {
      await request<void>(`${questionUrl}${id}/`, { method: "DELETE", headers: { "X-CSRFToken": csrfToken } });
      setNotice("Question deleted.");
      show({ type: "list" });
      if (page > 1) setPage(1);
      refresh();
    } catch (error) {
      setOperationError(message(error));
    } finally {
      setBusy(false);
    }
  }

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPage(1);
    setFilters({ ...draft, search: draft.search.trim() });
  }

  async function applyBulkAction() {
    if (!selected.length || !bulkAction || busy) return;
    if (bulkAction === "delete" && !window.confirm(`Permanently delete ${selected.length} selected questions?`)) return;
    setBusy(true);
    setOperationError("");
    setNotice("");
    try {
      const { count } = await request<{ count: number }>(`${questionUrl}bulk-action/`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify({ action: bulkAction, ids: selected }),
      });
      const outcome = bulkAction === "delete" ? "deleted" : bulkAction === "activate" ? "activated" : "deactivated";
      setNotice(`${count} ${count === 1 ? "question" : "questions"} ${outcome}.`);
      setBulkAction("");
      setSelected([]);
      setPage(1);
      refresh();
    } catch (error) {
      setOperationError(message(error));
    } finally {
      setBusy(false);
    }
  }

  return <div className="question-bank">
    {notice && <p className="question-notice" role="status">{notice}</p>}
    {operationError && <p className="form-error" role="alert">{operationError}</p>}

    {(screen.type === "create" || screen.type === "edit") && <QuestionForm
      question={screen.type === "edit" ? screen.question : null} categories={categories} csrfToken={csrfToken}
      onCancel={() => show({ type: "list" })} onSaved={question => {
        setNotice(screen.type === "edit" ? "Question updated." : "Question created.");
        show(permissions.view ? { type: "preview", question } : { type: "list" });
        setPage(1);
        refresh();
      }}
    />}
    {screen.type === "import" && <QuestionCsv csrfToken={csrfToken} onClose={() => show({ type: "list" })}
      onImported={() => { setPage(1); refresh(); }} />}
    {screen.type === "preview" && <QuestionPreview question={screen.question} />}
    {screen.type === "preview" && <div className="question-actions">
      <button className="secondary-button" disabled={busy} onClick={() => show({ type: "list" })}>Back to questions</button>
      {permissions.change && <button className="staff-primary" disabled={busy}
        onClick={() => show({ type: "edit", question: screen.question })}>Edit question</button>}
      {permissions.delete && <button className="secondary-button question-delete" disabled={busy}
        onClick={() => void deleteQuestion(screen.question.id)}>Delete question</button>}
    </div>}

    {screen.type === "list" && <>
      <div className="staff-panel-toolbar">
        {permissions.view && <nav className="question-actions staff-tabs" aria-label="Question categories">
          {[{ code: "", label: "All categories" }, ...categories].map(category => <button
            type="button" className="secondary-button" key={category.code} aria-pressed={filters.category === category.code}
            onClick={() => {
              setDraft({ ...draft, category: category.code });
              setFilters({ ...filters, category: category.code });
              setPage(1);
            }}>
            {category.code || category.label}{category.code && summary ? ` (${summary.by_category[category.code] ?? 0})` : ""}
          </button>)}
        </nav>}
        {permissions.add && <div className="question-actions">
          <button className="staff-primary" disabled={!categories.length} onClick={() => { setNotice(""); show({ type: "create" }); }}>Create question</button>
          <button className="secondary-button" onClick={() => { setNotice(""); show({ type: "import" }); }}>Import CSV</button>
        </div>}
      </div>
      {categoriesError && <p className="form-error" role="alert">Categories could not be loaded. {categoriesError}</p>}
      {!permissions.view && <p>Your account does not have Question Bank viewing permission.</p>}
      {permissions.view && <>
        {summary && <section className="question-summary" aria-label="Question Bank totals">
          <div className="question-grid staff-metrics">
            <div className="staff-card question-summary-card">
              <strong>Total questions</strong><span>{summary.total}</span>
              {summary.total > 0 && <meter min={0} max={summary.total} value={summary.active} aria-label="Active question share" />}
              <small>{summary.active} active / {summary.inactive} inactive</small>
            </div>
            <Breakdown heading="Question types" choices={Object.entries(QUESTION_TYPES)} counts={summary.by_type} />
            <Breakdown heading="Difficulty balance" choices={Object.entries(DIFFICULTIES)} counts={summary.by_difficulty} />
          </div>
        </section>}
        {summaryError && <p className="form-error" role="alert">Totals could not be loaded. {summaryError}</p>}
        <section className="staff-card question-panel" aria-labelledby="question-list-heading">
          <h2 id="question-list-heading">Questions</h2>
          <form onSubmit={applyFilters} className="question-filters">
            <div className="question-grid">
              <label>Search<input type="search" maxLength={200} value={draft.search} placeholder="Search question text"
                onChange={event => setDraft({ ...draft, search: event.target.value })} /></label>
              <Filter label="Category" value={draft.category} options={categories.map(category => [category.code, category.code])} onChange={category => setDraft({ ...draft, category })} />
              <Filter label="Type" value={draft.question_type} options={Object.entries(QUESTION_TYPES)} onChange={question_type => setDraft({ ...draft, question_type })} />
              <Filter label="Difficulty" value={draft.difficulty} options={Object.entries(DIFFICULTIES)} onChange={difficulty => setDraft({ ...draft, difficulty })} />
              <Filter label="Status" value={draft.is_active} options={[["true", "Active"], ["false", "Inactive"]]} onChange={is_active => setDraft({ ...draft, is_active })} />
              <Filter label="Question source" value={draft.is_demo} options={[["true", "Demo"], ["false", "Real"]]} onChange={is_demo => setDraft({ ...draft, is_demo })} />
            </div>
            <div className="question-actions">
              <button type="submit" className="staff-primary">Apply filters</button>
              <button type="button" className="secondary-button" onClick={() => { setDraft(listFilters); setFilters(listFilters); setPage(1); }}>Clear</button>
            </div>
          </form>
          {canSelect && !loading && !!visibleIds.length && <div className="question-actions question-bulk">
            <span aria-live="polite">{selected.length} selected</span>
            <label>Bulk action<select value={bulkAction} disabled={busy} onChange={event => setBulkAction(event.target.value)}>
              <option value="">Choose an action</option>
              {permissions.change && <><option value="activate">Activate</option><option value="deactivate">Deactivate</option></>}
              {permissions.delete && <option value="delete">Delete</option>}
            </select></label>
            <button type="button" className="staff-primary" disabled={!bulkAction || !selected.length || busy}
              onClick={() => void applyBulkAction()}>Apply action</button>
          </div>}
          {loading && <p role="status">Loading questions…</p>}
          {listError && <p className="form-error" role="alert">{listError}</p>}
          {!loading && list && <>
            {!list.results.length && <p>No questions match these filters.</p>}
            {!!list.results.length && <div className="question-table-wrap">
              <table className="question-table">
                <thead><tr>{canSelect && <th scope="col"><input type="checkbox" aria-label="Select all questions on this page"
                  checked={allSelected} disabled={busy} onChange={event => setSelected(event.target.checked ? visibleIds : [])} /></th>}
                  {["Question", "Category", "Type", "Difficulty", "Marks", "Status", "Created", "Actions"].map(label =>
                  <th key={label} scope="col">{label}</th>,
                )}</tr></thead>
                <tbody>{list.results.map(question => <tr key={question.id}>
                  {canSelect && <td><input type="checkbox" aria-label={`Select question: ${question.text}`}
                    checked={selected.includes(question.id)} disabled={busy}
                    onChange={event => setSelected(event.target.checked
                      ? [...selected, question.id] : selected.filter(id => id !== question.id))} /></td>}
                  <td>{question.text.length > 100 ? question.text.slice(0, 100) + "…" : question.text}</td>
                  <td>{question.category}</td><td>{QUESTION_TYPES[question.question_type]}</td>
                  <td>{DIFFICULTIES[question.difficulty]}</td><td>{question.marks}</td>
                  <td><span className="staff-status" data-tone={question.is_active ? "positive" : "neutral"}>{question.is_active ? "Active" : "Inactive"}</span>{question.is_demo && <> · <strong>DEMO</strong></>}</td>
                  <td><time dateTime={question.created_at}>{new Date(question.created_at).toLocaleDateString()}</time></td>
                  <td><div className="question-actions">
                    <button className="secondary-button" disabled={busy} onClick={() => void openQuestion(question.id, "preview")}>View</button>
                    {permissions.change && <button className="secondary-button" disabled={busy} onClick={() => void openQuestion(question.id, "edit")}>Edit</button>}
                    {permissions.delete && <button className="secondary-button question-delete" disabled={busy} onClick={() => void deleteQuestion(question.id)}>Delete</button>}
                  </div></td>
                </tr>)}</tbody>
              </table>
            </div>}
            {!!list.count && <nav className="question-pagination" aria-label="Question pages">
              <span>Page {page} · {list.count} questions</span>
              <button className="secondary-button" disabled={!list.previous} onClick={() => setPage(page - 1)}>Previous</button>
              <button className="secondary-button" disabled={!list.next} onClick={() => setPage(page + 1)}>Next</button>
            </nav>}
          </>}
        </section>
      </>}
      {(categoriesError || summaryError || listError) && <div><button className="secondary-button" onClick={() => {
        setPage(1);
        refresh();
      }}>Retry loading</button></div>}
    </>}
  </div>;
}

function Filter({ label, value, options, onChange }: {
  label: string; value: string; options: string[][]; onChange: (value: string) => void;
}) {
  return <label>{label}<select value={value} onChange={event => onChange(event.target.value)}>
    <option value="">All</option>
    {options.map(([key, name]) => <option key={key} value={key}>{name}</option>)}
  </select></label>;
}

function Breakdown({ heading, choices, counts }: { heading: string; choices: string[][]; counts: Record<string, number> }) {
  const rows = choices.length ? choices : Object.keys(counts).map(key => [key, key]);
  return <div className="staff-card">
    <h2>{heading}</h2>
    <dl>{rows.map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{counts[key] ?? 0}</dd></div>)}</dl>
  </div>;
}

function QuestionPreview({ question }: { question: Question }) {
  const metadata = [
    question.category, QUESTION_TYPES[question.question_type], DIFFICULTIES[question.difficulty],
    `${question.marks} marks`, question.is_active ? "Active" : "Inactive", ...(question.is_demo ? ["DEMO"] : []),
  ];
  const notes = [
    ["Explanation", question.explanation], ["Expected answer", question.expected_answer],
    ["Evaluation guidelines", question.evaluation_guidelines], ["Input", question.input_description],
    ["Output", question.output_description], ["Constraints", question.constraints],
    ["Sample input", question.sample_input], ["Sample output", question.sample_output],
  ];
  return <section className="staff-card question-panel" aria-labelledby="preview-heading">
    <h2 id="preview-heading">Question preview</h2>
    <p>{metadata.join(" · ")}</p>
    <p className="question-text">{question.text}</p>
    {!!question.options.length && <ol>{question.options.map((option, index) =>
      <li key={index}>{option.text}{option.is_correct && <strong> (Correct)</strong>}</li>,
    )}</ol>}
    {question.correct_boolean !== null && <p>Correct answer: {question.correct_boolean ? "True" : "False"}</p>}
    {question.language && <p>Language: {LANGUAGES[question.language]}</p>}
    {notes.filter(([, text]) => text).map(([label, text]) => <div key={label}>
      <h3>{label}</h3><p className="question-text">{text}</p>
    </div>)}
    {!!question.test_cases.length && <details>
      <summary>Test cases ({question.test_cases.length})</summary>
      {question.test_cases.map((testCase, index) => <section key={index}>
        <h3>Test case {index + 1}</h3><p>Input</p><pre>{testCase.input_data}</pre>
        <p>Expected output</p><pre>{testCase.expected_output}</pre>
      </section>)}
    </details>}
  </section>;
}
