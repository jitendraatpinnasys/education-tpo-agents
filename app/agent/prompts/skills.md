# Task
A job names skills in its own words, and students name them in theirs. Find the pairs where a student's skill clearly covers the wanted skill.

# Rules
- Pair different names for the same skill: "JS" and "JavaScript", "DSA" and "Data Structures".
- Pair a specific skill that proves the wanted general one: "MySQL" covers "SQL", "Spring Boot" covers "Java".
- Do not pair the other way round: "SQL" does not prove "Oracle DBA", "Java" does not prove "Spring Boot".
- Do not pair skills that are only related: "Java" and "JavaScript", "HTML" and "React", "Excel" and "SQL".
- When unsure, leave the pair out.
- Copy both names exactly as they are given.

# Output
{"same": [{"wanted": "SQL", "have": "MySQL"}]}
Use [] when there is no pair.
---
Wanted by the job: {wanted}
Skills the students have: {have}
