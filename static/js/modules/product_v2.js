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

  function renderAdminModal(data) {
    const existing = document.getElementById("jh-admin-modal");
    if (existing) existing.remove();
    const overlay = document.createElement("div");
    overlay.id = "jh-admin-modal";
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-label", "Admin Overview");
    overlay.style.cssText =
      "position:fixed;inset:0;z-index:9999;background:rgba(15,23,42,0.55);" +
      "display:flex;align-items:center;justify-content:center;padding:16px;";
    const card = document.createElement("div");
    card.style.cssText =
      "width:100%;max-width:520px;background:#fff;color:#0f172a;border-radius:14px;" +
      "padding:22px 24px;box-shadow:0 24px 60px rgba(15,23,42,0.22);font-family:Inter,sans-serif;";
    const hdr = document.createElement("div");
    hdr.style.cssText = "display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;";
    const title = document.createElement("h3");
    title.textContent = "Admin Overview";
    title.style.cssText = "margin:0;font-size:18px;";
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.textContent = "×";
    closeBtn.setAttribute("aria-label", "Close admin overview");
    closeBtn.style.cssText = "border:0;background:transparent;font-size:22px;cursor:pointer;color:#64748b;";
    closeBtn.addEventListener("click", function () {
      overlay.remove();
    });
    hdr.appendChild(title);
    hdr.appendChild(closeBtn);
    card.appendChild(hdr);

    const stats = data.stats || {};
    const rows = [
      ["Signed-in Admin", data.admin_email || "—"],
      ["Total Admins", String(data.admin_count || 0)],
      ["User Profiles", String(stats.user_profiles || 0)],
      ["Shared Catalog Jobs", String(stats.jobs || 0)],
      ["Tracked Jobs", String(stats.user_tracked_jobs || 0)],
      ["Pipeline Runs", String(stats.user_pipeline_runs || 0)],
      ["Email Suppressions", String(stats.email_suppressions || 0)],
      ["Email Provider", String(data.email_provider || "—")],
      ["Rate Limiter", data.redis_configured ? "Upstash Redis" : "Memory"],
      ["Analytics", String(data.analytics_backend || "none")],
      ["LLMs Ready", (data.gemini_configured ? "Gemini" : "") + (data.groq_configured ? (data.gemini_configured ? " + Groq" : "Groq") : "") || "None"],
    ];
    rows.forEach(function (pair) {
      const row = document.createElement("div");
      row.style.cssText =
        "display:flex;justify-content:space-between;padding:7px 0;" +
        "border-bottom:1px solid #f1f5f9;font-size:13.5px;";
      const k = document.createElement("span");
      k.style.color = "#64748b";
      k.textContent = pair[0];
      const v = document.createElement("strong");
      v.style.color = "#0f172a";
      v.textContent = pair[1];
      row.appendChild(k);
      row.appendChild(v);
      card.appendChild(row);
    });
    overlay.addEventListener("click", function (evt) {
      if (evt.target === overlay) overlay.remove();
    });
    overlay.appendChild(card);
    document.body.appendChild(overlay);
  }

  async function maybeShowAdminPill() {
    if (document.getElementById("jh-admin-pill")) return;
    try {
      const resp = await safeFetch("/api/auth/user");
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data || !data.user || data.user.is_admin !== true) return;
      const footer = document.getElementById("jh-legal-footer");
      if (!footer) return;
      const dot = document.createElement("span");
      dot.textContent = "·";
      dot.setAttribute("aria-hidden", "true");
      const btn = document.createElement("button");
      btn.id = "jh-admin-pill";
      btn.type = "button";
      btn.textContent = "Admin";
      btn.style.cssText =
        "border:1px solid rgba(79,70,229,0.35);background:rgba(79,70,229,0.08);color:#4f46e5;" +
        "border-radius:999px;padding:2px 10px;font-size:12px;font-weight:600;cursor:pointer;";
      btn.addEventListener("click", async function () {
        const ovResp = await safeFetch("/api/admin/overview");
        if (!ovResp.ok) {
          showMsg("Admin access required.", "error");
          return;
        }
        renderAdminModal(await ovResp.json());
      });
      footer.appendChild(dot);
      footer.appendChild(btn);
    } catch (_err) {
      // ignore unauthenticated visitors
    }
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
      maybeShowAdminPill();
    });
  } else {
    ensureLegalFooter();
    bindDelegatedControls();
    maybeShowAdminPill();
  }
})();
