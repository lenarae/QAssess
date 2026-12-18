import { useEffect, useState, type FormEvent } from "react";
import { message, request, type Category } from "./questions/questionApi";

type Profile = {
  username: string; first_name: string; last_name: string; email: string;
  departments: string[]; evaluation_alerts: boolean; invitation_alerts: boolean; mfa_enabled: boolean;
  bio: string; employee_id: string; role: string; avatar: string; theme: "" | "light" | "dark";
  submission_alerts: boolean; digest_alerts: boolean; expiry_alerts: boolean; integrity_alerts: boolean;
  mfa_required: boolean;
};

export default function StaffSettings({ csrf, onSaved, theme, toggleTheme, onAvatar, canEditEmployee }: {
  csrf: string; onSaved: () => void; theme: "light" | "dark"; toggleTheme: () => void;
  onAvatar: (avatar: string) => void; canEditEmployee: boolean;
}) {
  const [profile, setProfile] = useState<Profile>();
  const [categories, setCategories] = useState<Category[]>([]);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [credentialNotice, setCredentialNotice] = useState("");
  const [credentialError, setCredentialError] = useState("");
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
      const { avatar, employee_id, theme: savedTheme, ...details } = profile!;
      setProfile(await request<Profile>("/api/staff/settings/", { method: "PATCH", headers,
        body: JSON.stringify(canEditEmployee ? { ...details, employee_id } : details),
      }));
      setNotice("Settings saved.");
      onSaved();
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }

  async function saveAvatar(file?: File) {
    if (busy || !profile) return;
    setBusy(true); setError(""); setNotice("");
    try {
      if (file && file.size > 1024 * 1024) throw new Error("Choose an image smaller than 1 MB.");
      const avatar = file ? btoa(Array.from(new Uint8Array(await file.arrayBuffer()), byte => String.fromCharCode(byte)).join("")) : "";
      const updated = await request<Profile>("/api/staff/settings/", {
        method: "PATCH", headers, body: JSON.stringify({ avatar }),
      });
      setProfile({ ...profile, avatar: updated.avatar });
      onAvatar(updated.avatar);
      setNotice(file ? "Profile photo updated." : "Profile photo removed.");
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }

  async function changeCredentials(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const data = Object.fromEntries(new FormData(form));
    const submitter = event.nativeEvent instanceof SubmitEvent ? event.nativeEvent.submitter : null;
    const action = submitter instanceof HTMLButtonElement ? submitter.value : "password";
    const replace = action === "recovery";
    const disable = action === "disable";
    if (!replace && !disable && (!data.new_password || data.new_password !== data.confirm_password)) {
      setCredentialNotice("");
      setCredentialError("Enter and confirm the same new password.");
      return;
    }
    if (replace && !window.confirm("Replace all existing recovery codes?")) return;
    if (disable && !window.confirm("Turn off two-factor authentication and invalidate your recovery codes?")) return;
    if (replace || disable) delete data.new_password;
    delete data.confirm_password;
    if (!data.code) delete data.code;
    setBusy(true); setError(""); setNotice(""); setCredentialError(""); setCredentialNotice(""); setCodes([]);
    try {
      const result = await request<{ detail?: string; recovery_codes?: string[]; mfa_enabled?: boolean }>("/api/staff/settings/credentials/", {
        method: "POST", headers, body: JSON.stringify(disable ? { ...data, disable_mfa: true } : data),
      });
      form.reset();
      setCredentialNotice(result.detail ?? "Recovery codes replaced. Save them now.");
      setCodes(result.recovery_codes ?? []);
      if (result.mfa_enabled === false) setProfile(previous => previous && { ...previous, mfa_enabled: false });
    } catch (failure) { setCredentialError(message(failure)); }
    finally { setBusy(false); }
  }

  return <div className="question-bank staff-settings-page">
    {notice && <p className="question-notice" role="status">{notice}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
    {!profile && !error && <p role="status">Loading settings…</p>}
    {profile && <div className="staff-settings-layout">
      <nav className="staff-card staff-settings-nav" aria-label="Settings sections">
        <a href="#profile">Profile information</a><a href="#departments">Department preferences</a>
        <a href="#security">Password and security</a><a href="#appearance">Notifications and appearance</a>
      </nav>
      <div className="staff-settings-panels">
      <section className="staff-card question-panel staff-settings-profile" id="profile">
        <h2>Profile details</h2>
        <div className="question-actions staff-profile-photo">
          {profile.avatar && <img className="staff-avatar" src={profile.avatar} alt="Profile photo" />}
          <label className="staff-settings-photo-picker">Change photo<input className="staff-settings-photo-input" type="file" accept="image/png,image/jpeg,image/webp" disabled={busy}
            onChange={event => { const file = event.target.files?.[0]; if (file) void saveAvatar(file); }} /></label>
          {profile.avatar && <button className="secondary-button" disabled={busy} type="button" onClick={() => void saveAvatar()}>Remove photo</button>}
        </div>
        <form onSubmit={save}>
          <div className="question-grid">
            <label>Username<input value={profile.username} readOnly /></label>
            <label>First name<input maxLength={150} value={profile.first_name} onChange={e => setProfile({ ...profile, first_name: e.target.value })} /></label>
            <label>Last name<input maxLength={150} value={profile.last_name} onChange={e => setProfile({ ...profile, last_name: e.target.value })} /></label>
            <label>Email<input maxLength={254} type="email" value={profile.email} onChange={e => setProfile({ ...profile, email: e.target.value })} /></label>
            <label>Employee ID<input maxLength={64} value={profile.employee_id} readOnly={!canEditEmployee}
              onChange={event => setProfile({ ...profile, employee_id: event.target.value })} /></label>
            <label>Role<input readOnly value={profile.role} /></label>
          </div>
          <label>Bio<textarea rows={2} maxLength={500} value={profile.bio} onChange={e => setProfile({ ...profile, bio: e.target.value })} /></label>
          <fieldset className="question-subgroup" id="departments"><legend>Default departments</legend>
            <p>Choose which departments appear in recent exams and alerts. Leave them clear to see all departments.</p>
            {categories.map(category => <label className="question-check" key={category.code}>
              <input type="checkbox" checked={profile.departments.includes(category.code)} onChange={e => setProfile({
                ...profile, departments: e.target.checked ? [...profile.departments, category.code] : profile.departments.filter(code => code !== category.code),
              })} /> {category.label}
            </label>)}
          </fieldset>
          <div className="staff-settings-save"><button className="staff-primary" disabled={busy}>Save settings</button></div>
        </form>
      </section>
      <div className="staff-settings-bottom">
      <section className="staff-card question-panel staff-settings-security" id="security">
        <h2>Password and two-factor authentication</h2>
        {credentialNotice && <p className="question-notice" role="status">{credentialNotice}</p>}
        {credentialError && <p className="form-error" role="alert">{credentialError}</p>}
        <p>{profile.mfa_enabled ? "An authenticator is enrolled." : "Contact your QAssess operator to enroll an authenticator."}</p>
        {profile.mfa_enabled && <p>Contact your QAssess operator if you need to replace your authenticator.</p>}
        <form onSubmit={changeCredentials}>
          <div className="question-grid">
            <label>Current password<input required name="current_password" type="password" autoComplete="current-password" /></label>
            <label>New password<input name="new_password" type="password" autoComplete="new-password" /></label>
            <label>Confirm new password<input name="confirm_password" type="password" autoComplete="new-password" /></label>
            {profile.mfa_enabled && <label>Authenticator code<input name="code" required pattern="[0-9]{6}" inputMode="numeric" autoComplete="one-time-code" /></label>}
          </div>
          <div className="question-actions">
            <button type="submit" className="staff-primary" disabled={busy} value="password">Change password</button>
            {profile.mfa_enabled && <button type="submit" className="secondary-button" disabled={busy} value="recovery">Replace recovery codes</button>}
            {profile.mfa_enabled && !profile.mfa_required && <button className="secondary-button" type="submit"
              disabled={busy} value="disable" role="switch" aria-checked="true">Two-factor authentication on</button>}
          </div>
        </form>
        {!!codes.length && <div><h3>Save these one-time recovery codes</h3><ul>{codes.map(code => <li key={code}><code>{code}</code></li>)}</ul></div>}
      </section>
      <section className="staff-card question-panel staff-settings-appearance" id="appearance">
        <h2>Notifications and appearance</h2>
        <form onSubmit={save}>
          {([
            ["evaluation_alerts", "Pending evaluations"], ["invitation_alerts", "Invitation verification requests"],
            ["submission_alerts", "Submission alerts"], ["digest_alerts", "Daily evaluation digest preference"],
            ["expiry_alerts", "Invitation expiry alerts"], ["integrity_alerts", "Show in-app tab-switching warnings"],
          ] as const).map(([key, label]) => <label className="question-check" key={key}>
            <input type="checkbox" checked={profile[key]} onChange={event => setProfile({ ...profile, [key]: event.target.checked })} /> {label}
          </label>)}
          <button className="secondary-button staff-theme-switch staff-settings-theme" type="button" role="switch"
            aria-checked={theme === "dark"} onClick={toggleTheme}>Dark Mode <span className="staff-switch-track" aria-hidden="true" /></button>
          <div className="staff-settings-save"><button className="staff-primary" disabled={busy}>Save preferences</button></div>
        </form>
      </section></div></div></div>}
  </div>;
}
