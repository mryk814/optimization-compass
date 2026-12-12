# Pages artifact verification and deployment

Two workflows touch the Pages artifact. Both run on the owner's PC through a self-hosted runner.
Because the repository is public, neither has a pull request trigger: code from forks must never run
on that PC, so the check before merging is the local validation task that
`optimization-compass select-validation-task --base-ref origin/main` names.

- `Main validation` (`.github/workflows/ci.yml`) runs on pushes to `main` and on manual dispatch. It
  selects the authoritative validation task from the pushed range (a dispatch uses the last commit),
  builds the site once, compares an isolated data export with the committed public data, and stamps
  and verifies the local build. It has read-only repository permissions and never uploads or
  deploys.
- `Validated Pages deploy` (`.github/workflows/pages-deploy.yml`) is the only way to publish. Start it
  by hand (`workflow_dispatch`) from `main`, after the dataset release is validated. It runs `tier-b`,
  stamps and verifies the artifact, runs the browser journeys and axe scans against that exact
  artifact, deploys it, and smoke-checks the public site against the deployed commit and dataset
  version. Run from any other ref, it validates and builds but does not upload or deploy.

If any gate fails, nothing is deployed and the previous deployment keeps serving. The workflow
defines no rollback step.

## Verify one built artifact

Run the applicable validation task, then build the site once. `npm --prefix site run build` includes
TypeScript checks. Browser checks can reuse that build with `npm --prefix site run test:e2e:artifact`;
`test:e2e` also builds, so do not run both paths for the same artifact.

For an artifact deliberately prepared for publication, stamp and verify its actual source identity:

```bash
uv run python scripts/pages_artifact.py stamp \
  --root site/dist --commit-sha <40-character-source-sha>
uv run python scripts/pages_artifact.py verify-local \
  --root site/dist --expected-commit-sha <40-character-source-sha> \
  --expected-dataset-version <x.y.z>
```

The identity includes the source commit, dataset version, release date, database SHA-256, and base
path. Verification rejects inconsistent data identity, asset references, or license paths. Use the
same verified directory for browser checks and any separately authorized publication.

## Verify a published site

The deploy job runs `scripts/pages_artifact.py smoke-remote` itself. To check a site later, run it
by hand: it checks public deployment identity, data assets, license paths, and application-shell
availability. HTTP requests do not send URL fragments, so this check does not prove client-side route
rendering or accessibility; those belong to the browser suite against the built artifact.

`scripts/pages_checkpoint.py` compares the local/remote commit, recorded workflow runs, and public
identity. Its default workflow is `ci.yml` (main validation), so a passing run there does not
prove publication; pass the deploy workflow name to check a deployment. A missing deployment run or a
stale public identity is a blocker, not a reason to assume publication succeeded.

Do not upload a different tree after validation, stamp an unrelated SHA, or bypass an identity
failure.
