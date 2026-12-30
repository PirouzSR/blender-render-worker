#!/usr/bin/env bash
# Runs TrueNAS's own checks on the catalog app in truenas/ix-dev: metadata, form, ports, rendering, deployment.
#
#   scripts/check_catalog_app.sh          against the pinned state of https://github.com/truenas/apps
#   scripts/check_catalog_app.sh master   against today's state, do this before you propose the app there
#
# Needs git, Docker, jq, openssl and Python 3.11 or later with PyYAML. The image named in ix_values.yaml has to be
# published or present in the local Docker. The files that TrueNAS generates (app.yaml, item.yaml, README.md) are
# copied back here, so `git diff` shows what was out of date.
#
# Use a real x86-64 Linux machine: under emulation (a Mac with Apple silicon) TrueNAS's container misses system calls.
set -euo pipefail

catalog=${1:-781e4a32d05cfc4a1b3c0cd4a5b8cf5b401bd76b}
app=blender-render-worker
folder=ix-dev/community/$app
root=$(cd "$(dirname "$0")/.." && pwd)
clone=$root/.cache/truenas-apps

mkdir -p "$clone"
cd "$clone"
[ -d .git ] || git init -q
git fetch -q --depth 1 https://github.com/truenas/apps.git "$catalog"
git checkout -q --force -B master FETCH_HEAD
git clean -fdxq
git checkout -q -B add-app # their validator compares the branch with master
mkdir -p "$folder"
cp -R "$root/truenas/$folder/." "$folder/"

python3 .github/scripts/generate_metadata.py --train community --app "$app" --no-bump
for file in app.yaml item.yaml README.md; do cp "$folder/$file" "$root/truenas/$folder/$file"; done
git add "$folder"
git -c user.name=check -c user.email=check@localhost commit -q -m "Add $app"

# FAKE_ENV: there is no ZFS here. The user: files that belong to root would break the next step.
docker run --rm --platform linux/amd64 --user "$(id -u):$(id -g)" -e FAKE_ENV=1 -v "$PWD:/apps" \
  --entrypoint apps_dev_charts_validate ghcr.io/truenas/apps_validation:slim validate --path /apps
python3 .github/scripts/port_validation.py
for values in "$folder"/templates/test_values/*.yaml; do
  python3 .github/scripts/ci.py --train community --app "$app" --skip-metadata --test-file "$(basename "$values")"
done
echo "The catalog app passes TrueNAS's checks."
