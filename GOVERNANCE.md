# Project Governance

Redoubt operates under a **single-maintainer (Benevolent Dictator) governance model**, reflecting its current stage as an independently developed open-source project.

## Roles and Responsibilities

- **Project Maintainer (`@FreyFlyy`):** Holds sole administrative, architectural, and release authority over the repository during normal project operations. Responsibilities include reviewing and merging Pull Requests, determining project direction and roadmap, maintaining CI/CD infrastructure and release signing and packaging workflows, and handling private security reports in accordance with `SECURITY.md`.
- **Contributors:** Individuals participating in the project through GitHub Issues, discussions, bug reports, security disclosures, or Pull Requests, in accordance with `CONTRIBUTING.md`.

## Privileged Access Registry

The following table identifies project members with privileged access to sensitive repository resources, including repository administration, branch protection, CI/CD secrets, release management, and private security advisories.

| GitHub Handle | Name | Role | Access Scope | Approved by | Approval date / reference | Review date / outcome |
|---|---|---|---|---|---|---|
| `@FreyFlyy` | Francesco Scolz | Project Maintainer (Founding Owner) | Full administrative access, CI/CD secrets, release publishing, and security advisories | Founding maintainer (self) | 2026-10-30 (initial commit `3f404a4`) | No expiration (founding owner); first annual review due 2027-10-30 |

The identity of the Continuity Delegate is intentionally kept confidential for privacy and security reasons. Their designation, authorization, and access arrangements are maintained privately. Emergency succession is exempt from prior approval as described under "Granting Privileged Access"; the delegate's pre-designation and the succession event, its trigger, justification, and resulting access MUST be recorded as required in this document.

External contributors who submit Pull Requests or Issues without repository write or administrative privileges do not have access to privileged resources and are therefore not listed in this registry. The handling, access rules, and rotation of secrets and credentials are defined in [`SECRETS.md`](./SECRETS.md).

## Granting Privileged Access

No collaborator is granted escalated permissions to sensitive resources (such as write or administrative repository access, merge approval, CI/CD secrets, release publishing, or security advisory access) without prior review and explicit approval by the **Project Maintainer**.

Before granting access, the maintainer MUST:

- Review the collaborator's contribution history and conduct in the project;
- Verify the collaborator's identity;
- Document the justification, approved scope, approver, approval date or a link to the approval, and least-privilege access level in the Privileged Access Registry; and
- Grant only the minimum permissions required for the approved role.

Privileged access MUST be reviewed at least once every 12 months, and whenever the collaborator's role changes, access is no longer needed, or the collaborator leaves the project; access MUST be revoked promptly when it is no longer needed or when the collaborator leaves the project. The Project Maintainer reviews contributors' access. The Project Maintainer's own access MUST also be reviewed at the same cadence; this review MAY be self-reviewed or performed by an independent reviewer named in the private continuity record. The review date, reviewer, and outcome MUST be recorded in the Privileged Access Registry (or in the private continuity record where confidentiality requires it). The founding Project Maintainer's (`@FreyFlyy`) Owner access does not expire because it is the founding owner role; the annual review records the outcome but does not terminate or expire that ownership access.

Emergency succession access for the Continuity Delegate **is** exempt from prior approval, as the original maintainer, in a case of emergency succession, is unable to work and, for this reason, the Continuity Delegate will be given full power and access to the repository as **Owner**.

This exemption is based on a prior private agreement between the original maintainer and the Continuity Delegate, under which the delegate is pre-designated and pre-authorized to assume ownership and full access if the maintainer becomes unable to act.

Before activating emergency succession access, the Continuity Delegate MUST verify the trigger: either verifiable evidence of the maintainer's death or incapacitation, or the maintainer's inability to act confirmed by documented attempts to contact them through all designated private channels for at least 14 consecutive days. The verification MUST be documented with a witness named in the private continuity record. Within 7 days of activation, the Continuity Delegate MUST record the succession event, its trigger and verification, justification, and the resulting access in the Privileged Access Registry (or in the private continuity record where confidentiality requires it). After the emergency ends, the succession event and resulting access MUST be reviewed within 30 days, with the review date and outcome recorded in the same location.

## Decision-Making Process

- **Day-to-day changes and bug fixes:** Proposed through Pull Requests against `main`. Changes must pass the project's automated CI checks, including `pytest` tests, the ≥90% coverage gate, and SonarCloud static analysis. Pull Requests are reviewed and merged by the Project Maintainer.
- **Architectural, cryptographic, or protocol changes:** Discussed through GitHub Issues prior to implementation, as specified in `CONTRIBUTING.md` (Section 2). Final approval rests with the Project Maintainer, based on security considerations, simplicity, and alignment with the project's threat model (`ARCHITECTURE.md`).
- **Security vulnerabilities:** Handled privately and confidentially by the Project Maintainer, following the procedures and timelines defined in `SECURITY.md`.

## Continuity and Succession

Redoubt currently operates under a single-maintainer governance model (bus factor = 1). Nevertheless, **project continuity is ensured through a predefined succession procedure**, designed to preserve the project's operational and administrative capabilities in the event of the current maintainer's loss of support.

### Voluntary Succession

If the current maintainer (`@FreyFlyy`) decides to step down while remaining available to prepare the transition, a successor will be identified through direct contact. The necessary administrative responsibilities and access rights will be transferred to the successor within seven days of confirmation of the maintainer's decision to step down.

### Emergency Succession

If the current maintainer becomes unable or unavailable to prepare the necessary transition, including in the event of death, physical or psychological incapacitation, or other circumstances preventing their participation, a previously designated trusted individual (Continuity Delegate) will assume the role of interim maintainer.

The **Continuity Delegate** will already possess the necessary credentials and prior authorization to exercise the administrative responsibilities required to maintain the project, without requiring further authorization from the unavailable maintainer.

The interim maintainer will ensure that the project can **create and close issues, review and merge proposed changes, and publish software releases within seven days of confirmation of the loss of support**.

The Continuity Delegate will also coordinate the appointment of a permanent successor and the subsequent transfer of administrative responsibilities and access rights.

This procedure is intended to preserve the project's operational continuity without requiring multiple active maintainers during normal development.
