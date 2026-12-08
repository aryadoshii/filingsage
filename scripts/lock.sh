#!/usr/bin/env bash
# `make lock`: the one command for upgrading dependencies. Resolves the newest
# versions that pyproject.toml and ui/requirements.txt allow, inside the same
# base image the app runs on (so the answer is for Linux, not for this
# machine), and rewrites the three lock files. Nothing is installed here:
# review the diff, then `make test && make up` before committing it.
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE=$(awk '/^FROM/ {print $2; exit}' Dockerfile)
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT

echo "Resolving in $IMAGE (downloads every package; takes a few minutes)"
docker run -i --rm -v "$PWD:/repo:ro" -v "$OUT:/out" "$IMAGE" sh -es <<'INNER'
export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore
direct() {
  python -c "import tomllib; p = tomllib.load(open('/repo/pyproject.toml', 'rb'))['project']; print('\n'.join($1))"
}
python -m venv /tmp/api
direct "p['dependencies']" > /tmp/api.in
/tmp/api/bin/pip install -q -r /tmp/api.in
/tmp/api/bin/pip freeze > /out/api
direct "p['optional-dependencies']['dev']" > /tmp/dev.in
/tmp/api/bin/pip install -q -r /tmp/dev.in -c /out/api
/tmp/api/bin/pip freeze > /out/all
python -m venv /tmp/ui
/tmp/ui/bin/pip install -q -r /repo/ui/requirements.txt
/tmp/ui/bin/pip freeze > /out/ui
INNER

write() { # file, title, source
  {
    printf '# %s\n' "$2"
    printf '# Exact versions of every package, direct and transitive. Used as a pip\n'
    printf '# constraints file. Do not edit by hand: `make lock` rewrites it (decision #43).\n'
    cat "$3"
  } > "$1"
}
grep -vxFf "$OUT/api" "$OUT/all" > "$OUT/dev"
write requirements/api.lock "API / worker / beat / migrate image (and the test venv)" "$OUT/api"
write requirements/dev.lock "Test and lint tools, on top of api.lock (not in any image)" "$OUT/dev"
write ui/requirements.lock "Dashboard image" "$OUT/ui"
git --no-pager diff --stat -- requirements ui/requirements.lock
