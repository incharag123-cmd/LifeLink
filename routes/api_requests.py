"""Emergency blood request creation, live feed, and request tracking APIs."""

from flask import Blueprint, current_app, jsonify, request
from database import get_db_connection, utc_now_iso
from services.alert_service import dispatch_emergency_alerts
from services.validators import validate_emergency_request_payload

api_requests_bp = Blueprint("api_requests", __name__, url_prefix="/api")


def _db_path() -> str:
    return current_app.config["DATABASE_PATH"]


def _generate_request_code(conn) -> str:
    row = conn.execute(
        "SELECT COALESCE(MAX(id), 0) AS max_id FROM emergency_requests"
    ).fetchone()
    next_num = 1001 + int(row["max_id"])
    return f"LLR-2026-{next_num}"


@api_requests_bp.route("/requests", methods=["POST"])
def create_emergency_request():
    """Save a new emergency blood request and trigger the Automated Call & SMS Alert System."""
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Invalid JSON request body."}), 400

    cleaned, errors = validate_emergency_request_payload(payload)
    if errors:
        return (
            jsonify(
                {
                    "error": "Validation failed. Please review the highlighted fields.",
                    "field_errors": errors,
                }
            ),
            400,
        )

    conn = get_db_connection(_db_path())
    try:
        request_code = _generate_request_code(conn)
        now = utc_now_iso()
        cursor = conn.execute(
            """
            INSERT INTO emergency_requests (
                request_code, patient_name, required_blood_group, hospital_name,
                city, location, latitude, longitude, contact_number, units_required,
                units_fulfilled, urgency_level, description, status,
                matched_donors_count, alerts_sent_count, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, 'Open', 0, 0, ?, ?)
            """,
            (
                request_code,
                cleaned["patient_name"],
                cleaned["required_blood_group"],
                cleaned["hospital_name"],
                cleaned["city"],
                cleaned["location"],
                cleaned["latitude"],
                cleaned["longitude"],
                cleaned["contact_number"],
                cleaned["units_required"],
                cleaned["urgency_level"],
                cleaned["description"],
                now,
                now,
            ),
        )
        conn.commit()
        request_id = cursor.lastrowid
    finally:
        conn.close()

    alert_summary = dispatch_emergency_alerts(
        request_id=request_id, db_path=_db_path()
    )

    conn = get_db_connection(_db_path())
    try:
        saved_req = dict(
            conn.execute(
                "SELECT * FROM emergency_requests WHERE id = ?", (request_id,)
            ).fetchone()
        )
    finally:
        conn.close()

    return (
        jsonify(
            {
                "message": "Emergency blood request submitted and automated donor call/SMS workflow initiated.",
                "request": saved_req,
                "alert_summary": alert_summary,
            }
        ),
        201,
    )


