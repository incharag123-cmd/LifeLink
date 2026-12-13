"""Donor registration, GPS-based search, statistics, and self-service portal APIs."""

import sqlite3
from flask import Blueprint, current_app, jsonify, request
from database import get_db_connection, utc_now_iso
from services.blood_logic import (
    BLOOD_GROUPS,
    get_compatible_donor_groups,
    mask_email,
    mask_mobile,
)
from services.geo import haversine_distance_km, obfuscate_coordinates
from services.validators import normalize_phone, validate_donor_payload

api_donors_bp = Blueprint("api_donors", __name__, url_prefix="/api")

ALLOWED_RADII_KM = (5.0, 10.0, 25.0, 50.0)


def _db_path() -> str:
    return current_app.config["DATABASE_PATH"]


def _generate_donor_code(conn) -> str:
    row = conn.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM donors").fetchone()
    next_num = 1001 + int(row["max_id"])
    return f"LLD-{next_num}"


@api_donors_bp.route("/stats", methods=["GET"])
def get_stats():
    """Return live registry statistics for the Home page and widgets."""
    conn = get_db_connection(_db_path())
    try:
        total_donors = conn.execute("SELECT COUNT(*) FROM donors").fetchone()[0]
        available_donors = conn.execute(
            "SELECT COUNT(*) FROM donors WHERE availability_status = 'Available'"
        ).fetchone()[0]
        total_requests = conn.execute(
            "SELECT COUNT(*) FROM emergency_requests"
        ).fetchone()[0]
        active_requests = conn.execute(
            "SELECT COUNT(*) FROM emergency_requests WHERE status IN ('Open', 'In Progress')"
        ).fetchone()[0]
        fulfilled_requests = conn.execute(
            "SELECT COUNT(*) FROM emergency_requests WHERE status = 'Fulfilled'"
        ).fetchone()[0]
        successful_calls = conn.execute(
            "SELECT COUNT(*) FROM call_logs WHERE call_status IN ('completed', 'answered')"
        ).fetchone()[0]
        sms_sent = conn.execute(
            "SELECT COUNT(*) FROM sms_outbox WHERE delivery_status != 'failed'"
        ).fetchone()[0]
        alerts_delivered = conn.execute(
            """
            SELECT COUNT(*) FROM notification_logs
            WHERE final_status IN ('call_initiated', 'delivered_internet', 'delivered_sms_fallback')
            """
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
            row["blood_group"]: {
                "total": row["total"],
                "available": row["available"],
            }
            for row in bg_rows
        }
        blood_group_breakdown = [
            {
                "blood_group": bg,
                "total": bg_map.get(bg, {}).get("total", 0),
                "available": bg_map.get(bg, {}).get("available", 0),
            }
            for bg in BLOOD_GROUPS
        ]

        city_rows = conn.execute(
            "SELECT DISTINCT city FROM donors ORDER BY LOWER(city) ASC"
        ).fetchall()
        cities = [r["city"] for r in city_rows]

        return jsonify(
            {
                "total_donors": total_donors,
                "available_donors": available_donors,
                "unavailable_donors": total_donors - available_donors,
                "total_requests": total_requests,
                "active_requests": active_requests,
                "fulfilled_requests": fulfilled_requests,
                "successful_calls": successful_calls,
                "sms_sent": sms_sent,
                "alerts_delivered": alerts_delivered,
                "blood_group_breakdown": blood_group_breakdown,
                "cities": cities,
            }
        )
    finally:
        conn.close()


