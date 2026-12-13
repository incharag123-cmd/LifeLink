/* Interactive Blood Compatibility Explorer on Awareness page */

document.addEventListener("DOMContentLoaded", () => {
  const { escapeHtml } = window.LifeLink;

  const COMPATIBILITY = {
    "O-": {
      donateTo: ["O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"],
      receiveFrom: ["O-"],
      note: "Universal Red Cell Donor — O- red cells can be transfused safely to any patient in emergencies.",
    },
    "O+": {
      donateTo: ["O+", "A+", "B+", "AB+"],
      receiveFrom: ["O+", "O-"],
      note: "Most common blood group; critical for Rh-positive trauma and surgical transfusions.",
    },
    "A-": {
      donateTo: ["A-", "A+", "AB-", "AB+"],
      receiveFrom: ["A-", "O-"],
      note: "Can donate red cells to both A and AB groups regardless of Rh factor.",
    },
    "A+": {
      donateTo: ["A+", "AB+"],
      receiveFrom: ["A+", "A-", "O+", "O-"],
      note: "Second most common blood type; constantly needed by community hospitals.",
    },
    "B-": {
      donateTo: ["B-", "B+", "AB-", "AB+"],
      receiveFrom: ["B-", "O-"],
      note: "Rare Rh-negative type; essential for B- and AB- patients.",
    },
    "B+": {
      donateTo: ["B+", "AB+"],
      receiveFrom: ["B+", "B-", "O+", "O-"],
      note: "Can donate to B+ and AB+ recipients and receive from all B and O types.",
    },
    "AB-": {
      donateTo: ["AB-", "AB+"],
      receiveFrom: ["AB-", "A-", "B-", "O-"],
      note: "Rarest blood type; can receive red cells from any Rh-negative donor.",
    },
    "AB+": {
      donateTo: ["AB+"],
      receiveFrom: ["O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"],
      note: "Universal Red Cell Recipient — can safely receive red blood cells from any blood group.",
    },
  };

  const selectorBar = document.getElementById("compatSelectorBar");
  const panel = document.getElementById("compatResultPanel");

  function renderGroup(group) {
    const info = COMPATIBILITY[group];
    if (!info) return;

    panel.innerHTML = `
      <div class="compat-box">
        <h3><span class="blood-pill">${escapeHtml(group)}</span> Can Donate Red Cells To:</h3>
        <div class="pill-list">
          ${info.donateTo.map((g) => `<span class="blood-pill">${escapeHtml(g)}</span>`).join("")}
        </div>
        <p class="muted-text" style="margin-top:0.85rem;">${escapeHtml(info.note)}</p>
      </div>
      <div class="compat-box">
        <h3><span class="blood-pill">${escapeHtml(group)}</span> Can Receive Red Cells From:</h3>
        <div class="pill-list">
          ${info.receiveFrom.map((g) => `<span class="code-tag" style="font-size:0.95rem; padding:0.35rem 0.7rem;">${escapeHtml(g)}</span>`).join("")}
        </div>
        <div style="margin-top:1rem;">
          <a href="/find-donors?blood_group=${encodeURIComponent(group)}" class="btn btn-primary btn-sm">
            Find Compatible ${escapeHtml(group)} Donors
          </a>
        </div>
      </div>
    `;
  }

  selectorBar.querySelectorAll(".blood-select-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectorBar.querySelectorAll(".blood-select-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderGroup(btn.dataset.group);
    });
  });

  renderGroup("O-");
});
