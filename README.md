# QAssess — Quadrant Assessment System

A technical assessment platform for Quadrant IT Services.

See the [Phase 8 audit and production runbook](docs/phase-8-production.md) for the separate deployment stack and release gates.

## Stack
- Frontend: React + TypeScript + Vite
- Backend: Django REST Framework
- Database: PostgreSQL
- Local services: Docker Compose

## Phase 1

Candidates register with their name, employee ID, email, and assessment category. Django validates and saves registrations in PostgreSQL. The initial migration seeds EDI, ACE, API, Fullstack, and DHL.

The branded staff dashboard uses Django admin sign-in and the same staff session. A staff account needs `assessments.view_candidate` or `assessments.view_category` for the corresponding dashboard total and read-only list. Grant these permissions through a Django group for routine accounts and reserve the superuser for administration.

Open **Candidates** at `/admin/candidates/`. Categories and Departments are on the staff dashboard. Staff with category permissions can add a category or edit its label. Category codes stay fixed after creation because published exams refer to them.

In **Settings**, staff can update their profile, choose default departments for recent exams and in-app alerts, change their password, and replace MFA recovery codes after proving access to the enrolled authenticator. Initial MFA enrollment and authenticator replacement use the [operator workflow](docs/staff-mfa.md).

`GET /api/categories/` lists categories and `POST /api/candidates/register/` accepts JSON with `name`, `employee_id`, `email`, and `category` (the category code). The database enforces case-insensitive uniqueness on employee ID and email. Valid submissions and duplicates return the same acknowledgement to protect candidate privacy. Duplicates leave the existing record intact. Registration grants no candidate login or exam access.

A future employee roster can match on normalized employee ID and confirm the associated email. The candidate table remains the record of submitted registration details.

## Run locally

Copy `.env.example` to `.env` and set distinct random values for `POSTGRES_PASSWORD` and `DJANGO_SECRET_KEY`. Keep `.env` local. If a PostgreSQL volume already exists, use its current database password or rotate the role password in PostgreSQL before changing `.env`. The image applies initialization credentials only to a new volume.

```bash
docker compose up --build
```

The local Compose build uses the Tsinghua PyPI mirror. To use the official PyPI index or an approved HTTPS index on your network, set `QASSESS_PIP_INDEX_URL` in `.env`, then rerun `docker compose up --build`. Use an index URL without embedded credentials.

Create the first admin account from another terminal:

```bash
docker compose exec backend python manage.py createsuperuser
```

- Candidate portal at `http://localhost:5173/`
- Staff dashboard at `http://localhost:5173/admin/`
- Django administration at `http://localhost:5173/django-admin/`
- API health at `http://localhost:8000/api/health/`

Legacy `/staff/` pages redirect to the corresponding `/admin/` pages. Staff sign-in and MFA run under `/django-admin/` and return to the requested portal page.

Vite proxies API, admin, and Django static requests to the backend. For local frontend development with the backend already running:

```bash
cd frontend
npm ci
npm run dev
```

When running Django outside Compose, set `DJANGO_SECRET_KEY` and `DB_PASSWORD` in its environment. Django also accepts `DB_NAME`, `DB_USER`, `DB_HOST`, `DB_PORT`, `ALLOWED_HOSTS`, and comma-separated `CSRF_TRUSTED_ORIGINS` and `CORS_ALLOWED_ORIGINS`. Enable `DEBUG=1` for local HTTP. Production settings default to HTTPS redirection and secure cookies. The checked-in Compose file is for local development.

## Verification

```bash
docker compose exec backend python manage.py test
docker compose exec backend python manage.py makemigrations --check --dry-run
cd frontend
npm ci
npm run build
```

## Phase 2 question bank

Open **Question Bank** from the staff dashboard or visit `http://localhost:5173/admin/questions/`. Assign staff members the Django Question model permissions for the operations they need. Viewing covers the list, previews, and totals. Adding covers creation and CSV import. Editing and deletion require their respective permissions.

