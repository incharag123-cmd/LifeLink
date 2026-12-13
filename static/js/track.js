/* Emergency request tracking lookup and live status display */

document.addEventListener("DOMContentLoaded", async () => {
  const { apiFetch, escapeHtml, showToast, statusBadgeClass } = window.LifeLink;

  const trackForm = document.getElementById("trackForm");
  const codeInput = document.getElementById("trackCodeInput");
  const resultArea = document.getElementById("trackResultArea");
  const recentContainer = document.getElementById("trackRecentTableContainer");

  async function lookupCode(code) {
    if (!code) return;
    try {
      const data = await apiFetch(`/api/requests/track/${encodeURIComponent(code)}`);
      const r = data.request;
      const nb = data.notification_breakdown;
      const dr = data.donor_responses;
      const pct = Math.min(100, Math.round((r.units_fulfilled / Math.max(1, r.units_required)) * 100));

      resultArea.innerHTML = `
        <div class="card">
          <div class="card-header-row">
            <div>
              <span class="code-tag">${escapeHtml(r.request_code)}</span>
              <span class="blood-pill" style="margin-left:0.4rem;">${escapeHtml(r.required_blood_group)}</span>
              <h2 style="margin-top:0.5rem;">${escapeHtml(r.patient_name)} — ${escapeHtml(r.hospital_name)}</h2>
            </div>
            <span class="status-badge ${statusBadgeClass(r.status)}">${escapeHtml(r.status)}</span>
          </div>

          <p class="muted-text">${escapeHtml(r.description)}</p>
          <p>
            <strong>Location:</strong> ${escapeHtml(r.location)}, ${escapeHtml(r.city)} &bull;
            <strong>Contact:</strong> <a href="tel:${escapeHtml(r.contact_number)}">${escapeHtml(r.contact_number)}</a> &bull;
            <strong>Urgency:</strong> ${escapeHtml(r.urgency_level)}
          </p>

          <div style="margin:1rem 0;">
            <div style="display:flex; justify-content:space-between; font-size:0.88rem; margin-bottom:0.35rem;">
              <strong>Units Fulfilled Progress</strong>
              <span>${r.units_fulfilled} / ${r.units_required} units (${pct}%)</span>
            </div>
            <div style="height:10px; background:var(--grey-200); border-radius:999px; overflow:hidden;">
              <div style="height:100%; width:${pct}%; background:var(--red-primary);"></div>
            </div>
          </div>

          <div class="stats-mini-grid admin-metrics">
            <div class="stat-tile">
              <span class="stat-value">${r.matched_donors_count}</span>
              <span class="stat-label">Matched Donors</span>
            </div>
            <div class="stat-tile stat-tile-accent">
              <span class="stat-value">${nb.calls_initiated || 0}</span>
              <span class="stat-label">Voice Calls Initiated</span>
            </div>
            <div class="stat-tile">
              <span class="stat-value">${nb.sms_fallback_delivered}</span>
              <span class="stat-label">SMS Sent / Fallback</span>
            </div>
            <div class="stat-tile">
              <span class="stat-value">${dr.accepted}</span>
              <span class="stat-label">Donors Accepted</span>
            </div>
          </div>
          <small class="muted-text" style="display:block; margin-top:0.75rem;">
            Skipped due to missing consent: ${nb.skipped_no_consent} &bull; Failed deliveries: ${nb.failed} &bull; Created: ${escapeHtml(r.created_at)}
          </small>
        </div>
      `;
      resultArea.classList.remove("hidden");
    } catch (err) {
      resultArea.classList.add("hidden");
      showToast(err.message, "error");
    }
  }

  async function loadRecentTable() {
    try {
      const data = await apiFetch("/api/requests/recent?limit=15");
      if (!data.requests.length) {
        recentContainer.innerHTML = `<p class="muted-text">No emergency requests found.</p>`;
        return;
      }
      recentContainer.innerHTML = `
        <table class="data-table">
          <thead>
            <tr>
              <th>Code</th>
              <th>Patient &amp; Hospital</th>
              <th>Group</th>
              <th>City</th>
              <th>Units</th>
              <th>Status</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            ${data.requests
              .map(
                (r) => `
              <tr>
                <td><span class="code-tag">${escapeHtml(r.request_code)}</span></td>
                <td><strong>${escapeHtml(r.patient_name)}</strong><br><small class="muted-text">${escapeHtml(r.hospital_name)}</small></td>
                <td><span class="blood-pill">${escapeHtml(r.required_blood_group)}</span></td>
                <td>${escapeHtml(r.city)}</td>
                <td>${r.units_fulfilled}/${r.units_required}</td>
                <td><span class="status-badge ${statusBadgeClass(r.status)}">${escapeHtml(r.status)}</span></td>
                <td><button type="button" class="btn btn-secondary btn-sm quick-track-btn" data-code="${escapeHtml(r.request_code)}">Track</button></td>
              </tr>
            `
              )
              .join("")}
          </tbody>
        </table>
      `;
      recentContainer.querySelectorAll(".quick-track-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          codeInput.value = btn.dataset.code;
          lookupCode(btn.dataset.code);
          window.scrollTo({ top: 0, behavior: "smooth" });
        });
      });
    } catch (err) {
      recentContainer.innerHTML = `<p class="muted-text">Unable to load recent requests.</p>`;
    }
  }

  trackForm.addEventListener("submit", (e) => {
    e.preventDefault();
    lookupCode(codeInput.value.trim());
  });

  await loadRecentTable();

  const params = new URLSearchParams(window.location.search);
  const initialCode = params.get("code");
  if (initialCode) {
    codeInput.value = initialCode;
    await lookupCode(initialCode);
  }
});