@api_donors_bp.route("/donors", methods=["POST"])
def register_donor():
    """Register a new community blood donor with GPS location and notification consent."""
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Invalid JSON request body."}), 400

    cleaned, errors = validate_donor_payload(payload, partial=False)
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
        dup_mobile = conn.execute(
            "SELECT id FROM donors WHERE mobile = ?", (cleaned["mobile"],)
        ).fetchone()
        if dup_mobile:
            return (
                jsonify(
                    {
                        "error": "A donor with this phone number is already registered.",
                        "field_errors": {
                            "mobile": "Phone number already exists in LifeLink registry."
                        },
                    }
                ),
                409,
            )

        dup_email = conn.execute(
            "SELECT id FROM donors WHERE LOWER(email) = LOWER(?)", (cleaned["email"],)
        ).fetchone()
        if dup_email:
            return (
                jsonify(
                    {
                        "error": "A donor with this email address is already registered.",
                        "field_errors": {
                            "email": "Email address already exists in LifeLink registry."
                        },
                    }
                ),
                409,
            )

        donor_code = _generate_donor_code(conn)
        now = utc_now_iso()

        cursor = conn.execute(
            """
            INSERT INTO donors (
                donor_code, full_name, age, age_eligibility_confirmed, blood_group,
                mobile, email, city, area, location, latitude, longitude,
                availability_status, contact_consent, location_share_consent,
                alert_consent, call_consent, internet_notify_pref,
                sms_fallback_consent, webhook_url, is_verified,
                last_donated_date, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                donor_code,
                cleaned["full_name"],
                cleaned["age"],
                cleaned["age_eligibility_confirmed"],
                cleaned["blood_group"],
                cleaned["mobile"],
                cleaned["email"],
                cleaned["city"],
                cleaned["area"],
                cleaned["location"],
                cleaned["latitude"],
                cleaned["longitude"],
                cleaned["availability_status"],
                cleaned["contact_consent"],
                cleaned["location_share_consent"],
                cleaned["alert_consent"],
                cleaned["call_consent"],
                cleaned["internet_notify_pref"],
                cleaned["sms_fallback_consent"],
                cleaned["webhook_url"],
                cleaned["last_donated_date"],
                now,
                now,
            ),
        )
        conn.commit()
        donor = dict(
            conn.execute(
                "SELECT * FROM donors WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        )
        return (
            jsonify(
                {
                    "message": "Donor registered successfully.",
                    "donor": {
                        "id": donor["id"],
                        "donor_code": donor["donor_code"],
                        "full_name": donor["full_name"],
                        "age": donor["age"],
                        "age_eligibility_confirmed": bool(donor["age_eligibility_confirmed"]),
                        "blood_group": donor["blood_group"],
                        "city": donor["city"],
                        "area": donor["area"],
                        "has_gps": donor["latitude"] is not None and donor["longitude"] is not None,
                        "availability_status": donor["availability_status"],
                        "location_share_consent": bool(donor["location_share_consent"]),
                        "call_consent": bool(donor["call_consent"]),
                        "alert_consent": bool(donor["alert_consent"]),
                        "sms_fallback_consent": bool(donor["sms_fallback_consent"]),
                        "created_at": donor["created_at"],
                    },
                }
            ),
            201,
        )
    except sqlite3.IntegrityError:
        return jsonify({"error": "Duplicate phone or email detected."}), 409
    finally:
        conn.close()


@api_donors_bp.route("/donors", methods=["GET"])
def search_donors():
    """Location-based donor finder: filters by blood group, city, availability, and GPS radius.

    Privacy guarantee: NEVER exposes exact home coordinates, exact street address, or personal phone/email publicly.
    """
    blood_group = (request.args.get("blood_group") or "").strip().upper()
    city = (request.args.get("city") or "").strip()
    availability = (request.args.get("availability") or "").strip()
    include_compatible = (
        (request.args.get("include_compatible") or "false").strip().lower() == "true"
    )
    raw_lat = request.args.get("lat")
    raw_lng = request.args.get("lng")
    raw_radius = request.args.get("radius_km")

    if blood_group and blood_group not in BLOOD_GROUPS:
        return jsonify({"error": "Invalid blood group filter."}), 400

    search_lat = None
    search_lng = None
    radius_km = None

    if raw_lat is not None and raw_lng is not None and raw_lat != "" and raw_lng != "":
        try:
            search_lat = float(raw_lat)
            search_lng = float(raw_lng)
            if not (-90 <= search_lat <= 90 and -180 <= search_lng <= 180):
                return jsonify({"error": "Invalid search GPS coordinates."}), 400
        except ValueError:
            return jsonify({"error": "GPS coordinates must be numeric."}), 400

    if raw_radius is not None and raw_radius != "":
        try:
            radius_km = float(raw_radius)
            if radius_km not in ALLOWED_RADII_KM and radius_km <= 0:
                return jsonify({"error": "Invalid search radius."}), 400
        except ValueError:
            return jsonify({"error": "Radius must be numeric."}), 400

    clauses = []
    params: list = []

    if blood_group:
        if include_compatible:
            compat_groups = get_compatible_donor_groups(blood_group)
            placeholders = ",".join("?" for _ in compat_groups)
            clauses.append(f"blood_group IN ({placeholders})")
            params.extend(compat_groups)
        else:
            clauses.append("blood_group = ?")
            params.append(blood_group)

    if city:
        clauses.append("LOWER(city) LIKE LOWER(?)")
        params.append(f"%{city}%")

    if availability:
        clauses.append("availability_status = ?")
        params.append(availability)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order_sql = """
        ORDER BY
            CASE WHEN availability_status = 'Available' THEN 0 ELSE 1 END,
            created_at DESC
    """

    conn = get_db_connection(_db_path())
    try:
        rows = conn.execute(
            f"SELECT * FROM donors {where_sql} {order_sql}", params
        ).fetchall()

        donors_out = []
        for row in rows:
            d = dict(row)
            has_gps = d.get("latitude") is not None and d.get("longitude") is not None
            distance_km = None

            if search_lat is not None and search_lng is not None:
                if has_gps:
                    distance_km = haversine_distance_km(
                        search_lat,
                        search_lng,
                        float(d["latitude"]),
                        float(d["longitude"]),
                    )
                    if radius_km is not None and distance_km > radius_km:
                        continue
                elif radius_km is not None:
                    # Exclude donors without GPS coordinates when filtering strictly by km radius
                    continue

            match_label = "Exact Match"
            if blood_group and d["blood_group"] != blood_group:
                match_label = "Compatible Match"

            # Only share approximate/obfuscated map coordinates if donor consented
            approx_lat, approx_lng = (None, None)
            if has_gps and d.get("location_share_consent", 1):
                approx_lat, approx_lng = obfuscate_coordinates(
                    float(d["latitude"]), float(d["longitude"]), d["donor_code"]
                )

            donors_out.append(
                {
                    "donor_code": d["donor_code"],
                    "full_name": d["full_name"],
                    "age": d["age"],
                    "blood_group": d["blood_group"],
                    "city": d["city"],
                    "area": d.get("area") or d.get("location") or "",
                    "availability_status": d["availability_status"],
                    "is_verified": bool(d["is_verified"]),
                    "location_share_consent": bool(d.get("location_share_consent", 1)),
                    "alert_consent": bool(d["alert_consent"]),
                    "call_consent": bool(d.get("call_consent", 1)),
                    "match_label": match_label if blood_group else None,
                    "distance_km": round(distance_km, 1) if distance_km is not None else None,
                    "approx_lat": approx_lat,
                    "approx_lng": approx_lng,
                    # Strict privacy protection: never expose personal phone/email/exact address publicly
                    "mobile": mask_mobile(d["mobile"]),
                    "email": mask_email(d["email"]),
                    "contact_note": (
                        "Personal phone and exact home address are protected. "
                        "Submit an Emergency Blood Request to initiate automated calls/SMS to matching donors."
                    ),
                }
            )

        if search_lat is not None and search_lng is not None:
            donors_out.sort(
                key=lambda item: (
                    0 if item["match_label"] == "Exact Match" else 1,
                    item["distance_km"] if item["distance_km"] is not None else 9999.0,
                )
            )

        return jsonify({"count": len(donors_out), "donors": donors_out})
    finally:
        conn.close()


@api_donors_bp.route("/donors/lookup", methods=["POST"])
def donor_self_lookup():
    """Verify a donor by (donor_code or email) + phone to manage availability & view alerts."""
    payload = request.get_json(silent=True) or {}
    identifier = str(payload.get("identifier", "")).strip()
    mobile = normalize_phone(str(payload.get("mobile", "")))

    if not identifier or not mobile:
        return (
            jsonify(
                {"error": "Please provide both your Donor ID/Email and registered Phone Number."}
            ),
            400,
        )

    conn = get_db_connection(_db_path())
    try:
        donor_row = conn.execute(
            """
            SELECT * FROM donors
            WHERE (UPPER(donor_code) = UPPER(?) OR LOWER(email) = LOWER(?))
              AND mobile = ?
            """,
            (identifier, identifier, mobile),
        ).fetchone()

        if not donor_row:
            return (
                jsonify(
                    {
                        "error": "No matching donor record found for the provided credentials."
                    }
                ),
                404,
            )

        donor = dict(donor_row)
        alerts = conn.execute(
            """
            SELECT a.*, r.request_code, r.required_blood_group, r.hospital_name,
                   r.city, r.urgency_level, r.status AS request_status
            FROM donor_inbox_alerts a
            JOIN emergency_requests r ON r.id = a.request_id
            WHERE a.donor_id = ?
            ORDER BY a.created_at DESC
            LIMIT 20
            """,
            (donor["id"],),
        ).fetchall()

        calls = conn.execute(
            """
            SELECT c.id, c.provider, c.call_status, c.dtmf_digit, c.donor_response,
                   c.sms_fallback_triggered, c.created_at,
                   r.request_code, r.hospital_name, r.required_blood_group
            FROM call_logs c
            JOIN emergency_requests r ON r.id = c.request_id
            WHERE c.donor_id = ?
            ORDER BY c.created_at DESC
            LIMIT 20
            """,
            (donor["id"],),
        ).fetchall()

        return jsonify(
            {
                "donor": {
                    "donor_code": donor["donor_code"],
                    "full_name": donor["full_name"],
                    "age": donor["age"],
                    "blood_group": donor["blood_group"],
                    "mobile": donor["mobile"],
                    "email": donor["email"],
                    "city": donor["city"],
                    "area": donor.get("area") or donor["location"],
                    "latitude": donor.get("latitude"),
                    "longitude": donor.get("longitude"),
                    "availability_status": donor["availability_status"],
                    "location_share_consent": bool(donor.get("location_share_consent", 1)),
                    "call_consent": bool(donor.get("call_consent", 1)),
                    "alert_consent": bool(donor["alert_consent"]),
                    "internet_notify_pref": bool(donor["internet_notify_pref"]),
                    "sms_fallback_consent": bool(donor["sms_fallback_consent"]),
                    "webhook_url": donor["webhook_url"],
                    "last_donated_date": donor["last_donated_date"],
                },
                "alerts": [dict(a) for a in alerts],
                "calls": [dict(c) for c in calls],
            }
        )
    finally:
        conn.close()


@api_donors_bp.route("/donors/self-update", methods=["PATCH"])
def donor_self_update():
    """Allow a verified donor to update availability status, GPS location, and notification consent."""
    payload = request.get_json(silent=True) or {}
    donor_code = str(payload.get("donor_code", "")).strip()
    mobile = normalize_phone(str(payload.get("verify_mobile", "")))

    if not donor_code or not mobile:
        return jsonify({"error": "Verification donor_code and phone are required."}), 400

    allowed_fields = {
        k: payload[k]
        for k in (
            "availability_status",
            "city",
            "area",
            "location",
            "latitude",
            "longitude",
            "last_donated_date",
            "location_share_consent",
            "call_consent",
            "alert_consent",
            "internet_notify_pref",
            "sms_fallback_consent",
            "webhook_url",
        )
        if k in payload
    }
    if not allowed_fields:
        return jsonify({"error": "No updatable fields provided."}), 400

    cleaned, errors = validate_donor_payload(allowed_fields, partial=True)
    if errors:
        return jsonify({"error": "Validation failed.", "field_errors": errors}), 400

    conn = get_db_connection(_db_path())
    try:
        donor_row = conn.execute(
            "SELECT * FROM donors WHERE UPPER(donor_code) = UPPER(?) AND mobile = ?",
            (donor_code, mobile),
        ).fetchone()
        if not donor_row:
            return jsonify({"error": "Donor verification failed."}), 404

        set_parts = [f"{col} = ?" for col in cleaned]
        values = list(cleaned.values())
        set_parts.append("updated_at = ?")
        values.append(utc_now_iso())
        values.append(donor_row["id"])

        conn.execute(
            f"UPDATE donors SET {', '.join(set_parts)} WHERE id = ?",
            values,
        )
        conn.commit()
        updated = dict(
            conn.execute("SELECT * FROM donors WHERE id = ?", (donor_row["id"],)).fetchone()
        )
        return jsonify(
            {
                "message": "Your donor availability and preferences have been updated.",
                "donor": {
                    "donor_code": updated["donor_code"],
                    "availability_status": updated["availability_status"],
                    "city": updated["city"],
                    "area": updated.get("area") or updated["location"],
                    "latitude": updated.get("latitude"),
                    "longitude": updated.get("longitude"),
                    "location_share_consent": bool(updated.get("location_share_consent", 1)),
                    "call_consent": bool(updated.get("call_consent", 1)),
                    "alert_consent": bool(updated["alert_consent"]),
                    "internet_notify_pref": bool(updated["internet_notify_pref"]),
                    "sms_fallback_consent": bool(updated["sms_fallback_consent"]),
                    "last_donated_date": updated["last_donated_date"],
                },
            }
        )
    finally:
        conn.close()


@api_donors_bp.route("/donors/alert-response", methods=["POST"])
def donor_respond_to_alert():
    """Allow a verified donor to accept or decline an emergency alert in their inbox."""
    payload = request.get_json(silent=True) or {}
    donor_code = str(payload.get("donor_code", "")).strip()
    mobile = normalize_phone(str(payload.get("verify_mobile", "")))
    alert_id = payload.get("alert_id")
    response_val = str(payload.get("response", "")).strip()

    if response_val not in ("Accepted", "Unavailable"):
        return jsonify({"error": "Response must be 'Accepted' or 'Unavailable'."}), 400

    conn = get_db_connection(_db_path())
    try:
        donor = conn.execute(
            "SELECT id FROM donors WHERE UPPER(donor_code) = UPPER(?) AND mobile = ?",
            (donor_code, mobile),
        ).fetchone()
        if not donor:
            return jsonify({"error": "Donor verification failed."}), 404

        alert = conn.execute(
            "SELECT id, request_id FROM donor_inbox_alerts WHERE id = ? AND donor_id = ?",
            (alert_id, donor["id"]),
        ).fetchone()
        if not alert:
            return jsonify({"error": "Alert not found."}), 404

        conn.execute(
            "UPDATE donor_inbox_alerts SET donor_response = ?, is_read = 1 WHERE id = ?",
            (response_val, alert_id),
        )
        conn.execute(
            """
            UPDATE call_logs SET donor_response = ?, updated_at = ?
            WHERE request_id = ? AND donor_id = ? AND donor_response = 'Pending'
            """,
            (response_val, utc_now_iso(), alert["request_id"], donor["id"]),
        )
        conn.commit()
        return jsonify({"message": f"Alert response recorded as '{response_val}'."})
    finally:
        conn.close()
