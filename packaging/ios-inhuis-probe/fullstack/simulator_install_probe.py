"""PR763: isolate the real Intel CoreSimulator installation path.

No backend, PostgreSQL, frontend build, app compilation, login or functional
regression. Only the authenticated, previously built simulator App.app.
Metrics and allowlisted stack symbols are retained, never raw process args,
system logs, screenshots, device IDs or fixture data.
"""
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

BUNDLE = "nl.inhuis.iosprobe"
ALLOWED = frozenset({"simctl", "xcrun", "CoreSimulatorService", "com.apple.CoreSimulator.CoreSimulatorService", "Simulator",
                     "SimulatorTrampoline", "launchd_sim", "installd", "SpringBoard",
                     "backboardd", "mobile_installation_proxy", "containermanagerd"})
STACK_SYMBOLS = {
    "mach_msg": r"\b(?:mach_msg2_trap|mach_msg_trap|mach_msg2_internal|mach_msg)\b",
    "xpc_sync": r"\b(?:xpc_connection_send_message_with_reply_sync|_xpc_connection_send_message_with_reply_sync)\b",
    "condition_wait": r"\b(?:__ulock_wait2?|__psynch_cvwait|semaphore_wait_trap|pthread_cond_wait)\b",
    "dispatch_wait": r"\b(?:_dispatch_semaphore_wait_slow|__DISPATCH_WAIT_FOR_QUEUE__|dispatch_group_wait)\b",
    "run_loop": r"\b(?:CFRunLoopRunSpecific|__CFRunLoopRun|CFRunLoopRun)\b",
    "filesystem": r"\b(?:pread|pwrite|fsync|copyfile|fcopyfile|open|read|write|stat|getattrlist)\b",
    "signature_validation": r"\b(?:SecStaticCodeCheckValidity(?:WithErrors)?|SecCodeCheckValidity(?:WithErrors)?)\b",
}
ERROR_CATEGORIES = {
    "install_service_error": r"MIInstallerErrorDomain|IXUserPresentableErrorDomain|MobileInstallation",
    "simulator_service_error": r"CoreSimulatorService|com\.apple\.CoreSimulator|SimError",
    "connection_interrupted": r"connection (?:interrupted|invalidated|refused|lost)|broken pipe",
    "not_booted": r"not booted|current state: Shutdown",
    "not_installed": r"not installed|No such file or directory|application not found",
    "permission_denied": r"permission denied|not permitted|not authorized",
}

def emit(path, **values):
    record = {"monotonic_ms": round(time.monotonic()*1000), **values}
    with Path(path).open("a", encoding="utf-8") as out:
        out.write(json.dumps(record, sort_keys=True) + "\n")
    print("PR763_SIM_INSTALL " + json.dumps(record, sort_keys=True), flush=True)


def parse_processes(text):
    result = []
    for line in text.splitlines():
        fields = line.strip().split(None, 5)
        if len(fields) != 6:
            continue
        pid, ppid, cpu, rss, state, command = fields
        name = Path(command).name
        if name not in ALLOWED:
            continue
        try:
            result.append({"pid": int(pid), "ppid": int(ppid), "name": name,
                           "cpu_percent": float(cpu), "rss_kib": int(rss),
                           "state": state[:8]})
        except ValueError:
            continue
    return result


def stack_categories(text):
    return {name: len(re.findall(pattern, text)) for name, pattern in STACK_SYMBOLS.items()
            if re.search(pattern, text)}


def error_categories(text):
    return [name for name, pattern in ERROR_CATEGORIES.items()
            if re.search(pattern, text, re.I)]


