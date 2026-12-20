from __future__ import annotations

import argparse
import json
import os
import re
import traceback
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from email.utils import parseaddr

from src.infrastructure.batch_execution_lock import BatchExecutionLockRepository
from src.infrastructure.batch_user_repository import BatchUserRepository
from src.infrastructure.finance_platform_client import FinancePlatformClient
from src.infrastructure.ingest_store import PostgresIngestStore, decode_gmail_body
from src.infrastructure.gmail_client import GmailClient
from src.infrastructure.google_oauth_client import GoogleOAuthClient, SecretManagerGoogleOAuthClient

DEFAULT_JCB_QUERY = 'subject:"JCBカード／ショッピングご利用のお知らせ" from:jcb.co.jp'
DEFAULT_PROCESSED_LABEL = os.getenv("JCB_GMAIL_LABEL_NAME", "Auto/JCB").strip() or None
DEFAULT_NL_QUERY = 'subject:"ご利用のお知らせ【三井住友カード】" from:statement@vpass.ne.jp'
DEFAULT_NL_DETAIL_QUERY = 'subject:"ご利用明細のお知らせ【三井住友カード】" from:statement@vpass.ne.jp'
DEFAULT_NL_PROCESSED_LABEL = os.getenv("NL_GMAIL_LABEL_NAME", "Auto/NL").strip() or None
DEFAULT_GMAIL_TARGETS = (
    {
        "source": "mail_jcb_notice_v1",
        "query": DEFAULT_JCB_QUERY,
        "label_name": DEFAULT_PROCESSED_LABEL,
    },
    {
        "source": "mail_nl_notice_v1",
        "query": DEFAULT_NL_QUERY,
        "label_name": DEFAULT_NL_PROCESSED_LABEL,
    },
    {
        "source": "mail_nl_notice_v1",
        "query": DEFAULT_NL_DETAIL_QUERY,
        "label_name": DEFAULT_NL_PROCESSED_LABEL,
    },
)


