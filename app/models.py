"""The six tables. Nothing else is stored.

students      one row per final-year student: eligibility facts, resume profile, language, consent, mentor
companies     one row per company: its names and mail domains; its history is counted from its jobs
jobs          one row per company drive: where it came from, the description, criteria, dates, venue and
              the intelligence read from it (CTC, bond, rounds, warnings)
applications  one row per student and job: eligibility, match, the officer's decision, status, reminders,
              practice, mock interview, outcome and offer verification
questions     the practice bank: multiple-choice questions and interview questions, by skill
agent_runs    every agent run with its steps; this is the activity, the logs, the audit trail and the
              approvals queue
"""

from datetime import date, datetime

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, Json

# Application status, in the order a student moves through a drive.
STATUSES = (
    "suggested",  # eligible or unknown; waiting for the placement officer
    "invited",  # approved and told on WhatsApp
    "registered",
    "declined",
    "attended",
    "absent",
    "shortlisted",
    "rejected",
    "selected",
    "offer",  # an offer letter is on record; offer_verified says whether staff verified it
)


class Student(Base):
    __tablename__ = "students"

    id: Mapped[int] = mapped_column(primary_key=True)
    roll: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    branch: Mapped[str | None] = mapped_column(String(40))
    grad_year: Mapped[int | None]
    cgpa: Mapped[float | None]  # None = unknown, never treated as pass or fail
    active_backlogs: Mapped[int | None]
    language: Mapped[str] = mapped_column(String(20), default="English")  # English | Hindi | Hinglish
    phone: Mapped[str | None] = mapped_column(String(20))
    consent: Mapped[bool] = mapped_column(default=False)  # WhatsApp opt-in for placement messages
    mentor_name: Mapped[str | None] = mapped_column(String(120))
    mentor_phone: Mapped[str | None] = mapped_column(String(20))
    resume_text: Mapped[str | None] = mapped_column(Text)
    skills: Mapped[list] = mapped_column(Json, default=list)  # [{"skill", "source", "verified": False}]
    # {"projects": [...], "internships": [...], "certifications": [...], "completeness": 0-100, "gaps": [...]}
    profile: Mapped[dict] = mapped_column(Json, default=dict)
    last_inbound_at: Mapped[datetime | None]  # last WhatsApp message from the student (24-hour window)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    applications: Mapped[list["Application"]] = relationship(back_populates="student")


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(120), unique=True)  # name without Pvt Ltd, Limited ...
    name: Mapped[str] = mapped_column(String(120))
    domains: Mapped[list] = mapped_column(Json, default=list)  # mail domains it has written from
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    jobs: Mapped[list["Job"]] = relationship(back_populates="company_row")
    questions: Mapped[list["Question"]] = relationship(back_populates="company")


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), index=True)
    source: Mapped[str] = mapped_column(String(10), default="panel")  # mail | panel | api
    source_ref: Mapped[str | None] = mapped_column(String(300), unique=True)  # mail Message-ID: each mail once
    mail_from: Mapped[str | None] = mapped_column(String(200))
    company: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    # {"branches": [...], "min_cgpa": 6.0, "max_backlogs": 0, "grad_year": 2027, "skills": [...]}; None = not given
    criteria: Mapped[dict] = mapped_column(Json, default=dict)
    missing: Mapped[list] = mapped_column(Json, default=list)  # criteria the JD did not state
    deadline: Mapped[date | None]
    drive_date: Mapped[date | None]
    venue: Mapped[str | None] = mapped_column(String(160))
    # {"ctc", "stipend", "location", "bond", "job_type", "rounds": [...], "flags": [...], "history": {...}}
    intel: Mapped[dict] = mapped_column(Json, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)  # draft|confirmed|closed
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    company_row: Mapped[Company | None] = relationship(back_populates="jobs")
    applications: Mapped[list["Application"]] = relationship(back_populates="job")


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("job_id", "student_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    eligible: Mapped[str] = mapped_column(String(10))  # yes | no | unknown
    reasons: Mapped[list] = mapped_column(Json, default=list)  # why, criterion by criterion
    match: Mapped[dict] = mapped_column(Json, default=dict)  # {"score": 0-100, "matched": [...], "missing": [...]}
    decision: Mapped[str] = mapped_column(String(10), default="pending")  # pending | approved | rejected
    decision_note: Mapped[str | None] = mapped_column(String(300))
    decided_by: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default="suggested", index=True)  # one of STATUSES
    reminders: Mapped[int] = mapped_column(default=0)
    practice_open: Mapped[list] = mapped_column(Json, default=list)  # question ids of the practice set sent
    scores: Mapped[list] = mapped_column(Json, default=list)  # practice scores out of 10
    interview: Mapped[dict] = mapped_column(Json, default=dict)  # {"question", "answer", "feedback"}
    outcome_note: Mapped[str | None] = mapped_column(Text)  # employer feedback, when there is any
    offer_evidence: Mapped[str | None] = mapped_column(String(300))  # offer letter file or reference
    offer_verified: Mapped[bool] = mapped_column(default=False)
    verified_by: Mapped[str | None] = mapped_column(String(80))
    mentor_alerted_at: Mapped[datetime | None]
    last_contact_at: Mapped[datetime | None]  # last message the agent sent for this application
    last_check_at: Mapped[datetime | None]
    questions_asked_at: Mapped[datetime | None]  # asked after the drive which questions came; cleared when told

    job: Mapped[Job] = relationship(back_populates="applications")
    student: Mapped[Student] = relationship(back_populates="applications")


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    skill: Mapped[str] = mapped_column(String(60), index=True)  # Aptitude, SQL, Java, Communication ...
    kind: Mapped[str] = mapped_column(String(10), default="mcq")  # mcq | interview | asked
    text: Mapped[str] = mapped_column(Text)
    options: Mapped[list] = mapped_column(Json, default=list)  # mcq: ["A ...", "B ...", ...]
    answer: Mapped[str | None] = mapped_column(String(4))  # mcq: "B"
    # kind "asked": a question a company really asked at a drive here, as students told it afterwards (or staff
    # added it). It belongs to that company and is used first when its next drive is prepared.
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"), index=True)
    round: Mapped[str | None] = mapped_column(String(30))  # aptitude | technical | coding | hr | group discussion
    source: Mapped[str | None] = mapped_column(String(200))  # who told it, after which drive
    asked_on: Mapped[date | None]

    company: Mapped[Company | None] = relationship(back_populates="questions")


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    trigger: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)  # running|done|waiting|failed
    steps: Mapped[list] = mapped_column(Json, default=list)
    pending: Mapped[dict | None] = mapped_column(Json)  # what waits for a person
    summary: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    finished_at: Mapped[datetime | None]

    job: Mapped[Job | None] = relationship()
    application: Mapped[Application | None] = relationship()
