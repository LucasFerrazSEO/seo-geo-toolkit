# Publishing to PyPI

For the maintainer. The package is not on PyPI, and the workflow `.github/workflows/publish.yml` is off until the steps below are done.

The workflow uses [Trusted Publishing](https://docs.pypi.org/trusted-publishers/): PyPI trusts this repository and this workflow, so no password or token is stored anywhere.

## Turn it on, once

1. Sign in to PyPI. In the account sidebar, open **Publishing** and choose the **GitHub** tab.
2. Add a pending publisher with these values:

   | Field | Value |
   |---|---|
   | PyPI project name | `seo-geo-toolkit` |
   | Owner | `LucasFerrazSEO` |
   | Repository name | `seo-geo-toolkit` |
   | Workflow name | `publish.yml` |
   | Environment name | `pypi` |

3. On GitHub, in **Settings > Environments**, create the environment `pypi` and add yourself as a required reviewer. Each publication then waits for your approval.
4. In **Settings > Secrets and variables > Actions > Variables**, create the variable `PYPI_PUBLISH` with the value `true`.

A pending publisher does not reserve the name. Until the first publication, another account can still register `seo-geo-toolkit`.

## Publish a version

1. Change the version in `seo_geo_toolkit/__init__.py`, `CITATION.cff` and the citation line of the three READMEs, and describe the changes in `CHANGELOG.md`.
2. Push to `main` and wait for the `tests` workflow to pass.
3. In **Actions > publish**, choose **Run workflow** on `main` and approve the `pypi` environment.
4. In a clean environment, run `pip install seo-geo-toolkit` and `seo-geo-toolkit --version`.

PyPI does not accept the same version twice. To fix a published version, publish a new one.

## After the first version

The install command becomes `pip install seo-geo-toolkit`, or `pip install "seo-geo-toolkit[html]"` with the optional packages. Update it in the three READMEs and in the message of `need()` in `seo_geo_toolkit/checks/_html.py`.

## Turn it off

Delete the variable `PYPI_PUBLISH`, or change its value. The workflow then skips every job.
