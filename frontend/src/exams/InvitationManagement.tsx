import { useEffect, useState, type FormEvent } from "react";
import { message, request } from "../questions/questionApi";
import { dateLabel, type Page } from "./examApi";

export type InvitationPermissions = Record<"view" | "add" | "change", boolean>;
type Invitation = {
  id: number; email: string; exam: number; version: number; status: string; attempts_used: number;
  max_attempts: number; expires_at: string; delivery_state: string; link?: string;
};
type Challenge = { id: string; employee_id: string; email: string; expires_at: string; invitation: number | null };
const url = "/api/staff/invitations/";

export default function InvitationManagement({ csrf, permissions, canViewCandidates }: {
  csrf: string; permissions: InvitationPermissions; canViewCandidates: boolean;
}) {
  const examParam = new URLSearchParams(window.location.search).get("exam");
  const [invitations, setInvitations] = useState<Page<Invitation> | null>(null);
  const [challenges, setChallenges] = useState<Page<Challenge> | null>(null);
  const [page, setPage] = useState(1);
  const [codePage, setCodePage] = useState(1);
  const [reload, setReload] = useState(0);
  const [enabled, setEnabled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [links, setLinks] = useState<Record<number, string>>({});
  const [issuedCode, setIssuedCode] = useState<{ code: string; expires_at: string; invitation: number | null }>();
  const [examSearch, setExamSearch] = useState("");
  const [selectedExam, setSelectedExam] = useState(examParam ?? "");
  const [examChoices, setExamChoices] = useState<{ id: number; title: string; category__code: string }[]>([]);
  const [candidateSearch, setCandidateSearch] = useState("");
  const [candidateChoices, setCandidateChoices] = useState<{ id: number; name: string; employee_id: string; email: string }[]>([]);
  const [recipient, setRecipient] = useState("");
  const [selectedCandidate, setSelectedCandidate] = useState("");
  const [latestInvite, setLatestInvite] = useState<Invitation>();
  const [bundleText, setBundleText] = useState("");

  useEffect(() => {
    if (!permissions.add) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      request<typeof examChoices>(`${url}eligible-exams/?${new URLSearchParams({ search: examSearch })}`, { signal: controller.signal })
        .then(setExamChoices).catch(failure => { if (!controller.signal.aborted) setError(message(failure)); });
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [permissions.add, examSearch]);

  useEffect(() => {
    if (!permissions.add || !canViewCandidates || !candidateSearch.trim()) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      request<{ results: typeof candidateChoices }>(`/api/staff/candidates/?${new URLSearchParams({ search: candidateSearch })}`,
        { signal: controller.signal }).then(data => setCandidateChoices(data.results))
        .catch(failure => { if (!controller.signal.aborted) setError(message(failure)); });
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [permissions.add, canViewCandidates, candidateSearch]);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ page: String(page) });
    if (examParam) params.set("exam", examParam);
    const options = { signal: controller.signal };
    const tasks = [
      request<{ email_enabled: boolean }>(url + "settings/", options).then(data => {
        if (!controller.signal.aborted) setEnabled(data.email_enabled);
      }),
    ];
    if (permissions.view) tasks.push(request<Page<Invitation>>(`${url}?${params}`, options).then(data => {
      if (!controller.signal.aborted) setInvitations(data);
    }));
    if (permissions.change) tasks.push(request<Page<Challenge>>(`${url}challenges/?page=${codePage}`, options).then(data => {
      if (!controller.signal.aborted) setChallenges(data);
    }));
    void Promise.all(tasks).catch(failure => { if (!controller.signal.aborted) setError(message(failure)); });
    return () => controller.abort();
  }, [permissions.view, permissions.change, page, codePage, reload, examParam]);

  function perform<T>(path: string, data: object = {}) {
    return request<T>(url + path, {
      method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": csrf }, body: JSON.stringify(data),
    });
  }

  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const invitation = await perform<Invitation>("", {
        exam: Number(values.get("exam")), email: values.get("email"),
        candidate: values.get("candidate") ? Number(values.get("candidate")) : null,
        expires_at: new Date(String(values.get("expires_at"))).toISOString(), max_attempts: Number(values.get("max_attempts")),
      });
      if (invitation.link) setLinks(previous => ({ ...previous, [invitation.id]: invitation.link! }));
      setLatestInvite(invitation);
      setPage(1);
      setNotice("Invitation created. Copy the link from this page.");
      setReload(value => value + 1);
      form.reset();
      setRecipient("");
      setSelectedExam(examParam ?? "");
      setSelectedCandidate("");
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }

  async function action(invitation: Invitation, name: "reissue" | "resend" | "revoke") {
    if (busy || !window.confirm(`${name[0].toUpperCase() + name.slice(1)} this invitation?`)) return;
    let expiry: string | null = null;
    if (name === "reissue" && invitation.status === "expired") {
      expiry = window.prompt("Enter a future expiry, including its offset (for example 2027-01-15T15:00:00+05:30).");
      if (!expiry) return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await perform<Invitation>(`${invitation.id}/${name}/`, expiry ? { expires_at: expiry } : {});
      if (latestInvite?.id === invitation.id) setLatestInvite(undefined);
      setBundleText("");
      if (issuedCode?.invitation === invitation.id) setIssuedCode(undefined);
      setLinks(previous => {
        const next = { ...previous };
        if (result.link) next[invitation.id] = result.link;
        else delete next[invitation.id];
        return next;
      });
      setNotice(name === "resend" ? (result.delivery_state === "failed" ? "Email failed. Copy the new link." : "Email was accepted by the mail server. Delivery is unconfirmed.")
        : name === "revoke" ? "Invitation revoked." : "New link issued. The previous link is invalid.");
      setReload(value => value + 1);
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }

  async function issue(challenge: Challenge) {
    if (busy || !window.confirm(`Confirm you independently verified ${challenge.email}.`)) return;
    setBusy(true);
    setIssuedCode(undefined);
    setError("");
    try {
      const result = await perform<{ code: string; expires_at: string }>(`challenges/${challenge.id}/issue/`, { identity_checked: true });
      setIssuedCode({ ...result, invitation: challenge.invitation });
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }

  async function copy(value: string) {
    try { await navigator.clipboard.writeText(value); setNotice("Copied."); }
    catch { setNotice("Clipboard unavailable. Select and copy the link manually."); }
  }

  async function copyBundle(invitation: Invitation) {
    if (busy || !window.confirm(`Confirm you independently verified ${invitation.email}. This issues a fresh link and invalidates the previous link.`)) return;
    setBusy(true);
    setError("");
    setBundleText("");
    try {
      const bundle = await perform<{ title: string; category: string; link: string; code: string; expires_at: string }>(
        `${invitation.id}/bundle/`, { identity_checked: true },
      );
      setLinks(previous => ({ ...previous, [invitation.id]: bundle.link }));
      setIssuedCode(undefined);
      const payload = `${bundle.title} (${bundle.category})\n${bundle.link}\nVerification code: ${bundle.code}\nExpires: ${dateLabel(bundle.expires_at)}`;
      try {
        await navigator.clipboard.writeText(payload);
        setNotice("Invitation link and code copied.");
      } catch {
        setBundleText(payload);
        setNotice("Clipboard access is unavailable. Copy the invitation message below.");
      }
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  return <div className="question-bank">
    {error && <p role="alert" className="form-error">{error}</p>}
    {notice && <p role="status" className="question-notice">{notice}</p>}
    {bundleText && <label>Invitation message<textarea readOnly value={bundleText} rows={4} onFocus={event => event.target.select()} /></label>}
    {latestInvite && permissions.change && <div className="staff-card question-actions">
      <span>Invitation created for {latestInvite.email}</span>
      <button type="button" className="staff-primary" disabled={busy} onClick={() => void copyBundle(latestInvite)}>Copy Invite + Code</button>
    </div>}
    {invitations && <section className="question-grid staff-metrics" aria-label="Invitation totals">
      <div className="staff-card question-summary-card"><strong>Total invitations</strong><span>{invitations.count}</span></div>
      {challenges && <div className="staff-card question-summary-card" data-tone="warning">
        <strong>Pending verification requests</strong><span>{challenges.count}</span>
      </div>}
      <div className="staff-card question-summary-card"><strong>Invitation method</strong>
        <span>{enabled ? "Email and links" : "Shareable links"}</span>
      </div>
    </section>}
    {permissions.add && <section className="staff-card question-panel">
      <h2>Issue assessment invitation</h2>
      <p>{enabled ? "Email delivery is configured. Mail server acceptance is shown as unconfirmed delivery." : "Share the link so the recipient can request a verification code."}</p>
      <form className="question-fields" onSubmit={add}>
        <div className="question-grid invitation-form-grid">
          <label>Search published exams<input type="search" value={examSearch} onChange={e => setExamSearch(e.target.value)} /></label>
          <label>Exam<select name="exam" required value={selectedExam} onChange={event => setSelectedExam(event.target.value)}>
            <option value="">Choose an exam</option>
            {examChoices.map(exam => <option key={exam.id} value={exam.id}>{exam.title} ({exam.category__code})</option>)}
          </select></label>
          {canViewCandidates && <>
            <label>Search registered candidates<input type="search" value={candidateSearch}
              onChange={e => { setCandidateChoices([]); setSelectedCandidate(""); setCandidateSearch(e.target.value); }} /></label>
            <label>Registered candidate (optional)<select name="candidate" value={selectedCandidate} onChange={event => {
              setSelectedCandidate(event.target.value);
              const match = candidateChoices.find(item => item.id === Number(event.target.value));
              if (match) setRecipient(match.email);
            }}><option value="">Enter recipient email</option>
              {candidateChoices.map(candidate => <option key={candidate.id} value={candidate.id}>
                {candidate.name} ({candidate.employee_id})
              </option>)}</select></label>
          </>}
          <label>Recipient email<input type="email" name="email" required maxLength={254} value={recipient}
            onChange={e => setRecipient(e.target.value)} /></label>
          <label>Expiry<input type="datetime-local" name="expires_at" required /></label>
          <label>Maximum attempts<input type="number" name="max_attempts" min="1" required defaultValue="1" /></label>
        </div>
        <div><button className="staff-primary" disabled={busy}>Generate invitation link</button></div>
      </form>
      {!permissions.view && Object.entries(links).map(([id, link]) => <div key={id} className="question-actions">
        <input aria-label="Invitation link" readOnly value={link} />
        <button className="secondary-button" onClick={() => void copy(link)}>Copy link</button>
      </div>)}
    </section>}
    {permissions.view && <section className="staff-card question-panel"><h2>Invitations</h2>
      {!invitations && <p role="status">Loading invitations…</p>}
      {invitations && !invitations.count && <p>No invitations found.</p>}
      {invitations && invitations.results.length > 0 && <div className="question-table-wrap">
        <table className="question-table">
          <thead><tr>{["Recipient", "Exam", "Expires", "Attempts", "Status", "Actions"].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
          <tbody>{invitations.results.map(invitation => <tr key={invitation.id}>
            <td>{invitation.email}
              {links[invitation.id] && <div className="question-actions">
                <input aria-label="Invitation link" readOnly value={links[invitation.id]} />
                <button className="secondary-button" onClick={() => void copy(links[invitation.id])}>Copy link</button>
              </div>}
            </td>
            <td>{invitation.exam} / v{invitation.version}</td>
            <td><time dateTime={invitation.expires_at}>{dateLabel(invitation.expires_at)}</time></td>
            <td>{invitation.attempts_used} / {invitation.max_attempts}</td>
            <td><span className="staff-status" data-tone={invitation.status === "completed" ? "positive" : invitation.status === "pending" ? "warning" : "neutral"}>
              {invitation.status.replace(/_/g, " ")}
            </span><small className="staff-subtext">{invitation.delivery_state.replace(/_/g, " ")}</small></td>
            <td>{permissions.change && invitation.status !== "revoked" && <div className="question-actions">
              {(invitation.status === "pending" || invitation.status === "opened") && <button className="secondary-button" disabled={busy}
                onClick={() => void copyBundle(invitation)}>Copy Invite + Code</button>}
              <button className="secondary-button" disabled={busy} onClick={() => void action(invitation, "reissue")}>Reissue</button>
              {enabled && <button className="secondary-button" disabled={busy || invitation.status === "expired"} onClick={() => void action(invitation, "resend")}>Resend email</button>}
              <button className="secondary-button question-delete" disabled={busy} onClick={() => void action(invitation, "revoke")}>Revoke</button>
            </div>}</td>
          </tr>)}</tbody>
        </table>
      </div>}
      {invitations && (invitations.previous || invitations.next) && <div className="question-actions">
        <button className="secondary-button" disabled={!invitations.previous} onClick={() => setPage(page - 1)}>Previous invitations</button>
        <button className="secondary-button" disabled={!invitations.next} onClick={() => setPage(page + 1)}>Next invitations</button>
      </div>}
    </section>}
    {permissions.change && <section className="staff-card question-panel">
      <div className="verification-request-heading">
        <h2>Candidate verification requests</h2>
        <button className="secondary-button" onClick={() => setReload(value => value + 1)}>Refresh verification requests</button>
      </div>
      {!challenges?.count && <p>No pending requests.</p>}
      {issuedCode && <div className="question-actions">
        <p role="status">Verification code: <strong>{issuedCode.code}</strong> · Expires {dateLabel(issuedCode.expires_at)}</p>
        {issuedCode.invitation !== null && links[issuedCode.invitation] && <button type="button" className="secondary-button"
          onClick={() => {
            if (Date.parse(issuedCode.expires_at) <= Date.now()) { setError("This verification code expired."); return; }
            void copy(`QAssess invitation\n${links[issuedCode.invitation!]}\nVerification code: ${issuedCode.code}\nCode expires: ${dateLabel(issuedCode.expires_at)}`);
          }}>Copy Invite + Code</button>}
      </div>}
      <ul className="exam-question-list">{challenges?.results.map(challenge => <li key={challenge.id}>
        <div><strong>{challenge.email}</strong><span>{challenge.employee_id} · Request {challenge.id}</span></div>
        <button className="secondary-button" disabled={busy} onClick={() => void issue(challenge)}>Issue verification code</button>
      </li>)}</ul>
      {challenges && (challenges.previous || challenges.next) && <div className="question-actions">
        <button className="secondary-button" disabled={!challenges.previous} onClick={() => setCodePage(codePage - 1)}>Previous requests</button>
        <button className="secondary-button" disabled={!challenges.next} onClick={() => setCodePage(codePage + 1)}>Next requests</button>
      </div>}
    </section>}
  </div>;
}
