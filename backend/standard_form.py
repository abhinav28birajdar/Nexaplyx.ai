"""Complete an authorized native HTML application and verify its final receipt."""
import asyncio
import base64
import os
import re
from copy import deepcopy
from contextlib import AsyncExitStack
from urllib.parse import urljoin, urlsplit

from lxml import html
from playwright.async_api import async_playwright

from backend import posting_apis, public_portal
from backend.public_portal import PortalError

from backend.contact_fields import CONTACT_LABELS

FINAL = re.compile(r"^(submit|send) (my |your )?application$", re.I)
CONTINUE = re.compile(r"^(next(?: step)?|continue|save and continue|review application)$", re.I)
KNOWN_QUESTION = re.compile(r"(?:what is your )?(?:notice period(?: in (?:days|weeks))?|earliest (?:possible )?start date|"
                            r"years of (?:professional |relevant )?(?:work )?experience)\??", re.I)
QUESTION_START = re.compile(r"^(?:what|which|where|how|when|why|do you|did you|will you|would you|can you|"
                            r"are you|have you|describe|list|tell us|please describe|please select)\b", re.I)
PERSONAL_REVIEW = re.compile(r"\b(?:password|passcode|one.time|verification code|captcha|signature|sign here|"
                             r"consent|agree|terms|attest|certify|authorize|declaration|social security|ssn|"
                             r"passport|national id|bank|date of birth|ethnicity|race|religion|disability|"
                             r"gender|sexual orientation|veteran)\b", re.I)


async def field_label(field):
    return await field.evaluate(r"""el => {
      const text = node => {
        const copy = node.cloneNode(true)
        for (const control of copy.querySelectorAll('select,input,textarea,button')) control.remove()
        return copy.textContent
      }
      const ids = (el.getAttribute('aria-labelledby') || '').split(/\s+/)
      const linked = ids.map(id => document.getElementById(id)).filter(Boolean).map(text).join(' ')
      return (el.getAttribute('aria-label') || linked || Array.from(el.labels || [],text).join(' '))
        .replace(/\s+/g,' ').replace(/^\s*\*|\*\s*$/g,'').trim()
    }""")


async def fill_screening(field, form, kind, name, title, ask):
    choices = {}
    if kind == "radio":
        group = field.locator("xpath=ancestor::fieldset[1]")
        if await group.count() != 1 or await group.locator(":scope > legend").count() != 1:
            raise PortalError("The employer's choice group needs browser review.")
        title = (await group.locator(":scope > legend").inner_text()).strip().strip("*").strip()
        radios = await group.locator('input[type="radio"]').all()
        siblings = await form.locator('input[type="radio"]').evaluate_all("els => els.map(el => el.name)")
        if len(radios) > 60:
            raise PortalError("The employer's list of options needs browser review.")
        if siblings.count(name) != len(radios):
            raise PortalError("The choice group overlaps another question.")
        values = set()
        for radio in radios:
            if await radio.get_attribute("name") != name or not await radio.is_visible() or await radio.is_checked():
                raise PortalError("Review the employer's grouped or preselected answer.")
            if await radio.is_enabled():
                label = await field_label(radio)
                value = await radio.get_attribute("value")
                if not label or label in choices or not value or value in values:
                    raise PortalError("The employer's answer labels are ambiguous.")
                choices[label] = radio
                values.add(value)
    elif kind == "select-one":
        if await field.input_value():
            raise PortalError("Review the existing selection in the employer form.")
        options = field.locator("option")
        if await options.count() > 61:
            raise PortalError("The employer's list of options needs browser review.")
        for option in await options.all():
            value = await option.evaluate("el => el.value")
            if not value or not await option.is_enabled():
                continue
            label = (await option.evaluate("el => el.label")).strip()
            if not label or label in choices or value in choices.values():
                raise PortalError("The employer's choices are ambiguous.")
            choices[label] = value

    if not title or len(title) > 200 or PERSONAL_REVIEW.search(title) or not (
            KNOWN_QUESTION.fullmatch(title) or QUESTION_START.match(title) or title.endswith("?")):
        raise PortalError("Complete this question directly in the employer form.")
    if kind in ("radio", "select-one") and (not 1 <= len(choices) <= 60 or any(len(key) > 200 for key in choices)):
        raise PortalError("The employer's list of options needs browser review.")
    if not choices and await field.input_value():
        raise PortalError("Review the answer already present in the form.")

    async def valid(value):
        if choices:
            return value in choices
        return await field.evaluate("""(el,value) => {
          const copy = el.cloneNode(false)
          copy.value = value
          return copy.value === value && (copy.maxLength < 0 || value.length <= copy.maxLength) && copy.checkValidity()
        }""", value)

    question = title.casefold() if KNOWN_QUESTION.fullmatch(title) else title
    answer = await ask(question, name, kind, list(choices), valid)
    if kind == "radio":
        await choices[answer].check()
    elif kind == "select-one":
        await field.select_option(value=choices[answer])
    else:
        await field.fill(answer)


