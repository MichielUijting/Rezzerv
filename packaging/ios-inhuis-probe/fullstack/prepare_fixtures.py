"""Prepare only existing canonical fixtures required by each selected group."""
import json
import os
from pathlib import Path
import secrets
import sys

GROUP_FIXTURES = {
    "account": (),
    "shopping": ("unpack",),
    "inventory": ("unpack", "paging"),
    "kassa": ("kassa",),
    "almost": ("almost_out",),
    "native": ("almost_out",),
    "full": ("unpack", "kassa", "almost_out", "paging"),
}


def prepare_group(group, builders):
    return {name: builders[name]() for name in GROUP_FIXTURES[group]}


def main():
    group = os.environ["IOS_CI_GROUP"]
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("Disposable CI only")
    sys.path.insert(0, str(Path(os.environ["GITHUB_WORKSPACE"]) / "backend/tests"))

    def unpack():
        from p0_unpacking_fixture import prepare
        return prepare()

    def kassa():
        from p0_kassa_review_fixture import prepare
        return prepare()

    def almost_out():
        from p0_almost_out_recalculation_fixture import prepare
        return prepare()

    def paging():
        from inventory_pages_fixture import prepare
        return prepare()

    fixture = {
        "email": "ios-probe-" + os.environ["GITHUB_RUN_ID"] + "-" + os.environ["GITHUB_RUN_ATTEMPT"] + "@example.com",
        "password": "Ios-" + secrets.token_urlsafe(24) + "!9",
        "household": "Inhuis iOS CI test",
        **prepare_group(group, {"unpack": unpack, "kassa": kassa, "almost_out": almost_out, "paging": paging}),
    }
    for item in (fixture, *(v for v in fixture.values() if isinstance(v, dict))):
        if item.get("password"):
            print("::add-mask::" + item["password"])
    (Path(os.environ["IOS_CI_TMP"]) / "fixture.json").write_text(json.dumps(fixture))
    print("INHUIS_IOS_FIXTURE_GROUP_READY", group, ",".join(GROUP_FIXTURES[group]))


if __name__ == "__main__":
    main()
