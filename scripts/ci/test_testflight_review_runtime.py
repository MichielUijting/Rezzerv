"""Contract tests with synthetic Docker-inspect responses; no Docker mutation."""
import copy
import http.client
import json
import unittest
from unittest.mock import patch, MagicMock

import validate_testflight_review_runtime as runtime
from test_testflight_review_config import fixture
from validate_testflight_review_config import ReviewConfigurationError, VOLUME_MOUNTS, BIND_MOUNTS


class FakeDocker:
    def __init__(self):
        self.model, self.values = fixture()
        name = runtime.review_name(self.values["INHUIS_REVIEW_ID"])
        self.name = name
        labels = {runtime.PROJECT_LABEL: name}
        self.containers = {}
        self.images = {}
        self.networks = {}
        self.volumes = {}
        self.foreign_mounts = {}
        for i, key in enumerate(("review_private", "review_edge"), 1):
            self.networks[name + "_" + key] = {
                "Name": name + "_" + key, "Id": f"{i:064x}",
                "Driver": "bridge", "Scope": "local", "Internal": key == "review_private",
                "Options": {}, "Labels": {**labels, "com.docker.compose.network": key},
                "Containers": {},
            }
        for i, service in enumerate(runtime.SERVICES, 10):
            cid = f"{i:064x}"
            image_id = "sha256:" + f"{i + 10:064x}"
            image = {
                "Id": image_id, "RepoTags": ["postgres:17-alpine"] if service == "postgres" else [],
                "Config": {"Env": ["PATH=/usr/bin"], "Cmd": ["fixture"], "Entrypoint": None,
                           "WorkingDir": "/app", "User": "", "Labels": runtime.candidate_image_labels(self.values)},
            }
            self.images[image_id] = image
            mounts = []
            for target, key in VOLUME_MOUNTS[service].items():
                n = name + "_" + key
                volume = {"Name": n, "Driver": "local", "Scope": "local", "Options": None,
                          "Mountpoint": "/var/lib/docker/volumes/" + n + "/_data",
                          "Labels": {**labels, "com.docker.compose.volume": key}}
                self.volumes[n] = volume
                mounts.append({"Type": "volume", "Name": n, "Destination": target,
                               "RW": True, "Source": volume["Mountpoint"]})
            for target, source in BIND_MOUNTS[service].items():
                mounts.append({"Type": "bind", "Destination": target, "Source": str(source), "RW": False})
            attached = {n: {"NetworkID": ninfo["Id"]} for n, ninfo in self.networks.items()
                        if n.endswith("_review_private") or service == "frontend"}
            for n in attached:
                self.networks[n]["Containers"][cid] = {}
            ports = {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "18180"}]} if service == "frontend" else {}
            config = copy.deepcopy(image["Config"])
            config["Image"] = "postgres:17-alpine" if service == "postgres" else name + "-" + service
            config["Labels"] = {**labels, "com.docker.compose.service": service, "com.docker.compose.oneoff": "False"}
            config["Env"] += [f"{k}={v}" for k, v in self.model["services"][service].get("environment", {}).items()]
            self.containers[service] = {
                "Id": cid, "Config": config, "Image": image_id, "Mounts": mounts,
                "State": {"Status": "running", "Running": True, "Health": {"Status": "healthy"}},
                "HostConfig": {"Privileged": False, "IpcMode": "private",
                               "NetworkMode": name + "_review_private", "PortBindings": copy.deepcopy(ports)},
                "NetworkSettings": {"Networks": attached, "Ports": ports},
            }

    def ids(self, filter_value):
        if filter_value == "label=" + runtime.PROJECT_LABEL + "=" + self.name:
            return {c["Id"] for c in self.containers.values()}
        raise AssertionError("Unexpected Docker filter")

    def all_mounts(self):
        return {**{c["Id"]: c["Mounts"] for c in self.containers.values()},
                **self.foreign_mounts}

    def json(self, kind, verb, *names):
        if verb != "inspect":
            raise AssertionError("Only inspection allowed")
        objects = {
            "container": {c["Id"]: c for c in self.containers.values()},
            "network": self.networks, "volume": self.volumes, "image": self.images,
        }[kind]
        return [objects[n] for n in names]