def same_site(base, relative):
    url = public_portal.public_url(urljoin(base, relative))
    if urlsplit(url).netloc != urlsplit(base).netloc:
        raise PortalError("The application changes employer domain. Review the destination in your browser.")
    return url


def application_page(url, expected_posting):
    target = posting_apis.identify(url)
    api_text = posting_apis.read(url, *target) if target else None
    url, headers, tree = public_portal.read_page(url)
    current = api_text if target else public_portal.posting_text(deepcopy(tree))
    if not expected_posting or public_portal.fingerprint(current) != expected_posting:
        raise PortalError("The posting changed after preparation. Review the current employer page.")
    buttons = tree.xpath("//form//button | //form//input[@type='submit']")
    step_labels = [" ".join((b.get("aria-label") or b.text_content().strip() or b.get("value") or "").split()) for b in buttons]
    if not (any(FINAL.fullmatch(label) or CONTINUE.fullmatch(label) for label in step_labels) or
            tree.xpath("//form[.//input[@type='email'] or .//input[@autocomplete='email']]")):
        links = {same_site(url, link.get("href")) for link in tree.xpath("//a[@href]")
                 if " ".join(link.text_content().lower().split()) in ("apply", "apply now", "apply for this job")}
        if len(links) != 1:
            raise PortalError("A single application form could not be found. Open the employer page.")
        url, headers, tree = public_portal.read_page(links.pop())
    validate_page(headers, tree)
    return url, tree


def validate_page(headers, tree):
    if (headers.get("Set-Cookie") or tree.xpath(
            "//script[not(@type='application/ld+json' or @type='application/json')]|//iframe|//base|"
            "//meta[translate(@http-equiv,'REFSH','refsh')='refresh']|//input[@type='password']|"
            "//*[@*[starts-with(translate(name(),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'on')]]")
            or re.search(r"\b(captcha|recaptcha|attest|certify|certification of accuracy|by submitting|"
                         r"security check|verification code)\b", tree.text_content(), re.I)):
        raise PortalError("This application requires interactive validation, a declaration, or a session. Open it in your browser.")


