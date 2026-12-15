import { useEffect, useRef, useState, type FormEvent } from "react";
import logo from "../assets/quadrant-logo.png";
import { message, request, type Category } from "../questions/questionApi";
import { dateLabel } from "../exams/examApi";
import ExamSession, { draftKey } from "./ExamSession";
import { hasFaceDetection } from "./MediaIntegrity";
import { delivery, write, type Assessment, type Attempt, type Catalogue } from "./deliveryApi";
import "../questions/questionBank.css";
import "./delivery.css";

type Session = { csrf_token: string; verified: boolean; invited: boolean };
type Challenge = { challenge: string; delivery: "email" | "staff" };

export default function CandidateDelivery() {
  const [session, setSession] = useState<Session | null>(null);
  const [categories, setCategories] = useState<Category[]>([]);
  const [invited, setInvited] = useState(window.location.pathname.startsWith("/invite"));
  const [challenge, setChallenge] = useState<Challenge | null>(null);
  const [catalogue, setCatalogue] = useState<Catalogue | null>(null);
  const [selected, setSelected] = useState<Assessment | null>(null);
  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const [submitted, setSubmitted] = useState(false);
  const [integritySubmitted, setIntegritySubmitted] = useState(false);
  const [checkedDevicesFor, setCheckedDevicesFor] = useState<number | null>(null);
  const [consentedVersion, setConsentedVersion] = useState<number | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [blocked, setBlocked] = useState(false);
  const bootstrap = useRef<Promise<void> | null>(null);
  const startKey = useRef("");

  async function loadCatalogue() {
    const result = await request<Catalogue>(delivery + "catalogue/");
    setCatalogue(result);
    if (result.active_attempt) await resume(result.active_attempt);
  }

  async function resume(id: string) {
    const result = await request<Attempt>(`${delivery}attempts/${id}/`);
    if (result.submitted) {
      try { localStorage.removeItem(draftKey(id)); } catch { /* Storage may be unavailable. */ }
      setIntegritySubmitted(result.integrity_submitted === true);
      setSubmitted(true);
      setAttempt(null);
    } else {
      setAttempt(result);
    }
  }

  useEffect(() => {
    document.title = "Candidate assessment | QAssess";
    if (bootstrap.current) return;
    const raw = window.location.hash.slice(1);
    if (raw && invited) window.history.replaceState(null, "", window.location.pathname);
    bootstrap.current = (async () => {
      try {
        let info = await request<Session>(delivery + "session/");
        if (raw && invited) {
          await write("invitation/exchange/", info.csrf_token, { token: raw });
          info = { ...info, verified: false, invited: true };
        } else if (!invited && info.invited) {
          await write("session/end/", info.csrf_token);
          info = { ...info, invited: false, verified: false };
        }
        if (invited && !info.invited) {
          setBlocked(true);
          setError("Open the original invitation link to continue.");
          return;
        }
        setSession(info);
        setInvited(info.invited || invited);
        if (info.verified) {
          const last = sessionStorage.getItem("qassess-last-attempt");
          if (last) {
            try { await resume(last); return; } catch { sessionStorage.removeItem("qassess-last-attempt"); }
          }
          await loadCatalogue();
        } else if (!invited) {
          setCategories(await request<Category[]>("/api/categories/"));
        }
      } catch (failure) {
        setError(message(failure));
        if (invited && raw) setBlocked(true);
      } finally {
        setBusy(false);
      }
    })();
  }, []);

  async function verifyForm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !session) return;
    const data = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError("");
    try {
      if (!invited) {
        await write("session/open/", session.csrf_token, data);
        setSession({ ...session, verified: true });
        await loadCatalogue();
      } else if (challenge) {
        await write("verification/confirm/", session.csrf_token, { challenge: challenge.challenge, code: data.code });
        setSession({ ...session, verified: true });
        await loadCatalogue();
      } else {
        setChallenge(await write<Challenge>("verification/request/", session.csrf_token, data));
      }
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  const requiresCamera = selected?.integrity_policy?.require_camera === true;
  const requiresMicrophone = selected?.integrity_policy?.require_microphone === true;
  const needsDeviceCheck = (requiresCamera || requiresMicrophone) && checkedDevicesFor !== selected?.version_id;
  const usesMonitoring = Boolean(selected?.integrity_policy?.detect_faces ||
    selected?.integrity_policy?.detect_audio_activity || selected?.integrity_policy?.snapshot_interval);
  const needsConsent = usesMonitoring && consentedVersion !== selected?.version_id;

  async function checkDevices() {
    if (!selected || busy || needsConsent) return;
    setBusy(true);
    setError("");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: requiresCamera, audio: requiresMicrophone });
      stream.getTracks().forEach(track => track.stop());
      setCheckedDevicesFor(selected.version_id);
    } catch {
      setError("The required device check failed. Connect the device, allow browser access, and try again.");
    } finally {
      setBusy(false);
    }
  }

  async function start() {
    if (!selected || !session || busy || needsDeviceCheck || needsConsent) return;
    setBusy(true);
    setError("");
    startKey.current ||= crypto.randomUUID();
    let enteredFullscreen = false;
    try {
      if (selected.integrity_policy?.require_fullscreen && !document.fullscreenElement) {
        try {
          await document.documentElement.requestFullscreen();
          enteredFullscreen = true;
        } catch {
          setError("Fullscreen is required to start. Allow fullscreen in your browser and try again.");
          return;
        }
      }
      const record = await write<Attempt>(`exams/${selected.exam_id}/start/`, session.csrf_token, {
        version_id: selected.version_id, start_key: startKey.current,
      });
      sessionStorage.setItem("qassess-last-attempt", record.id);
      if (record.submitted) {
        if (enteredFullscreen && document.fullscreenElement) void document.exitFullscreen().catch(() => {});
        setIntegritySubmitted(record.integrity_submitted === true);
        setSubmitted(true);
      }
      else setAttempt(record);
    } catch (failure) {
      if (enteredFullscreen && document.fullscreenElement) void document.exitFullscreen().catch(() => {});
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  async function backToCatalogue() {
    sessionStorage.removeItem("qassess-last-attempt");
    setSubmitted(false);
    setIntegritySubmitted(false);
    setAttempt(null);
    setSelected(null);
    setError("");
    startKey.current = "";
    try { await loadCatalogue(); } catch (failure) { setError(message(failure)); }
  }

  return <main className="page-shell">
    <header className="topbar"><a className="brand" href="/">
      <img className="brand-mark" src={logo} alt="" />
      <span className="brand-copy"><strong>QAssess</strong><small>Quadrant Assessment System</small></span>
    </a></header>
    <div className="staff-content question-bank delivery-content">
      <h1>{invited ? "Invited assessment" : "Open assessments"}</h1>
      {error && <p className="form-error" role="alert">{error}</p>}
      {busy && !attempt && <p role="status">Loading…</p>}
      {blocked && <a href="/" className="staff-admin-link">Return to QAssess</a>}
      {!busy && !blocked && !session && <button className="secondary-button" onClick={() => window.location.reload()}>Reload assessment</button>}
      {!blocked && session && !session.verified && <section className="staff-card question-panel">
        <h2>{challenge ? "Verify your identity" : "Candidate details"}</h2>
        <form className="question-fields" onSubmit={verifyForm}>
          {challenge ? <>
            <p>{challenge.delivery === "email"
              ? "Check your email for the verification code."
              : "Ask authorized staff to verify your identity and share your code separately."}</p>
            <p>Request reference: <code>{challenge.challenge}</code></p>
            <label>Verification code<input name="code" required pattern="[0-9]{8}" maxLength={8}
              inputMode="numeric" autoComplete="one-time-code" /></label>
          </> : <>
            <label>Full name<input name="name" maxLength={150} required autoComplete="name" /></label>
            <label>Employee ID<input name="employee_id" maxLength={64} required /></label>
            <label>Email address<input name="email" type="email" maxLength={254} required autoComplete="email" /></label>
            {!invited && <label>Category<select name="category" required defaultValue="">
              <option value="">Choose a category</option>
              {categories.map(item => <option key={item.code} value={item.code}>{item.label}</option>)}
            </select></label>}
          </>}
          <div className="question-actions">
            <button className="staff-primary" disabled={busy || (!invited && !challenge && !categories.length)}>
              {!invited ? "Continue to assessments" : challenge ? "Verify code" : "Request verification"}
            </button>
            {challenge && <button type="button" className="secondary-button" disabled={busy}
              onClick={() => { setChallenge(null); setError(""); }}>Request a new code</button>}
          </div>
        </form>
      </section>}
      {session?.verified && !selected && !attempt && !submitted && catalogue && <section className="staff-card question-panel">
        <h2>Available assessments</h2>
        {!catalogue.exams.length && <p>No assessments are currently available.</p>}
        <ul className="exam-question-list">{catalogue.exams.map(exam => <li key={exam.exam_id}>
          <div><strong>{exam.title}</strong><span>{exam.duration_minutes} minutes · Until {dateLabel(exam.ends_at)}</span></div>
          <button className="secondary-button" onClick={() => { setSelected(exam); setError(""); startKey.current = ""; }}>View instructions</button>
        </li>)}</ul>
      </section>}
      {selected && !attempt && !submitted && <section className="staff-card question-panel">
        <h2>{selected.title}</h2>
        <p>{selected.duration_minutes} minutes</p>
        {selected.description && <p className="question-text">{selected.description}</p>}
        <h3>Instructions</h3><p className="question-text">{selected.instructions || "No additional instructions."}</p>
        <p>{selected.integrity_policy?.require_fullscreen
          ? "Starting opens fullscreen before the assessment timer begins."
          : "The assessment timer begins when you start."}</p>
        {selected.integrity_policy?.live_monitoring && <p>
          Authorized staff can see that your attempt is active and review reported focus changes.
        </p>}
        {(requiresCamera || requiresMicrophone) && <>
          <p>This assessment requires a {requiresCamera && requiresMicrophone ? "camera and microphone"
            : requiresCamera ? "camera" : "microphone"} check. The check creates no recording.</p>
          {selected.integrity_policy?.detect_faces && <p>The camera is checked locally for missing or multiple faces during the exam.</p>}
          {selected.integrity_policy?.detect_faces && !hasFaceDetection() && <p role="status">
            Face warnings are unavailable in this browser. The camera check and any enabled snapshots can still run.
          </p>}
          {selected.integrity_policy?.detect_audio_activity && <p>The browser checks microphone levels during the exam. Audio is never uploaded.</p>}
          {selected.integrity_policy?.snapshot_interval && <p>
            Camera snapshots are sent every {selected.integrity_policy.snapshot_interval} seconds during the exam.
            Authorized staff can view them for up to {selected.integrity_policy.snapshot_retention_days ?? 7} days.
          </p>}
          {usesMonitoring && <label className="question-check"><input type="checkbox"
            checked={!needsConsent} disabled={busy}
            onChange={event => setConsentedVersion(event.target.checked ? selected.version_id : null)} />
            I consent to the device monitoring described above.
          </label>}
          {needsDeviceCheck
            ? <button type="button" className="secondary-button" disabled={busy || needsConsent} onClick={() => void checkDevices()}>
                Check devices
              </button>
            : <p role="status">Device check passed.</p>}
        </>}
        {selected.integrity_policy?.submission_threshold && <p>
          The assessment will submit automatically after {selected.integrity_policy.submission_threshold} counted
          tab or window switches. Stay on the assessment page while you work.
        </p>}
        {!selected.can_start && <p>The attempt limit has been reached.</p>}
        <div className="question-actions">
          <button className="staff-primary" disabled={busy || !selected.can_start || needsDeviceCheck || needsConsent}
            onClick={() => void start()}>Start assessment</button>
          <button className="secondary-button" disabled={busy} onClick={() => { setSelected(null); setError(""); }}>Back to assessments</button>
        </div>
      </section>}
      {attempt && session && !submitted && <ExamSession key={attempt.id} attempt={attempt} csrf={session.csrf_token}
        onSubmitted={integrity => { setIntegritySubmitted(integrity); setSubmitted(true); setAttempt(null); }} />}
      {submitted && <section className="staff-card question-panel"><h2>Assessment submitted</h2>
        <p>{integritySubmitted ? "The assessment was submitted after reaching its tab-switch limit." : "Your submission has been recorded."}</p>
        <button className="secondary-button" onClick={() => void backToCatalogue()}>Back to assessments</button>
      </section>}
    </div>
  </main>;
}
