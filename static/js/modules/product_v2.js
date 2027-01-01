/* Job Hunter Product v2 — non-intrusive helpers for legal footer, feedback, link health, export & account lifecycle. */
(function () {
  "use strict";

  async function safeFetch(url, options) {
    if (typeof window.authFetch === "function") {
      return window.authFetch(url, options);
    }
    return fetch(url, options);
  }

  function showMsg(msg, type) {
    if (typeof window.showToast === "function") {
      window.showToast(msg, type || "info");
    }
  }

  function ensureLegalFooter() {
    if (document.getElementById("jh-legal-footer")) return;
    const footer = document.createElement("footer");
    footer.id = "jh-legal-footer";
    footer.setAttribute("aria-label", "Legal and product links");
    footer.style.cssText =
      "width:100%;padding:18px 20px;margin-top:24px;border-top:1px solid rgba(148,163,184,0.22);" +
      "display:flex;flex-wrap:wrap;gap:14px;align-items:center;justify-content:center;" +
      "font-size:12.5px;color:#64748b;background:transparent;";
    const repoUrl = (document.body && document.body.getAttribute("data-jh-repo-url")) || "";
    const links = [
      { href: "/privacy", text: "Privacy Policy" },
      { href: "/terms", text: "Terms" },
      { href: "/data-deletion", text: "Export & Deletion" },
    ];
    if (repoUrl) {
      links.push({ href: repoUrl, text: "MIT Open Source", external: true });
    }
    links.forEach(function (item, idx) {
      if (idx > 0) {
        const dot = document.createElement("span");
        dot.textContent = "·";
        dot.setAttribute("aria-hidden", "true");
        footer.appendChild(dot);
      }
      const a = document.createElement("a");
      a.href = item.href;
      a.textContent = item.text;
      a.style.cssText = "color:inherit;text-decoration:none;";
      if (item.external) {
        a.target = "_blank";
        a.rel = "noopener noreferrer";
      }
      footer.appendChild(a);
    });
    document.body.appendChild(footer);
  }

  window.JobHunterV2 = {
    submitFeedback: async function (jobId, verdict, reason) {
      try {
        const resp = await safeFetch("/api/jobs/feedback", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ job_id: jobId, verdict: verdict, reason: reason || "" }),
        });
        const data = await resp.json();
        if (resp.ok && data.status === "success") {
          showMsg("Feedback saved. Thank you!", "success");
        } else {
          showMsg(data.message || "Could not save feedback.", "error");
        }
        return data;
      } catch (_err) {
        showMsg("Network error saving feedback.", "error");
        return null;
      }
    },

    verifyJobLink: async function (url) {
      try {
        const resp = await safeFetch("/api/jobs/verify-link", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: url }),
        });
        const data = await resp.json();
        if (resp.ok && data.result) {
          showMsg(data.result.ok ? "Link looks live." : "Link check: " + data.result.reason, data.result.ok ? "success" : "warning");
        }
        return data;
      } catch (_err) {
        showMsg("Could not check job link right now.", "error");
        return null;
      }
    },

    exportAccountData: async function () {
      try {
        const resp = await safeFetch("/api/account/export");
        if (!resp.ok) {
          showMsg("Sign in to export your data.", "error");
          return false;
        }
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "job-hunter-export.json";
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        showMsg("Export downloaded.", "success");
        return true;
      } catch (_err) {
        showMsg("Could not download data export.", "error");
        return false;
      }
    },

    deleteAccountData: async function () {
      const appName = (document.body && document.body.getAttribute("data-jh-app-name")) || "this app";
      const typed = window.prompt("Type DELETE to permanently delete your " + appName + " profile & tracked jobs:");
      if (typed !== "DELETE") return false;
      try {
        const resp = await safeFetch("/api/account", {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ confirm: "DELETE" }),
        });
        const data = await resp.json();
        if (resp.ok && data.status === "success") {
          showMsg("Your account data has been deleted.", "success");
          try {
            window.localStorage.clear();
          } catch (_e) {
            // ignore storage errors
          }
          window.setTimeout(function () {
            window.location.href = "/";
          }, 900);
          return true;
        }
        showMsg(data.message || "Could not delete account data.", "error");
        return false;
      } catch (_err) {
        showMsg("Network error deleting account data.", "error");
        return false;
      }
    },

    getBillingStatus: async function () {
      try {
        const resp = await safeFetch("/api/billing/status");
        if (!resp.ok) return null;
        return await resp.json();
      } catch (_err) {
        return null;
      }
    },

    getCatalogPreview: async function (params) {
      const qs = new URLSearchParams(params || {}).toString();
      const resp = await fetch("/api/catalog/preview" + (qs ? "?" + qs : ""));
      if (!resp.ok) return null;
      return await resp.json();
    },

    requestEmailVerify: async function () {
      try {
        const resp = await safeFetch("/api/email/verify/request", { method: "POST" });
        const data = await resp.json();
        showMsg(data.message || (resp.ok ? "Verification link sent." : "Could not send verification email."), resp.ok ? "success" : "error");
        return data;
      } catch (_err) {
        showMsg("Network error sending verification email.", "error");
        return null;
      }
    },
  };

  async function refreshPlanBadge() {
    const badge = document.getElementById("jh-plan-badge");
    if (!badge) return;
    const status = await window.JobHunterV2.getBillingStatus();
    if (!status || !status.current_plan) return;
    const labels = { free: "Free Plan", pro: "Pro Plan", team: "Team Plan" };
    badge.textContent = labels[status.current_plan] || String(status.current_plan);
  }

  function bindDelegatedControls() {
    document.addEventListener("click", function (evt) {
      const btn = evt.target && evt.target.closest ? evt.target.closest("[data-jh-v2]") : null;
      if (btn) {
        const action = btn.getAttribute("data-jh-v2");
        if (action === "verify-email") window.JobHunterV2.requestEmailVerify();
        else if (action === "export-data") window.JobHunterV2.exportAccountData();
        else if (action === "delete-account") window.JobHunterV2.deleteAccountData();
        return;
      }
      const trigger = evt.target && evt.target.closest ? evt.target.closest('[data-action="open-profile-modal"], [data-action="wizard-goto"], [data-action="wizard-next"]') : null;
      if (trigger) {
        window.setTimeout(refreshPlanBadge, 120);
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      ensureLegalFooter();
      bindDelegatedControls();
    });
  } else {
    ensureLegalFooter();
    bindDelegatedControls();
  }
})();
