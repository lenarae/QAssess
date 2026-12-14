import { useEffect, useState, type FormEvent } from "react";
import { DIFFICULTIES, QUESTION_TYPES, message, questionUrl, request, type QuestionPage } from "../questions/questionApi";
import { totalMarks, type SelectedQuestion } from "./examApi";

const emptyFilters = { search: "", question_type: "", difficulty: "" };

export function SelectedQuestions({ questions, remove }: {
  questions: SelectedQuestion[];
  remove?: (id: number) => void;
}) {
  return <div className="exam-selection">
    <p><strong>{questions.length} questions · {totalMarks(questions)} marks</strong></p>
    {!questions.length && <p>No questions selected.</p>}
    <ol className="exam-question-list">{questions.map(question =>
      <li key={question.id}>
        <div><strong>{question.text}</strong>
          <span>{QUESTION_TYPES[question.question_type]} · {DIFFICULTIES[question.difficulty]} · {question.marks} marks
            {question.is_active === false ? " · Inactive" : ""}</span>
        </div>
        {remove && <button type="button" className="secondary-button" onClick={() => remove(question.id)}
          aria-label={`Remove selected question: ${question.text}`}>Remove</button>}
      </li>,
    )}</ol>
  </div>;
}

export default function ExamQuestionPicker({ category, selected, onChange }: {
  category: string;
  selected: SelectedQuestion[];
  onChange: (questions: SelectedQuestion[]) => void;
}) {
  const [draft, setDraft] = useState(emptyFilters);
  const [filters, setFilters] = useState(emptyFilters);
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<QuestionPage | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams({ category, is_active: "true", page: String(page) });
    for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value);
    setLoading(true);
    setError("");
    request<QuestionPage>(`${questionUrl}?${query}`, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setResult(data); })
      .catch(failure => { if (!controller.signal.aborted) { setResult(null); setError(message(failure)); } })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [category, filters, page, reload]);

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFilters({ ...draft, search: draft.search.trim() });
    setPage(1);
  }

  return <div className="exam-picker">
    <div>
      <h3>Available questions · {category}</h3>
      <form onSubmit={filter} className="question-filters">
        <div className="question-grid">
          <label>Search questions<input type="search" maxLength={200} value={draft.search}
            onChange={event => setDraft({ ...draft, search: event.target.value })} /></label>
          <label>Question type<select value={draft.question_type} onChange={event => setDraft({ ...draft, question_type: event.target.value })}>
            <option value="">All types</option>
            {Object.entries(QUESTION_TYPES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select></label>
          <label>Question difficulty<select value={draft.difficulty} onChange={event => setDraft({ ...draft, difficulty: event.target.value })}>
            <option value="">All difficulties</option>
            {Object.entries(DIFFICULTIES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select></label>
        </div>
        <div className="question-actions">
          <button type="submit" className="secondary-button">Filter questions</button>
        </div>
      </form>
      {loading && <p role="status">Loading available questions…</p>}
      {error && <div><p className="form-error" role="alert">{error}</p>
        <button className="secondary-button" onClick={() => setReload(value => value + 1)}>Retry questions</button>
      </div>}
      {!loading && result && <>
        {!result.results.length && <p>No active questions match these filters.</p>}
        <ul className="exam-question-list">{result.results.map(question => {
          const included = selected.some(item => item.id === question.id);
          return <li key={question.id}>
            <div><strong>{question.text}</strong><span>{QUESTION_TYPES[question.question_type]} · {DIFFICULTIES[question.difficulty]} · {question.marks} marks</span></div>
            <button type="button" className="secondary-button" disabled={included || selected.length >= 250}
              aria-label={`Select question: ${question.text}`}
              onClick={() => onChange([...selected, question])}>{included ? "Selected" : "Select"}</button>
          </li>;
        })}</ul>
        {!!result.count && <nav className="question-pagination" aria-label="Available question pages">
          <span>Page {page} · {result.count} questions</span>
          <button className="secondary-button" disabled={!result.previous} onClick={() => setPage(page - 1)}>Previous</button>
          <button className="secondary-button" disabled={!result.next} onClick={() => setPage(page + 1)}>Next</button>
        </nav>}
      </>}
    </div>
    <div><h3>Selected questions</h3>
      <SelectedQuestions questions={selected} remove={id => onChange(selected.filter(question => question.id !== id))} />
    </div>
  </div>;
}
