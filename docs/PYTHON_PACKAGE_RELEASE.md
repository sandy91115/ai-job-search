# Python package release

The wheel is a separate artifact from the repository's weekly source release.
The manual JobSearch Python package release workflow builds the wheel and
source archive from main, installs the wheel in a clean workspace, then
publishes a GitHub Release named jobsearch-v<version>. It requires the input
version to match pyproject.toml and successful ci.yml and openai-foundation.yml
runs for that exact main commit. The release assets are the built wheel and
source archive.

This workflow is limited to `sandy91115/ai-job-search` on `main`. The GitHub
Actions token receives write access only within the release job. No
package-registry credentials are needed.

After this workflow is pushed to main and CI passes, run it in GitHub Actions
with the package version from pyproject.toml, currently 0.1.0. Check the
release tag and attached files after completion.

For a local release candidate, run:

~~~powershell
.\.venv\Scripts\python.exe -m build
.\.venv\Scripts\python.exe scripts\verify_wheel.py
~~~
