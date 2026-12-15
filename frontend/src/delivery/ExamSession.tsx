import { useEffect, useRef, useState } from "react";
import { Flag } from "lucide-react";
import { message, request } from "../questions/questionApi";
import { delivery, write, type Answer, type Answers, type Attempt as AttemptData } from "./deliveryApi";
import MediaIntegrity from "./MediaIntegrity";

const emptyAnswer: Answer = { value: null, review: false, revision: 0 };
export const draftKey = (id: string) => `qassess-attempt-draft:${id}`;

function restoreDraft(attempt: AttemptData) {
  try {
    const saved = JSON.parse(localStorage.getItem(draftKey(attempt.id)) ?? "{}");
    const answers: Answers = {};
    for (const question of attempt.questions ?? []) {
      const key = String(question.id);
      const answer = saved.answers?.[key];
      if (answer && Number.isInteger(answer.revision) && answer.revision > (attempt.answers?.[key]?.revision ?? 0)) {
        answers[key] = answer;
      }
    }
    return {
      answers, events: Array.isArray(saved.events) ? saved.events.slice(0, 100) as string[] : [],
      returns: Array.isArray(saved.returns) ? saved.returns.slice(0, 100) as string[] : [],
      active: typeof saved.active === "string" ? saved.active : null,
      warned: saved.warned === true,
    };
  } catch {
    return { answers: {}, events: [], returns: [], active: null, warned: false };
  }
}

