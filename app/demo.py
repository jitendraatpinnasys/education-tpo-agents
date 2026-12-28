"""Sample data for the demo and the tests: 12 final-year students with resumes, a practice bank, and a
job description. Phone numbers are fake (+91 99000 000xx).

play_day moves the clock one day: sample students act (register, skip, stay silent, answer practice and
the mock interview), the agent runs its daily checks, and after the drive the company's results arrive.
"""

from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent import loop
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
MENTORS = [("Dr. R. K. Mathur", "+919900000090"), ("Prof. S. Bansal", "+919900000091")]


def phone(i: int) -> str:
    return f"+9199000000{i:02d}"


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
        "Company: Nova Softech\nRole: Graduate Engineer Trainee\n"
        "Eligible branches: CSE, IT\nMinimum 6.5 CGPA. No active backlogs.\n2027 batch only.\n"
        "Skills: Java, SQL, Data Structures, Communication.\n"
        f"Last date to apply: {today + timedelta(days=5):%Y-%m-%d}\n"
        f"Drive date: {today + timedelta(days=10):%Y-%m-%d}\nVenue: Seminar Hall, Block A\n"
    )


def load_questions(db: Session):
    for skill, text, options, answer in MCQ:
        db.add(Question(skill=skill, kind="mcq", text=text, options=options, answer=answer))
    for skill, text in INTERVIEW:
        db.add(Question(skill=skill, kind="interview", text=text))
    db.commit()


def load(db: Session, now: datetime | None = None, with_job: bool = True):
    """Questions and students; with_job also posts the sample job description (it waits for the officer)."""
    load_questions(db)
    loop.import_students(db, student_rows(), now)
    if with_job:
        loop.new_job(db, jd_text((now or datetime.now()).date()), {}, now)


# ---------- test mode ----------


def _clock(db: Session) -> datetime:
    """Test mode keeps its own date: the latest moment the agent worked."""
    times = [db.scalar(select(func.max(AgentRun.started_at))), db.scalar(select(func.max(Application.last_check_at)))]
    return max((t for t in times if t), default=datetime.now())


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
    now = datetime.combine(_clock(db).date() + timedelta(days=1), time(11))
    active = db.scalars(select(Application).where(Application.status.in_(loop.ACTIVE))).all()
    for a in active:
        _act(db, a, now - timedelta(hours=1))
    checks = sum(loop.daily_check(db, a, now) is not None for a in loop.due_applications(db, now))
    results = 0
    for job in db.scalars(select(Job).where(Job.status == "confirmed", Job.drive_date < now.date())):
        results += _results(db, job, now)
        job.status = "closed"
    db.commit()
    return {"day": now.date().isoformat(), "checks": checks, "results": results}
