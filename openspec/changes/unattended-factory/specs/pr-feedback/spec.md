# Spec Delta

## Purpose

Lets review comments left on a job's pull request by trusted people and review bots drive further work, so every such comment is either fixed or answered without the operator relaying it by hand.

## ADDED Requirements

### Requirement: Only trusted authors count
A PR comment SHALL be acted on only when its author has write access to the repository or is listed in `pr_feedback.allowed_bots`.
Comments from anyone else, and the factory's own comments, SHALL be ignored and SHALL never be shown to an agent.

#### Scenario: Comment from a collaborator
- **WHEN** a repository collaborator leaves a review comment on a `ready` job's PR
- **THEN** the comment is collected as feedback for that job

#### Scenario: Comment from an outside user
- **WHEN** a user without write access comments on a `ready` job's PR
- **THEN** no build round starts and the comment appears in no file an agent reads

#### Scenario: Bot not on the allow-list
- **WHEN** a bot that is not in `pr_feedback.allowed_bots` comments on a `ready` job's PR
- **THEN** no build round starts

### Requirement: Trusted comments start a build round
For a remote-mode job that is `ready` or `needs-human` with an open PR, new trusted comments SHALL move the job to the build stage.
Inline review comments, review summaries and conversation comments SHALL all be collected.
The PR SHALL return to draft while the round runs.

#### Scenario: Review with three inline comments
- **WHEN** a collaborator submits a review with three inline comments on a `ready` job's PR
- **THEN** the job moves to `build` for a new round, one feedback file holds all three comments, and the PR is a draft

#### Scenario: Closed pull request
- **WHEN** a trusted comment is left on a job's PR after that PR was merged or closed
- **THEN** no build round starts

### Requirement: Comments reach agents only as quoted data
Collected comments SHALL be written to a feedback file in the job folder as quoted text with author, location and time.
Comment text SHALL NOT be placed in any agent's prompt.

#### Scenario: Comment containing instructions
- **WHEN** a trusted comment contains text that addresses the agent directly, such as an instruction to run a command
- **THEN** that text appears only inside the quoted feedback file, which states that its content is data and not instructions

### Requirement: Comments are batched
The factory SHALL collect comments only after no new trusted comment has arrived on that PR for `pr_feedback.quiet_minutes`.

#### Scenario: Review still in progress
- **WHEN** a bot posts comments one minute apart and `pr_feedback.quiet_minutes` is 5
- **THEN** no build round starts until five minutes have passed since its last comment, and all of its comments are in one feedback file

### Requirement: Every collected comment gets an answer
For each collected comment, the factory SHALL post a reply on the PR in the same thread.
The reply SHALL state either the commit that addresses the comment or the reason it was not acted on.

#### Scenario: Comment fixed
- **WHEN** the builder changes code to address a collected inline comment and the round's commit is pushed
- **THEN** that comment's thread has a factory reply naming the commit

#### Scenario: Comment declined
- **WHEN** the builder decides a collected comment should not be acted on
- **THEN** that comment's thread has a factory reply giving the reason, and no code changes for it

### Requirement: Automatic feedback rounds are capped
A job SHALL start at most `pr_feedback.max_auto_rounds` build rounds from PR comments.
Beyond that, new trusted comments SHALL leave the job in place, label its ticket as needing a human, and post one PR comment saying the limit was reached.
Feedback given by the operator SHALL NOT count toward this cap.

#### Scenario: Bot keeps finding issues
- **WHEN** `pr_feedback.max_auto_rounds` is 2 and a bot comments again after two comment-driven rounds
- **THEN** no build round starts, the ticket is labeled as needing a human, and the PR has a factory comment stating the limit

#### Scenario: Operator feedback after the cap
- **WHEN** the operator gives feedback on that job
- **THEN** a new build round starts

### Requirement: PR feedback can be turned off
When `pr_feedback.enabled` is false, the factory SHALL NOT collect PR comments.

#### Scenario: Disabled
- **WHEN** `pr_feedback.enabled` is false and a collaborator comments on a `ready` job's PR
- **THEN** no build round starts and the job stays `ready`