def _boolean_environment(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean")


def _bounded_integer_environment(name: str, default: int, minimum: int, maximum: int) -> int:
    value = int(os.getenv(name, str(default)))
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


class GmailMailboxCheckError(RuntimeError):
    pass


class JcbBatch:
    def __init__(
        self,
        auth_adapter=None,
        finance_platform=None,
        ingest_store=None,
        gmail_service_factory=None,
        gmail_query: str | None = None,
        processed_label_name: str | None = None,
        gmail_targets: list[dict] | None = None,
        dry_run: bool | None = None,
        write_enabled: bool | None = None,
        label_write_enabled: bool | None = None,
        lookback_days: int | None = None,
        projection_sync=None,
        owner_user_id: str | None = None,
        owner_group_id: str | None = None,
        expected_mailbox_email: str | None = None,
    ):
        self.auth_adapter = auth_adapter or GoogleOAuthClient()
        self.finance_platform = finance_platform or FinancePlatformClient()


        self.ingest_store = ingest_store or PostgresIngestStore()
        self.gmail_service_factory = gmail_service_factory or self._build_gmail_service

        self.expected_mailbox_email = expected_mailbox_email
        if gmail_targets is not None:
            self.gmail_targets = gmail_targets
        elif gmail_query is not None or processed_label_name is not None:
            self.gmail_targets = [
                {
                    "source": "mail_jcb_notice_v1",
                    "query": gmail_query or DEFAULT_JCB_QUERY,
                    "label_name": processed_label_name if processed_label_name is not None else DEFAULT_PROCESSED_LABEL,
                }
            ]
        else:
            self.gmail_targets = list(DEFAULT_GMAIL_TARGETS)
        self.dry_run = _boolean_environment("GMAIL_DRY_RUN", True) if dry_run is None else dry_run
        self.write_enabled = (
            _boolean_environment("GMAIL_WRITE_ENABLED", False)
            if write_enabled is None
            else write_enabled
        )
        self.label_write_enabled = (
            _boolean_environment("GMAIL_LABEL_WRITE_ENABLED", False)
            if label_write_enabled is None
            else label_write_enabled
        )
        self.verify_authenticity_in_dry_run = _boolean_environment(
            "GMAIL_VERIFY_AUTHENTICITY_IN_DRY_RUN", False
        )
        self.lookback_days = (
            _bounded_integer_environment("GMAIL_LOOKBACK_DAYS", 7, 1, 31)
            if lookback_days is None
            else lookback_days
        )
        if not 1 <= self.lookback_days <= 31:
            raise ValueError("lookback_days must be between 1 and 31")
        self._active_message_ids: set[str] = set()
        self._projection_sync = projection_sync
        self.owner_user_id = owner_user_id
        self.owner_group_id = owner_group_id

    @property
    def gmail_writes_allowed(self) -> bool:
        return not self.dry_run and self.write_enabled

    @property
    def gmail_label_writes_allowed(self) -> bool:
        return self.gmail_writes_allowed and self.label_write_enabled

    def run_batch_1(self):
        print("Starting Batch 1: Gmail preflight...")
        gmail = self.gmail_service_factory()
        collected = 0
        preflight = []

        for target in self.gmail_targets:
            query = self._guarded_query(target)
            messages = gmail.list_all_messages(query)
            preflight.append((target, messages))

        report = [
            {"source": target["source"], "candidate_count": len(messages)}
            for target, messages in preflight
        ]
        self._active_message_ids = {
            message["id"]
            for _target, messages in preflight
            for message in messages
        }
        if not self.gmail_writes_allowed:
            if self.verify_authenticity_in_dry_run:
                for target, messages in preflight:
                    for message in messages:
                        self._validate_message_authenticity(gmail.get_message(message["id"]), target)
            print(f"Gmail dry-run complete: {report}")
            return report

        print("Gmail preflight passed. Starting body fetch -> raw save...")
        existing_message_ids = self.ingest_store.known_message_ids(self.owner_user_id)
        new_messages = []
        for target, messages in preflight:
            for msg in messages:
                message_id = msg["id"]
                if message_id in existing_message_ids:
                    continue

                detail = gmail.get_message(message_id)
                if self.owner_user_id:
                    self._validate_message_authenticity(detail, target)
                body_data = self._extract_body_data(detail.get("payload", {}))
                if not body_data:
                    continue

                new_messages.append({
                    "message_id": message_id,
                    "body": decode_gmail_body(body_data),
                    "received_at": self.finance_platform.parse_received_at(detail),
                    "source": target["source"],
                    "owner_user_id": self.owner_user_id,


                    "group_id": self.owner_group_id,
                })
                existing_message_ids.add(message_id)
        if new_messages:
            collected = len(self.ingest_store.store_messages(new_messages))

        if collected == 0:
            print("No new messages found.")
            return report

        print("Batch 1 finished.")
        return report

    def run_batch_2(self):
        if not self.gmail_writes_allowed:
            print("Skipping Batch 2: Gmail write mode is not explicitly enabled.")
            return
        print("Starting Batch 2: canonical/classify + Gmail labeling...")
        all_pending = self.ingest_store.pending_messages(self.owner_user_id)
        pending = [
            message for message in all_pending
            if message.get("message_id") in self._active_message_ids
        ]
        projection_backlog = [
            message for message in all_pending
            if message.get("message_id") not in self._active_message_ids


            and message.get("status") == "ingested"
        ]
        if not pending and not projection_backlog:
            print("No pending messages.")
            return

        ready_messages = []
        failures = []
        ingest_state_updates = []
        needs_ingest = [
            message for message in pending
            if message.get("status", "unprocessed") != "ingested"
        ]


        try:
            bodies = self.ingest_store.bodies_for(
                [message["document_id"] for message in needs_ingest if message.get("document_id")]
            )


            canonical_writer = self.ingest_store.canonical_writer(
                owner_user_id=self.owner_user_id,
                group_id=self.owner_group_id,
                document_ids={
                    message["message_id"]: message["document_id"]
                    for message in needs_ingest
                    if message.get("document_id") in bodies
                },
            )
            ingest_outcomes = {
                outcome["key"]: outcome
                for outcome in self.finance_platform.ingest_queued_bodies(
                    [
                        {**message, "body": bodies[message["document_id"]]}
                        for message in needs_ingest
                        if message.get("document_id") in bodies
                    ],
                    canonical_writer,
                    group_id=self.owner_group_id,
                )
            }
        except Exception as exc:
            print(f"Error ingesting the queued Gmail messages: {exc}")
            traceback.print_exc()
            ingest_outcomes = {
                message["message_id"]: {"key": message["message_id"], "error": exc}
                for message in needs_ingest
            }
        for pending_message in pending:
            message_id = pending_message["message_id"]
            status = pending_message.get("status", "unprocessed")
            ingested = status == "ingested"
            try:
                if not ingested:
                    outcome = ingest_outcomes[message_id]
                    if outcome.get("error") is not None:
                        raise outcome["error"]
                    ingest_result = outcome["result"]
                    ingest_state_updates.append({
                        "message_id": message_id,
                        "owner_user_id": self.owner_user_id,
                        "status": "ingested",
                        "ingest_result": ingest_result,
                    })
                    ingested = True
                ready_messages.append({**pending_message, "message_id": message_id})
            except Exception as exc:
                print(f"Error ingesting one Gmail message: {exc}")
                traceback.print_exc()
                fallback_status = "ingested" if ingested else "error"
                ingest_state_updates.append({
                    "message_id": message_id,
                    "owner_user_id": self.owner_user_id,
                    "status": fallback_status,
                    "error_message": str(exc),
                })
                failures.append(exc)


        try:
            self.ingest_store.update_states(ingest_state_updates)
        except Exception as exc:
            print(f"Error recording the ingest states: {exc}")
            traceback.print_exc()
            failures.append(exc)

        projection_messages = [*projection_backlog, *ready_messages]
        if projection_messages:
            try:
                self._sync_gmail_projection([
                    message["message_id"] for message in projection_messages
                ])
            except Exception as exc:
                self.ingest_store.update_states([
                    {
                        "message_id": message["message_id"],
                        "owner_user_id": self.owner_user_id,
                        "status": "ingested",
                        "error_message": str(exc),
                    }
                    for message in projection_messages
                ])
                raise


        gmail = self.gmail_service_factory()

        label_state_updates = []
        for pending_message in ready_messages:
            message_id = pending_message["message_id"]
            try:
                label_name = self._label_name_for_source(pending_message.get("source"))
                if label_name and pending_message.get("gmail_label_name") != label_name:
                    if not self.gmail_label_writes_allowed:
                        label_state_updates.append(
                            {"message_id": message_id, "owner_user_id": self.owner_user_id, "status": "ingested"}
                        )
                        print("Gmail label write is disabled; message remains ingested.")
                        continue
                    gmail.apply_label(message_id, label_name)
                    label_state_updates.append({
                        "message_id": message_id,
                        "owner_user_id": self.owner_user_id,
                        "status": "processed",
                        "label_name": label_name,
                    })
                else:
                    label_state_updates.append({"message_id": message_id, "owner_user_id": self.owner_user_id, "status": "processed"})
                print("Processed one Gmail message.")
            except Exception as exc:
                print(f"Error labeling one Gmail message: {exc}")
                traceback.print_exc()
                label_state_updates.append({
                    "message_id": message_id,
                    "owner_user_id": self.owner_user_id,
                    "status": "ingested",
                    "error_message": str(exc),
                })
                failures.append(exc)

        self.ingest_store.update_states(label_state_updates)

        if failures:
            raise RuntimeError(f"Gmail batch failed for {len(failures)} message(s)")

        print("Batch 2 finished.")

    def _extract_body_data(self, payload):
        mime_type = payload.get("mimeType", "")
        body_data = payload.get("body", {}).get("data")
        if body_data and mime_type == "text/plain":
            return body_data

        for part in payload.get("parts", []):
            found = self._extract_body_data(part)
            if found:
                return found

        return body_data

    def _build_gmail_service(self):


        expected = (self.expected_mailbox_email or "").strip().lower()
        if self.owner_user_id is not None and not expected:
            raise GmailMailboxCheckError(
                f"no mailbox address to check the Gmail token against for user: {self.owner_user_id}"
            )
        creds = self.auth_adapter.get_credentials()
        client = GmailClient(creds)
        if expected:
            try:
                actual = client.mailbox_address()
            except Exception as exc:
                raise GmailMailboxCheckError(
                    f"could not read which mailbox the Gmail token opens for user: {self.owner_user_id}"
                ) from exc
            if actual != expected:

                raise GmailMailboxCheckError(
                    f"the Gmail token opens a mailbox other than users.email for user: {self.owner_user_id}"
                )
        return client

    def _guarded_query(self, target: dict) -> str:
        terms = [target["query"], f"newer_than:{self.lookback_days}d"]
        label_name = target.get("label_name")
        if label_name:
            terms.append(f"-label:{label_name}")
        return " ".join(terms)

    @staticmethod
    def _validate_message_authenticity(detail: dict, target: dict) -> None:
        headers = {
            str(item.get("name", "")).lower(): str(item.get("value", ""))
            for item in detail.get("payload", {}).get("headers", [])
        }
        query = str(target.get("query", ""))
        sender_match = re.search(r"(?:^|\s)from:(?:\S+@)?([A-Za-z0-9.-]+)", query)
        expected_domain = sender_match.group(1).lower() if sender_match else ""
        sender_address = parseaddr(headers.get("from", ""))[1].lower()
        sender_domain = sender_address.rpartition("@")[2]
        auth_results = headers.get("authentication-results", "").lower()
        sender_ok = bool(expected_domain) and (
            sender_domain == expected_domain or sender_domain.endswith(f".{expected_domain}")
        )
        authenticated = (
            "dmarc=pass" in auth_results
            or ("dkim=pass" in auth_results and "spf=pass" in auth_results)
        )
        if not sender_ok or not authenticated:
            raise ValueError("Gmail message authenticity validation failed")

    def _sync_gmail_projection(self, message_ids: list[str]) -> dict:
        if self._projection_sync is not None:
            return self._projection_sync(message_ids)
        from src.infrastructure.household_write_lock import BATCH_WAIT_MS
        from src.infrastructure.postgres import postgres_connection
        from src.modules.payment_flow.paid_months import batch_paid_month_rule
        from src.modules.projection.service import ProjectionSyncService, project_messages
        from src.modules.transactions.repository import PostgresTransactionRepository

        paid_months = batch_paid_month_rule()


        rows = project_messages(
            self.finance_platform, message_ids,
            owner_user_id=self.owner_user_id, owner_group_id=self.owner_group_id,
        )
        with postgres_connection() as connection:
            projected = ProjectionSyncService(
                PostgresTransactionRepository(connection, write_wait_ms=BATCH_WAIT_MS),
                self.finance_platform,
                paid_months=paid_months,
                owner_user_id=self.owner_user_id,
                owner_group_id=self.owner_group_id,
            ).sync_projected(rows)
            self._report_origin_differences(connection)
            return {"projected_count": projected}

    def _report_origin_differences(self, connection) -> None:


        from src.infrastructure.origin_stamp import origin_differences
        try:
            differences = origin_differences(connection.cursor(), self.owner_group_id)
            connection.rollback()
        except Exception as exc:
            connection.rollback()
            print(json.dumps({
                "severity": "ERROR",
                "message": "the reconciliation origins could not be checked",
                "error": type(exc).__name__,
            }))
            return
        if differences:
            print(json.dumps({
                "severity": "ERROR",
                "message": "stored reconciliation origins differ from what the rows derive now",
                "differences": differences,
            }))

    def _label_name_for_source(self, source: str | None) -> str | None:
        for target in self.gmail_targets:
            if target.get("source") == source:
                return target.get("label_name")
        return None


def build_user_batch(
    email: str,
    *,
    user_repository=None,
    oauth_client_factory=SecretManagerGoogleOAuthClient,
    **batch_kwargs,
) -> JcbBatch:
    repository = user_repository or BatchUserRepository()
    user = repository.get_by_email(email)
    auth_adapter = oauth_client_factory(user["gmail_credential_secret_ref"])
    return JcbBatch(
        auth_adapter=auth_adapter,
        gmail_targets=user["gmail_targets"],
        expected_mailbox_email=user.get("email"),
        owner_user_id=user["user_id"],
        owner_group_id=user["group_id"],
        **batch_kwargs,
    )


def parse_batch_user_emails(
    argv: Sequence[str] | None = None,
    *,
    environ: dict[str, str] | None = None,
) -> list[str]:


    environment = os.environ if environ is None else environ
    parser = argparse.ArgumentParser(description="Fetch Gmail messages for configured users")
    parser.add_argument(
        "--email",
        action="append",
        dest="emails",
        help="users.email of the mailbox owner (repeatable; defaults to the BATCH_USER_EMAIL JSON array)",
    )
    args = parser.parse_args(argv)

    if args.emails is not None:
        emails = args.emails
    else:
        raw_emails = environment.get("BATCH_USER_EMAIL", "")
        try:
            emails = json.loads(raw_emails)
        except json.JSONDecodeError:
            parser.error("BATCH_USER_EMAIL must be a JSON array of email addresses")

    if not isinstance(emails, list) or not emails:
        parser.error("--email or a non-empty BATCH_USER_EMAIL JSON array is required")
    if any(not isinstance(email, str) or "@" not in email.strip() for email in emails):
        parser.error("every entry must be an email address")

    normalized_emails = [email.strip().lower() for email in emails]
    if len(normalized_emails) != len(set(normalized_emails)):
        parser.error("duplicate email addresses are not allowed")
    return normalized_emails


def run_user_batch(
    email: str,
    *,
    batch_factory=build_user_batch,
    lock_repository_factory=BatchExecutionLockRepository,
) -> None:


    batch = batch_factory(email)
    with lock_repository_factory().acquire(batch.owner_user_id):
        if not batch.gmail_writes_allowed:
            batch.run_batch_1()
            return


        try:
            batch.run_batch_1()
            batch.run_batch_2()
        except Exception:
            traceback.print_exc()
            raise


def run_user_batches(
    emails: Sequence[str],
    *,
    batch_runner=run_user_batch,
    max_parallel_users: int = 4,
) -> None:
    if max_parallel_users < 1:
        raise ValueError("max_parallel_users must be at least 1")

    failed = set()
    with ThreadPoolExecutor(max_workers=min(len(emails), max_parallel_users)) as executor:
        futures = {executor.submit(batch_runner, email): email for email in emails}
        for future in as_completed(futures):
            email = futures[future]
            try:
                future.result()
            except Exception:
                failed.add(email)

    failed_emails = [email for email in emails if email in failed]
    if failed_emails:
        raise RuntimeError(f"Gmail batch failed for users: {', '.join(failed_emails)}")


def main(argv: Sequence[str] | None = None) -> None:


    from src import export_reconciliation_history

    emails = parse_batch_user_emails(argv)
    mailbox_failure = None
    try:
        run_user_batches(emails)
    except Exception as exc:
        mailbox_failure = exc
    history_failed = export_reconciliation_history.run() != 0
    if mailbox_failure is not None and history_failed:
        raise RuntimeError("mailbox batch failed and the reconciliation history export failed") from mailbox_failure
    if mailbox_failure is not None:
        raise RuntimeError(f"mailbox batch failed: {mailbox_failure}") from mailbox_failure
    if history_failed:
        raise RuntimeError("reconciliation history export failed")


if __name__ == "__main__":
    main()
