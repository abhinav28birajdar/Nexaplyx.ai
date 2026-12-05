"""Authenticated FastAPI gateway. Only the worker executes employer actions."""
import json
import logging
import re
import time
from contextvars import ContextVar
from pathlib import Path
from urllib.parse import urldefrag

from appwrite.exception import AppwriteException
from appwrite.query import Query
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response

from backend import documents, posting_apis, public_portal
from backend.cloud import Conflict, Missing, Repository, identify
from backend.config import Config
from backend.live import router as live_router
from backend.mail import routes as mail_routes
from backend.models import Action, Answer, Profile, Start
from backend.schema import BUCKET

app = FastAPI(title="NEXAPLYX cloud", version="2.0")
app.include_router(live_router)
config = Config.load()
invocation_config = ContextVar("invocation_config", default=None)


def repository():
    current = invocation_config.get() or config
    if not current.ready():
        raise HTTPException(503, "Appwrite configuration is incomplete.")
    return Repository(current)


def owner(authorization: str = Header(default="")):
    if not authorization.startswith("Bearer ") or not 10<=len(authorization)<=16000:
        raise HTTPException(401,"Sign in to your account.")
    current = invocation_config.get() or config
    if not current.ready():
        raise HTTPException(503,"Appwrite configuration is incomplete.")
    try:
        user = identify(current, authorization[7:])
    except AppwriteException as exc:
        if exc.code in (400,401,403):
            raise HTTPException(401,"Your session expired. Sign in again.") from None
        raise
    if not user.status or not user.emailverification:
        raise HTTPException(403,"Verify your account email to use cloud execution.")
    return user.id


app.include_router(mail_routes(owner,repository))


@app.exception_handler(AppwriteException)
def upstream_error(_, exc):
    logging.getLogger("nexaplyx.api").warning("Appwrite request failed (%s, %s)",exc.code,exc.type)
    if exc.code == 409:
        return JSONResponse({"detail":"Another update won this request. Refresh to see its result."},409)
    return JSONResponse({"detail":"The Appwrite service could not complete this request."},503)


@app.exception_handler(Missing)
def missing(_, exc):
    return JSONResponse({"detail":"Record unavailable."},404)


@app.exception_handler(Conflict)
def conflict(_, exc):
    return JSONResponse({"detail":str(exc)},409)


@app.get("/health")
def health():
    return {"service":"nexaplyx-api","configured":(invocation_config.get() or config).ready()}


@app.get("/ready")
def ready(repo=Depends(repository)):
    repo.list("worker_registry", [Query.limit(1)])
    return {"ready": True}


@app.get("/v1/workspace")
def workspace(user=Depends(owner), repo=Depends(repository)):
    try:
        profile = json.loads(repo.owned("candidate_profiles",user,user)["payload"])
    except Missing:
        profile = None
    jobs = [public_job(j) for j in repo.mine("job_queue",user)]
    recent = repo.list("worker_registry",[Query.greater_than("seen",int(time.time())-150),Query.limit(1)])
    return {"profile":profile,"jobs":jobs,"can_pause":True,"extended_profile":True,"worker_online":bool(recent),
            "documents":[{"id":d["$id"],"name":d["filename"],"kind":d["kind"],"job":d["job"]}
                         for d in repo.mine("documents",user)]}


def public_job(row):
    return {"id":row["$id"],"url":row["url"],"mode":row["mode"],"state":row["state"],
            "updated":row["$updatedAt"],"sent":row["sent"],"detail":json.loads(row["detail"])}


@app.put("/v1/profile")
def save(profile: Profile, user=Depends(owner),repo=Depends(repository)):
    return {"version":repo.save_profile(user,profile.model_dump())}


@app.post("/v1/jobs",status_code=202)
def enqueue(body: Start,user=Depends(owner),repo=Depends(repository)):
    try:
        url = public_portal.public_url(urldefrag(body.url).url)
    except public_portal.PortalError as exc:
        raise HTTPException(422,str(exc)) from None
    target = posting_apis.identify(url)
    if target:
        url = target[3]
    return public_job(repo.enqueue(user,url,body.mode))


@app.get("/v1/jobs/{job_id}")
def job(job_id:str,user=Depends(owner),repo=Depends(repository)):
    item = public_job(repo.owned("job_queue",job_id,user))
    item["events"] = [{"message":e["message"],"at":e["$createdAt"]} for e in repo.mine("application_events",user,job_id)]
    return item


@app.post("/v1/jobs/{job_id}/action")
def control(job_id:str,body:Action,user=Depends(owner),repo=Depends(repository)):
    return public_job(repo.action(user,job_id,body.action))


@app.post("/v1/jobs/{job_id}/answer")
def answer(job_id:str,body:Answer,user=Depends(owner),repo=Depends(repository)):
    return public_job(repo.action(user,job_id,"answer",body))


@app.post("/v1/documents/import")
def import_resume(file:UploadFile=File(),user=Depends(owner),repo=Depends(repository)):
    ext = Path(file.filename or "").suffix.lower()
    raw = file.file.read(5_000_001)
    if len(raw)>5_000_000 or not raw or ext not in {".pdf",".docx",".txt"}:
        raise HTTPException(422,"Choose a PDF, DOCX or TXT file under 5 MB.")
    if ext==".pdf" and not raw.startswith(b"%PDF-") or ext==".docx" and not raw.startswith(b"PK"):
        raise HTTPException(422,"The file contents do not match its type.")
    try:
        lines = [line.strip()[:500] for line in documents.extract("resume"+ext,raw).splitlines() if line.strip()][:100]
    except Exception:
        raise HTTPException(422,"Could not read this document. Use a text PDF, DOCX or UTF-8 text.") from None
    if not lines:
        raise HTTPException(422,"No readable text was found.")
    doc = repo.file(user,"profile","original","original-resume"+ext,raw)
    return {"id":doc,"draft_facts":lines}


@app.get("/v1/documents/{doc_id}")
def download(doc_id:str,user=Depends(owner),repo=Depends(repository)):
    doc = repo.owned("documents",doc_id,user)
    raw = repo.storage.get_file_download(BUCKET,doc_id)
    name = re.sub(r"[^a-zA-Z0-9_.-]","_",doc["filename"])
    return Response(raw,media_type="application/octet-stream",headers={"Content-Disposition":f'attachment; filename="{name}"',
        "Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})
