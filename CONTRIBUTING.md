# Contributing to Redoubt

Thank you for your interest in contributing to Redoubt!

Contributions of all kinds are welcome, including bug fixes, new features, security improvements, documentation, and suggestions.

This document describes how to contribute to the project.

## 1. Getting Started

Before contributing, make sure you have:

- Git installed.
- Python 3.12.
- A working development environment.
- Basic familiarity with Python and Git.

### Clone the repository

```bash
git clone https://github.com/FreyFlyy/Redoubt.git
cd Redoubt
```

### Set up a virtual environment

```bash
python -m venv .venv
```

Activate it:

**Linux:**
```bash
source .venv/bin/activate
```

**Windows (PowerShell):**
```powershell
& ".\.venv\Scripts\Activate.ps1"
```

### Install dependencies

```bash
python -m pip install --require-hashes -r requirements-dev.txt
```

`requirements-dev.txt` pins both runtime dependencies and the test tools used by CI with SHA-256 hashes.

## 2. Making Changes

Before implementing significant changes, consider opening an issue to discuss your proposal.

This helps avoid duplicated work and ensures that proposed changes align with the project's direction.

You are welcome to work on:

- Bug fixes.
- New features.
- Performance improvements.
- Security improvements.
- Documentation.
- Tests and test coverage.

