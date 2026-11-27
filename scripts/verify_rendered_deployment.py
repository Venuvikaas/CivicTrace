"""Static checks on actual rendered API manifests; never a deployment approval."""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml  # type: ignore[import-untyped]


class PolicyError(ValueError):
    """Fixed reason codes only; manifest values can contain operator secrets."""


def require(condition: Any, code: str) -> None:
    if not condition:
        raise PolicyError(code)


def quantity(value: Any, cpu: bool = False) -> Decimal:
    text = str(value)
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(m|Ki|Mi|Gi|Ti|K|M|G|T)?", text)
    require(match, "invalid_resource_quantity")
    assert match
    number, suffix = Decimal(match[1]), match[2]
    scales = {
        "m": Decimal(".001"),
        "Ki": Decimal(1024),
        "Mi": Decimal(1024**2),
        "Gi": Decimal(1024**3),
        "Ti": Decimal(1024**4),
        "K": Decimal(1000),
        "M": Decimal(1000**2),
        "G": Decimal(1000**3),
        "T": Decimal(1000**4),
    }
    require(not cpu or suffix in (None, "m"), "invalid_cpu_quantity")
    return number * scales.get(suffix, Decimal(1))


def secure_url(value: str, fixture: bool) -> None:
    url = urlsplit(value)
    hostname = url.hostname
    require(
        url.scheme == "https"
        and hostname
        and not url.username
        and not url.password
        and not url.query
        and not url.fragment
        and "\\" not in value,
        "https_endpoint_required",
    )
    assert hostname is not None
    require(
        fixture or not hostname.endswith((".invalid", ".example", ".test")),
        "synthetic_endpoint_requires_fixture_mode",
    )


def peer_allowed(peer: dict[str, Any], fixture: bool) -> None:
    if "ipBlock" in peer:
        require(set(peer) == {"ipBlock"} and set(peer["ipBlock"]) == {"cidr"}, "unbounded_peer")
        network = ipaddress.ip_network(peer["ipBlock"]["cidr"], strict=True)
        require(
            network.prefixlen > 0
            and not network.is_multicast
            and not network.is_loopback
            and not network.is_unspecified,
            "unbounded_peer",
        )
        if not fixture:
            docs = [
                ipaddress.ip_network(value)
                for value in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")
            ]
            require(
                not any(network.version == row.version and network.overlaps(row) for row in docs),
                "synthetic_network_requires_fixture_mode",
            )
    else:
        require(set(peer) == {"namespaceSelector", "podSelector"}, "unbounded_peer")
        for key in ("namespaceSelector", "podSelector"):
            selector = peer[key]
            require(set(selector) == {"matchLabels"} and selector["matchLabels"], "unbounded_peer")


