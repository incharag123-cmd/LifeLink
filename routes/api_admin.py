"""Admin authentication, analytics summary, and management APIs."""

from functools import wraps
import sqlite3
from flask import Blueprint, current_app, jsonify, request, session
from werkzeug.security import check_password_hash
from database import get_db_connection, utc_now_iso
from services.alert_service import (
    dispatch_emergency_alerts,
    handle_call_status_callback,
    handle_dtmf_response,
    resolve_telephony_provider,
)
from services.blood_logic import BLOOD_GROUPS
from services.validators import (
    parse_bool,
    validate_donor_payload,
    validate_request_status_update,
)

api_admin_bp = Blueprint("api_admin", __name__, url_prefix="/api/admin")


def _db_path() -> str:
    return current_app.config["DATABASE_PATH"]


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin_id"):
            return jsonify({"error": "Admin authentication required."}), 401
        return fn(*args, **kwargs)

    return wrapper


@api_admin_bp.route("/session", methods=["GET"])
def admin_session_status():
    return jsonify(
        {
            "authenticated": bool(session.get("admin_id")),
            "username": session.get("admin_username"),
        }
    )


@api_admin_bp.route("/login", methods=["POST"])
def admin_login():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))

    if not username or not password:
        return jsonify({"error": "Username and password are required."}), 400

    conn = get_db_connection(_db_path())
    try:
        admin = conn.execute(
            "SELECT * FROM admins WHERE username = ?", (username,)
        ).fetchone()
        if not admin or not check_password_hash(admin["password_hash"], password):
            return jsonify({"error": "Invalid admin username or password."}), 401

        session["admin_id"] = admin["id"]
        session["admin_username"] = admin["username"]
        return jsonify(
            {
                "message": "Signed in to LifeLink Admin Dashboard.",
                "username": admin["username"],
            }
        )
    finally:
        conn.close()


@api_admin_bp.route("/logout", methods=["POST"])
def admin_logout():
    session.pop("admin_id", None)
    session.pop("admin_username", None)
    return jsonify({"message": "Signed out successfully."})


@api_admin_bp.route("/summary", methods=["GET"])
@admin_required
def admin_summary():
    """Return full Admin Dashboard KPIs: donors, blood group counts, active requests, calls, SMS, and donor responses."""
    conn = get_db_connection(_db_path())
    try:
        total_donors = conn.execute("SELECT COUNT(*) FROM donors").fetchone()[0]
        available_donors = conn.execute(
            "SELECT COUNT(*) FROM donors WHERE availability_status = 'Available'"
        ).fetchone()[0]
        active_requests = conn.execute(
            "SELECT COUNT(*) FROM emergency_requests WHERE status IN ('Open', 'In Progress')"
        ).fetchone()[0]
        total_requests = conn.execute(
            "SELECT COUNT(*) FROM emergency_requests"
        ).fetchone()[0]

        bg_rows = conn.execute(
            """
            SELECT blood_group,
                   COUNT(*) AS total,
                   SUM(CASE WHEN availability_status = 'Available' THEN 1 ELSE 0 END) AS available
            FROM donors
            GROUP BY blood_group
            """
        ).fetchall()
        bg_map = {
            r["blood_group"]: {"total": r["total"], "available": r["available"]}
            for r in bg_rows
        }
        blood_group_counts = [
            {
                "blood_group": bg,
                "total": bg_map.get(bg, {}).get("total", 0),
                "available": bg_map.get(bg, {}).get("available", 0),
            }
            for bg in BLOOD_GROUPS
        ]

        call_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total_calls,
                SUM(CASE WHEN call_status IN ('completed', 'answered') THEN 1 ELSE 0 END) AS successful_calls,
                SUM(CASE WHEN call_status IN ('failed', 'busy', 'no-answer', 'unreachable', 'canceled') THEN 1 ELSE 0 END) AS failed_calls,
                SUM(CASE WHEN donor_response = 'Accepted' THEN 1 ELSE 0 END) AS accepted_responses,
                SUM(CASE WHEN donor_response = 'Unavailable' THEN 1 ELSE 0 END) AS unavailable_responses,
                SUM(CASE WHEN donor_response = 'Recently Donated' THEN 1 ELSE 0 END) AS recently_donated_responses,
                SUM(CASE WHEN donor_response = 'Pending' THEN 1 ELSE 0 END) AS pending_responses
            FROM call_logs
            """
        ).fetchone()

        sms_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total_sms,
                SUM(CASE WHEN delivery_status IN ('sent', 'delivered', 'queued') THEN 1 ELSE 0 END) AS active_sms,
                SUM(CASE WHEN delivery_status = 'failed' THEN 1 ELSE 0 END) AS failed_sms
            FROM sms_outbox
            """
        ).fetchone()

        return jsonify(
            {
                "telephony_provider": resolve_telephony_provider(),
                "total_donors": total_donors,
                "available_donors": available_donors,
                "active_requests": active_requests,
                "total_requests": total_requests,
                "blood_group_counts": blood_group_counts,
                "calls": {
                    "total": call_stats["total_calls"] or 0,
                    "successful": call_stats["successful_calls"] or 0,
                    "failed": call_stats["failed_calls"] or 0,
                },
                "sms": {
                    "total": sms_stats["total_sms"] or 0,
                    "delivered_or_sent": sms_stats["active_sms"] or 0,
                    "failed": sms_stats["failed_sms"] or 0,
                },
                "donor_responses": {
                    "accepted": call_stats["accepted_responses"] or 0,
                    "unavailable": call_stats["unavailable_responses"] or 0,
                    "recently_donated": call_stats["recently_donated_responses"] or 0,
                    "pending": call_stats["pending_responses"] or 0,
                },
            }
        )
    finally:
        conn.close()


