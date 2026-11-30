# Kaagaz (कागज़)

> A voice-first AI caseworker that helps Indian citizens get government applications right the first time, and a
> **dynamic MCP platform** where a department uploads one rule file and it becomes AI tools while the server runs.

Built for **HackOS "India Runs on Voice"** (Scaler × Wispr Flow), civic services track.

**🎙️ Built by voice with Wispr Flow.** This codebase was built by dictating prompts to coding agents through Wispr
Flow. In the product, citizens speak Hindi (Sarvam), and Wispr Flow users can dictate straight into the text box.

### 🌐 Try it online
[Citizen app](https://kaagaz-1093435993290.asia-south1.run.app/app/) · [Studio](https://kaagaz-1093435993290.asia-south1.run.app/gov/console/) (press **Continue as demo user**, no password). The first visit can
take about 20 seconds. Please use the sample papers only.

### ▶ Running the demo? Follow [DEMO_RUN_GUIDE.md](DEMO_RUN_GUIDE.md)
It has the exact sentences to say, the files to upload, checks to do beforehand, and what to do if something fails.

![Kaagaz landing page](docs/images/landing.jpg)

## The problem
The paperwork defeats people, not a lack of awareness. A misspelled name or an old address sends an application back,
and people end up paying middlemen. In a randomised study of Delhi's widow pension, about two-thirds of eligible women
were not enrolled, and help with completing the form raised completed applications by 41%
([J-PAL](https://www.povertyactionlab.org/evaluation/providing-information-and-application-assistance-improve-social-pension-enrollment-india)).

## What it does
**For the citizen**
- Speaks and listens in Hindi or English, one question at a time, with live transcription while you talk.
- Reads photos of your papers and compares them with each other and with what you said.
- Tells you what is wrong, and how to fix it, **before** you submit.
- Knows what comes first: a widow pension needs an income certificate, so it starts that.
- Submits, gives you a bilingual PDF, and reads out the status later, including the officer's reason.

| Voice conversation | A mismatch, caught before submission |
|---|---|
| ![Voice conversation](docs/images/voice.jpg) | ![Name mismatch found](docs/images/assistant.jpg) |

**For the department: Kaagaz Studio**
- Rules are a YAML file, edited as code or as a visual flow. Mistakes are shown with their line.
- Publishing turns the file into five MCP tools, typically in under half a second, with no code and no restart.
- Run any tool by hand, decide applications, and see where citizens get stuck.

| One file becomes five live tools | A wrong file is refused |
|---|---|
| ![Studio](docs/images/studio.jpg) | ![Studio showing errors](docs/images/studio-errors.jpg) |

## What makes it different
1. **AI listens, reads and speaks. Rules decide.** Checks, eligibility, fees, next questions, consent and status come
   from the department's file, run by deterministic code. The model never states a rule.
2. **Dynamic MCP.** Tools are generated from data at runtime, and connected clients receive `tools/list_changed`.
3. **Real contracts.** The mock government APIs follow published ones (API Setu e-District UP, SARAL/UMANG paths, NIC
   strict-name-match), and locations come from the real LGD directory.
4. **Keeps working when a service fails.** Three speech-to-text paths, a chain of language models, cached demo audio
   and document readings, and replies built from tool results.

## Quick start
You need Docker and at least one of `GROQ_API_KEY` / `GEMINI_API_KEY`; `SARVAM_API_KEY` for voice.
```bash
cp .env.example .env        # fill in the keys
docker compose up --build -d --wait
```
| | |
|---|---|
| Landing page | http://localhost:8012/ |
| Voice assistant | http://localhost:8012/app/ |
| Studio | http://localhost:8010/console/ |
| MCP endpoint | http://localhost:8011/mcp |
| API docs | http://localhost:8012/docs and http://localhost:8010/docs |

Tests (173, no API keys needed):
```bash
docker compose --profile test run --rm tests
```

## Architecture
```mermaid
flowchart LR
  C["Citizen app<br/>voice, text, photos"] -->|"HTTP, WebSocket"| A["Agent<br/>:8012"]
  A -->|MCP| M["Dynamic MCP server<br/>:8011"]
  M --> R["Rules engine<br/>no AI"]
  M -->|HTTP| G["Government platform<br/>:8010"]
  S["Studio"] -->|"rule files, decisions"| G
  G -.->|"spec changed"| M
  M -.->|"live events"| S
  A --> V["Sarvam<br/>speech"]
  A --> L["Gemini or Groq<br/>language"]
  M --> X["Gemini or Groq<br/>document reading"]
```

| Folder | Role |
|---|---|
| `web/` | landing page and voice assistant (plain HTML, CSS, ES modules) |
| `agent/` | conversation, voice, sessions, PDF |
| `mcp_server/` | turns rule files into MCP tools at runtime |
| `rules/` | deterministic checks, eligibility, prerequisites |
| `vision/` | reads documents, compares them |
| `govapi/` | rule registry, applications, analytics, mock government APIs, the Studio |
| `specs/` | rule files; `specs/samples/` for the demo |
| `common/` | rule schema, transliteration, masking, locations |
| `data/` | fictional people and SPECIMEN papers, LGD data, cached audio |
| `serve.py`, `render.yaml` | the same system as one container, for hosting |

## Documentation
| Document | For |
|---|---|
| **[DEMO_RUN_GUIDE.md](DEMO_RUN_GUIDE.md)** | **anyone running the demo** |
| [docs/technical/](docs/technical/README.md) | how each part works, in depth |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | one-page overview |
| [docs/API_LIMITS.md](docs/API_LIMITS.md) | what each demo uses, and what runs out first |
| [docs/DEPLOY.md](docs/DEPLOY.md) | hosting on Render |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | run, configure, test, maintain |
| [docs/FRONTEND_API.md](docs/FRONTEND_API.md) | HTTP and WebSocket contract |
| [specs/SCHEMA.md](specs/SCHEMA.md) | rule file reference |
| [docs/DECISIONS.md](docs/DECISIONS.md), [CHANGELOG](docs/CHANGELOG.md), [PROGRESS](docs/PROGRESS.md) | why, what changed, what is left |

## Measured
| | |
|---|---|
| Document reading | 186 of 187 fields correct on 15 SPECIMEN images (Groq vision; most are clean images) |
| Rule file to 5 live tools | 0.15 to 0.4 s; 1 to 2 s the first time after a start |
| Interview turn | mostly 1 to 3 s on free-tier models |
| First words of live transcription | about 0.5 s after speech starts |
| Whole system in one container | about 257 MB of memory |

## Limits of this version
- Services: Income Certificate and Widow Pension for Uttar Pradesh. The files in `specs/samples/` are demo data.
- Rule values (fees, days, income limits) come from public pages and still need checking with the departments.
- Government APIs are mocks. Nothing is sent to any government system.
- Checked in Chromium. Safari, Firefox, and a real phone microphone haven't been tested yet.
- Internet is needed for live speech and for understanding answers.

## Data notice
All people, documents and ID numbers here are **fictional**. Every document image is watermarked
**"SPECIMEN — FOR DEMO ONLY / नमूना — केवल डेमो हेतु"**. Do not upload real documents: photos are stored by the running
app and sent to an AI service to be read.

## Contributors
Created by Vedesh Pandya, Anuj Sharma, and Meet Jain.

## License
[MIT](LICENSE). Bundled: Monaco editor (MIT), `yaml` (ISC), Lucide icons (ISC), Anek and JetBrains Mono fonts (OFL).
