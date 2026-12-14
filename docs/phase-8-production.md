# Phase 8 production audit and runbook

The [security remediation sprint](production-security-remediation.md) records the later image scans and release gates. Follow the [staff MFA rollout](staff-mfa.md) before any public access.

The edge serves the branded portal at `/admin/` and its module routes. It proxies `/django-admin/`, `/api/`, and `/static/` to Django. Verify a protected module returns to its original URL after staff sign-in and MFA.

## Security findings and release gates

| Severity | Finding and impact | Mitigation and remaining work |
|---|---|---|
| High | Development servers and exposed local services are unsuitable for public traffic. | Use the separate production Compose stack. Verify public DNS, certificate issuance, firewall rules, and patch levels on the intended host. |
| High | Staff passwords are the sole factor. Broad superuser access exposes candidate data and grading controls if credentials are compromised. | Production uses 14-character minimum passwords, Redis-backed login limits, secure cookies, and 30-minute idle / 12-hour absolute limits. Require MFA and conflict-free role assignments before release. Restrict superusers to break-glass use. |
| High | A checkout of the production environment file or access to the Docker daemon exposes credentials. A host loss can remove both PostgreSQL and its local backups. | Generate unique secrets, restrict host access, copy encrypted backups to independent immutable storage, and separate key custody. Test disaster recovery there before release. |
| High | Candidate programming requires isolation from the web process. | Automated execution stays disabled and database-constrained. Manual programming grading continues. See [runner requirements](phase-7-programming-isolation.md). |
| High | Trivy flagged the Caddy and backend images, including Alpine, Debian and bundled dependencies. An initial backup scan found vulnerable Go code in the unused gosu binary. | The edge build applies current Alpine updates and the backup image removes gosu. Track outstanding Caddy and backend findings against patched upstream releases. Treat unresolved high and critical findings as release blockers pending remediation or formal risk acceptance. |
| Medium | In-memory throttles were inconsistent across processes. Candidate identity still relies on email or staff verification, and employee IDs are self-reported without a roster. | Redis counters use the address supplied by the isolated edge. Approve staff verification procedures and validate the mail relay before opening candidate access. |
| Medium | Exports could remain stuck after a worker crash. Large reports can put load on PostgreSQL. | Recover stale claims and cap retries. Monitor queue age, profile representative datasets, and verify storage and cache headroom. |
| Medium | Application and worker failures lacked consistent telemetry. | Structured request/job events, request IDs, readiness, and worker heartbeats are available. Connect them to alert delivery and exercise escalation. |
| Medium | Applicant PII, answers, and audit history accumulate. Restores may resurrect previously removed records. | Approve the retention schedule and deletion workflow, reconcile deletions after restore, and restrict report access to authorized owners. |
| Medium | Catalogue lookups issue per-exam version and attempt-count queries. Report aggregations and export serialization can dominate large datasets. | Profile with production-shaped data and compare query plans for catalogue filters and report date/status filters before adding indexes. |
| Medium | Image tags and some Python dependencies can resolve to newer builds. | Use recorded image digests for promotion and rollback after dependency and image checks. |

```mermaid
flowchart LR
    Browser -->|HTTPS| Edge["Caddy / React"]
    Edge -->|private edge network| API["Gunicorn / Django"]
    API --> DB[(PostgreSQL)]
    API --> Cache[(Redis)]
    Expiry["Expiry worker"] --> DB
    Reports["Export worker"] --> DB
    Expiry --> Cache
    Reports --> Cache
    Migrator["One-shot migrations"] --> DB
    Backup["Backup worker"] --> DB
    Backup --> Archive["age-encrypted volume"]
```

## Deployment and configuration

1. Provision a secured Docker host and set the public DNS record. Allow inbound TCP 80 and 443. Restrict SSH and Docker administration. Run this stack under its own Compose project.
2. Copy `.env.production.example` to a protected, untracked `.env.production`. Set the exact public hostname and HTTPS origin, a random signing key (at least 50 characters), four distinct PostgreSQL credentials, and a public age recipient. Keep the matching private key in recovery custody. Keep development's `.env` separate.
3. Use Docker Compose v2 with the following commands. Review dependencies, images, and migration compatibility first. Pin the reviewed image digests in the release record and retain the prior digests. Compose applies migrations with a separate role before starting the app. Existing databases need the same owners and grants as `deploy/init-roles.sh` applied by a DBA because initialization scripts run only for a new volume.

