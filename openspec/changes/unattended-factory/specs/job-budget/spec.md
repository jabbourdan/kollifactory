# Spec Delta

## Purpose

Limits how much a job and a day of jobs can spend on agents, so automatic repair and feedback loops cannot run up cost while nobody is watching.

## ADDED Requirements

### Requirement: Job cost is the sum of its agent runs
The cost of a job SHALL be the sum of the cost reported by every agent run of that job, across all rounds and across runner restarts.
The cost SHALL be shown in the job summary and on the dashboard.

#### Scenario: Cost survives a restart
- **WHEN** a job runs intake and spec, the runner is killed, and a new run finishes the job
- **THEN** the job's cost includes the agents from before and after the restart

### Requirement: Per-job budget
Each job SHALL have a budget in US dollars, taken from `budget.per_job_usd` in the factory config when the job is created.
A config value of `null` SHALL mean the job has no budget.

#### Scenario: Job created with the configured budget
- **WHEN** a job is created while `budget.per_job_usd` is 15
- **THEN** the job records a budget of 15 dollars

### Requirement: No agent starts over budget
Before starting any agent for a job, the factory SHALL compare the job's cost with its budget.
When the cost has reached the budget, the factory SHALL NOT start the agent and SHALL move the job to `needs-human` with the cost and budget as the reason.

#### Scenario: Budget reached between rounds
- **WHEN** a job with a 15 dollar budget has cost 15.20 dollars and its review asks for changes
- **THEN** no builder starts, the job is `needs-human`, and the reason states the cost and the budget

### Requirement: An agent run cannot overshoot the budget
Each agent run SHALL be capped at the job's remaining budget.
When an agent is stopped by that cap, the job SHALL move to `needs-human` and the stop SHALL be recorded in the event log.

#### Scenario: Builder hits the cap mid-run
- **WHEN** a job has 2 dollars of budget left and its builder run reaches 2 dollars
- **THEN** the builder is stopped, the job is `needs-human`, and the event log records that the budget cap stopped the builder

### Requirement: Operator can raise a budget
The operator SHALL be able to raise the budget of a job.
A job stopped for budget SHALL only return to work after its budget has been raised above its cost.

#### Scenario: Feedback without raising the budget
- **WHEN** the operator gives feedback on a job that is `needs-human` because of its budget, without raising the budget
- **THEN** the feedback is refused with a message naming the cost and the budget

#### Scenario: Budget raised
- **WHEN** the operator raises that job's budget above its cost and gives feedback
- **THEN** the job starts a new build round

### Requirement: Daily budget
When `budget.per_day_usd` is set, the factory SHALL NOT start a new job or a new round once the cost of all agent runs started that UTC day has reached it.
Jobs held this way SHALL stay in their stage and resume on the first run of the next day.

#### Scenario: Daily budget reached
- **WHEN** the day's agent cost has reached `budget.per_day_usd` and a new labeled ticket is queued
- **THEN** no job is created for it, the queue shows it as held for the daily budget, and the event log records the hold
