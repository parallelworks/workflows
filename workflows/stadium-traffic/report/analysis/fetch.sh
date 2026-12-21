#!/bin/bash
# Copies what the report uses from a run's job directory on the cluster into ../data/<folder>/:
# study.json and results.csv as the run wrote them, the assumptions it was given, and the road
# summary roads.py makes there. Run once per run, with pw signed in as the runs' owner:
#   fetch.sh <cluster, as pw ssh takes it> <run slug> <folder, e.g. run-1> [picture]
# picture: a game day of the run's Design Explorer study, as case_<n>; its animation and its
# still before the game are copied to ../figures/day.gif and day.png
set -e -o pipefail
cluster="$1"; run="$2"; folder="$3"; picture="$4"
here="$(cd "$(dirname "$0")" && pwd)"
out="${here}/../data/${folder}"
mkdir -p "${out}"
pw ssh "${cluster}" "mkdir -p report-analysis && cat > report-analysis/roads.py" < "${here}/roads.py"
# a run started from a file keeps its job directory under its slug, a registered workflow's
# under the workflow's name and the run's number
pw ssh "${cluster}" "set -e; job=~/pw/jobs/${run}; [ -d \"\${job}\" ] || job=~/pw/jobs/${run%-*}/${run##*-}; cd \"\${job}\"; . ./env.sh; . ./inputs.sh
  python ~/report-analysis/roads.py study \"\${model_dir}\" ~/report-analysis/${run} >&2
  cp assumptions.txt study/site/study.json study/site/results.csv ~/report-analysis/${run}/
  gzip -9 -n -c study/site/geo.json > ~/report-analysis/geo.json.gz
  if [ -n \"${picture}\" ]; then cp study/site/explorer/${picture}/images/traffic.gif ~/report-analysis/${run}/day.gif; cp study/site/explorer/${picture}/images/before.png ~/report-analysis/${run}/day.png; fi
  cd ~/report-analysis && tar czf - geo.json.gz -C ${run} \$(cd ${run} && ls)" > "${out}/.fetch.tgz"
tar xzf "${out}/.fetch.tgz" -C "${out}"
mv "${out}/geo.json.gz" "${out}/../geo.json.gz"
if [ -n "${picture}" ]; then mkdir -p "${here}/../figures"; mv "${out}/day.gif" "${out}/day.png" "${here}/../figures/"; fi
rm "${out}/.fetch.tgz"
ls -la "${out}"
