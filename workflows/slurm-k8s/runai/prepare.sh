#!/bin/bash
# Prepares a running slurm-k8s cluster for NVIDIA Run:ai: everything Run:ai's
# installation asks of a cluster that needs no NVIDIA credential. The GPU Operator
# is the workflow's own. Run it on the controller node as the user of the run:
#
#   pw ssh <cluster> 'bash -s' < workflows/slurm-k8s/runai/prepare.sh
#   pw ssh <cluster> 'bash -s -- runai.example.org' < workflows/slurm-k8s/runai/prepare.sh
#
# Without a name it uses runai.<public address>.sslip.io, which resolves to the
# controller: Run:ai refuses an IP address. It installs HAProxy's ingress
# controller on the controller's ports 80 and 443 and the kube-prometheus-stack,
# makes a certificate authority and a certificate for the name, and creates the
# namespaces and secrets Run:ai's charts read them from. All of it lives in the
# cluster and goes with it; the authority is kept in
# /var/lib/slurm-k8s/runai-ca, so a browser that trusts it once keeps trusting it.
# Running it again changes nothing that is already in place.
set -o pipefail
haproxy_version=1.58.2
prometheus_version=96.2.1
ca_dir=/var/lib/slurm-k8s/runai-ca

fail() {
    echo "ERROR: $1" >&2
    exit 1
}

state_dir=$(sudo sed -n 's/^state_dir=//p' /var/lib/slurm-k8s/owner 2> /dev/null)
[ -n "${state_dir}" ] && [ -s "${state_dir}/kubeconfig" ] || fail "No slurm-k8s cluster runs on this node, or another account installed it"
source "${state_dir}/cluster.env"
export KUBECONFIG="${state_dir}/kubeconfig"
kubectl() { /var/lib/rancher/rke2/bin/kubectl "$@"; }
helm() { "${state_dir}/bin/helm" "$@"; }
[ -x "${state_dir}/bin/helm" ] || fail "The cluster has no Helm: the workflow installs it with the GPU Operator, so give the cluster a pool of GPU nodes"

