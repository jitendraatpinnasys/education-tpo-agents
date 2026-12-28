"""Company & Job Intelligence: where jobs come from and what is known about them.

mail_reader     finds job mails in the placement inbox
company_intel   keeps one record per company, counts its history at this college, reads the offer
                (CTC, stipend, location, bond, rounds, job type) and raises warnings before the officer
                confirms: a fee asked from students, a free-mail sender, a repeated job, a bond.

What a mail or a job text means is read by the prompts (mail.md, offer.md). Facts from our own records (history,
sender, repeats) and the fee check are code, so those warnings appear every time, with or without a model.
"""

import re
from collections import Counter
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import llm, mail
from app.agent.registry import tool
from app.agent.tools import NO_MODEL, _quoted
from app.models import Company, Job

JOB_WORDS = re.compile(
    r"job description|\bjd\b|campus (drive|placement|recruitment)|pool campus|off[- ]campus|hiring|recruitment|"
    r"eligibility|\bctc\b|\blpa\b|package|vacanc|opening|internship|placement drive",
    re.I,
)
# A mail without any of these words cannot be about a job. Only mails that pass are shown to the model.
MAYBE_JOB = re.compile(
    r"job|\bjd\b|campus|hir(e|ing)|recruit|vacanc|opening|position|\brole\b|intern|trainee|fresher|eligib|\bctc\b|"
    r"\blpa\b|stipend|salary|package|placement|career|candidate|walk-?in|batch|नौकरी|भर्ती",
    re.I,
)
MAILS_PER_CHECK = 25  # so that a full inbox cannot hold up the routine
_judged: dict[str, bool] = {}  # mails the model has read since the start, so each one is asked about once
FREE_MAIL = {"gmail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com", "rediffmail.com", "ymail.com"}
LEGAL = re.compile(r"\b(private|pvt\.?|limited|ltd\.?|llp|inc\.?|india|technologies|technology|solutions)\b", re.I)
FEE = re.compile(
    r"(registration|security|training|processing|joining|application)\s+(fee|amount|charges|deposit)|"
    r"pay\s+(rs\.?|₹|inr)\s*\d|deposit\s+(rs\.?|₹|inr)?\s*\d",
    re.I,
)
ROUNDS = {
    "Aptitude test": r"aptitude",
    "Coding test": r"coding|programming test",
    "Technical interview": r"technical (interview|round)",
    "Group discussion": r"group discussion|\bgd\b",
    "HR interview": r"\bhr\b",
}


def company_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", LEGAL.sub(" ", name.lower())).strip() or name.lower().strip()


@tool(
    "mail_reader",
    "Mail reader",
    "ai",
    "Reads the placement inbox and picks out the mails that carry a job, attachments included. Each mail once.",
    "New mails in the placement inbox",
    "Job mails with their text; other mails are left alone",
    ("jd_reader",),
)
def mail_reader(db: Session):
    try:
        mails = mail.fetch()
    except mail.MailUnavailable as e:
        return [], f"Inbox could not be read: {e}", "error"
    seen, note = set(db.scalars(select(Job.source_ref).where(Job.source_ref.is_not(None)))), ""
    new = [m for m in mails if m.ref not in seen]
    jobs, asked, model = [], 0, True
    for m in new:
        if not MAYBE_JOB.search(f"{m.subject}\n{m.text}"):  # private mail with no word about work never leaves here
            continue
        verdict = _judged.get(m.ref)
        if verdict is None and model:
            if asked == MAILS_PER_CHECK:
                note = "; more mails are read at the next check"
                continue
            asked += 1
            try:
                verdict = _judged[m.ref] = _is_job(m)
            except llm.ModelUnavailable:
                model, note = False, NO_MODEL
        if verdict is None:
            verdict = len(JOB_WORDS.findall(f"{m.subject}\n{m.text}")) >= 2 and len(m.text.split()) >= 20
        if verdict:
            jobs.append(m)
    return jobs, f"{len(new)} new mails, {len(jobs)} with a job{note}", "ok" if jobs else "info"


def _is_job(m: mail.Mail) -> bool:
    def check(out: dict):
        if not isinstance(out.get("job"), bool):
            raise ValueError("job must be true or false")

    out = llm.write_json(
        "mail",
        check,
        sender=m.sender,
        subject=m.subject,
        attachments=", ".join(m.attachments) or "none",
        text=m.text[:3000],
    )
    return out["job"]


def _money(text: str, words: str) -> str | None:
    m = re.search(
        rf"(?:{words})[^\n\d₹]{{0,30}}((?:rs\.?|₹|inr)?\s*[\d.,]+\s*(?:lpa|lakh[s]?|l|k|per month|/month|pm)?)",
        text,
        re.I,
    )
    return m.group(1).strip() if m else None


