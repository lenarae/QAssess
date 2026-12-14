import { useEffect, useState } from "react";
import { LANGUAGES, QUESTION_TYPES, message, request } from "../questions/questionApi";
import { SelectedQuestions } from "./ExamQuestionPicker";
import { dateLabel, EXAM_STATUSES, examUrl, type Exam, type ExamPermissions, type ExamPreview, type ExamVersion, type Page } from "./examApi";

export type ExamAction = "publish" | "unpublish" | "reopen" | "duplicate" | "delete";

export default function ExamDetails({ exam, permissions, busy, onAction, onEdit, onBack }: {
  exam: Exam;
  permissions: ExamPermissions;
  busy: boolean;
  onAction: (action: ExamAction) => void;
  onEdit: () => void;
  onBack: () => void;
}) {
  const [history, setHistory] = useState<Page<ExamVersion> | null>(null);
  const [historyPage, setHistoryPage] = useState(1);
  const [historyError, setHistoryError] = useState("");
  const [preview, setPreview] = useState<ExamPreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");

  useEffect(() => {
    if (!exam.latest_version || !permissions.view) return;
    const controller = new AbortController();
    request<Page<ExamVersion>>(`${examUrl}${exam.id}/versions/?page=${historyPage}`, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) { setHistory(result); setHistoryError(""); } })
      .catch(error => { if (!controller.signal.aborted) setHistoryError(message(error)); });
    return () => controller.abort();
  }, [exam.id, exam.latest_version, historyPage, permissions.view]);

  async function openPreview(version?: number) {
    if (previewLoading) return;
    setPreviewLoading(true);
    setPreviewError("");
    try {
      setPreview(await request<ExamPreview>(`${examUrl}${exam.id}/preview/${version ? `?version=${version}` : ""}`));
    } catch (error) {
      setPreviewError(message(error));
    } finally {
      setPreviewLoading(false);
    }
  }

  return <>
    <section className="staff-card question-panel" aria-labelledby="exam-detail-heading">
      <div className="exam-heading">
        <h2 id="exam-detail-heading">{exam.title}</h2>
        <span className="exam-status" data-status={exam.status}>{EXAM_STATUSES[exam.status]}</span>
      </div>
      <dl className="exam-metadata">
        <div><dt>Category</dt><dd>{exam.category}</dd></div>
        <div><dt>Access mode</dt><dd>{exam.access_mode === "invitation_only" ? "Invitation Only" : "Open Portal"}</dd></div>
        <div><dt>Duration</dt><dd>{exam.duration_minutes} minutes</dd></div>
        <div><dt>Passing percentage</dt><dd>{exam.passing_percentage}%</dd></div>
        <div><dt>Maximum attempts</dt><dd>{exam.max_attempts}</dd></div>
        <div><dt>Availability start</dt><dd>{dateLabel(exam.starts_at)}</dd></div>
        <div><dt>Availability end</dt><dd>{dateLabel(exam.ends_at)}</dd></div>
        <div><dt>Question randomization</dt><dd>{exam.randomize_questions ? "On" : "Off"}</dd></div>
        <div><dt>Answer-option randomization</dt><dd>{exam.randomize_options ? "On" : "Off"}</dd></div>
        <div><dt>Created</dt><dd>{dateLabel(exam.created_at)}</dd></div>
        <div><dt>Updated</dt><dd>{dateLabel(exam.updated_at)}</dd></div>
        <div><dt>Created by</dt><dd>{exam.created_by ?? "—"}</dd></div>
      </dl>
      {exam.description && <><h3>Description</h3><p className="question-text">{exam.description}</p></>}
      {exam.instructions && <><h3>Instructions</h3><p className="question-text">{exam.instructions}</p></>}
      <h3>Question distribution</h3>
      <dl className="exam-metadata">
        {Object.entries(QUESTION_TYPES).map(([key, label]) =>
          <div key={key}><dt>{label}</dt><dd>{exam.distribution[key as keyof typeof QUESTION_TYPES] ?? 0}</dd></div>,
        )}
      </dl>
      <SelectedQuestions questions={exam.selected_questions} />
      <div className="question-actions">
        {exam.access_mode === "invitation_only" &&
          <a className="secondary-button" href={`/admin/invitations/?exam=${exam.id}`}>Manage invitations</a>}
        <button className="secondary-button" disabled={busy || previewLoading} onClick={onBack}>Back to exams</button>
        {permissions.view && <button className="secondary-button" disabled={busy || previewLoading} onClick={() => void openPreview()}>
          {previewLoading ? "Loading preview…" : "Preview exam"}
        </button>}
        {permissions.add && permissions.view && <button className="secondary-button" disabled={busy} onClick={() => onAction("duplicate")}>Duplicate</button>}
        {permissions.change && exam.state === "draft" && <>
          <button className="secondary-button" disabled={busy} onClick={onEdit}>Edit draft</button>
          <button className="staff-primary" disabled={busy || !exam.question_count} onClick={() => onAction("publish")}>Publish exam</button>
        </>}
        {permissions.change && exam.state === "published" && <button className="secondary-button" disabled={busy}
          onClick={() => onAction("unpublish")}>Unpublish exam</button>}
        {permissions.change && exam.state === "unpublished" && <button className="secondary-button" disabled={busy}
          onClick={() => onAction("reopen")}>Reopen as draft</button>}
        {permissions.delete && exam.state === "draft" && !exam.latest_version &&
          <button className="secondary-button question-delete" disabled={busy} onClick={() => onAction("delete")}>Delete draft</button>}
      </div>
    </section>
    {exam.latest_version !== null && permissions.view && <section className="staff-card question-panel" aria-labelledby="history-heading">
      <h2 id="history-heading">Publication history</h2>
      {historyError && <p className="form-error" role="alert">{historyError}</p>}
      {!history && !historyError && <p role="status">Loading publication history…</p>}
      {history && <>
        <ul className="exam-question-list">{history.results.map(version => <li key={version.number}>
          <div><strong>Version {version.number}</strong>
            <span>{dateLabel(version.published_at)} · {version.question_count} questions · {version.total_marks} marks</span>
          </div>
          <button className="secondary-button" disabled={previewLoading} onClick={() => void openPreview(version.number)}>Preview version {version.number}</button>
        </li>)}</ul>
        {(history.previous || history.next) && <nav className="question-pagination" aria-label="Exam version pages">
          <span>Page {historyPage} · {history.count} versions</span>
          <button disabled={!history.previous} className="secondary-button" onClick={() => setHistoryPage(historyPage - 1)}>Previous</button>
          <button disabled={!history.next} className="secondary-button" onClick={() => setHistoryPage(historyPage + 1)}>Next</button>
        </nav>}
      </>}
    </section>}
    {previewError && <p className="form-error" role="alert">{previewError}</p>}
    {preview && <section className="staff-card question-panel" aria-labelledby="exam-preview-heading">
      <h2 id="exam-preview-heading">Exam preview {preview.version ? `— version ${preview.version}` : "— draft"}</h2>
      <h3>{preview.configuration.title}</h3>
      <p>{preview.configuration.category} · {preview.configuration.duration_minutes} minutes · {preview.total_marks} marks</p>
      <p className="question-text">{preview.configuration.instructions}</p>
      <ol className="exam-preview-questions">{preview.questions.map(question => <li key={question.id}>
        <strong className="question-text">{question.text}</strong>
        <p>{QUESTION_TYPES[question.question_type]} · {question.marks} marks</p>
        {question.question_type === "true_false" && <ul><li>True</li><li>False</li></ul>}
        {!!question.options.length && <ul>{question.options.map((option, index) => <li key={index}>{option.text}</li>)}</ul>}
        {question.question_type === "programming" && <>
          <p>Language: {LANGUAGES[question.language as keyof typeof LANGUAGES]}</p>
          {[["Input", question.input_description], ["Output", question.output_description], ["Constraints", question.constraints],
            ["Sample input", question.sample_input], ["Sample output", question.sample_output]].map(([label, text]) =>
            text && <div key={label}><strong>{label}</strong><p className="question-text">{text}</p></div>,
          )}
        </>}
      </li>)}</ol>
      <button className="secondary-button" onClick={() => setPreview(null)}>Close preview</button>
    </section>}
  </>;
}
