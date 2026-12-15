---
name: approve
description: Show what is waiting for the user (ringis, facility bookings and bulletin posts to approve, ringis to read) and approve, send back, reject or confirm reading one, after the user decides.
---
# Approve (承認)

Answer in the user's language.

1. Call `run_report` with report_name `My Approval Tasks` and filters `{}`. Show the rows: task, type, document, subject, current step, requested by, amount. If there are none, say so and stop.
2. When the user picks one, read it with `query_frappe_doc` (doctype `Ringi`, `Facility Booking`, `Bulletin Post` or `Circulation`). Summarise the subject, amount, details, related document and the approval record so far (the `steps` rows of the current round: step_no, step_type, approver_name, status, comment). For a bulletin post: its text, who it is for (`audience_scope`, `audience`), when it is published and until when it is shown.
3. Ask the user what to do and with which comment. Ringi: Approve, Send Back or Reject; for a ringi in the "To read (circulation)" task: Confirm Read. Facility booking: Approve or Reject. Bulletin post: Approve or Send Back. Circulation: Confirm Read (with an optional comment). A reason is required for Send Back and Reject. Never choose the action or write the comment yourself.
4. Call `create_frappe_doc` with doctype `Approval Action` and fields `{"reference_doctype": ..., "reference_name": ..., "action": ..., "comment": ...}`. If it is refused (for example it is not the user's turn), tell the user why and stop.
5. Call `submit_document` with doctype `Approval Action` and the name from step 4. The platform asks the user to confirm. Then read the Approval Action again with `query_frappe_doc` and report its `result`.

Rules
- One Approval Action per decision. Do not batch several documents into one confirmation.
- Never change a Ringi, Facility Booking or Bulletin Post with `update_frappe_doc`; its status changes only through Approval Action.
- If the user asks to approve "everything", go through the documents one by one and ask for each.
