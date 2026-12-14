import { useEffect, useState, type FormEvent } from "react";
import { message, request, type Category } from "./questions/questionApi";

type Profile = {
  username: string; first_name: string; last_name: string; email: string;
  departments: string[]; evaluation_alerts: boolean; invitation_alerts: boolean; mfa_enabled: boolean;
};

export default function StaffSettings({ csrf, onSaved }: { csrf: string; onSaved: () => void }) {
  const [profile, setProfile] = useState<Profile>();
  const [categories, setCategories] = useState<Category[]>([]);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [codes, setCodes] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const headers = { "Content-Type": "application/json", "X-CSRFToken": csrf };

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal, cache: "no-store" as const };
    Promise.all([request<Profile>("/api/staff/settings/", options), request<Category[]>("/api/categories/", options)])
      .then(([value, options]) => {
        if (!controller.signal.aborted) { setProfile(value); setCategories(options); }
      }).catch(failure => { if (!controller.signal.aborted) setError(message(failure)); });
    return () => controller.abort();
  }, []);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      setProfile(await request<Profile>("/api/staff/settings/", { method: "PATCH", headers, body: JSON.stringify(profile) }));
      setNotice("Settings saved.");
      onSaved();
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }

  async function changeCredentials(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const data = Object.fromEntries(new FormData(form));
    const replace = (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "recovery";
    if (!replace && !data.new_password) { setError("Enter a new password."); return; }
    if (replace && !window.confirm("Replace all existing recovery codes?")) return;
    if (replace) delete data.new_password;
    if (!data.code) delete data.code;
    setBusy(true); setError(""); setNotice(""); setCodes([]);
    try {
      const result = await request<{ detail?: string; recovery_codes?: string[] }>("/api/staff/settings/credentials/", {
        method: "POST", headers, body: JSON.stringify(data),
      });
      form.reset();
      setNotice(result.detail ?? "Recovery codes replaced. Save them now.");
      setCodes(result.recovery_codes ?? []);
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }

  return <div className="question-bank">
    {notice && <p className="question-notice" role="status">{notice}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
    {!profile && !error && <p role="status">Loading settings…</p>}
    {profile && <>
      <section className="staff-card question-panel">
        <h2>Profile and preferences</h2>
        <form onSubmit={save}>
          <div className="question-grid">
            <label>Username<input value={profile.username} readOnly /></label>
            <label>First name<input maxLength={150} value={profile.first_name} onChange={e => setProfile({ ...profile, first_name: e.target.value })} /></label>
            <label>Last name<input maxLength={150} value={profile.last_name} onChange={e => setProfile({ ...profile, last_name: e.target.value })} /></label>
            <label>Email<input maxLength={254} type="email" value={profile.email} onChange={e => setProfile({ ...profile, email: e.target.value })} /></label>
          </div>
          <fieldset className="question-subgroup"><legend>Default departments</legend>
            <p>Choose which departments appear in recent exams and alerts. Leave them clear to see all departments.</p>
            {categories.map(category => <label className="question-check" key={category.code}>
              <input type="checkbox" checked={profile.departments.includes(category.code)} onChange={e => setProfile({
                ...profile, departments: e.target.checked ? [...profile.departments, category.code] : profile.departments.filter(code => code !== category.code),
              })} /> {category.label}
            </label>)}
          </fieldset>
          <fieldset className="question-subgroup"><legend>Notification alerts</legend>
            <label className="question-check"><input type="checkbox" checked={profile.evaluation_alerts}
              onChange={e => setProfile({ ...profile, evaluation_alerts: e.target.checked })} /> Pending evaluations</label>
            <label className="question-check"><input type="checkbox" checked={profile.invitation_alerts}
              onChange={e => setProfile({ ...profile, invitation_alerts: e.target.checked })} /> Invitation verification requests</label>
          </fieldset>
          <div><button className="staff-primary" disabled={busy}>Save settings</button></div>
        </form>
      </section>
      <section className="staff-card question-panel">
        <h2>Password and two-factor authentication</h2>
        <p>{profile.mfa_enabled ? "An authenticator is enrolled." : "Contact your QAssess operator to enroll an authenticator."}</p>
        {profile.mfa_enabled && <p>Contact your QAssess operator if you need to replace your authenticator.</p>}
        <form onSubmit={changeCredentials}>
          <div className="question-grid">
            <label>Current password<input required name="current_password" type="password" autoComplete="current-password" /></label>
            <label>New password<input name="new_password" type="password" autoComplete="new-password" /></label>
            {profile.mfa_enabled && <label>Authenticator code<input name="code" required pattern="[0-9]{6}" inputMode="numeric" autoComplete="one-time-code" /></label>}
          </div>
          <div className="question-actions">
            <button className="staff-primary" disabled={busy} value="password">Change password</button>
            {profile.mfa_enabled && <button className="secondary-button" disabled={busy} value="recovery">Replace recovery codes</button>}
          </div>
        </form>
        {!!codes.length && <div><h3>Save these one-time recovery codes</h3><ul>{codes.map(code => <li key={code}><code>{code}</code></li>)}</ul></div>}
      </section>
    </>}
  </div>;
}
