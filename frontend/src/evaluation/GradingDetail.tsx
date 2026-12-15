import { useEffect, useState, type FormEvent } from "react";
import { dateLabel, type Page } from "../exams/examApi";
import { LANGUAGES, QUESTION_TYPES, message, request } from "../questions/questionApi";
import {
  evaluationStatuses, evaluationUrl, type EvaluationAudit, type EvaluationDetail, type EvaluationPermissions,
  type EvaluationQuestion, type Result,
} from "./evaluationApi";

function formatAnswer(question: EvaluationQuestion) {
  if (question.answer === null || question.answer === "" || (Array.isArray(question.answer) && !question.answer.length)) {
    return "Unanswered";
  }
  if (Array.isArray(question.answer)) {
    return question.answer.map(id => question.options.find(option => option.id === id)?.text ?? `Unknown option ${id}`).join("\n");
  }
  if (typeof question.answer === "boolean") return question.answer ? "True" : "False";
  return question.answer;
}

function ResultCard({ result }: { result: Result }) {
  return <dl className="exam-metadata">
    <div><dt>Maximum marks</dt><dd>{result.maximum_marks}</dd></div>
    <div><dt>Automatic marks</dt><dd>{result.automatic_marks}</dd></div>
    <div><dt>Manual marks</dt><dd>{result.manual_marks}</dd></div>
    <div><dt>Total obtained</dt><dd>{result.obtained_marks}</dd></div>
    <div><dt>Percentage</dt><dd>{result.percentage}%</dd></div>
    <div><dt>Passing threshold</dt><dd>{result.passing_threshold}%</dd></div>
    <div><dt>Outcome</dt><dd>{result.passed ? "Pass" : "Fail"}</dd></div>
    <div><dt>Finalized</dt><dd>{dateLabel(result.finalized_at)}</dd></div>
  </dl>;
}

