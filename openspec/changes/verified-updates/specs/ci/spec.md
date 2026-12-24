# ci: Spec Delta

## ADDED Requirements

### Requirement: Releases SHALL publish a signed update manifest and checksums

The release workflow SHALL write `update-manifest.json` (tag, version, commit,
and size and SHA-256 of every published asset) and `SHA256SUMS`, sign the
manifest with minisign in a separate job that runs in the `release`
environment with the `UPDATE_SIGNING_KEY` secret, verify the signed manifest
with the app's own verifier and compiled-in public keys, and publish only if
that verification passes. Asset names that released clients look up SHALL NOT
change.

#### Scenario: Normal tagged release
- **WHEN** a `v*` tag is pushed and the reviewer approves the signing job
- **THEN** the release contains the usual assets plus `update-manifest.json`,
  `update-manifest.json.minisig` and `SHA256SUMS`

#### Scenario: Secret missing
- **WHEN** `UPDATE_SIGNING_KEY` is not set in the `release` environment
- **THEN** the signing job fails with a clear error and nothing is published

#### Scenario: Placeholder or wrong public keys in the app
- **WHEN** the signature does not verify with `updater.UPDATE_PUBLIC_KEYS`
- **THEN** the release job fails before creating or updating the release

### Requirement: The signing job SHALL be isolated

The signing job SHALL have no token permissions, use only GitHub's own
artifact actions and the distribution's `minisign` package, run no repository
code, expose the secret to the signing step only, and never print it. Every
action in the release workflow SHALL be pinned by full commit SHA.

#### Scenario: Reviewing the workflow
- **WHEN** the release workflow is read
- **THEN** `sign-manifest` declares `environment: release` and
  `permissions: {}`, the secret appears only in the signing step's `env`, and
  every `uses:` names a 40-character commit SHA
