#!/usr/bin/env python3
"""Read-only admission of an already running, explicitly isolated review stack.

No Docker startup, exec, login, data query, public request or credential output.
This checks current attachment/configuration, not data provenance or hosting approval.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
from pathlib import Path
import re
import subprocess

from validate_testflight_review_config import (
    BIND_MOUNTS, EDGE_NETWORK, ISOLATED_NETWORK, ROOT, VOLUME_MOUNTS,
    candidate_image_labels, render_and_validate, require, review_name,
    ReviewConfigurationError,
)

PROJECT_LABEL = "com.docker.compose.project"
SERVICES = ("backend", "frontend", "postgres")
ID = re.compile(r"[0-9a-f]{64}")
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
MAX_RESPONSE = 32 * 1024


def docker_environment():
    # Ignore inherited DOCKER_HOST/CONTEXT, TLS, Compose and proxy overrides.
    allowed = {"PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "TMPDIR", "LANG", "LC_ALL"}
    return {k: v for k, v in os.environ.items() if k.upper() in allowed}


class LocalDocker:
    """Restrict the operator to an explicit local Unix-socket Docker context."""
    def __init__(self, context: str):
        require(isinstance(context, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", context) is not None,
                "Explicit Docker context required")
        self.context = context
        meta = self.json("context", "inspect", context)
        require(len(meta) == 1 and meta[0].get("Name") == context, "Docker context identity unavailable")
        endpoint = meta[0].get("Endpoints", {}).get("docker", {}).get("Host", "")
        require(os.name == "posix" and endpoint.startswith("unix:///") and "?" not in endpoint
                and "#" not in endpoint, "Review inspection requires a local Unix-socket Docker context")

    def raw(self, *args):
        try:
            return subprocess.run(["docker", "--context", self.context, *args],
                                  cwd=ROOT, env=docker_environment(), check=True,
                                  capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.SubprocessError):
            raise ReviewConfigurationError("Read-only Docker inspection failed") from None

    def json(self, *args):
        data = json.loads(self.raw(*args))
        require(isinstance(data, list) and all(isinstance(item, dict) for item in data),
                "Docker inspect response malformed")
        return data

    def ids(self, filter_value=None):
        args = ["ps", "--all", "--quiet", "--no-trunc"]
        if filter_value is not None:
            args.extend(["--filter", filter_value])
        ids = self.raw(*args).splitlines()
        require(len(ids) <= 100 and len(ids) == len(set(ids)) and all(ID.fullmatch(v) for v in ids),
                "Docker container identity list malformed")
        return set(ids)

    def all_mounts(self):
        # The Docker volume filter is documented for running containers.
        # Enumerate ALL IDs explicitly, then inspect only Id and Mounts,
        # not other containers' environment, logs, or data.
        ids = self.ids()
        require(bool(ids), "Docker container inventory is empty")
        lines = self.raw("container", "inspect", "--format", "{{json .Id}} {{json .Mounts}}",
                         *sorted(ids)).splitlines()
        result = {}
        decoder = json.JSONDecoder()
        for line in lines:
            cid, offset = decoder.raw_decode(line)
            mounts = json.loads(line[offset:])
            require(cid in ids and cid not in result and isinstance(mounts, list)
                    and all(isinstance(m, dict) for m in mounts), "Malformed container mount inventory")
            result[cid] = mounts
        require(set(result) == ids, "Container mount inventory changed or incomplete")
        return result


def environment(entries):
    require(isinstance(entries, list), "Container/image environment unavailable")
    result = {}
    for entry in entries:
        key, sep, value = entry.partition("=")
        require(bool(key and sep) and key not in result, "Invalid runtime environment")
        result[key] = value
    return result


def single(items, message):
    require(len(items) == 1, message)
    return items[0]


def check_labels(labels, name, kind, key):
    labels = labels or {}
    require(labels.get(PROJECT_LABEL) == name and labels.get("com.docker.compose." + kind) == key,
            "Foreign or unlabelled review " + kind)


def check_runtime(model, values, docker):
    name = review_name(values["INHUIS_REVIEW_ID"])
    ids = docker.ids("label=" + PROJECT_LABEL + "=" + name)
    require(len(ids) == len(SERVICES), "Review project must contain exactly three containers")
    containers = {}
    for item in docker.json("container", "inspect", *sorted(ids)):
        cid = item.get("Id")
        labels = item.get("Config", {}).get("Labels") or {}
        service = labels.get("com.docker.compose.service")
        require(cid in ids and service in SERVICES and service not in containers, "Unexpected review container")
        check_labels(labels, name, "service", service)
        require(labels.get("com.docker.compose.oneoff", "").lower() == "false",
                "One-off review container is not a service")
        state = item.get("State", {})
        require(state.get("Status") == "running" and state.get("Running") is True
                and not state.get("Restarting") and not state.get("Paused"), "Review service is not running")
        if service == "postgres":
            require(state.get("Health", {}).get("Status") == "healthy", "Review database is not healthy")
        containers[service] = item
    require(set(containers) == set(SERVICES)
            and {c["Id"] for c in containers.values()} == ids, "Incomplete review container identity")

    networks = {}
    for key in (ISOLATED_NETWORK, EDGE_NETWORK):
        network_name = f"{name}_{key}"
        net = single(docker.json("network", "inspect", network_name), "Review network unavailable")
        check_labels(net.get("Labels"), name, "network", key)
        require(net.get("Name") == network_name and ID.fullmatch(net.get("Id", ""))
                and net.get("Driver") == "bridge" and net.get("Scope") == "local"
                and net.get("Internal") is (key == ISOLATED_NETWORK)
                and not net.get("Options"), "Review network is not the expected local bridge")
        expected = ids if key == ISOLATED_NETWORK else {containers["frontend"]["Id"]}
        require(set(net.get("Containers") or {}) == expected, "Foreign or missing review network peer")
        networks[key] = net

    attached_mounts = docker.all_mounts()
    require(ids.issubset(attached_mounts), "Review mount inventory differs from project")
    volumes = {}
    for service, mounts in VOLUME_MOUNTS.items():
        for key in mounts.values():
            volume_name = f"{name}_{key}"
            volume = single(docker.json("volume", "inspect", volume_name), "Review volume unavailable")
            check_labels(volume.get("Labels"), name, "volume", key)
            require(volume.get("Name") == volume_name and volume.get("Driver") == "local"
                    and volume.get("Scope") == "local" and not volume.get("Options")
                    and Path(volume.get("Mountpoint", "")).is_absolute(), "Review volume is not local and dedicated")
            consumers = set()
            mountpoint = Path(volume["Mountpoint"])
            for cid, actual in attached_mounts.items():
                for mount in actual:
                    source = Path(mount.get("Source") or ".")
                    # Reject foreign named-volume consumers and direct
                    # overlapping binds, including stopped containers.
                    if mount.get("Name") == volume_name or (
                        source.is_absolute() and
                        (source.is_relative_to(mountpoint) or mountpoint.is_relative_to(source))
                    ):
                        consumers.add(cid)
            require(consumers == {containers[service]["Id"]}, "Review volume is shared with another container")
            volumes[key] = volume

    require(len({v["Mountpoint"] for v in volumes.values()}) == len(volumes), "Review volumes share storage paths")
    image_ids = {}
    for service, container in containers.items():
        config = container["Config"]
        host = container["HostConfig"]
        require(host.get("Privileged") is False and not any(host.get(k) for k in (
            "CapAdd", "Devices", "DeviceRequests", "VolumesFrom", "ExtraHosts", "SecurityOpt", "PidMode",
        )) and host.get("IpcMode", "") in ("", "private"),
                "Unsafe container runtime override")
        expected_networks = {ISOLATED_NETWORK, EDGE_NETWORK} if service == "frontend" else {ISOLATED_NETWORK}
        attached = container["NetworkSettings"]["Networks"]
        require(set(attached) == {f"{name}_{key}" for key in expected_networks}
                and host.get("NetworkMode") in attached,
                "Unexpected review service network attachment")
        for key in expected_networks:
            require(attached[f"{name}_{key}"].get("NetworkID") == networks[key]["Id"], "Review network ID mismatch")

        expected_ports = {"80/tcp": [{"HostIp": "127.0.0.1",
                                      "HostPort": values["INHUIS_REVIEW_FRONTEND_PORT"]}]} if service == "frontend" else {}
        require((host.get("PortBindings") or {}) == expected_ports and not host.get("PublishAllPorts"),
                "Unexpected requested host port")
        actual_ports = {k: v for k, v in (container["NetworkSettings"].get("Ports") or {}).items() if v}
        require(actual_ports == expected_ports, "Unexpected effective host port")

        actual = container.get("Mounts") or []
        expected_targets = set(VOLUME_MOUNTS[service]) | set(BIND_MOUNTS[service])
        require(len(actual) == len(expected_targets) and {m.get("Destination") for m in actual} == expected_targets,
                "Unexpected running review mount")
        for mount in actual:
            target = mount["Destination"]
            if target in VOLUME_MOUNTS[service]:
                key = VOLUME_MOUNTS[service][target]
                require(mount.get("Type") == "volume" and mount.get("Name") == volumes[key]["Name"]
                        and mount.get("Source") == volumes[key]["Mountpoint"] and mount.get("RW") is True,
                        "Running review data mount differs from dedicated volume")
            else:
                require(mount.get("Type") == "bind" and mount.get("RW") is False
                        and Path(mount.get("Source", "")).resolve() == BIND_MOUNTS[service][target].resolve(),
                        "Unexpected running review bind mount")

        image_id = container.get("Image", "")
        require(IMAGE_ID.fullmatch(image_id) is not None, "Container image ID unavailable")
        image = single(docker.json("image", "inspect", image_id), "Review service image unavailable")
        require(image.get("Id") == image_id, "Review service image ID mismatch")
        if service == "postgres":
            require(config.get("Image") == model["services"]["postgres"]["image"]
                    and config["Image"] in (image.get("RepoTags") or []), "Unexpected running PostgreSQL image")
        else:
            labels = image.get("Config", {}).get("Labels") or {}
            require(all(labels.get(k) == v for k, v in candidate_image_labels(values).items()),
                    "Review image candidate labels mismatch")
        image_config = image["Config"]
        require(all(config.get(k) == image_config.get(k) for k in ("Cmd", "Entrypoint", "User", "WorkingDir")),
                "Review container entrypoint differs from image")
        expected_env = environment(image_config.get("Env") or [])
        expected_env.update(model["services"][service].get("environment") or {})
        require(environment(config.get("Env")) == expected_env, "Running review environment differs from resolved configuration")
        image_ids[service] = image_id

    # Only non-secret identities; still not a claim about data origin or bytes.
    return {"containers": {k: c["Id"] for k, c in containers.items()},
            "images": image_ids,
            "networks": {k: n["Id"] for k, n in networks.items()},
            "volumes": sorted(v["Name"] for v in volumes.values())}


def read_loopback_json(port, path):
    require(path in ("/api/health", "/api/version", "/version.json"), "Unexpected local review probe path")
    conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=10)
    try:
        conn.request("GET", path, headers={"Accept": "application/json", "Cache-Control": "no-cache"})
        response = conn.getresponse()
        require(response.status == 200 and response.getheader("Content-Type", "").split(";")[0].strip().lower()
                == "application/json", "Review loopback did not return HTTP 200 JSON")
        body = response.read(MAX_RESPONSE + 1)
        require(len(body) <= MAX_RESPONSE, "Review loopback response exceeds limit")
        return json.loads(body)
    except (OSError, ValueError, http.client.HTTPException):
        raise ReviewConfigurationError("Review loopback probe failed") from None
    finally:
        conn.close()


def verify_loopback(values, read_json=read_loopback_json):
    port = values["INHUIS_REVIEW_FRONTEND_PORT"]
    health = read_json(port, "/api/health")
    require(isinstance(health, dict) and health.get("status") == "ok" and health.get("datastore") == "postgresql"
            and health.get("database") == review_name(values["INHUIS_REVIEW_ID"]), "Review database or health mismatch")
    version = read_json(port, "/api/version")
    require(isinstance(version, dict) and version.get("version") == values["INHUIS_REVIEW_VERSION"]
            and version.get("source") == "VERSION.txt", "Review backend version mismatch")
    frontend = read_json(port, "/version.json")
    require(isinstance(frontend, dict) and frontend.get("version") == values["INHUIS_REVIEW_VERSION"]
            and frontend.get("commit") == values["INHUIS_REVIEW_COMMIT"], "Review frontend candidate mismatch")


def verify_runtime(env_file, context):
    model, values = render_and_validate(env_file)
    docker = LocalDocker(context)
    before = check_runtime(model, values, docker)
    verify_loopback(values)
    require(check_runtime(model, values, docker) == before, "Review runtime changed during inspection")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--context", required=True, help="Explicit local Docker context on approved dedicated Linux host")
    args = parser.parse_args()
    try:
        verify_runtime(args.env_file, args.context)
    except ReviewConfigurationError as exc:
        parser.exit(1, f"REVIEW_RUNTIME_REJECTED: {exc}\n")
    except (KeyError, TypeError, AttributeError, OSError, ValueError, subprocess.SubprocessError):
        parser.exit(1, "REVIEW_RUNTIME_REJECTED: malformed or unavailable runtime input\n")
    print("INHUIS_TESTFLIGHT_REVIEW_RUNTIME_GREEN (read-only local snapshot; no data provenance, public HTTPS or deployment proof)")


if __name__ == "__main__":
    main()
