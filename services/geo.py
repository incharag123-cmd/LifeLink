"""Geospatial distance and privacy-preserving coordinate helpers."""

import hashlib
import math

EARTH_RADIUS_KM = 6371.0


def haversine_distance_km(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Calculate great-circle distance in kilometres between two GPS coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(d_lambda / 2.0) ** 2)
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return round(EARTH_RADIUS_KM * c, 2)


def obfuscate_coordinates(
    lat: float, lng: float, seed_key: str
) -> tuple[float, float]:
    """Apply a deterministic ~500-800m privacy offset so exact home coordinates are never exposed."""
    digest = hashlib.sha256(seed_key.encode("utf-8")).digest()
    angle = (int.from_bytes(digest[:4], "big") / 0xFFFFFFFF) * 2.0 * math.pi
    radius_deg = 0.0045 + (int.from_bytes(digest[4:8], "big") / 0xFFFFFFFF) * 0.0025

    approx_lat = round(lat + radius_deg * math.sin(angle), 4)
    approx_lng = round(lng + radius_deg * math.cos(angle), 4)
    return approx_lat, approx_lng
