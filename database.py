import sqlite3
from datetime import datetime, timezone
from werkzeug.security import generate_password_hash
from config import Config


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def get_db_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Create a SQLite connection with row factory and foreign keys enabled."""
    target_path = db_path or Config.DATABASE_PATH
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _ensure_column(
    conn: sqlite3.Connection, table: str, column: str, definition: str
) -> None:
    """Safely add a column to an existing SQLite table if missing."""
    existing = {
        row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
    }
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db(db_path: str | None = None, seed: bool = False) -> None:
    """Initialize and migrate SQLite tables without seeding any dummy donor data."""
    conn = get_db_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS donors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                donor_code TEXT UNIQUE NOT NULL,
                full_name TEXT NOT NULL,
                age INTEGER NOT NULL CHECK(age >= 18 AND age <= 65),
                age_eligibility_confirmed INTEGER NOT NULL DEFAULT 1,
                blood_group TEXT NOT NULL,
                mobile TEXT NOT NULL UNIQUE,
                email TEXT NOT NULL UNIQUE,
                city TEXT NOT NULL,
                area TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                availability_status TEXT NOT NULL DEFAULT 'Available',
                contact_consent INTEGER NOT NULL DEFAULT 0,
                location_share_consent INTEGER NOT NULL DEFAULT 1,
                alert_consent INTEGER NOT NULL DEFAULT 1,
                call_consent INTEGER NOT NULL DEFAULT 1,
                internet_notify_pref INTEGER NOT NULL DEFAULT 1,
                sms_fallback_consent INTEGER NOT NULL DEFAULT 1,
                webhook_url TEXT NOT NULL DEFAULT '',
                is_verified INTEGER NOT NULL DEFAULT 1,
                last_donated_date TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS emergency_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_code TEXT UNIQUE NOT NULL,
                patient_name TEXT NOT NULL,
                required_blood_group TEXT NOT NULL,
                hospital_name TEXT NOT NULL,
                city TEXT NOT NULL,
                location TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                contact_number TEXT NOT NULL,
                units_required INTEGER NOT NULL CHECK(units_required >= 1 AND units_required <= 20),
                units_fulfilled INTEGER NOT NULL DEFAULT 0,
                urgency_level TEXT NOT NULL DEFAULT 'Critical',
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Open',
                matched_donors_count INTEGER NOT NULL DEFAULT 0,
                alerts_sent_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS call_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id INTEGER NOT NULL,
                donor_id INTEGER NOT NULL,
                provider TEXT NOT NULL,
                provider_call_sid TEXT NOT NULL DEFAULT '',
                to_number TEXT NOT NULL,
                call_status TEXT NOT NULL DEFAULT 'queued',
                failure_reason TEXT NOT NULL DEFAULT '',
                dtmf_digit TEXT NOT NULL DEFAULT '',
                donor_response TEXT NOT NULL DEFAULT 'Pending',
                sms_fallback_triggered INTEGER NOT NULL DEFAULT 0,
                callback_payload TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (request_id) REFERENCES emergency_requests(id) ON DELETE CASCADE,
                FOREIGN KEY (donor_id) REFERENCES donors(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS notification_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id INTEGER NOT NULL,
                donor_id INTEGER NOT NULL,
                match_type TEXT NOT NULL,
                city_match INTEGER NOT NULL DEFAULT 0,
                distance_km REAL,
                consent_verified INTEGER NOT NULL DEFAULT 0,
                primary_channel TEXT NOT NULL,
                internet_status TEXT NOT NULL,
                internet_error TEXT NOT NULL DEFAULT '',
                fallback_triggered INTEGER NOT NULL DEFAULT 0,
                sms_channel TEXT NOT NULL DEFAULT 'none',
                sms_status TEXT NOT NULL DEFAULT 'not_needed',
                sms_error TEXT NOT NULL DEFAULT '',
                final_status TEXT NOT NULL,
                message_preview TEXT NOT NULL,
                provider_reference TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (request_id) REFERENCES emergency_requests(id) ON DELETE CASCADE,
                FOREIGN KEY (donor_id) REFERENCES donors(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS donor_inbox_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                donor_id INTEGER NOT NULL,
                request_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                delivery_channel TEXT NOT NULL,
                is_read INTEGER NOT NULL DEFAULT 0,
                donor_response TEXT NOT NULL DEFAULT 'Pending',
                created_at TEXT NOT NULL,
                FOREIGN KEY (donor_id) REFERENCES donors(id) ON DELETE CASCADE,
                FOREIGN KEY (request_id) REFERENCES emergency_requests(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS sms_outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id INTEGER NOT NULL,
                donor_id INTEGER NOT NULL,
                recipient_mobile TEXT NOT NULL,
                message_text TEXT NOT NULL,
                provider TEXT NOT NULL,
                provider_status TEXT NOT NULL,
                delivery_status TEXT NOT NULL DEFAULT 'queued',
                provider_message_id TEXT NOT NULL DEFAULT '',
                callback_payload TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (request_id) REFERENCES emergency_requests(id) ON DELETE CASCADE,
                FOREIGN KEY (donor_id) REFERENCES donors(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS admins (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_donors_blood_city
                ON donors(blood_group, city, availability_status);
            CREATE INDEX IF NOT EXISTS idx_requests_status
                ON emergency_requests(status, created_at);
            CREATE INDEX IF NOT EXISTS idx_notifications_req
                ON notification_logs(request_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_calls_req_donor
                ON call_logs(request_id, donor_id);
            CREATE INDEX IF NOT EXISTS idx_calls_sid
                ON call_logs(provider_call_sid);
            """
        )

        # Safe migrations for pre-existing databases
        _ensure_column(conn, "donors", "age_eligibility_confirmed", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "donors", "area", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "donors", "latitude", "REAL")
        _ensure_column(conn, "donors", "longitude", "REAL")
        _ensure_column(conn, "donors", "location_share_consent", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "donors", "call_consent", "INTEGER NOT NULL DEFAULT 1")

        conn.execute(
            "UPDATE donors SET area = location WHERE (area IS NULL OR area = '') AND location != ''"
        )

        _ensure_column(conn, "emergency_requests", "latitude", "REAL")
        _ensure_column(conn, "emergency_requests", "longitude", "REAL")
        _ensure_column(conn, "notification_logs", "distance_km", "REAL")
        _ensure_column(conn, "sms_outbox", "delivery_status", "TEXT NOT NULL DEFAULT 'queued'")
        _ensure_column(conn, "sms_outbox", "callback_payload", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "sms_outbox", "updated_at", "TEXT NOT NULL DEFAULT ''")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_donors_gps ON donors(latitude, longitude);")

        # Ensure default admin account exists
        existing_admin = conn.execute(
            "SELECT id FROM admins WHERE username = ?", (Config.ADMIN_USERNAME,)
        ).fetchone()
        if not existing_admin:
            conn.execute(
                "INSERT INTO admins (username, password_hash, created_at) VALUES (?, ?, ?)",
                (
                    Config.ADMIN_USERNAME,
                    generate_password_hash(Config.ADMIN_PASSWORD),
                    utc_now_iso(),
                ),
            )

        conn.commit()
    finally:
        conn.close()
