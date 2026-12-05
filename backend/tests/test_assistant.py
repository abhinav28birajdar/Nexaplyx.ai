from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import os

import pytest
from playwright.sync_api import sync_playwright

from backend.cloud import Conflict, OwnerBusy, Repository


def test_pause_invalidates_claim_and_preserves_consent():
    job = {"detail":"{}", "state":"running", "sent":False, "generation":3, "approved":False}
    lease = {"job":"job", "expires":100}
    def patch(table, key, values, tx):
        row = job if table == "job_queue" else lease
        row.update(values)
        return row
    repo = SimpleNamespace(transaction=lambda:nullcontext("tx"), patch=patch,
        owned=lambda table,*args:job if table=="job_queue" else lease, event=lambda *args:None)
    Repository.action(repo,"owner","job","pause")
    assert job["state"]=="paused" and job["generation"]==4 and lease["expires"]==0
    Repository.action(repo,"owner","job","resume")
    assert job["state"]=="queued" and not job["approved"]
    job["sent"]=True
    with pytest.raises(Conflict):
        Repository.action(repo,"owner","job","pause")


def test_worker_can_claim_after_a_page_of_busy_candidates():
    jobs=[{"$id":str(i).zfill(4),"state":"queued","owner":"busy","expires":0,
           "attempt":0,"sent":False,"generation":1} for i in range(129)]
    jobs[-1]["owner"]="available"
    starts=[]
    reservations=[]
    def list_page(table, queries):
        start=len(starts)*64
        starts.append(start)
        assert start==0 or jobs[start-1]["$id"] in queries[-1]
        return jobs[start:start+64]
    def reserve(row,*args):
        reservations.append(row["owner"])
        if row["owner"]=="busy":
            raise OwnerBusy()
    repo=SimpleNamespace(list=list_page,transaction=lambda:nullcontext("tx"),
        get=lambda table,key,tx:jobs[int(key)],reserve_user=reserve,
        patch=lambda table,key,values,tx:{**jobs[int(key)],**values},event=lambda *args:None)
    repo.eligible_jobs=lambda now:Repository.eligible_jobs(repo,now)
    assert Repository.claim(repo,"worker")["owner"]=="available"
    assert starts==[0,64,128] and reservations==["busy","available"]


def test_extension_fills_dynamic_fields_without_overwriting_or_submitting():
    script = Path(__file__).resolve().parents[2] / "chrome-extension" / "fill.js"
    with sync_playwright() as service:
        browser = service.chromium.launch(channel=os.getenv("NEXAPLYX_BROWSER_CHANNEL") or None)
        page = browser.new_page()
        page.set_content("""<form><label>Full name<input id="name"></label>
          <div role="listitem"><h3>Email address *</h3><input id="email" type="email"></div>
          <fieldset><legend>Emergency contact</legend><label>Full name<input id="ref"></label></fieldset>
          <label>Phone<input value="existing"></label><button>Submit application</button></form>""")
        page.add_script_tag(path=str(script))
        fill = "() => fillContactFields({name:'Test Person',email:'qa@example.test',phone:'123'},location.href)"
        assert page.evaluate(fill).startswith("2 field(s)")
        assert page.locator("#name").input_value()=="Test Person"
        assert page.locator("#email").input_value()=="qa@example.test"
        assert page.locator("#ref").input_value()==""
        assert page.evaluate(fill).startswith("0 field(s)")
        page.evaluate("""document.body.insertAdjacentHTML('beforeend',
            '<label>Upload résumé<input id=pdf type=file accept=".pdf"></label>')""")
        attach = "()=>attachApplicationPdf(location.href,'resume','test.pdf',btoa('%PDF-1.4 test'))"
        assert page.evaluate(attach).startswith("PDF attached")
        assert page.locator("#pdf").evaluate("el => el.files[0].name")=="test.pdf"
        assert "directly" in page.evaluate(attach)
        page.route("https://careers.example.test/**",lambda route:route.fulfill(body='<a href="/apply">Apply now</a>',content_type="text/html"))
        page.goto("https://careers.example.test/job")
        page.add_script_tag(path=str(script))
        assert page.evaluate("findApplicationLink(location.href)")=="https://careers.example.test/apply"
        page.locator("a").evaluate("el=>el.href='https://different.example.test/apply'")
        assert page.evaluate("findApplicationLink(location.href)") is None
        page.evaluate("document.body.insertAdjacentHTML('beforeend','<input type=password>')")
        assert "authentication" in page.evaluate(fill)
        browser.close()
