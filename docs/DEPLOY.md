# Deployment plan

Two hosts are prepared: **Google Cloud Run** (one command, usually inside the free tier) and **Render** (below).

## Google Cloud Run
Needs the `gcloud` CLI, logged in, and a project with billing enabled (Google requires it even for free use).
```powershell
powershell -ExecutionPolicy Bypass -File scripts\deploy_cloud_run.ps1 -Project YOUR_PROJECT_ID
```
Add `-DryRun` to see every step without changing anything. The same command updates the site later, and picks up keys
changed in `.env`. It stores the keys in Secret Manager, gives a dedicated service account access to only those, builds
from the working folder (`.gcloudignore` keeps `.env` out), and prints the links.

- Settings: 1 CPU, 1 GiB, Mumbai, scales to zero, **at most one instance** (sessions and the live view are in memory).
- Free each month per billing account, shared by all its projects: 180,000 vCPU-seconds (50 hours of use at 1 CPU),
  360,000 GiB-seconds, 2 million requests. An open Studio or assistant tab counts as use: close them.
- It sleeps when idle; waking takes about 20 s, and data starts fresh. For demo day keep it awake:
  `gcloud run services update kaagaz --region asia-south1 --min-instances 1` (costs money; set it back to 0 after).
- Connections are cut after 60 minutes; the Studio reconnects by itself.
- If the build fails on permissions, give the build account the role it needs:
  `gcloud projects add-iam-policy-binding PROJECT --member serviceAccount:PROJECT_NUMBER-compute@developer.gserviceaccount.com --role roles/run.builder`
- Logs: `gcloud run services logs read kaagaz --region asia-south1 --limit 50`
- Remove: `gcloud run services delete kaagaz --region asia-south1`

# Render

Kaagaz runs two ways from the same image:

| | Command | Use |
|---|---|---|
| Three services | `docker compose up --build -d --wait` | laptop, development, the stage demo |
| One container, one port | `python serve.py` inside the image | Render or any single-container host |

## Which Render plan
Measured on the real image with Render's limits applied (`docker run --cpus ... -m 512m`), 30 Nov 2026:

| | Free (0.1 CPU, 512 MB) | `0.5c-512mb` ($7/month) |
|---|---|---|
| Memory used | 238 MB | 257 MB (fits) |
| Start-up | 60 s, after every 15 min of silence | 18 s, only on deploy |
| First chat turn | **19 s** | **2.3 s** |
| Studio editor download | 4.7 s of server work | under 1 s |
| Publish to 5 tools | about 0.7 s | 0.39 s |

**Recommendation:** use free to check that the deploy works, then switch to the $7 plan for the days judges may open
the link. Render bills by the second, so a week costs about $2. Nothing needs the $25 plan. No database or disk is
needed: the app seeds itself on start.

Data is not kept across restarts or deploys (uploads, applications, published samples). For a demo that is a free
reset. To keep it, add a disk on the paid plan ($0.25/GB per month) mounted at `/app/var`.

## Steps
1. Push the repo to GitHub.
2. Render dashboard (or the Render CLI: `render blueprints validate`, then `render ea blueprints create`): **New > Blueprint**, pick the repo. It reads `render.yaml`.
3. Paste `SARVAM_API_KEY`, `GEMINI_API_KEY` and `GROQ_API_KEY` when asked (leave a missing one empty). To start free, change `plan` to `free`
   in `render.yaml` first.
4. After the deploy, open the service's **Environment** tab and copy `KAAGAZ_STUDIO_KEY` (Render generated it).
5. Check: `https://<name>.onrender.com/health`, then `/` (site), `/app/` (assistant), `/gov/console/` (Studio, asks for the key).
6. On a phone, open `/app/` and start a voice conversation. Render gives https, so the microphone works.

Auto-deploy is off in the blueprint: use **Manual Deploy**, never during a demo.

## What protects a public deployment
- `KAAGAZ_DEMO_LOGIN=1`: one-click, limited demo user for judges (see `docs/technical/08-security-reliability.md`).
- `KAAGAZ_STUDIO_KEY`: the Studio, spec changes, applications, analytics, `/mcp` and `/live` need it. Reading published
  rules and the citizen app stay open. To connect Claude Desktop or MCP Inspector to `/mcp`, send the header
  `X-Kaagaz-Key: <key>`.
- `KAAGAZ_RATE_LIMIT=60`: AI requests per minute per visitor, so one person cannot use up the credits.
- API keys stay on the server; the browser never sees them (live transcription is relayed through `/ws/stt`).
- Set spending limits in the Sarvam, Gemini and Groq dashboards as well.

## Try the single container on your machine
```
docker build -t kaagaz .
docker run --rm --env-file .env -e PORT=10000 -p 10000:10000 --cpus 0.5 -m 512m kaagaz
```

## Demo day
- Stage: run Compose on the laptop (lowest latency); keep the Render URL as the backup and for the judges' phones.
- Free plan only: open the site two minutes early so it is awake.
- In the Studio press **Demo > Reset demo** before each run.
- Bring a hotspot: the AI services need the internet.
