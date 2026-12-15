import { useState, type FormEvent } from "react";
import {
  DIFFICULTIES, LANGUAGES, QUESTION_TYPES, message, questionUrl, request,
  type Category, type Question, type QuestionFields,
} from "./questionApi";

const initialFields: QuestionFields = {
  text: "", category: "", question_type: "single_choice", marks: "1", difficulty: "medium",
  is_active: true, explanation: "", correct_boolean: null, expected_answer: "",
  evaluation_guidelines: "", evaluation_mode: "auto", language: "", input_description: "", output_description: "",
  constraints: "", sample_input: "", sample_output: "",
  options: [{ text: "", is_correct: false }, { text: "", is_correct: false }],
  test_cases: [{ input_data: "", expected_output: "" }],
};

type TextField = "explanation" | "expected_answer" | "evaluation_guidelines" | "input_description" |
  "output_description" | "constraints" | "sample_input" | "sample_output";

const programmingFields: { name: TextField; label: string; required?: boolean }[] = [
  { name: "input_description", label: "Input description", required: true },
  { name: "output_description", label: "Output description", required: true },
  { name: "constraints", label: "Constraints", required: true },
  { name: "sample_input", label: "Sample input" },
  { name: "sample_output", label: "Sample output" },
];

export default function QuestionForm({ question, categories, csrfToken, onCancel, onSaved }: {
  question: Question | null;
  categories: Category[];
  csrfToken: string;
  onCancel: () => void;
  onSaved: (question: Question) => void;
}) {
  const [fields, setFields] = useState<QuestionFields>(() => ({
    ...initialFields, ...question,
    options: question?.options.length ? question.options : initialFields.options,
    test_cases: question?.test_cases.length ? question.test_cases : initialFields.test_cases,
  }));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const mcq = fields.question_type === "single_choice" || fields.question_type === "multiple_select";
  const single = fields.question_type === "single_choice";
  const supportsManual = fields.question_type === "descriptive" || fields.question_type === "programming";

  function update<Key extends keyof QuestionFields>(key: Key, value: QuestionFields[Key]) {
    setFields(previous => ({ ...previous, [key]: value }));
  }

  function markOption(index: number, checked: boolean) {
    update("options", fields.options.map((option, position) => ({
      ...option, is_correct: position === index ? checked : !single && option.is_correct,
    })));
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    setError("");
    const { text, question_type, category, marks, difficulty, is_active, explanation } = fields;
    const payload: Partial<QuestionFields> = { text, question_type, category, marks, difficulty, is_active, explanation };
    payload.evaluation_mode = supportsManual ? fields.evaluation_mode : "auto";
    if (mcq) {
      const correct = fields.options.filter(option => option.is_correct).length;
      if (correct === 0 || (single && correct !== 1)) {
        setError(single ? "Mark exactly one correct option." : "Mark at least one correct option.");
        return;
      }
      payload.options = fields.options;
    }
    if (question_type === "true_false") payload.correct_boolean = fields.correct_boolean;
    if (question_type === "descriptive") {
      if (!fields.expected_answer.trim() && !fields.evaluation_guidelines.trim()) {
        setError("Enter an expected answer or evaluation guidelines.");
        return;
      }
      payload.expected_answer = fields.expected_answer;
      payload.evaluation_guidelines = fields.evaluation_guidelines;
    }
    if (question_type === "programming") {
      payload.language = fields.language;
      for (const { name } of programmingFields) payload[name] = fields[name];
      payload.test_cases = fields.test_cases;
    }
    setSaving(true);
    try {
      const saved = await request<Question>(question ? `${questionUrl}${question.id}/` : questionUrl, {
        method: question ? "PUT" : "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify(payload),
      });
      onSaved(saved);
    } catch (failure) {
      setError(message(failure));
    } finally {
      setSaving(false);
    }
  }

  function textArea(name: TextField, label: string, required = false) {
    return <label key={name}>{label}<textarea required={required} maxLength={8000}
      value={fields[name]} onChange={event => update(name, event.target.value)} /></label>;
  }

  return (
    <section className="staff-card question-panel" aria-labelledby="editor-heading">
      <h2 id="editor-heading">{question ? "Edit question" : "Create question"}</h2>
      <form onSubmit={save} aria-busy={saving}>
        <fieldset disabled={saving} className="question-fields">
          <div className="question-grid">
            <label>Category<select required value={fields.category} onChange={event => update("category", event.target.value)}>
              <option value="">Choose a category</option>
              {categories.map(category => <option key={category.code} value={category.code}>{category.code}</option>)}
            </select></label>
            <label>Question type<select value={fields.question_type} onChange={event => {
              const type = event.target.value as QuestionFields["question_type"];
              setFields(previous => ({ ...previous, question_type: type,
                options: type === "single_choice" && previous.options.filter(option => option.is_correct).length > 1
                  ? previous.options.map(option => ({ ...option, is_correct: false })) : previous.options }));
            }}>{Object.entries(QUESTION_TYPES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
            <label>Difficulty<select value={fields.difficulty} onChange={event => update("difficulty", event.target.value as QuestionFields["difficulty"])}>
              {Object.entries(DIFFICULTIES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select></label>
            <label>Marks<input type="number" min="0.01" max="99999.99" step="0.01" required value={fields.marks}
              onChange={event => update("marks", event.target.value)} /></label>
          </div>
          {supportsManual && <label>Evaluation mode
            <select value={fields.evaluation_mode} onChange={event =>
              update("evaluation_mode", event.target.value as QuestionFields["evaluation_mode"])
            }>
              <option value="auto">Automatic with staff review when unavailable</option>
              <option value="manual">Manual</option>
            </select>
          </label>}
          <label>{fields.question_type === "programming" ? "Problem statement" : "Question text"}
            <textarea rows={5} required maxLength={8000} value={fields.text} onChange={event => update("text", event.target.value)} />
          </label>
          {mcq && <fieldset className="question-subgroup">
            <legend>Answer options</legend>
            <p>{single ? "Mark one correct option." : "Mark all correct options."}</p>
            {fields.options.map((option, index) => <div className="question-option" key={index}>
              <label className="question-check"><input name={single ? "correct-option" : undefined}
                type={single ? "radio" : "checkbox"} checked={option.is_correct}
                onChange={event => markOption(index, event.target.checked)} /> Correct</label>
              <label>Option {index + 1}<input required maxLength={1000} value={option.text} onChange={event =>
                update("options", fields.options.map((item, position) => position === index ? { ...item, text: event.target.value } : item))
              } /></label>
              <button type="button" className="secondary-button" disabled={fields.options.length <= 2}
                aria-label={`Remove option ${index + 1}`}
                onClick={() => update("options", fields.options.filter((_, position) => position !== index))}>Remove</button>
            </div>)}
            <button type="button" className="secondary-button" disabled={fields.options.length >= 30}
              onClick={() => update("options", [...fields.options, { text: "", is_correct: false }])}>Add option</button>
          </fieldset>}
          {fields.question_type === "true_false" && <label>Correct answer
            <select required value={fields.correct_boolean === null ? "" : String(fields.correct_boolean)}
              onChange={event => update("correct_boolean", event.target.value === "" ? null : event.target.value === "true")}>
              <option value="">Select an answer</option><option value="true">True</option><option value="false">False</option>
            </select></label>}
          {fields.question_type === "descriptive" && <>
            {textArea("expected_answer", "Expected answer")}
            {textArea("evaluation_guidelines", "Evaluation guidelines")}
          </>}
          {fields.question_type === "programming" && <>
            <label>Programming language<select required value={fields.language}
              onChange={event => update("language", event.target.value as QuestionFields["language"])}>
              <option value="">Choose a language</option>
              {Object.entries(LANGUAGES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select></label>
            {programmingFields.map(({ name, label, required }) => textArea(name, label, required))}
            <fieldset className="question-subgroup">
              <legend>Test cases</legend>
              <p>Inputs and expected outputs are stored as written, including whitespace.</p>
              {fields.test_cases.map((testCase, index) => <fieldset className="question-subgroup" key={index}>
                <legend>Test case {index + 1}</legend>
                {(["input_data", "expected_output"] as const).map(key => <label key={key}>
                  {key === "input_data" ? "Input" : "Expected output"}<textarea maxLength={8000}
                    value={testCase[key]} onChange={event => update("test_cases", fields.test_cases.map((item, position) =>
                      position === index ? { ...item, [key]: event.target.value } : item))} />
                </label>)}
                <button type="button" className="secondary-button" disabled={fields.test_cases.length <= 1}
                  onClick={() => update("test_cases", fields.test_cases.filter((_, position) => position !== index))}>Remove test case</button>
              </fieldset>)}
              <button type="button" className="secondary-button" disabled={fields.test_cases.length >= 30}
                onClick={() => update("test_cases", [...fields.test_cases, { input_data: "", expected_output: "" }])}>Add test case</button>
            </fieldset>
          </>}
          {textArea("explanation", "Explanation (optional)")}
          <label className="question-check"><input type="checkbox" checked={fields.is_active}
            onChange={event => update("is_active", event.target.checked)} /> Active</label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <div className="question-actions">
            <button className="staff-primary" type="submit">{saving ? "Saving…" : "Save question"}</button>
            <button className="secondary-button" type="button" onClick={onCancel}>Cancel</button>
          </div>
        </fieldset>
      </form>
    </section>
  );
}
