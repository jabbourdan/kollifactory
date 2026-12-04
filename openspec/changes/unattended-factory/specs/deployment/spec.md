# Spec Delta

## Purpose

Lets one operator run the factory for one project on an always-on machine they control, so tickets turn into pull requests without their laptop or a terminal being open.

## ADDED Requirements

### Requirement: A documented container recipe
The project SHALL ship a container recipe and an install path that produce a running factory for one repository: the server, the runner, Claude Code, `git`, `gh` and the project's own toolchain for its checks.
Following the documented steps on a fresh machine SHALL end with the dashboard reachable and a labeled ticket producing a pull request.

#### Scenario: Fresh machine
- **WHEN** an operator follows the deployment steps on a machine with only a container runtime, supplying their repository and credentials
- **THEN** the dashboard is reachable, the configuration check passes, and labeling a ticket leads to a draft pull request

#### Scenario: Project needs its own toolchain
- **WHEN** the project's checks need a language runtime
- **THEN** the recipe has one documented place to add it, and the checks pass on the base branch inside the container

### Requirement: Credentials come from the environment
The deployed factory SHALL read the Claude credential, the GitHub token, the Jira credentials, the operator token and the webhook secrets from the container's environment.
No credential SHALL be stored in the image or in the repository.

#### Scenario: Image inspected
- **WHEN** the built image's layers and files are inspected
- **THEN** none of them contains a credential value

### Requirement: Startup fails fast when misconfigured
On start, the deployed factory SHALL run the configuration check.
When a required credential or setting is missing or invalid, it SHALL exit with a message naming each one, before serving or running anything.

#### Scenario: Missing GitHub token
- **WHEN** the container starts in remote mode without a GitHub token
- **THEN** it exits with a message naming the missing token, and the server does not start

#### Scenario: Checks fail on the base branch
- **WHEN** the project's checks fail on the base branch inside the container
- **THEN** startup reports that the checks do not pass on the base branch and names where the log is

### Requirement: State survives restarts
Job folders, worktrees, logs and the agents' saved conversations SHALL be kept on persistent storage.
After a restart, the factory SHALL start a run by itself when any job was left unfinished, and that run SHALL continue those jobs.

#### Scenario: Container restarted mid-build
- **WHEN** the container is restarted while a builder is working
- **THEN** after it comes back, a run starts without operator action and the job continues from `build`

#### Scenario: Upgrade
- **WHEN** the operator rebuilds the image with a newer factory version and starts it on the same storage
- **THEN** existing jobs are listed with their history and unfinished ones continue

### Requirement: Clean shutdown
On a stop signal, the deployed factory SHALL end running agents, release the run lease and stop the server.

#### Scenario: Stop signal during a run
- **WHEN** the container receives a stop signal while two agents are running
- **THEN** both agent processes end, the lease is released, and the container exits within its stop timeout

### Requirement: Not exposed without protection
The recipe SHALL expose the server to other machines only over an encrypted connection and only with the operator token required.
Webhook endpoints SHALL be the only paths reachable without the operator token, and they SHALL require their own secret.

#### Scenario: Plain request from outside
- **WHEN** a request without the operator token reaches the deployed dashboard from another machine
- **THEN** it receives an authorization error

#### Scenario: Default recipe
- **WHEN** the recipe is started as documented
- **THEN** the server is not reachable from other machines over an unencrypted connection

### Requirement: Health can be checked
The server SHALL expose a health endpoint that needs no token, reveals no job data, and reports whether the server is up and whether a runner is active.

#### Scenario: Health probe
- **WHEN** a monitoring probe requests the health endpoint without a token
- **THEN** it receives a success response with the server status and no job, ticket or credential data

### Requirement: Local use is unchanged
Everything in the factory SHALL keep working on a laptop without a container: the runner from the command line or the skill, and the dashboard on loopback.

#### Scenario: Laptop
- **WHEN** an operator installs the factory in a project on their laptop and runs it from Claude Code without any container
- **THEN** jobs run through the pipeline and the dashboard works on loopback
