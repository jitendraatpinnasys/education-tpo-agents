"""Sample data for the demo and the tests: 12 final-year students with resumes, a practice bank, and a
sample inbox with three mails (a real job with its description attached as a Word file, a mail that is
not a job, and a job that asks students for a fee). Phone numbers cannot exist (+91 00000 ...).

play_day moves the clock one day: sample students act (register, skip, stay silent, answer practice and
the mock interview), the main agent runs its routine, and after the drive the company's results arrive.
"""

import io
import zipfile
from datetime import date, datetime, time, timedelta
from email.message import EmailMessage
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent import loop
from app.agent import main as main_agent
from app.agent.registry import Run
from app.config import settings
from app.models import AgentRun, Application, Job, Question

MCQ = [
    (
        "Aptitude",
        "A train covers 120 km in 2 hours. Its speed?",
        ["A 40 km/h", "B 60 km/h", "C 80 km/h", "D 120 km/h"],
        "B",
    ),
    ("Aptitude", "Next in the series 2, 6, 12, 20, ?", ["A 28", "B 30", "C 32", "D 24"], "B"),
    ("Aptitude", "20% of 250 is", ["A 25", "B 40", "C 50", "D 60"], "C"),
    ("Aptitude", "If 5 pens cost ₹60, 8 pens cost", ["A ₹80", "B ₹96", "C ₹100", "D ₹108"], "B"),
    ("SQL", "Which clause filters groups?", ["A WHERE", "B HAVING", "C ORDER BY", "D LIMIT"], "B"),
    ("SQL", "Which join keeps all rows of the left table?", ["A INNER", "B LEFT", "C CROSS", "D SELF"], "B"),
    ("SQL", "COUNT(*) counts", ["A non-null values", "B all rows", "C distinct rows", "D columns"], "B"),
    ("Java", "Which keyword makes a class not inheritable?", ["A static", "B final", "C private", "D const"], "B"),
    ("Java", "Default value of an int field?", ["A null", "B 0", "C 1", "D undefined"], "B"),
    ("Python", "len([1, 2, 3]) returns", ["A 2", "B 3", "C 4", "D error"], "B"),
    ("Data Structures", "Which structure is FIFO?", ["A Stack", "B Queue", "C Tree", "D Graph"], "B"),
    ("Data Structures", "Binary search needs the list to be", ["A sorted", "B short", "C linked", "D unique"], "A"),
]
INTERVIEW = [
    ("Communication", "Tell me about a project you are proud of, and what you did in it."),
    ("SQL", "How would you find the second highest salary in a table?"),
]
SKILLSET = {
    "a": "Java, SQL, Data Structures. Project: library system in Java with MySQL (SQL queries).",
    "b": "Python, Machine Learning. Project: price prediction in Python.",
    "c": "HTML, CSS, JavaScript. Built a college fest website.",
    "d": "AutoCAD, MATLAB. Internship at a design firm.",
}
# name, branch, cgpa (None = unknown), active backlogs (None = unknown), language, resume
STUDENTS = [
    ("Priya Sharma", "CSE", 8.1, 0, "Hinglish", "a"),
    ("Arjun Meena", "CSE", 7.2, 0, "Hindi", "b"),
    ("Neha Gupta", "IT", 6.9, 0, "English", "a"),
    ("Kabir Singh", "CSE", 6.4, 1, "Hinglish", "c"),
    ("Sneha Jain", "IT", 7.8, 0, "English", "c"),
    ("Rahul Verma", "ECE", 7.5, 0, "Hinglish", "b"),
    ("Pooja Choudhary", "CSE", None, 0, "Hindi", "a"),
    ("Aman Yadav", "IT", 6.1, 0, "Hinglish", "a"),
    ("Riya Agarwal", "CSE", 8.6, None, "English", "b"),
    ("Vikram Rathore", "ME", 7.0, 0, "Hindi", "d"),
    ("Simran Kaur", "CSE", 7.4, 0, "English", "a"),
    ("Deepak Saini", "IT", 6.7, 0, "Hinglish", "c"),
]
MENTORS = [("Dr. R. K. Mathur", "+910000000090"), ("Prof. S. Bansal", "+910000000091")]


