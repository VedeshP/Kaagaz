# Kaagaz (कागज़)

> A voice-first AI caseworker that helps Indian citizens get government applications right the first time —
> and a **dynamic MCP platform** that lets government departments publish their rules as config, which Kaagaz
> turns into AI tools at runtime.

Built for **HackOS "India Runs on Voice"** (Scaler × Wispr Flow), civic services track.

**🎙️ Built by voice with Wispr Flow** — this codebase was built by dictating prompts to coding agents through
Wispr Flow. Inside the product, citizens speak in Hindi (Sarvam speech-to-text / text-to-speech), and Wispr Flow
users can dictate straight into the text box.

---

## The problem
Millions of eligible Indians never get certificates and welfare benefits — not because they don't know about
them, but because **the paperwork defeats them**. Applications are rejected for a misspelled name or a missing
document, so people pay middlemen. In Delhi's widow pension scheme only one-third of eligible women were enrolled;
help with filling the form raised applications by 41% (J-PAL / BFI).

## What Kaagaz does
**For citizens** — explain your situation by voice in Hindi. Kaagaz works out which service you need, asks what an
officer would ask, reads photos of your documents, **catches mismatches before you apply**, and hands you a filled
application, checklist and where to submit.

**For government** — a console where departments describe a service's rules (questions, documents, checks,
eligibility). Publishing turns the rules into AI tools in seconds, with no code deployed, and an insights page shows
where citizens get stuck.

MVP: Uttar Pradesh **Income Certificate**, end to end, Hindi first. **Widow Pension** is published live in the demo.

## Architecture
See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Quick start (Docker)
```bash
cp .env.example .env        # add GROQ_API_KEY or GEMINI_API_KEY, and SARVAM_API_KEY
docker compose up --build -d --wait
```
Government platform http://127.0.0.1:8010/docs · MCP http://127.0.0.1:8011/mcp · citizen agent API http://127.0.0.1:8012/docs.
Tests: `docker compose --profile test run --rm tests`. Details: [`docs/RUNBOOK.md`](docs/RUNBOOK.md).

## Project status
See [`docs/PROGRESS.md`](docs/PROGRESS.md) and [`docs/CHANGELOG.md`](docs/CHANGELOG.md).

## Data notice
All people, documents and ID numbers in this repository are **fictional**. Every document image is watermarked
**"SPECIMEN — FOR DEMO ONLY / नमूना — केवल डेमो हेतु"**. No real personal data is used or stored. Government APIs
are mocked on their **real published contracts** (API Setu UP e-District, Haryana SARAL, NIC AI strict-name-match);
location data is the real LGD directory.

## License
See [`LICENSE`](LICENSE).
