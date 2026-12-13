# LifeLink – Community Blood Donor Registry and Emergency Request System

LifeLink is a full-stack web application built with **HTML, CSS, JavaScript, Python Flask, and SQLite** featuring GPS-based nearby donor discovery, strict donor privacy protection, and an automated voice call + callback-driven SMS fallback workflow (Exotel / Twilio).

---

## Key Features

1. **Zero Dummy Data — Real Database Registry**
   - Displays only donors who registered through the website and are stored in SQLite (`lifelink.db`).
2. **Donor Registration & Availability Portal (`/register`)**
   - Full name, phone number, email, blood group, age + explicit age eligibility confirmation (18–65), city, area, interactive GPS pin/browser geolocation, and availability status.
   - Granular consents for automated emergency voice calls, SMS notifications/fallback, and sharing approximate location zones with authorized requesters.
3. **Location-Based Donor Finder (`/find-donors`)**
   - Requests browser GPS permission (with interactive map click fallback), filters by blood group and radius (**5 km, 10 km, 25 km, 50 km**), calculates Haversine distance in km, and plots approximate area zones on an interactive **Leaflet + OpenStreetMap** map.
   - **Strict Privacy**: Never reveals a donor's exact home address, exact GPS coordinates, or personal phone number publicly.
4. **Emergency Blood Request (`/emergency`) & Tracking (`/track`)**
   - Collects patient name, required blood group, units, hospital name, hospital location (with optional GPS), contact number, and priority.
   - Automatically searches compatible available donors (sorted by match & proximity), calls donors who consented to calls, and sends SMS only if the call fails and the donor also consented to SMS fallback.
5. **Automated Phone Call & Callback-Driven SMS Fallback**
   - Integrates **Exotel (India)** and **Twilio** (plus local **Sandbox** mode when no carrier keys are set).
   - Serves IVR Voice XML (`/api/telephony/<provider>/voice`) and handles keypad responses (`/api/telephony/<provider>/gather`: `1` = Available/Accepted, `2` = Unavailable, `3` = Recently Donated).
   - Listens to provider call status callbacks (`/api/telephony/<provider>/status-callback`): if a call is `failed`, `busy`, `no-answer`, `unreachable`, or `canceled`, triggers SMS fallback automatically (only for consenting donors).
   - Prevents duplicate/repeated calls to the same donor via per-request deduplication and cooldown checks.
6. **Admin Dashboard (`/admin`)**
   - Session-authenticated dashboard showing total registered donors, blood group-wise counts, active emergency requests, successful calls, SMS notifications, donor response breakdown, and interactive callback testing controls.

---

## Setup Instructions

### 1. Install Dependencies
```bash
cd lifelink
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Database Setup (SQLite)
LifeLink uses SQLite (`lifelink.db` by default, configurable via `DATABASE_PATH` in `.env`).
- Tables (`donors`, `emergency_requests`, `call_logs`, `notification_logs`, `donor_inbox_alerts`, `sms_outbox`, `admins`) are automatically created and migrated on startup via `init_db()` in `database.py`.
- No dummy donor records are inserted. Only the initial admin user (`ADMIN_USERNAME` / `ADMIN_PASSWORD`) is seeded if missing.

### 3. Map Service Setup (Leaflet + OpenStreetMap)
- LifeLink uses **Leaflet.js** with **OpenStreetMap** tiles (`https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png`) for the interactive donor registration pin-picker and nearby donor finder map.
- No map API key is required for development/standard usage.
- Browser geolocation (`navigator.geolocation`) requires `localhost` (`http://127.0.0.1:5000`) or `HTTPS` in production.

### 4. Telephony Provider Setup (Exotel for India or Twilio)
Copy `.env.example` to `.env` and keep all credentials strictly in `.env` (never in frontend code):

```bash
copy .env.example .env
```

#### Option A: Exotel (Recommended for India)
1. Create an Exotel account, verify your ExoPhone (`EXOTEL_CALLER_ID`), and obtain `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, and `EXOTEL_ACCOUNT_SID`.
2. Set in `.env`:
   ```ini
   TELEPHONY_PROVIDER=exotel
   PUBLIC_BASE_URL=https://your-public-domain.example.com
   TELEPHONY_WEBHOOK_SECRET=your-secret-token
   EXOTEL_API_KEY=...
   EXOTEL_API_TOKEN=...
   EXOTEL_ACCOUNT_SID=...
   EXOTEL_SUBDOMAIN=api.exotel.com  # use the exact API host shown in Exotel API credentials
   EXOTEL_CALLER_ID=095XXXXXXXX
   EXOTEL_APP_ID=1420511
   EXOTEL_SENDER_ID=YOUR_APPROVED_DLT_HEADER
   EXOTEL_DLT_ENTITY_ID=YOUR_DLT_ENTITY_ID
   EXOTEL_DLT_TEMPLATE_ID=YOUR_APPROVED_TEMPLATE_ID
   EXOTEL_SMS_TYPE=transactional_opt_in
   ```
3. Configure the AppBazaar flow used by `EXOTEL_APP_ID` as **Greeting -> Hangup**. Do not leave the Connect applet pointed at a Sales group. The outbound API calls the donor number first, then runs the flow after the donor answers.
4. LifeLink sends the Exotel call-status callback to `{PUBLIC_BASE_URL}/api/telephony/exotel/status-callback?call_id=...&token=...`. Failed, busy, no-answer, unreachable, and canceled calls trigger SMS only when the donor has also consented to SMS fallback.
5. SMS delivery updates are received at `{PUBLIC_BASE_URL}/api/telephony/exotel/sms-callback?token=...`.
6. For Indian numbers, DLT entity ID, approved sender/header, and approved template are required. The SMS body sent by LifeLink must match the approved DLT template exactly; set the IDs and sender header from your Exotel/DLT account.

#### Option B: Twilio
1. Obtain a voice- and SMS-enabled Twilio number and credentials.
2. Set in `.env`:
   ```ini
   TELEPHONY_PROVIDER=twilio
   PUBLIC_BASE_URL=https://your-public-domain.example.com
   TELEPHONY_WEBHOOK_SECRET=your-secret-token
   TWILIO_ACCOUNT_SID=AC...
   TWILIO_AUTH_TOKEN=...
   TWILIO_FROM_NUMBER=+91...
   ```

#### Option C: Local Sandbox Mode (No Carrier Keys Required)
- If neither Exotel nor Twilio credentials are set (`TELEPHONY_PROVIDER=auto` or `sandbox`), LifeLink logs calls in `call_logs` (`initiated`) and allows testing keypad DTMF and call-failure &rarr; SMS fallback callbacks directly from the Admin Dashboard (**Voice Calls & Responses** tab) or via HTTP POST to `/api/telephony/status-callback`.

---

## Run the Application
```bash
python app.py
```
Visit `http://127.0.0.1:5000` (Admin Dashboard: `http://127.0.0.1:5000/admin`, default `admin` / `LifeLink@Admin2026`).

## Run Automated Tests
```bash
python -m unittest discover -s tests -v
```
