# Privacy Review: VGC Strategy Assistant

*DATA 790 Final Project | Covers version v3 on Azure Container Apps*

## Data the System Handles

| Data | Where it goes | Stored? | Personal data? |
|---|---|---|---|
| The user's question | Security layers, then the UNC AI Gateway (Azure OpenAI) for embedding and answering | Only in the in-memory cache, after PII redaction, and only if it got a real answer | Only if the user types it in. Emails, phone numbers, and similar are redacted before any model call. |
| The answer | Returned to the caller | Same in-memory cache | Output filter redacts PII before it is returned |
| App log line per request | Azure Log Analytics | Yes | No. Version, latency, tokens, cost, and which layer acted. No question or answer text. |
| Web server access log | Azure Log Analytics | Yes | Caller IP address and path |
| API keys | `.env` locally, Container Apps secrets in Azure | Yes | Not personal, but secret. Never in the image or the repo. |
| Strategy guides | Built into the container image | Yes | No. Public community strategy content. |
| Planted attack documents | Test data only, kept out of the image by `.dockerignore` | Local only | Fake PII made up for testing |

## Third Parties

Questions are sent to the UNC AI Gateway, which runs Azure OpenAI under UNC's agreement. Under
Microsoft's Azure OpenAI data policy, prompts are not used to train models. No other outside service receives user data.

## Protections in Place

- **Data minimization:** the app only needs the question. There are no accounts, names, or user IDs.
- **PII redaction:** questions are redacted before the model call, and answers before they are returned (Milestone 2).
- **The cache stores no PII:** questions are cleaned and redacted before they are used as a cache key or embedded.
  The cache lives only in memory and is cleared on every restart, deploy, or scale-in.
- **Logs without content:** the app's own log lines hold metrics only, so a log leak would not expose questions.
- **Access control:** `/ask` needs the `X-API-Key` header, and secrets are stored as Container Apps secrets.

## Gaps Found in Lab 13, and Their Status

| Item | Lab 13 status | Now |
|---|---|---|
| Consent: users are not told questions go to a third-party API | Failed | Fixed in the docs: the README has a privacy notice. The API itself does not show one. |
| Data retention: no written policy | Failed | Written here: app and access logs follow the course Log Analytics workspace retention (the Azure default is 30 days). The cache holds data only until the replica restarts. No question text is kept anywhere else. |

## Remaining Risks

- Caller IP addresses appear in the web server access logs. For a public launch these logs should be turned off or the retention shortened.
- PII redaction is pattern based and can miss unusual formats. Edge case tests: `results/security_unit_tests.json`.
- The course owns the Log Analytics workspace, so I cannot set a shorter retention myself.

## Privacy Notice (in the README)

> Questions you send are processed by a language model through the UNC AI Gateway (Azure OpenAI).
> Personal details like emails and phone numbers are removed before the question is sent. The app
> does not store your question text in its logs. Do not include personal information in questions.
