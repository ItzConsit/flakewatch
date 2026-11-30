# Releasing

Releases are published to PyPI by `.github/workflows/release.yml` when a
version tag is pushed.

## One-time setup

1. Create an account on [pypi.org](https://pypi.org).
2. Under *Your projects → Publishing*, add a pending trusted publisher:
   - PyPI project name: `flakewatch`
   - Owner: your GitHub user or organization
   - Repository: `flakewatch`
   - Workflow: `release.yml`
   - Environment: `pypi`
3. In the GitHub repository, create an environment called `pypi`
   (*Settings → Environments*).

## Each release

1. Update `__version__` in `src/flakewatch/__init__.py`.
2. Move the `Unreleased` entries in `CHANGELOG.md` under the new version.
3. Commit, then tag and push:

   ```bash
   git tag v0.2.0
   git push origin main --tags
   ```

4. Move the major tag so that `uses: ItzConsit/flakewatch@v0` picks up
   the release:

   ```bash
   git tag -f v0
   git push -f origin v0
   ```
