#!/usr/bin/env bash
# Encrypted cloud data for the PUBLIC repository (owner, 17 Dec 2026).
#   load: fetch branch "data", decrypt data.enc into cloud/ (empty cloud/ on the first run)
#   save: pack cloud/, encrypt it, force-push it as one commit to branch "data"
# The key comes only from the DATA_KEY secret. Nothing readable is ever committed or printed.
# The data branch is overwritten each run, so the repository does not grow.
set -euo pipefail
cmd="${1:-}"
: "${DATA_KEY:?DATA_KEY secret is missing}"
export DATA_KEY

case "$cmd" in
  load)
    mkdir -p cloud
    # A missing branch (exit 2) means the first run. Any other failure stops the run, so a
    # network hiccup can never make "save" overwrite the data with an empty folder.
    set +e; git ls-remote --exit-code --heads origin data > /dev/null; found=$?; set -e
    if [ "$found" -eq 0 ]; then
      git fetch --quiet --depth 1 origin data
      git show FETCH_HEAD:data.enc > /tmp/data.enc
      openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:DATA_KEY \
        -in /tmp/data.enc | tar -xzf - -C cloud
      rm -f /tmp/data.enc
      echo "data loaded"
    elif [ "$found" -eq 2 ]; then
      echo "no data branch yet, starting empty"
    else
      echo "could not reach the data branch, stopping" >&2
      exit 1
    fi
    ;;
  save)
    [ -d cloud ] || exit 0
    tar -czf - -C cloud . | openssl enc -aes-256-cbc -salt -pbkdf2 -iter 200000 \
      -pass env:DATA_KEY -out /tmp/data.enc
    # One commit with one file, made with git plumbing so the checkout of main is untouched.
    blob="$(git hash-object -w /tmp/data.enc)"
    tree="$(printf '100644 blob %s\tdata.enc\n' "$blob" | git mktree)"
    commit="$(GIT_AUTHOR_NAME="github-actions[bot]" GIT_COMMITTER_NAME="github-actions[bot]" \
      GIT_AUTHOR_EMAIL="41898282+github-actions[bot]@users.noreply.github.com" \
      GIT_COMMITTER_EMAIL="41898282+github-actions[bot]@users.noreply.github.com" \
      git commit-tree "$tree" -m "encrypted data [skip ci]")"
    rm -f /tmp/data.enc
    git push --quiet --force origin "$commit:refs/heads/data" \
      && echo "data saved" || echo "push failed, the next run will catch up"
    ;;
  *)
    echo "usage: cloud_data.sh load|save" >&2
    exit 2
    ;;
esac