async def form_payload(page, profile, resume, cover_letter, previous, ask):
    button = page.get_by_role("button", name=FINAL)
    final = await button.count() > 0
    if not final:
        button = page.get_by_role("button", name=CONTINUE)
        if not re.search(r"\b(application|apply for|apply to|step \d+ of \d+)\b", await page.locator("body").inner_text(), re.I):
            raise PortalError("The next step could not be identified as part of this application.")
    if await button.count() != 1 or not await button.is_visible() or not await button.is_enabled():
        raise PortalError("A unique application step or submission button is required.")
    form = button.locator("xpath=ancestor::form[1]")
    if await form.count() != 1:
        raise PortalError("The submit control must belong to a standard application form.")
    spec = await button.evaluate("""button => {
      const form = button.form
      return { action: button.getAttribute('formaction') ?? form.getAttribute('action') ?? '',
        method: button.getAttribute('formmethod') ?? form.method,
        encoding: button.getAttribute('formenctype') ?? form.enctype,
        outside: form !== button.closest('form') || [...form.elements].some(el => !form.contains(el)),
        validationDisabled: form.noValidate || button.formNoValidate }
    }""")
    if (spec["method"].lower() != "post" or spec["outside"] or spec["validationDisabled"]
            or spec["encoding"] not in ("multipart/form-data", "application/x-www-form-urlencoded")):
        raise PortalError("The application needs browser review before it can be sent.")
    fields = form.locator("input, select, textarea")
    filled = set()
    radio_groups = set()
    for field in await fields.all():
        if not await field.is_enabled():
            continue
        kind = await field.evaluate("el => el.type")
        if kind in ("button", "submit", "reset"):
            continue
        name = await field.get_attribute("name") or ""
        if kind == "hidden" and re.fullmatch(r"(csrf[\w-]*|_csrf|_token|authenticity_token|job[_-]?id|"
                                             r"__RequestVerificationToken|draft[_-]?id|application[_-]?id|step)", name, re.I):
            continue
        if not name or not await field.is_visible():
            raise PortalError("The form contains an unrecognized or hidden field.")
        title = await field_label(field)
        label = re.sub(r"[\s_*-]+", " ", title or name).strip().lower()
        profile_fields = profile.get("application_fields") or {}
        contact_control = kind in ("text", "email", "tel", "url", "select-one", "textarea")
        explicit_notice = label == "notice period in days" and profile_fields.get("notice_days")
        screening = label == "notice period in days" and not explicit_notice
        if label in CONTACT_LABELS and not screening and (contact_control or kind == "number" and explicit_notice):
            legends = await field.locator("xpath=ancestor::fieldset/legend").all_text_contents()
            if re.search(r"reference|referee|emergency contact|supervisor|recruiter", " ".join([name,*legends]), re.I):
                raise PortalError("Review whose contact information the employer requests.")
            key = CONTACT_LABELS[label]
            value = profile.get(key) or profile_fields.get(key)
            if not value:
                if (await field.input_value() or await field.get_attribute("required") is not None
                        or await field.get_attribute("aria-required") == "true"):
                    raise PortalError(f"Save a verified value for {label} before completing this form.")
                continue
            current = await field.input_value()
            if key in filled or (current and kind != "select-one" and current != value):
                raise PortalError("Review the repeated or prefilled contact fields.")
            if kind == "select-one":
                choices = [option for option in await field.locator("option").all()
                           if (await option.inner_text()).strip().casefold() == value.casefold() and await option.is_enabled()]
                if len(choices) != 1 or (current and current != await choices[0].get_attribute("value")):
                    raise PortalError("Review the choices for " + label + " in the employer's form.")
                await field.select_option(label=await choices[0].inner_text())
            else:
                await field.fill(value)
        elif kind == "file" and re.fullmatch(r"(upload )?(your )?(resume|résumé|cv|cover letter)( pdf)?", label):
            key = "letter" if "cover letter" in label else "resume"
            path = cover_letter if key == "letter" else resume
            accepted = {item.strip().lower() for item in (await field.get_attribute("accept") or "").split(",")}
            if (key in filled or not path or spec["encoding"] != "multipart/form-data"
                    or not accepted.intersection({"", ".pdf", "application/pdf", "application/*", "*/*"})):
                raise PortalError("The employer's document request needs review.")
            await field.set_input_files(path)
        elif ask and kind in ("number", "text", "textarea", "date", "radio", "select-one"):
            if kind == "radio" and name in radio_groups:
                continue
            if kind == "radio":
                radio_groups.add(name)
            key = "answer:" + name
            if key in filled:
                raise PortalError("The employer repeated a screening question. Review it in your browser.")
            await fill_screening(field, form, kind, name, title, ask)
        else:
            raise PortalError("The employer requests additional information. Complete this form in your browser.")
        filled.add(key)
    completed = previous | filled
    has_name = "name" in completed or {"first_name", "last_name"}.issubset(completed)
    if (final and (not has_name or "email" not in completed)) or not await form.evaluate("el => el.checkValidity()"):
        raise PortalError("The application could not be validated with the verified profile.")
    if not final and not (filled or previous):
        raise PortalError("The first application step needs at least one verified field.")
    # Use the browser's native form encoding, including the clicked control and PDF bytes.
    payload = await button.evaluate("""async button => {
      const data = new FormData(button.form, button)
      const multipart = (button.getAttribute('formenctype') || button.form.enctype) === 'multipart/form-data'
      const response = new Response(multipart ? data : new URLSearchParams(data))
      const bytes = new Uint8Array(await response.arrayBuffer())
      if (bytes.length > 4000000) return null
      let binary = ''
      for (let i = 0; i < bytes.length; i += 8192)
        binary += String.fromCharCode(...bytes.subarray(i, i + 8192))
      return {type: response.headers.get('Content-Type'), data: btoa(binary)}
    }""")
    if not payload:
        raise PortalError("The application documents exceed the supported upload size.")
    return spec["action"], payload["type"], base64.b64decode(payload["data"]), completed, final


