/* Admin Dashboard: KPI Summary, Blood Group Counts, Donor/Request CRUD, Call & SMS Callback Monitor */

document.addEventListener("DOMContentLoaded", async () => {
  const { apiFetch, escapeHtml, showToast, statusBadgeClass } = window.LifeLink;

  const loginCard = document.getElementById("adminLoginCard");
  const dashboardArea = document.getElementById("adminDashboardArea");
  const loginForm = document.getElementById("adminLoginForm");
  const logoutBtn = document.getElementById("adminLogoutBtn");
  const refreshBtn = document.getElementById("refreshAdminBtn");

  async function checkSession() {
    const sess = await apiFetch("/api/admin/session");
    if (sess.authenticated) {
      document.getElementById("adminUserLabel").textContent = sess.username;
      loginCard.classList.add("hidden");
      dashboardArea.classList.remove("hidden");
      await loadAllAdminData();
    } else {
      loginCard.classList.remove("hidden");
      dashboardArea.classList.add("hidden");
    }
  }

  async function loadSummary() {
    const s = await apiFetch("/api/admin/summary");
    document.getElementById("admProviderLabel").textContent = s.telephony_provider;
    document.getElementById("admStatDonors").textContent = s.total_donors;
    document.getElementById("admStatActiveRequests").textContent = s.active_requests;
    document.getElementById("admStatSuccessfulCalls").textContent = s.calls.successful;
    document.getElementById("admStatSmsCount").textContent = s.sms.delivered_or_sent;

    document.getElementById("admRespAccepted").textContent = s.donor_responses.accepted;
    document.getElementById("admRespUnavailable").textContent = s.donor_responses.unavailable;
    document.getElementById("admRespDonated").textContent = s.donor_responses.recently_donated;
    document.getElementById("admRespPending").textContent = s.donor_responses.pending;

    const bgGrid = document.getElementById("admBloodCountsGrid");
    bgGrid.innerHTML = s.blood_group_counts
      .map(
        (b) => `
        <div class="blood-card">
          <div class="blood-card-type">${escapeHtml(b.blood_group)}</div>
          <div class="blood-card-count">${b.total}</div>
          <div class="blood-card-sub">${b.available} avail</div>
        </div>
      `
      )
      .join("");
  }

  async function loadDonors() {
    const qs = new URLSearchParams();
    const q = document.getElementById("admDonorSearch").value.trim();
    const bg = document.getElementById("admDonorBlood").value;
    const avail = document.getElementById("admDonorAvail").value;
    if (q) qs.set("q", q);
    if (bg) qs.set("blood_group", bg);
    if (avail) qs.set("availability", avail);

    const data = await apiFetch(`/api/admin/donors?${qs.toString()}`);
    const tbody = document.getElementById("admDonorsTableBody");

    if (!data.donors.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="muted-text">No registered donors match the current filter.</td></tr>`;
      return;
    }

    tbody.innerHTML = data.donors
      .map(
        (d) => `
        <tr>
          <td><span class="code-tag">${escapeHtml(d.donor_code)}</span></td>
          <td><strong>${escapeHtml(d.full_name)}</strong><br><small class="muted-text">Age ${d.age}</small></td>
          <td><span class="blood-pill">${escapeHtml(d.blood_group)}</span></td>
          <td>
            ${escapeHtml(d.city)} &bull; ${escapeHtml(d.area || d.location)}
            <br><small class="muted-text">${d.latitude !== null && d.longitude !== null ? `GPS: ${Number(d.latitude).toFixed(4)}, ${Number(d.longitude).toFixed(4)}` : "No GPS"}</small>
          </td>
          <td>${escapeHtml(d.mobile)}<br><small class="muted-text">${escapeHtml(d.email)}</small></td>
          <td>
            <small>
              Calls: <strong>${d.call_consent ? "Yes" : "No"}</strong><br>
              SMS: <strong>${d.sms_fallback_consent ? "Yes" : "No"}</strong><br>
              Loc Zone: <strong>${d.location_share_consent ? "Yes" : "No"}</strong>
            </small>
          </td>
          <td>
            <select class="adm-donor-avail-select" data-id="${d.id}">
              <option value="Available" ${d.availability_status === "Available" ? "selected" : ""}>Available</option>
              <option value="Temporarily Unavailable" ${d.availability_status === "Temporarily Unavailable" ? "selected" : ""}>Temporarily Unavailable</option>
              <option value="Recently Donated" ${d.availability_status === "Recently Donated" ? "selected" : ""}>Recently Donated</option>
            </select>
          </td>
          <td>
            <button type="button" class="btn btn-danger-outline btn-sm adm-del-donor-btn" data-id="${d.id}">Delete</button>
          </td>
        </tr>
      `
      )
      .join("");

    tbody.querySelectorAll(".adm-donor-avail-select").forEach((sel) => {
      sel.addEventListener("change", async () => {
        try {
          await apiFetch(`/api/admin/donors/${sel.dataset.id}`, {
            method: "PATCH",
            body: JSON.stringify({ availability_status: sel.value }),
          });
          showToast("Donor availability updated.", "success");
          await Promise.all([loadSummary(), loadDonors()]);
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });

    tbody.querySelectorAll(".adm-del-donor-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("Delete this donor record permanently?")) return;
        try {
          await apiFetch(`/api/admin/donors/${btn.dataset.id}`, { method: "DELETE" });
          showToast("Donor deleted.", "success");
          await Promise.all([loadSummary(), loadDonors()]);
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });
  }

  async function loadRequests() {
    const status = document.getElementById("admReqStatusFilter").value;
    const qs = status ? `?status=${encodeURIComponent(status)}` : "";
    const data = await apiFetch(`/api/admin/requests${qs}`);

    const tbody = document.getElementById("admRequestsTableBody");
    if (!data.requests.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="muted-text">No emergency requests found.</td></tr>`;
      return;
    }

    tbody.innerHTML = data.requests
      .map(
        (r) => `
        <tr>
          <td><span class="code-tag">${escapeHtml(r.request_code)}</span></td>
          <td>
            <strong>${escapeHtml(r.patient_name)}</strong><br>
            <small class="muted-text">${escapeHtml(r.hospital_name)}, ${escapeHtml(r.city)}</small>
          </td>
          <td><span class="blood-pill">${escapeHtml(r.required_blood_group)}</span></td>
          <td>
            <input type="number" min="0" max="${r.units_required}" value="${r.units_fulfilled}"
                   class="adm-units-input" data-id="${r.id}" style="width:64px;"> / ${r.units_required}
          </td>
          <td><span class="status-badge ${statusBadgeClass(r.urgency_level)}">${escapeHtml(r.urgency_level)}</span></td>
          <td>${r.alerts_sent_count} sent<br><small class="muted-text">${r.matched_donors_count} matched</small></td>
          <td>
            <select class="adm-req-status-select" data-id="${r.id}">
              <option value="Open" ${r.status === "Open" ? "selected" : ""}>Open</option>
              <option value="In Progress" ${r.status === "In Progress" ? "selected" : ""}>In Progress</option>
              <option value="Fulfilled" ${r.status === "Fulfilled" ? "selected" : ""}>Fulfilled</option>
              <option value="Cancelled" ${r.status === "Cancelled" ? "selected" : ""}>Cancelled</option>
            </select>
          </td>
          <td style="display:flex; flex-wrap:wrap; gap:0.35rem;">
            <button type="button" class="btn btn-secondary btn-sm adm-realert-btn" data-id="${r.id}" data-sim="false">Re-Alert</button>
            <button type="button" class="btn btn-danger-outline btn-sm adm-del-req-btn" data-id="${r.id}">Delete</button>
          </td>
        </tr>
      `
      )
      .join("");

    tbody.querySelectorAll(".adm-req-status-select").forEach((sel) => {
      sel.addEventListener("change", async () => {
        try {
          await apiFetch(`/api/admin/requests/${sel.dataset.id}`, {
            method: "PATCH",
            body: JSON.stringify({ status: sel.value }),
          });
          showToast("Request status updated.", "success");
          await Promise.all([loadSummary(), loadRequests()]);
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });

    tbody.querySelectorAll(".adm-units-input").forEach((inp) => {
      inp.addEventListener("change", async () => {
        try {
          await apiFetch(`/api/admin/requests/${inp.dataset.id}`, {
            method: "PATCH",
            body: JSON.stringify({ units_fulfilled: Number(inp.value) }),
          });
          showToast("Fulfilled units updated.", "success");
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });

    tbody.querySelectorAll(".adm-realert-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const res = await apiFetch(`/api/admin/requests/${btn.dataset.id}/re-alert`, {
            method: "POST",
            body: JSON.stringify({ simulate_internet_failure: false }),
          });
          const s = res.alert_summary;
          showToast(
            `Calls initiated: ${s.calls_initiated}, SMS: ${s.delivered_sms_fallback}, Skipped (dedup/consent): ${s.skipped_duplicate + s.skipped_no_consent}.`,
            "success"
          );
          await loadAllAdminData();
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });

    tbody.querySelectorAll(".adm-del-req-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("Delete this emergency request and its call/SMS logs?")) return;
        try {
          await apiFetch(`/api/admin/requests/${btn.dataset.id}`, { method: "DELETE" });
          showToast("Emergency request deleted.", "success");
          await loadAllAdminData();
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });
  }

  async function loadNotifications() {
    const data = await apiFetch("/api/admin/notifications");

    const callsBody = document.getElementById("admCallsTableBody");
    if (!data.call_logs.length) {
      callsBody.innerHTML = `<tr><td colspan="8" class="muted-text">No automated voice calls logged yet.</td></tr>`;
    } else {
      callsBody.innerHTML = data.call_logs
        .map(
          (c) => `
          <tr>
            <td><small>${escapeHtml(c.created_at)}</small></td>
            <td><span class="code-tag">${escapeHtml(c.request_code)}</span><br><small>${escapeHtml(c.required_blood_group)}</small></td>
            <td><strong>${escapeHtml(c.donor_name)}</strong><br><small>${escapeHtml(c.donor_code)}</small></td>
            <td>${escapeHtml(c.provider)}<br><small class="code-tag">${escapeHtml(c.provider_call_sid || "—")}</small></td>
            <td>
              <span class="status-badge ${statusBadgeClass(c.call_status)}">${escapeHtml(c.call_status)}</span>
              ${c.failure_reason ? `<br><small class="muted-text">${escapeHtml(c.failure_reason)}</small>` : ""}
            </td>
            <td>
              <span class="status-badge ${statusBadgeClass(c.donor_response)}">${escapeHtml(c.donor_response)}</span>
              ${c.dtmf_digit ? `<br><small>Key: ${escapeHtml(c.dtmf_digit)}</small>` : ""}
            </td>
            <td>${c.sms_fallback_triggered ? "<strong>Yes (Triggered)</strong>" : "No"}</td>
            <td style="display:flex; flex-wrap:wrap; gap:0.3rem;">
              <button type="button" class="btn btn-secondary btn-sm adm-cb-btn" data-id="${c.id}" data-digits="1">Key 1 (Accept)</button>
              <button type="button" class="btn btn-secondary btn-sm adm-cb-btn" data-id="${c.id}" data-digits="2">Key 2 (Unavail)</button>
              <button type="button" class="btn btn-danger-outline btn-sm adm-cb-btn" data-id="${c.id}" data-status="busy">Busy &rarr; SMS</button>
              <button type="button" class="btn btn-danger-outline btn-sm adm-cb-btn" data-id="${c.id}" data-status="failed">Failed &rarr; SMS</button>
            </td>
          </tr>
        `
        )
        .join("");

      callsBody.querySelectorAll(".adm-cb-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const body = {};
          if (btn.dataset.digits) body.digits = btn.dataset.digits;
          if (btn.dataset.status) body.call_status = btn.dataset.status;
          try {
            const res = await apiFetch(`/api/admin/calls/${btn.dataset.id}/simulate-callback`, {
              method: "POST",
              body: JSON.stringify(body),
            });
            showToast(res.message, "success");
            await loadAllAdminData();
          } catch (err) {
            showToast(err.message, "error");
          }
        });
      });
    }

    const smsBody = document.getElementById("admSmsTableBody");
    if (!data.sms_outbox.length) {
      smsBody.innerHTML = `<tr><td colspan="7" class="muted-text">No SMS notifications dispatched yet.</td></tr>`;
    } else {
      smsBody.innerHTML = data.sms_outbox
        .map(
          (s) => `
          <tr>
            <td><small>${escapeHtml(s.created_at)}</small></td>
            <td><span class="code-tag">${escapeHtml(s.request_code)}</span></td>
            <td>${escapeHtml(s.donor_name)} (${escapeHtml(s.donor_code)})</td>
            <td>${escapeHtml(s.recipient_mobile)}</td>
            <td>${escapeHtml(s.provider)}</td>
            <td>
              <span class="status-badge ${statusBadgeClass(s.delivery_status || s.provider_status)}">${escapeHtml(s.delivery_status || s.provider_status)}</span>
              <br><small class="code-tag">${escapeHtml(s.provider_message_id)}</small>
            </td>
            <td><small>${escapeHtml(s.message_text)}</small></td>
          </tr>
        `
        )
        .join("");
    }

    const logsBody = document.getElementById("admLogsTableBody");
    if (!data.notification_logs.length) {
      logsBody.innerHTML = `<tr><td colspan="8" class="muted-text">No audit log events recorded yet.</td></tr>`;
    } else {
      logsBody.innerHTML = data.notification_logs
        .map(
          (l) => `
          <tr>
            <td><small>${escapeHtml(l.created_at)}</small></td>
            <td><span class="code-tag">${escapeHtml(l.request_code)}</span><br><small>${escapeHtml(l.required_blood_group)}</small></td>
            <td><strong>${escapeHtml(l.donor_name)}</strong><br><small>${escapeHtml(l.donor_code)} (${escapeHtml(l.donor_blood_group)})</small></td>
            <td>${escapeHtml(l.match_type)}${l.distance_km !== null && l.distance_km !== undefined ? `<br><small>~${l.distance_km} km</small>` : ""}</td>
            <td>${l.consent_verified ? "Verified" : "<strong>Blocked</strong>"}</td>
            <td>
              ${escapeHtml(l.primary_channel)} (${escapeHtml(l.internet_status)})
              ${l.internet_error ? `<br><small class="muted-text">${escapeHtml(l.internet_error)}</small>` : ""}
            </td>
            <td>${l.fallback_triggered ? `${escapeHtml(l.sms_channel)} (${escapeHtml(l.sms_status)})` : escapeHtml(l.sms_status)}</td>
            <td><span class="status-badge ${statusBadgeClass(l.final_status)}">${escapeHtml(l.final_status)}</span></td>
          </tr>
        `
        )
        .join("");
    }
  }

  async function loadAllAdminData() {
    await Promise.all([loadSummary(), loadDonors(), loadRequests(), loadNotifications()]);
  }

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await apiFetch("/api/admin/login", {
        method: "POST",
        body: JSON.stringify({
          username: document.getElementById("adminUsername").value.trim(),
          password: document.getElementById("adminPassword").value,
        }),
      });
      showToast(res.message, "success");
      loginForm.reset();
      await checkSession();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  logoutBtn.addEventListener("click", async () => {
    await apiFetch("/api/admin/logout", { method: "POST" });
    showToast("Signed out.", "info");
    await checkSession();
  });

  refreshBtn.addEventListener("click", async () => {
    await loadAllAdminData();
    showToast("Dashboard refreshed.", "success");
  });

  document.getElementById("admFilterDonorsBtn").addEventListener("click", loadDonors);
  document.getElementById("admFilterReqsBtn").addEventListener("click", loadRequests);

  await checkSession();
});