class RuntimeTests(unittest.TestCase):
    def assert_rejected(self, change):
        d = FakeDocker()
        change(d)
        with self.assertRaises(ReviewConfigurationError):
            runtime.check_runtime(d.model, d.values, d)

    def test_running_topology_and_provenance_fields(self):
        d = FakeDocker()
        proof = runtime.check_runtime(d.model, d.values, d)
        self.assertEqual(set(proof["containers"]), set(runtime.SERVICES))
        self.assertEqual(len(proof["volumes"]), 6)
        for value in d.values.values():
            if len(value) == 64:
                self.assertNotIn(value, repr(proof))

    def test_foreign_or_missing_container_and_wrong_image(self):
        for change in (
            lambda d: d.containers.pop("frontend"),
            lambda d: d.containers["backend"]["Config"]["Labels"].update({runtime.PROJECT_LABEL: "production"}),
            lambda d: d.containers["postgres"]["State"]["Health"].update(Status="unhealthy"),
            lambda d: d.containers["frontend"]["State"].update(Running=False),
            lambda d: d.images[d.containers["backend"]["Image"]]["Config"]["Labels"].update(
                {"org.opencontainers.image.revision": "wrong"}),
            lambda d: d.images[d.containers["postgres"]["Image"]].update(RepoTags=["postgres:16"]),
            lambda d: d.containers["backend"]["Config"].update(Cmd=["different-command"]),
        ):
            with self.subTest(change=change):
                self.assert_rejected(change)

    def test_public_ports_and_network_aliases(self):
        for change in (
            lambda d: d.containers["backend"]["HostConfig"].update(PortBindings={"8000/tcp": [{}]}),
            lambda d: d.containers["frontend"]["NetworkSettings"]["Ports"]["80/tcp"][0].update(HostIp="0.0.0.0"),
            lambda d: d.containers["postgres"]["NetworkSettings"]["Ports"].update({"5432/tcp": [{}]}),
            lambda d: d.containers["backend"]["HostConfig"].update(Privileged=True),
            lambda d: d.networks[d.name + "_review_private"].update(Internal=False),
            lambda d: d.networks[d.name + "_review_private"]["Containers"].update({"f"*64: {}}),
            lambda d: d.containers["backend"]["NetworkSettings"]["Networks"][d.name + "_review_private"].update(NetworkID="wrong"),
            lambda d: d.containers["postgres"]["HostConfig"].update(NetworkMode="host"),
        ):
            with self.subTest(change=change):
                self.assert_rejected(change)

    def test_shared_storage_and_environment_override(self):
        for change in (
            lambda d: d.foreign_mounts.update({"f"*64: [{"Name": d.name + "_rezzerv_postgres"}]}),
            lambda d: d.foreign_mounts.update({"f"*64: [{"Source": "/var/lib/docker/volumes"}]}),
            lambda d: d.volumes[d.name + "_rezzerv_postgres"].update(Options={"device": "/production"}),
            lambda d: d.volumes[d.name + "_rezzerv_postgres"].update(Mountpoint=d.volumes[d.name + "_rezzerv_u2net"]["Mountpoint"]),
            lambda d: d.containers["backend"]["Mounts"][0].update(Name="foreign"),
            lambda d: d.containers["postgres"]["Mounts"][1].update(RW=True),
            lambda d: d.containers["backend"]["Config"]["Env"].append("UNEXPECTED_OVERRIDE=secret-value"),
            lambda d: d.containers["backend"]["Config"]["Env"].append("DATABASE_URL=wrong"),
        ):
            with self.subTest(change=change):
                self.assert_rejected(change)

    def test_exact_loopback_identity(self):
        d = FakeDocker()
        v = d.values
        bodies = {
            "/api/health": {"status": "ok", "datastore": "postgresql", "database": d.name},
            "/api/version": {"version": v["INHUIS_REVIEW_VERSION"], "source": "VERSION.txt"},
            "/version.json": {"version": v["INHUIS_REVIEW_VERSION"], "commit": v["INHUIS_REVIEW_COMMIT"]},
        }
        def read(port, path):
            self.assertEqual(port, "18180")
            return bodies[path]
        runtime.verify_loopback(v, read)
        for path, key, wrong in (
            ("/api/health", "database", "production"),
            ("/api/health", "status", "error"),
            ("/api/version", "source", "unknown"),
            ("/api/version", "version", "old"),
            ("/version.json", "commit", "wrong"),
        ):
            old = bodies[path][key]
            bodies[path][key] = wrong
            with self.assertRaises(ReviewConfigurationError):
                runtime.verify_loopback(v, read)
            bodies[path][key] = old

    def test_loopback_no_redirect_oversize_or_non_json(self):
        with patch.object(http.client, "HTTPConnection") as factory:
            conn = factory.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.getheader.return_value = "application/json; charset=utf-8"
            response.read.return_value = b'{"ok":true}'
            self.assertEqual(runtime.read_loopback_json("18180", "/api/health"), {"ok": True})
            factory.assert_called_with("127.0.0.1", 18180, timeout=10)
            for status, content_type, body in (
                (302, "application/json", b"{}"), (200, "text/html", b"{}"),
                (200, "application/json", b" "*(runtime.MAX_RESPONSE+1)),
                (200, "application/json", b"not-json"),
            ):
                response.status = status
                response.getheader.return_value = content_type
                response.read.return_value = body
                with self.assertRaises(ReviewConfigurationError):
                    runtime.read_loopback_json("18180", "/api/health")
            with self.assertRaises(ReviewConfigurationError):
                runtime.read_loopback_json("18180", "/admin")

    def test_all_mount_inventory_uses_all_containers_and_no_secrets(self):
        cid = "a"*64
        with patch.object(runtime.LocalDocker, "json", return_value=[
            {"Name": "local", "Endpoints": {"docker": {"Host": "unix:///var/run/docker.sock"}}}
        ]), patch.object(runtime.LocalDocker, "raw", side_effect=[cid, json.dumps(cid)+" []"]) as raw:
            docker = runtime.LocalDocker("local")
            self.assertEqual(docker.all_mounts(), {cid: []})
            self.assertEqual(raw.call_args_list[0].args, ("ps", "--all", "--quiet", "--no-trunc"))
            self.assertEqual(raw.call_args_list[1].args,
                             ("container", "inspect", "--format", "{{json .Id}} {{json .Mounts}}", cid))

    def test_remote_context_and_mid_probe_change_rejected(self):
        with patch.object(runtime.LocalDocker, "json", return_value=[
            {"Name": "remote", "Endpoints": {"docker": {"Host": "ssh://other/host"}}}
        ]):
            with self.assertRaises(ReviewConfigurationError):
                runtime.LocalDocker("remote")
        d = FakeDocker()
        with patch.object(runtime, "render_and_validate", return_value=(d.model, d.values)), \
                patch.object(runtime, "LocalDocker", return_value=d), \
                patch.object(runtime, "verify_loopback"), \
                patch.object(runtime, "check_runtime", side_effect=[{"containers": "before"}, {"containers": "after"}]):
            with self.assertRaises(ReviewConfigurationError):
                runtime.verify_runtime(None, "local")


if __name__ == "__main__":
    unittest.main()