function MarkForm({ attempt, question, csrf, permissions, onSaved }: {
  attempt: string; question: EvaluationQuestion; csrf: string; permissions: EvaluationPermissions;
  onSaved: (detail: EvaluationDetail, notice: string) => void;
}) {
  const [marks, setMarks] = useState(question.marks ?? "");
  const [comments, setComments] = useState(question.comments);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const proposal = question.automatic_details?.proposal;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const button = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    const action = button?.value ?? "save";
    if (action === "finalize" && !window.confirm("Finalize this question's marks?")) return;
    setBusy(true);
    setError("");
    try {
      const detail = await request<EvaluationDetail>(`${evaluationUrl}${attempt}/questions/${question.id}/mark/`, {
        method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify(action === "reopen" ? { action, reason } : { action, marks, comments }),
      });
      onSaved(detail, action === "reopen" ? "Evaluation reopened." : action === "finalize" ? "Marks finalized." : "Draft marks saved.");
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  return <div className="grading-mark">
    <h3>Evaluation</h3>
    <p>{evaluationStatuses[question.status]} · {question.marks ?? "—"} / {question.maximum_marks} marks</p>
    {question.automatic_details?.fallback_reason === "automatic_grading_unavailable" &&
      <p>Automatic grading was unavailable at submission. Staff review is required.</p>}
    {question.automatic_details?.job === "queued" && <p>AI grading proposal pending.</p>}
    {question.automatic_details?.fallback_reason && !["automatic_grading_unavailable", "staff_marking_started"].includes(
      question.automatic_details.fallback_reason,
    ) && <p>The AI grader could not return a valid proposal. Staff review is required.</p>}
    {proposal && <section aria-label="AI grading proposal">
      <h4>AI proposal · {proposal.awarded_marks} / {question.maximum_marks} marks</h4>
      <p>{proposal.provider} · {proposal.model} · Staff review required</p>
      <p>{proposal.explanation}</p>
      <p>{proposal.feedback}</p>
      <ul>{proposal.criteria.map((criterion, index) =>
        <li key={index}><strong>{criterion.name}</strong> {criterion.assessment}</li>)}</ul>
      {proposal.missing_concepts.length > 0 && <p>Missing concepts · {proposal.missing_concepts.join(", ")}</p>}
      {proposal.incorrect_statements.length > 0 && <p>Incorrect statements · {proposal.incorrect_statements.join(", ")}</p>}
      {permissions.mark && question.status !== "completed" &&
        <button type="button" className="secondary-button" onClick={() => setMarks(proposal.awarded_marks)}>
          Use proposed marks
        </button>}
    </section>}
    {question.evaluator && <p>Evaluator: {question.evaluator}{question.evaluated_at ? ` · ${dateLabel(question.evaluated_at)}` : ""}</p>}
    {question.method !== "automatic" && question.method !== null && question.status !== "completed" && permissions.mark ? (
      <form className="question-fields" onSubmit={submit}>
        <label>Marks awarded<input type="number" required min="0" max={question.maximum_marks} step="0.01"
          value={marks} onChange={event => setMarks(event.target.value)} /></label>
        <label>Evaluator comments<textarea value={comments} maxLength={8000}
          onChange={event => setComments(event.target.value)} /></label>
        <div className="question-actions">
          <button className="secondary-button" type="submit" value="save" disabled={busy}>Save evaluation</button>
          <button className="staff-primary" type="submit" value="finalize" disabled={busy}>Finalize evaluation</button>
        </div>
      </form>
    ) : question.comments && <p className="question-text">{question.comments}</p>}
    {question.status === "completed" && question.method !== "automatic" && permissions.reevaluate && (
      <form className="question-fields" onSubmit={submit}>
        <label>Reason for re-evaluation<textarea value={reason} maxLength={2000} required
          onChange={event => setReason(event.target.value)} /></label>
        <button className="secondary-button" type="submit" value="reopen" disabled={busy}>Reopen evaluation</button>
      </form>
    )}
    {error && <p className="form-error" role="alert">{error}</p>}
  </div>;
}

export default function GradingDetail({ detail, csrf, permissions, onSaved, onBack }: {
  detail: EvaluationDetail; csrf: string; permissions: EvaluationPermissions;
  onSaved: (detail: EvaluationDetail, notice: string) => void; onBack: () => void;
}) {
  const [index, setIndex] = useState(0);
  const [audit, setAudit] = useState<Page<EvaluationAudit> | null>(null);
  const [auditPage, setAuditPage] = useState(1);
  const [auditError, setAuditError] = useState("");
  const [auditLoad, setAuditLoad] = useState(0);
  const [integrityAlerts, setIntegrityAlerts] = useState(false);
  const question = detail.questions[index];

  useEffect(() => {
    const controller = new AbortController();
    request<{ integrity_alerts: boolean }>("/api/staff/settings/", { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setIntegrityAlerts(value.integrity_alerts); })
      .catch(() => {});
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    request<Page<EvaluationAudit>>(`${evaluationUrl}${detail.id}/audit/?page=${auditPage}`, { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) { setAudit(value); setAuditError(""); } })
      .catch(error => { if (!controller.signal.aborted) setAuditError(message(error)); });
    return () => controller.abort();
  }, [detail.id, auditPage, auditLoad]);

  return <>
    <section className="staff-card question-panel">
      <button className="secondary-button" onClick={onBack}>Back to queue</button>
      <h2>{detail.exam}</h2>
      {detail.integrity_submitted && <p>Auto-submitted after reaching the configured tab-switch threshold.</p>}
      {!!detail.snapshots?.length && <details>
        <summary>Camera snapshots ({detail.snapshots.length})</summary>
        <ul>{detail.snapshots.map(snapshot => <li key={snapshot.id}>
          <a href={`${evaluationUrl}${detail.id}/snapshots/${snapshot.id}/`} target="_blank" rel="noopener">
            View snapshot taken {dateLabel(snapshot.captured_at)}
          </a>
        </li>)}</ul>
      </details>}
      {integrityAlerts && detail.tab_switches.length > 0 && <p className="form-error">
        Exam visibility changed during this attempt. Review the events below.
      </p>}
      <details>
        <summary>Tab visibility events ({detail.tab_switches.length})</summary>
        <p>These browser-reported signals can include switching tabs, minimizing the window, or refreshing.</p>
        {!!detail.tab_switches.length && <ul>{detail.tab_switches.map((event, index) =>
          <li key={index}>Left {dateLabel(event.left_tab_at)} / {event.returned_at ? `Returned ${dateLabel(event.returned_at)}` : "Return not recorded"}
            {event.counted && " · Counted toward threshold"}</li>,
        )}</ul>}
      </details>
      <p>{detail.candidate} · {detail.employee_id} · {detail.category} · Exam version {detail.version}</p>
      <p>{evaluationStatuses[detail.status]} · {detail.evaluated_questions} of {detail.total_questions} graded</p>
      {detail.result ? <><h3>Final result · Revision {detail.result.revision}</h3><ResultCard result={detail.result} /></>
        : <p>Final results become available after all required marks are finalized.</p>}
      {detail.previous_results.length > 0 && <details>
        <summary>Previous finalized results</summary>
        {detail.previous_results.map(result => <section key={result.revision}>
          <h3>Revision {result.revision}</h3><ResultCard result={result} />
        </section>)}
      </details>}
    </section>
    {question && <section className="staff-card question-panel">
      <h2>Question review</h2>
      <nav className="question-actions grading-questions" aria-label="Questions to review">
        {detail.questions.map((item, position) => <button key={item.id} type="button" className="secondary-button"
          aria-current={position === index ? "step" : undefined} onClick={() => setIndex(position)}
          title={evaluationStatuses[item.status]}>Question {position + 1}</button>)}
      </nav>
      <h3>{QUESTION_TYPES[question.type]} · {question.maximum_marks} marks</h3>
      <p className="question-text">{question.text}</p>
      <div className="question-grid">
        <div><h3>Candidate answer</h3><pre>{formatAnswer(question)}</pre></div>
        <div>
          <h3>Answer key and guidance</h3>
          {!!question.options.length && <ul>{question.options.map(option => <li key={option.id}>
            {option.text}{option.is_correct && <strong> (Correct)</strong>}
          </li>)}</ul>}
          {question.correct_boolean !== null && <p>{question.correct_boolean ? "True" : "False"}</p>}
          {[question.expected_answer, question.evaluation_guidelines, question.explanation].filter(Boolean).map((text, position) =>
            <p className="question-text" key={position}>{text}</p>,
          )}
          {question.execution && <>
            <p>Language: {LANGUAGES[question.language as keyof typeof LANGUAGES] ?? question.language}</p>
            <p><strong>Automated execution is disabled.</strong> {question.execution.disabled_reason}</p>
            {!!question.test_cases.length && <details><summary>Published test cases ({question.test_cases.length})</summary>
              {question.test_cases.map((item, position) => <div key={position}>
                <h4>Case {position + 1}</h4><strong>Input</strong><pre>{item.input_data}</pre>
                <strong>Expected output</strong><pre>{item.expected_output}</pre>
              </div>)}
            </details>}
          </>}
        </div>
      </div>
      <MarkForm key={`${question.id}-${question.status}-${question.evaluated_at}`} attempt={detail.id} question={question}
        csrf={csrf} permissions={permissions} onSaved={(result, notice) => { setAuditPage(1); setAuditLoad(value => value + 1); onSaved(result, notice); }} />
    </section>}
    <section className="staff-card question-panel">
      <h2>Evaluation history</h2>
      {auditError && <p className="form-error" role="alert">{auditError}</p>}
      {!audit && !auditError && <p role="status">Loading history…</p>}
      {audit && !audit.count && <p>No evaluation changes recorded.</p>}
      {audit && <ul className="exam-question-list">{audit.results.map(event => <li key={event.id}><div>
        <strong>{({ automatic_grading: "Automatic grading", save: "Saved", finalize: "Finalized", reopen: "Reopened" } as Record<string, string>)[event.action] ?? event.action}</strong>
        <span>{event.actor ?? "System"} · {dateLabel(event.created_at)} · Revision {event.revision}</span>
        {event.question_id !== null && <span>Question {detail.questions.findIndex(item => item.id === event.question_id) + 1}
          {event.before.marks !== undefined && ` · ${event.before.marks ?? "—"} to ${event.after.marks ?? "—"} marks`}</span>}
        {event.after.comments && <p className="question-text">{event.after.comments}</p>}
        {event.after.reason && <p className="question-text">{event.after.reason}</p>}
      </div></li>)}</ul>}
      {audit && (audit.previous || audit.next) && <nav className="question-pagination" aria-label="Evaluation history pages">
        <button className="secondary-button" disabled={!audit.previous} onClick={() => setAuditPage(auditPage - 1)}>Previous</button>
        <button className="secondary-button" disabled={!audit.next} onClick={() => setAuditPage(auditPage + 1)}>Next</button>
      </nav>}
    </section>
  </>;
}
