import { useState, type FormEvent } from "react";
import { describeErrors, message, questionUrl, request, type ImportResult } from "./questionApi";

export default function QuestionCsv({ csrfToken, onClose, onImported }: {
  csrfToken: string;
  onClose: () => void;
  onImported: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [error, setError] = useState("");

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const result = await request<ImportResult>(`${questionUrl}import/`, {
        method: "POST",
        headers: { "X-CSRFToken": csrfToken },
        body: new FormData(event.currentTarget),
      });
      setResult(result);
      if (result.successful) onImported();
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  return <section className="staff-card question-panel" aria-labelledby="import-heading">
    <h2 id="import-heading">Import questions</h2>
    <p>Upload a UTF-8 CSV with up to 500 rows and a maximum size of 1 MiB. Valid rows are saved individually.</p>
    <p><a className="staff-admin-link" href={`${questionUrl}csv-template/`}>Download sample CSV</a></p>
    <details>
      <summary>CSV format and required fields</summary>
      <ul>
        <li>Every row requires <code>text</code>, <code>question_type</code>, <code>category</code>, <code>marks</code>, and <code>difficulty</code>.</li>
        <li>Use category codes EDI, ACE, API, Fullstack, or DHL. Difficulty is <code>easy</code>, <code>medium</code>, or <code>hard</code>.</li>
        <li>For <code>single_choice</code> or <code>multiple_select</code>, enter an <code>options</code> JSON array. Each object has <code>text</code> and <code>is_correct</code> keys.</li>
        <li>For <code>true_false</code>, set <code>correct_boolean</code> to <code>true</code> or <code>false</code>.</li>
        <li>For <code>descriptive</code>, provide <code>expected_answer</code> or <code>evaluation_guidelines</code>.</li>
        <li>For <code>programming</code>, provide <code>language</code>, <code>input_description</code>, <code>output_description</code>, <code>constraints</code>, and a <code>test_cases</code> JSON array with <code>input_data</code> and <code>expected_output</code> per case.</li>
      </ul>
    </details>
    <form className="question-fields" onSubmit={upload} aria-busy={busy}>
      <label>CSV file<input name="file" accept=".csv,text/csv" type="file" required disabled={busy} /></label>
      <div className="question-actions">
        <button className="staff-primary" disabled={busy}>{busy ? "Importing…" : "Upload CSV"}</button>
        <button className="secondary-button" type="button" onClick={onClose} disabled={busy}>Back to questions</button>
      </div>
    </form>
    {error && <p className="form-error" role="alert">{error}</p>}
    {result && <section className="question-import-results" aria-label="Import results">
      <p role="status">Rows: {result.total} · Imported: {result.successful} · Failed: {result.failed}</p>
      {!!result.failures.length && <ul>{result.failures.map(failure =>
        <li key={failure.row}><strong>Row {failure.row}</strong> — {describeErrors(failure.errors).join(" ")}</li>,
      )}</ul>}
    </section>}
  </section>;
}
