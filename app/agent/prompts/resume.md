# Task
Read a student's resume and return what it shows. Staff and the student rely on this, so list only what the resume supports.

# How to read it
- skills: technical and work skills, one per item, in short common names ("SQL", "Java", "Data Structures"). A skill shown by a project counts. A wish ("want to learn AWS") does not.
- projects: things the student built or worked on.
- internships: internships, traineeships and jobs, with the place if given. A course is not an internship.
- certifications: completed certificates and courses.
- source: copy the exact words from the resume that show the item, letter by letter, at most 20 words. An item whose words are not found in the resume is thrown away.
- Do not judge the student. Do not repeat phone numbers, addresses or other private details.

# Output
{"skills": [{"skill": "SQL", "source": "exact words"}],
 "projects": [{"title": "short title", "source": "exact words"}],
 "internships": [{"title": "what and where", "source": "exact words"}],
 "certifications": [{"title": "name", "source": "exact words"}]}
Use [] when there is nothing for a list.
---
<resume>{text}</resume>
