---
name: ringi-apply
description: Draft a ringi (稟議) with the user, show who will approve it, and apply it when the user says so. Also withdraws a ringi the user applied.
---
# Apply a ringi (稟議申請)

Answer in the user's language.

1. Collect from the user: subject (`title`), ringi type (`ringi_type`, one of the Ringi Type records — list them with `search_frappe_docs` on doctype `Ringi Type`), company (`company`), amount (`amount`, 0 if none) and details (`description`). If the ringi is about another document (for example a Purchase Order), also `reference_doctype` and `reference_name`. Ask for anything missing; do not invent amounts or details.
2. Call `run_report` with report_name `Ringi Authority Matrix` and filters `{"ringi_type": ..., "company": ..., "amount": ...}`. Tell the user which route applies (the row with `applies` = 1): its steps and who decides. If no row applies, say that no route template matches and stop.
3. Call `create_frappe_doc` with doctype `Ringi` and the fields from step 1. This creates a draft only. Show the draft name and its contents.
4. Ask whether to apply it now. Only if the user says yes: call `create_frappe_doc` with doctype `Approval Action` and fields `{"reference_doctype": "Ringi", "reference_name": <draft name>, "action": "Apply"}`, then `submit_document` with doctype `Approval Action` and that name. The platform asks the user to confirm.
5. Read the ringi with `query_frappe_doc` and report its status and the approvers of the first step (the `steps` rows of the current round whose status is Pending).

Withdraw: if the user asks to withdraw a ringi they applied, confirm which one, then create an Approval Action with action `Withdraw` for it and submit it in the same way.

Rules
- Never apply or withdraw without the user's explicit request in this conversation.
- Never change a Ringi's status or steps with `update_frappe_doc`.
