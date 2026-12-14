# Staff MFA rollout and recovery

QAssess keeps the existing staff sign-in page. An enrolled staff account must complete an authenticator or one-time recovery challenge before Django creates an authenticated staff session. The same session policy guards the staff React portal, staff APIs, and Django administration. Candidate authentication is unchanged. TOTP codes are six digits and use a 30-second window with one step of clock tolerance. Each successful step can be used once per account. [OWASP MFA guidance](https://cheatsheetseries.owasp.org/cheatsheets/Multifactor_Authentication_Cheat_Sheet.html)

## Migrate and enroll

Open the staff portal at `/admin/`. Staff sign-in and MFA are served under `/django-admin/`.

1. Back up PostgreSQL before deploying migration `0009_staff_mfa`. Generate an independent Fernet key with `cryptography.fernet.Fernet.generate_key()` in a trusted operator session. Put that key in secret storage and supply it as `QASSESS_MFA_KEY`. Store a protected recovery copy separately from database backup ciphertext and the age key.
2. Start with `QASSESS_MFA_REQUIRED=0` during the enrollment window. The migration does not create MFA profiles or revoke existing sessions. Issuing a grant for an account opts that account into MFA immediately and revokes its prior staff sessions.
3. Confirm the staff member's identity using a previously established channel. Record the approval ticket and issue the grant from the restricted deployment host.

```sh
docker compose --env-file .env.production -p qassess-prod -f docker-compose.production.yml \
  exec -T backend python manage.py staff_mfa STAFF_USERNAME --ticket APPROVAL_ID
```

4. Deliver the 30-minute grant through an approved secure channel. The staff member enters their existing password and the grant, enters the setup key into their authenticator as a time-based account, and submits its current code. They must keep the ten displayed recovery codes in secure storage. Avoid logging terminal output and avoid screenshots or screen recordings of the MFA pages.
5. Verify enrolled staff can sign in and verify the break-glass process. Set `QASSESS_MFA_REQUIRED=1` and recreate the production app services through the regular deployment procedure before public access. Unenrolled accounts then require an operator grant. Use a protected and monitored break-glass staff account with an enrolled authenticator and offline recovery codes.

## Recover and reset

- A staff member with a recovery code signs in with their password and one unused code. That code is consumed and older sessions are revoked. They should request reset when losing their authenticator or recovery sheet. Recovery codes are stored as digests of high-entropy random values.
- A deployment operator with trusted host and Compose access verifies identity independently and obtains a second operator's approval through the operational ticket. There is no reset permission in the staff web portal, including for Django superusers. Use the same command with `--reset`. Reset invalidates the old TOTP key, all old recovery codes, and all existing staff sessions for that account. The user must enroll with the new one-time grant before returning to the portal.
- If the Fernet key is lost or compromised, restrict ingress, rotate it in secret storage, and reset each staff profile before reopening. Restoring a database requires the corresponding encryption key. Avoid reverting to a pre-MFA app image with staff routes exposed, even if the database schema supports it.
- MFA grant issuance, enrollment, recovery use, and reset are durably audited by user ID and ticket or generation reference. Rate-limit failures and verification events go to structured application logs. Monitor Redis and MFA failures. Synchronize server and authenticator clocks, and protect the host because Docker operators can access secrets and databases.
