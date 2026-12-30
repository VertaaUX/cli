# CLI release checks

This repository verifies a reviewed package archive. The manual workflow
defaults to verification only. The first intended npm release is 0.9.1.

## One-time setup

Use the GitHub environment `npm-publish` with a custom deployment rule
allowing only the branch `main`. On npm, configure the GitHub Actions
trusted publisher for `@vertaaux/cli` with organization `VertaaUX`,
repository `cli`, workflow filename `release.yml` and environment
`npm-publish`. Allow direct publication. The workflow never changes
dist-tags separately or reads an npm token.

## Run the check first

1. Review the package contents and record the SHA-256 independently.
   Publishing a GitHub prerelease makes the tag and archive public.
2. On the published GitHub prerelease tagged `v<version>`, provide exactly
   one matching `vertaaux-cli-<version>.tgz` asset.
3. Run **Verify and publish CLI to next** from `main`. Enter the numeric
   GitHub release ID, the version without the leading `v` and the lowercase
   SHA-256. Leave **Publish the verified archive to npm under next** unchecked.
4. Confirm the verification passed and that its digest matches the review.

## Publish to next

Run the same workflow with the same inputs and the publish box checked.
The publisher repeats verification against the digest computed by the first
job, checks the file immediately before uploading it and uses npm trusted
publishing. It does not rebuild the package or run lifecycle scripts.

A separate job without publishing permissions waits for the registry to
serve the selected version under `next`. It checks the registry integrity,
the reviewed SHA-256 and the package manifest before a clean installation.
It then runs the installed CLI with `--version`.

If publication succeeded but verification failed, inspect the registry and
the logs before taking further action. Rerun only the failed registry check
when appropriate. An npm version cannot be republished. Keep consumers on
the existing stable version until verification and review are complete.
Promotion to `latest` requires a separate manual release decision and is
outside this workflow.
