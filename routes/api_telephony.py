"""Telephony provider endpoints (Twilio & Exotel IVR Voice XML, DTMF gather, and status callbacks)."""

from xml.sax.saxutils import escape as xml_escape
from flask import Blueprint, Response, current_app, jsonify, request
from config import Config
from database import get_db_connection
from services.alert_service import (
    _build_voice_script,
    handle_call_status_callback,
    handle_dtmf_response,
    handle_sms_status_callback,
)

api_telephony_bp = Blueprint("api_telephony", __name__, url_prefix="/api/telephony")


def _db_path() -> str:
    return current_app.config["DATABASE_PATH"]


def _verify_webhook_token() -> bool:
    """Verify optional shared webhook secret token if TELEPHONY_WEBHOOK_SECRET is configured."""
    secret = Config.TELEPHONY_WEBHOOK_SECRET
    if not secret:
        return True
    provided = (
        request.args.get("token")
        or request.headers.get("X-LifeLink-Webhook-Token")
        or ""
    ).strip()
    return provided == secret


def _render_ivr_xml(gather_action_url: str, prompt_text: str) -> Response:
    safe_url = xml_escape(gather_action_url)
    safe_prompt = xml_escape(prompt_text)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f'  <Gather action="{safe_url}" method="POST" numDigits="1" timeout="10">\n'
        f'    <Say voice="alice">{safe_prompt}</Say>\n'
        "  </Gather>\n"
        '  <Say voice="alice">We did not receive a keypad response. Please check your SMS for hospital contact details. Goodbye.</Say>\n'
        "</Response>"
    )
    return Response(xml, mimetype="application/xml")


@api_telephony_bp.route("/<provider>/voice", methods=["GET", "POST"])
def telephony_voice_xml(provider: str):
    """Return TwiML / Exotel XML playing the emergency blood request and keypad options."""
    if not _verify_webhook_token():
        return jsonify({"error": "Invalid webhook token."}), 403

    call_id = request.args.get("call_id", type=int)
    call_sid = (request.values.get("CallSid") or "").strip()

    conn = get_db_connection(_db_path())
    try:
        if call_id:
            call_row = conn.execute(
                "SELECT * FROM call_logs WHERE id = ?", (call_id,)
            ).fetchone()
        else:
            call_row = conn.execute(
                "SELECT * FROM call_logs WHERE provider_call_sid = ?", (call_sid,)
            ).fetchone()

        if not call_row:
            return Response(
                '<?xml version="1.0" encoding="UTF-8"?><Response><Say>Invalid emergency call reference.</Say></Response>',
                mimetype="application/xml",
            )

        donor = dict(
            conn.execute("SELECT * FROM donors WHERE id = ?", (call_row["donor_id"],)).fetchone()
        )
        req = dict(
            conn.execute(
                "SELECT * FROM emergency_requests WHERE id = ?", (call_row["request_id"],)
            ).fetchone()
        )
    finally:
        conn.close()

    prompt = _build_voice_script(req, donor)
    token_q = (
        f"&token={Config.TELEPHONY_WEBHOOK_SECRET}"
        if Config.TELEPHONY_WEBHOOK_SECRET
        else ""
    )
    gather_url = (
        f"{Config.PUBLIC_BASE_URL}/api/telephony/{provider}/gather?call_id={call_row['id']}{token_q}"
    )
    return _render_ivr_xml(gather_url, prompt)


@api_telephony_bp.route("/<provider>/gather", methods=["GET", "POST"])
def telephony_dtmf_gather(provider: str):
    """Receive keypad response (1=Available, 2=Unavailable, 3=Recently Donated) from Twilio/Exotel."""
    if not _verify_webhook_token():
        return jsonify({"error": "Invalid webhook token."}), 403

    call_id = request.args.get("call_id", type=int)
    call_sid = (request.values.get("CallSid") or "").strip()
    digits = (
        request.values.get("DigitsPressed")
        or request.values.get("digits")
        or request.values.get("Digits")
        or ""
    ).strip().strip('"')

    try:
        res = handle_dtmf_response(
            call_sid=call_sid, call_id=call_id, digits=digits, db_path=_db_path()
        )
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404

    if digits == "1":
        msg = "Thank you for confirming your availability. Please contact the hospital listed in your SMS alert."
    elif digits == "2":
        msg = "Thank you. Your status has been marked temporarily unavailable."
    elif digits == "3":
        msg = "Thank you. We have updated your profile to recently donated."
    else:
        msg = "Invalid selection recorded. Thank you."

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<Response><Say>{xml_escape(msg)}</Say><Hangup/></Response>"
    )
    if request.is_json:
        return jsonify(res)
    return Response(xml, mimetype="application/xml")


@api_telephony_bp.route("/<provider>/status-callback", methods=["POST"])
@api_telephony_bp.route("/status-callback", methods=["POST"])
def telephony_call_status_callback(provider: str = "generic"):
    """Receive asynchronous call status callbacks from Exotel or Twilio and trigger SMS fallback."""
    if not _verify_webhook_token():
        return jsonify({"error": "Invalid webhook token."}), 403

    payload = request.get_json(silent=True) or request.form.to_dict() or {}
    call_id = request.args.get("call_id", type=int) or payload.get("call_id")
    if call_id is not None:
        try:
            call_id = int(call_id)
        except (TypeError, ValueError):
            call_id = None

    call_sid = str(
        payload.get("CallSid") or payload.get("Sid") or payload.get("call_sid") or ""
    ).strip()
    call_status = str(
        payload.get("CallStatus")
        or payload.get("Status")
        or payload.get("status")
        or ""
    ).strip()
    failure_reason = str(
        payload.get("ErrorMessage")
        or payload.get("Reason")
        or payload.get("failure_reason")
        or ""
    ).strip()

    try:
        result = handle_call_status_callback(
            call_sid=call_sid,
            call_id=call_id,
            call_status=call_status,
            failure_reason=failure_reason,
            raw_payload=payload,
            db_path=_db_path(),
        )
        return jsonify(result)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404


@api_telephony_bp.route("/<provider>/sms-callback", methods=["POST"])
@api_telephony_bp.route("/sms-callback", methods=["POST"])
def telephony_sms_status_callback(provider: str = "generic"):
    """Receive SMS delivery status callbacks from Exotel or Twilio."""
    if not _verify_webhook_token():
        return jsonify({"error": "Invalid webhook token."}), 403

    payload = request.get_json(silent=True) or request.form.to_dict() or {}
    message_sid = str(
        payload.get("MessageSid")
        or payload.get("SmsSid")
        or payload.get("Sid")
        or payload.get("message_sid")
        or ""
    ).strip()
    delivery_status = str(
        payload.get("MessageStatus")
        or payload.get("SmsStatus")
        or payload.get("Status")
        or payload.get("delivery_status")
        or ""
    ).strip()

    try:
        result = handle_sms_status_callback(
            message_sid=message_sid,
            delivery_status=delivery_status,
            raw_payload=payload,
            db_path=_db_path(),
        )
        return jsonify(result)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
