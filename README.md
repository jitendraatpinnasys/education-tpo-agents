# Placement agent (education-tpo-agents)

An agent for a college placement cell. It reads a company's job description, checks every final-year
student against it, and, once the placement officer approves the list, follows each student on WhatsApp
until the drive: invitation, reminders, practice sets, a mock interview, a drive-day reminder, and the
result. An offer counts as a placement only when staff have recorded the offer letter.

The panel is not a web app for data entry. It shows the agent working (a live flow), what waits for a
person, the report, the tools, the activity and the logs.

## How it works

1. **Student list** (CSV) → *Student list reader*, then *Profile reader* lists each resume's skills, each
   with the words that show it. Skills are never marked verified.
2. **Job description** (text) → *JD reader* turns it into rules: branches, minimum CGPA, active backlogs,
   batch, skills, deadline, drive date, venue. Anything not stated stays missing. **The officer confirms
   the job** before anyone is matched.
3. *Eligibility check* (rules, a reason per rule; a missing value is "unknown", never a pass) and
   *Skill matcher* (advisory only) → *Shortlist approval*: **the officer ticks who is invited.** Nothing
   is sent before this.
4. *WhatsApp* invites each approved student in English, Hindi or Hinglish. Students reply YES or NO.
5. Every day, for each student: *Follow-up* reminds those who have not replied (every 2 days, up to 3,
   never in quiet hours) and asks their mentor at the last chance; registered students get a *Prep coach*
   practice set every 2 days (missing skills first), a *Mock interview* question two days before the drive,
   and a *Drive reminder* the day before and on the day.
6. **Drive results** (CSV) → *Outcome recorder*. Not selected: a kind message with a tip, labelled as
   general unless the company gave feedback. Selected or offer: *Offer verification* counts it only with
   an offer letter.
7. *Report builder* counts each drive from saved records; the same verified count is used for the fee.
8. **Free readiness audit** (before a college signs up): the same student CSV, checked against past
   drives. Nothing is saved and nobody is messaged.

Rules are plain code. AI is used only to read text (job descriptions, resumes, replies) and to write
messages and interview feedback. Without a model key every tool still works with plain fallbacks, and
the log says so. Student messages are data, never instructions: attempts to change eligibility or lists
are blocked and shown to staff.

## Run it

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env          # set DATABASE_URL, PANEL_USER, PANEL_PASSWORD
alembic upgrade head
uvicorn app.main:app --reload # panel at http://localhost:8000/panel
python -m app.worker          # daily checks (every 15 minutes it runs whatever is due)
```

## Try a whole drive in minutes

Set `DEMO_MODE=true` (test databases only, never with real students). On the flow page press
**Load sample data**: 12 students, a practice bank and a job description waiting for you. Confirm the job
(right-hand box), review the list, approve it, then press **Play next day** again and again. Sample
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

Reminders, quiet hours, practice frequency, the mock interview day and fees are in `.env`
(see `.env.example`). Fees stay 0 until they are agreed with the college.

## Not done yet

- Live WhatsApp: needs the Meta business account and an approved `placement_update` template.
- A model key (Anthropic or a self-hosted OpenAI-compatible model).
- Reading jobs from the placement email inbox (Release 1 in the PRD).
- Voice mock interviews, several colleges in one install, invoices, a recruiter portal (Release 2).

## Checks

```bash
ruff check . && ruff format --check .
pytest
```
