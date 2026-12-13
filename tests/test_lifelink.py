import os
import tempfile
import unittest

from app import create_app
from config import Config
from database import get_db_connection


class LifeLinkUpgradeTestCase(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        self.app = create_app(
            test_config={
                "TESTING": True,
                "DATABASE_PATH": self.db_path,
                "SECRET_KEY": "test-secret-key",
                "TELEPHONY_WEBHOOK_SECRET": "",
                "ALERT_COOLDOWN_MINUTES": 30,
            },
            seed_db=False,
        )
        self.client = self.app.test_client()

    def tearDown(self):
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _register_donor(self, **overrides):
        payload = {
            "full_name": "Kavya Menon",
            "age": 27,
            "age_eligibility_confirmed": True,
            "blood_group": "O-",
            "mobile": "+919876543210",
            "email": "kavya@example.com",
            "city": "Bengaluru",
            "area": "Indiranagar",
            "latitude": 12.9716,
            "longitude": 77.6412,
            "availability_status": "Available",
            "call_consent": True,
            "sms_fallback_consent": True,
            "location_share_consent": True,
            "internet_notify_pref": True,
        }
        payload.update(overrides)
        return self.client.post("/api/donors", json=payload)

    def test_no_dummy_data_on_fresh_database(self):
        stats = self.client.get("/api/stats").get_json()
        self.assertEqual(stats["total_donors"], 0)
        self.assertEqual(stats["total_requests"], 0)
        donors = self.client.get("/api/donors").get_json()
        self.assertEqual(donors["count"], 0)

    def test_pages_render_and_no_secrets_exposed(self):
        for path in ("/", "/register", "/find-donors", "/emergency", "/track", "/awareness", "/admin"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200)
            self.assertNotIn(b"EXOTEL_API_TOKEN", resp.data)
            self.assertNotIn(b"TWILIO_AUTH_TOKEN", resp.data)

    def test_donor_registration_validation(self):
        # Missing age_eligibility_confirmed & invalid age
        bad = self._register_donor(age=17, age_eligibility_confirmed=False)
        self.assertEqual(bad.status_code, 400)
        errs = bad.get_json()["field_errors"]
        self.assertIn("age", errs)
        self.assertIn("age_eligibility_confirmed", errs)

        # Valid registration
        ok = self._register_donor()
        self.assertEqual(ok.status_code, 201)
        donor = ok.get_json()["donor"]
        self.assertTrue(donor["donor_code"].startswith("LLD-"))
        self.assertTrue(donor["has_gps"])

    def test_location_based_donor_finder_radius_and_privacy(self):
        # Donor 1: Indiranagar (~0 km from search center 12.9716, 77.6412), location_share_consent=True
        self._register_donor(
            full_name="Near Donor",
            blood_group="O-",
            mobile="+919800000001",
            email="near@example.com",
            area="Indiranagar",
            latitude=12.9716,
            longitude=77.6412,
            location_share_consent=True,
        )
        # Donor 2: Whitefield (~12 km away), location_share_consent=False
        self._register_donor(
            full_name="Mid Donor",
            blood_group="A+",
            mobile="+919800000002",
            email="mid@example.com",
            area="Whitefield",
            latitude=12.9698,
            longitude=77.7500,
            location_share_consent=False,
        )
        # Donor 3: Mysuru (~130 km away)
        self._register_donor(
            full_name="Far Donor",
            blood_group="A+",
            mobile="+919800000003",
            email="far@example.com",
            city="Mysuru",
            area="Vijayanagar",
            latitude=12.2958,
            longitude=76.6394,
            location_share_consent=True,
        )

        # Search within 5 km around Indiranagar -> should return only Near Donor
        r5 = self.client.get(
            "/api/donors?blood_group=A%2B&include_compatible=true&lat=12.9716&lng=77.6412&radius_km=5"
        ).get_json()
        self.assertEqual(r5["count"], 1)
        d1 = r5["donors"][0]
        self.assertEqual(d1["full_name"], "Near Donor")
        self.assertLessEqual(d1["distance_km"], 5.0)
        # Phone must NEVER be exposed publicly
        self.assertNotEqual(d1["mobile"], "+919800000001")
        self.assertIn("*", d1["mobile"])
        # Approximate coords obfuscated (not exact)
        self.assertIsNotNone(d1["approx_lat"])
        self.assertNotEqual(d1["approx_lat"], 12.9716)

        # Search within 25 km -> returns Near Donor + Mid Donor (Mid Donor has no map coords due to consent=False)
        r25 = self.client.get(
            "/api/donors?blood_group=A%2B&include_compatible=true&lat=12.9716&lng=77.6412&radius_km=25"
        ).get_json()
        self.assertEqual(r25["count"], 2)
        by_name = {d["full_name"]: d for d in r25["donors"]}
        self.assertIsNone(by_name["Mid Donor"]["approx_lat"])
        self.assertIsNone(by_name["Mid Donor"]["approx_lng"])
        self.assertGreater(by_name["Mid Donor"]["distance_km"], 5.0)

    def test_automated_calls_ivr_callbacks_sms_fallback_and_dedup(self):
        # 1. Consented donor (calls + SMS fallback)
        self._register_donor(
            full_name="Call Donor One",
            blood_group="B+",
            mobile="+919900000001",
            email="call1@example.com",
            call_consent=True,
            sms_fallback_consent=True,
        )
        # 2. Consented donor for keypad DTMF test
        self._register_donor(
            full_name="Call Donor Two",
            blood_group="O-",
            mobile="+919900000002",
            email="call2@example.com",
            call_consent=True,
            sms_fallback_consent=False,
        )
        # 3. Non-consenting donor (must NEVER be called or texted)
        self._register_donor(
            full_name="OptOut Donor",
            blood_group="B+",
            mobile="+919900000003",
            email="optout@example.com",
            call_consent=False,
            sms_fallback_consent=False,
            alert_consent=False,
        )

        # Submit emergency request
        req_resp = self.client.post(
            "/api/requests",
            json={
                "patient_name": "Arjun Mehta",
                "required_blood_group": "B+",
                "units_required": 2,
                "urgency_level": "Critical",
                "hospital_name": "Manipal Hospital",
                "city": "Bengaluru",
                "location": "Old Airport Road ICU",
                "latitude": 12.9592,
                "longitude": 77.6480,
                "contact_number": "+919911223344",
            },
        )
        self.assertEqual(req_resp.status_code, 201)
        payload = req_resp.get_json()
        req_id = payload["request"]["id"]
        req_code = payload["request"]["request_code"]
        summary = payload["alert_summary"]

        self.assertEqual(summary["matched_donors"], 3)
        self.assertEqual(summary["calls_initiated"], 2)
        self.assertEqual(summary["skipped_no_consent"], 1)

        # Fetch initiated call_logs from DB
        conn = get_db_connection(self.db_path)
        calls = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM call_logs WHERE request_id = ? ORDER BY id ASC", (req_id,)
            ).fetchall()
        ]
        conn.close()
        self.assertEqual(len(calls), 2)
        call1, call2 = calls[0], calls[1]

        # Verify Voice IVR XML serves prompt & Gather options
        voice_resp = self.client.get(f"/api/telephony/exotel/voice?call_id={call1['id']}")
        self.assertEqual(voice_resp.status_code, 200)
        self.assertIn(b"<Gather", voice_resp.data)
        self.assertIn(b"Manipal Hospital", voice_resp.data)

        # Simulate Telephony Provider Callback: Call 1 is 'busy' -> MUST trigger SMS fallback!
        cb_busy = self.client.post(
            "/api/telephony/exotel/status-callback",
            json={"CallSid": call1["provider_call_sid"], "CallStatus": "busy"},
        )
        self.assertEqual(cb_busy.status_code, 200)
        cb_data = cb_busy.get_json()
        self.assertTrue(cb_data["sms_fallback_triggered"])
        self.assertTrue(cb_data["sms_result"]["sent"])

        # Simulate SMS delivery status callback for the fallback SMS
        sms_ref = cb_data["sms_result"]["reference"]
        sms_cb = self.client.post(
            "/api/telephony/exotel/sms-callback",
            json={"MessageSid": sms_ref, "MessageStatus": "delivered"},
        )
        self.assertEqual(sms_cb.status_code, 200)
        self.assertEqual(sms_cb.get_json()["delivery_status"], "delivered")

        # Simulate Telephony Keypad DTMF Gather: Call 2 presses '1' (Available / Accepted)
        gather_resp = self.client.post(
            f"/api/telephony/exotel/gather?call_id={call2['id']}",
            data={"CallSid": call2["provider_call_sid"], "Digits": "1"},
        )
        self.assertEqual(gather_resp.status_code, 200)
        self.assertIn(b"Thank you for confirming", gather_resp.data)

        # Login as Admin & verify deduplication + summary metrics
        self.client.post(
            "/api/admin/login",
            json={"username": Config.ADMIN_USERNAME, "password": Config.ADMIN_PASSWORD},
        )
        realert = self.client.post(f"/api/admin/requests/{req_id}/re-alert", json={})
        self.assertEqual(realert.status_code, 200)
        self.assertEqual(realert.get_json()["alert_summary"]["calls_initiated"], 0)
        self.assertEqual(realert.get_json()["alert_summary"]["skipped_duplicate"], 2)

        adm_summary = self.client.get("/api/admin/summary").get_json()
        self.assertEqual(adm_summary["total_donors"], 3)
        self.assertEqual(adm_summary["active_requests"], 1)
        self.assertEqual(adm_summary["calls"]["successful"], 1)
        self.assertEqual(adm_summary["sms"]["delivered_or_sent"], 1)
        self.assertEqual(adm_summary["donor_responses"]["accepted"], 1)

        # Verify Track Request endpoint reflects calls, SMS fallback, and accepted count
        track = self.client.get(f"/api/requests/track/{req_code}").get_json()
        self.assertEqual(track["donor_responses"]["accepted"], 1)
        self.assertEqual(track["notification_breakdown"]["calls_initiated"], 2)


if __name__ == "__main__":
    unittest.main()
