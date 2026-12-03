# Releasing Daybook CLI

Publishing uses GitHub Actions and PyPI trusted publishing, so no API token is
stored in this repository. The workflow is
[`.github/workflows/publish.yml`](.github/workflows/publish.yml).

At the time of writing, `daybook-cli` had no project on PyPI or TestPyPI, so the
name appears to be free. That must be re-checked before the first release.

## One-time setup

Create a GitHub environment called `testpypi` and another called `pypi` in the
repository settings (`Settings → Environments`).

Then configure a pending trusted publisher:

- On <https://test.pypi.org> for TestPyPI:
  - PyPI project name: `daybook-cli`
  - Owner: `vatsalyatandon`
  - Repository: `daybook-cli`
  - Workflow name: `publish.yml`
  - Environment name: `testpypi`
- On <https://pypi.org> for the real package:
  - The same values, but environment name `pypi`.

## Release steps

1. Bump the version in **both** places so they agree:
   - `pyproject.toml` → `[project] version`
   - `src/daybook/__init__.py` → `__version__`
2. Run the suite:

   ```bash
   PYTHONPATH=src python3 -m unittest
   ```

3. Commit and push the version bump. Open and merge the PR as usual.
4. Publish to TestPyPI first from the GitHub Actions tab:
   - Run the **Publish** workflow with target `testpypi`.
   - Install it in a clean environment and try the commands:

     ```bash
     pipx install --index-url https://test.pypi.org/simple/ daybook-cli
     daybook-cli --version
     ```

5. Publish to PyPI by creating and publishing a GitHub release. The tag must
   match the package version, with or without a leading `v` (for example
   `v0.2.0` for version `0.2.0`). The workflow refuses a mismatched tag.

   Alternatively, run the **Publish** workflow manually with target `pypi`.

After the first successful upload, install with:

```bash
pipx install daybook-cli
daybook-cli
```

## Notes

- The build job runs `python -m build` and `twine check` on Python 3.11.
- PyPI trusted publishing uses short-lived OIDC credentials and the `id-token:
  write` permission; there is no `PYPI_API_TOKEN` secret.
- Do not publish from a dirty checkout or with an unmerged version bump.
