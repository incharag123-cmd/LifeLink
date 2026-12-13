/* GPS-based Donor Finder with Leaflet interactive map and strict privacy protection */

document.addEventListener("DOMContentLoaded", async () => {
  const { apiFetch, escapeHtml, showToast, statusBadgeClass } = window.LifeLink;

  const form = document.getElementById("donorSearchForm");
  const bloodSelect = document.getElementById("searchBloodGroup");
  const radiusSelect = document.getElementById("searchRadius");
  const cityInput = document.getElementById("searchCity");
  const availSelect = document.getElementById("searchAvailability");
  const compatCheckbox = document.getElementById("includeCompatible");
  const resetBtn = document.getElementById("resetSearchBtn");
  const useLocationBtn = document.getElementById("useMyLocationBtn");
  const clearGpsBtn = document.getElementById("clearGpsBtn");
  const gpsStatusLabel = document.getElementById("gpsStatusLabel");
  const resultsGrid = document.getElementById("donorResultsGrid");
  const countPill = document.getElementById("donorResultCount");

  let searchLat = null;
  let searchLng = null;

  // Initialize Leaflet Interactive Map
  let map = null;
  let searchMarker = null;
  let radiusCircle = null;
  let donorLayerGroup = null;

  if (window.L && document.getElementById("donorMap")) {
    map = L.map("donorMap").setView([20.5937, 78.9629], 5);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(map);
    donorLayerGroup = L.layerGroup().addTo(map);

    map.on("click", (e) => {
      setSearchCoordinates(e.latlng.lat, e.latlng.lng, "Map Pin");
      runSearch();
    });
  }

  function setSearchCoordinates(lat, lng, sourceLabel = "GPS") {
    searchLat = Number(lat);
    searchLng = Number(lng);
    gpsStatusLabel.textContent = `${sourceLabel}: ${searchLat.toFixed(4)}, ${searchLng.toFixed(4)} (Showing ${radiusSelect.value ? `within ${radiusSelect.value} km` : "all distances"})`;
    renderSearchOverlay();
  }

  function renderSearchOverlay() {
    if (!map) return;
    if (searchMarker) {
      map.removeLayer(searchMarker);
      searchMarker = null;
    }
    if (radiusCircle) {
      map.removeLayer(radiusCircle);
      radiusCircle = null;
    }

    if (searchLat !== null && searchLng !== null) {
      searchMarker = L.marker([searchLat, searchLng])
        .addTo(map)
        .bindPopup("<strong>Your Search Center</strong>");
      const radiusKm = Number(radiusSelect.value || 0);
      if (radiusKm > 0) {
        radiusCircle = L.circle([searchLat, searchLng], {
          radius: radiusKm * 1000,
          color: "#c8102e",
          fillColor: "#e11d48",
          fillOpacity: 0.08,
          weight: 2,
        }).addTo(map);
        map.fitBounds(radiusCircle.getBounds(), { padding: [20, 20] });
      } else {
        map.setView([searchLat, searchLng], 11);
      }
    }
  }

  function plotDonorsOnMap(donors) {
    if (!map || !donorLayerGroup) return;
    donorLayerGroup.clearLayers();
    const bounds = [];
    if (searchLat !== null && searchLng !== null) {
      bounds.push([searchLat, searchLng]);
    }

    donors.forEach((d) => {
      if (d.approx_lat === null || d.approx_lng === null) return;
      bounds.push([d.approx_lat, d.approx_lng]);
      const zone = L.circle([d.approx_lat, d.approx_lng], {
        radius: 650,
        color: "#b91c1c",
        fillColor: "#dc2626",
        fillOpacity: 0.22,
        weight: 2,
      }).bindPopup(
        `<strong>${escapeHtml(d.blood_group)} Donor (${escapeHtml(d.donor_code)})</strong><br>` +
          `Area: ${escapeHtml(d.area || d.city)}, ${escapeHtml(d.city)}<br>` +
          `Status: ${escapeHtml(d.availability_status)}` +
          (d.distance_km !== null ? `<br>Approx. Distance: <strong>~${d.distance_km} km</strong>` : "") +
          `<br><small>Approximate zone only — exact home address &amp; phone protected.</small>`
      );
      donorLayerGroup.addLayer(zone);
    });

    if (bounds.length > 0 && !radiusCircle) {
      map.fitBounds(bounds, { padding: [30, 30], maxZoom: 13 });
    }
  }

  // Pre-fill query params if linked from home page
  const params = new URLSearchParams(window.location.search);
  if (params.get("blood_group")) {
    bloodSelect.value = params.get("blood_group").toUpperCase();
  }
  if (params.get("city")) {
    cityInput.value = params.get("city");
  }

  async function loadCitySuggestions() {
    try {
      const stats = await apiFetch("/api/stats");
      const datalist = document.getElementById("citySuggestions");
      datalist.innerHTML = stats.cities
        .map((c) => `<option value="${escapeHtml(c)}">`)
        .join("");
    } catch (_) {
      // Non-blocking
    }
  }

  async function runSearch() {
    const qs = new URLSearchParams();
    if (bloodSelect.value) qs.set("blood_group", bloodSelect.value);
    if (cityInput.value.trim()) qs.set("city", cityInput.value.trim());
    if (availSelect.value) qs.set("availability", availSelect.value);
    qs.set("include_compatible", compatCheckbox.checked ? "true" : "false");
    if (searchLat !== null && searchLng !== null) {
      qs.set("lat", searchLat);
      qs.set("lng", searchLng);
      if (radiusSelect.value) qs.set("radius_km", radiusSelect.value);
    }

    resultsGrid.innerHTML = `<p class="muted-text">Searching donors...</p>`;
    try {
      const data = await apiFetch(`/api/donors?${qs.toString()}`);
      countPill.textContent = `${data.count} matching donor(s)`;
      plotDonorsOnMap(data.donors);

      if (!data.donors.length) {
        resultsGrid.innerHTML = `
          <div class="card" style="grid-column: 1 / -1; text-align:center;">
            <h3>No Matching Donors Found</h3>
            <p class="muted-text">Try expanding the distance radius (e.g. 25 km or 50 km), enabling compatible blood types, or submit an <a href="/emergency">Emergency Blood Request</a> to trigger automated calls &amp; SMS.</p>
          </div>
        `;
        return;
      }

      resultsGrid.innerHTML = data.donors

// Show the patient's requested blood group first
const requestedGroup = bloodSelect.value;

const sortedDonors = [...data.donors].sort((a, b) => {
  if (a.blood_group === requestedGroup && b.blood_group !== requestedGroup) {
    return -1;
  }

  if (b.blood_group === requestedGroup && a.blood_group !== requestedGroup) {
    return 1;
  }

  return 0;
});

// Display donors in a five-column table
resultsGrid.innerHTML = `
  <div class="donor-table-wrap">
    <table class="donor-table">
      <thead>
        <tr>
          <th>Blood Group</th>
          <th>Availability</th>
          <th>Name</th>
          <th>Area</th>
          <th>Request</th>
        </tr>
      </thead>

      <tbody>
        ${sortedDonors.map((d) => `
          <tr>
            <td>
              <span class="blood-pill">${escapeHtml(d.blood_group)}</span>
              ${d.match_label ? `<br><small>${escapeHtml(d.match_label)}</small>` : ""}
            </td>

            <td>
              <span class="status-badge ${statusBadgeClass(d.availability_status)}">
                ${escapeHtml(d.availability_status)}
              </span>
            </td>

            <td>${escapeHtml(d.full_name)}</td>

            <td>${escapeHtml(d.area || "Registered Area")}, ${escapeHtml(d.city)}</td>

            <td>
              <a
                href="/emergency?blood_group=${encodeURIComponent(d.blood_group)}&city=${encodeURIComponent(d.city)}"
                class="btn btn-primary btn-sm">
                Request via Emergency
              </a>
            </td>
          </tr>
        `).join("")}
      </tbody>
    </table>
  </div>
`;

    } catch (err) {
      showToast(err.message, "error");
      resultsGrid.innerHTML = `<p class="muted-text">Unable to search donors right now.</p>`;
    }
  }

  useLocationBtn.addEventListener("click", () => {
    if (!navigator.geolocation) {
      showToast("Geolocation is not supported by your browser. Click on the map to set your location.", "error");
      return;
    }
    useLocationBtn.disabled = true;
    useLocationBtn.textContent = "Locating...";
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setSearchCoordinates(pos.coords.latitude, pos.coords.longitude, "My GPS");
        useLocationBtn.disabled = false;
        useLocationBtn.textContent = "Use My GPS Location";
        runSearch();
      },
      () => {
        showToast("Location permission denied. Click on the map or search by city instead.", "error");
        useLocationBtn.disabled = false;
        useLocationBtn.textContent = "Use My GPS Location";
      },
      { enableHighAccuracy: true, timeout: 8000 }
    );
  });

  clearGpsBtn.addEventListener("click", () => {
    searchLat = null;
    searchLng = null;
    gpsStatusLabel.textContent = "Location cleared — showing all registered areas.";
    renderSearchOverlay();
    runSearch();
  });

  radiusSelect.addEventListener("change", () => {
    if (searchLat !== null && searchLng !== null) {
      setSearchCoordinates(searchLat, searchLng, "Search Center");
      runSearch();
    }
  });

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    runSearch();
  });

  resetBtn.addEventListener("click", () => {
    bloodSelect.value = "";
    cityInput.value = "";
    availSelect.value = "Available";
    radiusSelect.value = "10";
    compatCheckbox.checked = true;
    searchLat = null;
    searchLng = null;
    gpsStatusLabel.textContent = "Location not set — click 'Use My GPS' or click on the map.";
    renderSearchOverlay();
    runSearch();
  });

  await loadCitySuggestions();
  await runSearch();
});
