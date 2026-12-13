"""Medical ABO/Rh blood compatibility rules and donor masking helpers."""

BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")

# Mapping: recipient blood group -> ordered list of compatible donor blood groups
# Exact match appears first, followed by medically compatible donor types.
COMPATIBLE_DONORS_FOR_RECIPIENT = {
    "O-": ["O-"],
    "O+": ["O+", "O-"],
    "A-": ["A-", "O-"],
    "A+": ["A+", "A-", "O+", "O-"],
    "B-": ["B-", "O-"],
    "B+": ["B+", "B-", "O+", "O-"],
    "AB-": ["AB-", "A-", "B-", "O-"],
    "AB+": ["AB+", "AB-", "A+", "A-", "B+", "B-", "O+", "O-"],
}

# Mapping: donor blood group -> list of recipient blood groups they can donate to
COMPATIBLE_RECIPIENTS_FOR_DONOR = {
    "O-": ["O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"],
    "O+": ["O+", "A+", "B+", "AB+"],
    "A-": ["A-", "A+", "AB-", "AB+"],
    "A+": ["A+", "AB+"],
    "B-": ["B-", "B+", "AB-", "AB+"],
    "B+": ["B+", "AB+"],
    "AB-": ["AB-", "AB+"],
    "AB+": ["AB+"],
}

AVAILABILITY_STATUSES = (
    "Available",
    "Temporarily Unavailable",
    "Recently Donated",
)

REQUEST_STATUSES = ("Open", "In Progress", "Fulfilled", "Cancelled")
URGENCY_LEVELS = ("Critical", "High", "Moderate")


def get_compatible_donor_groups(recipient_blood_group: str) -> list[str]:
    """Return compatible donor blood groups for a given recipient blood group."""
    return COMPATIBLE_DONORS_FOR_RECIPIENT.get(recipient_blood_group, [])


def get_compatible_recipient_groups(donor_blood_group: str) -> list[str]:
    """Return recipient blood groups that can receive from the given donor."""
    return COMPATIBLE_RECIPIENTS_FOR_DONOR.get(donor_blood_group, [])


def mask_mobile(mobile: str) -> str:
    """Mask mobile number while keeping country/prefix and last 2 digits visible."""
    cleaned = (mobile or "").strip()
    if len(cleaned) <= 4:
        return "****"
    return f"{cleaned[:3]}{'*' * (len(cleaned) - 5)}{cleaned[-2:]}"


def mask_email(email: str) -> str:
    """Mask email local-part while preserving domain for verification."""
    cleaned = (email or "").strip()
    if "@" not in cleaned:
        return "***"
    local, domain = cleaned.split("@", 1)
    if len(local) <= 2:
        masked_local = local[0] + "*"
    else:
        masked_local = local[0] + ("*" * (len(local) - 2)) + local[-1]
    return f"{masked_local}@{domain}"
