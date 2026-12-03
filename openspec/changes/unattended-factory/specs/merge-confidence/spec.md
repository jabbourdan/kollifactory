# Spec Delta

## Purpose

Gives the person who merges a short, structured assessment of how safe a change is to merge, and makes that assessment visible on the pull request itself.

## ADDED Requirements

### Requirement: Scored assessment in every decision
The approver's decision SHALL rate the change on five dimensions: risk, performance, security, drift from the spec, and reversibility.
Each dimension SHALL carry a concern level of `low`, `medium` or `high` and a one-sentence reason.
The decision SHALL also state an overall confidence of `high`, `medium` or `low`.

#### Scenario: Approved change
- **WHEN** the approver approves a job
- **THEN** the decision file contains all five dimensions, each with a level and a reason, and an overall confidence

#### Scenario: Escalated change
- **WHEN** the approver escalates a job
- **THEN** the decision file contains the same five dimensions and overall confidence, alongside the question for the human

### Requirement: A high concern cannot be approved
The factory SHALL refuse to treat a decision as an approval when any dimension is rated `high` or the overall confidence is `low`.
Such a job SHALL go to a human.

#### Scenario: Approve with a high security concern
- **WHEN** the decision file starts with APPROVE and rates security as `high`
- **THEN** the job does not advance toward `ready`, it goes to `needs-human`, and the reason names the security rating

### Requirement: Incomplete assessments are rejected
The factory SHALL refuse a decision that is missing a dimension, a level, a reason or the overall confidence.
The approver SHALL be asked once more, and a second incomplete decision SHALL send the job to a human.

#### Scenario: Missing dimension
- **WHEN** the decision file omits the reversibility dimension
- **THEN** the job does not advance, the approver runs once more, and the event log records the refused decision

### Requirement: Assessment is posted on the pull request
For a job with a pull request, the factory SHALL post the assessment as a PR comment when the job becomes `ready` or `needs-human`.
For a job without a pull request, the assessment SHALL be posted on the ticket.

#### Scenario: Ready job
- **WHEN** a remote-mode job becomes `ready`
- **THEN** its PR has a factory comment showing the five dimensions, their levels and reasons, and the overall confidence

#### Scenario: Local job
- **WHEN** a local-mode job becomes `ready`
- **THEN** its ticket has a factory comment showing the same assessment

### Requirement: Assessment is published as a commit status
For a job with a pull request, the factory SHALL publish a commit status named `kollifactory/merge-confidence` on the PR's head commit.
The status SHALL be success for an approval and failure for an escalation, with the overall confidence in its description.
A repository MAY require this status in branch protection.

#### Scenario: Approval
- **WHEN** an approved job's final commit is pushed
- **THEN** that commit carries a successful `kollifactory/merge-confidence` status whose description states the overall confidence

#### Scenario: New commits after approval
- **WHEN** a job that was `ready` receives feedback and the builder pushes a new commit
- **THEN** the new head commit carries no successful `kollifactory/merge-confidence` status until the approver has decided again
