import asyncio
import json
import threading
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import main, public_portal, worker
from backend.cloud import Conflict, Missing, Repository
from backend.documents import extract

JOB = "https://careers.example.org/jobs/42"
DESCRIPTION = ("Software Engineer. Job description. Build accessible interfaces and Python services. "
               "Responsibilities include testing and maintaining application services and technical documentation.")


@pytest.fixture
def employer(monkeypatch):
    records = []
    config = {"extra": "", "receipt": "Application received. Application reference: EMP-4242"}

    class Employer(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, content, code=200):
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(content.encode())

        def do_GET(self):
            if self.path == "/robots.txt":
                return self.reply("User-agent: *\nAllow: /\n")
            if self.path != "/jobs/42":
                return self.reply("", 404)
            self.reply(f"""<main><h1>Software Engineer</h1><p>{DESCRIPTION}</p><h2>Application</h2>
              <form action="{"/draft" if config.get("steps") else "/applications"}" method="post" enctype="multipart/form-data">
              <label>Full name<input name="name" required></label>
              <label>Email address<input type="email" name="email" required></label>
              <label>Resume PDF<input type="file" name="resume" required></label>{config["extra"]}
              <button type="submit">{"Next step" if config.get("steps") else "Submit application"}</button></form></main>""")

        def do_POST(self):
            if self.path == "/draft" and config.get("steps"):
                config.setdefault("drafts", []).append(self.rfile.read(int(self.headers["Content-Length"])))
                return self.reply("""<main><h1>Application step 2 of 2</h1><form method="post" action="/applications">
                    <input type="hidden" name="draft_id" value="draft-42">
                    <label>Current employer<input name="company" required></label>
                    <label>Notice period in days<input type="number" name="notice" min="0" required></label>
                    <button>Submit application</button></form></main>""")
            assert self.path == "/applications"
            records.append(self.rfile.read(int(self.headers["Content-Length"])))
            if config.get("disconnect"):
                self.close_connection = True
                return
            self.reply("<main>" + config["receipt"] + "</main>")

    with ThreadingHTTPServer(("127.0.0.1", 0), Employer) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def local_exchange(url, method="GET", body=None, content_type=None):
            assert url.startswith("https://careers.example.org/")
            target = url.split("#")[0].replace("https://careers.example.org", f"http://127.0.0.1:{server.server_port}", 1)
            with httpx.Client(trust_env=False) as client:
                result = client.request(method, target, content=body,
                                        headers={"Content-Type": content_type} if content_type else {})
                return result.status_code, result.headers, result.content
        monkeypatch.setattr(public_portal, "exchange", local_exchange)
        try:
            yield records, config
        finally:
            server.shutdown()
            thread.join(5)




class RunStore:
    """Only the Appwrite storage boundary is substituted for local worker tests."""
    def __init__(self, mode):
        self.profile = {"name":"Test Candidate","email":"qa@example.test","facts":["Build Python services."],
                        "verified":True,"allow_cloud":True,"allow_upload":True,"allow_submit":True,"allow_model":False}
        self.row = {"$id":"job-42","owner":"alice","url":JOB,"mode":mode,"version":"v1",
                    "approved":False,"sent":False,"detail":"{}","state":"running"}
        self.files = {}
        self.events = []
        self.storage = self

    def owned(self, table, key, owner):
        if owner != self.row["owner"]:
            raise Missing()
        if table == "candidate_profiles":
            return {"version":"v1","payload":json.dumps(self.profile)}
        assert table == "documents" and key in self.files
        return {"job":self.row["$id"]}

    def file(self, owner, job, kind, name, content):
        assert (owner,job,kind) == ("alice","job-42","generated")
        self.files[name] = content
        return name

    def get_file_download(self, bucket, key):
        return self.files[key]

    def progress(self, claim, message, state="running", detail=None, send=False):
        self.events.append(message)
        self.row.update(detail=json.dumps(detail),state=state,sent=self.row["sent"] or send)

    def execute(self):
        asyncio.run(worker.execute(self,self.row.copy()))
        return json.loads(self.row["detail"])


