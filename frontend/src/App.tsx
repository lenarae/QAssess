import { useEffect, useState, type FormEvent } from "react";
import { ArrowRight, UserRound, IdCard, Mail, ShieldCheck, ChartNoAxesColumnIncreasing, Zap, ChevronDown, CheckCircle2 } from "lucide-react";
import logo from "./assets/quadrant-logo.png";

type Category = { code: string; label: string };

const fieldLabels: Record<string, string> = {
  name: "Full name",
  employee_id: "Employee ID",
  email: "Email address",
  category: "Assessment",
};

export default function App() {
  const [name, setName] = useState("");
  const [employeeId, setEmployeeId] = useState("");
  const [email, setEmail] = useState("");
  const [assessment, setAssessment] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [categories, setCategories] = useState<Category[]>([]);
  const [categoryError, setCategoryError] = useState("");
  const [categoryRequest, setCategoryRequest] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/categories/", { signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error("Category request failed");
        const options: Category[] = await response.json();
        if (!controller.signal.aborted) {
          setCategories(options);
          if (!options.length) setCategoryError("No assessments are currently available.");
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setCategoryError("Assessments could not be loaded. Please try again.");
        }
      });
    return () => controller.abort();
  }, [categoryRequest]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting || !categories.length) return;
    setError("");
    if (!name.trim() || !employeeId.trim() || !email.trim() || !assessment) {
      setError("Please complete all fields and select an assessment.");
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError("Please enter a valid email address.");
      return;
    }
    setSubmitting(true);
    const details = {
      name: name.trim(),
      employee_id: employeeId.trim(),
      email: email.trim(),
      category: assessment,
    };

    try {
      const response = await fetch("/api/candidates/register/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(details),
      });

      if (response.status === 400) {
        const errors: Record<string, string[]> = await response.json();
        const messages = Object.entries(fieldLabels).flatMap(([key, label]) =>
          Array.isArray(errors[key]) ? errors[key].map(message => `${label}: ${message}`) : [],
        );
        setError(messages.join(" ") || "Please check your registration details.");
        return;
      }
      if (response.status === 429) {
        setError("Too many registration requests. Please try again later.");
        return;
      }
      if (!response.ok) throw new Error("Registration request failed");
      setName("");
      setEmployeeId("");
      setEmail("");
      setAssessment("");
      setSubmitted(true);
    } catch {
      setError("Registration could not be sent. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="page-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="QAssess home">
          <img className="brand-mark" src={logo} alt="" />
          <span className="brand-copy">
            <strong>QAssess</strong>
            <small>Quadrant Assessment System</small>
          </span>
        </a>
        <div className="header-links">
          <span className="company-label">Powered by <strong>Quadrant IT Services</strong></span>
          <a href="/assessment/">Take an assessment</a>
          <a href="/admin/">Staff portal</a>
        </div>
      </header>

      <section className="content-grid">
        <aside className="intro-panel">
          <div className="intro-copy">
            <p className="eyebrow">TECHNICAL ASSESSMENTS</p>
            <h1>Assess Skills.<br /><span>Measure Excellence.</span></h1>
            <p className="intro-description">
              A focused way to evaluate technical knowledge and professional capabilities.
            </p>
          </div>
          <div className="feature-row">
            <div className="feature">
              <span className="feature-icon"><ShieldCheck size={19} /></span>
              <span><strong>Secure</strong><small>Assessment process</small></span>
            </div>
            <div className="feature">
              <span className="feature-icon"><ChartNoAxesColumnIncreasing size={19} /></span>
              <span><strong>Insightful</strong><small>Performance reports</small></span>
            </div>
            <div className="feature">
              <span className="feature-icon"><Zap size={19} /></span>
              <span><strong>Efficient</strong><small>Simple experience</small></span>
            </div>
          </div>
          <div className="visual-accent" aria-hidden="true">
            <div className="accent-orbit orbit-one" />
            <div className="accent-orbit orbit-two" />
            <div className="accent-core"><img src={logo} alt="" /></div>
          </div>
          <p className="intro-footnote">YOUR SKILLS. OUR FOCUS.</p>
        </aside>

        <section className="form-card" aria-labelledby="form-title">
          {!submitted ? <>
            <div className="form-heading">
              <span className="form-kicker">CANDIDATE PORTAL</span>
              <h2 id="form-title">Welcome to QAssess</h2>
              <p>Enter your details to get started.</p>
            </div>
          <form onSubmit={handleSubmit} noValidate aria-busy={submitting}>
            <fieldset disabled={submitting}>
              <div className="field">
                <label htmlFor="full-name">Full name</label>
                <div className="input-wrap">
                  <UserRound size={18} />
                  <input id="full-name" autoComplete="name" required maxLength={150} value={name} onChange={e => setName(e.target.value)} placeholder="Enter your full name" />
                </div>
              </div>
              <div className="field">
                <label htmlFor="employee-id">Employee ID</label>
                <div className="input-wrap">
                  <IdCard size={18} />
                  <input id="employee-id" autoComplete="off" required maxLength={64} value={employeeId} onChange={e => setEmployeeId(e.target.value)} placeholder="Enter your employee ID" />
                </div>
              </div>
              <div className="field">
                <label htmlFor="email">Email address</label>
                <div className="input-wrap">
                  <Mail size={18} />
                  <input id="email" type="email" autoComplete="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)} placeholder="name@quadrant.com" />
                </div>
              </div>
              <div className="field">
                <label htmlFor="assessment">Assessment</label>
                <div className="select-wrap">
                  <select id="assessment" value={assessment} required disabled={!categories.length} onChange={e => setAssessment(e.target.value)}>
                    <option value="">{categories.length ? "Choose an assessment" : categoryError ? "Assessments unavailable" : "Loading assessments…"}</option>
                    {categories.map(item => <option key={item.code} value={item.code}>{item.label}</option>)}
                  </select>
                  <ChevronDown size={18} aria-hidden="true" />
                </div>
              </div>
              {categoryError && <div>
                <p className="form-error" role="alert">{categoryError}</p>
                <button className="secondary-button" type="button" onClick={() => {
                  setCategoryError("");
                  setCategoryRequest(request => request + 1);
                }}>Retry</button>
              </div>}
              {error && <p className="form-error" role="alert">{error}</p>}
              <button className="continue-button" type="submit" disabled={!categories.length}>{submitting ? "Sending…" : "Continue"} <ArrowRight size={18} /></button>
              <p className="form-note">Your details will be used to identify your assessment attempt.</p>
            </fieldset>
            </form>
          </> : <div className="success-state">
            <span className="success-icon"><CheckCircle2 size={30} /></span>
              <h2 id="form-title" role="status">Registration received</h2>
              <p className="success-copy">You can close this page.</p>
          </div>}
        </section>
      </section>

      <footer className="footer">
        <span>© {new Date().getFullYear()} Quadrant IT Services</span>
        <span>QAssess <i /> Assess Skills. Measure Excellence.</span>
      </footer>
    </main>
  );
}