@api_admin_bp.route("/donors", methods=["GET"])
@admin_required
def admin_list_donors():
    search = (request.args.get("q") or "").strip()
    blood_group = (request.args.get("blood_group") or "").strip().upper()
    availability = (request.args.get("availability") or "").strip()

    clauses = []
    params: list = []

    if search:
        clauses.append(
            "(LOWER(full_name) LIKE LOWER(?) OR LOWER(city) LIKE LOWER(?) OR LOWER(area) LIKE LOWER(?) OR UPPER(donor_code) LIKE UPPER(?) OR mobile LIKE ?)"
        )
        like = f"%{search}%"
        params.extend([like, like, like, like, like])
    if blood_group:
        clauses.append("blood_group = ?")
        params.append(blood_group)
    if availability:
        clauses.append("availability_status = ?")
        params.append(availability)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    conn = get_db_connection(_db_path())
    try:
        rows = conn.execute(
            f"SELECT * FROM donors {where_sql} ORDER BY id DESC", params
        ).fetchall()
        return jsonify({"donors": [dict(r) for r in rows]})
    finally:
        conn.close()


@api_admin_bp.route("/donors/<int:donor_id>", methods=["PATCH"])
@admin_required
def admin_update_donor(donor_id: int):
    payload = request.get_json(silent=True) or {}
    cleaned, errors = validate_donor_payload(payload, partial=True)
    if errors:
        return jsonify({"error": "Validation failed.", "field_errors": errors}), 400

    if "is_verified" in payload:
        cleaned["is_verified"] = 1 if parse_bool(payload.get("is_verified"), True) else 0

    if not cleaned:
        return jsonify({"error": "No valid fields to update."}), 400

    conn = get_db_connection(_db_path())
    try:
        existing = conn.execute(
            "SELECT id FROM donors WHERE id = ?", (donor_id,)
        ).fetchone()
        if not existing:
            return jsonify({"error": "Donor not found."}), 404

        set_parts = [f"{k} = ?" for k in cleaned]
        set_parts.append("updated_at = ?")
        values = list(cleaned.values()) + [utc_now_iso(), donor_id]

        conn.execute(
            f"UPDATE donors SET {', '.join(set_parts)} WHERE id = ?", values
        )
        conn.commit()
        updated = dict(
            conn.execute("SELECT * FROM donors WHERE id = ?", (donor_id,)).fetchone()
        )
        return jsonify({"message": "Donor updated.", "donor": updated})
    except sqlite3.IntegrityError:
        return jsonify({"error": "Email or phone conflicts with another donor."}), 409
    finally:
        conn.close()


@api_admin_bp.route("/donors/<int:donor_id>", methods=["DELETE"])
@admin_required
def admin_delete_donor(donor_id: int):
    conn = get_db_connection(_db_path())
    try:
        cursor = conn.execute("DELETE FROM donors WHERE id = ?", (donor_id,))
        conn.commit()
        if cursor.rowcount == 0:
            return jsonify({"error": "Donor not found."}), 404
        return jsonify({"message": "Donor record deleted."})
    finally:
        conn.close()


