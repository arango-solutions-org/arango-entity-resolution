#!/usr/bin/env bash
#
# Local Publish Script for arango-entity-resolution
# Used for manual publishing or dry-runs.
#
# Requirements: pip install build twine
#
# An upload to PyPI is refused unless the commit is on the default branch of the public
# repository named in pyproject.toml, with nothing uncommitted.

set -e

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
NC='\033[0m'

# What goes to PyPI must already be public: the commit being published has to be on the
# default branch of the repository the project's PyPI page links to. PyPI checks neither
# that the repository exists nor that it holds the code, and an uploaded version can never
# be replaced.
require_public_source() {
    local url changed
    url="$(sed -n 's/^Homepage *= *"\(.*\)".*/\1/p' pyproject.toml | head -1)"
    if [ -z "$url" ]; then
        echo "[FAIL] pyproject.toml has no Homepage link under [project.urls]." >&2
        return 1
    fi
    if ! git rev-parse --quiet --verify HEAD >/dev/null 2>&1; then
        echo "[FAIL] $REPO_ROOT has no Git commit to publish." >&2
        return 1
    fi
    # The packages also take in new files under src/ and tests/, so untracked ones count there.
    changed="$(git status --porcelain --untracked-files=no
        git ls-files --others --exclude-standard -- src tests)"
    if [ -n "$changed" ]; then
        echo "[FAIL] Uncommitted changes would be published:" >&2
        printf '%s\n' "$changed" >&2
        return 1
    fi
    # Without credentials, so a private repository fails as a missing one does: both are
    # a dead link to anyone reading the PyPI page.
    if ! GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=true git -c credential.helper= \
        fetch --quiet --no-tags "$url" HEAD; then
        echo "[FAIL] Cannot read $url without signing in." >&2
        echo "       Create it, or make it public, before publishing." >&2
        return 1
    fi
    if ! git merge-base --is-ancestor HEAD FETCH_HEAD; then
        echo "[FAIL] This commit is not on the default branch of $url." >&2
        echo "       Push or merge it there before publishing." >&2
        return 1
    fi
}

echo -e "${YELLOW}=========================================="
echo " ARANGO-ER: Local Publish Tool"
echo -e "==========================================${NC}"

# 1. Clean up old builds
echo -e "\n[1/5] Cleaning old builds..."
rm -rf dist/ build/ *.egg-info
echo -e "${GREEN}[OK] Cleaned${NC}"

# 2. Run tests first
echo -e "\n[2/5] Running tests..."
pytest || {
    echo -e "${RED}[FAIL] Tests failed. Fix them before publishing.${NC}"
    exit 1
}
echo -e "${GREEN}[OK] Tests passed${NC}"

# 3. Build the package
echo -e "\n[3/5] Building package..."
python3 -m build
echo -e "${GREEN}[OK] Build complete${NC}"

# 4. Check package quality
echo -e "\n[4/5] Checking package quality..."
twine check dist/* || {
    echo -e "${RED}[FAIL] Package quality check failed.${NC}"
    exit 1
}
echo -e "${GREEN}[OK] Quality check passed${NC}"

# 5. Publish
echo -e "\n[5/5] Ready to publish?"
echo "------------------------------------------"
echo "Options:"
echo "1) DRY RUN (Upload to TestPyPI)"
echo "2) PRODUCTION (Upload to PyPI)"
echo "3) CANCEL"
echo "------------------------------------------"
read -p "Select option [1-3]: " choice

case $choice in
    1)
        echo -e "${YELLOW}Uploading to TestPyPI...${NC}"
        twine upload --repository testpypi dist/*
        ;;
    2)
        echo "Checking that this commit is public..."
        require_public_source
        echo -e "${RED}Uploading to PRODUCTION PyPI...${NC}"
        twine upload dist/*
        ;;
    *)
        echo "Cancelled."
        exit 0
        ;;
esac

echo -e "\n${GREEN}=========================================="
echo " PUBLISH PROCESS COMPLETE"
echo -e "==========================================${NC}"
