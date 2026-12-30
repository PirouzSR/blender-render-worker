#!/usr/bin/env bash
# Publishes a local image as X.Y.Z, X.Y and latest. CI calls it after all tests; there is no need to run it by hand.
#
#   scripts/publish_image.sh LOCAL-IMAGE REPOSITORY X.Y.Z
set -euo pipefail

local_image=$1 repository=$2 version=$3
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "$version is not a version like 1.2.3" >&2; exit 2; }

if docker buildx imagetools inspect "$repository:$version" >/dev/null 2>&1; then
  echo "$repository:$version is already published and is never overwritten" >&2
  exit 1
fi

# TrueNAS asks the registry for an index or a Docker manifest. A plain OCI manifest, which newer Docker versions
# push, gets no answer there, and no update would ever be noticed. So all tags point to an index.
docker tag "$local_image" "$repository:build-$version"
docker push --quiet "$repository:build-$version"
docker buildx imagetools create --prefer-index \
  --tag "$repository:${version%.*}" --tag "$repository:latest" "$repository:build-$version"

for tag in "${version%.*}" latest; do
  type=$(docker buildx imagetools inspect --raw "$repository:$tag" | jq -r .mediaType)
  case $type in
    application/vnd.oci.image.index.v1+json | application/vnd.docker.distribution.manifest.list.v2+json) ;;
    *) echo "$repository:$tag has the type $type, TrueNAS would not see updates" >&2; exit 1 ;;
  esac
done
# Last, because this tag means "finished": after an interruption the whole script can run again.
docker buildx imagetools create --prefer-index --tag "$repository:$version" "$repository:build-$version"
echo "Published $repository:$version, ${version%.*} and latest"
