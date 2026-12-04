# Spec Delta

## Purpose

Records everything that happens to a job and everything its agents print, so a person can see what the factory did and why, both while it runs and long after.

## ADDED Requirements

### Requirement: Every job has an append-only event log
Each job folder SHALL hold an event log to which the factory appends one entry per event and which it never rewrites.
Each entry SHALL carry a UTC timestamp, an event type, the job id and the data of that event.

#### Scenario: Job runs to ready
- **WHEN** a job goes from intake to `ready`
- **THEN** its event log holds, in order, an entry for every stage it entered, each with a timestamp

#### Scenario: Entries are never changed
- **WHEN** a job runs another round after feedback
- **THEN** the entries written before the feedback are byte-for-byte unchanged and the new entries follow them

### Requirement: What is logged
The event log SHALL record every stage change, every refused transition with its reason, every gate result, every CI result, every agent start and finish, every budget stop, every collected PR comment batch and every operator action.
An agent finish entry SHALL include the agent, round, model, duration, cost and the first line of the file it wrote.

#### Scenario: Refused transition
- **WHEN** a script refuses to advance a job because its build file does not say it is ready
- **THEN** the event log has a refusal entry with the attempted stage and the refusal message

#### Scenario: Agent finished
- **WHEN** the code reviewer finishes with `VERDICT: PASS`
- **THEN** the event log has a finish entry naming the reviewer, its round, model, duration, cost and that verdict line

#### Scenario: Operator action
- **WHEN** the operator rejects a job from the dashboard
- **THEN** the event log has an entry recording the rejection and that it came from the dashboard

### Requirement: The timeline can be rebuilt from the log
The event log alone SHALL be enough to reconstruct the job's sequence of stages, rounds, verdicts and costs.

#### Scenario: Reading only the log
- **WHEN** a reader has a finished job's event log and none of its other files
- **THEN** the reader can list each stage the job entered, when, each agent that ran, its verdict and its cost

### Requirement: Agent output is saved per run
The full output of every agent run SHALL be saved in the job folder, identified by round, agent and attempt.
The saved output SHALL be readable while the agent is still running.

#### Scenario: Watching a builder
- **WHEN** a builder has been working for two minutes
- **THEN** its saved output already contains the messages and tool calls it has produced so far

#### Scenario: Retried agent
- **WHEN** an agent fails and is run a second time
- **THEN** the output of both attempts is saved separately

### Requirement: Credentials are not written to logs
The factory SHALL replace the values of its credentials with a redaction marker before writing agent output, check output or event data.

#### Scenario: Output echoes a token
- **WHEN** a command run by an agent prints the value of a factory credential
- **THEN** the saved output shows a redaction marker where the value was

### Requirement: Runs are logged at factory level
The factory SHALL keep a factory-level log of each run: when it started, what triggered it, which jobs it touched and when it ended.
Events that belong to no job, such as a refused second runner or a rejected webhook, SHALL be recorded there.

#### Scenario: Scheduled run
- **WHEN** a run is started by the schedule and touches two jobs
- **THEN** the factory log has a run entry with trigger `schedule`, both job ids, and start and end times

#### Scenario: Rejected webhook
- **WHEN** a webhook arrives with an invalid signature
- **THEN** the factory log records the rejection and its source, and no run entry is created

### Requirement: Logs outlive the worktree
A job's event log and saved agent output SHALL remain after the job reaches `merged` or `rejected` and its worktree is removed.

#### Scenario: Merged job
- **WHEN** a job's PR is merged and the factory removes its worktree
- **THEN** the job's event log and agent output are still in its job folder
