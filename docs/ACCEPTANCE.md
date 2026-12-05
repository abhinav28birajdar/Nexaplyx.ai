# Cloud beta acceptance report

Tested 4 December 2026. The Next.js production build passed locally and on Vercel. Thirteen backend tests passed on Windows and on the GitHub-hosted Ubuntu runner using a sandboxed browser. The employer fixture is a separate HTTP server that receives the browser-encoded multipart request. The test substitutes the Appwrite repository boundary and Google token exchange. [Linux test run](https://github.com/abhinav28birajdar/Nexaplyx.ai/actions/runs/47324808755)

| Check | Observed result |
| --- | --- |
| Research and résumé modes | Research read the fixture role. Résumé mode generated readable PDF and DOCX containing the verified facts. Neither sent an application. |
| Review and autonomous modes | Review paused before sending. After approval, the employer received one application including PDF bytes, name and email. Autonomous mode received one matching employer reference. |
| Missing information and revoked permissions | A required notice period paused the run. Supplying a valid answer resumed the same job. Revoking cloud processing prevented sending. |
| Uncertain submission | A successful HTTP response with ambiguous text produced an uncertain outcome. The workflow rejected a retry of a closed uncertain run. |
| Authorization and live browser | Anonymous API access was rejected. Missing owner records could not be opened. A viewer from a different origin or account received no frames. The authorized viewer received its own job-generation frame. |
| Migration | An authenticated encrypted fixture passed checksum and owner binding. A changed revision and wrong digest failed. Reimport reconciled the same private archive without queueing a job. |
| Gmail | The tested callback used read-only scope, PKCE, an owner-bound state and encrypted storage. A replay failed. Real Google consent and delivery remain unverified. |
| Public Greenhouse | The cloud worker read the Enterprise Account Manager posting and returned 7,859 characters. This was a read-only check. [Employer posting](https://job-boards.greenhouse.io/greenhouse/jobs/8354007) |
| NTT Workday R-147641 | The supplied application URL did not yield a single identifiable public description to the cloud worker. No candidate data was sent. |
| Web deployment | Vercel serves the Appwrite workspace from `main` at [the production domain](https://nexaplyx-ai.vercel.app/workspace). |
| Production authentication, 5 December 2026 | A temporary account registered and signed in, read its account and obtained a JWT. The production gateway returned 403 before email verification. Signing out returned 204 and the subsequent account read returned 401. The test account was deactivated. Signup, recovery, reset and verification pages returned 200. Email delivery and completion of emailed links still need an inbox test. |

## Remaining acceptance work

The Chrome extension and the worker are separate execution paths. Controlled Chromium tests cover labelled contact inputs, an accessible question heading, existing answers, emergency contacts and an authentication handoff. A question layout resembling a hosted form does not establish live Google Forms compatibility. A repository state-transition test covers pausing a running job before transmission, releasing its lease, resuming without granting approval and refusing a pause after transmission. The matching gateway advertises pause support to the web client.

ApplyPilot's staged workflow and separate fill-only mode informed the distinction between preparation and sending. Its repository lists an AGPL-3.0 license and dependencies on external browser and model tools. This implementation uses the existing Playwright runtime and Chrome's Manifest V3 APIs directly. [ApplyPilot](https://github.com/Pickle-Pixel/ApplyPilot)

The controlled two-page employer received the generated PDF on page one, then the draft identifier and the verified notice period on page two. Only a unique employer receipt closed the run as applied. Additional regression checks exercise dashboard notice deduplication and a queue containing 128 jobs for a busy owner ahead of an eligible job. These are controlled correctness checks. Production throughput and latency under concurrent Appwrite workers still require a hosted load test.

The free Singapore Appwrite project now contains the 11 schema tables and private candidate file bucket. The console returned matching column types, sizes, indexes, enabled row security, and empty table-wide permissions for all 11. The bucket reported file security, encryption and antivirus enabled. The registered preview origin received the expected unauthenticated 401 from the regional account API with the correct CORS header.

The production gateway runs as an Appwrite Function. Verified-account profile persistence was exercised on the earlier preview. File isolation between two live accounts, transactions across worker restarts and realtime events still need end-to-end checks. The worker is staged pending a Linux host. Live Gemini and Gmail each require their own provider configuration.

Career portal account creation and reuse, ordinary email activation, interactive JavaScript forms, verified Workday submission, automatic cross-portal discovery, and unattended inbox monitoring remain open. Browser-close and worker-crash recovery have a durable design but still need a deployed restart test. No real employer received an application during this audit.
