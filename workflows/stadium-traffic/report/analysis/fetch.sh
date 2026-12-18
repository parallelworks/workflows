#!/bin/bash
# Copies what the report uses from a run's job directory on the cluster into ../data/<folder>/:
# study.json and results.csv as the run wrote them, the assumptions it was given, and the road
# summary roads.py makes there. Run once per run, with pw signed in as the runs' owner:
#   fetch.sh <cluster, as pw ssh takes it> <run slug, e.g. stadium-traffic-00005> <folder, e.g. run-1>
set -e -o pipefail
cluster="$1"; run="$2"; folder="$3"
here="$(cd "$(dirname "$0")" && pwd)"
out="${here}/../data/${folder}"
job="pw/jobs/${run%-*}/${run##*-}"
mkdir -p "${out}"
pw ssh "${cluster}" "mkdir -p report-analysis && cat > report-analysis/roads.py" < "${here}/roads.py"
pw ssh "${cluster}" "set -e; cd ~/${job}; . ./env.sh; . ./inputs.sh
  python ~/report-analysis/roads.py study \"\${model_dir}\" ~/report-analysis/${run} >&2
  cp assumptions.txt study/site/study.json study/site/results.csv ~/report-analysis/${run}/
  gzip -9 -n -c study/site/geo.json > ~/report-analysis/geo.json.gz
  cd ~/report-analysis && tar czf - geo.json.gz -C ${run} assumptions.txt study.json results.csv roads.json roads.npz" > "${out}/.fetch.tgz"
tar xzf "${out}/.fetch.tgz" -C "${out}"
mv "${out}/geo.json.gz" "${out}/../geo.json.gz"
rm "${out}/.fetch.tgz"
ls -la "${out}"
