"""PR763 diagnostic-only observation of the original ASGI/SQL paths.

No SQL text, parameters, cookies, IDs, response bodies, stack locals or
production data are exported. No queries or transaction behavior are changed.
"""
from collections import Counter
from contextvars import ContextVar
import json
import os
from pathlib import Path
import platform
import re
import sys
import threading
import time

BRANCH = "refs/heads/codex/pr763-intel-postgres-diagnostic-b5dd432a"
FIXTURE_ARTICLE = "p0-almost-out-recalculation-article"
PHASES = {"backend_only", "simulator_booted", "native_ui"}
REQUEST = ContextVar("pr763_article_diag_request", default=None)
GROUPS = (
    ("maintenance", r"\bmaintenance_(?:control|operations)\b"),
    ("session", r"\bserver_sessions\b"),
    ("authorization", r"\b(?:household_memberships|app_users|platform_roles|role_assignments|permissions|household_registry)\b"),
    ("schema_reflection", r"\b(?:pg_catalog|pg_class|pg_attribute|pg_namespace|information_schema)\b"),
    ("inventory", r"\b(?:inventory|inventory_events|spaces|sublocations)\b"),
    ("article", r"\b(?:household_articles|household_article_settings)\b"),
    ("catalog", r"\b(?:global_products|product_synonyms|gpc_bricks)\b"),
)
STACK_GROUPS = (
    ("maintenance_admission", ("maintenance_asgi.py","maintenance_postgres_admission.py")),
    ("session_resolution", ("session_request_context.py","server_session_service.py","server_session_routes.py")),
    ("inventory_alias_projection", ("household_alias_policy.py",)),
    ("backend_main", ("/backend/app/main.py",)),
    ("sqlalchemy_pool", ("/sqlalchemy/pool/",)),
    ("sqlalchemy_engine", ("/sqlalchemy/engine/",)),
    ("postgres_driver", ("/psycopg/",)),
    ("anyio_worker", ("/anyio/",)),
)


def guarded_runner():
    if (os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("GITHUB_REPOSITORY") != "MichielUijting/Rezzerv"
            or os.environ.get("RUNNER_OS") != "macOS"
            or os.environ.get("IOS_CI_DIAGNOSTIC_POOL") != "arm64" or platform.machine() != "arm64"
            or os.environ.get("GITHUB_REF") != BRANCH
            or os.environ.get("IOS_CI_ARTICLE_API_DIAGNOSTIC") != "true"):
        raise ValueError("outside isolated article diagnosis")
    return Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)


def guarded_root():
    root = guarded_runner()
    tmp = Path(os.environ["IOS_CI_TMP"]).resolve(strict=True)
    if (tmp.parent.parent != root or not tmp.parent.name.startswith("inhuis-ios-runtime.")
            or tmp.name not in {"group-startup", "group-native"}):
        raise ValueError("unexpected disposable runtime")
    return root


def request_label(scope):
    if scope.get("type") != "http":
        return None
    path = scope.get("path")
    method = scope.get("method")
    return {
        ("GET", "/api/household-articles/"+FIXTURE_ARTICLE): "article",
        ("GET", "/api/dev/inventory-preview"): "inventory",
        ("GET", "/api/onboarding"): "onboarding",
        ("GET", "/api/session"): "session",
        ("POST", "/api/auth/login"): "login",
    }.get((method,path))


def phase_label(scope):
    for k,v in scope.get("headers", ()):
        if k == b"x-inhuis-diagnostic-phase":
            try:
                phase = v.decode("ascii")
            except UnicodeError:
                break
            if phase in PHASES:
                return phase
    return "native_ui"


def sql_group(statement):
    for group,pattern in GROUPS:
        if re.search(pattern,statement,re.I):
            return group
    return "other"


def stack_summary():
    counts = Counter()
    for frame in sys._current_frames().values():
        seen = set()
        while frame:
            filename = frame.f_code.co_filename.replace("\\","/")
            for group,patterns in STACK_GROUPS:
                if any(part in filename for part in patterns):
                    seen.add(group)
            frame = frame.f_back
        counts.update(seen)
    return dict(counts)


