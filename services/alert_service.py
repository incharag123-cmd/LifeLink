"""Automated Donor Call & SMS Alert System with Telephony Provider Callbacks (Exotel / Twilio / Sandbox)."""

from datetime import datetime, timedelta, timezone
import json
import smtplib
import uuid
from email.message import EmailMessage
import requests

from config import Config
from database import get_db_connection, utc_now_iso
from services.blood_logic import get_compatible_donor_groups
from services.geo import haversine_distance_km
from services.validators import format_e164_phone

# Call statuses reported by telephony provider callbacks that trigger SMS fallback
FALLBACK_CALL_STATUSES = {
    "failed",
    "busy",
    "no-answer",
    "no_answer",
    "unreachable",
    "canceled",
    "cancelled",
}


def resolve_telephony_provider() -> str:
    """Determine active telephony provider from environment configuration."""
    mode = Config.TELEPHONY_PROVIDER
    has_exotel = bool(
        Config.EXOTEL_API_KEY
        and Config.EXOTEL_API_TOKEN
        and Config.EXOTEL_ACCOUNT_SID
        and Config.EXOTEL_CALLER_ID
        and Config.EXOTEL_APP_ID
    )
    has_twilio = bool(
        Config.TWILIO_ACCOUNT_SID
        and Config.TWILIO_AUTH_TOKEN
        and Config.TWILIO_FROM_NUMBER
    )

    if mode == "exotel":
        return "exotel" if has_exotel else "sandbox"
    if mode == "twilio":
        return "twilio" if has_twilio else "sandbox"
    if mode == "auto":
        if has_exotel:
            return "exotel"
        if has_twilio:
            return "twilio"
    return "sandbox"


def _build_voice_script(req: dict, donor: dict) -> str:
    """Build spoken IVR prompt for automated emergency blood donation call."""
    return (
        f"Hello {donor['full_name']}. This is an urgent LifeLink emergency blood request. "
        f"A patient at {req['hospital_name']} in {req['city']} urgently needs "
        f"{req['units_required']} units of {req['required_blood_group']} blood. "
        f"Press 1 if you are available to donate. "
        f"Press 2 if you are temporarily unavailable. "
        f"Press 3 if you have donated blood recently."
    )


def _build_sms_message(req: dict, donor: dict) -> str:
    """Build concise SMS alert message for fallback or SMS-only consenting donors."""
    return (
        f"LifeLink URGENT ({req['request_code']}): {req['required_blood_group']} blood needed "
        f"({req['units_required']}u, {req['urgency_level']}) at {req['hospital_name']}, "
        f"{req['location']}, {req['city']}. Contact: {req['contact_number']}. "
        f"Hi {donor['full_name']}, please call hospital if available."
    )


def _build_alert_message(req: dict, donor: dict, match_type: str) -> tuple[str, str]:
    subject = (
        f"[LifeLink URGENT] {req['required_blood_group']} Blood Needed at "
        f"{req['hospital_name']} ({req['city']})"
    )
    body = (
        f"Hello {donor['full_name']},\n"
        f"Emergency Request {req['request_code']} ({req['urgency_level']} Priority) needs "
        f"{req['units_required']} unit(s) of {req['required_blood_group']} blood "
        f"[{match_type} for your {donor['blood_group']} group].\n"
        f"Patient: {req['patient_name']}\n"
        f"Hospital: {req['hospital_name']}, {req['location']}, {req['city']}\n"
        f"Contact: {req['contact_number']}\n"
        f"Details: {req['description']}\n"
        f"Respond via keypad on our voice call or in LifeLink Donor Portal."
    )
    return subject, body