```sh
docker compose --env-file .env.production -p qassess-prod -f docker-compose.production.yml config --quiet
docker compose --env-file .env.production -p qassess-prod -f docker-compose.production.yml up --build -d --wait
docker compose --env-file .env.production -p qassess-prod -f docker-compose.production.yml exec backend python manage.py createsuperuser
docker compose --env-file .env.production -p qassess-prod -f docker-compose.production.yml ps -a
```

4. Verify externally that HTTP redirects, stock clients trust HTTPS, `/api/ready/` returns HTTP 200, candidate registration works, and staff sessions require CSRF. Caddy manages ACME issue and renewal. Preserve its named data volume, monitor certificate expiry, and test renewal from the deployed host. Use the internal issuer only with an isolated staging CA. Decide whether all subdomains qualify for HSTS before enabling includeSubDomains or preload. [Caddy certificate management](https://caddyserver.com/docs/automatic-https) · [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/)
5. Configure staff verification operationally or arrange an authenticated SMTP relay reachable on a controlled network. Candidate mail is off by default. The edge serves bundled assets and the stylesheet's local font fallbacks under CSP. Review staff permissions against the duties assigned to each user. PostgreSQL runtime, migration, backup, and administrator roles use separate credentials.

Compose starts PostgreSQL at 1 GiB/2 CPUs, Gunicorn at 768 MiB/2 CPUs, Redis at 128 MiB, the edge at 256 MiB, and the workers and backup service at 512–768 MiB. Reserve host capacity for Docker and the filesystem cache, inspect for OOM kills and CPU throttling, and plan increases using representative runs. Schedule Django's `clearsessions` command for expiring database-backed sessions. The hosted alert destination, audit log retention, off-host backup copy, and PITR service are operational dependencies.

## Backup, restore, and rollback

The backup container runs at startup and then every 24 hours by default, retries failures after five minutes, and prunes local encrypted dumps and checksums after approximately 14 days. It verifies the dump table of contents before encryption and checks the output checksum. Ship completed ciphertext and the checksum together to separate storage. Monitor age of the latest successful backup, repository size, and restore drill results.

Run a pre-change backup with `docker compose --env-file .env.production -p qassess-prod -f docker-compose.production.yml exec -T backup /usr/local/bin/qassess-backup once`. Copy the selected encrypted artifact and checksum to an isolated recovery host with access to the recovery key. After `sha256sum -c <dump>.sha256`, decrypt through a binary-safe pipeline to a fresh database. For operational recovery provision matching roles and default grants and restore as the migration role. Use a shell with pipeline failure handling, then verify critical row counts, migration IDs, app reads/writes, and candidate/grade/ownership controls. Do the drill without access to the live database.

```sh
set -o pipefail
age --decrypt --identity /secure/restore.key /recovery/release.dump.age |
  pg_restore --exit-on-error --no-owner --no-privileges --dbname=qassess_recovery
```

Daily dumps imply up to about 24 hours of nominal data loss, longer after backup failures. Measure recovery time in a production-sized drill. For a lower RPO, add protected base backups and encrypted continuous WAL archiving with periodic PITR drills. [PostgreSQL continuous archiving and PITR](https://www.postgresql.org/docs/17/continuous-archiving.html)

For a release rollback, block new attempts and writes, stop workers, capture a fresh backup, and select the previous approved image digests. Redeploy those digests with `up -d --no-build` only after confirming compatibility with the current schema. If compatibility fails, restore into a separate environment, verify it, reconcile writes made after the backup, and switch the endpoint after approval. Reapply deletion requests and reconcile graded attempts and outstanding invitations before reopening.

## Operations and incident response

- Alert on repeated readiness failures, elevated 5xx or p95 latency, expired worker heartbeats, export backlog and oldest claim age, delayed exam expiry, Redis evictions, storage thresholds, missed backups, and impending certificate expiry. Begin with warning at 75% disk, critical at 85%, backup alert after 26 hours, and tune thresholds from representative staging. Configure external readiness checks and a restricted log collector with paging.
- Expiry processing uses transaction locking around finalization. Objective grading runs as part of submission/finalization. Report jobs claim work on PostgreSQL, reclaim after ten minutes, and terminate in failed status after three claims. Stale workers are fenced from committing to a newer claim. Export retries require available database capacity. Export files and metadata remain subject to the configured expiry.
- Correlate app events with `X-Request-ID`. Use aggregate auth-failure counts and safe route names. Limit log access and retention. Avoid request/response bodies, URL queries, cookies, invitation credentials, and answer content in reverse-proxy, telemetry, and support captures.
- For an incident, restrict ingress or disable affected accounts, pause workers as appropriate, preserve access-controlled evidence and UTC timestamps, and notify the service owner and privacy lead. Rotate exposed credentials, invalidate staff sessions and outstanding invitations as needed, and review authorized changes and export activity. Restore from verified backups when integrity is uncertain and obtain approval before reopening.
- Rotate database roles through a restricted administrative session and update deployment secrets plus dependent services together. Keep old signing keys as short-lived fallbacks only for routine, uncompromised rotation. Remove compromised signing keys and invalidate affected sessions. For backup key rotation archive old keys independently until their artifacts expire.
- Assign ownership for retention before accepting real candidate data. Record approved windows separately for candidate profiles, attempt answers, audit events, backups, and operational logs. Limit report downloads to authorized staff, preserve required audit evidence, and use an approved deletion or anonymization process with legal-hold checks. Test reapplication of deletions after restore.

The application expires downloads after 24 hours, and the local backup schedule defaults to 14 days. Obtain HR, privacy, and service-owner approval for a candidate record and audit retention schedule. Use 30 days as an initial proposal for operational logs and review access rights at each release. Candidate profile, answer, and audit records currently require an approved retention job or administrative process. Record the owner, scope, reason, and completion of each deletion request without retaining deleted answer content in the record.

## CI and release status

GitHub workflows check Django tests and migration drift, TypeScript/Vite builds, npm and Python dependencies, Git history for credentials, and production images with Trivy. Promotion and deployment require explicit approval. Review the workflow results, validate staff MFA/permissions, test actual certificate renewal and mail delivery, and verify alerting and off-host recovery before releasing to production.

| Verification | Staging result |
|---|---|
| Django and migrations | 50 tests passed on PostgreSQL; no migration drift; migration 0008 applied. Tests include staff deactivation, throttling, candidate ownership and export claim fencing. |
| Browser regression | Chrome exercised candidate registration, staff sign-in and sign-out, all five question types, mixed CSV import, publication, both access modes, candidate autosave and submission, grading, analytics, and downloads. Browser automation allowed the test CA exception. An independent HTTPS client validated the staging CA and hostname. |
| Django deployment checks | HSTS enabled on the tested host. W005 and W021 remain pending the production domain policy for subdomains and preload. |
| Dependencies | npm and the rebuilt Python image audit returned zero known findings. The initial Python scan identified six pip advisories and the patched image uses pip 26.3.1. |
| Image scan | Trivy reported 57 high findings and zero critical findings in the backend. The rebuilt edge cleared the seven Alpine package findings and retained three high findings in the Caddy binary. The rebuilt backup image had zero high or critical findings. Standalone PostgreSQL and Redis scans are configured in hosted CI and remain pending. |
| Git credential check | A local tracked-file/history check covered environment files and common credential patterns. Full Git-history Gitleaks and hosted CI are pending. |
| Deployment | Ready for isolated internal testing with synthetic data. Public rollout remains gated by the audit findings and host validation. |

## Controlled staging measurements

Eight independent synthetic candidates used HTTPS with the staging CA on one Docker Desktop host. Each took the same published one-question True/False exam. Times include request transport and response parsing. Staff issued the verification equivalent in the fixture, so mail latency is outside these measurements.

| Operation | Requests | Median (ms) | p95 (ms) |
|---|---:|---:|---:|
| Session bootstrap | 8 | 195 | 539 |
| Request identity verification | 8 | 156 | 218 |
| Confirm verification | 8 | 108 | 202 |
| Start exam | 8 | 209 | 319 |
| Autosave | 24 | 158 | 182 |
| Submit and grade | 7 | 143 | 309 |

The expiry worker processed a separate due attempt within 3.04 seconds of the test beginning to poll. With eight candidates the p95 is effectively the slowest sample. These figures describe the staging fixture. Validate a realistic exam mix, applicant count, dashboard data volume, and simultaneous export workload before setting service targets.

Eight simultaneous staff analytics overview requests measured 268 ms median and 622 ms p95. One staff sign-in measured 593 ms and the dashboard API measured 52 ms. Concurrent CSV, XLSX and PDF category exports were observed downloaded within 1.20 s, 1.31 s and 1.76 s from batch start, respectively. The export timings include polling and download.

The staging restore verified the encrypted artifact checksum, decrypted and restored the dump into a separate database, and checked all five categories and migration 0008. An invalid encryption recipient returned failure while preserving the previous success marker. The database grant check confirmed that the app role can insert candidates without schema creation rights and the backup role can neither insert candidates nor create schema objects.

After a staging worker restart, an intentionally abandoned report lease was recovered and completed on claim two. Automated tests separately verified that an old worker could not overwrite a newer result.
