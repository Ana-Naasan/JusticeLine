import os
import sqlite3
from config import twilio_client

TWILIO_FROM = os.getenv("TWILIO_PHONE_NUMBER", "")

_RESOURCES = {
    "en": (
        "JusticeLine Legal Resources:\n"
        "- Juripop (free legal help): juripop.org\n"
        "- Aide juridique (legal aid): 1-800-842-2213\n"
        "- Pro Bono Quebec: probonoquebec.ca"
    ),
    "fr": (
        "Ressources juridiques JusticeLine:\n"
        "- Juripop (aide gratuite): juripop.org\n"
        "- Aide juridique: 1-800-842-2213\n"
        "- Pro Bono Québec: probonoquebec.ca"
    ),
    "ar": (
        "موارد JusticeLine القانونية:\n"
        "- Juripop (مساعدة مجانية): juripop.org\n"
        "- المساعدة القانونية: 1-800-842-2213\n"
        "- Pro Bono Quebec: probonoquebec.ca"
    ),
    "es": (
        "Recursos legales JusticeLine:\n"
        "- Juripop (ayuda legal gratuita): juripop.org\n"
        "- Aide juridique: 1-800-842-2213\n"
        "- Pro Bono Quebec: probonoquebec.ca"
    ),
}


def _body_for_lang(language_code: str) -> str:
    prefix = language_code[:2].lower()
    return _RESOURCES.get(prefix, _RESOURCES["en"])


def send_sms_resources(to_number: str, language_code: str = "en") -> bool:
    if not twilio_client:
        print("[sms] Twilio client not initialized", flush=True)
        return False
    if not TWILIO_FROM:
        print("[sms] TWILIO_PHONE_NUMBER not set", flush=True)
        return False
    if not to_number:
        print("[sms] No caller number available", flush=True)
        return False
    try:
        body = _body_for_lang(language_code)
        msg = twilio_client.messages.create(body=body, from_=TWILIO_FROM, to=to_number)
        print(f"[sms] Sent to {to_number}: SID {msg.sid}", flush=True)
        return True
    except Exception as e:
        print(f"[sms] Error sending to {to_number}: {e}", flush=True)
        return False


def send_once(db_path, operation_id, to_number, language_code, authorized):
    """Submit an SMS at most once per operation id, recording uncertainty safely."""
    try:
        permitted = bool(authorized())
    except Exception:
        permitted = False
    if not permitted:
        return "denied"

    body = _body_for_lang(language_code)
    try:
        connection = sqlite3.connect(db_path, timeout=30, isolation_level=None)
        try:
            connection.execute("PRAGMA busy_timeout = 30000")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS sms_receipts ("
                "operation_id TEXT PRIMARY KEY, to_number TEXT NOT NULL, "
                "body TEXT NOT NULL, status TEXT NOT NULL)"
            )
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT to_number, body, status FROM sms_receipts WHERE operation_id = ?",
                (str(operation_id),),
            ).fetchone()
            if row is not None:
                connection.execute("COMMIT")
                if row[0] != to_number or row[1] != body:
                    return "conflict"
                return row[2] if row[2] in ("sent", "unknown") else "unknown"

            connection.execute(
                "INSERT INTO sms_receipts(operation_id, to_number, body, status) "
                "VALUES (?, ?, ?, 'unknown')",
                (str(operation_id), to_number, body),
            )
            connection.execute("COMMIT")
        finally:
            connection.close()
    except sqlite3.Error:
        return "unknown"

    # The durable unknown receipt is committed before the provider call. If the
    # process stops or the request raises, later callers cannot submit again.
    if not twilio_client or not TWILIO_FROM or not to_number:
        return "unknown"
    try:
        twilio_client.messages.create(body=body, from_=TWILIO_FROM, to=to_number)
    except Exception:
        return "unknown"

    try:
        with sqlite3.connect(db_path, timeout=30) as connection:
            connection.execute("PRAGMA busy_timeout = 30000")
            connection.execute(
                "UPDATE sms_receipts SET status = 'sent' WHERE operation_id = ? "
                "AND to_number = ? AND body = ? AND status = 'unknown'",
                (str(operation_id), to_number, body),
            )
    except sqlite3.Error:
        # Provider accepted the submission, but durable confirmation failed.
        return "unknown"
    return "sent"
