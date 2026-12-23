#!/usr/bin/env bash
# Lint, test and validate the plugin; with --build also build the MKP.
# Runs as the site user inside the devcontainer image: in GitHub Actions (see
# .github/workflows/ci.yml) or locally in the devcontainer before pushing.
set -Eeuo pipefail

WORKSPACE="${WORKSPACE:-$(cd "$(dirname "$0")/.." && pwd)}"
cd "$WORKSPACE"

set +u
source /omd/sites/cmk/.profile
set -u

# Only directories that exist: a repo may have no tests/ (yet)
src=()
for dir in plugins tests; do
    if [[ -d "$dir" ]]; then src+=("$dir"); fi
done

# Settings as options: pyproject.toml and .flake8 are not in the repo
echo "::group::black / isort / flake8"
black --line-length 100 --check --diff "${src[@]}"
isort --profile black --line-length 100 --check-only --diff "${src[@]}"
flake8 --max-line-length 100 --extend-ignore E203,W503 \
    --exclude .git,__pycache__,temp,plugins_legacy "${src[@]}"
echo "::endgroup::"

echo "::group::pytest"
if [[ -d tests ]]; then
    # Exit code 5 = no tests collected (e.g. the bare template): not a failure.
    pytest --cov=cmk_addons.plugins --cov-report=term tests || [[ $? -eq 5 ]]
else
    echo "no tests/ directory, skipped"
fi
echo "::endgroup::"

echo "::group::cmk-validate-plugins"
# Validation calls the site's automation helper, so the site must run
# (in the devcontainer it already does, in CI it has to be started).
omd status >/dev/null 2>&1 || omd start >/dev/null
cmk-validate-plugins
echo "::endgroup::"

if [[ "${1:-}" == --build ]]; then
    echo "::group::MKP"
    bash .devcontainer/build.sh
    echo "::endgroup::"
fi