def _send_optional_internet_alert(
    donor: dict, req: dict, subject: str, body: str
) -> tuple[str, bool, str, str]:
    """Send optional web/email notification alongside telephony workflow."""
    if not donor["internet_notify_pref"]:
        return ("internet_opted_out", False, "Internet notification disabled.", "")

    target_webhook = (donor["webhook_url"] or "").strip() or Config.INTERNET_WEBHOOK_URL
    if target_webhook:
        try:
            resp = requests.post(
                target_webhook,
                json={
                    "event": "emergency_blood_alert",
                    "request_code": req["request_code"],
                    "donor_code": donor["donor_code"],
                    "blood_group": req["required_blood_group"],
                    "hospital": req["hospital_name"],
                    "city": req["city"],
                    "subject": subject,
                    "message": body,
                },
                timeout=Config.INTERNET_TIMEOUT_SECONDS,
            )
            if 200 <= resp.status_code < 300:
                return ("internet_webhook", True, "", f"HTTP-{resp.status_code}")
            return ("internet_webhook", False, f"Webhook HTTP {resp.status_code}", "")
        except requests.RequestException as exc:
            return ("internet_webhook", False, f"Webhook error: {exc}", "")

    if Config.SMTP_HOST:
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = Config.SMTP_FROM
            msg["To"] = donor["email"]
            msg.set_content(body)
            with smtplib.SMTP(
                Config.SMTP_HOST, Config.SMTP_PORT, timeout=Config.INTERNET_TIMEOUT_SECONDS
            ) as server:
                if Config.SMTP_USE_TLS:
                    server.starttls()
                if Config.SMTP_USER and Config.SMTP_PASS:
                    server.login(Config.SMTP_USER, Config.SMTP_PASS)
                server.send_message(msg)
            return ("internet_email", True, "", f"SMTP-{uuid.uuid4().hex[:10].upper()}")
        except Exception as exc:
            return ("internet_email", False, f"SMTP error: {exc}", "")

    return ("internet_inapp", True, "", f"WEB-{uuid.uuid4().hex[:10].upper()}")


