"""Start the unchanged server-session entrypoint in a loopback-only CI runtime."""
import os
from urllib.parse import urlsplit
from policy import install_python_egress_guard

runner = os.environ.get("RUNNER_OS")
linux_smoke = runner == "Linux" and os.environ.get("IOS_CI_STARTUP_ONLY") == "true"
if os.environ.get("GITHUB_ACTIONS") != "true" or not (runner == "macOS" or linux_smoke):
    raise SystemExit("Only the disposable macOS runner or explicit Linux startup check is supported")
db = urlsplit(os.environ["DATABASE_URL"])
if (db.hostname, db.port, db.path, db.username) != (
    "127.0.0.1", 15432, "/inhuis_ios_ci", "rezzerv_app"
):
    raise SystemExit("Unexpected database; refuse to start")
if os.environ.get("REZZERV_ENV") != "test" or os.environ.get("REZZERV_PROVISION_TEST_HOUSEHOLD_ZERO") != "true":
    raise SystemExit("Disposable CI system household provisioning must be explicitly enabled")
if os.environ.get("MIGRATION_DATABASE_URL"):
    raise SystemExit("Migration credentials must not enter the runtime")
install_python_egress_guard()
import uvicorn
uvicorn.run("app.session_entrypoint:app", host="127.0.0.1", port=18000,
            proxy_headers=True, forwarded_allow_ips="127.0.0.1", access_log=False)