To load 25 illustrative demo questions on a local development database, preview and then apply the seed:

```powershell
docker compose exec backend python manage.py seed_demo_questions --dry-run
docker compose exec backend python manage.py seed_demo_questions
```

Use the **Question source** filter to view demos. Seeded questions start inactive and may be activated for testing. Repeat runs preserve existing rows, including any edits or activation. The questions are training examples and carry no official Quadrant or DHL assessment endorsement.

The staff endpoints are under `/api/staff/questions/`. The collection supports `GET` and `POST`, and `/{id}/` supports `GET`, `PUT`, `PATCH`, and `DELETE`. List filters are `search`, `category`, `question_type`, `difficulty`, `is_active`, `is_demo`, and `page`. Use `GET /summary/` for totals, `GET /csv-template/` for the CSV example, and multipart `POST /import/` with a `file` field to import questions. Mutations use the staff session and a CSRF token.

Use the template headers for a UTF-8 CSV. Required columns are `text`, `question_type`, `category`, `marks`, and `difficulty`. Put MCQ options in a JSON array of objects containing `text` and `is_correct`. Put programming cases in a JSON array of objects containing `input_data` and `expected_output`. The Question Bank import screen lists the other type-specific fields. An upload can contain at most 500 data rows and 1 MiB. Valid rows are committed individually, and rejected rows are reported by their starting CSV line. Reimporting a valid row creates another question.

Programming authoring stores specifications and test cases. The multiple-select scoring helper is available for later grading integration. Exam delivery, code execution, and attachment uploads remain outside Phase 2.

## Phase 3 exam management

Open **Exam Management** from the staff dashboard or visit `http://localhost:5173/admin/exams/`. Django Exam permissions control viewing, creation, editing, and deletion. Staff authors also need Question viewing permission to use the existing Question Bank picker.

The wizard saves selected questions in selection order. It accepts up to 250 active questions from the exam's category. The configured counts must match the selection by type. Availability is entered in browser-local time and sent as an absolute timestamp. The API derives total marks from the selected questions for drafts and from the snapshot for published exams.

Publish creates a numbered version with the complete configuration, ordered questions, answer keys, and evaluation data. The exam preview uses an explicit allowlist that excludes answer keys and private test cases. Published exams show as expired when their end time is reached. To revise an exam, unpublish it, reopen it as a draft, edit it, and publish the next version. Only drafts with no publication history can be deleted. Duplicating creates an independent draft, retains available questions, and reports unavailable questions excluded from the copy.

The staff API uses `/api/staff/exams/` for list and creation. Exam detail supports viewing, updating, and deleting eligible drafts. The collection has a `summary/` endpoint. Exam actions are `publish/`, `unpublish/`, `reopen/`, and `duplicate/`. The `versions/` endpoint lists the publication history. Use `preview/` for the current exam or `preview/?version=1` for a historical version. Candidate exam delivery, attempt enforcement, and grading remain outside Phase 3.

The [Phase 4 implementation plan](docs/phase-4-exam-delivery.md) covers Open Portal and Invitation Only exam delivery.

## Phase 4 candidate delivery

- Enter candidate details on the home page or at `http://localhost:5173/assessment/`. For an eligible **Open Portal** publication, candidates see their available exams without requesting a verification code.
- From the staff portal, open **Invitation Management** to issue a link for an **Invitation Only** publication. Copy the link at issuance or reissue. Existing Phase 3 publications require an explicit access mode and a new publication before candidates can use them.
- For invitation-only exams without email delivery, the recipient requests verification and gives staff the request reference. Authorized staff independently verify the recipient before using **Issue verification code**. If the link is still available in the current staff page, **Copy Invite + Code** copies it with the short-lived code and its expiry.

