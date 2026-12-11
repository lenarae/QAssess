import { useState, type FormEvent } from "react";
import { ArrowRight, UserRound, IdCard, Mail, ShieldCheck, ChartNoAxesColumnIncreasing, Zap, ChevronDown, CheckCircle2 } from "lucide-react";
import logo from "./assets/quadrant-logo.png";

const assessments = [
  { value: "EDI", label: "EDI — Electronic Data Interchange" },
  { value: "ACE", label: "ACE — IBM App Connect Enterprise" },
  { value: "API", label: "API — API Development & Integration" },
  { value: "Fullstack", label: "Fullstack — Full Stack Development" },
  { value: "DHL", label: "DHL — DHL Technical Assessment" }
];

export default function App() {
  const [name, setName] = useState("");
  const [employeeId, setEmployeeId] = useState("");
  const [email, setEmail] = useState("");
  const [assessment, setAssessment] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState("");

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (!name.trim() || !employeeId.trim() || !email.trim() || !assessment) {
      setError("Please complete all fields and select an assessment.");
      return;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      setError("Please enter a valid email address.");
      return;
    }
    // Preview only. The API and secure exam-session creation are part of the next milestone.
    setSubmitted(true);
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
        <span className="company-label">Powered by <strong>Quadrant IT Services</strong></span>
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
            <form onSubmit={handleSubmit} noValidate>
              <div className="field">
                <label htmlFor="full-name">Full name</label>
                <div className="input-wrap">
                  <UserRound size={18} />
                  <input id="full-name" autoComplete="name" value={name} onChange={e => setName(e.target.value)} placeholder="Enter your full name" />
                </div>
              </div>
              <div className="field">
                <label htmlFor="employee-id">Employee ID</label>
                <div className="input-wrap">
                  <IdCard size={18} />
                  <input id="employee-id" autoComplete="off" value={employeeId} onChange={e => setEmployeeId(e.target.value)} placeholder="Enter your employee ID" />
                </div>
              </div>
              <div className="field">
                <label htmlFor="email">Email address</label>
                <div className="input-wrap">
                  <Mail size={18} />
                  <input id="email" type="email" autoComplete="email" value={email} onChange={e => setEmail(e.target.value)} placeholder="name@quadrant.com" />
                </div>
              </div>
              <div className="field">
                <label htmlFor="assessment">Assessment</label>
                <div className="select-wrap">
                  <select id="assessment" value={assessment} onChange={e => setAssessment(e.target.value)}>
                    <option value="">Choose an assessment</option>
                    {assessments.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
                  </select>
                  <ChevronDown size={18} aria-hidden="true" />
                </div>
              </div>
              {error && <p className="form-error" role="alert">{error}</p>}
              <button className="continue-button" type="submit">Continue <ArrowRight size={18} /></button>
              <p className="form-note">Your details will be used to identify your assessment attempt.</p>
            </form>
          </> : <div className="success-state">
            <span className="success-icon"><CheckCircle2 size={30} /></span>
            <p className="form-kicker">DETAILS VALIDATED</p>
            <h2>You're ready to continue.</h2>
            <p className="success-copy">Candidate details are validated in this preview. Secure exam-session creation will be connected in the next milestone.</p>
            <div className="summary-box">
              <span>{name}</span><strong>{assessment}</strong>
              <small>{employeeId} · {email}</small>
            </div>
            <button className="secondary-button" onClick={() => setSubmitted(false)}>Edit details</button>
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
