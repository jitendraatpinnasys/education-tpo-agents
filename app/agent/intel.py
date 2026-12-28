"""Company & Job Intelligence: where jobs come from and what is known about them.

mail_reader     finds job mails in the placement inbox
company_intel   keeps one record per company, counts its history at this college, reads the offer
                (CTC, stipend, location, bond, rounds, job type) and raises warnings before the officer
                confirms: a fee asked from students, a free-mail sender, a repeated job, a bond.

All rules: these decide what the officer is warned about, so they must give the same answer every time.
"""

import re
from collections import Counter
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import mail
from app.agent.registry import tool
from app.models import Company, Job

JOB_WORDS = re.compile(
    r"job description|\bjd\b|campus (drive|placement|recruitment)|pool campus|off[- ]campus|hiring|recruitment|"
    r"eligibility|\bctc\b|\blpa\b|package|vacanc|opening|internship|placement drive",
    re.I,
)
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
    "rule",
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
    seen = set(db.scalars(select(Job.source_ref).where(Job.source_ref.is_not(None))))
    new = [m for m in mails if m.ref not in seen]
    jobs = [m for m in new if len(JOB_WORDS.findall(f"{m.subject}\n{m.text}")) >= 2 and len(m.text.split()) >= 20]
    level = "ok" if jobs else "info"
    return jobs, f"{len(new)} new mails, {len(jobs)} with a job", level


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


@tool(
    "company_intel",
    "Company & job intelligence",
    "rule",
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
    }
    flags = []
    if FEE.search(job.description):
        flags.append("Asks students for a fee or deposit: check with the company before going ahead")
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
    offer = _offer(job.description)
    if offer["bond"]:
        flags.append(f"Bond or service agreement of {offer['bond']}: students should know before registering")
    job.intel = {**offer, "flags": flags, "history": history}
    seen = (
        f"{history['drives']} earlier drives here, {history['verified_offers']} verified offers"
        if past
        else "first drive with this college"
    )
    facts = ", ".join(f"{k} {v}" for k, v in offer.items() if v and k != "rounds") + (
        f", rounds: {', '.join(offer['rounds'])}" if offer["rounds"] else ""
    )
    warn = f"; {len(flags)} warning{'s' if len(flags) != 1 else ''}" if flags else ""
    return job.intel, f"{company.name}: {seen}; {facts}{warn}", "warn" if flags else "ok"
