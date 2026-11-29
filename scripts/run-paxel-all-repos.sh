#!/usr/bin/env bash
# Fresh-machine OK: clones Converter, VibeEngine (export branch), project repos, syncs transcripts, Paxel upload.
set -euo pipefail

CODE="${PAXEL_CODE_ROOT:-$HOME/code}"
mkdir -p "$CODE"

CONVERTER_REMOTE="${PAXEL_CONVERTER_REMOTE:-https://github.com/buhlaustin/Cursor-Cloud-to-Paxel-Converter.git}"
CONVERTER="$CODE/Cursor-Cloud-to-Paxel-Converter"

VE_REMOTE="${PAXEL_VIBEENGINE_REMOTE:-https://github.com/Novux-Games/VibeEngine.git}"
VE="$CODE/VibeEngine"
EXPORT_BRANCH="${PAXEL_EXPORT_BRANCH:-cursor/per-repo-cloud-exports-99f9}"

declare -A PROJECT_REMOTE=(
  [ABTBlog]="${PAXEL_REPO_ABTBLOG:-https://github.com/buhlaustin/ABTBlog.git}"
  [ClassQuip]="${PAXEL_REPO_CLASSQUIP:-https://github.com/ClassQuip/ClassQuip.git}"
  [CBBDynasty]="${PAXEL_REPO_CBBDYNASTY:-https://github.com/Novux-Games/CBBDynasty.git}"
)

declare -A SINCE=(
  [ABTBlog]=2026-10-26
  [ClassQuip]=2026-09-08
  [CBBDynasty]=2026-11-10
)

die() { echo "ERROR: $*" >&2; exit 1; }

command -v git >/dev/null 2>&1 || die "git is required"
command -v curl >/dev/null 2>&1 || die "curl is required"

if [[ ! -d "$CONVERTER/.git" ]]; then
  echo "Cloning Cursor-Cloud-to-Paxel-Converter..."
  git clone "$CONVERTER_REMOTE" "$CONVERTER"
else
  echo "Updating Cursor-Cloud-to-Paxel-Converter..."
  git -C "$CONVERTER" fetch origin main
  git -C "$CONVERTER" pull --ff-only origin main 2>/dev/null || git -C "$CONVERTER" pull --ff-only 2>/dev/null || true
fi

[[ -x "$CONVERTER/paxel-upload-with-cloud-agents.sh" ]] \
  || die "Converter install failed: missing $CONVERTER/paxel-upload-with-cloud-agents.sh"

chmod +x "$CONVERTER/scripts/resolve-python.sh" 2>/dev/null || true
if [[ -x "$CONVERTER/scripts/resolve-python.sh" ]]; then
  _py="$("$CONVERTER/scripts/resolve-python.sh")" || die "Python required (see resolve-python.sh message)"
  export PYTHON="$_py"
  echo "Using Python: $PYTHON"
fi

if [[ ! -d "$VE/.git" ]]; then
  echo "Cloning VibeEngine (cloud export branch)..."
  git clone --branch "$EXPORT_BRANCH" --single-branch "$VE_REMOTE" "$VE"
else
  echo "Updating VibeEngine ($EXPORT_BRANCH)..."
  git -C "$VE" fetch origin "$EXPORT_BRANCH"
  git -C "$VE" checkout "$EXPORT_BRANCH"
  git -C "$VE" pull --ff-only origin "$EXPORT_BRANCH"
fi

ensure_repo() {
  local slug="$1"
  local remote="$2"
  local dest="$CODE/$slug"
  if [[ ! -d "$dest/.git" ]]; then
    echo "Cloning $slug..."
    git clone "$remote" "$dest"
  fi
}

for slug in ABTBlog ClassQuip CBBDynasty; do
  ensure_repo "$slug" "${PROJECT_REMOTE[$slug]}"
done

for slug in ABTBlog ClassQuip CBBDynasty; do
  src="$VE/exports/$slug/cloud-agent-transcripts-export"
  dest="$CODE/$slug"
  [[ -d "$src" ]] || die "Missing $src on branch $EXPORT_BRANCH"
  [[ -d "$dest" ]] || die "Missing $dest"

  rm -rf "$dest/cloud-agent-transcripts-export"
  cp -a "$src" "$dest/cloud-agent-transcripts-export"

  if [[ -f "$dest/.gitignore" ]] \
    && ! grep -q 'cloud-agent-transcripts-export' "$dest/.gitignore" 2>/dev/null; then
    printf '\n/cloud-agent-transcripts-export/\n' >> "$dest/.gitignore"
  fi

  echo ""
  echo "========== $slug (since ${SINCE[$slug]}) =========="
  bash "$CONVERTER/paxel-upload-with-cloud-agents.sh" "$dest" --since "${SINCE[$slug]}"
done

echo ""
echo "Done. Repos under $CODE ; exports from $VE branch $EXPORT_BRANCH."