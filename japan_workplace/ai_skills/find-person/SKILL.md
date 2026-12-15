---
name: find-person
description: Look up a colleague in the employee directory — extension number, department, work mobile, company e-mail, superior — or list who is in a department.
---
# Find a person (社員名簿)

Answer in the user's language.

Call `run_report` with report_name `Employee Directory` and filters:

- `search`: words from the name, the kana, a department, the extension number or the e-mail address. Every word has to match.
- `department`: the name of a department, to list its people. `include_sub` 1 (default) includes the departments below it.

Rules:

- Answer only with what the report returns. An empty column is "not registered". The directory leaves out private numbers and addresses and everything else personnel keeps: when the user asks for those, say that the directory does not hold them. Do not look the person up in Employee or any other document.
- When several people match, list them with their departments and ask which one is meant.
- When no one matches, try once with the family name only. Then say that no one was found. Someone may be missing from the directory on purpose.
- People in "Concurrent Posts" hold a second post in that department; say so.
- To see what the person is doing or to arrange a meeting, the user can type `/schedule-meeting`.
