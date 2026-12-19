# Releasing

`browserlink` and `snakemake-logger-plugin-browserlink` are released together,
with the same version. You write and publish the release on GitHub, and
publishing it builds and uploads everything. The version comes from the git tag.

- **Version:** [hatch-vcs](https://github.com/ofek/hatch-vcs) takes it from the
  newest `v<version>` tag, for both packages. Nothing in the source holds a
  version number. Builds between releases get versions like `0.1.1.dev3+g1234abc`.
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
   - runs the tests on the tag;
   - builds both packages from the tag, checks that their version matches it
     and that they install, and attaches them to the release;
   - uploads the plugin to PyPI, then browserlink (`browserlink[snakemake]`
     depends on the plugin).

   The workflow doesn't change the release notes, and you can still edit them
   afterwards.

A release made by hand (Releases → Draft a new release) works the same way, as
long as its tag starts with `v`.

If a job fails, fix the cause and re-run the failed jobs. Delete the release
and its tag only if the release itself must change: PyPI never accepts the same
version twice.

## One-time setup (done)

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
