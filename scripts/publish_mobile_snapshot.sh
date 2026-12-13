#!/usr/bin/env bash
# Publish only the hosted web tree. GITHUB_TOKEN cannot change workflow files.
set -euo pipefail
snapshot_root="$1"
code_commit="$2"
run_id="$3"
case "$(git remote get-url origin)" in
  https://github.com/Garrincha077/StockScout-Desktop-Lab|https://github.com/Garrincha077/StockScout-Desktop-Lab.git) ;;
  *) echo 'Refusing to publish outside the isolated mobile repository' >&2; exit 1 ;;
esac
test -f "$snapshot_root/manifest.json"
case "$snapshot_root" in
  "$(git rev-parse --show-toplevel)"/*) echo 'Snapshot must be outside the checkout' >&2; exit 1 ;;
esac
git config user.name 'StockScout Mobile Lab'
git config user.email '197657686+Garrincha077@users.noreply.github.com'
git config pack.window 0
git config pack.compression 1
mkdir -p work
git fetch --depth=1 origin mobile-live:refs/remotes/origin/mobile-live
# Keep the running scanner and enrichment scripts pinned to their source SHA.
publish_root="$(mktemp -d "${RUNNER_TEMP:?}/mobile-publish.XXXXXX")"
git worktree add --detach "$publish_root" origin/mobile-live
trap 'git worktree remove --force "$publish_root"' EXIT
git -C "$publish_root" restore --source "$code_commit" --staged --worktree -- web
rm -rf "$publish_root/web/snapshot-data"
mkdir -p "$publish_root/web/snapshot-data"
cp -a "$snapshot_root/." "$publish_root/web/snapshot-data/"
rm -f "$publish_root/web/snapshot-data/checkpoint.json"
git -C "$publish_root" add web
while IFS= read -r changed_path; do
  case "$changed_path" in
    web/*) ;;
    *) echo 'Refusing to publish changes outside web/' >&2; exit 1 ;;
  esac
done < <(git -C "$publish_root" diff --cached --name-only)
if git -C "$publish_root" diff --cached --quiet; then
  git -C "$publish_root" rev-parse HEAD > work/mobile-publication-commit.txt
  echo 'Verified snapshot and web application already published'
  exit 0
fi
git -C "$publish_root" -c user.name='StockScout Mobile Lab' -c user.email='197657686+Garrincha077@users.noreply.github.com' commit --quiet -m "Publish verified mobile scan $run_id"
git -C "$publish_root" rev-parse HEAD > work/mobile-publication-commit.txt
git -C "$publish_root" show -s --format='%H %s'
git -C "$publish_root" push origin HEAD:mobile-live
