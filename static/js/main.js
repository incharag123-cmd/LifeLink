/* Shared frontend utilities for LifeLink */

window.LifeLink = (function () {
  function escapeHtml(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(message, type = "info") {
    const container = document.getElementById("toastContainer");
    if (!container) return;
    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => {
      toast.remove();
    }, 4500);
  }

  async function apiFetch(url, options = {}) {
    const config = {
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      ...options,
    };
    const response = await fetch(url, config);
    let data = {};
    try {
      data = await response.json();
    } catch (_) {
      data = {};
    }
    if (!response.ok) {
      const error = new Error(data.error || `Request failed (${response.status})`);
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  }

  function clearFieldErrors(formEl) {
    if (!formEl) return;
    formEl.querySelectorAll(".field-error").forEach((el) => {
      el.textContent = "";
    });
  }

  function showFieldErrors(formEl, fieldErrors) {
    if (!formEl || !fieldErrors) return;
    Object.entries(fieldErrors).forEach(([field, msg]) => {
      const span = formEl.querySelector(`[data-error-for="${field}"]`);
      if (span) span.textContent = msg;
    });
  }

  function statusBadgeClass(status) {
    const s = (status || "").toLowerCase();
    if (
      s === "available" ||
      s === "fulfilled" ||
      s === "delivered_internet" ||
      s === "accepted" ||
      s === "completed" ||
      s === "answered" ||
      s === "delivered"
    ) {
      return "status-available";
    }
    if (
      s === "open" ||
      s === "critical" ||
      s === "failed" ||
      s === "busy" ||
      s === "no-answer" ||
      s === "unreachable"
    ) {
      return "status-open";
    }
    if (
      s === "in progress" ||
      s === "high" ||
      s === "delivered_sms_fallback" ||
      s === "call_initiated" ||
      s === "initiated" ||
      s === "queued"
    ) {
      return "status-progress";
    }
    return "status-muted";
  }

  function initTabs() {
    document.querySelectorAll(".tabs-bar").forEach((bar) => {
      const buttons = bar.querySelectorAll(".tab-btn");
      buttons.forEach((btn) => {
        btn.addEventListener("click", () => {
          const targetId = btn.dataset.tab;
          buttons.forEach((b) => {
            b.classList.remove("active");
            b.setAttribute("aria-selected", "false");
          });
          btn.classList.add("active");
          btn.setAttribute("aria-selected", "true");

          const parent = bar.parentElement;
          parent.querySelectorAll(".tab-panel").forEach((panel) => {
            panel.classList.toggle("active", panel.id === targetId);
          });
        });
      });
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    const navToggle = document.getElementById("navToggle");
    const mainNav = document.getElementById("mainNav");
    if (navToggle && mainNav) {
      navToggle.addEventListener("click", () => {
        const isOpen = mainNav.classList.toggle("open");
        navToggle.setAttribute("aria-expanded", String(isOpen));
      });
    }
    initTabs();
  });

  return {
    escapeHtml,
    showToast,
    apiFetch,
    clearFieldErrors,
    showFieldErrors,
    statusBadgeClass,
  };
})();
