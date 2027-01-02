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

  function hasActiveAuthSession() {
    try {
      if (window.appState && (window.appState.user || window.appState.session)) {
        return true;
      }
      if (window.localStorage) {
        for (let i = 0; i < window.localStorage.length; i++) {
          const k = window.localStorage.key(i) || "";
          if (k.indexOf("sb-") === 0 && k.indexOf("-auth-token") !== -1) {
            const raw = window.localStorage.getItem(k);
            if (raw && raw.indexOf("access_token") !== -1) return true;
          }
        }
      }
    } catch (_e) {
      // ignore storage errors
    }
    return false;
  }

  function clearJobHuntLocalStorage() {
    try {
      if (!window.localStorage) return;
      const toRemove = [];
      for (let i = 0; i < window.localStorage.length; i++) {
        const k = window.localStorage.key(i) || "";
        if (k.indexOf("jobhunt") === 0 || k.indexOf("jh_") === 0 || k.indexOf("sb-") === 0) {
          toRemove.push(k);
        }
      }
      toRemove.forEach(function (k) {
        window.localStorage.removeItem(k);
      });
    } catch (_e) {
      // ignore storage errors
    }
  }

  function isLandingFooterVisible() {
    const lf = document.querySelector(".landing-footer");
    if (!lf) return false;
    const style = window.getComputedStyle(lf);
    return style.display !== "none" && style.visibility !== "hidden" && lf.offsetParent !== null;
  }

  function ensureLegalFooter() {
    const existing = document.getElementById("jh-legal-footer");
    if (isLandingFooterVisible()) {
      if (existing) existing.style.display = "none";
      return;
    }
    if (existing) {
      existing.style.display = "flex";
      return;
    }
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

  function showDeleteConfirmModal(appName) {
    return new Promise(function (resolve) {
      const existing = document.getElementById("jh-delete-modal");
      if (existing) existing.remove();
      const prevFocus = document.activeElement;

      const overlay = document.createElement("div");
      overlay.id = "jh-delete-modal";
      overlay.setAttribute("role", "dialog");
      overlay.setAttribute("aria-modal", "true");
      overlay.setAttribute("aria-label", "Confirm account deletion");
      overlay.style.cssText =
        "position:fixed;inset:0;z-index:10000;background:rgba(15,23,42,0.55);" +
        "display:flex;align-items:center;justify-content:center;padding:16px;";

      const card = document.createElement("div");
      card.style.cssText =
        "width:100%;max-width:440px;background:#fff;color:#0f172a;border-radius:14px;" +
        "padding:22px 24px;box-shadow:0 24px 60px rgba(15,23,42,0.22);font-family:Inter,sans-serif;";

      const title = document.createElement("h3");
      title.textContent = "Delete " + appName + " Account?";
      title.style.cssText = "margin:0 0 8px;font-size:18px;";

      const desc = document.createElement("p");
      desc.textContent = "This permanently deletes your profile, tracked jobs, feedback, and login record. Type DELETE to confirm.";
      desc.style.cssText = "margin:0 0 12px;font-size:13.5px;color:#475569;line-height:1.5;";

      const input = document.createElement("input");
      input.type = "text";
      input.placeholder = "DELETE";
      input.setAttribute("aria-label", "Type DELETE to confirm");
      input.style.cssText =
        "width:100%;box-sizing:border-box;padding:9px 12px;border:1px solid #cbd5e1;" +
        "border-radius:8px;font-size:14px;margin-bottom:14px;";

      const actions = document.createElement("div");
      actions.style.cssText = "display:flex;gap:8px;justify-content:flex-end;";

      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.textContent = "Cancel";
      cancelBtn.style.cssText =
        "padding:8px 14px;border:1px solid #cbd5e1;background:#fff;color:#334155;" +
        "border-radius:8px;font-size:13.5px;font-weight:600;cursor:pointer;";

      const confirmBtn = document.createElement("button");
      confirmBtn.type = "button";
      confirmBtn.textContent = "Delete Permanently";
      confirmBtn.disabled = true;
      confirmBtn.style.cssText =
        "padding:8px 14px;border:0;background:#dc2626;color:#fff;" +
        "border-radius:8px;font-size:13.5px;font-weight:600;cursor:pointer;opacity:0.5;";

      function close(result) {
        overlay.remove();
        document.removeEventListener("keydown", onKey);
        if (prevFocus && typeof prevFocus.focus === "function") prevFocus.focus();
        resolve(result);
      }

      function onKey(evt) {
        if (evt.key === "Escape") {
          evt.preventDefault();
          close(false);
        }
      }

      input.addEventListener("input", function () {
        const ready = input.value.trim() === "DELETE";
        confirmBtn.disabled = !ready;
        confirmBtn.style.opacity = ready ? "1" : "0.5";
      });
      cancelBtn.addEventListener("click", function () {
        close(false);
      });
      confirmBtn.addEventListener("click", function () {
        if (input.value.trim() === "DELETE") close(true);
      });
      overlay.addEventListener("click", function (evt) {
        if (evt.target === overlay) close(false);
      });
      document.addEventListener("keydown", onKey);

      actions.appendChild(cancelBtn);
      actions.appendChild(confirmBtn);
      card.appendChild(title);
      card.appendChild(desc);
      card.appendChild(input);
      card.appendChild(actions);
      overlay.appendChild(card);
      document.body.appendChild(overlay);
      input.focus();
    });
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
      const confirmed = await showDeleteConfirmModal(appName);
      if (!confirmed) return false;
      try {
        const resp = await safeFetch("/api/account", {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ confirm: "DELETE" }),
        });
        const data = await resp.json();
        if (resp.ok && data.status === "success") {
          showMsg("Your account data has been deleted.", "success");
          clearJobHuntLocalStorage();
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

    showUpgradeModal: showUpgradeModal,
    refreshPlanBadge: refreshPlanBadge,
  };

  let razorpayScriptPromise = null;

  function loadRazorpayCheckoutScript() {
    if (window.Razorpay) return Promise.resolve(true);
    if (razorpayScriptPromise) return razorpayScriptPromise;
    razorpayScriptPromise = new Promise(function (resolve) {
      const s = document.createElement("script");
      s.src = "https://checkout.razorpay.com/v1/checkout.js";
      s.async = true;
      s.onload = function () {
        resolve(Boolean(window.Razorpay));
      };
      s.onerror = function () {
        razorpayScriptPromise = null;
        resolve(false);
      };
      document.head.appendChild(s);
    });
    return razorpayScriptPromise;
  }

  function showConfirmModal(titleText, bodyText, confirmLabel, onConfirm, isDanger) {
    const existing = document.getElementById("jh-upgrade-modal");
    if (existing) existing.remove();
    const prevFocus = document.activeElement;
    const overlay = document.createElement("div");
    overlay.id = "jh-upgrade-modal";
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-label", titleText);
    overlay.style.cssText =
      "position:fixed;inset:0;z-index:9999;background:rgba(15,23,42,0.55);" +
      "display:flex;align-items:center;justify-content:center;padding:16px;";
    const card = document.createElement("div");
    card.style.cssText =
      "width:100%;max-width:440px;background:var(--surface,#fff);color:var(--text-main,#0f172a);" +
      "border:1px solid var(--border,#e2e8f0);border-radius:14px;padding:22px 24px;" +
      "box-shadow:0 24px 60px rgba(15,23,42,0.22);font-family:Inter,sans-serif;";
    const h = document.createElement("h3");
    h.textContent = titleText;
    h.style.cssText = "margin:0 0 8px;font-size:18px;";
    const p = document.createElement("p");
    p.textContent = bodyText;
    p.style.cssText = "margin:0 0 18px;font-size:13.5px;color:var(--text-muted,#475569);line-height:1.5;";
    const actions = document.createElement("div");
    actions.style.cssText = "display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap;";
    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn btn-secondary btn-sm";
    cancelBtn.textContent = "Keep Current";
    const okBtn = document.createElement("button");
    okBtn.type = "button";
    okBtn.className = isDanger ? "btn btn-secondary btn-sm jh-btn-danger" : "btn btn-primary btn-sm";
    okBtn.textContent = confirmLabel;

    function closeModal() {
      overlay.remove();
      document.removeEventListener("keydown", onKeydown);
      if (prevFocus && typeof prevFocus.focus === "function") prevFocus.focus();
    }
    function onKeydown(evt) {
      if (evt.key === "Escape") {
        evt.preventDefault();
        closeModal();
      } else if (evt.key === "Tab") {
        const list = [cancelBtn, okBtn];
        if (evt.shiftKey && document.activeElement === list[0]) {
          evt.preventDefault();
          list[1].focus();
        } else if (!evt.shiftKey && document.activeElement === list[1]) {
          evt.preventDefault();
          list[0].focus();
        }
      }
    }
    cancelBtn.addEventListener("click", closeModal);
    overlay.addEventListener("click", function (e) { if (e.target === overlay) closeModal(); });
    okBtn.addEventListener("click", function () {
      closeModal();
      if (typeof onConfirm === "function") onConfirm();
    });
    actions.appendChild(cancelBtn);
    actions.appendChild(okBtn);
    card.appendChild(h);
    card.appendChild(p);
    card.appendChild(actions);
    overlay.appendChild(card);
    document.body.appendChild(overlay);
    document.addEventListener("keydown", onKeydown);
    okBtn.focus();
  }

  function showUpgradeModal(message, suggestedPlan) {
    const targetPlan = suggestedPlan === "team" ? "team" : "pro";
    showConfirmModal(
      "Plan Limit Reached",
      message || "You have reached your current plan quota. Upgrade to unlock higher daily scans, AI screenings, and custom ATS boards.",
      targetPlan === "team" ? "Upgrade to Team" : "Upgrade to Pro",
      function () { startCheckout(targetPlan); },
      false
    );
  }

  let checkoutInFlight = false;

  async function startCheckout(plan) {
    if (checkoutInFlight) return null;
    checkoutInFlight = true;
    const cleanPlan = plan === "team" ? "team" : "pro";
    const triggers = document.querySelectorAll('[data-jh-v2="upgrade-plan"][data-plan="' + cleanPlan + '"]');
    triggers.forEach(function (el) { el.disabled = true; });
    try {
      const resp = await safeFetch("/api/billing/checkout", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plan: cleanPlan }),
      });
      const data = await resp.json().catch(function () { return {}; });
      if (resp.status === 401) {
        showMsg("Please sign in first to upgrade your plan.", "info");
        const anchor = document.getElementById("auth-card-anchor");
        if (anchor) anchor.scrollIntoView({ behavior: "smooth", block: "center" });
        return null;
      }
      if (!resp.ok) {
        showMsg(data.message || "Could not start checkout.", "error");
        return null;
      }
      if (data.provider === "stripe" && data.checkout_url) {
        window.location.href = data.checkout_url;
        return data;
      }
      if (data.provider === "razorpay" && (data.order_id || data.subscription_id)) {
        const loaded = await loadRazorpayCheckoutScript();
        if (!loaded || !window.Razorpay) {
          showMsg("Could not load Razorpay Checkout. Check your network or ad blocker.", "error");
          return null;
        }
        const appName = (document.body && document.body.getAttribute("data-jh-app-name")) || "Job Hunter";
        const options = {
          key: data.key_id,
          name: appName,
          description: cleanPlan === "team" ? "Team / Placement Cell Plan (30 days)" : "Pro Plan (30 days)",
          prefill: data.email ? { email: data.email } : undefined,
          theme: { color: "#4f46e5" },
          handler: async function (response) {
            try {
              const vr = await safeFetch("/api/billing/verify", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  plan: cleanPlan,
                  razorpay_payment_id: response.razorpay_payment_id,
                  razorpay_order_id: response.razorpay_order_id || "",
                  razorpay_subscription_id: response.razorpay_subscription_id || "",
                  razorpay_signature: response.razorpay_signature,
                }),
              });
              const vdata = await vr.json().catch(function () { return {}; });
              if (vr.ok) {
                showMsg("Plan upgraded to " + cleanPlan.toUpperCase() + "!", "success");
                refreshPlanBadge();
              } else {
                showMsg(vdata.message || "Payment verification failed.", "error");
              }
            } catch (_err) {
              showMsg("Network error verifying payment.", "error");
            }
          },
          modal: {
            ondismiss: function () {
              showMsg("Checkout closed without charging.", "info");
            },
          },
        };
        if (data.subscription_id) options.subscription_id = data.subscription_id;
        else {
          options.order_id = data.order_id;
          options.amount = data.amount;
          options.currency = data.currency || "INR";
        }
        const rzp = new window.Razorpay(options);
        rzp.open();
        return data;
      }
      showMsg(data.message || "Billing checkout is not configured yet.", "info");
      return data;
    } catch (_err) {
      showMsg("Network error starting checkout.", "error");
      return null;
    } finally {
      checkoutInFlight = false;
      triggers.forEach(function (el) { el.disabled = false; });
    }
  }

  function cancelSubscription() {
    showConfirmModal(
      "Cancel Subscription?",
      "Your account will revert to the Free Plan immediately. You can upgrade again anytime.",
      "Confirm Cancel",
      async function () {
        const btn = document.getElementById("jh-btn-cancel-plan");
        if (btn) btn.disabled = true;
        try {
          const resp = await safeFetch("/api/billing/cancel", { method: "POST" });
          const data = await resp.json().catch(function () { return {}; });
          if (resp.ok) {
            showMsg("Subscription cancelled. Reverted to Free Plan.", "success");
            refreshPlanBadge();
          } else {
            showMsg(data.message || "Could not cancel subscription.", "error");
          }
        } catch (_err) {
          showMsg("Network error cancelling subscription.", "error");
        } finally {
          if (btn) btn.disabled = false;
        }
      },
      true
    );
  }

  async function openBillingPortal() {
    try {
      const resp = await safeFetch("/api/billing/portal", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const data = await resp.json().catch(function () { return {}; });
      if (resp.ok && data.portal_url) {
        window.location.href = data.portal_url;
      } else {
        showMsg(data.message || "Billing portal unavailable.", "info");
      }
    } catch (_err) {
      showMsg("Network error opening billing portal.", "error");
    }
  }

  async function toggleBillingHistory() {
    const panel = document.getElementById("jh-billing-history-panel");
    if (!panel) return;
    if (!panel.hidden) {
      panel.hidden = true;
      return;
    }
    panel.hidden = false;
    panel.textContent = "Loading billing history...";
    try {
      const resp = await safeFetch("/api/billing/history");
      const data = await resp.json().catch(function () { return {}; });
      panel.textContent = "";
      if (!resp.ok || !Array.isArray(data.events) || data.events.length === 0) {
        const empty = document.createElement("div");
        empty.textContent = "No billing events recorded yet.";
        panel.appendChild(empty);
        return;
      }
      data.events.forEach(function (ev) {
        const row = document.createElement("div");
        const meta = ev.metadata_json || {};
        const dt = ev.created_at ? String(ev.created_at).slice(0, 10) : "—";
        row.textContent = dt + " · " + String(ev.event_type || "event") + (meta.plan ? " (" + meta.plan + ")" : "");
        panel.appendChild(row);
      });
    } catch (_err) {
      panel.textContent = "Could not load billing history.";
    }
  }

  async function refreshPlanBadge() {
    const badge = document.getElementById("jh-plan-badge");
    if (!badge) return;
    const status = await window.JobHunterV2.getBillingStatus();
    if (!status || !status.current_plan) return;
    const labels = { free: "Free Plan", pro: "Pro Plan", team: "Team Plan" };
    badge.textContent = labels[status.current_plan] || String(status.current_plan);

    const modeBadge = document.getElementById("jh-plan-mode-badge");
    if (modeBadge) {
      const isTest = status.billing_enabled && status.mode === "test";
      modeBadge.hidden = !isTest;
      if (isTest) modeBadge.textContent = "Test Mode";
    }

    const detail = document.getElementById("jh-plan-detail");
    if (detail) {
      if (!status.billing_enabled) {
        detail.textContent = "Open beta active — all quotas currently unlocked free.";
      } else if (status.current_plan !== "free" && status.current_period_end) {
        detail.textContent = "Active until " + String(status.current_period_end).slice(0, 10) + " (" + String(status.subscription_status || "active") + ").";
      } else {
        detail.textContent = "Free tier active — upgrade anytime for higher quotas.";
      }
    }

    const upPro = document.getElementById("jh-btn-upgrade-pro");
    const upTeam = document.getElementById("jh-btn-upgrade-team");
    const manageBtn = document.getElementById("jh-btn-manage-billing");
    const cancelBtn = document.getElementById("jh-btn-cancel-plan");
    const canBuy = Boolean(status.billing_enabled && status.provider && status.provider !== "none");
    if (upPro) upPro.hidden = !(canBuy && status.current_plan === "free");
    if (upTeam) upTeam.hidden = !(canBuy && status.current_plan !== "team");
    if (manageBtn) manageBtn.hidden = !(canBuy && status.provider === "stripe" && status.current_plan !== "free");
    if (cancelBtn) cancelBtn.hidden = !(canBuy && status.provider === "razorpay" && status.current_plan !== "free");
  }

  function handleBillingRedirectParams() {
    try {
      const params = new URLSearchParams(window.location.search || "");
      const billingParam = params.get("billing");
      if (!billingParam) return;
      if (billingParam === "success") {
        const plan = params.get("plan") || "pro";
        showMsg("Payment successful! Activating " + plan.toUpperCase() + " plan.", "success");
        window.setTimeout(refreshPlanBadge, 600);
      } else if (billingParam === "cancelled") {
        showMsg("Checkout cancelled. No charges were made.", "info");
      }
      params.delete("billing");
      params.delete("plan");
      const next = window.location.pathname + (params.toString() ? "?" + params.toString() : "") + window.location.hash;
      window.history.replaceState({}, document.title, next);
    } catch (_err) {
      // ignore URL parsing errors
    }
  }

  function renderAdminModal(data) {
    const existing = document.getElementById("jh-admin-modal");
    if (existing) existing.remove();
    const prevFocus = document.activeElement;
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

    function closeAdmin() {
      overlay.remove();
      document.removeEventListener("keydown", onKeydown);
      if (prevFocus && typeof prevFocus.focus === "function") prevFocus.focus();
    }

    function onKeydown(evt) {
      if (evt.key === "Escape") {
        evt.preventDefault();
        closeAdmin();
      } else if (evt.key === "Tab") {
        const focusables = card.querySelectorAll("button, a, input, select, textarea, [tabindex]:not([tabindex='-1'])");
        if (!focusables.length) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (evt.shiftKey && document.activeElement === first) {
          evt.preventDefault();
          last.focus();
        } else if (!evt.shiftKey && document.activeElement === last) {
          evt.preventDefault();
          first.focus();
        }
      }
    }

    closeBtn.addEventListener("click", closeAdmin);
    hdr.appendChild(title);
    hdr.appendChild(closeBtn);
    card.appendChild(hdr);

    const stats = data.stats || {};
    const saas = data.saas_metrics || {};
    const plans = saas.plans || {};
    const rows = [
      ["Signed-in Admin", data.admin_email || "—"],
      ["Total Admins", String(data.admin_count || 0)],
      ["User Profiles", String(stats.user_profiles || 0)],
      ["Active Users (7d / 30d)", String(saas.active_users_7d || 0) + " / " + String(saas.active_users_30d || 0)],
      ["Active Plans (F / P / T)", String(plans.free || 0) + " / " + String(plans.pro || 0) + " / " + String(plans.team || 0)],
      ["Est. MRR (INR / USD)", "₹" + String(saas.estimated_mrr_inr || 0) + " / $" + String(saas.estimated_mrr_usd || 0)],
      ["Paid Conversion", String(saas.conversion_rate_pct || 0) + "% (" + String(saas.active_paid_users || 0) + " paid)"],
      ["Shared Catalog Jobs", String(stats.jobs || 0)],
      ["Tracked Jobs", String(stats.user_tracked_jobs || 0)],
      ["Pipeline Runs", String(stats.user_pipeline_runs || 0)],
      ["Email Suppressions", String(stats.email_suppressions || 0)],
      ["Webhook Events", String(stats.billing_webhook_events || 0)],
      ["Billing Mode", data.billing_enabled ? "Enabled" : "Free Beta"],
      ["Email Provider", String(data.email_provider || "—")],
      ["Queue Backend", String(data.queue_backend || "—")],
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
      if (evt.target === overlay) closeAdmin();
    });
    document.addEventListener("keydown", onKeydown);
    overlay.appendChild(card);
    document.body.appendChild(overlay);
    closeBtn.focus();
  }

  async function maybeShowAdminPill() {
    if (document.getElementById("jh-admin-pill")) return;
    // Skip unauthenticated visitors to avoid unnecessary 401 calls on the landing page.
    if (!hasActiveAuthSession()) return;
    try {
      const resp = await safeFetch("/api/auth/user");
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data || !data.user || data.user.is_admin !== true) return;
      ensureLegalFooter();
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

  function attachKitQualityBar(jobId, jobUrl) {
    const bodyEl = document.getElementById("modal-body");
    if (!bodyEl || !jobId) return;
    let bar = bodyEl.querySelector(".jh-kit-quality-bar");
    if (bar) bar.remove();
    bar = document.createElement("div");
    bar.className = "jh-kit-quality-bar";
    bar.setAttribute("role", "region");
    bar.setAttribute("aria-label", "Link health and relevance feedback");

    const fbGroup = document.createElement("div");
    fbGroup.className = "jh-kit-fb-group";
    const fbLabel = document.createElement("span");
    fbLabel.className = "jh-kit-label";
    fbLabel.textContent = "Match quality:";
    fbGroup.appendChild(fbLabel);

    const verdicts = [
      { id: "up", text: "Relevant" },
      { id: "down", text: "Not a Fit" },
      { id: "ghost", text: "Ghost / Stale" },
    ];
    verdicts.forEach(function (item) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "jh-pill-btn";
      b.textContent = item.text;
      b.setAttribute("data-verdict", item.id);
      b.addEventListener("click", async function () {
        const res = await window.JobHunterV2.submitFeedback(jobId, item.id, "");
        if (res && res.status === "success") {
          fbGroup.querySelectorAll(".jh-pill-btn").forEach(function (el) {
            el.classList.remove("active");
          });
          b.classList.add("active");
        }
      });
      fbGroup.appendChild(b);
    });
    bar.appendChild(fbGroup);

    if (jobUrl && /^https?:\/\//i.test(jobUrl)) {
      const linkGroup = document.createElement("div");
      linkGroup.className = "jh-kit-link-group";
      const checkBtn = document.createElement("button");
      checkBtn.type = "button";
      checkBtn.className = "jh-pill-btn";
      checkBtn.textContent = "Check Link Live";
      const statusBadge = document.createElement("span");
      statusBadge.className = "jh-link-status";
      checkBtn.addEventListener("click", async function () {
        checkBtn.disabled = true;
        statusBadge.textContent = "Checking...";
        const data = await window.JobHunterV2.verifyJobLink(jobUrl);
        checkBtn.disabled = false;
        if (data && data.result) {
          const r = data.result;
          statusBadge.textContent = r.ok ? "Live" + (r.status_code ? " · " + r.status_code : "") : "Issue: " + r.reason;
          statusBadge.className = "jh-link-status " + (r.ok ? "ok" : "warn");
        } else {
          statusBadge.textContent = "Unavailable";
          statusBadge.className = "jh-link-status warn";
        }
      });
      linkGroup.appendChild(checkBtn);
      linkGroup.appendChild(statusBadge);
      bar.appendChild(linkGroup);
    }
    bodyEl.insertBefore(bar, bodyEl.firstChild);
  }

  function openCatalogPreviewModal() {
    const existing = document.getElementById("jh-catalog-modal");
    if (existing) existing.remove();
    const prevFocus = document.activeElement;

    const overlay = document.createElement("div");
    overlay.id = "jh-catalog-modal";
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-label", "Live Public ATS Jobs Catalog");
    overlay.className = "jh-modal-overlay";

    const card = document.createElement("div");
    card.className = "jh-catalog-card";

    const hdr = document.createElement("div");
    hdr.className = "jh-catalog-header";
    const title = document.createElement("h3");
    title.textContent = "Live Public ATS Roles";
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "jh-catalog-close";
    closeBtn.textContent = "×";
    closeBtn.setAttribute("aria-label", "Close live catalog preview");
    hdr.appendChild(title);
    hdr.appendChild(closeBtn);
    card.appendChild(hdr);

    const controls = document.createElement("div");
    controls.className = "jh-catalog-controls";
    const searchInput = document.createElement("input");
    searchInput.type = "search";
    searchInput.placeholder = "Search title or company...";
    searchInput.setAttribute("aria-label", "Search public roles");
    searchInput.className = "form-input jh-catalog-search";
    const atsSelect = document.createElement("select");
    atsSelect.setAttribute("aria-label", "Filter by ATS platform");
    atsSelect.className = "form-input jh-catalog-ats";
    ["", "ashby", "greenhouse", "lever", "smartrecruiters"].forEach(function (val) {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = val ? val.charAt(0).toUpperCase() + val.slice(1) : "All ATS";
      atsSelect.appendChild(opt);
    });
    controls.appendChild(searchInput);
    controls.appendChild(atsSelect);
    card.appendChild(controls);

    const listEl = document.createElement("div");
    listEl.className = "jh-catalog-list";
    listEl.textContent = "Loading public postings...";
    card.appendChild(listEl);

    let allJobs = [];

    function renderRows() {
      const q = searchInput.value.trim().toLowerCase();
      const atsFilter = atsSelect.value.trim().toLowerCase();
      const filtered = allJobs.filter(function (item) {
        if (atsFilter && String(item.ats || "").toLowerCase() !== atsFilter) return false;
        if (q) {
          const blob = (String(item.title || "") + " " + String(item.company || "") + " " + String(item.location || "")).toLowerCase();
          if (blob.indexOf(q) === -1) return false;
        }
        return true;
      });
      listEl.textContent = "";
      if (!filtered.length) {
        const empty = document.createElement("p");
        empty.className = "jh-catalog-empty";
        empty.textContent = "No matching public postings found.";
        listEl.appendChild(empty);
        return;
      }
      filtered.slice(0, 60).forEach(function (item) {
        const row = document.createElement("div");
        row.className = "jh-catalog-row";
        const info = document.createElement("div");
        const rTitle = document.createElement("div");
        rTitle.className = "jh-catalog-role";
        rTitle.textContent = item.title || "Untitled Role";
        const meta = document.createElement("div");
        meta.className = "jh-catalog-meta";
        meta.textContent = [item.company, item.location || "Remote/Unspecified", item.ats].filter(Boolean).join(" · ");
        if (item.ghost_warning) {
          const warn = document.createElement("span");
          warn.className = "jh-ghost-badge";
          warn.textContent = "Open 45d+";
          meta.appendChild(document.createTextNode(" "));
          meta.appendChild(warn);
        }
        info.appendChild(rTitle);
        info.appendChild(meta);
        row.appendChild(info);

        if (item.url && /^https?:\/\//i.test(item.url)) {
          const a = document.createElement("a");
          a.href = item.url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.className = "btn btn-secondary btn-sm";
          a.textContent = "Open";
          row.appendChild(a);
        }
        listEl.appendChild(row);
      });
    }

    function closeCatalog() {
      overlay.remove();
      document.removeEventListener("keydown", onKeydown);
      if (prevFocus && typeof prevFocus.focus === "function") prevFocus.focus();
    }

    function onKeydown(evt) {
      if (evt.key === "Escape") {
        evt.preventDefault();
        closeCatalog();
      }
    }

    closeBtn.addEventListener("click", closeCatalog);
    overlay.addEventListener("click", function (evt) {
      if (evt.target === overlay) closeCatalog();
    });
    searchInput.addEventListener("input", renderRows);
    atsSelect.addEventListener("change", renderRows);
    document.addEventListener("keydown", onKeydown);

    overlay.appendChild(card);
    document.body.appendChild(overlay);
    searchInput.focus();

    window.JobHunterV2.getCatalogPreview({ limit: 120 }).then(function (data) {
      if (data && Array.isArray(data.jobs)) {
        allJobs = data.jobs;
        renderRows();
      } else {
        listEl.textContent = "Public catalog is temporarily unavailable.";
      }
    }).catch(function () {
      listEl.textContent = "Could not load public catalog right now.";
    });
  }

  function bindPasswordSafetyMeter() {
    const pwInput = document.getElementById("signup-password");
    const meter = document.getElementById("signup-pw-strength");
    if (!pwInput || !meter || pwInput.getAttribute("data-jh-pw-bound")) return;
    pwInput.setAttribute("data-jh-pw-bound", "1");
    let timer = null;
    let lastChecked = "";

    async function checkBreach(pw) {
      if (!window.crypto || !window.crypto.subtle || typeof fetch !== "function") return;
      try {
        const buf = new TextEncoder().encode(pw);
        const hashBuf = await window.crypto.subtle.digest("SHA-1", buf);
        const hex = Array.from(new Uint8Array(hashBuf)).map(function (b) {
          return b.toString(16).padStart(2, "0");
        }).join("").toUpperCase();
        const prefix = hex.slice(0, 5);
        const suffix = hex.slice(5);
        const resp = await fetch("https://api.pwnedpasswords.com/range/" + prefix);
        if (!resp.ok || pwInput.value !== pw) return;
        const text = await resp.text();
        const found = text.split("\n").some(function (line) {
          return line.split(":")[0].trim().toUpperCase() === suffix;
        });
        if (found) {
          meter.textContent = "Warning: this password appears in known public breaches. Choose a stronger password.";
          meter.className = "jh-pw-strength weak";
        }
      } catch (_err) {
        // Fail open silently when offline or blocked
      }
    }

    pwInput.addEventListener("input", function () {
      const pw = pwInput.value || "";
      if (!pw) {
        meter.textContent = "";
        meter.className = "jh-pw-strength";
        return;
      }
      let score = 0;
      if (pw.length >= 8) score++;
      if (pw.length >= 12) score++;
      if (/[A-Z]/.test(pw) && /[a-z]/.test(pw)) score++;
      if (/[0-9]/.test(pw)) score++;
      if (/[^A-Za-z0-9]/.test(pw)) score++;
      const labels = ["Weak", "Weak", "Fair", "Good", "Strong", "Very strong"];
      const cls = score <= 1 ? "weak" : score <= 3 ? "fair" : "strong";
      meter.textContent = "Strength: " + labels[Math.min(score, 5)];
      meter.className = "jh-pw-strength " + cls;

      if (pw.length >= 8 && pw !== lastChecked) {
        if (timer) window.clearTimeout(timer);
        timer = window.setTimeout(function () {
          lastChecked = pw;
          checkBreach(pw);
        }, 450);
      }
    });
  }

  function bindDelegatedControls() {
    document.addEventListener("click", function (evt) {
      const btn = evt.target && evt.target.closest ? evt.target.closest("[data-jh-v2]") : null;
      if (btn) {
        const action = btn.getAttribute("data-jh-v2");
        if (action === "verify-email") window.JobHunterV2.requestEmailVerify();
        else if (action === "export-data") window.JobHunterV2.exportAccountData();
        else if (action === "delete-account") window.JobHunterV2.deleteAccountData();
        else if (action === "open-catalog") openCatalogPreviewModal();
        else if (action === "upgrade-plan") startCheckout(btn.getAttribute("data-plan") || "pro");
        else if (action === "cancel-plan") cancelSubscription();
        else if (action === "manage-billing") openBillingPortal();
        else if (action === "billing-history") toggleBillingHistory();
        return;
      }
      const trigger = evt.target && evt.target.closest ? evt.target.closest('[data-action="open-profile-modal"], [data-action="wizard-goto"], [data-action="wizard-next"]') : null;
      if (trigger) {
        window.setTimeout(refreshPlanBadge, 120);
      }
    });
    document.addEventListener("jh:kit-opened", function (evt) {
      const detail = evt && evt.detail ? evt.detail : {};
      if (detail.jobId) {
        window.setTimeout(function () {
          attachKitQualityBar(detail.jobId, detail.url || "");
        }, 0);
      }
    });
    bindPasswordSafetyMeter();
  }

  document.addEventListener("jh:plan-limit", function (evt) {
    const detail = evt && evt.detail ? evt.detail : {};
    showUpgradeModal(detail.message || "", detail.plan || "pro");
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      ensureLegalFooter();
      bindDelegatedControls();
      maybeShowAdminPill();
      handleBillingRedirectParams();
    });
  } else {
    ensureLegalFooter();
    bindDelegatedControls();
    maybeShowAdminPill();
    handleBillingRedirectParams();
  }
})();