def phone(i: int) -> str:
    return f"+9100000000{i:02d}"  # no Indian mobile starts with 0: these reach nobody


def student_rows() -> list[dict]:
    return [
        {
            "roll": f"P2027{i:03d}",
            "name": name,
            "branch": br,
            "grad_year": "2027",
            "cgpa": "" if cg is None else str(cg),
            "active_backlogs": "" if bl is None else str(bl),
            "language": lang,
            "phone": phone(i),
            "consent": "yes" if i != 12 else "no",
            "mentor_name": MENTORS[i % 2][0],
            "mentor_phone": MENTORS[i % 2][1],
            "resume_text": f"{name}. B.Tech {br}. Skills: {SKILLSET[res]}",
        }
        for i, (name, br, cg, bl, lang, res) in enumerate(STUDENTS, 1)
    ]


def jd_text(today: date) -> str:
    return (
        "Company: Nova Softech Pvt Ltd\nRole: Graduate Engineer Trainee\nLocation: Jaipur\n"
        "CTC: 4.5 LPA\nService agreement of 1 year.\n"
        "Eligible branches: CSE, IT\nMinimum 6.5 CGPA. No active backlogs.\n2027 batch only.\n"
        "Skills: Java, SQL, Data Structures, Communication.\n"
        "Selection: aptitude test, technical interview and HR interview.\n"
        f"Last date to apply: {today + timedelta(days=5):%Y-%m-%d}\n"
        f"Drive date: {today + timedelta(days=10):%Y-%m-%d}\nVenue: Seminar Hall, Block A\n"
    )


def _docx(text: str) -> bytes:
    """A minimal Word file holding the text, so the inbox shows a real attachment."""
    paras = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in text.splitlines())
    body = f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{paras}</w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", body)
    return buf.getvalue()


def sample_mails(today: date) -> list[EmailMessage]:
    def mail(sender: str, subject: str, body: str, ref: str) -> EmailMessage:
        m = EmailMessage()
        m["From"], m["To"], m["Subject"], m["Message-ID"] = sender, "placement@college.example", subject, ref
        m.set_content(body)
        return m

    nova = mail(
        "Neha Kapoor <campus@novasoftech.example>",
        "Campus drive: Graduate Engineer Trainee, 2027 batch",
        "Dear Placement Officer,\nPlease find the job description for our campus recruitment drive attached.\n"
        "Kindly share eligible students by the last date.\nRegards, Campus hiring team",
        f"<nova-{today:%Y%m%d}@novasoftech.example>",
    )
    nova.add_attachment(
        _docx(jd_text(today)),
        maintype="application",
        subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="Nova_Softech_JD.docx",
    )
    seminar = mail(
        "Dean Academics <dean@college.example>",
        "Seminar on Monday",
        "All final-year students should attend the seminar on Monday at 11:00 in the main hall.",
        f"<seminar-{today:%Y%m%d}@college.example>",
    )
    quick = mail(
        "QuickHire Jobs <quickhire.jobs@gmail.com>",
        "Urgent hiring: 50 openings, 6 LPA",
        "Company: QuickHire Solutions\nRole: Software Trainee\nCTC: 6 LPA, hiring 50 freshers through campus drive.\n"
        "Eligibility: any branch, 2027 batch.\nStudents must pay a registration fee of Rs 1500 to confirm their seat.\n"
        f"Drive date: {today + timedelta(days=7):%Y-%m-%d}\n",
        f"<quickhire-{today:%Y%m%d}@gmail.com>",
    )
    return [nova, seminar, quick]


def write_inbox(today: date):
    folder = Path(settings().mail_folder)
    folder.mkdir(parents=True, exist_ok=True)
    for n, m in enumerate(sample_mails(today), 1):
        (folder / f"sample-{n}.eml").write_bytes(bytes(m))


def load_questions(db: Session):
    for skill, text, options, answer in MCQ:
        db.add(Question(skill=skill, kind="mcq", text=text, options=options, answer=answer))
    for skill, text in INTERVIEW:
        db.add(Question(skill=skill, kind="interview", text=text))
    db.commit()


