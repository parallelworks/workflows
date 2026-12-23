#!/bin/bash
# Installs a pinned Java runtime and a pinned MATSim release once, in the shared software
# directory, and writes the file the steps and jobs source to find them. Both downloads are
# checked against the SHA-256 below before anything is unpacked. A later run finds the install
# complete and does nothing but write the file.
#   install.sh <env file to write>
set -e -o pipefail -x
env_file="$1"
matsim_version="2026.0"
matsim_url="https://github.com/matsim-org/matsim-libs/releases/download/${matsim_version}/matsim-${matsim_version}-release.zip"
matsim_sha256="210ce7d7f39751053229f65299d2288ac137ae7abf6f4e5dd4548ef4888063c6"
# MATSim 2026.0 is built for Java 25: Eclipse Temurin's runtime, without the compiler
java_version="25.0.5.1+2"
case "$(uname -m)" in
  x86_64) java_arch="x64"; java_sha256="2edef9e4f81ec5ee426d023336d4cfbd7b4644e99884e7a73a6a867b70b17acf" ;;
  aarch64) java_arch="aarch64"; java_sha256="c6161dcfb365024fbfbcda265343d562d6f821c78dd8e7aeaeaf294893f6ff8b" ;;
  *) echo "::error::no pinned Java runtime for a $(uname -m) node: install.sh knows x86_64 and aarch64"; exit 1 ;;
esac
java_url="https://github.com/adoptium/temurin25-binaries/releases/download/jdk-${java_version/+/%2B}/OpenJDK25U-jre_${java_arch}_linux_hotspot_${java_version/+/_}.tar.gz"

root="${service_parent_install_dir:-${HOME}/pw/software}/matsim/${matsim_version}"
if [ ! -f "${root}/.complete" ]; then
  mkdir -p "${root}"
  exec 9> "${root}/install.lock"
  locked=no
  if command -v flock >/dev/null 2>&1 && flock 9 2>/dev/null; then locked=yes; fi
  if [ ! -f "${root}/.complete" ]; then
    # the downloads of an install that was killed: under the lock no other install is at work
    if [ "${locked}" = yes ]; then rm -rf "${root}"/download.??????; fi
    echo "::notice::installing Java ${java_version} and MATSim ${matsim_version} (about 320 MB, once per cluster) in ${root}"
    tmp="$(mktemp -d "${root}/download.XXXXXX")"
    trap 'rm -rf "${tmp}"' EXIT
    fetch() {
      curl -LsSf --retry 5 -o "${tmp}/$2" "$1"
      echo "$3  ${tmp}/$2" | sha256sum -c - || { echo "::error::$2 does not have the pinned SHA-256: nothing was installed"; exit 1; }
    }
    fetch "${java_url}" java.tar.gz "${java_sha256}"
    fetch "${matsim_url}" matsim.zip "${matsim_sha256}"
    rm -rf "${root}/jre" "${root}/matsim-${matsim_version}"
    mkdir "${tmp}/jre"
    tar xzf "${tmp}/java.tar.gz" -C "${tmp}/jre" --strip-components=1
    python3 -m zipfile -e "${tmp}/matsim.zip" "${tmp}"
    mv "${tmp}/jre" "${root}/jre"
    mv "${tmp}/matsim-${matsim_version}" "${root}/matsim-${matsim_version}"
    rm -rf "${tmp}"
    trap - EXIT
    touch "${root}/.complete"
  fi
fi
cat > "${env_file}" <<ENV_EOF
export JAVA_HOME="${root}/jre"
export PATH="${root}/jre/bin:\${PATH}"
export MATSIM_HOME="${root}/matsim-${matsim_version}"
export MATSIM_JAR="${root}/matsim-${matsim_version}/matsim-${matsim_version}.jar"
export matsim_version="${matsim_version}"
ENV_EOF
. "${env_file}"
# the runtime needs a few system libraries: fail here, with the loader's own message
if ! said="$(java -version 2>&1)"; then
  echo "::error::the Java runtime does not start on this node: ${said}"; exit 1
fi
[ -f "${MATSIM_JAR}" ] || { echo "::error::no ${MATSIM_JAR}: remove ${root} and run again"; exit 1; }
echo "$(echo "${said}" | head -n 1), MATSim ${matsim_version} ready in ${root}"
