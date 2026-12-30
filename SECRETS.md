# Secrets and Credentials Policy

This policy defines how Redoubt stores, accesses, and rotates the secrets and
credentials used by the project, including CI/CD secrets, API tokens, and the
release signing key. It complements [`SECURITY.md`](./SECURITY.md) and
[`GOVERNANCE.md`](./GOVERNANCE.md).

## Principles

- **No secrets in version control.** Passwords, API keys, tokens, private keys,
  signing keys, and account recovery codes MUST NOT be committed to the
  repository, stored in issues, Pull Requests, commit messages, logs, test
  fixtures, or build artifacts.
- **Least privilege.** Each secret is available only to the workflow job and
  environment that needs it, with the minimum repository and service
  permissions required.
- **Prefer short-lived credentials.** OIDC-based, per-run credentials are used
  instead of long-lived tokens wherever the platform supports them.
- **Single owner, controlled access.** Repository and CI/CD secrets are managed
  by the Project Maintainer (`@FreyFlyy`), as recorded in the Privileged Access
  Registry in [`GOVERNANCE.md`](./GOVERNANCE.md). The Continuity Delegate holds
  the access arrangements described there for emergency succession.

## Inventory

| Secret / credential | Purpose | Storage | Access scope |
|---|---|---|---|
| `SONAR_TOKEN` | SonarCloud static analysis upload | GitHub Actions repository secret | Only the SonarCloud scan step in `pr_tests.yml` (skipped on fork Pull Requests by the `if:` condition) and `build-release.yml` (release tag pushes and `workflow_dispatch` only) |
| `REVIEW_APP_ID`, `REVIEW_APP_PRIVATE_KEY` | Create a short-lived GitHub App token for the advisory AI review workflow | GitHub Actions repository secrets | Only `.github/workflows/LLM_PR_review.yml`, which runs on `pull_request` events and whose job is gated to non-draft Pull Requests from this repository |
| `LLM_API_KEY` | Authentication to the external AI review provider | GitHub Actions repository secret | Only the AI review step in `.github/workflows/LLM_PR_review.yml` |
| `LLM_BASE_URL`, `LLM_MODEL` | Endpoint and model selection for the AI review provider | GitHub Actions repository secrets (referenced via `secrets.*`) | Only the AI review step in `.github/workflows/LLM_PR_review.yml` |
| Release signing private key (`~/.ssh/redoubt_sign`) | SSH-sign release tags | Maintainer-controlled offline key file, never stored in GitHub or the repository | Project Maintainer only; the matching public key is committed at [`docs/release-signing-key.pub`](./docs/release-signing-key.pub) and pinned in `build-release.yml` and `developers/p6_verify_tag.sh` |
| `GITHUB_TOKEN` | Workflow authentication to GitHub | Ephemeral, issued per workflow run by GitHub Actions | Workflow jobs only, restricted by an explicit top-level `permissions` block in every workflow, with per-job elevation only where required |
| PyPI publishing | Publish stable Python distributions | No stored secret: OIDC Trusted Publishing via the `pypi` GitHub environment | Only the `publish-pypi` job in `build-release.yml` |

Runtime application secrets (the user's vault passphrase, identity private key,
and onion service seed) are local user data, not project credentials; their
handling is documented in [`ARCHITECTURE.md`](./ARCHITECTURE.md).

## Storage

- Project CI/CD secrets MUST be stored as encrypted GitHub Actions secrets
  (repository-level, or environment-level where a workflow uses an
  environment), never in workflow files, scripts, or documentation.
- Secrets MUST NOT be echoed, printed, logged, or uploaded as artifacts.
  Workflows pass them through environment variables scoped to the single step
  that needs them.
- Third-party Actions MUST be pinned to full commit SHAs, and checkouts use
  `persist-credentials: false` so the workflow token is not left in the
  checkout configuration.
- The release signing private key MUST remain offline on the maintainer's
  controlled machine and MUST NOT be uploaded to GitHub, CI, or any cloud
  storage. Only its public key is committed and published.
- If a secret is accidentally committed, it MUST be treated as compromised and
  rotated immediately; removing the file is not sufficient because Git history
  retains it.

## Access control

- Access to repository settings and CI/CD secrets is limited to the Project
  Maintainer. Contributors, external collaborators, and automated bots MUST NOT
  receive repository secrets.
- Fork Pull Requests MUST NOT receive repository secrets. Workflows that use
  secrets restrict execution accordingly (for example, the SonarCloud step is
  skipped for fork PRs and the AI review workflow runs only for same-repository
  Pull Requests).
- Workflows MUST declare explicit least-privilege `permissions` at the top
  level and elevate them only in the specific job that requires write access.
- Secrets MUST be scoped to the workflow/job and environment that need them.
- The maintainer has enabled GitHub secret scanning and push protection for
  the repository where available, to detect accidental credential commits.
- Anyone with access to a secret MUST keep it confidential and MUST NOT reuse
  project secrets for personal accounts or other projects.

## Rotation and revocation

- **Routine rotation:** Long-lived project secrets (SonarCloud token, GitHub
  App private key, AI review API key) SHOULD be rotated at least every 180
  days, and whenever the responsible maintainer changes.
- **Immediate rotation:** A secret MUST be rotated immediately if it is exposed
  (committed, logged, shared, or suspected compromised), if a service reports a
  leak, or if someone with access loses that access. Revoke the old credential
  at the provider first, then issue and deploy a replacement.
- **Release signing key:** The release signing key SHOULD be rotated
  periodically or on suspected compromise. Rotation requires generating a new
  SSH key pair, updating the pinned public key in
  `.github/workflows/build-release.yml`, `developers/p6_verify_tag.sh`,
  `docs/release-signing-key.pub`, and the fingerprint in `SECURITY.md`, then
  committing the change and recording the new key. The previous public key MAY
  remain published to verify historical tags.
- **Continuity:** Emergency succession access is governed by
  [`GOVERNANCE.md`](./GOVERNANCE.md). Any successor MUST rotate repository
  secrets and the release signing key after taking over.
- **Audit:** After each rotation, the maintainer MUST verify that CI workflows
  that use the secret still pass and remove the old credential from the
  provider. No secret values are recorded in the repository; rotation dates and
  actions MAY be tracked privately by the maintainer.
