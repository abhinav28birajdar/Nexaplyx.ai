"""Long-lived server-side worker. Appwrite is the durable coordinator."""
import asyncio
import hashlib
import json
import logging
import os
import socket
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from appwrite.exception import AppwriteException
from lxml import html
from playwright.async_api import async_playwright

from backend import documents, posting_apis, public_portal, standard_form
from backend.analysis import analyze
from backend.live import broadcast
from backend.cloud import Conflict, Repository, uid
from backend.config import Config
from backend.schema import BUCKET

log = logging.getLogger("nexaplyx.worker")


class Question(Exception):
    def __init__(self, details):
        self.details = details


async def read_posting(url):
    target = posting_apis.identify(url)
    if target:
        return await posting_apis.posting(url,target)
    parts = urlsplit(url)
    if parts.hostname in {"boards.greenhouse.io","job-boards.greenhouse.io"}:
        import re
        match = re.fullmatch(r"/([\w-]+)/jobs/(\d+)/?",parts.path)
        if match:
            board, job = match.groups()
            api_url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job}"
            status, _, raw = await asyncio.to_thread(public_portal.exchange, api_url)
            if status == 200:
                data = json.loads(raw)
                if str(data.get("id")) == job and data.get("title") and data.get("content"):
                    from html import unescape
                    return data["title"]+"\n"+posting_apis.plain(unescape(data["content"]))[:29000]
    return await public_portal.posting(url)


async def execute(repo, claim):
    key, owner = claim["$id"], claim["owner"]
    detail = json.loads(claim["detail"])
    sent = False

    async def step(message,state="running", **options):
        await asyncio.to_thread(repo.progress,claim,message,state=state,detail=detail,**options)

    async def before_send(index, final, validated_fields):
        nonlocal sent
        detail["form_progress"] = {"page":index,"validated_fields":validated_fields,"final_page":final}
        await step("Authorized final submission" if final else f"Authorized form step {index}",send=True)
        sent = True

    async def ask(title, name, kind, choices, validate):
        prompt = hashlib.sha256(json.dumps([claim["url"],title,name,kind,choices]).encode()).hexdigest()
        answer = detail.get("answers",{}).get(prompt)
        if answer and await validate(answer):
            return answer
        raise Question({"id":prompt,"title":title,"kind":kind,"choices":choices})

    async def run():
        now = await asyncio.to_thread(repo.owned,"candidate_profiles",owner,owner)
        profile = json.loads(now["payload"])
        if now["version"] != claim["version"] or not profile["verified"] or not profile["allow_cloud"]:
            raise Conflict("The verified profile or cloud authorization changed.")
        await step("Reading the employer posting")
        posting = await read_posting(claim["url"])
        signature = public_portal.fingerprint(posting)
        if detail.get("fingerprint") and detail["fingerprint"]!=signature:
            raise ValueError("Employer posting changed since preparation. Review the employer page.")
        detail["fingerprint"] = signature
        result, summary = await analyze(posting, profile["facts"],profile["allow_model"])
        detail.update(summary)
        if claim["mode"]=="research":
            return await step("Posting research completed","researched")
        with tempfile.TemporaryDirectory(prefix="nexaplyx-") as directory:
            folder = Path(directory)
            if "files" not in detail:
                await step("Generating documents from the verified profile")
                paths = [documents.resume(folder,profile,result.relevant_fact_ids),
                         documents.cover_letter(folder,profile,result)]
                docx = documents.resume_docx(folder,profile,result.relevant_fact_ids)
                files = {}
                for path in [*paths,docx]:
                    files[path.name] = await asyncio.to_thread(repo.file,owner,key,"generated",path.name,path.read_bytes())
                detail["files"] = files
                await step("Application documents saved")
            if claim["mode"]=="resume":
                return await step("Documents ready","prepared")
            if claim["mode"]=="review" and not claim["approved"]:
                return await step("Review the documents before sending","review")
            if not profile["allow_upload"]:
                raise Conflict("Enable document uploads before sending.")
            for name in ("resume.pdf","cover-letter.pdf"):
                if not (folder/name).exists():
                    doc_id = detail["files"][name]
                    doc = await asyncio.to_thread(repo.owned,"documents",doc_id,owner)
                    if doc["job"]!=key:
                        raise Conflict("The document belongs to a different application.")
                    data = await asyncio.to_thread(repo.storage.get_file_download,BUCKET,doc_id)
                    (folder/name).write_bytes(data)
            receipt = await standard_form.submit(claim["url"],profile,folder/"resume.pdf",folder/"cover-letter.pdf",
                signature,before_send,ask=ask,observe=lambda page: broadcast(page,claim))
            detail["receipt"] = receipt
            await step("Employer confirmed receipt "+receipt,"applied")

    try:
        await asyncio.wait_for(run(),timeout=100)
    except Question as question:
        detail["question"] = question.details
        await step("The employer requests a candidate answer." if not sent else
                   "A previous step sent data. Review the employer draft before proceeding.",
                   "uncertain" if sent else "needs_answer")
    except (ValueError, public_portal.PortalError, Conflict, TimeoutError) as exc:
        message = str(exc)[:450] or "Worker time limit reached."
        await step(message,"uncertain" if sent else "blocked")
    except Exception:
        # May include provider credentials or candidate answers in the underlying exception.
        await step("Processing was interrupted. Check the job before retrying.","uncertain" if sent else "blocked")


async def serve():
    config = Config.load()
    if not config.ready():
        raise SystemExit("Set the Appwrite endpoint, project, database, server key and web origin.")
    repo = Repository(config)
    worker = hashlib.sha256((socket.gethostname()+uid()).encode()).hexdigest()[:32]
    backoff = 2
    while True:
        try:
            await asyncio.to_thread(repo.heartbeat,worker)
            claim = await asyncio.to_thread(repo.claim,worker)
            if claim:
                await execute(repo,claim)
            else:
                await asyncio.sleep(3)
            backoff = 2
        except (AppwriteException, Conflict, OSError):
            log.warning("Worker coordination unavailable. Retrying in %d seconds.",backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff*2,60)


if __name__ == "__main__":
    asyncio.run(serve())
