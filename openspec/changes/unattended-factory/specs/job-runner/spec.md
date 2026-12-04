# Spec Delta

## Purpose

Runs the factory's pipeline for every queued ticket without a person or a chat session driving it, in a way that is deterministic, resumable and safe to start from anywhere.

## ADDED Requirements

### Requirement: One command runs the pipeline
A single runner command SHALL work through every open ticket carrying the queue label, creating jobs for new tickets and continuing unfinished jobs, up to `concurrency` jobs with agents running at once.
Given a ticket key, it SHALL work on that ticket only.
It SHALL exit when no job has work it can do.

#### Scenario: Drain the queue
- **WHEN** the runner starts with two labeled tickets and `concurrency` 2
- **THEN** both tickets get jobs, both run through the pipeline, and the runner exits once each job is `ready`, `needs-info`, `needs-human`, `rejected` or `merged`

#### Scenario: One ticket
- **WHEN** the runner is started with the key of a labeled ticket
- **THEN** only that ticket's job is worked on

#### Scenario: Unlabeled ticket
- **WHEN** the runner is started with the key of a ticket that does not carry the queue label
- **THEN** no job is created and the runner reports that the ticket is not labeled

### Requirement: The next step is decided by files and scripts
The runner SHALL choose each job's next step only from the job's stage, the first line of the files its agents wrote, and the results of the factory scripts.
No language model SHALL decide which step runs next.

#### Scenario: Reviewer asks for changes
- **WHEN** one reviewer's file starts with `VERDICT: CHANGES` and the others with `VERDICT: PASS`
- **THEN** the job returns to `build` for the next round without any model being asked what to do

### Requirement: Each agent is its own process
The runner SHALL start each agent as a separate headless process with that agent's definition, model and tool limits.
Reviewers of one round SHALL run in parallel, and the job SHALL advance only after all of them have finished.

#### Scenario: Three reviewers
- **WHEN** a job is routed to the code, ux and ui reviewers
- **THEN** three reviewer processes run at the same time and the job leaves `review` only after all three review files exist

### Requirement: One runner per checkout
At most one runner SHALL be active for a checkout.
A second runner started while one is active SHALL exit without touching any job and SHALL report the active runner.
A lease left by a runner that is no longer alive SHALL be taken over.

#### Scenario: Second runner
- **WHEN** a runner is started while another is active
- **THEN** the second exits with a message identifying the active one, and no agent is started twice

#### Scenario: Crashed runner
- **WHEN** a runner was killed without releasing its lease and a new runner starts
- **THEN** the new runner takes the lease and continues the jobs

### Requirement: Runs resume without redoing finished work
After a runner stops for any reason, the next run SHALL continue every unfinished job from its stage.
A step whose output file already exists for the current round SHALL NOT be run again.

#### Scenario: Killed during review
- **WHEN** a runner is killed after two of three reviewers wrote their files and a new runner starts
- **THEN** only the third reviewer runs before the job advances

### Requirement: The builder keeps its context across rounds
Within a job, each builder round SHALL continue the same builder conversation.
When that conversation cannot be continued, a new builder SHALL start and SHALL be told that it is resuming existing work.

#### Scenario: Second round
- **WHEN** a job enters its second build round under the same runner or a later one
- **THEN** the builder continues its first-round conversation

#### Scenario: Conversation lost
- **WHEN** the builder's earlier conversation is no longer available
- **THEN** a new builder starts with a note that it is resuming, and the job continues

### Requirement: Failed agents are retried once, then escalated
When an agent exits with an error, exceeds `agents.timeout_minutes`, or finishes without writing its file, the runner SHALL run it once more.
A second failure SHALL move the job to `needs-human` with the failure as the reason.

#### Scenario: Agent times out twice
- **WHEN** the spec writer exceeds `agents.timeout_minutes` on two consecutive attempts
- **THEN** the job is `needs-human` and the reason states that the spec writer timed out

### Requirement: Scripts hold the credentials, agents do not
Every push, pull request change, PR comment, commit status and ticket change SHALL be performed by the factory scripts.
Agent processes and the project's checks SHALL run without the GitHub, Jira, operator or webhook credentials in their environment.

#### Scenario: Builder finishes a round
- **WHEN** the builder commits its work and reports it ready in a remote-mode job
- **THEN** the factory scripts push the branch and, on the first round, open the draft PR

#### Scenario: Checks print their environment
- **WHEN** the project's checks print every environment variable
- **THEN** the output contains none of the GitHub, Jira, operator or webhook credentials

### Requirement: Agents never wait for permission
Agent processes SHALL run with a fixed set of allowed tools and SHALL never wait for an interactive permission prompt.
A tool call outside that set SHALL be denied.

#### Scenario: Intake tries to run a shell command
- **WHEN** the intake agent, which has no shell tool, attempts to run a command
- **THEN** the call is denied, nothing waits for input, and the agent continues or fails

### Requirement: A run can be stopped
The operator SHALL be able to stop the active runner.
Stopping SHALL end its agent processes, release the lease, and leave every job resumable.

#### Scenario: Stop during build
- **WHEN** the operator stops the runner while a builder is working
- **THEN** the builder process ends, the lease is released, the job stays in `build`, and the next run continues it

### Requirement: The skill is a front-end to the runner
`/kollifactory run` and `/kollifactory run <KEY>` SHALL start the runner and report its result.
`/kollifactory <anything>` SHALL keep answering questions and passing feedback, rejections and answers through the factory scripts.

#### Scenario: Slash command
- **WHEN** the operator types `/kollifactory run` in Claude Code
- **THEN** the runner starts, and the session reports each job's outcome when the runner exits

#### Scenario: Feedback in conversation
- **WHEN** the operator types `/kollifactory the button on AI6-12 should be blue`
- **THEN** the feedback is saved for that job through the scripts and a run continues the job