export default function ExamSession({ attempt, csrf, onSubmitted }: {
  attempt: AttemptData; csrf: string; onSubmitted: (integrity: boolean) => void;
}) {
  const [draft] = useState(() => restoreDraft(attempt));
  const [answers, setAnswers] = useState<Answers>({ ...attempt.answers, ...draft.answers });
  const [index, setIndex] = useState(0);
  const [remaining, setRemaining] = useState(0);
  const [saveState, setSaveState] = useState("All changes saved");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [fullscreen, setFullscreen] = useState(() => Boolean(document.fullscreenElement));
  const [countedSwitches, setCountedSwitches] = useState(attempt.counted_tab_switches ?? 0);
  const pending = useRef<Answers>(draft.answers);
  const tabEvents = useRef(draft.events);
  const tabReturns = useRef(draft.returns);
  const activeTabEvent = useRef<string | null>(draft.active);
  const [warned, setWarned] = useState(draft.warned);
  const warnedRef = useRef(draft.warned);
  const currentAnswers = useRef(answers);
  const busy = useRef(false);
  const finished = useRef(false);
  const stopping = useRef(false);
  const expiryCheck = useRef(0);
  const deadline = useRef(performance.now() + Date.parse(attempt.deadline) - Date.parse(attempt.server_now));
  const questions = attempt.questions ?? [];
  const question = questions[index];
  const answer = answers[String(question.id)] ?? emptyAnswer;

  function applyServerTime(result: AttemptData) {
    if (result.counted_tab_switches !== undefined) {
      setCountedSwitches(previous => Math.max(previous, result.counted_tab_switches ?? 0));
    }
    deadline.current = performance.now() + Date.parse(result.deadline) - Date.parse(result.server_now);
    if (result.submitted && !finished.current) {
      finished.current = true;
      if (attempt.integrity_policy?.require_fullscreen && document.fullscreenElement) {
        void document.exitFullscreen().catch(() => {});
      }
      try { localStorage.removeItem(draftKey(attempt.id)); } catch { /* Storage may be unavailable. */ }
      onSubmitted(result.integrity_submitted === true);
    }
  }

  useEffect(() => {
    const timer = window.setInterval(() => {
      const now = performance.now();
      const left = Math.max(0, Math.ceil((deadline.current - now) / 1000));
      setRemaining(left);
      if (left === 0 && !finished.current && now >= expiryCheck.current && !busy.current) {
        expiryCheck.current = now + 2500;
        request<AttemptData>(`${delivery}attempts/${attempt.id}/`).then(applyServerTime)
          .catch(failure => setError(message(failure)));
      }
    }, 250);
    return () => window.clearInterval(timer);
  }, [attempt.id]);

  function persistDraft() {
    try {
      localStorage.setItem(draftKey(attempt.id), JSON.stringify({
        answers: currentAnswers.current, events: tabEvents.current, returns: tabReturns.current,
        active: activeTabEvent.current, warned: warnedRef.current,
      }));
    } catch { /* Backend saving remains available. */ }
  }

  async function flush() {
    if (busy.current || stopping.current || finished.current ||
        (!Object.keys(pending.current).length && !tabEvents.current.length && !tabReturns.current.length)) return;
    const batch = pending.current;
    const events = tabEvents.current;
    const returns = tabReturns.current;
    let saved = false;
    busy.current = true;
    setSaveState("Saving…");
    try {
      const result = await write<AttemptData>(`attempts/${attempt.id}/`, csrf,
        { answers: batch, tab_events: events, tab_returns: returns }, "PATCH");
      for (const key of Object.keys(batch)) {
        if (pending.current[key]?.revision === batch[key].revision) {
          const rest = { ...pending.current };
          delete rest[key];
          pending.current = rest;
        }
      }
      tabEvents.current = tabEvents.current.filter(id => !events.includes(id));
      tabReturns.current = tabReturns.current.filter(id => !returns.includes(id));
      persistDraft();
      applyServerTime(result);
      saved = true;
      setSaveState(Object.keys(pending.current).length ? "Changes pending" : "All changes saved");
      setError("");
    } catch (failure) {
      setSaveState("Changes pending");
      setError(message(failure));
    } finally {
      busy.current = false;
      if (saved && (tabEvents.current.length || tabReturns.current.length)) void flush();
    }
  }

  useEffect(() => {
    const autosave = window.setInterval(() => void flush(), 15000);
    const leave = () => {
      if (activeTabEvent.current || finished.current || stopping.current) return;
      if (tabEvents.current.length < 100 && typeof crypto.randomUUID === "function") {
        activeTabEvent.current = crypto.randomUUID();
        tabEvents.current = [...tabEvents.current, activeTabEvent.current];
      }
      warnedRef.current = true;
      setWarned(true);
      persistDraft();
      void flush();
    };
    const returnToExam = () => {
      if (document.visibilityState === "hidden" || !activeTabEvent.current || finished.current) return;
      if (tabReturns.current.length < 100) tabReturns.current = [...tabReturns.current, activeTabEvent.current];
      activeTabEvent.current = null;
      persistDraft();
      void flush();
    };
    const onVisibilityChange = () => document.visibilityState === "hidden" ? leave() : returnToExam();
    const onFullscreenChange = () => setFullscreen(Boolean(document.fullscreenElement));
    if (document.hasFocus()) returnToExam();
    void flush();
    if (attempt.integrity_policy?.detect_tab_switches !== false) {
      document.addEventListener("visibilitychange", onVisibilityChange);
      window.addEventListener("focus", returnToExam);
      if (attempt.integrity_policy?.detect_blur !== false) window.addEventListener("blur", leave);
    }
    window.addEventListener("online", flush);
    document.addEventListener("fullscreenchange", onFullscreenChange);
    return () => {
      window.clearInterval(autosave);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("blur", leave);
      window.removeEventListener("focus", returnToExam);
      window.removeEventListener("online", flush);
      document.removeEventListener("fullscreenchange", onFullscreenChange);
    };
  }, [attempt.id, csrf]);

  function change(patch: Partial<Answer>) {
    const key = String(question.id);
    const previous = currentAnswers.current[key] ?? emptyAnswer;
    const next = { ...previous, ...patch, revision: previous.revision + 1 };
    pending.current = { ...pending.current, [key]: next };
    currentAnswers.current = { ...currentAnswers.current, [key]: next };
    persistDraft();
    setAnswers(currentAnswers.current);
    setSaveState("Changes pending");
  }

  async function submit() {
    if (stopping.current || !window.confirm("Submit this assessment? Your answers will become final.")) return;
    stopping.current = true;
    setSubmitting(true);
    try {
      while (busy.current) await new Promise(resolve => window.setTimeout(resolve, 100));
      const result = await write<AttemptData>(`attempts/${attempt.id}/`, csrf, {
        answers: pending.current, tab_events: tabEvents.current, tab_returns: tabReturns.current,
      });
      applyServerTime(result);
    } catch (failure) {
      setError(message(failure));
    } finally {
      stopping.current = false;
      setSubmitting(false);
    }
  }

  function navigateQuestion(position: number) {
    void flush();
    setIndex(position);
  }

  const selected = Array.isArray(answer.value) ? answer.value : [];
  const optionInput = (id: number) => {
    const isChecked = selected.includes(id);
    change({ value: question.question_type === "single_choice" ? [id]
      : isChecked ? selected.filter(value => value !== id) : [...selected, id] });
  };

  return <section className="staff-card question-panel candidate-exam">
    <MediaIntegrity attempt={attempt} csrf={csrf} />
    <div className="candidate-exam-bar">
      <h2>{attempt.title}</h2>
      <strong aria-label="Time remaining" role="timer">
        {Math.floor(remaining / 60)}:{String(remaining % 60).padStart(2, "0")}
      </strong>
    </div>
    <p role="status">{saveState}</p>
    {warned && <p className="form-error" role="status">The exam lost focus. Stay on this page while you work.</p>}
    {attempt.integrity_policy?.submission_threshold && <p role="status">
      Counted tab switches: {countedSwitches} / {attempt.integrity_policy.submission_threshold}
    </p>}
    {attempt.integrity_policy?.require_fullscreen && !fullscreen && <button type="button" className="secondary-button" onClick={() => {
      void (async () => {
        try { await document.documentElement.requestFullscreen(); }
        catch { setError("Fullscreen could not be opened. Check your browser permissions."); }
      })();
    }}>Return to fullscreen</button>}
    {error && <p role="alert" className="form-error">{error}</p>}
    <nav className="candidate-palette" aria-label="Question palette">
      {questions.map((item, position) => {
        const state = answers[String(item.id)];
        return <button key={item.id} type="button" className="secondary-button" aria-current={position === index ? "step" : undefined}
          aria-label={`Question ${position + 1}${state?.review ? ", marked for review" : ""}`}
          data-answered={state?.value != null && state.value !== "" && (!Array.isArray(state.value) || state.value.length > 0)}
          onClick={() => navigateQuestion(position)}>{position + 1}{state?.review ? " •" : ""}</button>;
      })}
    </nav>
    <fieldset className="question-fields" disabled={submitting || remaining === 0}>
      <legend>Question {index + 1} of {questions.length} · {question.marks} marks</legend>
      <p className="question-text">{question.text}</p>
      {!!question.options.length && question.options.map(option => <label key={option.id} className="question-check">
        <input type={question.question_type === "single_choice" ? "radio" : "checkbox"} name="answer-option"
          checked={selected.includes(option.id)} onChange={() => optionInput(option.id)} /> {option.text}
      </label>)}
      {question.question_type === "true_false" && [true, false].map(value => <label key={String(value)} className="question-check">
        <input type="radio" name="answer-option" checked={answer.value === value} onChange={() => change({ value })} /> {value ? "True" : "False"}
      </label>)}
      {question.question_type === "programming" && <>
        <p>Language: {question.language}</p>
        {[["Input", question.input_description], ["Output", question.output_description], ["Constraints", question.constraints],
          ["Sample input", question.sample_input], ["Sample output", question.sample_output]].map(([label, content]) =>
          content && <div key={label}><strong>{label}</strong><pre>{content}</pre></div>,
        )}
      </>}
      {(question.question_type === "descriptive" || question.question_type === "programming") &&
        <label>{question.question_type === "programming" ? "Your code" : "Your answer"}
          <textarea maxLength={16000} rows={8} value={typeof answer.value === "string" ? answer.value : ""}
            spellCheck={question.question_type !== "programming"} onChange={event => change({ value: event.target.value })} />
        </label>}
    </fieldset>
    <div className="question-actions">
      <button className="secondary-button" disabled={index === 0} onClick={() => navigateQuestion(index - 1)}>Previous question</button>
      <button className="secondary-button" disabled={index === questions.length - 1} onClick={() => navigateQuestion(index + 1)}>Next question</button>
      <label className="candidate-review">
        <input type="checkbox" checked={answer.review} disabled={submitting || remaining === 0}
          onChange={event => change({ review: event.target.checked })} />
        <span><Flag size={16} aria-hidden="true" fill={answer.review ? "currentColor" : "none"} /> Mark for review</span>
      </label>
      <button className="staff-primary" disabled={submitting || remaining === 0} onClick={() => void submit()}>Submit assessment</button>
    </div>
  </section>;
}