@api_requests_bp.route("/requests/recent", methods=["GET"])
def get_recent_requests():
    """Return recent emergency requests for the public live feed and tracking list."""
    status_filter = (request.args.get("status") or "").strip()
    limit = min(int(request.args.get("limit", 12) or 12), 50)

    conn = get_db_connection(_db_path())
    try:
        if status_filter:
            rows = conn.execute(
                """
                SELECT request_code, patient_name, required_blood_group, hospital_name,
                       city, location, contact_number, units_required, units_fulfilled,
                       urgency_level, description, status, matched_donors_count,
                       alerts_sent_count, created_at, updated_at
                FROM emergency_requests
                WHERE status = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (status_filter, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT request_code, patient_name, required_blood_group, hospital_name,
                       city, location, contact_number, units_required, units_fulfilled,
                       urgency_level, description, status, matched_donors_count,
                       alerts_sent_count, created_at, updated_at
                FROM emergency_requests
                ORDER BY
                    CASE WHEN status IN ('Open', 'In Progress') THEN 0 ELSE 1 END,
                    id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        return jsonify({"requests": [dict(r) for r in rows]})
    finally:
        conn.close()


@api_requests_bp.route("/requests/track/<request_code>", methods=["GET"])
def track_request(request_code: str):
    """Track an emergency request by its unique tracking code."""
    code = (request_code or "").strip().upper()
    if not code:
        return jsonify({"error": "Request code is required."}), 400

    conn = get_db_connection(_db_path())
    try:
        req_row = conn.execute(
            "SELECT * FROM emergency_requests WHERE UPPER(request_code) = ?", (code,)
        ).fetchone()
        if not req_row:
            return jsonify({"error": f"No emergency request found with code '{code}'."}), 404

        req = dict(req_row)

        log_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total_logged,
                SUM(CASE WHEN final_status = 'call_initiated' THEN 1 ELSE 0 END) AS calls_initiated,
                SUM(CASE WHEN final_status = 'delivered_internet' THEN 1 ELSE 0 END) AS internet_delivered,
                SUM(CASE WHEN final_status = 'delivered_sms_fallback' THEN 1 ELSE 0 END) AS sms_fallback_delivered,
                SUM(CASE WHEN final_status = 'skipped_no_consent' THEN 1 ELSE 0 END) AS skipped_no_consent,
                SUM(CASE WHEN final_status = 'failed' THEN 1 ELSE 0 END) AS failed
            FROM notification_logs
            WHERE request_id = ?
            """,
            (req["id"],),
        ).fetchone()

        call_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total_calls,
                SUM(CASE WHEN call_status IN ('completed', 'answered') THEN 1 ELSE 0 END) AS completed_calls,
                SUM(CASE WHEN call_status IN ('failed', 'busy', 'no-answer', 'unreachable', 'canceled') THEN 1 ELSE 0 END) AS failed_calls,
                SUM(CASE WHEN donor_response = 'Accepted' THEN 1 ELSE 0 END) AS accepted_calls,
                SUM(CASE WHEN donor_response = 'Unavailable' THEN 1 ELSE 0 END) AS unavailable_calls,
                SUM(CASE WHEN donor_response = 'Recently Donated' THEN 1 ELSE 0 END) AS donated_recently_calls
            FROM call_logs
            WHERE request_id = ?
            """,
            (req["id"],),
        ).fetchone()

        donor_responses = conn.execute(
            """
            SELECT
                SUM(CASE WHEN donor_response = 'Accepted' THEN 1 ELSE 0 END) AS accepted_count,
                SUM(CASE WHEN donor_response = 'Unavailable' THEN 1 ELSE 0 END) AS declined_count,
                SUM(CASE WHEN donor_response = 'Pending' THEN 1 ELSE 0 END) AS pending_count
            FROM donor_inbox_alerts
            WHERE request_id = ?
            """,
            (req["id"],),
        ).fetchone()

        accepted_total = max(
            call_stats["accepted_calls"] or 0,
            donor_responses["accepted_count"] or 0,
        )

        return jsonify(
            {
                "request": req,
                "notification_breakdown": {
                    "total_logged": log_stats["total_logged"] or 0,
                    "calls_initiated": call_stats["total_calls"] or 0,
                    "completed_calls": call_stats["completed_calls"] or 0,
                    "failed_calls": call_stats["failed_calls"] or 0,
                    "internet_delivered": log_stats["internet_delivered"] or 0,
                    "sms_fallback_delivered": log_stats["sms_fallback_delivered"] or 0,
                    "skipped_no_consent": log_stats["skipped_no_consent"] or 0,
                    "failed": log_stats["failed"] or 0,
                },
                "donor_responses": {
                    "accepted": accepted_total,
                    "unavailable": max(
                        call_stats["unavailable_calls"] or 0,
                        donor_responses["declined_count"] or 0,
                    ),
                    "recently_donated": call_stats["donated_recently_calls"] or 0,
                    "pending": donor_responses["pending_count"] or 0,
                },
            }
        )
    finally:
        conn.close()
