"""Authentic isolated backend requests for the exact failed mobile detail pair."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import http.client
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import re
import socket
import signal
import sys
import tempfile
import subprocess
import threading
import time
from urllib.parse import urlsplit

from article_api_observer import guarded_root,guarded_runner,FIXTURE_ARTICLE
from policy import allowed_api,install_python_egress_guard
from simulator_install_probe import host_snapshot,run_stage,select_device,ProbeError
from screenshot_capture import capture

# Exactly the existing CI proxy upstream request deadline, never extended.
HTTP_DEADLINE=45
PERMITTED_PHASES={"backend_only","simulator_booted","native_ui"}
COOKIE_NAME="rezzerv_session"
FIXTURE_HOUSEHOLD="p0-almost-out-recalculation-household"
EMIT_LOCK=threading.Lock()


def emit(destination,**row):
    event={"time_ms":round(time.time()*1000),**row}
    with EMIT_LOCK:
        with destination.open("a",encoding="utf-8") as f:
            f.write(json.dumps(event,sort_keys=True)+"\n")
        print("PR763_ARTICLE_API "+json.dumps(event,sort_keys=True),flush=True)


def endpoints():
    # The exact lightweight default of MobileArticlePage for a stable fixture
    # ID: no analysis and no GPC projection. Query timestamp is cache-busting.
    return {"article":"/api/household-articles/"+FIXTURE_ARTICLE+"?include_analysis=false",
            "inventory":"/api/dev/inventory-preview?household_article_id="+FIXTURE_ARTICLE+
                        "&include_gpc=false&_ts="+str(round(time.time()*1000))}


def request(out,phase,label,path,method="GET",payload=None,cookie=""):
    if phase not in PERMITTED_PHASES:
        raise ValueError("invalid phase")
    raw=None if payload is None else json.dumps(payload).encode()
    if not allowed_api(method,path,raw or b""):
        raise ValueError("outside existing loopback policy")
    conn=http.client.HTTPConnection("127.0.0.1",18000,timeout=HTTP_DEADLINE)
    headers={"Host":"127.0.0.1:18443","X-Forwarded-Proto":"https",
             "X-Inhuis-Diagnostic-Phase":phase,"Accept":"application/json",
             "Content-Type":"application/json","Cache-Control":"no-cache"}
    if cookie:
        headers["Cookie"]=cookie
    start=time.monotonic()
    stage="connect_or_send"
    status=None
    def elapsed():
        return round((time.monotonic()-start)*1000)
    emit(out,event="http_start",phase=phase,label=label)
    try:
        conn.request(method,path,body=raw,headers=headers)
        stage="response_headers"
        response=conn.getresponse()
        status=response.status
        emit(out,event="http_headers",phase=phase,label=label,status=status,elapsed_ms=elapsed())
        stage="response_body"
        data=response.read(8*1024*1024+1)
        if len(data)>8*1024*1024:
            raise ValueError("response too large")
        received_cookie=""
        if label=="login":
            jar=SimpleCookie()
            for k,v in response.getheaders():
                if k.lower()=="set-cookie":
                    jar.load(v)
            if COOKIE_NAME in jar:
                received_cookie=COOKIE_NAME+"="+jar[COOKIE_NAME].coded_value
        result=json.loads(data) if data else None
        emit(out,event="http_end",phase=phase,label=label,status=status,elapsed_ms=elapsed())
        return status,result,received_cookie
    except Exception as exc:
        # Never output exception details or response body.
        reason="timeout" if isinstance(exc,(socket.timeout,TimeoutError)) else "transport_or_response_error"
        emit(out,event="http_error",phase=phase,label=label,status=status,
             stage=stage,reason=reason,elapsed_ms=elapsed())
        return status,None,""
    finally:
        conn.close()


def validate(label,result,fixture):
    status,data,_=result
    if status!=200 or not isinstance(data,dict):
        return False
    if label=="article":
        return data.get("household_article_id")==fixture["article_id"] and isinstance(data.get("inventory"),list)
    if label=="inventory":
        rows=data.get("rows")
        if not isinstance(rows,list) or not rows:
            return False
        try:
            return (all(isinstance(r,dict) and r.get("household_article_id")==fixture["article_id"] for r in rows)
                    and any(r.get("id")==fixture["inventory_id"] for r in rows)
                    and sum(float(r.get("aantal") or 0) for r in rows)==float(fixture["initial_quantity"]))
        except (ValueError,TypeError):
            return False
    return False


ACTIVITY_SQL="""
SELECT pid,state,wait_event_type,wait_event,
 round(extract(epoch FROM (clock_timestamp()-query_start))*1000)::bigint,
 round(extract(epoch FROM (clock_timestamp()-xact_start))*1000)::bigint,
 pg_blocking_pids(pid)
