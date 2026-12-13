/* Home page statistics, blood supply matrix, and live emergency feed */

document.addEventListener("DOMContentLoaded", async () => {
  const { apiFetch, escapeHtml, statusBadgeClass, showToast } = window.LifeLink;

  async function loadHomeStats() {
    try {
      const stats = await apiFetch("/api/stats");
      document.getElementById("statTotalDonors").textContent = stats.total_donors;
      document.getElementById("statAvailableDonors").textContent = stats.available_donors;
      document.getElementById("statActiveRequests").textContent = stats.active_requests;
      document.getElementById("statAlertsDelivered").textContent = stats.alerts_delivered;
      document.getElementById("statFulfilledSummary").textContent =
        `${stats.fulfilled_requests} emergency request(s) fulfilled across ${stats.cities.length} cities`;

      const grid = document.getElementById("bloodGroupGrid");
      grid.innerHTML = stats.blood_group_breakdown
        .map(
          (item) => `
          <a href="/find-donors?blood_group=${encodeURIComponent(item.blood_group)}" class="blood-card">
            <div class="blood-card-type">${escapeHtml(item.blood_group)}</div>
            <div class="blood-card-count">${item.available} Available</div>
            <div class="blood-card-sub">${item.total} registered</div>
          </a>
        `
        )
        .join("");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadRecentRequests() {
    const listEl = document.getElementById("recentRequestsList");
    try {
      const data = await apiFetch("/api/requests/recent?limit=4");
      if (!data.requests.length) {
        listEl.innerHTML = `<p class="muted-text">No emergency blood requests recorded yet.</p>`;
        return;
      }
      listEl.innerHTML = data.requests
        .map(
          (req) => `
          <div class="request-feed-item">
            <div class="request-feed-top">
              <div>
                <span class="blood-pill">${escapeHtml(req.required_blood_group)}</span>
                <strong style="margin-left:0.4rem;">${escapeHtml(req.hospital_name)}</strong>
              </div>
              <span class="status-badge ${statusBadgeClass(req.status)}">${escapeHtml(req.status)}</span>
            </div>
            <div class="muted-text">
              ${escapeHtml(req.city)} &bull; ${req.units_required} unit(s) needed &bull; ${escapeHtml(req.urgency_level)} urgency
            </div>
            <div style="margin-top:0.4rem; display:flex; justify-content:space-between; align-items:center; font-size:0.84rem;">
              <span class="code-tag">${escapeHtml(req.request_code)}</span>
              <a href="/track?code=${encodeURIComponent(req.request_code)}">Track Progress &rarr;</a>
            </div>
          </div>
        `
        )
        .join("");
    } catch (err) {
      listEl.innerHTML = `<p class="muted-text">Unable to load emergency feed right now.</p>`;
    }
  }

  await Promise.all([loadHomeStats(), loadRecentRequests()]);
});