def receipt(status, headers, body):
    if not (200 <= status < 300 and "text/html" in headers.get("Content-Type", "").lower() and body.strip()):
        raise PortalError("Check the employer portal for a receipt before taking further action.")
    tree = html.fromstring(body)
    for node in tree.xpath("//script|//style|//template|//form|//*[@hidden]"):
        node.drop_tree()
    text = " ".join(tree.text_content().split())
    refs = set(re.findall(r"\b(?:application|confirmation)\s+(?:reference|number|id)\s*[:#]\s*"
                          r"([A-Z0-9][A-Z0-9-]{3,63})\b", text, re.I))
    ambiguous = re.search(r"\b(no|not|failed|failure|error|already|unable|unsuccessful|couldn.t|duplicate)\b", text, re.I)
    affirmative = re.search(r"\b(?:application (?:has been |was )?(?:received|submitted)|thank you for applying)\b", text, re.I)
    if ambiguous or not affirmative or len(refs) != 1:
        raise PortalError("The employer response did not confirm a unique application reference.")
    return refs.pop()


async def submit(url, profile, resume, cover_letter, expected_posting, before_send, progress=None, ask=None, observe=None):
    page_url, tree = await asyncio.to_thread(application_page, url, expected_posting)
    async with async_playwright() as playwright:
        channel = "chrome" if os.getenv("NEXAPLYX_BROWSER_CHANNEL") == "chrome" else None
        browser = await playwright.chromium.launch(channel=channel, chromium_sandbox=True)
        try:
            async with AsyncExitStack() as stack:
                page = await browser.new_page(java_script_enabled=False, service_workers="block")
                await page.route("**/*", lambda route: route.abort())
                completed, seen = set(), set()
                for step in range(1, 11):
                    await page.set_content(html.tostring(tree, encoding="unicode"))
                    if step == 1 and observe:
                        await stack.enter_async_context(observe(page))
                    action, content_type, body, completed, final = await form_payload(page, profile, resume, cover_letter, completed, ask)
                    destination = same_site(page_url, action or page_url)
                    # A repeated step can be a validation error. Never send its data twice.
                    controls = await page.locator("form").evaluate_all("""forms => forms.flatMap(form =>
                      [...form.elements].map(el => [el.name, el.type, el.type === 'hidden' && el.name === 'step' ? el.value : '']))""")
                    signature = (destination, repr(controls), final)
                    if signature in seen or (step == 10 and not final):
                        raise PortalError("The form repeated a step or exceeded ten pages. Check the employer portal.")
                    seen.add(signature)
                    await asyncio.to_thread(public_portal.check_access, destination)
                    await before_send(step, final)
                    if progress:
                        await progress(step, final)
                    status, headers, response = await asyncio.to_thread(public_portal.exchange, destination, "POST", body, content_type)
                    if final:
                        return receipt(status, headers, response)
                    if status != 200:
                        raise PortalError("The employer did not confirm the next step. Check the portal before continuing.")
                    tree = public_portal.parse_page(destination, headers, response)
                    validate_page(headers, tree)
                    page_url = destination
        finally:
            await browser.close()
