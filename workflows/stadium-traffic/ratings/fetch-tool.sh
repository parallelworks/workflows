#!/bin/bash
# Fetches the traffic-study tool and its studies when they are not on the cluster yet. The tool is
# private. Its repository's address is the form's Tool repository or the account variable
# RATINGS_TOOL_REPO, and the token that reads it is the secret account variable
# RATINGS_TOOL_TOKEN: this script finds all three in its environment, and nowhere else.
#
# The clone is partial and sparse: of the repository's files, only the tool and the studies
# config.json names are downloaded. The names of its other files and its history come with any
# clone, in the git folder; their contents do not.
#
# The token is in no argument, no file and no git setting: git asks a helper for it, the helper
# reads it from the environment of that one git command, and it answers only the host of the
# repository's address. Those git commands start from no GIT_ variable of the node, read neither
# the node's nor the user's git settings (git 2.32 or later, which the script asks for) and run
# no hook. Nothing here may run under set -x, which would print the token.
#   tool_dir=<folder to make> tool_ref=<branch or commit> fetch-tool.sh
set +x
set -e -o pipefail
umask 077
here="$(cd "$(dirname "$0")" && pwd)"
# unset first: a name the node happens to export would hand the value to every command below
unset ratings_token ratings_repo
ratings_token="$(printf '%s' "${RATINGS_TOOL_TOKEN}" | tr -d '[:space:]')"
ratings_repo="$(printf '%s' "${RATINGS_TOOL_REPO_FIELD}" | tr -d '[:space:]')"
case "${ratings_repo}" in ""|undefined) ratings_repo="$(printf '%s' "${RATINGS_TOOL_REPO}" | tr -d '[:space:]')" ;; esac
unset RATINGS_TOOL_TOKEN RATINGS_TOOL_REPO RATINGS_TOOL_REPO_FIELD
# the reason also goes to a file of the run's directory, which outlives the step's log on the
# cluster. No message carries the address or the token
stop() { echo "::error::$1"; echo "$1" > fetch-tool.stop 2>/dev/null || true; exit 1; }
rm -f fetch-tool.stop

[ -n "${tool_dir}" ] || stop "fetch-tool.sh needs tool_dir"
if [ -f "${tool_dir}/trafficstudy/pipeline.py" ]; then
  echo "the tool is already in ${tool_dir}: nothing fetched"
  exit 0
fi
if [ -e "${tool_dir}" ] && [ -n "$(ls -A "${tool_dir}" 2>/dev/null)" ]; then
  stop "${tool_dir} exists, is not empty and does not hold the traffic-study tool: nothing is fetched into it. Empty it, or set Traffic-Study directory to another folder"
fi
# An account with neither variable is told about both at once. "Did not reach this run" and not
# "is not saved": a workflow launched from the platform also has to be allowed to read them
allow="allow this workflow to read it if the platform asks, and run again; or copy the tool to ${tool_dir} by hand"
if [ -z "${ratings_repo}" ] && [ -z "${ratings_token}" ]; then
  stop "the traffic-study tool is not in ${tool_dir}, and neither the address of its private repository nor the token that reads it reached this run: save the https address as the account variable RATINGS_TOOL_REPO (pw variables -k RATINGS_TOOL_REPO) or type it in Tool repository, save a token as the secret account variable RATINGS_TOOL_TOKEN (pw variables -k RATINGS_TOOL_TOKEN), ${allow}"
fi
[ -n "${ratings_repo}" ] || stop "the traffic-study tool is not in ${tool_dir}, and the address of its private repository did not reach this run: save the https address as the account variable RATINGS_TOOL_REPO (pw variables -k RATINGS_TOOL_REPO) or type it in Tool repository, ${allow}"
host="${ratings_repo#https://}"
host="${host%%/*}"
if [ "${ratings_repo#https://}" = "${ratings_repo}" ] || ! [[ "${host}" =~ ^[A-Za-z0-9.-]+(:[0-9]+)?$ ]]; then
  stop "the tool's repository address must be https://<host>/<path>, with no user name and no token in it: the token goes in the account variable RATINGS_TOOL_TOKEN. If a token was typed in the address, treat it as exposed and replace it"
fi
[ -n "${ratings_token}" ] || stop "the traffic-study tool is not in ${tool_dir}, and the token that reads its private repository did not reach this run: save one as the secret account variable RATINGS_TOOL_TOKEN (pw variables -k RATINGS_TOOL_TOKEN), ${allow}"
[ -n "${tool_ref}" ] || stop "fetch-tool.sh needs tool_ref, a branch or a commit of the tool's repository"
version="$(git version 2>/dev/null | awk '{print $3}' || true)"
major="${version%%.*}"; minor="${version#*.}"; minor="${minor%%.*}"
if ! [[ "${major}" =~ ^[0-9]+$ && "${minor}" =~ ^[0-9]+$ ]] || [ "${major}" -lt 2 ] || { [ "${major}" -eq 2 ] && [ "${minor}" -lt 32 ]; }; then
  stop "this node's git is '${version:-missing}': the clone needs git 2.32 or later. Copy the tool to ${tool_dir} by hand, or load a newer git"
fi

