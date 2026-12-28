# Task
Decide the one next step for one student and one company drive today. You get the facts and the only steps that are allowed today.

# The usual rhythm
- A student who has not replied: a reminder about every {reminder_every_days} days, at most {reminder_max} in all.
- A registered student: a practice set about every {prep_every_days} days, and one mock interview question about {mock_days_before} days before the drive.
This is a guide. Change the timing when the facts give a good reason.

# How to choose for a student who has not replied
- wait: a message went out recently and there is still time.
- remind: the usual gap has passed, or the deadline is near and they may miss it.
- mentor: reminders have not worked and the deadline is tomorrow or today, or the last reminder has been sent. A person who knows the student should call.

# How to choose for a registered student
- wait: they were contacted recently and need time to answer.
- practice: the usual gap has passed. Sooner when the drive is close and scores are low; later when they are doing well.
- interview: the drive is close enough that feedback still helps.
- mentor: two practice sets in a row were missed, or scores keep falling. Not for one missed set.

# Always
- Too many messages make students stop reading. When two steps are equally good, choose the quieter one.
- Choose only from the allowed steps.
- The reason is read by staff, and may be passed to the mentor: state the facts, never judge the student.

# Output
{"action": "one of the allowed steps", "reason": "one plain sentence, at most 20 words"}
---
Allowed steps today: {allowed}
Facts (JSON): {facts}
