# Production security remediation sprint

Public deployment remains blocked. Verification uses a separate loopback-only Compose project with synthetic data. Automated candidate programming execution stays disabled.

## Image remediation

- The [baseline inventory](production-vulnerability-inventory.md) enumerates all 57 backend and three Caddy findings with package versions, available fixes, runtime use, and reachability. Counts are package/CVE pairs.
- The backend is pinned to a reviewed Python 3.12 Debian base digest and applies the Debian security updates at build time. The application keeps the Phase 8 Django, DRF, PostgreSQL driver and reporting versions. Python direct and resolved transitive dependencies are pinned. setuptools is pinned to 84.1.0 after a second dependency audit flagged advisories in 80.10.2. Rebuild with fresh package indexes and rescan before promoting an image digest. [Debian security updates](https://www.debian.org/security/)
- Caddy is pinned to the supported v2.11.9 Alpine image and its digest. The three baseline findings are in bundled Go libraries. The matching stable image remained the latest available during verification. Alpine patching does not replace the compiled Caddy dependencies. The configured edge has no JWK verification route, client Zstandard decode route, or HTML parsing handler identified by the review. The public reverse proxy remains a release gate. [Caddy v2.11.9 release](https://github.com/caddyserver/caddy/releases/tag/v2.11.9)
- Production PostgreSQL runs as uid 70 and never uses the root-only gosu branch of the upstream entrypoint. Its derivative removes the unused binary flagged by the scanner. Production Redis stays on Redis 7.4.12 and installs the available Alpine package fixes. The backup image already omitted gosu. The development stack retains its existing images.

| Image | Baseline high / critical | Rebuilt high / critical |
|---|---:|---:|
| Django backend | 57 / 0 | 48 / 0 |
| Caddy edge | 3 / 0 | 3 / 0 |
| PostgreSQL | 25 / 1 | 0 / 0 |
| Redis | 7 / 0 | 0 / 0 |
| Backup | 0 / 0 | 0 / 0 |

The PostgreSQL and Redis baselines are the standalone images scanned at the start of this sprint. The backend rescan cleared nine findings through updates to glibc, OpenSSL and libzstd. Of the 48 remaining records, 47 concern Debian packages with no fixed version in the scanner feed. The other record reports setuptools 70.3.0 without a runtime file path. The installed distribution is 84.1.0, and both pip's consistency check and pip-audit passed. The older scanner record remains open for attribution. Trivy did not suppress or waive any finding.

## Identity and audit

The [staff MFA runbook](staff-mfa.md) covers encrypted TOTP seeds, one-time recovery codes, grant issuance, session invalidation and operator reset. Migration 0009 preserves existing staff access during phased enrollment. Production approval requires switching to mandatory MFA after enrollment and testing break-glass access. The staff portal has no endpoint to reset MFA.

The checksum-verified native Gitleaks release scanned all reachable local history, consisting of one commit, and the Git-visible working tree with full redaction. It reported no leaks. Hosted CI uses the native, checksum-pinned scanner and does not mount the checkout into a scanner container. [Gitleaks v8.30.1 release](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1)

## Regression results

- All 54 Django tests passed on PostgreSQL. A fresh database applied every migration through 0009. The existing sprint database started with the rebuilt services, Compose validation passed, and Django detected no migration drift.
- TypeScript and Vite production build passed. npm audit and the rebuilt backend's pip-audit reported zero known dependency findings.
- HTTPS served the backend and frontend with a hostname-validated staging CA, and HTTP redirected to HTTPS. Browser automation allowed the local test certificate exception. Production certificate provisioning and renewal remain outside the staging drill.
- Chrome passed the pre-enrollment staff sign-in and question bank, CSV import, candidate registration, and exam configuration flows. With mandatory MFA enabled, Chrome passed enrollment, password-only API denial, recovery-code login, sign-out, both candidate exam access modes, autosave, submission, grading and analytics with CSV, XLSX and PDF downloads. Django tests covered normal TOTP login, replay rejection, CSRF, throttling, expired grants, and operator reset with session invalidation.
- The expiry worker finalized a due synthetic attempt. Both workers reported healthy, and the report worker generated downloadable exports. The rebuilt PostgreSQL accepted a separate encrypted backup restore containing all five categories and migration 0009.

## Release decisions

The remaining high findings have no waiver. Prioritize a supported update to the public edge, then available Debian fixes and remaining scanner attribution. Keep staging restricted to synthetic data and require a fresh release scan of the deployed images. Complete host-level certificate and renewal checks, SMTP and alert delivery, off-host recovery, and approval of data retention before public access.
