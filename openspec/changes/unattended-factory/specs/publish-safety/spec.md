# Spec Delta

## Purpose

Defines what the gate refuses to let a job branch publish even when the project's checks pass, so an agent cannot ship a change that is unsafe by its shape.

## ADDED Requirements

### Requirement: Forbidden paths
The gate SHALL fail a job branch that adds, modifies, renames or deletes any file matching a `forbidden_paths` pattern in the factory config.
The default patterns SHALL include the repository's CI workflow definitions.
This is separate from `protected_paths`, which only blocks changes to files that already exist.

#### Scenario: Branch adds a new CI workflow
- **WHEN** a job branch adds `.github/workflows/deploy.yml` and the project's checks pass
- **THEN** the gate verdict is FAIL and the gate report names `.github/workflows/deploy.yml` as a forbidden path

#### Scenario: Branch touches nothing forbidden
- **WHEN** a job branch changes only files outside every forbidden and protected pattern and the project's checks pass
- **THEN** the gate verdict is PASS

### Requirement: No symlinks or submodules
The gate SHALL fail a job branch that adds a symbolic link or a git submodule, or that changes an existing file into one.

#### Scenario: Branch adds a symlink
- **WHEN** a job branch adds a file that git records as a symbolic link
- **THEN** the gate verdict is FAIL and the gate report names the file and says it is a symbolic link

#### Scenario: Branch adds a submodule
- **WHEN** a job branch adds a git submodule
- **THEN** the gate verdict is FAIL and the gate report names the submodule path

### Requirement: Size limits
The gate SHALL fail a job branch that changes more files than `publish.max_changed_files`, or that adds or modifies a file larger than `publish.max_file_bytes`.
Both limits SHALL have defaults and SHALL be configurable.

#### Scenario: Oversized file
- **WHEN** a job branch adds a file larger than `publish.max_file_bytes`
- **THEN** the gate verdict is FAIL and the gate report names the file, its size and the limit

#### Scenario: Too many files
- **WHEN** a job branch changes more files than `publish.max_changed_files`
- **THEN** the gate verdict is FAIL and the gate report states the count and the limit

### Requirement: Limits come from the base, not the branch
The gate SHALL read forbidden paths, protected paths and size limits from the main checkout, never from the job branch.

#### Scenario: Branch tries to relax its own limits
- **WHEN** a job branch edits the factory config to raise `publish.max_file_bytes` and also adds a file above the original limit
- **THEN** the gate verdict is FAIL, and the report lists both the changed config file and the oversized file

### Requirement: Violations are reported like failed checks
The gate SHALL list every publish violation in the round's gate report, and the builder SHALL receive that report for the next round the same way it receives a failing check log.
Publish checks SHALL run in the gate before review and again in the gate after the branch is synced with the base.

#### Scenario: Builder is told what to undo
- **WHEN** the gate fails only because of a publish violation and the job has rounds left
- **THEN** the job returns to the build stage and the next builder run is pointed at the gate report naming the violation

#### Scenario: Violation introduced by the final sync
- **WHEN** the gate that runs after syncing with the base finds a publish violation
- **THEN** the job goes to `needs-human` with the violation as the reason and the PR is not marked ready
