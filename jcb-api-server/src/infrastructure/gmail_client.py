from __future__ import annotations

from googleapiclient.discovery import build


class GmailClient:
    def __init__(self, creds):
        self.service = build("gmail", "v1", credentials=creds)

    def mailbox_address(self) -> str:
        profile = self.service.users().getProfile(userId="me").execute()
        return str(profile.get("emailAddress") or "").strip().lower()

    def list_messages(self, query: str, max_results: int | None = None):
        if max_results is not None:
            return self.list_message_page(query, max_results=max_results).get("messages", [])
        return self.list_all_messages(query)

    def list_all_messages(self, query: str, *, page_size: int = 500) -> list[dict]:
        messages: list[dict] = []
        page_token = None
        while True:
            page = self.list_message_page(query, max_results=page_size, page_token=page_token)
            messages.extend(page.get("messages", []))
            page_token = page.get("nextPageToken")
            if not page_token:
                return messages

    def list_message_page(self, query: str, max_results: int | None = None, page_token: str | None = None):
        kwargs = {"userId": "me", "q": query}
        if max_results is not None:
            kwargs["maxResults"] = max_results
        if page_token is not None:
            kwargs["pageToken"] = page_token
        return self.service.users().messages().list(**kwargs).execute()

    def get_message(self, message_id: str):
        return self.service.users().messages().get(userId="me", id=message_id).execute()

    def ensure_label(self, label_name: str) -> str:
        labels = self.service.users().labels().list(userId="me").execute().get("labels", [])
        for label in labels:
            if label.get("name") == label_name:
                return label["id"]
        created = self.service.users().labels().create(
            userId="me",
            body={
                "name": label_name,
                "labelListVisibility": "labelShow",
                "messageListVisibility": "show",
            },
        ).execute()
        return created["id"]

    def apply_label(self, message_id: str, label_name: str) -> None:
        label_id = self.ensure_label(label_name)
        self.service.users().messages().modify(
            userId="me",
            id=message_id,
            body={"addLabelIds": [label_id]},
        ).execute()
