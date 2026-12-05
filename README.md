# NEXAPLYX AI

NEXAPLYX prepares job applications from a verified candidate profile. The cloud beta uses a Next.js web workspace, Appwrite Auth, TablesDB, Realtime and Storage, and a Python worker with Playwright.

## Use the workspace

[Open NEXAPLYX](https://nexaplyx-ai.vercel.app/workspace) · [Sign in](https://nexaplyx-ai.vercel.app/workspace/signin) · [Recover your account](https://nexaplyx-ai.vercel.app/workspace/recover)

Production deploys from `main` on Vercel. The Appwrite Function serves the workspace API. The browser worker is currently offline, so saved jobs stay in the queue. Email and password are the production sign-in method. Google login requires a configured Appwrite OAuth provider and a build with `NEXT_PUBLIC_GOOGLE_LOGIN_ENABLED=true`. [Appwrite Web SDK](https://github.com/appwrite/sdk-for-web)

While a workspace tab is open, status changes appear in the dashboard. Select **View application** to see the job and its execution history. The worker records the current form page and the number of distinct fields validated before sending it. A verified employer reference appears after successful submission. If a request may have reached the employer without a verifiable receipt, the tracker asks you to check the portal.

1. Sign in, verify your email, and save a candidate profile. Import a résumé or enter verified facts. Choose your cloud and submission permissions.
2. Paste a public employer URL. Research mode reads the role, résumé mode generates PDF and DOCX documents, review mode pauses for approval, and autonomous mode can submit a supported form with permission.
3. Follow the application in the tracker. Answer a required screening question, review documents or cancel an unsent run. An application is marked applied only when the employer returns a unique reference.

Public posting readers cover selected Greenhouse, Lever, Ashby, SmartRecruiters and native HTML postings. The submission engine supports validated, same-origin native HTML forms. Login-dependent portals, scripted forms and security challenges can require the applicant to finish on the employer site. The cloud beta has no verified live Workday submission.

## Development

### Chrome extension

Download or clone this repository. Open `chrome://extensions`, enable Developer mode, click **Load unpacked**, and select `chrome-extension`. Pin the NEXAPLYX Application Assistant. The extension works independently for contact-field filling with a name and email you enter in the popup.

To use saved profile details, visit the [candidate profile](https://nexaplyx-ai.vercel.app/workspace/profile), save a verified profile with employer sharing enabled, and click **Use saved workspace contact details** in the extension. On an employer page, check the displayed hostname and click **Fill matching fields on this page**. Review the page before continuing. Reopen the popup after navigation. Imported details are a snapshot held in Chrome session storage. Import again after editing your profile, or click **Forget contact details** to clear it.

**Open employer application form** follows a single visible Apply link on the same origin. For an upload, choose the document type and PDF, then click **Attach to the matching field**. An ambiguous destination or field requires a selection on the employer page. **Open this job in NEXAPLYX** carries the current URL into the new-application form. Choose a mode and start the run there. The Appwrite queue and cloud worker handle unattended execution and receipt tracking.

### Local services

Install Python 3.12 and Node 22. Run the following from the repository root.

```sh
npm ci --prefix web-app
python -m pip install -r backend/requirements.txt pytest
python -m playwright install chromium --only-shell
python -m backend.provision --plan
python -m pytest -q backend/tests
node --experimental-strip-types --test web-app/tests/application-updates.test.mjs
npm run build
```

Set the variables from `.env.example` in each service environment. Start `npm run dev`, `npm run api` and `npm run worker` in separate terminals for a local installation. Configure Vercel with either `APPWRITE_GATEWAY_FUNCTION_ID` for the Appwrite Function or `CLOUD_API_URL` for a hosted API. Job execution requires a running worker in both configurations.

[Appwrite and deployment setup](docs/APPWRITE_SETUP.md) · [Schema](docs/APPWRITE_SCHEMA.md) · [Portal compatibility](docs/PORTAL_COMPATIBILITY.md) · [Migration and rollback](docs/MIGRATION_GUIDE.md) · [v1.6.1 desktop release](https://github.com/abhinav28birajdar/Nexaplyx.ai/releases/tag/v1.6.1)

Built by Abhinav.
