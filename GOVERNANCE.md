# Project Governance

Redoubt operates under a **single-maintainer (Benevolent Dictator) governance model**, reflecting its current stage as an independent open-source project.

## Roles and Responsibilities

- **Project Maintainer (`@FreyFlyy`):** Holds sole administrative, architectural, and release authority over the repository. Responsibilities include reviewing and merging Pull Requests, managing project direction and roadmap, maintaining CI/CD and release signing/packaging, and handling private security reports (`SECURITY.md`).
- **Contributors:** Anyone participating via GitHub Issues, discussions, bug reports, security disclosures, or Pull Requests in accordance with `CONTRIBUTING.md`.

## Privileged Access Registry

The table below lists all project members who hold privileged access to sensitive repository resources (repository administration, branch protection, CI/CD secrets, release tags, and private security advisories):

| GitHub Handle | Name | Role | Access Scope |
|---|---|---|---|
| `@FreyFlyy` | Francesco Scolz | Project Maintainer | Full admin, CI/CD secrets, release publishing, security advisories |

External contributors who submit Pull Requests or Issues without repository write/admin privileges do not have access to sensitive resources and are not listed here.

## Decision-Making Process

- **Day-to-day changes & bug fixes:** Proposed via Pull Requests against `main`. Changes must pass automated CI checks (`pytest` tests, ≥90% coverage gate, and SonarCloud static analysis) and are reviewed and merged by the Project Maintainer.
- **Architectural, cryptographic, or protocol changes:** Discussed via GitHub Issues prior to implementation (`CONTRIBUTING.md`, Section 2) and approved by the Project Maintainer based on security, simplicity, and alignment with the project's threat model (`ARCHITECTURE.md`).
- **Security vulnerabilities:** Handled privately and confidentially by the Project Maintainer following the process and timelines defined in `SECURITY.md`.
- **Succession / Continuity:** Because Redoubt is licensed under `AGPL-3.0-only` with fully documented architecture and build workflows (`ARCHITECTURE.md`, `RELEASE_WORKFLOW.md`), the community retains full legal and technical ability to fork and continue maintenance if the maintainer becomes inactive.