class Observer:
    def __init__(self, path, pool):
        self.path, self.pool = Path(path), pool
        self.lock = threading.RLock()
        self.sequence, self.query_sequence = 0, 0
        self.active = {}

    def emit(self, **record):
        with self.lock:
            row = {"time_ms":round(time.time()*1000), **record}
            with self.path.open("a",encoding="utf-8") as f:
                f.write(json.dumps(row,sort_keys=True)+"\n")

    def pool_state(self):
        try:
            return dict(size=self.pool.size(),checked_out=self.pool.checkedout(),
                        overflow=self.pool.overflow(),checked_in=self.pool.checkedin())
        except Exception:
            return {"unavailable":True}

    def begin(self,label,phase):
        with self.lock:
            self.sequence += 1
            rid=self.sequence
            self.active[rid]={"label":label,"phase":phase,"started":time.monotonic(),
                              "queries":{},"pending":{},"checkouts":0}
            self.emit(event="request_start",request=rid,label=label,phase=phase,pool=self.pool_state())
            return rid

    def before(self,conn,cursor,statement,parameters,context,executemany):
        rid=REQUEST.get()
        with self.lock:
            row=self.active.get(rid)
            if row is None:
                return
            self.query_sequence+=1
            qid=self.query_sequence
            group=sql_group(statement)
            context._pr763_query=(rid,qid,group,time.monotonic())
            row["pending"][qid]=(group,time.monotonic())

    def _finish_query(self,context,error=False):
        marker=getattr(context,"_pr763_query",None)
        if marker is None:
            return
        context._pr763_query=None
        rid,qid,group,started=marker
        elapsed=round((time.monotonic()-started)*1000,1)
        with self.lock:
            row=self.active.get(rid)
            if row is None:
                return
            row["pending"].pop(qid,None)
            info=row["queries"].setdefault(group,{"count":0,"total_ms":0,"max_ms":0,"errors":0})
            info["count"]+=1
            info["total_ms"]=round(info["total_ms"]+elapsed,1)
            info["max_ms"]=max(info["max_ms"],elapsed)
            info["errors"]+=int(error)

    def after(self,conn,cursor,statement,parameters,context,executemany):
        self._finish_query(context)

    def error(self,exception_context):
        self._finish_query(exception_context.execution_context,error=True)

    def checkout(self,dbapi_connection,connection_record,connection_proxy):
        with self.lock:
            row=self.active.get(REQUEST.get())
            if row is not None:
                row["checkouts"]+=1

    def describe(self,rid, row):
        now=time.monotonic()
        return dict(request=rid,label=row["label"],phase=row["phase"],
                    elapsed_ms=round((now-row["started"])*1000),checkouts=row["checkouts"],
                    queries=row["queries"],
                    pending=[{"group":g,"elapsed_ms":round((now-t)*1000)}
                             for g,t in row["pending"].values()])

    def snapshots(self):
        while True:
            time.sleep(2)
            with self.lock:
                rows=[self.describe(rid,row) for rid,row in self.active.items()
                      if time.monotonic()-row["started"]>=2]
                if rows:
                    self.emit(event="in_flight",requests=rows,pool=self.pool_state(),
                              stack_categories=stack_summary())

    def end(self,rid,status,complete):
        with self.lock:
            row=self.active.pop(rid,None)
            if row:
                self.emit(event="request_end",status=status,response_complete=complete,
                          pool=self.pool_state(),**self.describe(rid,row))


class DiagnosticMiddleware:
    def __init__(self,app,observer):
        self.app,self.observer=app,observer

    async def __call__(self,scope,receive,send):
        label=request_label(scope)
        if label is None:
            return await self.app(scope,receive,send)
        rid=self.observer.begin(label,phase_label(scope))
        token=REQUEST.set(rid)
        status,complete=None,False
        async def observed_send(message):
            nonlocal status,complete
            if message["type"]=="http.response.start":
                status=message["status"]
                self.observer.emit(event="response_headers",request=rid,status=status)
            await send(message)
            if message["type"]=="http.response.body" and not message.get("more_body",False):
                complete=True
        try:
            return await self.app(scope,receive,observed_send)
        finally:
            REQUEST.reset(token)
            self.observer.end(rid,status,complete)


def install(app,engine):
    from sqlalchemy import event
    root=guarded_root()
    observer=Observer(root/"pr763-article-api-server.jsonl",engine.pool)
    event.listen(engine,"before_cursor_execute",observer.before)
    event.listen(engine,"after_cursor_execute",observer.after)
    event.listen(engine,"handle_error",observer.error)
    event.listen(engine,"checkout",observer.checkout)
    app.add_middleware(DiagnosticMiddleware,observer=observer)
    threading.Thread(target=observer.snapshots,daemon=True,name="pr763-api-observer").start()
    observer.emit(event="observer_ready")
