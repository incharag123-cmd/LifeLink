/* Emergency blood request submission and automated call/SMS workflow summary */

document.addEventListener("DOMContentLoaded", () => {
  const { apiFetch, escapeHtml, showToast, clearFieldErrors, showFieldErrors, statusBadgeClass } =
    window.LifeLink;

  const form = document.getElementById("emergencyRequestForm");
  const resultBox = document.getElementById("emergencyResultBox");
  const submitBtn = document.getElementById("emergencySubmitBtn");
  const detectGpsBtn = document.getElementById("detectReqGpsBtn");

  // Pre-fill from Find Donors link if present
  const params = new URLSearchParams(window.location.search);
  if (params.get("blood_group")) {
    document.getElementById("reqBloodGroup").value = params.get("blood_group").toUpperCase();
  }
  if (params.get("city")) {
    document.getElementById("reqCity").value = params.get("city");
  }

  if (detectGpsBtn) {
    detectGpsBtn.addEventListener("click", () => {
      if (!navigator.geolocation) {
        showToast("Geolocation is not supported by your browser.", "error");
        return;
      }
      detectGpsBtn.disabled = true;
      detectGpsBtn.textContent = "Detecting...";
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          document.getElementById("reqLatitude").value = pos.coords.latitude.toFixed(6);
          document.getElementById("reqLongitude").value = pos.coords.longitude.toFixed(6);
          showToast("Hospital GPS coordinates captured.", "success");
          detectGpsBtn.disabled = false;
          detectGpsBtn.textContent = "Use Current GPS";
        },
        () => {
          showToast("Unable to access GPS location.", "error");
          detectGpsBtn.disabled = false;
          detectGpsBtn.textContent = "Use Current GPS";
        },
        { enableHighAccuracy: true, timeout: 8000 }
      );
    });
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearFieldErrors(form);
    resultBox.classList.add("hidden");

    submitBtn.disabled = true;
    submitBtn.textContent = "Submitting & Initiating Calls...";

    const payload = {
      patient_name: document.getElementById("reqPatientName").value.trim(),
      required_blood_group: document.getElementById("reqBloodGroup").value,
      units_required: document.getElementById("reqUnits").value,
      urgency_level: document.getElementById("reqUrgency").value,
      hospital_name: document.getElementById("reqHospital").value.trim(),
      contact_number: document.getElementById("reqContact").value.trim(),
      city: document.getElementById("reqCity").value.trim(),
      location: document.getElementById("reqLocation").value.trim(),
      latitude: document.getElementById("reqLatitude").value.trim(),
      longitude: document.getElementById("reqLongitude").value.trim(),
      description: document.getElementById("reqDescription").value.trim(),
    };

    try {
      const data = await apiFetch("/api/requests", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      const req = data.request;
      const s = data.alert_summary;

      const detailsHtml = s.details.length
        ? `
          <div class="table-responsive" style="margin-top:1rem;">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Donor</th>
                  <th>Group</th>
                  <th>Match / Distance</th>
                  <th>Channel</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                ${s.details
                  .map(
                    (d) => `
                  <tr>
                    <td>${escapeHtml(d.donor_name)} <span class="code-tag">${escapeHtml(d.donor_code)}</span></td>
                    <td><span class="blood-pill">${escapeHtml(d.blood_group)}</span></td>
                    <td>
                      ${escapeHtml(d.match_type)}
                      ${d.distance_km !== null && d.distance_km !== undefined ? `<br><small class="muted-text">~${escapeHtml(d.distance_km)} km</small>` : ""}
                    </td>
                    <td>${escapeHtml(d.channel)}</td>
                    <td><span class="status-badge ${statusBadgeClass(d.final_status)}">${escapeHtml(d.final_status)}</span></td>
                  </tr>
                `
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        `
        : `<p class="muted-text" style="margin-top:0.75rem;">No currently available compatible donors matched in the registry.</p>`;

      resultBox.innerHTML = `
        <div class="result-banner success">
          <div class="card-header-row">
            <div>
              <strong>Emergency Request Recorded &amp; Automated Call Workflow Started</strong><br>
              Tracking Code: <span class="code-tag">${escapeHtml(req.request_code)}</span>
              &bull; Provider: <span class="code-tag">${escapeHtml(s.telephony_provider)}</span>
            </div>
            <a href="/track?code=${encodeURIComponent(req.request_code)}" class="btn btn-primary btn-sm">Track Request &rarr;</a>
          </div>
          <div class="stats-mini-grid admin-metrics" style="margin-top:1rem;">
            <div class="stat-tile">
              <span class="stat-value">${s.matched_donors}</span>
              <span class="stat-label">Compatible Available</span>
            </div>
            <div class="stat-tile stat-tile-accent">
              <span class="stat-value">${s.calls_initiated}</span>
              <span class="stat-label">Voice Calls Initiated</span>
            </div>
            <div class="stat-tile">
              <span class="stat-value">${s.delivered_sms_fallback}</span>
              <span class="stat-label">SMS Sent / Fallback</span>
            </div>
            <div class="stat-tile">
              <span class="stat-value">${s.skipped_no_consent + (s.skipped_duplicate || 0)}</span>
              <span class="stat-label">Skipped (Consent/Dedup)</span>
            </div>
          </div>
          ${detailsHtml}
        </div>
      `;
      resultBox.classList.remove("hidden");
      form.reset();
      document.getElementById("reqUnits").value = "2";
      showToast("Emergency request saved and automated calls initiated.", "success");
    } catch (err) {
      if (err.data && err.data.field_errors) {
        showFieldErrors(form, err.data.field_errors);
      }
      showToast(err.message, "error");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Submit Emergency Request & Initiate Donor Calls";
    }
  });
});