def load(db: Session, now: datetime | None = None, with_mail: bool = True):
    """Questions and students; with_mail also puts the sample mails in the inbox folder and lets the main
    agent read them (each job then waits for the officer)."""
    now = now or datetime.now()
    load_questions(db)
    loop.import_students(db, student_rows(), now)
    if with_mail:
        write_inbox(now.date())
        main_agent.tick(db, now)


# ---------- test mode ----------


def clock(db: Session) -> datetime:
    """Test mode keeps its own date: the latest moment the agent worked."""
    times = [db.scalar(select(func.max(AgentRun.started_at))), db.scalar(select(func.max(Application.last_check_at)))]
    return max((t for t in times if t), default=datetime.now())


def agent_now(db: Session) -> datetime:
    """The agent's time. In test mode days move faster than the wall clock, so staff actions use its clock."""
    return clock(db) if settings().demo_mode else datetime.now()


def _act(db: Session, a: Application, when: datetime):
    """What a sample student does today. Fixed by roll number, so a run can be repeated."""
    n = int(a.student.roll[-2:])
    if a.status == "invited" and n % 3 != 0:  # about one in three never replies
        loop.handle_reply(db, a.student, "No, I will skip this one" if n == 5 else "Haan, register kar do", when)
    elif a.status == "registered" and a.practice_open:
        right = min(len(a.practice_open), 2 + len(a.scores) + n % 2)
        answer = " ".join(f"{i}{'B' if i <= right else 'D'}" for i in range(1, len(a.practice_open) + 1))
        loop.handle_reply(db, a.student, answer, when)
    elif a.status == "registered" and a.interview.get("question") and not a.interview.get("answer"):
        loop.handle_reply(
            db, a.student, "In my library project I designed the database in SQL and wrote the Java code.", when
        )


# What sample students remember of the drive, as they would write it on WhatsApp.
DRIVE_REPLIES = (
    "Aptitude mein train wala sawal tha: a train covers 120 km in 2 hours, find its speed. "
    "Technical round: what is the difference between inner join and left join?\n"
    "HR: tell me about yourself and why do you want to join us?",
    "1. Write a SQL query to find the second highest salary\n"
    "2. What is method overloading in Java?\n"
    "3. HR asked where do you see yourself in 5 years",
)


def _results(db: Session, job: Job, now: datetime) -> int:
    rows = []
    for a in job.applications:
        if a.status != "registered":
            continue
        n = int(a.student.roll[-2:])
        outcome = "offer" if n % 3 == 1 else "rejected" if n % 3 == 2 else "absent"
        rows.append({"roll": a.student.roll, "outcome": outcome, "offer_letter": f"offer-{a.student.roll}.pdf"})
    if rows:
        loop.import_outcomes(db, job, rows, "Test mode", now)
    return len(rows)


def play_day(db: Session) -> dict:
    """Move one day ahead at 11:00: students act, the agent checks, and after a drive the results arrive."""
    now = datetime.combine(clock(db).date() + timedelta(days=1), time(11))
    active = db.scalars(select(Application).where(Application.status.in_(loop.ACTIVE))).all()
    for a in active:
        _act(db, a, now - timedelta(hours=1))
    for a in db.scalars(select(Application).where(Application.questions_asked_at.is_not(None))).all():
        n = int(a.student.roll[-2:])
        loop.handle_reply(db, a.student, DRIVE_REPLIES[n % 2], now - timedelta(hours=2))
    checks = main_agent.tick(db, now)["checks"]
    results = 0
    for job in db.scalars(select(Job).where(Job.status == "confirmed", Job.drive_date < now.date())):
        results += _results(db, job, now)
        job.status = "closed"
    # The clock is the agent's last moment of work, so a quiet day must leave a mark or the next day repeats it.
    Run(db, "Test day", now=now).finish(f"Test mode moved to {now:%d %b}")
    db.commit()
    return {"day": now.date().isoformat(), "checks": checks, "results": results}
