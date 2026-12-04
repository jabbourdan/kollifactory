# Spec Delta

## Purpose

Keeps a job working after its pull request is pushed until the repository's own remote checks are green, so a PR marked ready is one a person can actually merge.

## ADDED Requirements

### Requirement: Ready means the remote checks passed
A remote-mode job SHALL NOT become `ready` until every check reported on the PR's head commit has completed successfully.
While it waits, the job SHALL be in a stage named `ci`.
Checks named in `ci.ignore` and the factory's own `kollifactory/merge-confidence` status SHALL NOT be waited for.

#### Scenario: All checks pass
- **WHEN** an approved job's final commit is pushed and every check on it completes successfully
- **THEN** the job moves from `ci` to `ready` and its PR is marked ready for review

#### Scenario: A check is still running
- **WHEN** an approved job's final commit is pushed and one check is still in progress
- **THEN** the job stays in `ci` and its PR stays a draft

### Requirement: A failed check goes back to the builder
When a check on the head commit fails, the factory SHALL save the names of the failed checks and the failing part of their logs in the job's round folder.
The job SHALL return to the build stage for a new round, and the builder SHALL be pointed at that saved report.

#### Scenario: Test job fails on CI
- **WHEN** a job is in `ci`, the check `test` fails, and the job has rounds left
- **THEN** the round folder holds a CI report naming `test` with its failing log, the job is in `build` for the next round, and the builder is told to read that report

#### Scenario: Fix is reviewed again
- **WHEN** the builder pushes a fix for a failed check
- **THEN** the fix passes the gate, the reviewers and the approver again before the job returns to `ci`

### Requirement: CI failures count against the round limit
A CI failure SHALL consume a build round.
When a check fails in the job's last allowed round, the job SHALL go to `needs-human` with the failed checks as the reason.

#### Scenario: Last round fails on CI
- **WHEN** a job in its last allowed round has a failed check
- **THEN** the job is `needs-human`, the reason names the failed checks, and no builder starts

### Requirement: Waiting is bounded
The factory SHALL stop waiting when checks are still incomplete `ci.timeout_minutes` after the push.
The job SHALL then go to `needs-human` with the names of the incomplete checks.

#### Scenario: Stuck check
- **WHEN** a check has not completed `ci.timeout_minutes` after the final push
- **THEN** the job is `needs-human` and the reason names that check and the timeout

### Requirement: Repositories without CI are not blocked
When no check appears on the head commit within `ci.grace_seconds` of the push, the factory SHALL treat the job as having no remote checks and SHALL let it become `ready`.
The event log SHALL record that no checks were found.

#### Scenario: No CI configured
- **WHEN** a job's final commit is pushed to a repository with no CI and `ci.grace_seconds` pass with no check reported
- **THEN** the job becomes `ready` and its event log records that no remote checks were found

### Requirement: Waiting on CI does not block other jobs
A job in `ci` SHALL NOT count against the `concurrency` limit.
A job returning from `ci` to `build` SHALL wait for a free slot like any other job.

#### Scenario: Slot freed while waiting
- **WHEN** `concurrency` is 1, one job is in `ci`, and another labeled ticket is queued
- **THEN** the queued ticket starts

#### Scenario: CI fails while all slots are busy
- **WHEN** a job's check fails while `concurrency` other jobs are running agents
- **THEN** the job is held and starts its build round when a slot frees

### Requirement: Local mode skips CI
A local-mode job SHALL NOT enter the `ci` stage.

#### Scenario: Local job approved
- **WHEN** a local-mode job is approved and passes the gate after syncing with the base
- **THEN** it becomes `ready` without waiting for any remote check