@api_admin_bp.route("/requests", methods=["GET"])
@admin_required
def admin_list_requests():
    status_filter = (request.args.get("status") or "").strip()
    conn = get_db_connection(_db_path())
    try:
        if status_filter:
            rows = conn.execute(
                "SELECT * FROM emergency_requests WHERE status = ? ORDER BY id DESC",
                (status_filter,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM emergency_requests ORDER BY id DESC"
            ).fetchall()
        return jsonify({"requests": [dict(r) for r in rows]})
    finally:
        conn.close()


@api_admin_bp.route("/requests/<int:request_id>", methods=["PATCH"])
@admin_required
def admin_update_request(request_id: int):
    payload = request.get_json(silent=True) or {}
    cleaned, errors = validate_request_status_update(payload)
    if errors:
        return jsonify({"error": "Validation failed.", "field_errors": errors}), 400
    if not cleaned:
        return jsonify({"error": "No valid update fields provided."}), 400

    conn = get_db_connection(_db_path())
    try:
        existing = conn.execute(
            "SELECT * FROM emergency_requests WHERE id = ?", (request_id,)
        ).fetchone()
        if not existing:
            return jsonify({"error": "Emergency request not found."}), 404

        set_parts = [f"{k} = ?" for k in cleaned]
        set_parts.append("updated_at = ?")
        values = list(cleaned.values()) + [utc_now_iso(), request_id]

        conn.execute(
            f"UPDATE emergency_requests SET {', '.join(set_parts)} WHERE id = ?",
            values,
        )
        conn.commit()
        updated = dict(
            conn.execute(
                "SELECT * FROM emergency_requests WHERE id = ?", (request_id,)
            ).fetchone()
        )
        return jsonify({"message": "Emergency request updated.", "request": updated})
    finally:
        conn.close()


@api_admin_bp.route("/requests/<int:request_id>/re-alert", methods=["POST"])
@admin_required
def admin_realert_request(request_id: int):
    payload = request.get_json(silent=True) or {}
    simulate_failure = parse_bool(payload.get("simulate_internet_failure"), False)

    try:
        summary = dispatch_emergency_alerts(
            request_id=request_id,
            db_path=_db_path(),
            simulate_internet_failure=simulate_failure,
        )
        return jsonify(
            {
                "message": "Automated alert workflow completed.",
                "alert_summary": summary,
            }
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@api_admin_bp.route("/requests/<int:request_id>", methods=["DELETE"])
@admin_required
def admin_delete_request(request_id: int):
    conn = get_db_connection(_db_path())
    try:
        cursor = conn.execute(
            "DELETE FROM emergency_requests WHERE id = ?", (request_id,)
        )
        conn.commit()
        if cursor.rowcount == 0:
            return jsonify({"error": "Emergency request not found."}), 404
        return jsonify({"message": "Emergency request deleted."})
    finally:
        conn.close()


@api_admin_bp.route("/notifications", methods=["GET"])
@admin_required
def admin_list_notifications():
    conn = get_db_connection(_db_path())
    try:
        calls = conn.execute(
            """
            SELECT c.*, r.request_code, r.required_blood_group, r.hospital_name,
                   d.donor_code, d.full_name AS donor_name, d.blood_group AS donor_blood_group
            FROM call_logs c
            JOIN emergency_requests r ON r.id = c.request_id
            JOIN donors d ON d.id = c.donor_id
            ORDER BY c.id DESC
            LIMIT 100
            """
        ).fetchall()

        logs = conn.execute(
            """
            SELECT nl.*, r.request_code, r.required_blood_group, r.hospital_name,
                   d.donor_code, d.full_name AS donor_name, d.blood_group AS donor_blood_group,
                   d.city AS donor_city
            FROM notification_logs nl
            JOIN emergency_requests r ON r.id = nl.request_id
            JOIN donors d ON d.id = nl.donor_id
            ORDER BY nl.id DESC
            LIMIT 100
            """
        ).fetchall()

        sms_rows = conn.execute(
            """
            SELECT s.*, r.request_code, d.donor_code, d.full_name AS donor_name
            FROM sms_outbox s
            JOIN emergency_requests r ON r.id = s.request_id
            JOIN donors d ON d.id = s.donor_id
            ORDER BY s.id DESC
            LIMIT 50
            """
        ).fetchall()

        return jsonify(
            {
                "call_logs": [dict(c) for c in calls],
                "notification_logs": [dict(r) for r in logs],
                "sms_outbox": [dict(s) for s in sms_rows],
            }
        )
    finally:
        conn.close()


@api_admin_bp.route("/calls/<int:call_id>/simulate-callback", methods=["POST"])
@admin_required
def admin_simulate_call_callback(call_id: int):
    """Trigger a telephony status callback or keypad DTMF response from Admin Console."""
    payload = request.get_json(silent=True) or {}
    call_status = str(payload.get("call_status", "")).strip()
    digits = str(payload.get("digits", "")).strip()

    try:
        if digits:
            res = handle_dtmf_response(
                call_id=call_id, digits=digits, db_path=_db_path()
            )
            return jsonify({"message": f"Keypad response '{res['donor_response']}' recorded.", "result": res})
        if call_status:
            res = handle_call_status_callback(
                call_id=call_id,
                call_status=call_status,
                failure_reason=str(payload.get("failure_reason", "")),
                raw_payload=payload,
                db_path=_db_path(),
            )
            return jsonify({"message": f"Call status '{call_status}' callback processed.", "result": res})
        return jsonify({"error": "Provide call_status or digits."}), 400
    except (ValueError, LookupError) as exc:
        return jsonify({"error": str(exc)}), 404