def _record_sms_outbox(
    conn,
    request_id: int,
    donor_id: int,
    mobile: str,
    message_text: str,
    provider: str,
    provider_status: str,
    delivery_status: str,
    provider_message_id: str,
) -> int:
    now = utc_now_iso()
    cursor = conn.execute(
        """
        INSERT INTO sms_outbox (
            request_id, donor_id, recipient_mobile, message_text,
            provider, provider_status, delivery_status,
            provider_message_id, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            request_id,
            donor_id,
            mobile,
            message_text,
            provider,
            provider_status,
            delivery_status,
            provider_message_id,
            now,
            now,
        ),
    )
    return cursor.lastrowid


def _send_via_authorized_sms(
    conn,
    donor: dict,
    req: dict,
    sms_text: str,
) -> tuple[str, bool, str, str]:
    """Dispatch SMS via Exotel, Twilio, or Sandbox SMS outbox (no duplicate SMS per request/donor)."""
    existing_sms = conn.execute(
        """
        SELECT id, provider, provider_message_id FROM sms_outbox
        WHERE request_id = ? AND donor_id = ? AND delivery_status != 'failed'
        """,
        (req["id"], donor["id"]),
    ).fetchone()
    if existing_sms:
        return (
            existing_sms["provider"],
            True,
            "Duplicate SMS avoided (already dispatched for this request).",
            existing_sms["provider_message_id"],
        )

    provider = resolve_telephony_provider()
    to_e164 = format_e164_phone(donor["mobile"])
    callback_secret = (
        f"?token={Config.TELEPHONY_WEBHOOK_SECRET}"
        if Config.TELEPHONY_WEBHOOK_SECRET
        else ""
    )

    if provider == "exotel":
        # Indian domestic SMS requires an approved DLT entity and content template.
        if not Config.EXOTEL_DLT_ENTITY_ID or not Config.EXOTEL_DLT_TEMPLATE_ID:
            error = "Exotel SMS not sent: configure EXOTEL_DLT_ENTITY_ID and EXOTEL_DLT_TEMPLATE_ID after DLT approval."
            _record_sms_outbox(
                conn, req["id"], donor["id"], to_e164, sms_text,
                "exotel", "failed_missing_dlt", "failed", ""
            )
            return ("exotel", False, error, "")

        url = (
            f"https://{Config.EXOTEL_SUBDOMAIN}/v1/Accounts/"
            f"{Config.EXOTEL_ACCOUNT_SID}/Sms/send.json"
        )
        cb_url = f"{Config.PUBLIC_BASE_URL}/api/telephony/exotel/sms-callback{callback_secret}"
        try:
            resp = requests.post(
                url,
                auth=(Config.EXOTEL_API_KEY, Config.EXOTEL_API_TOKEN),
                data={
                    "From": Config.EXOTEL_SENDER_ID or Config.EXOTEL_CALLER_ID,
                    "To": to_e164,
                    "Body": sms_text,
                    "DltEntityId": Config.EXOTEL_DLT_ENTITY_ID,
                    "DltTemplateId": Config.EXOTEL_DLT_TEMPLATE_ID,
                    "SmsType": Config.EXOTEL_SMS_TYPE,
                    "StatusCallback": cb_url,
                },
                timeout=Config.INTERNET_TIMEOUT_SECONDS,
            )
            if 200 <= resp.status_code < 300:
                sid = f"EXO-SMS-{uuid.uuid4().hex[:10].upper()}"
                try:
                    data = resp.json()
                    sid = str(data.get("SMSMessage", {}).get("Sid") or sid)
                except ValueError:
                    pass
                _record_sms_outbox(
                    conn, req["id"], donor["id"], to_e164, sms_text, "exotel", "queued", "queued", sid
                )
                return ("exotel", True, "", sid)
            _record_sms_outbox(
                conn,
                req["id"],
                donor["id"],
                to_e164,
                sms_text,
                "exotel",
                f"http_{resp.status_code}",
                "failed",
                "",
            )
            return ("exotel", False, f"Exotel SMS HTTP {resp.status_code}", "")
        except requests.RequestException as exc:
            _record_sms_outbox(
                conn, req["id"], donor["id"], to_e164, sms_text, "exotel", "failed", "failed", ""
            )
            return ("exotel", False, f"Exotel SMS error: {exc}", "")

    if provider == "twilio":
        cb_url = f"{Config.PUBLIC_BASE_URL}/api/telephony/twilio/sms-callback{callback_secret}"
        try:
            from twilio.rest import Client

            client = Client(Config.TWILIO_ACCOUNT_SID, Config.TWILIO_AUTH_TOKEN)
            msg = client.messages.create(
                body=sms_text,
                from_=Config.TWILIO_FROM_NUMBER,
                to=to_e164,
                status_callback=cb_url,
            )
            _record_sms_outbox(
                conn,
                req["id"],
                donor["id"],
                to_e164,
                sms_text,
                "twilio",
                msg.status or "queued",
                msg.status or "queued",
                msg.sid or "",
            )
            return ("twilio", True, "", msg.sid or "")
        except Exception as exc:
            _record_sms_outbox(
                conn, req["id"], donor["id"], to_e164, sms_text, "twilio", "failed", "failed", ""
            )
            return ("twilio", False, f"Twilio SMS error: {exc}", "")

    # Local Sandbox Authorized SMS Dispatcher (when no external carrier credentials are configured)
    ref = f"SBX-SMS-{uuid.uuid4().hex[:10].upper()}"
    _record_sms_outbox(
        conn,
        req["id"],
        donor["id"],
        to_e164,
        sms_text,
        "sandbox_sms",
        "sent",
        "delivered",
        ref,
    )
    return ("sandbox_sms", True, "", ref)


def _initiate_voice_call(
    conn, donor: dict, req: dict
) -> tuple[int, str, str, bool, str]:
    """Initiate an automated voice call via Exotel, Twilio, or Sandbox telephony.

    Returns (call_log_id, provider, call_sid, api_accepted, error_message).
    """
    provider = resolve_telephony_provider()
    to_e164 = format_e164_phone(donor["mobile"])
    now = utc_now_iso()

    cursor = conn.execute(
        """
        INSERT INTO call_logs (
            request_id, donor_id, provider, provider_call_sid, to_number,
            call_status, donor_response, sms_fallback_triggered, created_at, updated_at
        ) VALUES (?, ?, ?, '', ?, 'queued', 'Pending', 0, ?, ?)
        """,
        (req["id"], donor["id"], provider, to_e164, now, now),
    )
    call_log_id = cursor.lastrowid
    token_q = (
        f"&token={Config.TELEPHONY_WEBHOOK_SECRET}"
        if Config.TELEPHONY_WEBHOOK_SECRET
        else ""
    )

    if provider == "exotel":
        # Exotel calls the donor first; after they answer, it runs this AppBazaar flow.
        # The flow should contain Greeting -> Hangup (not a Connect-to-Sales applet).
        flow_url = (
            f"http://my.exotel.com/{Config.EXOTEL_ACCOUNT_SID}/"
            f"exoml/start_voice/{Config.EXOTEL_APP_ID}"
        )
        status_cb = (
            f"{Config.PUBLIC_BASE_URL}/api/telephony/exotel/status-callback?call_id={call_log_id}{token_q}"
        )
        api_url = (
            f"https://{Config.EXOTEL_SUBDOMAIN}/v1/Accounts/"
            f"{Config.EXOTEL_ACCOUNT_SID}/Calls/connect.json"
        )
        try:
            resp = requests.post(
                api_url,
                auth=(Config.EXOTEL_API_KEY, Config.EXOTEL_API_TOKEN),
                data={
                    "From": to_e164,
                    "CallerId": Config.EXOTEL_CALLER_ID,
                    "Url": flow_url,
                    "CallType": "trans",
                    "TimeOut": 25,
                    "TimeLimit": 120,
                    "StatusCallback": status_cb,
                },
                timeout=Config.INTERNET_TIMEOUT_SECONDS,
            )
            if 200 <= resp.status_code < 300:
                call_sid = f"EXO-CALL-{call_log_id}-{uuid.uuid4().hex[:6].upper()}"
                try:
                    data = resp.json()
                    call_sid = str(data.get("Call", {}).get("Sid") or call_sid)
                except ValueError:
                    pass
                conn.execute(
                    "UPDATE call_logs SET provider_call_sid = ?, call_status = 'initiated', updated_at = ? WHERE id = ?",
                    (call_sid, utc_now_iso(), call_log_id),
                )
                return (call_log_id, "exotel", call_sid, True, "")

            err = f"Exotel Call API returned HTTP {resp.status_code}"
            conn.execute(
                "UPDATE call_logs SET call_status = 'failed', failure_reason = ?, updated_at = ? WHERE id = ?",
                (err, utc_now_iso(), call_log_id),
            )
            return (call_log_id, "exotel", "", False, err)
        except requests.RequestException as exc:
            err = f"Exotel Call API error: {exc}"
            conn.execute(
                "UPDATE call_logs SET call_status = 'failed', failure_reason = ?, updated_at = ? WHERE id = ?",
                (err, utc_now_iso(), call_log_id),
            )
            return (call_log_id, "exotel", "", False, err)

    if provider == "twilio":
        voice_url = f"{Config.PUBLIC_BASE_URL}/api/telephony/twilio/voice?call_id={call_log_id}{token_q}"
        status_cb = (
            f"{Config.PUBLIC_BASE_URL}/api/telephony/twilio/status-callback?call_id={call_log_id}{token_q}"
        )
        try:
            from twilio.rest import Client

            client = Client(Config.TWILIO_ACCOUNT_SID, Config.TWILIO_AUTH_TOKEN)
            call = client.calls.create(
                to=to_e164,
                from_=Config.TWILIO_FROM_NUMBER,
                url=voice_url,
                status_callback=status_cb,
                status_callback_event=["initiated", "ringing", "answered", "completed"],
            )
            call_sid = call.sid or f"TW-CALL-{call_log_id}"
            conn.execute(
                "UPDATE call_logs SET provider_call_sid = ?, call_status = ?, updated_at = ? WHERE id = ?",
                (call_sid, call.status or "initiated", utc_now_iso(), call_log_id),
            )
            return (call_log_id, "twilio", call_sid, True, "")
        except Exception as exc:
            err = f"Twilio Call error: {exc}"
            conn.execute(
                "UPDATE call_logs SET call_status = 'failed', failure_reason = ?, updated_at = ? WHERE id = ?",
                (err, utc_now_iso(), call_log_id),
            )
            return (call_log_id, "twilio", "", False, err)

    # Sandbox Telephony Mode: creates call_log in 'initiated' state and waits for callback webhook
    call_sid = f"SBX-CALL-{call_log_id}-{uuid.uuid4().hex[:6].upper()}"
    conn.execute(
        "UPDATE call_logs SET provider_call_sid = ?, call_status = 'initiated', updated_at = ? WHERE id = ?",
        (call_sid, utc_now_iso(), call_log_id),
    )
    return (call_log_id, "sandbox", call_sid, True, "")


def _is_duplicate_or_cooldown(conn, request_id: int, donor_id: int) -> str | None:
    """Prevent repeatedly contacting the same donor for the same request or within cooldown window."""
    same_req = conn.execute(
        """
        SELECT id FROM call_logs
        WHERE request_id = ? AND donor_id = ?
          AND call_status NOT IN ('skipped_no_consent', 'skipped_duplicate')
        """,
        (request_id, donor_id),
    ).fetchone()
    if same_req:
        return "Already contacted for this emergency request."

    same_sms = conn.execute(
        "SELECT id FROM sms_outbox WHERE request_id = ? AND donor_id = ?",
        (request_id, donor_id),
    ).fetchone()
    if same_sms:
        return "Already sent SMS for this emergency request."

    cooldown_mins = Config.ALERT_COOLDOWN_MINUTES
    if cooldown_mins > 0:
        cutoff = (
            datetime.now(timezone.utc) - timedelta(minutes=cooldown_mins)
        ).strftime("%Y-%m-%d %H:%M:%S UTC")
        recent_call = conn.execute(
            """
            SELECT id FROM call_logs
            WHERE donor_id = ? AND request_id != ?
              AND created_at >= ?
              AND call_status NOT IN ('skipped_no_consent', 'skipped_duplicate')
            """,
            (donor_id, request_id, cutoff),
        ).fetchone()
        if recent_call:
            return f"Donor contacted within the last {cooldown_mins} minutes (anti-spam cooldown)."

    return None


def find_eligible_donors_for_request(conn, req: dict) -> list[dict]:
    """Find available compatible donors sorted by exact match, distance (if GPS present), and city."""
    compatible_groups = get_compatible_donor_groups(req["required_blood_group"])
    if not compatible_groups:
        return []

    placeholders = ",".join("?" for _ in compatible_groups)
    rows = conn.execute(
        f"""
        SELECT * FROM donors
        WHERE availability_status = 'Available'
          AND blood_group IN ({placeholders})
        ORDER BY
          CASE WHEN LOWER(city) = LOWER(?) THEN 0 ELSE 1 END,
          CASE WHEN blood_group = ? THEN 0 ELSE 1 END,
          created_at ASC
        """,
        (*compatible_groups, req["city"], req["required_blood_group"]),
    ).fetchall()

    req_lat = req.get("latitude")
    req_lng = req.get("longitude")
    has_req_gps = req_lat is not None and req_lng is not None

    results = []
    for row in rows:
        donor = dict(row)
        donor["city_match"] = donor["city"].strip().lower() == req["city"].strip().lower()
        donor["match_type"] = (
            "Exact Match"
            if donor["blood_group"] == req["required_blood_group"]
            else "Compatible Match"
        )
        if has_req_gps and donor.get("latitude") is not None and donor.get("longitude") is not None:
            donor["distance_km"] = haversine_distance_km(
                float(req_lat),
                float(req_lng),
                float(donor["latitude"]),
                float(donor["longitude"]),
            )
        else:
            donor["distance_km"] = None
        results.append(donor)

    # Prioritize same-city or within 50km if GPS available
    if has_req_gps:
        results.sort(
            key=lambda d: (
                0 if d["match_type"] == "Exact Match" else 1,
                d["distance_km"] if d["distance_km"] is not None else 9999.0,
            )
        )
    else:
        same_city = [d for d in results if d["city_match"]]
        if same_city:
            return same_city

    return results


def dispatch_emergency_alerts(
    request_id: int,
    db_path: str | None = None,
    simulate_internet_failure: bool = False,
) -> dict:
    """Identify eligible donors and initiate automated voice calls + consent-aware notifications."""
    conn = get_db_connection(db_path)
    try:
        req_row = conn.execute(
            "SELECT * FROM emergency_requests WHERE id = ?", (request_id,)
        ).fetchone()
        if not req_row:
            raise ValueError(f"Emergency request {request_id} not found.")

        req = dict(req_row)
        eligible_donors = find_eligible_donors_for_request(conn, req)

        summary = {
            "request_code": req["request_code"],
            "telephony_provider": resolve_telephony_provider(),
            "matched_donors": len(eligible_donors),
            "calls_initiated": 0,
            "alerts_delivered": 0,
            "delivered_internet": 0,
            "delivered_sms_fallback": 0,
            "skipped_no_consent": 0,
            "skipped_duplicate": 0,
            "failed": 0,
            "details": [],
        }

        now = utc_now_iso()

        for donor in eligible_donors:
            dup_reason = _is_duplicate_or_cooldown(conn, req["id"], donor["id"])
            if dup_reason:
                summary["skipped_duplicate"] += 1
                summary["details"].append(
                    {
                        "donor_code": donor["donor_code"],
                        "donor_name": donor["full_name"],
                        "blood_group": donor["blood_group"],
                        "match_type": donor["match_type"],
                        "distance_km": donor["distance_km"],
                        "final_status": "skipped_duplicate",
                        "channel": "none",
                        "reason": dup_reason,
                    }
                )
                continue

            # This workflow is strictly call-first: SMS consent alone is not a reason
            # to send a direct SMS when the donor has not consented to calls.
            has_any_notify_consent = bool(donor["alert_consent"] and donor["call_consent"])
            if not has_any_notify_consent:
                conn.execute(
                    """
                    INSERT INTO notification_logs (
                        request_id, donor_id, match_type, city_match, distance_km, consent_verified,
                        primary_channel, internet_status, internet_error, fallback_triggered,
                        sms_channel, sms_status, sms_error, final_status,
                        message_preview, provider_reference, created_at
                    ) VALUES (?, ?, ?, ?, ?, 0, 'none', 'skipped', 'Donor has not granted call/SMS alert consent.', 0,
                              'none', 'not_needed', '', 'skipped_no_consent', ?, '', ?)
                    """,
                    (
                        req["id"],
                        donor["id"],
                        donor["match_type"],
                        1 if donor["city_match"] else 0,
                        donor["distance_km"],
                        "Blocked: No call/SMS notification permission granted by donor.",
                        now,
                    ),
                )
                summary["skipped_no_consent"] += 1
                summary["details"].append(
                    {
                        "donor_code": donor["donor_code"],
                        "donor_name": donor["full_name"],
                        "blood_group": donor["blood_group"],
                        "match_type": donor["match_type"],
                        "distance_km": donor["distance_km"],
                        "final_status": "skipped_no_consent",
                        "channel": "none",
                        "reason": "Notification consent not granted",
                    }
                )
                continue

            subject, body = _build_alert_message(req, donor, donor["match_type"])
            sms_text = _build_sms_message(req, donor)

            # Record portal inbox alert if internet_notify_pref is enabled
            if donor["internet_notify_pref"] and not simulate_internet_failure:
                ch, ok, _, _ = _send_optional_internet_alert(donor, req, subject, body)
                if ok:
                    conn.execute(
                        """
                        INSERT INTO donor_inbox_alerts (
                            donor_id, request_id, title, body, delivery_channel, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (donor["id"], req["id"], subject, body, ch, now),
                    )
                    summary["delivered_internet"] += 1

            # Primary Emergency Telephony Workflow: Automated Voice Call
            if donor["call_consent"]:
                call_id, provider, call_sid, api_ok, call_err = _initiate_voice_call(
                    conn, donor, req
                )
                if api_ok and not simulate_internet_failure:
                    conn.execute(
                        """
                        INSERT INTO notification_logs (
                            request_id, donor_id, match_type, city_match, distance_km, consent_verified,
                            primary_channel, internet_status, internet_error, fallback_triggered,
                            sms_channel, sms_status, sms_error, final_status,
                            message_preview, provider_reference, created_at
                        ) VALUES (?, ?, ?, ?, ?, 1, ?, 'sent', '', 0,
                                  'none', 'awaiting_callback', '', 'call_initiated', ?, ?, ?)
                        """,
                        (
                            req["id"],
                            donor["id"],
                            donor["match_type"],
                            1 if donor["city_match"] else 0,
                            donor["distance_km"],
                            f"voice_{provider}",
                            _build_voice_script(req, donor),
                            call_sid,
                            now,
                        ),
                    )
                    summary["calls_initiated"] += 1
                    summary["alerts_delivered"] += 1
                    summary["details"].append(
                        {
                            "donor_code": donor["donor_code"],
                            "donor_name": donor["full_name"],
                            "blood_group": donor["blood_group"],
                            "match_type": donor["match_type"],
                            "distance_km": donor["distance_km"],
                            "call_id": call_id,
                            "call_sid": call_sid,
                            "final_status": "call_initiated",
                            "channel": f"voice_{provider}",
                            "reference": call_sid,
                        }
                    )
                    continue

                # Immediate API initiation failure (or explicit fallback test) -> trigger SMS fallback if consented
                err_msg = call_err or "Call initiation failed before network answer."
                if simulate_internet_failure:
                    err_msg = "Simulated call failure callback for SMS fallback verification."
                    conn.execute(
                        "UPDATE call_logs SET call_status = 'failed', failure_reason = ?, updated_at = ? WHERE id = ?",
                        (err_msg, utc_now_iso(), call_id),
                    )

                if donor["sms_fallback_consent"]:
                    sms_provider, sms_ok, sms_err, sms_ref = _send_via_authorized_sms(
                        conn, donor, req, sms_text
                    )
                    conn.execute(
                        "UPDATE call_logs SET sms_fallback_triggered = 1, updated_at = ? WHERE id = ?",
                        (utc_now_iso(), call_id),
                    )
                    final_status = "delivered_sms_fallback" if sms_ok else "failed"
                    conn.execute(
                        """
                        INSERT INTO notification_logs (
                            request_id, donor_id, match_type, city_match, distance_km, consent_verified,
                            primary_channel, internet_status, internet_error, fallback_triggered,
                            sms_channel, sms_status, sms_error, final_status,
                            message_preview, provider_reference, created_at
                        ) VALUES (?, ?, ?, ?, ?, 1, ?, 'failed', ?, 1,
                                  ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            req["id"],
                            donor["id"],
                            donor["match_type"],
                            1 if donor["city_match"] else 0,
                            donor["distance_km"],
                            f"voice_{provider}",
                            err_msg,
                            sms_provider,
                            "sent" if sms_ok else "failed",
                            sms_err,
                            final_status,
                            sms_text,
                            sms_ref,
                            now,
                        ),
                    )
                    if sms_ok:
                        summary["delivered_sms_fallback"] += 1
                        summary["alerts_delivered"] += 1
                    else:
                        summary["failed"] += 1
                    summary["details"].append(
                        {
                            "donor_code": donor["donor_code"],
                            "donor_name": donor["full_name"],
                            "blood_group": donor["blood_group"],
                            "match_type": donor["match_type"],
                            "distance_km": donor["distance_km"],
                            "call_id": call_id,
                            "final_status": final_status,
                            "channel": sms_provider,
                            "reason": err_msg,
                            "reference": sms_ref,
                        }
                    )
                else:
                    summary["failed"] += 1
                    conn.execute(
                        """
                        INSERT INTO notification_logs (
                            request_id, donor_id, match_type, city_match, distance_km, consent_verified,
                            primary_channel, internet_status, internet_error, fallback_triggered,
                            sms_channel, sms_status, sms_error, final_status,
                            message_preview, provider_reference, created_at
                        ) VALUES (?, ?, ?, ?, ?, 1, ?, 'failed', ?, 0,
                                  'none', 'skipped_no_consent', 'Donor has not consented to SMS fallback.',
                                  'failed', ?, '', ?)
                        """,
                        (
                            req["id"],
                            donor["id"],
                            donor["match_type"],
                            1 if donor["city_match"] else 0,
                            donor["distance_km"],
                            f"voice_{provider}",
                            err_msg,
                            sms_text,
                            now,
                        ),
                    )
                continue

            # Call-first policy: donors without call consent are never contacted by SMS alone.
            # They are recorded as skipped above; SMS is sent only after a failed call.

        conn.execute(
            """
            UPDATE emergency_requests
            SET matched_donors_count = ?,
                alerts_sent_count = alerts_sent_count + ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                summary["matched_donors"],
                summary["alerts_delivered"],
                utc_now_iso(),
                req["id"],
            ),
        )
        conn.commit()
        return summary
    finally:
        conn.close()


