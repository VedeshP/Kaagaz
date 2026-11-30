# Demo run guide

Everything you need to run the Kaagaz demo, even if you have never seen the project. Follow it top to bottom.
Full demo: about 5 minutes. Short version (3 minutes): do Parts A and B only.

**The story in one line:** a citizen speaks in Hindi and Kaagaz catches the mistake that would have got the
application returned; then a department uploads one file and Kaagaz learns a new service in about a second.

---

## Judges: try it online, nothing to install
Use Google Chrome. Put the two windows side by side.

| | Link | Sign in |
|---|---|---|
| Citizen app | https://kaagaz-1093435993290.asia-south1.run.app/app/ | none |
| Studio (government side) | https://kaagaz-1093435993290.asia-south1.run.app/gov/console/ | press **Continue as demo user** |

1. The first visit may take about 20 seconds while the site wakes up.
2. **Citizen:** follow [Part A](#part-a-the-citizen-about-2-minutes). On a phone or laptop, allow the microphone, or type. Use the
   name buttons under the paper list instead of files; no download is needed.
3. **Dynamic MCP:** in the Studio press the lightning icon, then **Upload** on *Old Age Pension*. Five tools appear, and
   the new service shows up in the citizen app within about 3 seconds. Then try the file *with mistakes*.
4. **Officer:** inbox icon; approve or reject a sample person's application, then ask for the status in the citizen app.
5. **Reset demo** (lightning icon) starts over.

Everyone shares one site: if a service disappears, another visitor pressed Reset. Press Upload again.
The demo user can do everything in this guide except: see or decide applications of anyone other than the four fictional
people, delete services, run paid document reading, or use the raw MCP endpoint.

The rest of this guide is for running it on your own computer.

## 1. Before you start (once)
1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and open it.
2. Use **Google Chrome**. (Microphone and drag-and-drop were tested there.)
3. In the project folder, copy `.env.example` to `.env` and fill in `SARVAM_API_KEY` and `GROQ_API_KEY`
   (`GEMINI_API_KEY` is optional). Never share or commit `.env`.

## 2. Start (every time)
```powershell
docker compose up --build -d --wait
```
The first run takes a few minutes; later runs take seconds. Then check the AI allowance:
```powershell
docker compose --profile tools run --rm tools python scripts/check_limits.py
```
At least one Gemini or Groq line must say `ok`.

| Open in Chrome | What |
|---|---|
| http://localhost:8012/ | landing page |
| http://localhost:8012/app/ | **citizen app** (put it on the left half of the screen) |
| http://localhost:8010/console/ | **Studio**, the government side (right half) |

## 3. Files you will use
You can upload files yourself (looks best on stage) or use the one-click buttons (safer). Both do the same thing.

| For | Files on disk | One-click alternative |
|---|---|---|
| Rule files (Studio) | `specs/samples/` | Studio > lightning icon > **Upload** |
| Ramesh's papers (citizen app) | `data/documents/p2_name_mismatch/` | the name buttons under the paper list |

Tip for dragging: open `specs/samples/` in File Explorer before the demo and keep the window small.

## 4. Two minutes before
- [ ] Studio > lightning icon > **Reset demo**. The bottom bar must say **1 service published**.
- [ ] Citizen app: press the circular arrow (new conversation).
- [ ] Press the waveform button, allow the microphone, say one word, press the red X, then the circular arrow again.
- [ ] Upload any sample once, then **Reset demo** again. The first upload after a start takes 1 to 2 seconds; later ones
      are about 0.15 to 0.4 seconds.
- [ ] Internet works; phone hotspot is ready as backup. Laptop sound is on. Other tabs are closed.

---

## Part A: the citizen (about 2 minutes)
Person: **Ramesh Kumar Verma**, fictional. His ID card says "Ramesh **Kumar** Verma", his ration card "Ramesh **K.** Verma".

In the citizen app press the **waveform button** (bottom right). Wait for "सुन रहा हूँ" before speaking, and pause for
about a second when you finish. Your words appear while you speak.

| # | You say (or type) | What happens |
|---|---|---|
| 1 | मुझे आय प्रमाण पत्र बनवाना है, बेटे की छात्रवृत्ति के लिए। | asks for the name |
| 2 | मेरा नाम रमेश कुमार वर्मा है, पिता शिवप्रसाद वर्मा। पुरुष, जन्म पाँच सितंबर 1979। | asks for the district |
| 3 | लखनऊ ज़िला, मोहनलालगंज तहसील, गाँव हरिहरपुर पट्टी, मकान 7/118, पिन 226301। गाँव में रहते हैं। | asks the income source |
| 4 | नौकरी करता हूँ, साल की कमाई एक लाख अड़तीस हज़ार रुपये। मोबाइल 9000000002। | the paper list appears |

**Upload the papers.** In the list press **फ़ोटो** on each row and choose the file:

| Row | File in `data/documents/p2_name_mismatch/` |
|---|---|
| आधार कार्ड | `id_card.png` |
| राशन कार्ड | `ration_card.png` |
| आय का सबूत (choose वेतन पर्ची) | `salary_slip.png` |

Then press **3 फ़ोटो भेजें**. (One-click: press **रमेश कुमार वर्मा** under the list, then the send button.)

**The moment to point at:** Kaagaz reads the papers and says in Hindi that the two names differ, that the Lekhpal may
return the application, and what to do: attach an affidavit. The card shows both names side by side.

| # | You say | What happens |
|---|---|---|
| 5 | ठीक है, आवेदन जमा कर दीजिए। | application number, fee, office, days, and a PDF |
| 6 | मेरा आवेदन कहाँ तक पहुँचा? | reads the status |

**Say to the audience:** "AI listens, reads and speaks. Every check is the department's own rule, run by code. The AI
never decides."

## Part B: a new service, live (about 1 minute)
Keep both windows visible.

1. In the Studio press the plug icon (MCP tools). Point at the count.
2. Drag **`old_age_pension.yaml`** from File Explorer anywhere onto the Studio.
3. The flow lights up, five green tools appear, and the box shows the measured time. The log at the bottom shows each
   tool being registered and the clients being notified.
4. Look at the citizen app's home screen (circular arrow): the **वृद्धावस्था पेंशन** card is there within 3 seconds.
5. Say or type: **मुझे वृद्धावस्था पेंशन के लिए आवेदन करना है।** Kaagaz answers that the income certificate comes first. It
   learned that from the file you just dropped.

**Say:** "No code, no restart, no deployment. One file became five AI tools."

## Part C: rules are editable and safe (about 1 minute, optional)
1. **A wrong file is refused.** Drag `zz_broken_example.yaml`. The Studio says **4 mistakes found** and lists each line.
   Nothing is published.
2. **Edit visually.** Open the `income_certificate.yaml` tab from the Explorer (top icon), choose **Flow**, press
   **Show** on Questions, click a question, change its Hindi text, press **Publish v3** (the number depends on the
   current version). New conversations ask the new question.
3. **Run a tool by hand.** Plug icon > `__precheck` > **Run tool**. The real result appears below.

## Part D: the officer (about 30 seconds, optional)
1. Studio > inbox icon (Applications) > Ramesh's application.
2. Write a reason, for example **राशन कार्ड पर नाम अलग है; शपथ पत्र लगाइए।** and press **Reject**.
3. In the citizen app ask again: **मेरा आवेदन कहाँ तक पहुँचा?** Kaagaz reads out the officer's reason.
4. Chart icon (Insights): which problems were caught before submission.

## Fill a site with sample runs
Plays four citizens, approves one application, rejects one, puts one under review, and checks the dynamic MCP server.
Takes about 3 minutes and needs no key. On your computer:
```powershell
docker compose --profile tools run --rm -T tools python scripts/sample_runs.py
```
On the online site (do this before judging; the site loses its data when it sleeps):
```powershell
docker compose --profile tools run --rm -T tools python scripts/sample_runs.py --url https://kaagaz-1093435993290.asia-south1.run.app
```
It must end with `ALL PASSED`.

## Run it again
1. Studio > lightning icon > **Reset demo**.
2. Citizen app > circular arrow.

Reset removes uploaded services. It keeps applications; to clear everything: `docker compose down -v`, then start again.

---

## Other people you can play
Say that person's details yourself; picking a sample person only fills in the papers. **Never mix two people.**

| | Ramesh (main) | Anil | Pradeep | Shanti |
|---|---|---|---|---|
| Name | रमेश कुमार वर्मा | अनिल कुमार यादव | प्रदीप सिंह चौहान | शांति देवी |
| Father / husband | शिवप्रसाद वर्मा | रामसेवक यादव | महेंद्र सिंह चौहान | रामनरेश (late husband) |
| Gender | पुरुष | पुरुष | पुरुष | महिला |
| Born | 5 सितंबर 1979 | 12 मार्च 1984 | 23 जनवरी 1990 | 2 जून 1974 |
| House, place | 7/118, हरिहरपुर पट्टी | 42, चंदनपुर टोला | B-21/9, नई बस्ती, वार्ड 14 | 15, सरैया मलिक |
| Tehsil, district | मोहनलालगंज, लखनऊ | सिधौली, सीतापुर | सदर, वाराणसी | नवाबगंज, बाराबंकी |
| PIN, area | 226301, गाँव | 261303, गाँव | 221002, शहर | 225001, गाँव |
| Income | नौकरी, 138000 | खेती, 72000 | नौकरी, 156000 | अन्य, 48000 |
| Income paper | salary slip | self declaration | salary slip | self declaration |
| Folder in `data/documents/` | `p2_name_mismatch` | `p1_happy` | `p3_address_outdated` | `p4_widow_no_income_cert` |
| Result | **name mismatch** | all correct | old address, old slip, income differs | income certificate needed first |

Mobile: any made-up number. Purpose: छात्रवृत्ति (or पेंशन for Shanti).

**Shanti's story:** publish `widow_pension` in the Studio (open it from the Explorer, press Publish), then say
**मुझे विधवा पेंशन चाहिए।** Kaagaz explains that the income certificate is needed first and starts it. Stop there: her
sample papers do not include a bank passbook, so the pension itself cannot be finished with samples.

## If something goes wrong
| What you see | Do this |
|---|---|
| The microphone does not start | Click the lock icon in Chrome's address bar, allow the microphone, reload. Or type the sentences. |
| It did not hear you, or stopped early | Press the round button and say it again. |
| The same question is asked again | The AI allowance for this minute is used up. Wait 10 seconds and repeat the answer. |
| No voice, only text | Sarvam credit or network problem. Carry on; the text still works. |
| A reply takes more than 10 seconds | A free-form question hit the free limit. Go on with the script's sentences; they are fast. |
| "Could not reach the server" | `docker compose ps`; all three must be healthy. If not: `docker compose up -d --wait`. |
| The Studio says "Reconnecting to MCP" | Wait 5 seconds. If it stays: `docker compose restart mcp`. |
| The page looks old or broken | Ctrl+Shift+R |
| Everything is confused | Reset demo, new conversation, start Part A again (30 seconds). |

## Rules
- **Never upload a real Aadhaar, ration card or any real paper.** Photos are stored on the machine and sent to an AI service.
- Do not say it is connected to government systems. The government APIs are mocks of published contracts.
- The files in `specs/samples/` are demo data and their rule values are not verified.

## Questions judges ask
| Question | Answer |
|---|---|
| Does the AI decide eligibility? | No. Rules come from the department's file and run as code. The AI understands speech, reads photos and talks. |
| What if the AI makes something up? | Fees, offices, days, checks and status are spoken from tool results, not from the model. It cannot submit without clear consent. |
| How is it different from a chatbot? | It checks the actual papers against each other before submission, and new services are added as files, not code. |
| Why MCP? | Any AI assistant that speaks MCP can use these services. The tool list changes while the server runs and clients are told. |
| Is it connected to government? | Not yet. It is built on real published contracts (API Setu e-District UP and others), so going live needs department access and keys. |
| What about privacy? | ID and account numbers are masked, analytics hold codes only, and the demo uses fictional SPECIMEN papers. |
| Other languages? | The voice service supports 22 Indian languages. The app has Hindi and English today. |
