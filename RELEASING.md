# Releasing

`browserlink`, `snakemake-logger-plugin-browserlink` and the npm package
`browserlink` (packages/client) are released together, with the same version. You write and publish the release on GitHub, and
publishing it builds and uploads everything. The version comes from the git tag.

- **Version:** [hatch-vcs](https://github.com/ofek/hatch-vcs) takes it from the
  newest `v<version>` tag, for both Python packages. Nothing in the source holds a
  version number. Builds between releases get versions like `0.1.1.dev3+g1234abc`.
  The npm package's `package.json` says `0.0.0`; the release workflow sets the
  tag's version when it builds. A pre-release tag `v0.3.0rc1` becomes `0.3.0-rc.1`
  on npm, under the dist-tag `next`.
- **Draft:** after every push to `main`, release-drafter (`release_draft.yml`,
  config `.github/release-drafter.yml`) updates a draft release that lists the
  merged PRs.
  - It proposes the next version from the PRs' labels: `enhancement` or
    `breaking` bump the minor version, anything else the patch version.
  - Label every PR (`enhancement`, `bug`, `maintenance`, `test`,
    `documentation`, `breaking`).
  - Add `skip_changelog` to leave a PR out.
- **Publish:** publishing a release whose tag starts with `v` starts
  `release.yml`.

## Steps

1. On GitHub, open Releases and edit the draft **browserlink X.Y.Z**:
   - edit the notes as you like;
   - to use another version, change both the tag (`v0.1.0`) and the title. The
     tag is created on `main` when you publish.
2. Publish the release. The release workflow then:
   - runs the tests on the tag (Linux and Windows; check that the last weekly
     macOS run of the `test` workflow passed);
   - builds the packages from the tag, checks that their version matches it
     and that they install, and attaches them to the release;
   - uploads the plugin to PyPI, then browserlink (`browserlink[snakemake]`
     depends on the plugin), and the client to npm.

   The workflow doesn't change the release notes, and you can still edit them
   afterwards.

A release made by hand (Releases → Draft a new release) works the same way, as
long as its tag starts with `v`.

If a job fails, fix the cause and re-run the failed jobs. Delete the release
and its tag only if the release itself must change: PyPI and npm never accept the
same version twice.

## One-time setup

### npm (to do before the first release with the client)

npm only takes a trusted publisher for a package that already exists, so the first
version is published by hand:

1. Publish a placeholder, from an npm account with two-factor authentication:

   ```
   cd packages/client
   npm ci && npm run build
   npm version --no-git-tag-version 0.0.1
   npm login && npm publish --access public
   git checkout package.json package-lock.json
   ```

2. On npmjs.com, package `browserlink` → Settings → Trusted publisher → GitHub
   Actions: organization `khanlab`, repository `browserlink`, workflow
   `release.yml`, environment `npm`, and allow `npm publish`. npm drops a
   trusted publisher that isn't used within 2 days, so do this just before
   publishing the release.
3. After that release worked: under Publishing access, disallow tokens.

If the `npm` job of a release failed because this wasn't done, do it and re-run
the job.

### PyPI and GitHub (done)

- PyPI: a (pending) trusted publisher for each project, all with owner
  `khanlab`, repository `browserlink` and workflow `release.yml`. PyPI allows
  only one pending publisher per repository, workflow and environment, so:

  | PyPI project | environment |
  |---|---|
  | `browserlink` | `pypi` |
  | `snakemake-logger-plugin-browserlink` | `pypi-plugin` |

- GitHub: the environments `pypi` and `pypi-plugin` (Settings → Environments;
  created on first use otherwise). Add required reviewers there to approve each
  upload.
- Labels for release-drafter: `enhancement`, `bug`, `maintenance`, `test`,
  `documentation`, `breaking`, `skip_changelog`.