def handle_call_status_callback(
    call_sid: str = "",
    call_id: int | None = None,
    call_status: str = "",
    failure_reason: str = "",
    raw_payload: dict | None = None,
    db_path: str | None = None,
) -> dict:
    """Process telephony provider call status webhook and trigger SMS fallback on failure/busy/unreachable."""
    normalized_status = (call_status or "").strip().lower().replace(" ", "-")
    if not normalized_status:
        raise ValueError("CallStatus is required.")

    conn = get_db_connection(db_path)
    try:
        if call_id is not None:
            call_row = conn.execute(
                "SELECT * FROM call_logs WHERE id = ?", (call_id,)
            ).fetchone()
        else:
            call_row = conn.execute(
                "SELECT * FROM call_logs WHERE provider_call_sid = ?", (call_sid,)
            ).fetchone()

        if not call_row:
            raise LookupError("Matching call log record not found.")

        call_rec = dict(call_row)
        donor = dict(
            conn.execute("SELECT * FROM donors WHERE id = ?", (call_rec["donor_id"],)).fetchone()
        )
        req = dict(
            conn.execute(
                "SELECT * FROM emergency_requests WHERE id = ?", (call_rec["request_id"],)
            ).fetchone()
        )

        now = utc_now_iso()
        payload_json = json.dumps(raw_payload or {}, default=str)
        conn.execute(
            """
            UPDATE call_logs
            SET call_status = ?,
                failure_reason = ?,
                callback_payload = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                normalized_status,
                failure_reason or call_rec["failure_reason"],
                payload_json,
                now,
                call_rec["id"],
            ),
        )

        fallback_triggered = False
        sms_result = None

        if (
            normalized_status in FALLBACK_CALL_STATUSES
            and not call_rec["sms_fallback_triggered"]
        ):
            sms_text = _build_sms_message(req, donor)
            reason = failure_reason or f"Telephony callback reported status '{normalized_status}'."

            if donor["alert_consent"] and donor["sms_fallback_consent"]:
                sms_provider, sms_ok, sms_err, sms_ref = _send_via_authorized_sms(
                    conn, donor, req, sms_text
                )
                fallback_triggered = True
                conn.execute(
                    "UPDATE call_logs SET sms_fallback_triggered = 1, updated_at = ? WHERE id = ?",
                    (now, call_rec["id"]),
                )
                final_status = "delivered_sms_fallback" if sms_ok else "failed"
                conn.execute(
                    """
                    INSERT INTO notification_logs (
                        request_id, donor_id, match_type, city_match, consent_verified,
                        primary_channel, internet_status, internet_error, fallback_triggered,
                        sms_channel, sms_status, sms_error, final_status,
                        message_preview, provider_reference, created_at
                    ) VALUES (?, ?, 'Call Callback Fallback', 1, 1, ?, 'failed', ?, 1,
                              ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        req["id"],
                        donor["id"],
                        f"voice_{call_rec['provider']}",
                        reason,
                        sms_provider,
                        "sent" if sms_ok else "failed",
                        sms_err,
                        final_status,
                        sms_text,
                        sms_ref,
                        now,
                    ),
                )
                sms_result = {
                    "provider": sms_provider,
                    "sent": sms_ok,
                    "reference": sms_ref,
                    "error": sms_err,
                }
            else:
                conn.execute(
                    """
                    INSERT INTO notification_logs (
                        request_id, donor_id, match_type, city_match, consent_verified,
                        primary_channel, internet_status, internet_error, fallback_triggered,
                        sms_channel, sms_status, sms_error, final_status,
                        message_preview, provider_reference, created_at
                    ) VALUES (?, ?, 'Call Callback Fallback', 1, 1, ?, 'failed', ?, 0,
                              'none', 'skipped_no_consent', 'Donor did not grant SMS fallback consent.',
                              'failed', ?, '', ?)
                    """,
                    (
                        req["id"],
                        donor["id"],
                        f"voice_{call_rec['provider']}",
                        reason,
                        sms_text,
                        now,
                    ),
                )
                sms_result = {"sent": False, "reason": "No SMS fallback consent"}

        conn.commit()
        return {
            "call_id": call_rec["id"],
            "call_sid": call_rec["provider_call_sid"],
            "call_status": normalized_status,
            "sms_fallback_triggered": fallback_triggered,
            "sms_result": sms_result,
        }
    finally:
        conn.close()


