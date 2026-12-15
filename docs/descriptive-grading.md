# Descriptive grading in isolated staging

QAssess can request a grading proposal for a submitted, nonblank descriptive answer when its published question has automatic mode. The worker receives question content and answers from the frozen attempt. Candidate identity fields stay out of the request. Use synthetic answers in staging, since free-form responses can contain personal information.

Set these values in the local Compose environment.

| Variable | Value |
| --- | --- |
| `DESCRIPTIVE_GRADING_PROVIDER` | `openai` |
| `DESCRIPTIVE_GRADING_MODEL` | An API model available to your account with strict Structured Outputs |
| `DESCRIPTIVE_GRADING_API_KEY` | The worker's API credential, kept outside Git |
| `DESCRIPTIVE_GRADING_TIMEOUT` | Request timeout in seconds, from 1 to 60. Default 20. |

```powershell
docker compose --profile descriptive-grading up -d --build
docker compose logs --tail 100 descriptive-grading
```

Missing configuration leaves new answers awaiting staff review. With the provider enabled, the worker polls PostgreSQL every five seconds and retries transient failures up to three total attempts with backoff. Expired leases allow another worker to reclaim interrupted work. A duplicate provider request is possible after a crash, but a late result cannot replace a newer claim or a staff mark. Provider failures leave the awarded mark empty.

Open the attempt in **Evaluations** to read the proposal. **Use proposed marks** fills the mark field so an evaluator can accept or edit it, add comments, and finalize using the existing workflow. Proposed marks and provider metadata are audited independently from the final staff mark. Provider output does not contain calibrated confidence, so every proposal requires staff review.

The production Compose topology needs a dedicated worker with approved outbound access before enabling this integration. Validate the configured model with representative synthetic answers before considering operational use. Candidate source code execution remains disabled.
