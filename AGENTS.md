# Entropy Service instructions for coding agents

Before editing, read [the engineering agreement](docs/development-practices.md),
[CONTRIBUTING.md](CONTRIBUTING.md) and the specific guide for the code being
changed. Read [SECURITY.md](SECURITY.md) for private reporting. Check for local
instructions in the affected directory.

- Read [security boundaries](docs/security-boundaries.md) and [reseed failure
  policy](docs/reseed-failure-policy.md). Reject incomplete seeds. Keep
  experimental sources isolated and protect readiness and cancellation semantics.
- Use generated fixtures. Never record raw seeds, generator state, output samples
  or client secrets. Keep statistical screening, source quality, payload
  throughput and physical qualification distinct.

## Working branch and verification

- Preserve user edits and data. Branch from the current `main` for new work. Reuse
  the requested PR and keep unrelated changes out.
- Once focused checks pass, checkpoint authorized repository work in a draft PR.
  Report branch, PR, head SHA and checks. Keep local-only or review-only work
  within the requested scope.
- Prove the failure case and recovery. Run focused tests and lint locally, follow
  CI for the current revision and distinguish blocked, skipped and verified
  results.
- Update documentation with behavior changes. Merge, publish, tag, bump versions,
  close issues or change repository settings only when authorized by the current
  request.
