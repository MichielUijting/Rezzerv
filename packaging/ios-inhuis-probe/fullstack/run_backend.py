"""Start the unchanged server-session entrypoint in a loopback-only CI runtime."""
import faulthandler
import os
import signal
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
# Only structural Python frames (no arguments/locals) on a stalled startup.
# Stop collecting after the real app's startup handlers have finished.
faulthandler.register(signal.SIGUSR1, all_threads=True)
faulthandler.dump_traceback_later(60, repeat=True)
print("INHUIS_IOS_BACKEND_STARTUP_STAGE=import", flush=True)
import uvicorn
from app.session_entrypoint import app
# Diagnostics are opt-in only on the exact separate PR763 Intel branch.
if os.environ.get("IOS_CI_ARTICLE_API_DIAGNOSTIC") == "true":
    from app.db import engine
    from article_api_observer import install
    install(app, engine)
# Separate completion of imports from actually entering ASGI startup.
faulthandler.dump_traceback_later(60, repeat=True)
print("INHUIS_IOS_BACKEND_STARTUP_STAGE=uvicorn", flush=True)


async def startup_entered():
    print("INHUIS_IOS_BACKEND_STARTUP_STAGE=lifespan", flush=True)


async def startup_complete():
    faulthandler.cancel_dump_traceback_later()
    print("INHUIS_IOS_BACKEND_STARTUP_STAGE=ready", flush=True)


# Preserve production handler order; add CI-only markers around them.
app.router.on_startup.insert(0, startup_entered)
app.add_event_handler("startup", startup_complete)
uvicorn.run(app, host="127.0.0.1", port=18000,
            proxy_headers=True, forwarded_allow_ips="127.0.0.1", access_log=False)
