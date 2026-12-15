import { useState } from "react";
import { QUESTION_TYPES, message, request, type Category, type QuestionType } from "../questions/questionApi";
import ExamQuestionPicker, { SelectedQuestions } from "./ExamQuestionPicker";
import {
  dateLabel, distributionFor, EMPTY_DISTRIBUTION, examUrl, localDateInput, matchesDistribution,
  type Exam, type ExamConfiguration, type SelectedQuestion,
} from "./examApi";

const steps = ["Basic information", "Select questions", "Question distribution", "Schedule and settings", "Review and preview", "Save or publish"];
const types = Object.entries(QUESTION_TYPES) as [QuestionType, string][];
const initial: ExamConfiguration = {
  access_mode: "open_portal",
  title: "", description: "", instructions: "", category: "", duration_minutes: 60,
  passing_percentage: "70.00", max_attempts: 1, starts_at: "", ends_at: "",
  randomize_questions: false, randomize_options: false, distribution: EMPTY_DISTRIBUTION,
  integrity_policy: {},
};

export default function ExamWizard({ exam, categories, csrfToken, canPublish, onCancel, onSaved }: {
  exam: Exam | null;
  categories: Category[];
  csrfToken: string;
  canPublish: boolean;
  onCancel: () => void;
  onSaved: (exam: Exam, notice: string) => void;
}) {
  const [step, setStep] = useState(0);
  const [fields, setFields] = useState(() => ({
    ...initial, ...exam, starts_at: localDateInput(exam?.starts_at ?? ""), ends_at: localDateInput(exam?.ends_at ?? ""),
  }));
  const [questions, setQuestions] = useState<SelectedQuestion[]>(exam?.selected_questions ?? []);
  const [savedId, setSavedId] = useState(exam?.id ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const actual = distributionFor(questions);

  function update<K extends keyof ExamConfiguration>(name: K, value: ExamConfiguration[K]) {
    setFields(previous => ({ ...previous, [name]: value }));
  }

  function validateAt(index: number) {
    if (index === 0 && (!fields.title.trim() || !fields.category)) return "Enter an exam title and select a category.";
    if (index === 1 && questions.some(question => question.is_active === false || question.category !== fields.category)) {
      return "Remove questions that are inactive or outside the selected category.";
    }
    if (index === 2 && !matchesDistribution(fields.distribution, actual)) {
      return "Set each question count to match the selected questions.";
    }
    if (index === 3) {
      if (!Number.isInteger(fields.duration_minutes) || fields.duration_minutes < 1 || fields.duration_minutes > 2147483647) {
        return "Enter a positive whole number of minutes.";
      }
      if (!fields.passing_percentage.trim() || !/^\d{1,3}(\.\d{1,2})?$/.test(fields.passing_percentage) ||
          Number(fields.passing_percentage) > 100) return "Enter a passing percentage from 0 to 100 with up to two decimal places.";
      if (!Number.isInteger(fields.max_attempts) || fields.max_attempts < 1 || fields.max_attempts > 2147483647) {
        return "Enter at least one attempt as a whole number.";
      }
      if (!fields.starts_at || !fields.ends_at || !(Date.parse(fields.ends_at) > Date.parse(fields.starts_at))) {
        return "Choose an end time later than the start time.";
      }
    }
    return "";
  }

  function next() {
    const issue = validateAt(step);
    setError(issue);
    if (!issue) setStep(step + 1);
  }

  async function save(publish: boolean) {
    const invalidStep = [0, 1, 2, 3].find(index => !!validateAt(index));
    if (invalidStep !== undefined) {
      setStep(invalidStep);
      setError(validateAt(invalidStep));
      return;
    }
    if (publish && (!questions.length || Date.parse(fields.ends_at) <= Date.now())) {
      setError("Publishing requires at least one question and an end time in the future.");
      return;
    }
    if (busy || (publish && !window.confirm("Publish this exam and save a new immutable version?"))) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const {
        title, description, instructions, category, duration_minutes, passing_percentage,
        max_attempts, randomize_options, randomize_questions, distribution, access_mode, integrity_policy,
      } = fields;
      const draft = await request<Exam>(savedId ? `${examUrl}${savedId}/` : examUrl, {
        method: savedId ? "PUT" : "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify({
          title, description, instructions, category, duration_minutes, passing_percentage,
          max_attempts, randomize_options, randomize_questions, distribution, access_mode, integrity_policy,
          starts_at: new Date(fields.starts_at).toISOString(),
          ends_at: new Date(fields.ends_at).toISOString(),
          question_ids: questions.map(question => question.id),
        }),
      });
      setSavedId(draft.id);
      if (publish) {
        setNotice("Draft saved. Publishing…");
        const published = await request<Exam>(`${examUrl}${draft.id}/publish/`, {
          method: "POST", headers: { "X-CSRFToken": csrfToken },
        });
        onSaved(published, `Exam published as version ${published.latest_version}.`);
      } else {
        onSaved(draft, "Exam saved as a draft.");
      }
    } catch (failure) {
      setError(message(failure));
      if (publish) setNotice(previous => previous ? "The draft was saved and can be edited or published again." : "");
    } finally {
      setBusy(false);
    }
  }

  return <section className="staff-card question-panel exam-wizard" aria-labelledby="wizard-title">
    <h2 id="wizard-title">{savedId ? "Edit exam draft" : "Create exam"}</h2>
    <nav aria-label="Exam setup steps">
      <ol className="exam-steps">
        {steps.map((label, index) => <li key={label}>
          <button type="button" disabled={busy} aria-current={index === step ? "step" : undefined}
            onClick={() => { if (index !== step) { setError(""); setStep(index); } }}>
            {label}
          </button>
        </li>)}
      </ol>
    </nav>
    <h3>{steps[step]}</h3>
    <fieldset className="question-fields" disabled={busy}>
      {step === 0 && <>
        <label>Exam title<input maxLength={200} value={fields.title} onChange={event => update("title", event.target.value)} /></label>
        <label>Category<select value={fields.category} onChange={event => {
          if (questions.length && !window.confirm("Change category and clear the selected questions?")) return;
          const category = categories.find(item => item.code === event.target.value);
          setFields(previous => ({
            ...previous, category: event.target.value,
            passing_percentage: !savedId && category?.default_passing_score ? category.default_passing_score : previous.passing_percentage,
          }));
          update("distribution", { ...EMPTY_DISTRIBUTION });
          setQuestions([]);
        }}>
          <option value="">Choose a category</option>
          {categories.map(category => <option key={category.code} value={category.code}>{category.code}</option>)}
        </select></label>
        <label>Access mode<select value={fields.access_mode}
          onChange={event => update("access_mode", event.target.value as ExamConfiguration["access_mode"])}>
          <option value="open_portal">Open Portal</option>
          <option value="invitation_only">Invitation Only</option>
        </select></label>
        <label>Description<textarea maxLength={8000} value={fields.description} onChange={event => update("description", event.target.value)} /></label>
        <label>Instructions<textarea maxLength={8000} value={fields.instructions} onChange={event => update("instructions", event.target.value)} /></label>
      </>}
      {step === 1 && (fields.category
        ? <ExamQuestionPicker category={fields.category} selected={questions} onChange={setQuestions} />
        : <p>Choose a category in Basic information to see its questions.</p>)}
      {step === 2 && <div className="exam-distribution">
        <p>Set the number of questions of each type. The counts must match the selection.</p>
        <div className="question-grid">{types.map(([type, label]) => <label key={type}>{label}
          <input type="number" min={0} max={250} step={1} value={fields.distribution[type]}
            onChange={event => update("distribution", { ...fields.distribution, [type]: Number(event.target.value) })} />
          <small>Selected: {actual[type]}</small>
        </label>)}</div>
        <button type="button" className="secondary-button" onClick={() => update("distribution", actual)}>Use selected counts</button>
      </div>}
      {step === 3 && <>
        <div className="question-grid">
          <label>Duration in minutes<input type="number" min={1} step={1} value={fields.duration_minutes}
            onChange={event => update("duration_minutes", Number(event.target.value))} /></label>
          <label>Passing percentage<input type="number" min={0} max={100} step="0.01" value={fields.passing_percentage}
            onChange={event => update("passing_percentage", event.target.value)} /></label>
          <label>Maximum attempts<input type="number" min={1} step={1} value={fields.max_attempts}
            onChange={event => update("max_attempts", Number(event.target.value))} /></label>
        </div>
        <p>Availability uses your browser's local time zone.</p>
        <div className="exam-dates">
          <label>Availability start<input type="datetime-local" step={1} value={fields.starts_at} onChange={event => update("starts_at", event.target.value)} /></label>
          <label>Availability end<input type="datetime-local" step={1} value={fields.ends_at} onChange={event => update("ends_at", event.target.value)} /></label>
        </div>
        <label className="question-check"><input type="checkbox" checked={fields.randomize_questions}
          onChange={event => update("randomize_questions", event.target.checked)} /> Randomize question order</label>
        <label className="question-check"><input type="checkbox" checked={fields.randomize_options}
          onChange={event => update("randomize_options", event.target.checked)} /> Randomize answer options</label>
        <fieldset className="question-subgroup">
          <legend>Exam Integrity &amp; Proctoring</legend>
          {([
            ["require_fullscreen", "Require fullscreen before starting"],
            ["require_camera", "Require a camera permission check"],
            ["require_microphone", "Require a microphone permission check"],
            ["live_monitoring", "Show active attempts in the staff integrity monitor"],
          ] as const).map(([key, label]) => <label className="question-check" key={key}>
            <input type="checkbox" checked={fields.integrity_policy[key] ?? false}
              onChange={event => update("integrity_policy", {
                ...fields.integrity_policy, [key]: event.target.checked,
              })} /> {label}
          </label>)}
          <label className="question-check"><input type="checkbox" checked={fields.integrity_policy.detect_faces ?? false}
            onChange={event => update("integrity_policy", {
              ...fields.integrity_policy, detect_faces: event.target.checked,
              require_camera: event.target.checked || fields.integrity_policy.require_camera,
            })} /> Warn when a face is missing or more than one is visible (supported browsers)</label>
          <label className="question-check"><input type="checkbox" checked={fields.integrity_policy.detect_audio_activity ?? false}
            onChange={event => update("integrity_policy", {
              ...fields.integrity_policy, detect_audio_activity: event.target.checked,
              require_microphone: event.target.checked || fields.integrity_policy.require_microphone,
            })} /> Warn on sustained microphone activity</label>
          <label>Camera snapshot interval
            <select value={fields.integrity_policy.snapshot_interval ?? ""} onChange={event => update("integrity_policy", {
              ...fields.integrity_policy, snapshot_interval: event.target.value ? Number(event.target.value) : null,
              require_camera: Boolean(event.target.value) || fields.integrity_policy.require_camera,
            })}>
              <option value="">Disabled</option><option value="30">30 seconds</option>
              <option value="60">1 minute</option><option value="300">5 minutes</option>
            </select>
          </label>
          {fields.integrity_policy.snapshot_interval && <label>Keep snapshots for
            <select value={fields.integrity_policy.snapshot_retention_days ?? 7} onChange={event => update("integrity_policy", {
              ...fields.integrity_policy, snapshot_retention_days: Number(event.target.value),
            })}>
              {[1, 3, 7, 14, 30].map(days => <option key={days} value={days}>{days} days</option>)}
            </select>
          </label>}
          <label className="question-check"><input type="checkbox" checked={fields.integrity_policy.detect_tab_switches ?? true}
            onChange={event => update("integrity_policy", {
              ...fields.integrity_policy, detect_tab_switches: event.target.checked,
              submission_threshold: event.target.checked ? fields.integrity_policy.submission_threshold : null,
            })} /> Detect tab switches</label>
          <label className="question-check"><input type="checkbox" checked={fields.integrity_policy.detect_blur ?? true}
            disabled={fields.integrity_policy.detect_tab_switches === false}
            onChange={event => update("integrity_policy", {
              ...fields.integrity_policy, detect_blur: event.target.checked,
            })} /> Also detect when the browser window loses focus</label>
          <label>Automatic submission threshold
            <select value={fields.integrity_policy.submission_threshold ?? ""}
              disabled={fields.integrity_policy.detect_tab_switches === false}
              onChange={event => update("integrity_policy", {
                ...fields.integrity_policy, submission_threshold: event.target.value ? Number(event.target.value) : null,
              })}>
              <option value="">Disabled</option>
              {Array.from({ length: 20 }, (_, index) => index + 1).map(count =>
                <option key={count} value={count}>{count}</option>)}
            </select>
          </label>
        </fieldset>
      </>}
      {step === 4 && <>
        <div className="exam-review"><h4>{fields.title}</h4>
          <p>{fields.category} · {fields.duration_minutes} minutes · {fields.passing_percentage}% passing · {fields.max_attempts} attempts</p>
          <p>{dateLabel(fields.starts_at)} to {dateLabel(fields.ends_at)}</p>
          {fields.description && <p className="question-text">{fields.description}</p>}
          {fields.instructions && <p className="question-text">{fields.instructions}</p>}
        </div>
        <SelectedQuestions questions={questions} />
      </>}
      {step === 5 && <>
        <p>Save this configuration as a draft or publish a version when the exam is ready.</p>
        {!questions.length && <p>Add at least one question before publishing.</p>}
        <div className="question-actions">
          <button type="button" className="staff-primary" onClick={() => void save(false)}>Save as draft</button>
          {canPublish && <button type="button" className="secondary-button" disabled={!questions.length}
            onClick={() => void save(true)}>Publish exam</button>}
        </div>
      </>}
      <div className="question-actions">
        {step > 0 && <button type="button" className="secondary-button" onClick={() => { setError(""); setStep(step - 1); }}>Back</button>}
        {step < steps.length - 1 && <button type="button" className="staff-primary" onClick={next}>Next step</button>}
        <button type="button" className="secondary-button" onClick={onCancel}>Cancel</button>
      </div>
    </fieldset>
    {busy && <p role="status">Saving exam…</p>}
    {notice && <p role="status">{notice}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </section>;
}
