# Spec Delta

## Purpose

Gives the operator one page to see what every job is doing right now, read why it did what it did, and act on it, whether the factory runs on their laptop or on a server.

## ADDED Requirements

### Requirement: One command serves the dashboard
A single factory command SHALL serve the dashboard page and a JSON API, using only python3 and its standard library.
By default it SHALL listen on the loopback address only.

#### Scenario: Local start
- **WHEN** the operator starts the server with no options
- **THEN** the dashboard opens at a loopback address and is not reachable from other machines

### Requirement: Overview of jobs and queue
The dashboard SHALL show every job with its ticket, stage, round, gate result, reviewer verdicts, CI state, cost against budget, elapsed time, and links to the ticket and PR.
It SHALL also show labeled tickets that have no job yet and whether each is waiting for a slot or a budget.
It SHALL show whether a runner is active and what triggered it.

#### Scenario: Job waiting on CI
- **WHEN** a job is in the `ci` stage with one check running
- **THEN** its card shows the `ci` stage and the running check's name

#### Scenario: Ticket on hold
- **WHEN** a labeled ticket has no job because every slot is busy
- **THEN** the dashboard lists the ticket as held for a slot

### Requirement: Job detail with timeline
Opening a job SHALL show its timeline from the event log, the files each step wrote, and every agent run with its model, duration and cost.
Each file SHALL open with its summary first, as it does today.

#### Scenario: Reading why a job escalated
- **WHEN** the operator opens a `needs-human` job
- **THEN** the timeline shows the stages in order, the refusal or failure that led to the escalation, and the decision file

### Requirement: Live agent output
For a running agent, the job detail SHALL show the agent's output as it is produced.
For a finished agent, it SHALL show the saved output.

#### Scenario: Builder in progress
- **WHEN** the operator opens a job whose builder is running
- **THEN** new builder messages and tool calls appear on the page within a few seconds of being produced, without a reload

### Requirement: The page updates itself
Changes to jobs SHALL appear on an open dashboard within a few seconds without a reload.
After a lost connection, the page SHALL reconnect by itself and SHALL show the events it missed.

#### Scenario: Stage change
- **WHEN** a job moves from `gate` to `review` while the dashboard is open
- **THEN** its card shows `review` within a few seconds

#### Scenario: Server restart
- **WHEN** the server restarts while the dashboard is open
- **THEN** the page reconnects without a reload and shows events that happened in between

### Requirement: Operator actions
From the dashboard, the operator SHALL be able to start a run for all tickets or one ticket, stop the active run, give feedback, reject a job, answer a `needs-info` question, raise a job's budget, and start or stop a job's preview.
Each action SHALL go through the same factory scripts as the command line, and a refusal SHALL be shown with the script's own message.

#### Scenario: Feedback from the page
- **WHEN** the operator submits feedback on a `ready` job from the dashboard
- **THEN** the feedback is saved for the job, a run continues the job, and the job's card shows `build`

#### Scenario: Refused action
- **WHEN** the operator tries to give feedback on a job that is still in `review`
- **THEN** nothing changes and the page shows the refusal message from the script

### Requirement: Access control
When the server listens on a non-loopback address, every request SHALL require the operator token, and the server SHALL refuse to start on such an address without a configured token.
Every state-changing request SHALL be rejected unless it carries the operator token or comes from the dashboard's own origin on loopback.

#### Scenario: No token on a public address
- **WHEN** the server is started on a non-loopback address with no operator token configured
- **THEN** it exits with a message naming the missing token

#### Scenario: Request without the token
- **WHEN** a request without the operator token reaches a server listening on a non-loopback address
- **THEN** the response is an authorization error and no job data is returned

#### Scenario: Cross-site request on loopback
- **WHEN** a page from another origin sends a state-changing request to a loopback server
- **THEN** the request is rejected and nothing changes

### Requirement: Untrusted text is shown as text
Ticket text, PR comments, agent output and file contents SHALL be displayed as text and SHALL never run as script or markup in the operator's browser.

#### Scenario: Ticket with a script tag
- **WHEN** a ticket description contains a script tag and the operator opens the job
- **THEN** the tag is displayed as literal text and nothing executes

### Requirement: Only factory files are served
The API SHALL serve files only from job folders and the dashboard's own assets.
A request for any other path SHALL be refused.

#### Scenario: Path traversal
- **WHEN** a request asks for a file path that resolves outside the job folders, such as the repository's `.env`
- **THEN** the response is an error and no file content is returned

### Requirement: Older jobs still display
Jobs created before this change, which have no event log or saved agent output, SHALL still be listed and opened.

#### Scenario: Example jobs
- **WHEN** the operator copies the example jobs into the jobs folder and opens the dashboard
- **THEN** each example job is listed with its stage and files, and its detail states that no timeline was recorded

### Requirement: Usable by keyboard and on small screens
Every dashboard action SHALL be reachable and operable by keyboard with a visible focus indicator.
The overview and job detail SHALL be readable and operable on a phone-width screen in both the light and dark theme.

#### Scenario: Keyboard only
- **WHEN** the operator uses only the keyboard
- **THEN** they can open a job, read its timeline, submit feedback and close it

#### Scenario: Phone
- **WHEN** the dashboard is opened on a 390 pixel wide screen
- **THEN** jobs are listed without horizontal scrolling and a job can be opened and acted on