def _offer(text: str) -> dict:
    loc = re.search(r"(?:location|posting|place of work)\s*[:\-]\s*([^\n]+)", text, re.I)
    bond = re.search(r"(?:bond|service agreement)[^\n]{0,60}?(\d+(?:\.\d+)?)\s*(year|month)", text, re.I)
    return {
        "ctc": _money(text, r"ctc|package|salary"),
        "stipend": _money(text, r"stipend"),
        "location": loc.group(1).strip()[:80] if loc else None,
        "bond": f"{bond.group(1)} {bond.group(2)}{'' if bond.group(1) == '1' else 's'}" if bond else None,
        "job_type": "Internship" if re.search(r"\bintern(ship)?\b", text, re.I) else "Full-time",
        "rounds": [name for name, pat in ROUNDS.items() if re.search(pat, text, re.I)],
    }


def _read_offer(text: str) -> tuple[dict, list[str], str]:
    """Offer facts and warnings. A pay, bond or warning counts only when its words are in the text."""
    rules = _offer(text)
    fee = ["Asks students for a fee or deposit: check with the company before going ahead"] if FEE.search(text) else []
    try:
        out = llm.write_json("offer", text=text[:8000])
    except llm.ModelUnavailable:
        return rules, fee, NO_MODEL
    offer = {k: str(out[k]).strip()[:80] if out.get(k) else None for k in ("ctc", "stipend", "location", "bond")}
    for k in ("ctc", "stipend"):
        if offer[k] and not all(n in text for n in re.findall(r"\d+(?:[.,]\d+)*", offer[k])):
            offer[k] = rules[k]
    offer["job_type"] = "Internship" if out.get("job_type") == "Internship" else "Full-time"
    rounds = out.get("rounds") if isinstance(out.get("rounds"), list) else []
    offer["rounds"] = [str(r)[:60] for r in rounds][:10]
    found = out.get("warnings") if isinstance(out.get("warnings"), list) else []
    fees = {str(w.get("source")) for w in found if isinstance(w, dict) and w.get("type") == "fee"}
    flags = []
    for w in _quoted(found, "detail", text):
        if str(w["source"]) in fees:  # one fixed wording: the Today screen marks these as possible fakes
            fee = fee or ["Asks students for a fee or deposit: check with the company before going ahead"]
        else:
            flags.append(w["detail"].strip().rstrip("."))
    return offer, [*fee, *flags[:5]], ""


@tool(
    "company_intel",
    "Company & job intelligence",
    "ai",
    "Keeps one record per company, counts its past drives here, reads the offer (CTC, bond, rounds) and warns "
    "the officer about fees asked from students, free-mail senders and repeated jobs.",
    "The draft job, its text and who sent it",
    "Offer facts, company history and warnings, shown to the officer",
    ("eligibility",),
)
def company_intel(db: Session, job: Job, now: datetime):
    key = company_key(job.company)
    company = db.scalar(select(Company).where(Company.key == key)) or Company(key=key, name=job.company, domains=[])
    domain = (job.mail_from or "").rpartition("@")[2]
    if domain and domain not in FREE_MAIL and domain not in company.domains:
        company.domains = [*company.domains, domain]
    db.add(company)
    db.flush()
    job.company_id = company.id
    past = [j for j in company.jobs if j.id != job.id and j.status != "draft"]
    apps = [a for j in past for a in j.applications]
    st = Counter(a.status for a in apps)
    history = {
        "drives": len(past),
        "last_drive": str(max((j.drive_date for j in past if j.drive_date), default="")) or None,
        "invited": sum(a.decision == "approved" for a in apps),
        "selected": st["selected"] + st["offer"],
        "verified_offers": sum(a.offer_verified for a in apps),
        "questions": sum(q.kind == "asked" for q in company.questions),
    }
    offer, flags, note = _read_offer(job.description)
    if domain in FREE_MAIL:
        flags.append(f"Sent from a free mail address ({job.mail_from}), not a company domain")
    elif domain and company.domains and domain not in company.domains:
        flags.append(f"Sent from {domain}; earlier mails came from {', '.join(company.domains)}")
    recent = now - timedelta(days=30)
    twin = next(
        (
            j
            for j in company.jobs
            if j.id != job.id and j.role.lower() == job.role.lower() and j.created_at and j.created_at >= recent
        ),
        None,
    )
    if twin:
        flags.append(f"Same company and role as job #{twin.id} from {twin.created_at:%d %b}: possibly a repeat")
    if offer["bond"]:
        flags.append(f"Bond or service agreement of {offer['bond']}: students should know before registering")
    job.intel = {**offer, "flags": flags, "history": history}
    seen = (
        f"{history['drives']} earlier drives here, {history['verified_offers']} verified offers, "
        f"{history['questions']} questions they asked"
        if past
        else "first drive with this college"
    )
    facts = ", ".join(f"{k} {v}" for k, v in offer.items() if v and k != "rounds") + (
        f", rounds: {', '.join(offer['rounds'])}" if offer["rounds"] else ""
    )
    warn = f"; {len(flags)} warning{'s' if len(flags) != 1 else ''}" if flags else ""
    return job.intel, f"{company.name}: {seen}; {facts}{warn}{note}", "warn" if flags else "ok"
