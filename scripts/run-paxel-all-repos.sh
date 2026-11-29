#!/usr/bin/env bash
# Sync cloud-agent exports from Novux-Games/VibeEngine into each ~/code repo, then Paxel upload (cloud + local).
set -euo pipefail

CODE="${PAXEL_CODE_ROOT:-$HOME/code}"
VE="$CODE/VibeEngine"
CONVERTER="$CODE/Cursor-Cloud-to-Paxel-Converter"
EXPORT_BRANCH="${PAXEL_EXPORT_BRANCH:-cursor/per-repo-cloud-exports-99f9}"
VE_REMOTE="${PAXEL_VIBEENGINE_REMOTE:-https://github.com/Novux-Games/VibeEngine.git}"

die() { echo "ERROR: $*" >&2; exit 1; }

[[ -x "$CONVERTER/paxel-upload-with-cloud-agents.sh" ]] \
  || die "Expected converter at $CONVERTER (clone buhlaustin/Cursor-Cloud-to-Paxel-Converter)."

if [[ ! -d "$VE/.git" ]]; then
  echo "Cloning VibeEngine (exports live on branch $EXPORT_BRANCH)..."
  git clone "$VE_REMOTE" "$VE"
fi

git -C "$VE" fetch origin "$EXPORT_BRANCH"
git -C "$VE" checkout "$EXPORT_BRANCH"
git -C "$VE" pull --ff-only origin "$EXPORT_BRANCH"

declare -A SINCE=(
  [ABTBlog]=2026-10-26
  [ClassQuip]=2026-09-08
  [CBBDynasty]=2026-11-10
)

for slug in ABTBlog ClassQuip CBBDynasty; do
  src="$VE/exports/$slug/cloud-agent-transcripts-export"
  dest="$CODE/$slug"
  [[ -d "$src" ]] || die "Missing $src — is $EXPORT_BRANCH merged or pulled?"
  [[ -d "$dest" ]] || die "Missing project checkout: $dest"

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
echo "All three repos synced and uploaded."