# A subshell, so that the exported token ends with the one git command it is for; export and exec
# are the shell's own, so the token is never an argument of a program. HOME is an empty folder of
# this fetch: a .netrc of the user's with another account for the same host would otherwise be
# sent before the token is asked for
with_token() (
  unset "${!GIT_@}" XDG_CONFIG_HOME
  export RATINGS_TOOL_TOKEN="${ratings_token}" GIT_TERMINAL_PROMPT=0 GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null HOME="${tmp}/home"
  exec git -c credential.helper= -c core.hooksPath=/dev/null \
    -c "credential.https://${host}.helper="'!f() { test "$1" = get && printf "username=x-access-token\npassword=%s\n" "${RATINGS_TOOL_TOKEN}"; }; f' \
    "$@"
)
# the same without the token, for the git commands that talk to no server
without_token() (
  unset "${!GIT_@}" XDG_CONFIG_HOME
  export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null HOME="${tmp}/home"
  exec git -c credential.helper= -c core.hooksPath=/dev/null "$@"
)
# git's own words, with the repository taken out of them: the address typed, any other address,
# and its path and its host where git or the server name them without the https://
said() {
  local line shown="<the tool's repository>" other="<an address>" where="<its host>" address="[A-Za-z][A-Za-z0-9+.-]*://[^[:space:]'\"]+"
  local path="${ratings_repo#https://${host}/}"
  path="${path%/}"; path="${path%.git}"
  while IFS= read -r line || [ -n "${line}" ]; do
    line="${line//"${ratings_repo}"/${shown}}"
    while [[ "${line}" =~ ${address} ]]; do
      line="${line/"${BASH_REMATCH[0]}"/${other}}"
    done
    if [ -n "${path}" ]; then line="${line//"${path}"/${shown}}"; fi
    line="${line//"${host}"/${where}}"
    printf '  git: %s\n' "${line}"
  done < "$1"
}

parent="$(dirname "${tool_dir}")"
mkdir -p "${parent}"
# two runs that find the folder missing at the same time: the second waits, then finds the tool
exec 9> "${parent}/.fetch-tool.lock"
locked=no
if command -v flock >/dev/null 2>&1 && flock 9 2>/dev/null; then locked=yes; fi
if [ -f "${tool_dir}/trafficstudy/pipeline.py" ]; then
  echo "the tool is already in ${tool_dir}: another run fetched it meanwhile"
  exit 0
fi
# What a fetch that was killed left behind, a partial clone, is removed: while this run holds the
# lock no other fetch is at work. Without a lock (a file system that has none) nothing is removed
if [ "${locked}" = yes ]; then
  for old in "${parent}"/.fetch-tool.??????; do
    if [ -d "${old}" ]; then rm -rf "${old}"; fi
  done
fi
tmp="$(mktemp -d "${parent}/.fetch-tool.XXXXXX")"
mkdir "${tmp}/home"
trap 'rm -rf "${tmp}"' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
trap 'exit 129' HUP

echo "fetching the tool into ${tool_dir}: a partial and sparse clone at ${tool_ref}"
if ! with_token clone --quiet --filter=blob:none --no-checkout "${ratings_repo}" "${tmp}/tool" 2> "${tmp}/clone.err"; then
  said "${tmp}/clone.err"
  stop "could not clone the tool's repository: the address is wrong, or the token in RATINGS_TOOL_TOKEN has expired or cannot read it"
fi
python3 - "${here}/config.json" <<'PATTERNS_EOF' | without_token -C "${tmp}/tool" sparse-checkout set --no-cone --stdin
import json, sys
print("/trafficstudy/", "/pyproject.toml", "/uv.lock", "/README.md", sep="\n")
for study in json.load(open(sys.argv[1]))["studies"].values():
    print(f"/{study['folder']}/study.yaml", f"/{study['folder']}/inputs/", sep="\n")
PATTERNS_EOF
# A branch first, then a tag or a commit. With the token: a full commit id that is on no branch
# makes git ask the server for it, and what git then says goes through the same filter
resolve() { with_token -C "${tmp}/tool" rev-parse --verify --quiet "$1^{commit}" 2>> "${tmp}/resolve.err"; }
if ! commit="$(resolve "refs/remotes/origin/${tool_ref}" || resolve "${tool_ref}")"; then
  said "${tmp}/resolve.err"
  stop "the tool's repository has no branch or commit '${tool_ref}'"
fi
if ! with_token -C "${tmp}/tool" checkout --quiet --detach "${commit}" 2> "${tmp}/checkout.err"; then
  said "${tmp}/checkout.err"
  stop "could not check out ${tool_ref} of the tool's repository"
fi
for f in trafficstudy/pipeline.py pyproject.toml uv.lock; do
  [ -f "${tmp}/tool/${f}" ] || stop "${tool_ref} of the repository is not the traffic-study tool: it has no ${f}"
done
if [ -d "${tool_dir}" ]; then rmdir "${tool_dir}"; fi
mv "${tmp}/tool" "${tool_dir}"
echo "::notice::fetched the traffic-study tool at ${commit:0:7} into ${tool_dir} ($(du -sh "${tool_dir}" | cut -f1), its git folder included)"
