# Placement agent (education-tpo-agents)

An agent for a college placement cell. It reads a company's job description, checks every final-year
student against it, and, once the placement officer approves the list, follows each student on WhatsApp
until the drive: invitation, reminders, practice sets, a mock interview, a drive-day reminder, and the
result. An offer counts as a placement only when staff have recorded the offer letter.

The panel is written for placement staff, in plain words. Each screen answers one question:

| Screen | URL | What it answers |
|---|---|---|
| Live workflows | `/panel` | How the agent is working right now: the five things that start it (a job mail, a confirmed job, the daily check, a student's reply, uploaded results), the tools each one uses with what they last found, and where it stops for a person. A row lights up when it runs (the page refreshes every 10 seconds). |
| Needs you | `/panel/today` | What needs me today, which drives are running, what the agent did today |
| Job mails | `/panel/mails`, `/panel/jobs/{id}` | Which mails carried a job; is this job right (the mail beside what the agent read, warnings, correct a value, confirm) |
| Drives | `/panel/drives`, `/panel/drives/{id}` | Where a drive stands (seven stages), who has not replied, who registered, who is not going and why, what the agent does next; approve the list, upload results |
| Students | `/panel/students`, `/panel/students/{id}` | Each student's profile and the whole story: every message and step in order |
| Reports | `/panel/report` | Drives and verified offers; the free readiness audit |
| Agent details | `/panel/agent` (`/tools`, `/activity`, `/logs`) | For technical staff: the live flow, the tools, every run and every log |

The agent only stops for staff at two points: confirming a job, and approving who is invited.

## How it works

The **main agent** runs the routine every few minutes (`python -m app.worker`): it reads the placement
inbox, runs each approved student's daily check, and once a day lists what has waited for staff since
yesterday and drives whose results are not uploaded.

1. **Job mails.** *Mail reader* reads the placement inbox (IMAP, read only) and picks out mails that carry a
   job, with the text of PDF and Word attachments. Each mail starts at most one job. Jobs can also be
   pasted in the panel or sent to the API.
2. *JD reader* turns the text into rules: branches, minimum CGPA, active backlogs, batch, skills,
   deadline, drive date, venue. Anything not stated stays missing.
3. **Company & job intelligence.** *Company & job intelligence* keeps one record per company (its names
   and mail domains), counts its earlier drives here (invited, selected, verified offers), reads the offer
   (CTC, stipend, location, bond, job type, selection rounds) and warns the officer: a fee asked from
   students, a free-mail sender or a new domain, the same job again within 30 days, a bond.
   **The officer checks this and confirms the job** before anyone is matched.
4. **Student list** (CSV) → *Student list reader*, then *Profile reader* reads each resume into skills,
   projects, internships and certifications, each with the words that show it (never marked verified),
   and scores the profile out of 100 with what is missing (resume, three skills, a project, an internship,
   a certification, CGPA and backlogs, WhatsApp consent).
5. *Eligibility check* (rules, a reason per rule; a missing value is "unknown", never a pass) and
   *Skill matcher* (advisory only) → *Shortlist approval*: **the officer ticks who is invited**, seeing each
   student's reasons, skills and profile score. Nothing is sent before this.
6. *WhatsApp* invites each approved student in English, Hindi or Hinglish. Students reply YES or NO.
7. Every day, for each student, the agent chooses the next step from those allowed that day. *Follow-up*:
   remind (usually every 2 days, never in quiet hours), wait, or ask their mentor at the last chance.
   Registered students: a *Prep coach* practice set (usually every 2 days, missing skills first), a *Mock
   interview* question before the drive, or a mentor. A *Drive reminder* always goes out the day before and
   on the day.
8. **Drive results** (CSV) → *Outcome recorder*. Not selected: a kind message with a tip, labelled as
   general unless the company gave feedback. Selected or offer: *Offer verification* counts it only with
   an offer letter.
9. *Report builder* counts each drive from saved records; the same verified count is used for the fee.
10. **Free readiness audit** (before a college signs up): the same student CSV, checked against past
    drives. Nothing is saved and nobody is messaged.

Student messages are data, never instructions: attempts to change eligibility or lists are blocked and
shown to staff.

## Changing how the agent thinks and writes

The agent's judgement is set in `app/agent/prompts/`, not in code. Edit a file and save: it is used from the
next call, without a restart.

| File | What it decides |
| --- | --- |
| `system.md` | Who the agent is and the rules for every task; it goes in front of all the others |
| `mail.md` | Whether a mail brings a job |
| `jd.md`, `offer.md` | Criteria and dates; pay, bond, rounds and warnings for staff |
| `resume.md`, `skills.md` | What a resume shows; which skill names mean the same |
| `plan.md` | The next step for a student today: remind, practice, interview, mentor or wait |
| `reply.md` | What a student's reply means |
| `message.md`, `purposes.md` | The style of every WhatsApp message; what each kind of message says |
| `question.md`, `interview.md` | The mock interview question; the feedback on the answer |
| `mentor.md` | The note to a mentor |

In a task file, keep the line with only `---` (instructions above, input below) and the `{fields}`. A file with a
missing part or an unknown field is not used: the plain fallback runs and the server log names the file.
Run `pytest` after an edit.

These stay in code, because they must hold whatever a model answers: the CGPA, backlog, branch and batch check;
consent, STOP and quiet hours; the officer's two approvals; the most reminders a student can get; marking;
offer verification and the fee; the first check for distress, fee demands and attempts to change lists. A value read from a
job description counts only when its words are really in the text.

## Choosing the model

`LLM_PROVIDER` in `.env` picks who answers: `anthropic` (Claude), `qwen` (our own Open WebUI server), `ollama` (a
model on this machine) or `openai_compat` (any other such server). See `.env.example` for the settings of each.
Restart the server and the worker after a change, and check it with `python -m app.llm`. If the chosen provider
fails, the agent uses plain rules; it never sends the text to the other provider.

Without a working model key every tool uses plain rules, and the log says so.
With a key, the text of possible job mails, resumes and student replies is sent to the model provider.

## Run it

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env          # set DATABASE_URL, PANEL_USER, PANEL_PASSWORD
alembic upgrade head
uvicorn app.main:app --reload # panel at http://localhost:8000/panel
python -m app.worker          # the main agent's routine every 15 minutes: inbox, daily checks, staff reminders
```

## Try a whole drive in minutes

Set `DEMO_MODE=true` (test databases only, never with real students). On **Live workflows** or **Needs you** press
**Load sample data**: 12 students, a practice bank and a sample inbox of three mails (a real job with its
description attached as a Word file, a mail that is not a job, and a job that asks students for a fee).
The agent reads the inbox. Press **Check the job** and confirm the Nova Softech job, approve the list on the drive page, then press
**Play next day** again and again. Sample
students register, skip or stay silent, answer practice and the mock interview; after the drive date the
results come in. Every tool runs at least once.

`python -m scripts.seed_demo --days 8` does the same from the command line.

## Files

| Import | Columns |
| --- | --- |
| Student list | roll, name, branch, grad_year, cgpa, active_backlogs, language, phone, consent, mentor_name, mentor_phone, resume_text |
| Job description | the text; company, role, apply-by, drive date and venue can be typed beside it |
| Drive results | roll, outcome (attended, absent, shortlisted, rejected, selected, offer), feedback, offer_letter |
| Practice bank (`POST /api/questions/import`) | skill, kind (mcq or interview), text, options (separated by \|), answer |

Samples are in `samples/`.

## Settings

The inbox (`MAIL_MODE=imap` with `IMAP_HOST`, `IMAP_USER`, `IMAP_PASSWORD`; for Gmail an app password),
reminders, quiet hours, practice frequency, the mock interview day and fees are in `.env`
(see `.env.example`). Fees stay 0 until they are agreed with the college.

## Not done yet

- Live WhatsApp: needs the Meta business account and an approved `placement_update` template.
- A tested model: neither the Claude key nor the Qwen server has answered yet.
- Voice mock interviews, several colleges in one install, invoices, a recruiter portal (Release 2).

## Checks

```bash
ruff check . && ruff format --check .
pytest
```