@pytest.mark.parametrize("mode,expected", [("research","researched"),("resume","prepared"),("review","review"),("autonomous","applied")])
def test_cloud_worker_modes(employer,mode,expected):
    records,_ = employer
    repo = RunStore(mode)
    detail = repo.execute()
    assert repo.row["state"] == expected,repo.events
    if mode == "research":
        assert not repo.files
    else:
        assert "Build Python services." in extract("resume.pdf", repo.files["resume.pdf"])
        assert "Test Candidate" in extract("resume.docx", repo.files["resume.docx"])
    if mode == "review":
        assert not records
        repo.row["approved"] = True
        detail = repo.execute()
        assert repo.row["state"] == "applied",repo.events
    if mode in {"autonomous","review"}:
        assert detail["receipt"]=="EMP-4242" and len(records)==1
        assert b"qa@example.test" in records[0] and b"%PDF-" in records[0]
    else:
        assert not records


def test_multistep_submission_reuses_verified_profile_answers(employer):
    records,settings=employer
    settings["steps"]=True
    repo=RunStore("autonomous")
    repo.profile["application_fields"]={"current_company":"Example Co","notice_days":"30"}
    detail=repo.execute()
    assert repo.row["state"]=="applied",repo.events
    assert detail["receipt"]=="EMP-4242"
    assert detail["form_progress"]=={"page":2,"validated_fields":5,"final_page":True}
    assert len(records)==len(settings["drafts"])==1
    assert b"%PDF-" in settings["drafts"][0]
    assert b"notice=30" in records[0] and b"draft_id=draft-42" in records[0]


def test_reference_contact_is_not_filled_from_candidate_profile(employer):
    records,settings=employer
    settings["extra"]='<fieldset><legend>Emergency contact</legend><label>Phone<input name="phone" required></label></fieldset>'
    repo=RunStore("autonomous")
    repo.profile["application_fields"]={"phone":"555-0100"}
    repo.execute()
    assert repo.row["state"]=="blocked" and not records


def test_unknown_receipt_after_transmission(employer):
    records,settings = employer
    settings["receipt"]="Thank you for your time"
    repo=RunStore("autonomous")
    repo.execute()
    assert repo.row["state"]=="uncertain" and repo.row["sent"] and len(records)==1,repo.events


def test_required_answer_resumes_same_job(employer):
    records,settings=employer
    settings["extra"]='<label>Notice period in days<input type="number" min="0" name="notice" required></label>'
    repo=RunStore("autonomous")
    detail=repo.execute()
    assert repo.row["state"]=="needs_answer" and not records,repo.events
    question=detail.pop("question")
    detail["answers"]={question["id"]:"14"}
    repo.row["detail"]=json.dumps(detail)
    repo.execute()
    assert len(records)==1 and b"14" in records[0] and repo.row["state"]=="applied"


def test_changed_permissions_stop_before_send(employer):
    records,_=employer
    repo=RunStore("autonomous")
    repo.profile["allow_cloud"]=False
    repo.execute()
    assert not records and repo.row["state"]=="blocked"


def test_owner_check_and_closed_job(monkeypatch):
    repo=Repository.__new__(Repository)
    monkeypatch.setattr(repo,"get",lambda *args:{"owner":"alice","state":"uncertain","sent":True,"detail":"{}"})
    monkeypatch.setattr(repo,"transaction",lambda:nullcontext("transaction"))
    with pytest.raises(Missing):
        repo.owned("job_queue","job-42","bob")
    with pytest.raises(Conflict):
        repo.action("alice","job-42","resume")


def test_anonymous_api_and_readiness(monkeypatch):
    monkeypatch.setattr(main,"config",SimpleNamespace(ready=lambda:False))
    api=TestClient(main.app)
    assert api.get("/v1/workspace").status_code==401
    assert api.get("/v1/documents/any").status_code==401
    assert api.get("/ready").status_code==503