def handle_dtmf_response(
    call_sid: str = "",
    call_id: int | None = None,
    digits: str = "",
    db_path: str | None = None,
) -> dict:
    """Record donor IVR keypad response (1=Available, 2=Unavailable, 3=Recently Donated)."""
    digit = (digits or "").strip()[:1]
    mapping = {
        "1": "Accepted",
        "2": "Unavailable",
        "3": "Recently Donated",
    }
    donor_response = mapping.get(digit, "No Response")

    conn = get_db_connection(db_path)
    try:
        if call_id is not None:
            call_row = conn.execute(
                "SELECT * FROM call_logs WHERE id = ?", (call_id,)
            ).fetchone()
        else:
            call_row = conn.execute(
                "SELECT * FROM call_logs WHERE provider_call_sid = ?", (call_sid,)
            ).fetchone()

        if not call_row:
            raise LookupError("Matching call log record not found.")

        call_rec = dict(call_row)
        now = utc_now_iso()
        conn.execute(
            """
            UPDATE call_logs
            SET dtmf_digit = ?,
                donor_response = ?,
                call_status = 'completed',
                updated_at = ?
            WHERE id = ?
            """,
            (digit, donor_response, now, call_rec["id"]),
        )

        if digit == "3":
            conn.execute(
                "UPDATE donors SET availability_status = 'Recently Donated', updated_at = ? WHERE id = ?",
                (now, call_rec["donor_id"]),
            )
        elif digit == "2":
            conn.execute(
                "UPDATE donors SET availability_status = 'Temporarily Unavailable', updated_at = ? WHERE id = ?",
                (now, call_rec["donor_id"]),
            )

        # Sync donor_inbox_alerts if an inbox alert exists for this request+donor
        if donor_response in ("Accepted", "Unavailable"):
            conn.execute(
                """
                UPDATE donor_inbox_alerts
                SET donor_response = ?, is_read = 1
                WHERE request_id = ? AND donor_id = ?
                """,
                (donor_response, call_rec["request_id"], call_rec["donor_id"]),
            )

        conn.commit()
        return {
            "call_id": call_rec["id"],
            "dtmf_digit": digit,
            "donor_response": donor_response,
        }
    finally:
        conn.close()


def handle_sms_status_callback(
    message_sid: str,
    delivery_status: str,
    raw_payload: dict | None = None,
    db_path: str | None = None,
) -> dict:
    """Update SMS delivery status from Exotel or Twilio SMS status callback."""
    status = (delivery_status or "").strip().lower()
    if not message_sid or not status:
        raise ValueError("MessageSid and DeliveryStatus are required.")

    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT id FROM sms_outbox WHERE provider_message_id = ?", (message_sid,)
        ).fetchone()
        if not row:
            raise LookupError("Matching SMS outbox record not found.")

        conn.execute(
            """
            UPDATE sms_outbox
            SET delivery_status = ?,
                callback_payload = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (status, json.dumps(raw_payload or {}, default=str), utc_now_iso(), row["id"]),
        )
        conn.commit()
        return {"sms_id": row["id"], "message_sid": message_sid, "delivery_status": status}
    finally:
        conn.close()