domain=$1
if [ -z "${domain}" ]; then
    [[ "${api_address}" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "The cluster's address ${api_address} is a name: pass the name Run:ai is to be reached at"
    domain="runai.${api_address//./-}.sslip.io"
fi
resolved=$(getent ahostsv4 "${domain}" | awk 'NR == 1 {print $1}')
[ -n "${resolved}" ] || fail "${domain} does not resolve"
echo "$(date) Run:ai's name is ${domain} (${resolved})"

controller_only() {
    # $1: indentation
    cat <<HERE
${1}nodeSelector:
${1}  node-role.kubernetes.io/control-plane: "true"
${1}tolerations:
${1}  - key: node-role.kubernetes.io/control-plane
${1}    operator: Exists
${1}    effect: NoSchedule
HERE
}

work=$(mktemp -d)
trap 'rm -rf "${work}"' EXIT
chmod 700 "${work}"

# The authority outlives the run; the certificate is made anew for the name
if ! sudo test -s "${ca_dir}/ca.key"; then
    sudo install -d -m 700 "${ca_dir}"
    sudo openssl req -x509 -newkey rsa:4096 -nodes -days 3650 -subj "/CN=slurm-k8s Run:ai CA" \
        -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
        -keyout "${ca_dir}/ca.key" -out "${ca_dir}/ca.crt" 2> /dev/null || fail "Could not make the certificate authority"
    sudo chmod 600 "${ca_dir}/ca.key"
fi
sudo cat "${ca_dir}/ca.crt" > "${work}/ca.crt"
(
    umask 077
    openssl req -newkey rsa:2048 -nodes -subj "/CN=${domain}" -keyout "${work}/tls.key" -out "${work}/tls.csr" 2> /dev/null
) || fail "Could not make the certificate's key"
printf 'subjectAltName=DNS:%s,DNS:*.%s\nbasicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n' "${domain}" "${domain}" > "${work}/tls.ext"
sudo openssl x509 -req -in "${work}/tls.csr" -CA "${ca_dir}/ca.crt" -CAkey "${ca_dir}/ca.key" -CAcreateserial \
    -days 825 -extfile "${work}/tls.ext" 2> /dev/null > "${work}/tls.crt" || fail "Could not sign the certificate"
openssl verify -CAfile "${work}/ca.crt" "${work}/tls.crt" > /dev/null || fail "The certificate does not verify against its authority"
cat "${work}/tls.crt" "${work}/ca.crt" > "${work}/fullchain.crt"
install -m 644 "${work}/ca.crt" "${state_dir}/runai-ca.crt"
echo "${domain}" > "${state_dir}/runai-domain"

apply() {
    kubectl apply -f - > /dev/null || fail "Could not create $1"
}
tls_secret() {
    # $1: namespace, $2: name
    kubectl -n "$1" create secret tls "$2" --cert "${work}/fullchain.crt" --key "${work}/tls.key" --dry-run=client -o yaml | apply "the secret $1/$2"
}
ca_secret() {
    kubectl -n "$1" create secret generic runai-ca-cert --from-file=runai-ca.pem="${work}/ca.crt" --dry-run=client -o yaml | apply "the secret $1/runai-ca-cert"
}
for namespace in runai-backend runai haproxy-controller; do
    kubectl create namespace "${namespace}" --dry-run=client -o yaml | apply "the namespace ${namespace}"
done
# The names Run:ai's documentation gives: the control plane's certificate, the
# cluster's and its wildcard, and the authority both sides are told to trust
tls_secret runai-backend runai-backend-tls
ca_secret runai-backend
tls_secret runai runai-cluster-domain-tls-secret
tls_secret runai runai-cluster-domain-star-tls-secret
ca_secret runai
kubectl -n runai label secret runai-ca-cert run.ai/cluster-wide=true run.ai/name=runai-ca-cert --overwrite > /dev/null
tls_secret haproxy-controller default-certificate
# Run:ai's services prefer nodes with this role; the tolerations are the installation's
kubectl label node control-plane node-role.kubernetes.io/runai-system=true --overwrite > /dev/null

# On the controller's own ports: there is no load balancer, and the name resolves
# to this node. The chart's CRD job gets the same placement as the controller, or
# it waits for a worker node and fails the release from there
{
    echo "controller:"
    echo "  kind: DaemonSet"
    echo "  daemonset:"
    echo "    useHostPort: true"
    echo "  service:"
    echo "    type: ClusterIP"
    echo "  ingressClassResource:"
    echo "    name: haproxy"
    echo "    default: true"
    echo "  defaultTLSSecret:"
    echo "    enabled: true"
    echo "    secretNamespace: haproxy-controller"
    echo "    secret: default-certificate"
    controller_only "  "
    echo "crdjob:"
    controller_only "  "
} > "${work}/haproxy.yaml"
echo "$(date) Installing HAProxy's ingress controller ${haproxy_version}"
helm upgrade --install haproxy-kubernetes-ingress kubernetes-ingress --repo https://haproxytech.github.io/helm-charts \
    --version "${haproxy_version}" --namespace haproxy-controller --values "${work}/haproxy.yaml" --wait --timeout 5m > "${work}/haproxy.log" 2>&1 \
    || { tail -n 20 "${work}/haproxy.log"; fail "HAProxy's ingress controller did not install"; }

{
    echo "grafana:"
    echo "  enabled: false"
    echo "alertmanager:"
    echo "  alertmanagerSpec:"
    controller_only "    "
    echo "prometheus:"
    echo "  prometheusSpec:"
    controller_only "    "
    echo "kube-state-metrics:"
    controller_only "  "
    echo "prometheusOperator:"
    controller_only "  "
    echo "  admissionWebhooks:"
    echo "    deployment:"
    controller_only "      "
    echo "    patch:"
    controller_only "      "
} > "${work}/prometheus.yaml"
echo "$(date) Installing the kube-prometheus-stack ${prometheus_version}"
helm upgrade --install prometheus kube-prometheus-stack --repo https://prometheus-community.github.io/helm-charts \
    --version "${prometheus_version}" --namespace monitoring --create-namespace --values "${work}/prometheus.yaml" --wait --timeout 10m > "${work}/prometheus.log" 2>&1 \
    || { tail -n 20 "${work}/prometheus.log"; fail "The kube-prometheus-stack did not install"; }

# No Ingress exists yet, so the controller answers 404, under the certificate made above
answer() {
    curl -s -o /dev/null -w '%{http_code}' --max-time 10 --cacert "${work}/ca.crt" "$@" "https://${domain}/"
}
inside=$(answer --resolve "${domain}:443:${private_ip}")
[ "${inside}" == "404" ] || fail "The ingress controller does not answer on the controller's port 443 under the new certificate (HTTP ${inside})"
outside=$(answer)
if [ "${outside}" != "404" ]; then
    echo "WARNING: https://${domain}/ does not answer at ${resolved} (HTTP ${outside}): TCP port 443 of the controller must be open to this node's own public address, to the compute nodes' and to the browsers that use Run:ai"
fi
waiting=$(kubectl get pods -A --field-selector=status.phase=Pending --no-headers 2> /dev/null | wc -l)
[ "${waiting}" -eq 0 ] || echo "WARNING: ${waiting} pods wait for a node; the autoscaler starts one for a pod that cannot run on the controller"

echo "$(date) The cluster is ready for Run:ai at https://${domain}"
echo "  certificate authority: ${state_dir}/runai-ca.crt (a browser has to trust it)"
echo "  ingress class: haproxy; Prometheus: namespace monitoring"
echo "  next: install.sh, with an NGC API key that may pull Run:ai"
