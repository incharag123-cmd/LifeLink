/* Donor registration (with GPS picker & consent) and self-service availability portal */

document.addEventListener("DOMContentLoaded", () => {
  const { apiFetch, escapeHtml, showToast, clearFieldErrors, showFieldErrors, statusBadgeClass } =
    window.LifeLink;

  const regForm = document.getElementById("donorRegisterForm");
  const regSuccessBox = document.getElementById("registerSuccessBox");
  const regLatInput = document.getElementById("regLatitude");
  const regLngInput = document.getElementById("regLongitude");

  // Interactive Leaflet GPS Picker on Registration Form
  let regMap = null;
  let regMarker = null;
  const mapEl = document.getElementById("regMap");
  if (mapEl && window.L) {
    regMap = L.map("regMap").setView([20.5937, 78.9629], 4);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(regMap);

    function setRegPin(lat, lng, zoom = 13) {
      const fLat = Number(lat).toFixed(6);
      const fLng = Number(lng).toFixed(6);
      regLatInput.value = fLat;
      regLngInput.value = fLng;
      if (regMarker) {
        regMarker.setLatLng([lat, lng]);
      } else {
        regMarker = L.marker([lat, lng]).addTo(regMap);
      }
      regMap.setView([lat, lng], zoom);
    }

    regMap.on("click", (e) => {
      setRegPin(e.latlng.lat, e.latlng.lng, Math.max(regMap.getZoom(), 13));
    });

    const detectBtn = document.getElementById("detectRegGpsBtn");
    if (detectBtn) {
      detectBtn.addEventListener("click", () => {
        if (!navigator.geolocation) {
          showToast("Geolocation is not supported by your browser. Click the map to set your location.", "error");
          return;
        }
        detectBtn.disabled = true;
        detectBtn.textContent = "Detecting...";
        navigator.geolocation.getCurrentPosition(
          (pos) => {
            setRegPin(pos.coords.latitude, pos.coords.longitude, 14);
            showToast("GPS coordinates captured.", "success");
            detectBtn.disabled = false;
            detectBtn.textContent = "Detect My GPS";
          },
          () => {
            showToast("Location permission denied or unavailable. Click the map to select your area.", "error");
            detectBtn.disabled = false;
            detectBtn.textContent = "Detect My GPS";
          },
          { enableHighAccuracy: true, timeout: 8000 }
        );
      });
    }
  }

  if (regForm) {
    regForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearFieldErrors(regForm);
      regSuccessBox.classList.add("hidden");

      const submitBtn = document.getElementById("registerSubmitBtn");
      submitBtn.disabled = true;
      submitBtn.textContent = "Registering...";

      const payload = {
        full_name: document.getElementById("regFullName").value.trim(),
        mobile: document.getElementById("regMobile").value.trim(),
        email: document.getElementById("regEmail").value.trim(),
        blood_group: document.getElementById("regBloodGroup").value,
        age: document.getElementById("regAge").value,
        age_eligibility_confirmed: document.getElementById("regAgeConfirm").checked,
        availability_status: document.getElementById("regAvailability").value,
        city: document.getElementById("regCity").value.trim(),
        area: document.getElementById("regArea").value.trim(),
        latitude: regLatInput.value.trim(),
        longitude: regLngInput.value.trim(),
        last_donated_date: document.getElementById("regLastDonated").value,
        webhook_url: document.getElementById("regWebhook").value.trim(),
        call_consent: document.getElementById("regCallConsent").checked,
        sms_fallback_consent: document.getElementById("regSmsFallback").checked,
        location_share_consent: document.getElementById("regLocationShareConsent").checked,
        internet_notify_pref: document.getElementById("regInternetNotify").checked,
      };

      try {
        const res = await apiFetch("/api/donors", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        const d = res.donor;
        regSuccessBox.innerHTML = `
          <strong>Registration Confirmed!</strong><br>
          Welcome, <strong>${escapeHtml(d.full_name)}</strong> (${escapeHtml(d.blood_group)}).
          Your Donor ID is <span class="code-tag">${escapeHtml(d.donor_code)}</span>.<br>
          <small>Save your Donor ID and Phone Number to update your availability anytime under <em>Manage Availability &amp; Alerts</em>.</small>
        `;
        regSuccessBox.classList.remove("hidden");
        regForm.reset();
        document.getElementById("regCallConsent").checked = true;
        document.getElementById("regSmsFallback").checked = true;
        document.getElementById("regLocationShareConsent").checked = true;
        document.getElementById("regInternetNotify").checked = true;
        showToast("Donor registered successfully!", "success");
      } catch (err) {
        if (err.data && err.data.field_errors) {
          showFieldErrors(regForm, err.data.field_errors);
        }
        showToast(err.message, "error");
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Complete Donor Registration";
      }
    });
  }

  // Tab 2: Donor Self-Service Lookup & Availability Update
  let verifiedCreds = null;
  const lookupForm = document.getElementById("donorLookupForm");
  const portalArea = document.getElementById("donorPortalArea");
  const selfUpdateForm = document.getElementById("donorSelfUpdateForm");

  function renderDonorInbox(alerts, calls) {
    const inboxEl = document.getElementById("donorAlertsInbox");
    const callHtml = (calls || [])
      .map(
        (c) => `
        <div class="inbox-item">
          <div class="request-feed-top">
            <span class="code-tag">${escapeHtml(c.request_code)}</span>
            <span class="status-badge ${statusBadgeClass(c.call_status)}">Call: ${escapeHtml(c.call_status)}</span>
          </div>
          <strong style="display:block; margin-top:0.3rem;">Voice Call (${escapeHtml(c.provider)}) — ${escapeHtml(c.hospital_name)}</strong>
          <small class="muted-text">
            Blood Group: ${escapeHtml(c.required_blood_group)} &bull;
            Keypad Response: <strong>${escapeHtml(c.donor_response)}</strong>
            ${c.sms_fallback_triggered ? " &bull; SMS Fallback Sent" : ""}
          </small>
        </div>
      `
      )
      .join("");

    const alertHtml = (alerts || [])
      .map(
        (a) => `
        <div class="inbox-item">
          <div class="request-feed-top">
            <span class="code-tag">${escapeHtml(a.request_code)}</span>
            <span class="status-badge ${statusBadgeClass(a.donor_response)}">${escapeHtml(a.donor_response)}</span>
          </div>
          <strong style="display:block; margin-top:0.35rem;">${escapeHtml(a.title)}</strong>
          <p class="muted-text" style="margin:0.3rem 0; white-space:pre-line;">${escapeHtml(a.body)}</p>
          <small class="muted-text">Channel: ${escapeHtml(a.delivery_channel)} &bull; ${escapeHtml(a.created_at)}</small>
          <div class="inbox-actions">
            <button type="button" class="btn btn-primary btn-sm alert-resp-btn" data-alert-id="${a.id}" data-response="Accepted">
              I Can Donate
            </button>
            <button type="button" class="btn btn-secondary btn-sm alert-resp-btn" data-alert-id="${a.id}" data-response="Unavailable">
              Unavailable
            </button>
          </div>
        </div>
      `
      )
      .join("");

    if (!callHtml && !alertHtml) {
      inboxEl.innerHTML = `<p class="muted-text">No emergency calls or alerts received yet.</p>`;
      return;
    }

    inboxEl.innerHTML = callHtml + alertHtml;

    inboxEl.querySelectorAll(".alert-resp-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!verifiedCreds) return;
        try {
          const res = await apiFetch("/api/donors/alert-response", {
            method: "POST",
            body: JSON.stringify({
              donor_code: verifiedCreds.donor_code,
              verify_mobile: verifiedCreds.mobile,
              alert_id: Number(btn.dataset.alertId),
              response: btn.dataset.response,
            }),
          });
          showToast(res.message, "success");
          await refreshPortal();
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });
  }

  async function loadPortal(identifier, mobile) {
    const data = await apiFetch("/api/donors/lookup", {
      method: "POST",
      body: JSON.stringify({ identifier, mobile }),
    });
    const d = data.donor;
    verifiedCreds = { donor_code: d.donor_code, mobile: d.mobile };

    document.getElementById("portalBloodBadge").textContent = d.blood_group;
    document.getElementById("portalDonorName").textContent = d.full_name;
    document.getElementById("portalDonorCode").textContent = d.donor_code;
    document.getElementById("updAvailability").value = d.availability_status;
    document.getElementById("updLastDonated").value = d.last_donated_date || "";
    document.getElementById("updCity").value = d.city;
    document.getElementById("updArea").value = d.area || "";
    document.getElementById("updLatitude").value = d.latitude ?? "";
    document.getElementById("updLongitude").value = d.longitude ?? "";
    document.getElementById("updCallConsent").checked = d.call_consent;
    document.getElementById("updSmsConsent").checked = d.sms_fallback_consent;
    document.getElementById("updLocationShareConsent").checked = d.location_share_consent;
    document.getElementById("updInternetPref").checked = d.internet_notify_pref;

    renderDonorInbox(data.alerts, data.calls);
    portalArea.classList.remove("hidden");
  }

  async function refreshPortal() {
    if (!verifiedCreds) return;
    await loadPortal(verifiedCreds.donor_code, verifiedCreds.mobile);
  }

  const updGpsBtn = document.getElementById("detectUpdGpsBtn");
  if (updGpsBtn) {
    updGpsBtn.addEventListener("click", () => {
      if (!navigator.geolocation) {
        showToast("Geolocation is not supported by your browser.", "error");
        return;
      }
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          document.getElementById("updLatitude").value = pos.coords.latitude.toFixed(6);
          document.getElementById("updLongitude").value = pos.coords.longitude.toFixed(6);
          showToast("Updated GPS coordinates ready to save.", "success");
        },
        () => showToast("Unable to access GPS location.", "error")
      );
    });
  }

  if (lookupForm) {
    lookupForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const identifier = document.getElementById("lookupIdentifier").value.trim();
      const mobile = document.getElementById("lookupMobile").value.trim();
      try {
        await loadPortal(identifier, mobile);
        showToast("Donor profile loaded.", "success");
      } catch (err) {
        portalArea.classList.add("hidden");
        showToast(err.message, "error");
      }
    });
  }

  if (selfUpdateForm) {
    selfUpdateForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!verifiedCreds) return;
      try {
        const res = await apiFetch("/api/donors/self-update", {
          method: "PATCH",
          body: JSON.stringify({
            donor_code: verifiedCreds.donor_code,
            verify_mobile: verifiedCreds.mobile,
            availability_status: document.getElementById("updAvailability").value,
            last_donated_date: document.getElementById("updLastDonated").value,
            city: document.getElementById("updCity").value.trim(),
            area: document.getElementById("updArea").value.trim(),
            latitude: document.getElementById("updLatitude").value.trim(),
            longitude: document.getElementById("updLongitude").value.trim(),
            call_consent: document.getElementById("updCallConsent").checked,
            sms_fallback_consent: document.getElementById("updSmsConsent").checked,
            location_share_consent: document.getElementById("updLocationShareConsent").checked,
            internet_notify_pref: document.getElementById("updInternetPref").checked,
          }),
        });
        showToast(res.message, "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }
});
