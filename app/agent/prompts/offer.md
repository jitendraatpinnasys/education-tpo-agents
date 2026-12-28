# Task
Read what a job offers, and find anything in the text that staff should be warned about before students hear of it.

# Offer facts
- ctc: yearly pay as written ("4.5 LPA"). stipend: monthly internship pay as written.
- location: the place of work, not the drive venue.
- bond: the length of a bond or service agreement ("1 year").
- job_type: "Internship" or "Full-time". An internship that leads to a job is "Internship". A job titled "Trainee" or "Graduate Engineer Trainee" with yearly pay (CTC) is "Full-time".
- rounds: selection rounds in order, in short names ("Aptitude test", "Coding test", "Technical interview", "Group discussion", "HR interview").

# Warnings
Give a warning only when the text itself shows it, and copy the exact words in source:
- fee: students must pay anything, for example registration, training, a deposit, or a kit. "No fee" is not a warning.
- personal_data: asks for Aadhaar, PAN, bank details, a password or an OTP before selection.
- pressure: pushes for a very quick decision or payment, or promises a guaranteed job.
- unclear_pay: pay depends on targets or is held back, or is described in a misleading way.
- other: something else a careful placement officer would want to check first.
Do not warn about a bond, the sender's address or a repeated job: these are checked separately. Most real jobs have no warnings.

# Output
{"ctc": "..." or null, "stipend": "..." or null, "location": "..." or null, "bond": "..." or null,
 "job_type": "Full-time" or "Internship",
 "rounds": ["Aptitude test"],
 "warnings": [{"type": "fee", "detail": "one short sentence for staff", "source": "exact words from the text"}]}
---
<jd>{text}</jd>