def evaluate(
    documents: list[dict[str, Any]],
    expected_image: str,
    namespace: str,
    fixture: bool = False,
) -> dict[str, Any]:
    versions = {
        "Deployment": "apps/v1",
        "Service": "v1",
        "ServiceAccount": "v1",
        "Ingress": "networking.k8s.io/v1",
        "NetworkPolicy": "networking.k8s.io/v1",
        "PodDisruptionBudget": "policy/v1",
        "HorizontalPodAutoscaler": "autoscaling/v2",
    }
    require(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", namespace), "invalid_namespace")
    require(
        documents and all(d.get("kind") in versions for d in documents),
        "unexpected_resource_or_generated_secret",
    )
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for document in documents:
        require(
            document.get("apiVersion") == versions[document["kind"]]
            and document["metadata"].get("namespace", namespace) == namespace,
            "resource_api_or_namespace_mismatch",
        )
        by_kind.setdefault(document["kind"], []).append(document)
    for kind in ("Deployment", "Service", "ServiceAccount", "Ingress", "NetworkPolicy"):
        require(len(by_kind.get(kind, [])) == 1, "required_unique_resource_missing")
    deployment = by_kind["Deployment"][0]
    require(
        deployment["metadata"]["labels"].get("civictrace.io/component") == "api",
        "api_role_required",
    )
    is_fixture = (
        deployment["metadata"].get("annotations", {}).get("civictrace.io/fixture-only") == "true"
    )
    require(fixture == is_fixture, "fixture_mode_does_not_match_manifest")
    pod = deployment["spec"]["template"]["spec"]
    require(pod.get("automountServiceAccountToken") is False, "service_account_token_exposure")
    require(
        not any(pod.get(key, False) for key in ("hostNetwork", "hostPID", "hostIPC")),
        "host_namespace_exposure",
    )
    require(
        not pod.get("initContainers") and not pod.get("ephemeralContainers"), "unexpected_container"
    )
    require(
        pod.get("serviceAccountName") not in (None, "", "default"),
        "dedicated_service_account_required",
    )
    account = by_kind["ServiceAccount"][0]
    require(
        account["metadata"]["name"] == pod["serviceAccountName"]
        and account.get("automountServiceAccountToken") is False,
        "service_account_token_exposure",
    )
    context = pod.get("securityContext", {})
    require(
        context.get("runAsNonRoot") is True
        and context.get("runAsUser") == 1000
        and context.get("runAsGroup") == 1000
        and context.get("seccompProfile", {}).get("type") == "RuntimeDefault",
        "pod_identity_or_seccomp",
    )
    containers = pod["containers"]
    require(len(containers) == 1 and containers[0].get("name") == "api", "api_role_required")
    container = containers[0]
    require(
        re.fullmatch(r"[^@\s]+@sha256:[a-f0-9]{64}", container.get("image", ""))
        and container["image"] == expected_image,
        "expected_api_digest_required",
    )
    repo = expected_image.split("@")[0]
    require(":" not in repo.rsplit("/", 1)[-1], "mutable_tag_disallowed")
    require(fixture or ".invalid" not in repo, "synthetic_image_requires_fixture_mode")
    require(
        container.get("ports") == [{"name": "http", "containerPort": 8000, "protocol": "TCP"}],
        "unreviewed_container_port",
    )
    security = container.get("securityContext", {})
    require(
        security.get("runAsNonRoot") is True
        and security.get("privileged") is False
        and security.get("allowPrivilegeEscalation") is False
        and security.get("readOnlyRootFilesystem") is True
        and security.get("capabilities", {}).get("drop") == ["ALL"]
        and not security.get("capabilities", {}).get("add")
        and security.get("seccompProfile", {}).get("type") == "RuntimeDefault",
        "container_privilege_or_filesystem",
    )
    resources = container.get("resources", {})
    for name in ("cpu", "memory"):
        requested = quantity(resources["requests"][name], name == "cpu")
        limit = quantity(resources["limits"][name], name == "cpu")
        require(0 < requested <= limit, "resource_limits_required")
    require(not container.get("envFrom"), "bulk_secret_injection")
    env = {entry["name"]: entry for entry in container.get("env", [])}
    require(len(env) == len(container.get("env", [])), "duplicate_environment_name")
    literals = {
        "CIVICTRACE_ENV": "production",
        "AUTH_MODE": "oidc",
        "CIVICTRACE_STORE": "s3",
        "LOG_LEVEL": "info",
    }
    refs = {
        "DATABASE_URL",
        "CIVICTRACE_AUTH_DATABASE_URL",
        "REDIS_URL",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
    }
    public = {"OIDC_ISSUER", "OIDC_CLIENT_ID", "S3_ENDPOINT_URL", "S3_BUCKET_ORIGINALS"}
    require(set(env) == set(literals) | refs | public, "unexpected_or_missing_api_environment")
    for key, value in literals.items():
        require(
            env[key].get("value") == value and "valueFrom" not in env[key],
            "production_profile_required",
        )
    for key in public:
        require(
            isinstance(env[key].get("value"), str)
            and env[key]["value"]
            and "valueFrom" not in env[key],
            "public_configuration_required",
        )
    for key in ("OIDC_ISSUER", "S3_ENDPOINT_URL"):
        secure_url(env[key]["value"], fixture)
    references = {}
    for key in refs:
        entry = env[key]
        require(
            "value" not in entry and set(entry.get("valueFrom", {})) == {"secretKeyRef"},
            "existing_application_secret_reference_required",
        )
        ref = entry["valueFrom"]["secretKeyRef"]
        require(
            ref.get("name") and ref.get("key") and ref.get("optional") is False,
            "existing_application_secret_reference_required",
        )
        references[key] = (ref["name"], ref["key"])
    require(
        references["DATABASE_URL"] != references["CIVICTRACE_AUTH_DATABASE_URL"],
        "database_role_references_must_differ",
    )
    volumes = pod.get("volumes", [])
    require(
        len(volumes) == 1
        and volumes[0].get("name") == "tmp"
        and set(volumes[0]) == {"name", "emptyDir"}
        and volumes[0]["emptyDir"].get("medium") == "Memory"
        and 0 < quantity(volumes[0]["emptyDir"]["sizeLimit"]) <= quantity("128Mi"),
        "unreviewed_or_unbounded_mount",
    )
    require(
        container.get("volumeMounts") == [{"name": "tmp", "mountPath": "/tmp"}],  # noqa:S108 -- validates a manifest, creates no path
        "unreviewed_or_unbounded_mount",
    )
    selector = deployment["spec"]["selector"]["matchLabels"]
    labels = deployment["spec"]["template"]["metadata"]["labels"]
    require(
        selector
        and deployment["spec"]["selector"] == {"matchLabels": selector}
        and all(labels.get(key) == value for key, value in selector.items()),
        "selector_does_not_bind_api_pods",
    )
    service_document = by_kind["Service"][0]
    service = service_document["spec"]
    service_ports = service.get("ports", [])
    require(
        service.get("type") == "ClusterIP"
        and not service.get("externalIPs")
        and service.get("selector") == selector
        and len(service_ports) == 1,
        "service_exposure",
    )
    service_port = service_ports[0].get("port")
    require(
        type(service_port) is int
        and 0 < service_port <= 65535
        and service_ports
        == [{"name": "http", "port": service_port, "targetPort": "http", "protocol": "TCP"}],
        "service_port_does_not_bind_api",
    )
    policy = by_kind["NetworkPolicy"][0]["spec"]
    require(
        policy.get("podSelector") == {"matchLabels": selector}
        and set(policy.get("policyTypes", [])) == {"Ingress", "Egress"},
        "network_policy_not_bound",
    )
    dns: set[tuple[str, int]] = set()
    https = False
    for direction, peers_key in (("ingress", "from"), ("egress", "to")):
        require(policy.get(direction), "network_policy_missing")
        for rule in policy[direction]:
            require(
                set(rule) == {peers_key, "ports"} and rule[peers_key] and rule["ports"],
                "unbounded_network_rule",
            )
            for peer in rule[peers_key]:
                peer_allowed(peer, fixture)
            for port in rule["ports"]:
                require(
                    set(port) == {"protocol", "port"}
                    and port["protocol"] in ("TCP", "UDP")
                    and type(port["port"]) is int
                    and 0 < port["port"] <= 65535,
                    "unbounded_network_port",
                )
                if direction == "egress":
                    https |= port == {"protocol": "TCP", "port": 443}
                    for peer in rule[peers_key]:
                        if (
                            peer.get("namespaceSelector", {})
                            .get("matchLabels", {})
                            .get("kubernetes.io/metadata.name")
                            == "kube-system"
                            and peer.get("podSelector", {}).get("matchLabels", {}).get("k8s-app")
                            == "kube-dns"
                        ):
                            dns.add((port["protocol"], port["port"]))
    require({("UDP", 53), ("TCP", 53)} <= dns and https, "dns_and_https_egress_required")
    ingress = by_kind["Ingress"][0]["spec"]
    require(
        ingress.get("ingressClassName") and ingress.get("tls") and "defaultBackend" not in ingress,
        "tls_ingress_required",
    )
    hosts = {rule["host"] for rule in ingress["rules"]}
    secured = {
        host for tls in ingress["tls"] if tls.get("secretName") for host in tls.get("hosts", [])
    }
    require(hosts and hosts <= secured, "tls_ingress_required")
    backend = {
        "service": {"name": service_document["metadata"]["name"], "port": {"number": service_port}}
    }
    for rule in ingress["rules"]:
        paths = rule["http"]["paths"]
        require(
            paths and all(path.get("backend") == backend for path in paths),
            "ingress_backend_does_not_bind_api",
        )
    for host in hosts:
        secure_url("https://" + host, fixture)
    return {
        "scope": "static_rendered_api_manifest_checks",
        "fixture": is_fixture,
        "expected_image_reference_matched": True,
        "configuration_checks_passed": True,
        "network_rule_checks": "static_shape_only",
        "approved_network_destinations_verified": False,
        "artifact_role_provenance_verified": False,
        "secret_contents_verified": False,
        "target_tls_cni_enforcement_verified": False,
        "upstream_tls_verified": False,
        "production_acceptance": False,
    }


class UniqueLoader(yaml.SafeLoader):  # type: ignore[misc]
    pass


def unique_mapping(loader: Any, node: Any, deep: bool = False) -> dict[str, Any]:
    pairs = loader.construct_pairs(node, deep=deep)
    require(len({key for key, _ in pairs}) == len(pairs), "duplicate_yaml_key")
    return dict(pairs)


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--expected-api-image", required=True)
    parser.add_argument(
        "--namespace", required=True, help="Namespace used for unqualified resources."
    )
    parser.add_argument("--allow-synthetic-fixture", action="store_true")
    args = parser.parse_args()
    try:
        require(args.manifest.stat().st_size <= 2_000_000, "manifest_size_limit")
        docs = [doc for doc in yaml.load_all(args.manifest.read_text(), Loader=UniqueLoader) if doc]
        print(
            json.dumps(
                evaluate(
                    docs, args.expected_api_image, args.namespace, args.allow_synthetic_fixture
                )
            )
        )
        return 0
    except (ValueError, KeyError, TypeError, AttributeError, OSError, yaml.YAMLError):
        print(
            json.dumps(
                {
                    "configuration_checks_passed": False,
                    "production_acceptance": False,
                    "reason": "rendered_manifest_refused",
                }
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
