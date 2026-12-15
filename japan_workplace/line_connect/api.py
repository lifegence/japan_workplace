"""Calls to the LINE Messaging API (reply, image content). Replaced in tests."""

import requests

API = "https://api.line.me/v2/bot"
DATA_API = "https://api-data.line.me/v2/bot"
TIMEOUT = 10


def reply(token, access_token, texts):
	if not (token and access_token):
		return
	messages = [{"type": "text", "text": t[:5000]} for t in texts][:5]
	requests.post(
		f"{API}/message/reply",
		json={"replyToken": token, "messages": messages},
		headers={"Authorization": f"Bearer {access_token}"},
		timeout=TIMEOUT,
	).raise_for_status()


def content(message_id, access_token):
	r = requests.get(
		f"{DATA_API}/message/{message_id}/content",
		headers={"Authorization": f"Bearer {access_token}"},
		timeout=30,
	)
	r.raise_for_status()
	return r.content, r.headers.get("Content-Type", "image/jpeg")