def capture(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        return p.stdout if p.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def host_snapshot():
    ps = capture(["ps", "-axo", "pid,ppid,%cpu,rss,state,comm"])
    vm = capture(["vm_stat"])
    vm_values = {}
    if vm is not None:
        for label in ("Pages free", "Pages occupied by compressor", "Pageouts", "Swapouts"):
            match = re.search(r"^" + re.escape(label) + r":\s*(\d+)\.", vm, re.M)
            if match:
                vm_values[label] = int(match.group(1))
    return {"logical_cpus": os.cpu_count(), "load_1": round(os.getloadavg()[0], 2),
            "memory": vm_values, "processes": parse_processes(ps) if ps is not None else [],
            "ps_available": ps is not None, "vm_available": vm is not None}


def sample_wait(pid, directory, emit_path, phase, role):
    destination = Path(directory) / f"stack-{pid}.txt"
    try:
        p = subprocess.run(["sample", str(pid), "2", "10", "-file", str(destination)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12)
        if p.returncode == 0 and destination.is_file():
            emit(emit_path, event="wait_stack", phase=phase, role=role,
                 categories=stack_categories(destination.read_text(errors="replace")),
                 captured=True)
        else:
            emit(emit_path, event="wait_stack", phase=phase, role=role, captured=False,
                 reason="sample_unavailable_or_process_exited", exit_code=p.returncode)
    except (OSError, subprocess.TimeoutExpired):
        emit(emit_path, event="wait_stack", phase=phase, role=role, captured=False,
             reason="sample_command_unavailable")
    finally:
        destination.unlink(missing_ok=True)


class ProbeError(RuntimeError):
    pass


def run_stage(phase, command, budget, directory, evidence, *, allow_nonzero=False):
    """Observe actual process state before terminating an unresponsive probe.
    Budget is diagnostic containment only, never a functional-test pass.
    """
    stdout, stderr = Path(directory)/"stage-stdout.txt", Path(directory)/"stage-stderr.txt"
    emit(evidence, event="stage_start", phase=phase)
    started = time.monotonic()
    next_observation, next_stack = 10, 20
    deadline = False
    with stdout.open("wb") as out, stderr.open("wb") as err:
        with subprocess.Popen(command, stdout=out, stderr=err) as process:
            try:
                while process.poll() is None:
                    elapsed = time.monotonic()-started
                    if elapsed >= next_observation:
                        snap = host_snapshot()
                        emit(evidence, event="host_sample", phase=phase,
                             elapsed_ms=round(elapsed*1000), **snap)
                        next_observation = elapsed + 10
                        if elapsed >= next_stack:
                            sample_wait(process.pid, directory, evidence, phase, "command")
                            # Sample one relevant CoreSimulator service, not
                            # arbitrary processes or unrelated workloads.
                            services = [p for p in snap["processes"] if p["name"].endswith("CoreSimulatorService")]
                            if services:
                                sample_wait(services[0]["pid"], directory, evidence, phase, "core_simulator_service")
                            next_stack = elapsed + 60
                    if elapsed >= budget:
                        deadline = True
                        break
                    time.sleep(0.25)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
            rc = process.returncode
    result = stdout.read_text(errors="replace")
    errors = error_categories(stderr.read_text(errors="replace") + result)
    stdout.unlink(missing_ok=True)
    stderr.unlink(missing_ok=True)
    emit(evidence, event="stage_end", phase=phase, elapsed_ms=round((time.monotonic()-started)*1000),
         result="hung" if deadline else ("ok" if rc == 0 else "nonzero"),
         exit_code=rc, errors=errors)
    if deadline or (rc and not allow_nonzero):
        raise ProbeError(phase)
    return rc, result


def select_device(data):
    for runtime, entries in data["devices"].items():
        if "iOS-26" in runtime:
            for d in entries:
                if d.get("isAvailable") and d.get("name", "").startswith("iPhone"):
                    uuid.UUID(d["udid"])
                    return d["udid"], d["state"], runtime
    raise ProbeError("no_available_ios26_iphone")


def verify_app(path, expected_version):
    with (Path(path)/"Info.plist").open("rb") as f:
        info = plistlib.load(f)
    if info.get("CFBundleIdentifier") != BUNDLE or info.get("CFBundleShortVersionString") != expected_version:
        raise ProbeError("unexpected_app_identity")


def execute(app, version, evidence, scratch):
    # Same simulator choice, keyboard preference, temporary CA, installation
    # and app identity as run.sh, without backend/fixture/app launch.
    def stage(name, args, seconds, **kw):
        return run_stage(name, args, seconds, scratch, evidence, **kw)
    stage("keyboard_config", ["defaults", "write", "com.apple.iphonesimulator",
                              "ConnectHardwareKeyboard", "-bool", "NO"], 20)
    ca = Path(scratch)/"ca"
    config = ca.with_suffix(".cnf")
    config.write_text("""[req]
distinguished_name=dn
[dn]
[v3_ca]
basicConstraints=critical,CA:TRUE
keyUsage=critical,keyCertSign,cRLSign
subjectKeyIdentifier=hash
""")
    stage("ephemeral_ca", ["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                          "-subj","/CN=Inhuis ephemeral simulator CA","-config",str(config),
                          "-extensions","v3_ca","-keyout",str(ca.with_suffix(".key")),
                          "-out",str(ca.with_suffix(".crt"))], 30)
    _, raw = stage("select_device", ["xcrun","simctl","list","devices","available","-j"], 30)
    device, state, runtime = select_device(json.loads(raw))
    emit(evidence, event="device_selected", state=state, runtime=runtime)
    sim = ["xcrun", "simctl"]
    if state == "Shutdown":
        stage("simulator_boot", sim+["boot",device], 120)
    elif state != "Booted":
        raise ProbeError("unexpected_initial_device_state")
    stage("simulator_bootstatus", sim+["bootstatus",device,"-b"], 480)
    stage("simulator_ca", sim+["keychain",device,"add-root-cert",str(ca.with_suffix(".crt"))], 120)
    stage("terminate_previous", sim+["terminate",device,BUNDLE], 30, allow_nonzero=True)
    stage("uninstall_previous", sim+["uninstall",device,BUNDLE], 60, allow_nonzero=True)
    rc, _ = stage("verify_absence", sim+["get_app_container",device,BUNDLE], 30, allow_nonzero=True)
    if rc == 0:
        raise ProbeError("previous_app_still_present")
    _, apps = stage("confirm_app_absence", sim+["listapps",device], 30)
    if BUNDLE in apps:
        raise ProbeError("previous_app_still_present")
    stage("install_exact_original_app", sim+["install",device,str(app)], 240)
    _, path = stage("get_installed_app_container", sim+["get_app_container",device,BUNDLE,"app"], 30)
    installed = Path(path.strip())
    verify_app(installed, version)
    emit(evidence, event="installed_identity_verified", bundle=BUNDLE, version=version)
    # Exercise physical capture service independently without launching app.
    screenshot = Path(scratch)/"simulator.png"
    try:
        stage("simulator_screenshot", sim+["io",device,"screenshot",str(screenshot)], 60)
        with screenshot.open("rb") as f:
            if f.read(8) != b"\x89PNG\r\n\x1a\n" or screenshot.stat().st_size <= 8:
                raise ProbeError("invalid_screenshot")
        emit(evidence,event="simulator_capture_verified")
    finally:
        screenshot.unlink(missing_ok=True)
    emit(evidence, event="diagnostic_complete", result="green", functional_test=False)


def main():
    if not (os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_OS")=="macOS"
            and platform.system()=="Darwin" and platform.machine()=="x86_64"
            and os.environ.get("GITHUB_REPOSITORY")=="MichielUijting/Rezzerv"
            and os.environ.get("GITHUB_REF")=="refs/heads/codex/pr763-intel-postgres-diagnostic-b5dd432a"):
        raise SystemExit("isolated Intel GitHub diagnosis only")
    app, version, evidence = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    temp = Path(os.environ["RUNNER_TEMP"]).resolve()
    if not app.resolve().is_relative_to(temp) or not evidence.resolve().is_relative_to(temp):
        raise SystemExit("invalid disposable paths")
    verify_app(app, version)
    with tempfile.TemporaryDirectory(prefix="pr763-install-", dir=temp) as scratch:
        try:
            execute(app, version, evidence, scratch)
        except (ProbeError, OSError, ValueError, KeyError) as error:
            emit(evidence, event="diagnostic_complete", result="red", functional_test=False,
                 reason=str(error) if isinstance(error, ProbeError) else type(error).__name__)
            raise SystemExit(1)


if __name__ == "__main__":
    main()