FROM pg_stat_activity
WHERE datname=current_database() AND usename=current_user AND pid<>pg_backend_pid()
ORDER BY pid
"""
def safe_activity(row):
    pid,state,kind,event,query_age,xact_age,blocked=row
    def label(value):
        return value if value is None or re.fullmatch(r"[a-zA-Z0-9_ /-]{1,60}",value) else "other"
    return dict(pid=int(pid),state=label(state),wait_type=label(kind),wait_event=label(event),
                query_age_ms=query_age,xact_age_ms=xact_age,blocking_pids=[int(p) for p in blocked])


def database_dsn():
    dsn=os.environ["DATABASE_URL"]
    d=urlsplit(dsn)
    if (d.scheme,d.hostname,d.port,d.path,d.username)!=(
            "postgresql","127.0.0.1",15432,"/inhuis_ios_ci","rezzerv_app"):
        raise ValueError("unexpected isolated database")
    if d.query or d.fragment or not d.password:
        raise ValueError("invalid database boundary")
    return dsn


@contextmanager
def observe_database(out,phase,failed=None):
    import psycopg
    stop,ready=threading.Event(),threading.Event()
    successful=[]
    def monitor():
        try:
            with psycopg.connect(database_dsn(),connect_timeout=3,
                     options="-c statement_timeout=3000 -c default_transaction_read_only=on",
                     application_name="inhuis_article_diag_monitor",autocommit=True) as conn:
                while not stop.is_set():
                    started=time.monotonic()
                    rows=[safe_activity(row) for row in conn.execute(ACTIVITY_SQL).fetchall()]
                    emit(out,event="db_activity",phase=phase,
                         elapsed_ms=round((time.monotonic()-started)*1000),connections=rows)
                    successful.append(True)
                    ready.set()
                    stop.wait(2)
        except Exception:
            if failed is not None:
                failed.set()
            emit(out,event="db_monitor_unavailable",phase=phase)
        finally:
            ready.set()
    t=threading.Thread(target=monitor,daemon=True)
    t.start()
    try:
        ready.wait(8)
        yield successful
    finally:
        stop.set()
        t.join(6)
        if t.is_alive():
            emit(out,event="db_monitor_stop_pending",phase=phase)


def host(out,phase,point):
    try:
        s=host_snapshot()
        backend=os.environ.get("IOS_CI_DIAGNOSTIC_BACKEND_PID","")
        process={}
        if re.fullmatch(r"[1-9][0-9]{0,8}",backend):
            p=subprocess.run(["ps","-p",backend,"-o","%cpu=,rss="],capture_output=True,
                             text=True,timeout=5,check=True)
            fields=p.stdout.split()
            if len(fields)==2:
                process={"backend_cpu_percent":float(fields[0]),"backend_rss_kib":int(fields[1])}
        emit(out,event="host_context",phase=phase,point=point,load_1=s["load_1"],
             logical_cpus=s["logical_cpus"],memory=s["memory"],**process)
    except Exception:
        emit(out,event="host_context_unavailable",phase=phase,point=point)


def pair(out,phase,fixture,cookie):
    paths=endpoints()
    barrier=threading.Barrier(len(paths),timeout=10)
    def one(label):
        barrier.wait()
        return request(out,phase,label,paths[label],cookie=cookie)
    host(out,phase,"before_pair")
    with observe_database(out,phase) as observations:
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures={label:executor.submit(one,label) for label in paths}
            results={label:future.result() for label,future in futures.items()}
    checks={k:validate(k,v,fixture) for k,v in results.items()}
    host(out,phase,"after_pair")
    emit(out,event="pair_result",phase=phase,checks=checks,
         db_samples=len(observations),passed=all(checks.values()))
    return all(checks.values()) and bool(observations)


def integrated_guard():
    root=guarded_runner()
    if (os.environ.get("IOS_CI_INTEGRATED_DIAGNOSTIC")!="true"
            or os.environ.get("IOS_CI_NATIVE_DIAGNOSTIC")!="true"
            or json.loads(os.environ.get("IOS_CI_GROUPS_JSON","[]"))!=["native"]
            or os.environ.get("IOS_CI_MACOS_BACKEND_ONLY")=="true"):
        raise ValueError("integrated Native-only diagnostic required")
    return root


def prepare_simulator():
    """Admit the actual CoreSimulator before dependency restoration or backend start."""
    root=integrated_guard()
    marker=root/"pr763-ready-device"
    out=root/"pr763-article-api-simulator.jsonl"
    if marker.exists():
        raise ValueError("unexpected previous simulator admission")
    try:
        with tempfile.TemporaryDirectory(prefix="pr763-article-boot-",dir=root) as td:
            run_stage("keyboard_config",["defaults","write","com.apple.iphonesimulator",
                      "ConnectHardwareKeyboard","-bool","NO"],20,td,out)
            _,raw=run_stage("select_device",["xcrun","simctl","list","devices","available","-j"],30,td,out)
            device,state,_=select_device(json.loads(raw))
            if state=="Shutdown":
                run_stage("simulator_boot",["xcrun","simctl","boot",device],120,td,out)
            elif state!="Booted":
                raise ProbeError("unexpected simulator state")
            run_stage("simulator_bootstatus",["xcrun","simctl","bootstatus",device,"-b"],480,td,out)
            if not capture(device,Path(td)/"ready.png",out,"before_dependencies"):
                raise ProbeError("simulator_capture")
        # No device identifier is uploaded or printed. Only this owned
        # runner may consume the admission marker; no reselect/second boot.
        with os.fdopen(os.open(marker,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w") as f:
            f.write(device+"\n")
        emit(out,event="simulator_admission",passed=True)
        return 0
    except (ProbeError,OSError,ValueError,KeyError):
        emit(out,event="simulator_admission",passed=False)
        return 1


def watch_native():
    """Independent DB activity while the real native UI executes."""
    root=integrated_guard()
    guarded_root()
    if os.environ.get("IOS_CI_GROUP")!="native":
        raise ValueError("not native runtime")
    marker=Path(os.environ["IOS_CI_TMP"])/"diagnostic-db-watcher-ready"
    if marker.exists():
        raise ValueError("unexpected previous watcher")
    stop,failed=threading.Event(),threading.Event()
    signal.signal(signal.SIGTERM,lambda *_:stop.set())
    out=root/"pr763-native-db-activity.jsonl"
    install_python_egress_guard()
    with observe_database(out,"native_ui",failed) as observations:
        if not observations or failed.is_set():
            return 1
        marker.touch(exist_ok=False)
        emit(out,event="native_db_watch_ready")
        while not stop.wait(1):
            if failed.is_set():
                return 1
    emit(out,event="native_db_watch_end",samples=len(observations),passed=not failed.is_set())
    return int(failed.is_set())


def main():
    root=guarded_root()
    install_python_egress_guard()
    out=root/"pr763-article-api-client.jsonl"
    fixture=json.loads((Path(os.environ["IOS_CI_TMP"])/"fixture.json").read_text())["almost_out"]
    if fixture["article_id"]!=FIXTURE_ARTICLE or fixture["household_id"]!=FIXTURE_HOUSEHOLD:
        raise ValueError("fixture identity mismatch")
    integrated_guard()
    if Path(os.environ["IOS_CI_TMP"]).name!="group-startup":
        raise ValueError("measurement requires separate fresh diagnostic clone")
    if not (root/"pr763-ready-device").is_file():
        raise ValueError("simulator not admitted")
    phase="simulator_booted"
    status,_,cookie=request(out,phase,"login","/api/auth/login","POST",
                             {"email":fixture["email"],"password":fixture["password"]})
    if status!=200 or not cookie:
        emit(out,event="diagnostic_blocked",reason="real_login_failed")
        return 1
    status,session,_=request(out,phase,"session","/api/session",cookie=cookie)
    if (status!=200 or not isinstance(session,dict) or session.get("email")!=fixture["email"]
            or session.get("active_household_id")!=fixture["household_id"]
            or session.get("context_type")!="regular" or session.get("role")!="admin"):
        emit(out,event="diagnostic_blocked",reason="session_identity_failed")
        return 1
    # Prior authenticated baseline proved the same pair without simulator.
    # Measure once with the already booted real simulator on this runner.
    passed=pair(out,phase,fixture,cookie)
    emit(out,event="diagnostic_complete",result="simulator_pair_green" if passed else "simulator_pair_failed",
         functional_test=False)
    return 0 if passed else 1


if __name__=="__main__":
    if sys.argv[1:]==["--prepare-simulator"]:
        raise SystemExit(prepare_simulator())
    if sys.argv[1:]==["--watch-native"]:
        raise SystemExit(watch_native())
    if sys.argv[1:]:
        raise SystemExit(2)
    raise SystemExit(main())
