"""Owned rootless web containers using the built image's real user and entry point."""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from urllib.parse import urlsplit

from scripts.disposable_services import _start_owned, _stop_unit, control, private_json
from tests.packaged_identity_fixture import PackagedHarness

LABEL = "io.civictrace.web-image-fixture-root"


class ContainerProcess:
    """Small process interface backed by actual owned container lifecycle/PID observations."""

    def __init__(self, identity, image, root, port):
        self.identity, self.expected_image, self.root, self.port = identity, image, root, port
        self.validate()
        try:
            _start_owned(identity)
            deadline = time.monotonic() + 15
            while not self.validate()["State"]["Running"]:
                assert time.monotonic() < deadline, "Owned web container failed to start"
                time.sleep(0.05)
            self.pid = self.validate()["State"]["Pid"]
            assert self.pid > 0
        except BaseException:
            self.terminate()
            raise

    def validate(self):
        actual = json.loads(control(["inspect", self.identity]))[0]
        host = actual["HostConfig"]
        if (
            actual["Id"] != self.identity
            or actual["Image"].removeprefix("sha256:")
            != self.expected_image.removeprefix("sha256:")
            or actual["Config"]["Labels"].get(LABEL) != str(self.root)
            or actual["Config"]["User"] != "node"
            or host["Privileged"]
            or not host["ReadonlyRootfs"]
            or host["PortBindings"]
            != {"3000/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(self.port)}]}
        ):
            raise ValueError("Owned web container identity or confinement mismatch")
        return actual

    def poll(self):
        return None if self.validate()["State"]["Running"] else 0

    def terminate(self):
        self.validate()
        control(["stop", "--time=5", self.identity])
        _stop_unit(self.identity)

    def kill(self):
        self.validate()
        control(["kill", self.identity])
        _stop_unit(self.identity)

    def wait(self, timeout=5):
        deadline = time.monotonic() + timeout
        while self.poll() is None:
            assert time.monotonic() < deadline, "Owned web container did not stop"
            time.sleep(0.05)
        return 0


class ImageHarness(PackagedHarness):
    def __init__(self, state):
        self.created = []
        self.image = os.environ["CIVICTRACE_WEB_TEST_IMAGE"]
        assert re.fullmatch(r"sha256:[a-f0-9]{64}", self.image)
        info = json.loads(control(["image", "inspect", self.image]))[0]
        assert info["Config"]["User"] == "node"
        assert info["Config"]["Cmd"] == ["node", "start.cjs"]
        super().__init__(state)

    def start_backend(self, i, environment):
        # A private per-container hosts file maps only fixture localhost to the
        # rootless host gateway. Host /etc/hosts and processing namespaces are untouched.
        issuer = "https://localhost:" + str(urlsplit(self.provider.issuer).port)
        self.provider.issuer = issuer
        config = json.loads(self.configs[i].read_text())
        config["env"]["CIVICTRACE_OIDC_ISSUER"] = issuer
        config["env"]["CIVICTRACE_API_BASE_URL"] = issuer + "/api/v1"
        config["env"]["CIVICTRACE_SESSION_REDIS_URL"] = self.state["redis_url"].replace(
            "@127.0.0.1:", "@localhost:"
        )
        private_json(self.configs[i], config)
        selected = {
            **config["env"],
            "HOSTNAME": "0.0.0.0",  # noqa:S104 -- only inside the rootless container namespace
            "PORT": "3000",
            "NODE_ENV": "production",
            "NEXT_TELEMETRY_DISABLED": "1",
            "NODE_EXTRA_CA_CERTS": "/run/ct-fixture-ca.pem",
        }
        assert all("\n" not in value and "\r" not in value for value in selected.values())
        envfile = self.root / ("web-env-" + secrets.token_hex(6))
        envfile.write_text("".join(key + "=" + value + "\n" for key, value in selected.items()))
        envfile.chmod(0o600)
        hosts = self.root / "web-fixture-hosts"
        hosts.write_text("10.0.2.2 localhost\n::1 ip6-localhost\n127.0.0.1 web-container-self\n")
        ca = self.root / "ca.pem"
        ca.chmod(0o644)  # Public certificate only; private key/state remain mode 600/700.
        port = self.backends[i]
        identity = control(
            [
                "create",
                "--pull=never",
                "--name=ct-web-image-" + secrets.token_hex(6),
                "--label=" + LABEL + "=" + str(self.root),
                "--network=slirp4netns:allow_host_loopback=true,port_handler=slirp4netns",
                "--hosts-file=" + str(hosts),
                "--env-file=" + str(envfile),
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--read-only",
                "--pids-limit=128",
                "--memory=536870912",
                "--memory-swap=536870912",
                "--cpus=1",
                "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=67108864,mode=1777",
                "--tmpfs=/app/.next/cache:rw,noexec,nosuid,nodev,size=67108864,mode=1777",
                f"--volume={ca}:/run/ct-fixture-ca.pem:ro",
                f"--publish=127.0.0.1:{port}:3000",
                self.image,
            ]
        ).strip()
        self.created.append(identity)
        private_json(
            self.root / "web-created-containers.json",
            {"image": self.image, "containers": self.created},
        )
        return ContainerProcess(identity, self.image, self.root, port)

    def stop(self):
        try:
            super().stop()
        finally:
            for identity in self.created:
                actual = json.loads(control(["inspect", identity]))[0]
                assert actual["Config"]["Labels"].get(LABEL) == str(self.root)
                assert actual["Image"].removeprefix("sha256:") == self.image.removeprefix("sha256:")
                assert not actual["State"]["Running"]
