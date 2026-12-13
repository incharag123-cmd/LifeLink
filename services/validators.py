"""Input validation and normalization helpers for LifeLink."""

import re
from services.blood_logic import (
    AVAILABILITY_STATUSES,
    BLOOD_GROUPS,
    REQUEST_STATUSES,
    URGENCY_LEVELS,
)

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PHONE_REGEX = re.compile(r"^\+?[0-9][0-9\-\s]{8,16}[0-9]$")
WEBHOOK_REGEX = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)


def normalize_phone(phone: str) -> str:
    """Normalize phone number by stripping spaces and hyphens."""
    return re.sub(r"[\s\-]+", "", (phone or "").strip())


def format_e164_phone(phone: str) -> str:
    """Format normalized phone into E.164 (defaults 10-digit Indian numbers to +91)."""
    cleaned = normalize_phone(phone)
    if cleaned.startswith("+"):
        return cleaned
    if len(cleaned) == 10 and cleaned[0] in ("6", "7", "8", "9"):
        return f"+91{cleaned}"
    return f"+{cleaned}" if cleaned else ""


def parse_bool(value, default: bool = False) -> bool:
    """Safely parse boolean from JSON or form payload."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return default


def parse_optional_coords(data: dict) -> tuple[float | None, float | None, dict[str, str]]:
    """Validate optional GPS latitude and longitude pair."""
    errors: dict[str, str] = {}
    raw_lat = data.get("latitude")
    raw_lng = data.get("longitude")

    lat_present = raw_lat is not None and str(raw_lat).strip() != ""
    lng_present = raw_lng is not None and str(raw_lng).strip() != ""

    if not lat_present and not lng_present:
        return None, None, errors

    if lat_present != lng_present:
        errors["gps"] = "Both latitude and longitude are required when providing GPS coordinates."
        return None, None, errors

    try:
        lat = float(raw_lat)
        lng = float(raw_lng)
        if lat < -90.0 or lat > 90.0:
            errors["latitude"] = "Latitude must be between -90 and 90."
        if lng < -180.0 or lng > 180.0:
            errors["longitude"] = "Longitude must be between -180 and 180."
        if errors:
            return None, None, errors
        return round(lat, 6), round(lng, 6), errors
    except (TypeError, ValueError):
        errors["gps"] = "GPS coordinates must be valid decimal numbers."
        return None, None, errors


def validate_donor_payload(data: dict, partial: bool = False) -> tuple[dict, dict[str, str]]:
    """Validate donor registration or update payload.

    Returns (cleaned_data, field_errors).
    """
    errors: dict[str, str] = {}
    cleaned: dict = {}

    if not partial or "full_name" in data:
        full_name = str(data.get("full_name", "")).strip()
        if len(full_name) < 2 or len(full_name) > 100:
            errors["full_name"] = "Full name must be between 2 and 100 characters."
        else:
            cleaned["full_name"] = full_name

    if not partial:
        age_confirmed = parse_bool(data.get("age_eligibility_confirmed"), False)
        raw_age = data.get("age")
        if raw_age is not None and str(raw_age).strip() != "":
            try:
                age = int(raw_age)
                if age < 18 or age > 65:
                    errors["age"] = "Donors must be between 18 and 65 years old."
                else:
                    cleaned["age"] = age
            except (TypeError, ValueError):
                errors["age"] = "Age must be a valid whole number (18–65)."
        elif age_confirmed:
            cleaned["age"] = 25
        else:
            errors["age"] = "Enter your age (18–65) and confirm age eligibility."

        if not age_confirmed and "age_eligibility_confirmed" in data:
            errors["age_eligibility_confirmed"] = (
                "You must confirm that you meet the 18–65 age eligibility requirement."
            )
        cleaned["age_eligibility_confirmed"] = 1 if age_confirmed else 0
    elif "age" in data:
        try:
            age = int(data.get("age"))
            if age < 18 or age > 65:
                errors["age"] = "Donors must be between 18 and 65 years old."
            else:
                cleaned["age"] = age
        except (TypeError, ValueError):
            errors["age"] = "Age must be a valid whole number (18–65)."

    if not partial or "blood_group" in data:
        blood_group = str(data.get("blood_group", "")).strip().upper()
        if blood_group not in BLOOD_GROUPS:
            errors["blood_group"] = f"Blood group must be one of {', '.join(BLOOD_GROUPS)}."
        else:
            cleaned["blood_group"] = blood_group

    if not partial or "mobile" in data or "phone" in data:
        raw_mobile = str(data.get("mobile") or data.get("phone") or "").strip()
        if not PHONE_REGEX.match(raw_mobile):
            errors["mobile"] = "Enter a valid phone number (10–15 digits, optional +91/+)."
        else:
            normalized = normalize_phone(raw_mobile)
            digits_only = normalized.lstrip("+")
            if len(digits_only) < 10 or len(digits_only) > 15:
                errors["mobile"] = "Phone number must contain between 10 and 15 digits."
            else:
                cleaned["mobile"] = normalized

    if not partial or "email" in data:
        email = str(data.get("email", "")).strip().lower()
        if not EMAIL_REGEX.match(email) or len(email) > 120:
            errors["email"] = "Enter a valid email address."
        else:
            cleaned["email"] = email

    if not partial or "city" in data:
        city = str(data.get("city", "")).strip()
        if len(city) < 2 or len(city) > 80:
            errors["city"] = "City must be between 2 and 80 characters."
        else:
            cleaned["city"] = city

    if not partial or "area" in data or "location" in data:
        area = str(data.get("area") or data.get("location") or "").strip()
        if len(area) < 2 or len(area) > 150:
            errors["area"] = "Area / locality must be between 2 and 150 characters."
        else:
            cleaned["area"] = area
            cleaned["location"] = area

    if not partial or "availability_status" in data:
        status = str(data.get("availability_status", "Available")).strip()
        if status not in AVAILABILITY_STATUSES:
            errors["availability_status"] = (
                f"Availability status must be one of {', '.join(AVAILABILITY_STATUSES)}."
            )
        else:
            cleaned["availability_status"] = status

    # GPS coordinates
    if not partial or "latitude" in data or "longitude" in data:
        lat, lng, gps_errors = parse_optional_coords(data)
        if gps_errors:
            errors.update(gps_errors)
        else:
            cleaned["latitude"] = lat
            cleaned["longitude"] = lng

    # Consent preferences
    if not partial or "contact_consent" in data:
        cleaned["contact_consent"] = 1 if parse_bool(data.get("contact_consent"), False) else 0

    if not partial or "location_share_consent" in data:
        cleaned["location_share_consent"] = (
            1 if parse_bool(data.get("location_share_consent"), True) else 0
        )

    if not partial or "call_consent" in data or "alert_consent" in data:
        call_val = (
            parse_bool(data.get("call_consent"), True)
            if "call_consent" in data
            else parse_bool(data.get("alert_consent"), True)
        )
        cleaned["call_consent"] = 1 if call_val else 0

    if not partial or "sms_fallback_consent" in data or "sms_consent" in data:
        sms_val = (
            parse_bool(data.get("sms_consent"), True)
            if "sms_consent" in data
            else parse_bool(data.get("sms_fallback_consent"), True)
        )
        cleaned["sms_fallback_consent"] = 1 if sms_val else 0

    if not partial or "alert_consent" in data or "call_consent" in data or "sms_fallback_consent" in data or "sms_consent" in data:
        if "alert_consent" in data:
            cleaned["alert_consent"] = 1 if parse_bool(data.get("alert_consent"), True) else 0
        else:
            cleaned["alert_consent"] = (
                1 if (cleaned.get("call_consent", 1) or cleaned.get("sms_fallback_consent", 1)) else 0
            )

    if not partial or "internet_notify_pref" in data:
        cleaned["internet_notify_pref"] = (
            1 if parse_bool(data.get("internet_notify_pref"), True) else 0
        )

    if "webhook_url" in data:
        webhook_url = str(data.get("webhook_url", "") or "").strip()
        if webhook_url and not WEBHOOK_REGEX.match(webhook_url):
            errors["webhook_url"] = "Webhook URL must start with http:// or https://."
        else:
            cleaned["webhook_url"] = webhook_url
    elif not partial:
        cleaned["webhook_url"] = ""

    if "last_donated_date" in data:
        cleaned["last_donated_date"] = str(data.get("last_donated_date", "") or "").strip()[:30]
    elif not partial:
        cleaned["last_donated_date"] = ""

    return cleaned, errors


def validate_emergency_request_payload(data: dict) -> tuple[dict, dict[str, str]]:
    """Validate emergency blood request creation payload."""
    errors: dict[str, str] = {}
    cleaned: dict = {}

    patient_name = str(data.get("patient_name", "")).strip()
    if len(patient_name) < 2 or len(patient_name) > 100:
        errors["patient_name"] = "Patient name must be between 2 and 100 characters."
    else:
        cleaned["patient_name"] = patient_name

    blood_group = str(data.get("required_blood_group", "")).strip().upper()
    if blood_group not in BLOOD_GROUPS:
        errors["required_blood_group"] = (
            f"Required blood group must be one of {', '.join(BLOOD_GROUPS)}."
        )
    else:
        cleaned["required_blood_group"] = blood_group

    hospital_name = str(data.get("hospital_name", "")).strip()
    if len(hospital_name) < 2 or len(hospital_name) > 140:
        errors["hospital_name"] = "Hospital name must be between 2 and 140 characters."
    else:
        cleaned["hospital_name"] = hospital_name

    city = str(data.get("city", "")).strip()
    if len(city) < 2 or len(city) > 80:
        errors["city"] = "City must be between 2 and 80 characters."
    else:
        cleaned["city"] = city

    location = str(data.get("location", "")).strip()
    if len(location) < 2 or len(location) > 150:
        errors["location"] = "Hospital location / address must be 2–150 characters."
    else:
        cleaned["location"] = location

    lat, lng, gps_errors = parse_optional_coords(data)
    if gps_errors:
        errors.update(gps_errors)
    else:
        cleaned["latitude"] = lat
        cleaned["longitude"] = lng

    raw_contact = str(data.get("contact_number", "")).strip()
    if not PHONE_REGEX.match(raw_contact):
        errors["contact_number"] = "Enter a valid contact phone number."
    else:
        normalized = normalize_phone(raw_contact)
        digits_only = normalized.lstrip("+")
        if len(digits_only) < 10 or len(digits_only) > 15:
            errors["contact_number"] = "Contact number must contain 10–15 digits."
        else:
            cleaned["contact_number"] = normalized

    try:
        units = int(data.get("units_required"))
        if units < 1 or units > 20:
            errors["units_required"] = "Units required must be between 1 and 20."
        else:
            cleaned["units_required"] = units
    except (TypeError, ValueError):
        errors["units_required"] = "Units required must be a valid whole number (1–20)."

    urgency = str(data.get("urgency_level", "Critical")).strip()
    if urgency not in URGENCY_LEVELS:
        errors["urgency_level"] = f"Priority must be one of {', '.join(URGENCY_LEVELS)}."
    else:
        cleaned["urgency_level"] = urgency

    description = str(data.get("description", "") or "").strip()
    if description and len(description) > 1000:
        errors["description"] = "Emergency notes must be under 1000 characters."
    else:
        cleaned["description"] = (
            description
            or f"{urgency} emergency request for {blood_group} blood at {hospital_name}."
        )

    return cleaned, errors


def validate_request_status_update(data: dict) -> tuple[dict, dict[str, str]]:
    """Validate admin status / units update on an emergency request."""
    errors: dict[str, str] = {}
    cleaned: dict = {}

    if "status" in data:
        status = str(data.get("status", "")).strip()
        if status not in REQUEST_STATUSES:
            errors["status"] = f"Status must be one of {', '.join(REQUEST_STATUSES)}."
        else:
            cleaned["status"] = status

    if "units_fulfilled" in data:
        try:
            units_fulfilled = int(data.get("units_fulfilled"))
            if units_fulfilled < 0 or units_fulfilled > 20:
                errors["units_fulfilled"] = "Fulfilled units must be between 0 and 20."
            else:
                cleaned["units_fulfilled"] = units_fulfilled
        except (TypeError, ValueError):
            errors["units_fulfilled"] = "Fulfilled units must be a whole number."

    return cleaned, errors
