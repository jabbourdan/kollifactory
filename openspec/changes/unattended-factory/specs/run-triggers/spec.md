# Spec Delta

## Purpose

Defines the ways a factory run can be started and what each must prove before it is accepted, so the factory can react to events without widening who is able to make it build something.

## ADDED Requirements

### Requirement: Every trigger starts the same run
A run SHALL be startable from the command line, the `/kollifactory` skill, a schedule, a Jira webhook, a GitHub webhook, the dashboard, and an authenticated HTTP request.
Every trigger SHALL start the same runner, and the factory log SHALL record which trigger started each run.

#### Scenario: Run from the dashboard
- **WHEN** the operator presses the run button on the dashboard
- **THEN** the runner starts and the factory log records the trigger as `dashboard`

#### Scenario: Run from the command line
- **WHEN** the operator runs the runner command in a terminal
- **THEN** the runner starts and the factory log records the trigger as `cli`

### Requirement: A trigger decides nothing
A trigger SHALL only cause a run to start.
What the run builds SHALL be determined by the runner reading Jira and GitHub itself, never by the content of the trigger.

#### Scenario: Webhook names an unlabeled ticket
- **WHEN** a correctly signed Jira webhook reports a change to a ticket that does not carry the queue label
- **THEN** a run may start, and that run creates no job for the ticket

#### Scenario: Webhook claims CI passed
- **WHEN** a correctly signed GitHub webhook says a check succeeded
- **THEN** the job leaves `ci` only if the runner's own reading of the PR shows every check successful

### Requirement: Triggers during a run are not lost
A trigger that arrives while a runner is active SHALL NOT start a second runner.
The active runner SHALL look for new work again before it exits, so work announced by that trigger is picked up.

#### Scenario: Label added during a run
- **WHEN** a webhook for a newly labeled ticket arrives while a runner is working on another job
- **THEN** no second runner starts, and the active runner creates the new ticket's job before it exits

#### Scenario: Duplicate delivery
- **WHEN** the same webhook is delivered twice
- **THEN** at most one runner is active and no job is created or advanced twice

### Requirement: Schedule
When `triggers.schedule_minutes` is set, the server SHALL start a run at that interval.
A scheduled run that finds nothing to do SHALL exit without starting any agent.

#### Scenario: Reply arrives between runs
- **WHEN** a ticket author answers a `needs-info` question and the schedule next fires
- **THEN** that run continues the job from intake

#### Scenario: Nothing to do
- **WHEN** the schedule fires and no job has work it can do
- **THEN** the run exits without starting any agent

### Requirement: Jira webhook
The server SHALL accept Jira webhook deliveries at a dedicated endpoint.
A delivery SHALL be accepted only when it carries the configured Jira webhook secret, and an accepted delivery SHALL start a run.

#### Scenario: Valid delivery
- **WHEN** a Jira delivery with the correct secret arrives
- **THEN** the response is a success and a run starts or the active run is told to look again

#### Scenario: Wrong secret
- **WHEN** a Jira delivery with a wrong or missing secret arrives
- **THEN** the response is an authorization error, no run starts, and the factory log records the rejection

### Requirement: GitHub webhook
The server SHALL accept GitHub webhook deliveries at a dedicated endpoint.
A delivery SHALL be accepted only when its signature matches the configured GitHub webhook secret, and an accepted delivery for check, review, comment or pull request events SHALL start a run.

#### Scenario: Check finished
- **WHEN** a correctly signed delivery reports a completed check on a job's PR
- **THEN** a run starts or the active run is told to look again

#### Scenario: Bad signature
- **WHEN** a delivery arrives whose signature does not match
- **THEN** the response is an authorization error, no run starts, and the factory log records the rejection

### Requirement: Unconfigured webhooks are closed
A webhook endpoint whose secret is not configured SHALL reject every delivery.

#### Scenario: No GitHub secret set
- **WHEN** a delivery reaches the GitHub endpoint and no GitHub webhook secret is configured
- **THEN** the response is an error and no run starts

### Requirement: HTTP trigger
The server SHALL accept a request to start a run, optionally for one ticket key, when it carries the operator token.

#### Scenario: Authenticated request for one ticket
- **WHEN** a request with the operator token asks to run a labeled ticket's key
- **THEN** a run starts for that ticket and the response says so

#### Scenario: No token
- **WHEN** a run request arrives without the operator token
- **THEN** the response is an authorization error and no run starts

### Requirement: Triggers do not widen trust
Whatever started a run, only tickets carrying the queue label SHALL be built, and only comments from trusted authors SHALL be acted on.

#### Scenario: Stranger comments on a public PR
- **WHEN** a user without write access comments on a job's PR and GitHub delivers a correctly signed webhook for it
- **THEN** a run may start, and that run starts no build round for the comment
