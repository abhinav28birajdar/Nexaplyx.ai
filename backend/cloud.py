"""Tenant-scoped Appwrite data access. State transitions commit with their audit event."""
import hashlib
import json
import time
from contextlib import contextmanager
from uuid import uuid4

from appwrite.client import Client
from appwrite.exception import AppwriteException
from appwrite.input_file import InputFile
from appwrite.permission import Permission
from appwrite.query import Query
from appwrite.role import Role
from appwrite.services.account import Account
from appwrite.services.storage import Storage
from appwrite.services.tables_db import TablesDB

from backend.config import Config
from backend.schema import BUCKET


class Conflict(Exception):
    pass


class OwnerBusy(Conflict):
    pass


class Missing(Exception):
    pass


def uid():
    return uuid4().hex


def acl(owner):
    return [Permission.read(Role.user(owner))]


def client(config):
    return Client().set_endpoint(config.endpoint).set_project(config.project)


def identify(config, jwt):
    return Account(client(config).set_jwt(jwt)).get()


def packed(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def asrow(model):
    metadata = model.model_dump(by_alias=True)
    columns = metadata.pop("data")
    return {**columns, **metadata}


class Repository:
    def __init__(self, config: Config):
        self.config = config
        self.db = config.database
        privileged = client(config).set_key(config.key)
        self.tables = TablesDB(privileged)
        self.storage = Storage(privileged)
        self.read_versions = {}

    @contextmanager
    def transaction(self):
        tx = self.tables.create_transaction().id
        self.read_versions[tx] = {}
        try:
            yield tx
            self.tables.update_transaction(tx, commit=True)
        except Exception:
            try:
                self.tables.update_transaction(tx, rollback=True)
            except AppwriteException:
                pass
            raise
        finally:
            self.read_versions.pop(tx, None)

    def get(self, table, row, tx=None):
        try:
            value = asrow(self.tables.get_row(self.db, table, row, transaction_id=tx))
            if tx and "revision" in value:
                self.read_versions[tx].setdefault((table,row), value["revision"])
            return value
        except AppwriteException as exc:
            if exc.code == 404:
                raise Missing() from exc
            raise

    def owned(self, table, row, owner, tx=None):
        item = self.get(table, row, tx)
        if item.get("owner") != owner:
            raise Missing()
        return item

    def list(self, table, queries):
        return [asrow(row) for row in self.tables.list_rows(self.db, table, queries).rows]

    def mine(self, table, owner, job=None):
        q = [Query.equal("owner", [owner]), Query.order_desc("$createdAt"), Query.limit(100)]
        if job:
            q.append(Query.equal("job", [job]))
        return self.list(table, q)

    def insert(self, table, row, owner, data, tx=None):
        if table in {"job_queue","candidate_profiles","worker_leases"}:
            data = {**data,"revision":1}
        return asrow(self.tables.create_row(self.db, table, row, {"owner":owner, **data},
                                            permissions=acl(owner), transaction_id=tx))

    def patch(self, table, row, data, tx=None):
        if table in {"job_queue","candidate_profiles","worker_leases"}:
            revision = self.read_versions[tx][(table,row)]
            guard = hashlib.sha256(f"{table}/{row}/{revision}".encode()).hexdigest()[:36]
            self.tables.create_row(self.db,"transition_guards",guard,{"revision":revision},
                                   permissions=[],transaction_id=tx)
            data = {**data,"revision":revision+1}
        return asrow(self.tables.update_row(self.db, table, row, data, transaction_id=tx))

    def save_profile(self, owner, profile):
        version = uid()
        data = {"payload":packed(profile), "version":version}
        with self.transaction() as tx:
            self.insert("profile_versions", version, owner, {"payload":data["payload"]}, tx)
            try:
                self.owned("candidate_profiles",owner,owner,tx)
                self.patch("candidate_profiles",owner,data,tx)
            except Missing:
                self.insert("candidate_profiles",owner,owner,data,tx)
        return version

    def event(self, job, text, tx):
        self.insert("application_events", uid(), job["owner"], {"job":job["$id"],"message":text[:500]}, tx)

    def enqueue(self, owner, url, mode):
        key = hashlib.sha256((owner+"\n"+url).encode()).hexdigest()[:36]
        with self.transaction() as tx:
            profile = self.owned("candidate_profiles", owner, owner, tx)
            values = json.loads(profile["payload"])
            if not values["verified"] or not values["allow_cloud"] or (mode=="autonomous" and not values["allow_submit"]):
                raise Conflict("Verify your profile and enable the requested permissions first.")
            try:
                existing = self.owned("job_queue", key, owner, tx)
                completed = existing["state"]
                next_modes = {"researched":{"resume","review","autonomous"},
                              "prepared":{"review","autonomous"}}
                if not existing["sent"] and mode in next_modes.get(completed,set()):
                    changes = {"mode":mode,"state":"queued","version":profile["version"],"expires":0,
                               "approved":False,"attempt":0,"generation":existing["generation"]+1}
                    if existing["version"] != profile["version"]:
                        changes["detail"] = "{}"
                    existing = self.patch("job_queue",key,changes,tx)
                    self.event(existing,"Application queued for "+mode,tx)
                return existing
            except Missing:
                pass
            job = self.insert("job_queue", key, owner, dict(url=url,mode=mode,state="queued",version=profile["version"],
                worker="",generation=0,expires=0,attempt=0,approved=False,sent=False,detail="{}"), tx)
            self.event(job, "Application queued", tx)
        return job

    def action(self, owner, key, action, answer=None):
        with self.transaction() as tx:
            job = self.owned("job_queue", key, owner, tx)
            detail = json.loads(job["detail"])
            state = job["state"]
            if job["sent"] or state in ("applied","cancelled","uncertain"):
                raise Conflict("This run is closed to further actions.")
            if action == "cancel":
                updates = {"state":"cancelled"}
            elif action == "approve" and state == "review":
                updates = {"state":"queued","approved":True}
            elif action == "answer" and state == "needs_answer" and answer.prompt == detail["question"]["id"]:
                question = detail.pop("question")
                if question["choices"] and answer.answer not in question["choices"]:
                    raise Conflict("Choose an option from the employer's list.")
                detail.setdefault("answers", {})[answer.prompt] = answer.answer
                updates = {"state":"queued","detail":packed(detail)}
            elif action == "pause" and state in ("queued", "running"):
                updates = {"state":"paused"}
            elif action == "resume" and state in ("paused", "blocked"):
                updates = {"state":"queued"}
            else:
                raise Conflict("This action is unavailable for the current application state.")
            updated = self.patch("job_queue", key, {**updates,"generation":job["generation"]+1,"expires":0}, tx)
            if state == "running" and action in ("pause", "cancel"):
                lock = self.owned("worker_leases", owner, owner, tx)
                if lock["job"] == key:
                    self.patch("worker_leases", owner, {"expires":0}, tx)
            self.event(job, "Candidate requested "+action, tx)
        return updated

    def heartbeat(self, worker):
        self.tables.upsert_row(self.db,"worker_registry",worker,{"seen":int(time.time())},permissions=[])

    def eligible_jobs(self, now):
        filters = [Query.equal("state",["running","queued"]),Query.less_than_equal("expires",now),
                   Query.order_asc("$id"),Query.limit(64)]
        cursor = None
        while True:
            page = self.list("job_queue", filters + ([Query.cursor_after(cursor)] if cursor else []))
            yield from page
            if len(page) < 64:
                return
            cursor = page[-1]["$id"]

    def claim(self, worker):
        now = int(time.time())
        busy_owners = set()
        for item in self.eligible_jobs(now):
            if item["state"] == "queued" and item["owner"] in busy_owners:
                continue
            try:
                with self.transaction() as tx:
                    job = self.get("job_queue",item["$id"],tx)
                    if job["state"] not in ("queued","running") or job["expires"]>now:
                        continue
                    if job["sent"] or job["attempt"]>=12:
                        self.patch("job_queue",job["$id"],{"state":"uncertain" if job["sent"] else "blocked"},tx)
                        self.event(job,"Execution interrupted. Check the last recorded action.",tx)
                        continue
                    self.reserve_user(job, now, tx)
                    claimed = self.patch("job_queue",job["$id"],{"state":"running","worker":worker,
                        "generation":job["generation"]+1,"attempt":job["attempt"]+1,"expires":now+120},tx)
                    self.event(job,"Worker claimed the application",tx)
                return claimed
            except OwnerBusy:
                busy_owners.add(item["owner"])
            except Conflict:
                continue
            except AppwriteException as exc:
                if exc.code != 409:
                    raise
        return None

    def reserve_user(self, job, now, tx):
        owner = job["owner"]
        try:
            lock = self.get("worker_leases",owner,tx)
            if lock["expires"]>now and lock["job"]!=job["$id"]:
                raise OwnerBusy("Another application is running.")
            self.patch("worker_leases",owner,{"job":job["$id"],"expires":now+120},tx)
        except Missing:
            self.insert("worker_leases",owner,owner,{"job":job["$id"],"expires":now+120},tx)

    def progress(self, claim, message, *, state="running", detail=None, send=False):
        now = int(time.time())
        with self.transaction() as tx:
            job = self.owned("job_queue",claim["$id"],claim["owner"],tx)
            if (job["generation"]!=claim["generation"] or job["worker"]!=claim["worker"]
                    or job["state"]!="running" or job["expires"]<=now):
                raise Conflict("The worker lease changed.")
            lock = self.owned("worker_leases",job["owner"],job["owner"],tx)
            if lock["job"]!=job["$id"]:
                raise Conflict("Another job holds this lease.")
            fields = {"state":state,"expires":now+120 if state=="running" else 0}
            if send:
                profile = self.owned("candidate_profiles",job["owner"],job["owner"],tx)
                values = json.loads(profile["payload"])
                if (not values["allow_cloud"] or not values["verified"] or profile["version"]!=job["version"]
                        or not values["allow_upload"] or not (job["approved"] or
                        job["mode"]=="autonomous" and values["allow_submit"])):
                    raise Conflict("Application permissions or verified facts changed.")
                self.patch("candidate_profiles",job["owner"],{"version":profile["version"]},tx)
                fields["sent"] = True
            if detail is not None:
                fields["detail"] = packed(detail)
            self.patch("job_queue",job["$id"],fields,tx)
            self.patch("worker_leases",job["owner"],{"expires":fields["expires"]},tx)
            self.event(job,message,tx)

    def file(self, owner, job, kind, filename, content):
        key = uid()
        self.storage.create_file(BUCKET,key,InputFile.from_bytes(content,filename),permissions=acl(owner))
        try:
            self.insert("documents",key,owner,{"job":job,"kind":kind,"filename":filename})
        except Exception:
            # A timeout may follow a successful metadata write. Reconcile before cleanup.
            try:
                self.owned("documents",key,owner)
            except Missing:
                self.storage.delete_file(BUCKET,key)
                raise
        return key
