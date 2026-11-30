# API limits: what runs out first

Checked 30 Nov 2026. Providers change limits; check again before an event:
```powershell
docker compose --profile tools run --rm tools python scripts/check_limits.py
```

## Short answer
| Service | What you have | One full demo uses | Runs out after about |
|---|---|---|---|
| **Groq** (free) | 8,000 tokens per minute and 200,000 per day, **per model**, 3 models; 1,000 requests per day each | 3,000 to 10,000 tokens | 20 to 60 demos a day on the first model, then two more take over |
| **Sarvam** | prepaid credit (₹100 free at sign-up, never expires) | about ₹1 to ₹3 | 35 to 100 demos per ₹100 |
| **Gemini** | current key: **no credit, returns 402**, so everything uses Groq | 0 | not usable until fixed |
| **Document reading** | shares the Groq `qwen` budget | **0** with SPECIMEN papers (readings are saved in the repo) | only new photos cost |

**What runs out first is Groq's per-minute limit**, when several people use the app at the same moment. It refills in
under a minute and the app moves to the next model by itself. The daily limit is unlikely to matter for a demo.

## Groq
Limits per model from the [rate limit page](https://console.groq.com/docs/rate-limits), confirmed by the response
headers of the live key: 30 requests/min, 1,000 requests/day, 8,000 tokens/min, 200,000 tokens/day.
They belong to the **organisation**, so a second key in the same account does not add allowance.

Measured tokens per turn (first model, real conversation):

| Turn | Calls | Tokens |
|---|---|---|
| An answer ("मेरा नाम…") | 1 small extraction | about 640 to 750 |
| Naming a service, with other facts | 1 small extraction | about 630 |
| Photos, consent ("जमा कर दीजिए"), status | none | 0 |
| A free-form question ("लेखपाल कौन होता है?") | extraction + conversation | about 3,500 |

So per minute, per model: about **11 answers, or 2 free-form questions**. With three models in turn, roughly 4 or 5
people can talk at the same time before anyone waits.

When it runs out: the next model is tried, then one 8-second wait, then a reply built from the rules. An answer may go
unsaved and be asked again. Nothing breaks.

## Gemini
The key in use belongs to a project with prepaid billing and no balance, so every call fails with 402 and is skipped
for 10 minutes at a time. Two ways to fix it:
1. Create a key in [AI Studio](https://aistudio.google.com) in a **new project without billing** (free tier), or
2. add credit to the existing project.

Google does not publish one fixed table any more; your real limits are at https://aistudio.google.com/rate-limit.
They are per project, and the daily count resets at midnight Pacific time. With a working key Gemini is used first
and Groq becomes the backup, which roughly doubles the headroom. On the free tier Google may use the content to improve
its products, so use fictional data only.

## Sarvam (voice)
From the [pricing page](https://docs.sarvam.ai/api/getting-started/pricing), pay as you go, before GST:
speech to text ₹0.49 per minute, Bulbul v4 Flash speech ₹2.00 per 1,000 characters.
Limits: 60 speech-to-text and 60 text-to-speech requests/min, 20 live transcription sessions at once.

| In one demo | Cost |
|---|---|
| About 2 minutes of open microphone | ₹1.0 |
| New sentences spoken, 200 to 800 characters | ₹0.4 to ₹1.6 |
| The 48 fixed sentences (questions, paper lists, fixes) | ₹0, pre-recorded in `data/audio/` |

- **An open microphone costs money even in silence.** Each listening session closes itself after 60 seconds.
- If credit is gone (402), the app switches to the browser's own speech, which is free in Chrome. Typing always works.
- Balance: https://indus.sarvam.ai/billing

## Render
Free web services share 750 instance hours a month and sleep after 15 minutes. Outbound traffic counts against the
workspace allowance: the Studio is about 1 MB on first load, the site under 0.5 MB, then browser-cached.

## How not to run out
1. Rehearse by **typing**; use voice only for the last rehearsals. Typing costs no speech-to-text.
2. Use the script's sentences. They avoid the conversation model, which is five times more expensive.
3. Use the SPECIMEN papers. New photos cost vision tokens.
4. Do not run `check_extraction_accuracy.py --fresh` or `precache_demo.py` on demo day.
5. On a public link keep `KAAGAZ_RATE_LIMIT=60` and the Studio key set.
6. Record a backup video while everything works.
7. Fixing the Gemini key is the cheapest insurance. Next: Groq's paid tier, or ₹200 of Sarvam credit.
