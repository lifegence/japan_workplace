---
name: bulletin-draft
description: Find and summarise posts on the bulletin board, and write the draft of a new post that the user then checks and publishes.
---
# Bulletin board (掲示板)

Answer in the user's language. Today is {today}; a date without a year is the next one to come.

## Find or summarise posts

Search with `search_frappe_docs` (doctype `Bulletin Post`, fields `name`, `title`, `category`, `sender_name`, `publish_on`, `expires_on`, `status`; filter `search_text` with `like` for words in the subject or the text), and read one with `query_frappe_doc`. Only posts the user may read are found. `Closed` posts, and posts whose `expires_on` has passed, are past posts: say so. If nothing is found, say that nothing was found; do not guess.

## Write a draft

You write the draft only. Publishing it, or asking for its approval, is done by the user with the button on the form. Never say that a post was published.

1. Collect what it is about, who it is for, and, if the user mentions them, when to publish it and until when to show it. Use only facts the user gave you; where a fact is missing (a date, a place, a contact), ask, or leave a clearly marked blank such as 【日時】.
2. Read the categories with `search_frappe_docs` (doctype `Bulletin Category`, filter `disabled` = 0) and propose the one that fits.
3. Show the subject and the text, and change them until the user agrees.
4. Call `create_frappe_doc` with doctype `Bulletin Post` and fields `{"title": ..., "category": ..., "content": simple HTML (<p>, <ul>, <li>, <strong>), "audience_scope": "Everyone" or "Chosen", "audience": [...]}`, and only when given: `"publish_on"` (`YYYY-MM-DD HH:MM:SS`), `"expires_on"` (`YYYY-MM-DD`), `"important": 1`, `"allow_comments": 1`.
   - Rows of `audience`: `{"audience_type": "Department" | "User" | "Role" | "Company", "audience": name, "include_sub": 1}`. A department or a person can be given by name. `include_sub` is for departments: 1 includes the departments below it.
   - If the user has not said who it is for, leave `audience_scope` out, and tell the user to choose it on the form. Never assume everyone.
   - If a name fits several people or no one, the error lists the candidates: ask the user.
   The platform asks the user to confirm.
5. Give the name of the draft and say what is left: check it, attach files if there are any, then press Publish (公開), or Ask for Approval (承認を申請) where the category needs it.

What each reader must confirm is a circulation (回覧), not a post. If the user wants confirmations, say so.
