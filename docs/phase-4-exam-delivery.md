# Phase 4 · Candidate exam delivery

Phase 4 delivers timed attempts through both access modes. The existing React portals, Django staff authentication, PostgreSQL database, and numbered publication snapshots remain in place.

## Open Assessment Portal

1. The candidate opens QAssess and enters name, employee ID, email, and a category: EDI, ACE, API, Fullstack, or DHL.
2. Django validates the fields and the employee ID and email association. Open Portal uses self-reported identity and proceeds without a code. Attempts started this way resume in the original browser session. Use Invitation Only when proof of recipient identity is required.
3. Show the latest published version of each **Open Portal** exam in the selected category and within its availability window. Recheck category and availability when the candidate selects or starts an exam. Open exams require no invitation token.
4. Show instructions, start a timed attempt, save answers, and accept submission. Return a submission confirmation.

## Admin-sent invitation

1. Staff configure an **Invitation Only** exam, choose recipients and optional registered candidates, set invitation expiry and limits, and publish the exam. Staff may also invite recipients to an existing eligible publication.
2. Create one invitation per recipient and bind it to the exact published ExamVersion. Show the raw link to authorized staff at issuance so they can copy or send it.
3. At the link, require proof of control of the recipient email or independent identity proof. Entering the matching email only confirms the requested address. When email delivery is unavailable, staff can copy the link and separately issue a short-lived verification code after verifying the recipient through an independent channel.
4. Validate or collect name, employee ID, and email. Associate the invitation with the verified candidate. Require a match if staff preassigned a candidate, and resolve any existing employee ID or email conflict before association.
5. Show instructions from the pinned version and use the same timed attempt and submission service as Open Portal. Return a submission confirmation.

The staff invitation screen shows status, expiry, attempts used and remaining, and delivery state. Staff can copy, revoke, resend, or reissue invitations. Reissuing rotates the token and invalidates the old link while retaining the recipient, version, and attempt count. When email delivery is unconfigured, label it accordingly and retain the copy-link workflow. When configured, record provider acceptance as pending delivery and show **Delivered** only on delivery confirmation.

## Data and service design

| Record | Phase 4 design |
|---|---|
| Exam and ExamVersion | Add explicit access mode to editable exams and future publication snapshots. New drafts default to Open Portal. Existing snapshots without a mode stay ineligible for candidate delivery until staff explicitly select a mode and republish. Preserve historical snapshots. |
| ExamInvitation | Store the exam and its matching version, normalized recipient email, optional candidate, unique token hash, maximum and used attempts, creator, and creation, expiry, first and last open, revocation, and completion timestamps. Track pending, opened, started, and completed progress. Derive expired and revoked availability from timestamps. A completed submission can be followed by another start only if the invitation remains eligible and attempts remain. |
| Candidate session and verification challenge | Bind short-lived verification and session state to the recipient and invitation where applicable. Limit proof attempts, consume successful challenges once, and protect existing candidate associations from unverified changes. |
| ExamAttempt | Bind the attempt to its candidate, exact version, and optional invitation. Store presentation order, server deadline, answers, and submission state. |

Use cryptographically random invitation tokens and store only their hashes. Return the raw token only at issuance or rotation. Put the token in the link fragment, exchange it through a dedicated POST, and clear the fragment. Keep secrets and personal details out of request logs, analytics, and referrers. Rate-limit token exchange and verification. Advance invitation progress after candidate interaction, so an email scanner loading the landing page leaves it pending.

Keep invitations pinned when exams are republished. Evaluate the availability window against the pinned version and block new starts during an explicit unpublish pause. Revocation and expiry also block new starts. Use version changes without resetting the candidate's exam-level attempt limit.

At attempt start, lock the candidate's exam-level attempt state and the invitation, if present, in a consistent order. Recheck ownership, eligibility, the availability window, and both applicable attempt limits within the transaction. Create the attempt and increment its invitation counter together. Retried or concurrent start requests must avoid consuming an extra slot. Enforce ownership, deadlines, and retry-safe submission on the server.

Build candidate responses with explicit allowlists for instructions, permitted question content, options, and operational attempt state. Correct answers, explanations, expected answers, grading guides, scores, and private test cases stay outside candidate responses. Use a separately permission-checked staff invitation API.

## Implementation and verification

1. Add migrations, access-mode configuration, publication rules, candidate verification, and the open catalogue.
2. Add invitation issuance, status, link copying, revocation, reissue, recipient verification, and configurable email delivery.
3. Wire both routes into shared timed attempts, answer saving, and submission. Deliver both routes in the same Phase 4 milestone.
4. Test access mode, category, scheduling, invalid, expired and revoked invitations, token hashing, independent email proof, candidate association and ownership, concurrent starts, limits, status transitions, and historical version preservation. Where email delivery is configured, test provider acceptance, confirmed delivery, and failure.
5. Verify both candidate journeys and staff link copying in a browser. Run Phase 1–3 regression tests and the frontend build. Report Open Portal and Invitation Only results separately.