Looking for a small task to get started? Browse the open issues labeled [`good first issue`](https://github.com/FreyFlyy/Redoubt/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).

Keep changes focused and avoid introducing unrelated modifications.

## 2.1. Coding Style Standards

Contributions must generally comply with the standard style guides for the primary languages used in Redoubt:

- **Python**: [PEP 8](https://peps.python.org/pep-0008/) (style) and [PEP 257](https://peps.python.org/pep-0257/) (docstrings).

The project-specific rules below take precedence.

### 2.1.1. Layout
- 4-space indentation, lines of at most 120 characters.
- Every module starts with a docstring stating its purpose.
- Imports are grouped as standard library, third-party, local, separated by blank lines. Local imports are relative (`from . import protocol as proto`).
- Function-level imports are allowed only to break circular dependencies, with a comment or helper making this clear.
- Module sections and class method groups are introduced by `## Section name`, preceded by two blank lines.

### 2.1.2. Naming
- `snake_case` for functions and variables, `PascalCase` for classes, `UPPER_SNAKE_CASE` for constants.
- Internal helpers are prefixed with `_`.
- No magic numbers: use named constants, with the unit in the name (`_SECONDS`, `_BYTES`) or in a comment.

### 2.1.3. Types, docstrings, comments
- New and modified functions have type hints for parameters and return value.
- Public classes and functions have a docstring.
- Comments explain *why* (threat, race condition, platform quirk), not *what*.
- Comments, logs and user-facing messages are written in English.

### 2.1.4. Errors and logging
- Catch specific exceptions. `except Exception` is allowed only at thread or callback boundaries and in best-effort paths.
- Never swallow an exception silently without a comment explaining why.
- Use `logger = logger_mod.get_logger(__name__)`. Use `logger.exception` when the traceback matters.
- Never log passphrases, keys or plaintext. Truncate fingerprints (`fp[:16]`).
- `print` is reserved for interactive CLI prompts and warnings.

### 2.1.5. Security
- Use the helpers in `crypto.py`. Do not duplicate primitives, except for frozen legacy code in `migration.py`.
- Keep secrets in mutable buffers where possible and zero them in a `finally` block (best-effort).
- Sensitive files are written atomically: temporary file with mode `0o600`, `fsync`, then `os.replace`.
- All data received from the network is validated before use.

### 2.1.6. Concurrency
- Lock order: flush lock → connect lock → `sessions_lock`. Never the reverse.
- Do not perform blocking network I/O while holding a state lock.
- All post-handshake socket writes go through `Session.send()`.
- UI callbacks are invoked through `_safe_callback()`.
- Use `time.monotonic()` for intervals and deadlines, `time.time()` only for timestamps.

### 2.1.7. Compliance
New code must follow these rules. Existing deviations are fixed when the affected code is modified.

## 3. Testing

All contributions involving code must be tested before submission.

New functionality and major changes to existing functionality must include appropriate tests in the project's automated test suite. These tests must cover the new or modified behavior and be included in the test suite executed by CI.

Run the complete test suite from the repository root:

```bash
PYTHONPATH=. python -m pytest -v -ra --cov=redoubt --cov-report=term-missing --cov-report=json:coverage.json tests/
python scripts/check_coverage.py coverage.json
```

Coverage is collected with branch coverage enabled (`branch = true` in `pyproject.toml`). Pull Requests must maintain at least 90% statement coverage and at least 80% branch coverage, and must not introduce unexpected test failures, errors, or regressions.

## 4. Pull Requests

All code contributions must be submitted through GitHub Pull Requests.

1. Fork the repository.
2. Create a dedicated branch for your changes.
3. Implement and test your changes.
4. Commit your changes with descriptive commit messages.
5. Push your branch to your fork.
6. Open a Pull Request targeting the `main` branch.

Pull Requests should include:

- A clear description of the changes.
- The reason for the changes.
- Relevant issue references, if applicable.
- Testing performed.
- Screenshots or additional information when relevant.

Keep Pull Requests focused, reasonably sized, and easy to review.

### 4.1. Pull Request Templates

The repository provides multiple Pull Request templates:

- `add_feature.md` — new features and improvements.
- `bug_fix.md` — bug fixes.
- `documentation_update.md` — documentation updates.

GitHub does not automatically select a template when multiple templates are available. Add the `template` query parameter to the compare URL when opening the Pull Request, for example:

```text
https://github.com/FreyFlyy/Redoubt/compare/main...YOUR_BRANCH?expand=1&template=bug_fix.md
```

For Pull Requests from a fork, use `USERNAME:BRANCH` instead of `YOUR_BRANCH`. Replace `bug_fix.md` with `add_feature.md` or `documentation_update.md` as appropriate. The template is applied only when the Pull Request is created.

## 5. Code Review and Maintainer Decisions

All contributions are subject to review.

## 5.1. How Code Review Is Conducted

- All code and documentation changes must be submitted as Pull Requests targeting `main`; direct pushes of unreviewed changes are not allowed.
- Automated CI checks run on relevant Pull Requests, including Ruff lint and format checks, Python compilation checks, the pytest suite with the 90% statement and 80% branch coverage gates, fuzzing checks where applicable, and SonarCloud analysis. An automated AI-assisted review workflow may also provide additional comments on Pull Requests; it is advisory and does not replace maintainer review nor institute an obligation to accept its changes.
- The project maintainer, or a reviewer authorized by the maintainer, reviews the Pull Request description, full diff, test results, and CI output directly in the GitHub Pull Request review interface. Final acceptance remains with the project maintainer (see section 5.4).
- Reviewers may leave inline comments, suggestions, or change requests. Contributors should address all comments and push follow-up commits; material changes are re-reviewed.
- Review discussions and decisions are recorded in the Pull Request. Security vulnerabilities must be reported privately through the process in `SECURITY.md`, not discussed in a public Pull Request.

## 5.2. What Must Be Checked

Reviewers must verify, as applicable to the change:

- **Scope and description:** the Pull Request is focused, follows the selected Pull Request template, explains the change and its reason, references related issues, and contains no unrelated modifications.
- **Correctness and behavior:** the implementation solves the stated problem, handles relevant edge cases, respects the concurrency and locking rules in section 2.1.6, and introduces no regressions.
- **Tests:** behavior changes include appropriate tests; the test suite passes with at least 90% statement coverage and at least 80% branch coverage; manual or platform testing is documented when relevant.
- **Coding standards:** the change complies with section 2.1 (layout, naming, type hints, docstrings, comments, error handling, logging, security, and concurrency).
- **Security and privacy:** the change follows the security helpers and rules in section 2.1.5, validates untrusted input, avoids exposing secrets in logs, tests, or reports, and does not disclose an unreported vulnerability.
- **Architecture and documentation:** the change is consistent with `ARCHITECTURE.md`, user or contributor documentation is updated when needed, and links or commands remain accurate.
- **Legal and licensing:** new source files include the project copyright and SPDX license headers, third-party code is compatible with `AGPL-3.0-only`, and non-trivial commits include a DCO `Signed-off-by` line.
- **CI results:** required automated checks are passing, and any failures or warnings are understood and resolved.

## 5.3. What Is Required to Be Acceptable

A Pull Request is acceptable for merge only when:

- it is focused, clearly described, and addresses the linked issue or stated problem;
- all required CI checks pass, including Ruff checks, compilation, tests with the 90% statement and 80% branch coverage gates, and other configured checks;
- tests have been added or updated for behavior changes, and testing performed is documented;
- the change complies with the coding, security, concurrency, architecture, and documentation requirements in this document;
- no secrets, private keys, passphrases, or private message contents are included, and no unreported security vulnerability is disclosed;
- all review comments have been addressed or explicitly resolved, and the project maintainer approves the change.

## 5.4. Maintainer Decisions

The project maintainer has final authority over:

- Whether a contribution is accepted or rejected.
- Whether requested changes are necessary.
- The implementation and architectural direction of the project.
- The project's priorities and roadmap.
- When and how changes are integrated.

Submitting a Pull Request does not guarantee its acceptance.

The maintainer may request modifications, suggest alternative implementations, close Pull Requests, or decline contributions that do not align with the project's requirements or direction.

Final decisions regarding the project remain with the maintainer.

## 5.5. AI Contributions

Contributions may be written by humans, generated by AI tools, or produced through a combination of both.

The origin of a contribution is not relevant to its eligibility for review or acceptance.

Regardless of how a contribution is produced, the **individual submitting it is fully responsible for its content**, including:

- Code correctness and functionality.
- Security implications and potential vulnerabilities.
- Compliance with applicable licenses and third-party rights.
- Accuracy of documentation and claims.
- Testing, validation, and overall quality.

Submitting AI-generated code does not transfer responsibility to the AI tool or its provider.

Contributors are expected to understand, review, and take responsibility for everything they submit, regardless of its origin.

The same review and acceptance criteria apply to all contributions.

## 5.6. Developer Certificate of Origin (DCO)

By submitting a contribution to Redoubt, you certify that you have the legal right to submit it under the project's license (`AGPL-3.0-only`) in accordance with the [Developer Certificate of Origin (DCO) v1.1](https://developercertificate.org).

All non-trivial commits must include a `Signed-off-by` line in the commit message (which you can add automatically using `git commit -s`):

```text
Signed-off-by: Your Name <your.email@example.com>
```

## 6. Security

Security vulnerabilities **must not** be disclosed through public GitHub issues or Pull Requests before being responsibly reported.

Please follow the instructions in [SECURITY.md](SECURITY.md) when reporting security vulnerabilities. Project secrets and credentials must be handled according to [SECRETS.md](SECRETS.md).

## 7. Development and Release Policy

Contributors are not expected to manage releases or publish distribution artifacts.

Versioning, release procedures, and release requirements are maintained separately by the project maintainer.

See [RELEASE_WORKFLOW.md](RELEASE_WORKFLOW.md) for further information.

## 8. Final Notes

Contributions are appreciated, but maintaining Redoubt's security, reliability, and architectural consistency takes priority over the quantity of contributions.

Thank you for helping improve Redoubt!
