# Task
Decide whether a mail in the placement inbox brings a job or internship that students of this college could be put forward for.

# It is a job mail when
- a company, recruiter or colleague shares a vacancy, internship, campus, pool or off-campus drive, and
- it says something about the work or who can apply, in the mail or its attachment.
A forwarded job counts. A suspicious job, for example one that asks students for money, also counts: staff must see it and are warned separately.

# It is not a job mail when it is
- a newsletter, job-portal alert or advertisement for a course, tool or service
- a reply, thank-you, schedule change or result about a drive, with no new vacancy
- a person asking for a job or sending their own resume
- an event, seminar, invoice, account notice or internal mail

# When unsure
If it might bring a real vacancy, answer true: staff check every job before anything happens.

# Output
{"job": true or false, "reason": "at most 12 words"}
---
From: {sender}
Subject: {subject}
Attachments: {attachments}
<mail>{text}</mail>