Set `QASSESS_PUBLIC_URL` to the externally reachable frontend origin when issuing links for other devices. To enable SMTP, set `QASSESS_EMAIL_ENABLED=1` and configure `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, and `DEFAULT_FROM_EMAIL`. SMTP acceptance is shown as pending delivery. A delivery-receipt provider has not been integrated.

Run `docker compose up -d --build` to include the attempt-expiry worker. The backend enforces deadlines on every attempt request, and the worker submits closed-browser attempts with their last saved answers. The server deadline stays fixed across refreshes and device clock changes. Grading and code execution remain outside this phase.

During an exam, the browser keeps unsent edits for refresh recovery and autosaves changes to the server every 15 seconds. Evaluators can review tab visibility events in the grading detail. Switching tabs, minimizing the window, or refreshing can generate these signals.

## Phase 5 evaluation

Open **Evaluation** at `http://localhost:5173/admin/evaluations/`. Staff need `assessments.view_evaluationtask` to view the queue and results, `assessments.mark_evaluation` to save or finalize marks, and `assessments.reevaluate_evaluation` to reopen a finalized manual evaluation with a recorded reason.

Objective grading runs on manual submission and expiry. The attempt-expiry worker also grades previously submitted attempts missing an evaluation. Grading uses the exact published version on the attempt and keeps the original answers. Descriptive and programming questions require staff to finalize a manual mark, including zero where appropriate. Finalization creates a result revision only after all required questions have been marked. Reopening a finalized question preserves the earlier result and the before-and-after marking history.

Multiple-select question marks are rounded half up to two decimal places, then summed. Displayed percentages are rounded half up to two decimal places. Pass/fail uses the exact ratio of the stored marks and the published threshold. The staff endpoints are under `/api/staff/evaluations/`; candidate submission continues to return operational confirmation only.

### Programming execution boundary

Phase 5 stores the candidate source, language, and test cases through the existing attempt and snapshot. Staff can inspect those inputs and mark the question manually. The execution record stays disabled, with no application endpoint, worker, or local subprocess for running code.

A future isolated service should consume bounded jobs using a restricted service identity, create a fresh disposable environment per execution, and return only structured per-case outcomes. Enforce filesystem isolation, CPU and memory ceilings, compile and run deadlines, no network access, restricted system calls, and strict input and output limits. Verify these controls and failure behavior before enabling execution. Keep private test cases and execution diagnostics out of candidate responses.

See the [Phase 7 isolation design](docs/phase-7-programming-isolation.md) for the selected runner architecture, proposed resource limits, and enablement criteria. The current Compose configuration supports manual programming grading with automatic execution disabled.

## Phase 6 reporting

Open **Analytics and Results** from the staff portal at `http://localhost:5173/admin/reporting/`. Staff require `assessments.view_reporting` to view reports and `assessments.export_reporting` to generate or download them. Reporting is read-only. Correct marks through the Evaluation and re-evaluation workflow.

The dashboard counts started and submitted attempts separately. Expired attempts are the subset submitted automatically at the deadline. Completion is submitted divided by started. Score and pass-rate calculations use only the active finalized result revision. When an evaluation is reopened, its previous result is retained in history and excluded from finalized analytics until the new revision is finalized. Exam and question reports group by exact published version. Question response counts exclude blanks, and objective correctness measures fully correct responses among answered questions.

Date ranges are inclusive in Asia/Kolkata and use attempt start dates. Invitation counts use issuance dates. The registered population is scoped to matching attempts when attempt-specific filters are applied. Average, pass rate, and similar ratios are blank when there are no applicable records. Up to 366 observed days appear in the trend.

The `report-exports` service runs queued exports against the same report filters. CSV and XLSX support candidate, exam, category, question, and evaluation reports. PDF supports a finalized individual result, exam summary, or category summary. Files are accessible to the requester for 24 hours. Limits are 25,000 rows for CSV/XLSX, 250 rows for PDF, and 20 MiB per file. Rebuild with `docker compose up -d --build` to start the export worker.
