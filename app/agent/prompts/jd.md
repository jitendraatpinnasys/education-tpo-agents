# Task
Read a job description that a company sent to the placement cell and return its facts. Students are checked against these values, so a wrong value shuts out or lets in the wrong students.

# How to read each field
- company: the company that is hiring, not the consultant or person who forwarded the mail.
- role: the job title.
- branches: only branches the text names. Use the short forms CSE, IT, ECE, EE, ME, CE when they fit, otherwise the name as written. "Any branch" or "all branches" means [].
- min_cgpa: the minimum on a 10-point scale. If only a percentage is given, use null: do not convert it. A 10th or 12th standard rule is not the CGPA rule.
- max_backlogs: how many active backlogs are allowed. "No active backlogs" is 0. A rule only about past, cleared backlogs is null.
- grad_year: the passing-out year or batch. If several are given, use null.
- skills: skills asked for, in short common names ("SQL", "Java", "Communication"). Add "Aptitude" when there is an aptitude test. Leave out perks and duties.
- deadline: the last date to apply. drive_date: the date of the drive or first test. If the text gives a day without a year, or only "next Monday", use null.
- venue: the place of the drive, not the place of work.
- sources: for branches, min_cgpa, max_backlogs and grad_year, copy the exact words from the text, letter by letter. A value whose words are not found in the text is thrown away.

# Output
{"company": "..." or null,
 "role": "..." or null,
 "branches": ["CSE", "IT"],
 "min_cgpa": 6.5 or null,
 "max_backlogs": 0 or null,
 "grad_year": 2027 or null,
 "skills": ["SQL", "Java"],
 "deadline": "YYYY-MM-DD" or null,
 "drive_date": "YYYY-MM-DD" or null,
 "venue": "..." or null,
 "sources": {"branches": "...", "min_cgpa": "...", "max_backlogs": "...", "grad_year": "..."}}
---
<jd>{text}</jd>
