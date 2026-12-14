# Phase 7 · Programming execution boundary

## Current configuration

The inspected Docker Desktop engine defaults to `runc` and lists `io.containerd.runc.v2`, `nvidia`, and `runc`. This workspace has no configured gVisor runtime or independently verified microVM runner. Automated execution stays disabled. The Compose services continue to run QAssess, the database, and the existing expiry and reporting workers.

Candidates can submit source as text. Staff can inspect that source and the attempt's frozen test cases and assign manual marks through the existing audited workflow. Python, Java, C, and C++ are available for manual authoring. The disabled-state database constraints reject queued states and fabricated case results or pass/fail counts. The evaluation screen explains why the runner is unavailable. Candidate responses continue to omit hidden cases, execution output, and grades.

## Isolation choice

Choose gVisor on a dedicated Linux runner host for the first implementation. It provides a separate application kernel for the workload and integrates with Docker through the explicitly selected `runsc` runtime. Its syscall compatibility, host cgroup limits, and network boundaries need verification on the actual host and images. [gVisor security model](https://gvisor.dev/docs/architecture_guide/security/) · [gVisor Docker integration](https://gvisor.dev/docs/user_guide/quick_start/docker/)

Firecracker is an alternative for hosts with Linux KVM and supported hardware. Its microVM approach adds guest kernel, filesystem image, and jailer operations. No Firecracker host was available for verification in this workspace. [Firecracker requirements and jailer guidance](https://github.com/firecracker-microvm/firecracker/blob/main/docs/getting-started.md)

## Proposed service boundary

```mermaid
flowchart LR
    A[QAssess submission and evaluation] -->|Narrow authenticated job API| B[Runner broker on dedicated Linux host]
    B -->|Bounded source and one case input| C[Disposable runsc sandbox]
    C -->|Bounded stdout and exit metadata| B
    B -->|Versioned per-case outcomes| A
```

The broker receives only the job data it needs. It has no direct access to the QAssess database, candidate sessions, or application credentials. The sandbox has no network, Docker socket, host mounts, shared writable directories, application secrets, or other jobs' files. Keep expected outputs in the broker. Run compilation in isolation too. Run cases in fresh environments from immutable artifacts and destroy the environments after success, failure, timeout, or lease loss.

Prebuild and digest-pin the Linux images and toolchains before enabling any language. Initial intended version lines are Python 3.12, Java 21, and GCC 14 for C and C++. No execution images or toolchain versions have been qualified in this deployment. A production-quality manifest needs the image digest, architecture, compiler or interpreter version, and verified policy revision. Dependency installation is outside the job lifecycle.

## Proposed resource policy

These are starting ceilings for qualification on the dedicated runner. They are not active limits on candidate execution.

| Resource | Initial ceiling |
|---|---|
| Runtime per case | 2 CPU seconds, 5 wall-clock seconds |
| Compilation | 10 CPU seconds, 20 wall-clock seconds |
| Total job time | 90 wall-clock seconds |
| Memory and processes | 256 MiB per native or Python run, 512 MiB for Java and compilation, 32 processes/threads per sandbox |
| Storage | Read-only base, 64 MiB private temporary storage, 8 MiB per file |
| Input and output | 64 KiB UTF-8 source, 32 KiB stdin per case, 32 KiB each for stdout and stderr |
| Cases and concurrency | 30 frozen cases, one active job per worker initially |

Use a non-root workload identity, drop capabilities, and apply the qualified syscall profile and host quotas. Treat wall, CPU, memory, output, and compilation limit failures as explicit outcomes. Preserve space and blank lines in comparison. Normalize CRLF to LF and allow a single terminating newline. Classify accepted, wrong answer, compilation error, runtime error, time limit, memory limit, and infrastructure error separately. Use published samples for public examples and keep frozen grading cases private.

## Grading and operational contract

- Use the attempt ID, snapshot question ID, and grading revision as the unique job key. Validate ownership and frozen version before dispatch. Use atomic leases and a fencing token to reject stale results, and make result recording and marking idempotent.
- With the current unweighted case model, propose equal case weights and a score based on accepted cases, capped at the published maximum. Infrastructure errors must remain distinguishable from wrong answers and route to retry or manual review. Leave any finalized manual mark intact. Re-evaluation must explicitly open a new grading revision and retain prior results and audit history.
- Fail closed if the runtime, digest, or isolation policy differs from the qualified configuration. Bound retries, move exhausted infrastructure failures to a dead-letter state, expose worker health and queue age, and run cleanup after worker interruption. Log job IDs and policy outcomes without source, case data, credentials, or candidate identifiers.
- Keep compilation messages, bounded diagnostics, resource metrics, and private per-case outcomes staff-only. Preserve the candidate submission confirmation and the existing manual adjustment permissions.

## Verification required before enablement

Qualify runtime selection, filesystem boundaries, secret and socket exclusion, network denial, per-case and cross-job isolation, process and resource limits, bounded output, compile and run timeouts, concurrency, duplicate result handling, and cleanup after interruption on the actual dedicated host. Verify Python, Java, C, and C++ separately. Tests of the disabled state in QAssess do not qualify a sandbox or its resource controls.
