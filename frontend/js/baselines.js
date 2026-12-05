/* AegisChain — Baselines workspace */
(function () {
    "use strict";

    const Aegis = window.Aegis || {};
    const escapeHtml = Aegis.escapeHtml || function (value) { return String(value == null ? "" : value); };

    function refreshIcons() {
        Aegis.refreshIcons && Aegis.refreshIcons();
    }

    function renderFriendlyError(friendlyError, fallbackMessage) {
        const causes = Array.isArray(friendlyError?.causes) ? friendlyError.causes : [];
        return (
            '<article class="result-panel tone-danger">' +
                '<div class="result-head">' +
                    '<span class="result-icon"><i data-lucide="alert-triangle" aria-hidden="true"></i></span>' +
                    "<div>" +
                        '<h3 class="result-title">' + escapeHtml(friendlyError?.title || "Baseline refresh failed") + "</h3>" +
                        '<p class="result-desc">' + escapeHtml(friendlyError?.message || fallbackMessage || "The operation did not complete.") + "</p>" +
                    "</div>" +
                "</div>" +
                (causes.length
                    ? '<ul class="result-list" style="padding-left: 0;">' + causes.map(function (cause) {
                        return "<li>" + escapeHtml(cause) + "</li>";
                    }).join("") + "</ul>"
                    : "") +
                (friendlyError?.technical
                    ? '<details class="tech-details"><summary>Show technical details</summary><pre class="terminal">' + escapeHtml(friendlyError.technical) + "</pre></details>"
                    : "") +
            "</article>"
        );
    }

    function showInlineError(friendlyError, message) {
        const container = document.getElementById("inlineRefreshResult");
        if (!container) return;
        container.innerHTML = renderFriendlyError(friendlyError, message);
        refreshIcons();
    }

    /* ---------------------------------------------------------------------
       Scheduler
       --------------------------------------------------------------------- */
    function updateSchedulerUI(scheduler) {
        const pill = document.getElementById("schedulerStatePill");
        if (pill) {
            pill.className = "pill" + (scheduler.enabled ? " tone-success" : "");
            pill.textContent = scheduler.enabled ? "Enabled" : "Disabled";
        }

        const nextLabel = document.getElementById("schedulerNextRefreshInline");
        if (nextLabel) nextLabel.textContent = scheduler.next_refresh || "Not scheduled";
    }

    async function saveScheduler() {
        const enabledInput = document.getElementById("settingsSchedulerEnabledInline");
        const intervalInput = document.getElementById("settingsSchedulerIntervalInline");
        const saveButton = document.getElementById("saveSchedulerInline");
        if (!enabledInput || !intervalInput) return;

        if (saveButton) {
            saveButton.disabled = true;
            saveButton.classList.add("is-loading");
        }

        try {
            const response = await fetch("/api/scheduler/config", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    enabled: Boolean(enabledInput.checked),
                    interval_hours: Number(intervalInput.value)
                })
            });
            const data = await response.json();

            if (!response.ok || !data.success) throw new Error("Scheduler configuration could not be saved");

            updateSchedulerUI(data.scheduler || {});
            Aegis.showToast && Aegis.showToast("Schedule saved", "success");
        } catch (error) {
            Aegis.showToast && Aegis.showToast(error.message || "Unable to save schedule", "danger");
        } finally {
            if (saveButton) {
                saveButton.disabled = false;
                saveButton.classList.remove("is-loading");
            }
        }
    }

    /* ---------------------------------------------------------------------
       Manual refresh
       --------------------------------------------------------------------- */
    async function refreshBaseline() {
        const button = document.getElementById("confirmRefreshBaselinedBtn");
        if (button) {
            button.disabled = true;
            button.classList.add("is-loading");
        }

        document.querySelectorAll(".modal-backdrop").forEach(function (backdrop) {
            backdrop.hidden = true;
        });
        document.body.classList.remove("modal-open");

        try {
            const response = await fetch("/api/refresh", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ source: "manual" })
            });
            const data = await response.json();

            if (!response.ok || !data.success) {
                showInlineError(data.friendly_error, data.message);
                Aegis.showToast && Aegis.showToast(data.message || "Baseline refresh failed", "danger");
                return;
            }

            try {
                sessionStorage.setItem("aegis:toast", JSON.stringify({
                    message: data.message || "Baseline refreshed successfully",
                    tone: "success"
                }));
            } catch (error) {
                /* noop */
            }

            window.location.reload();
        } catch (error) {
            Aegis.showToast && Aegis.showToast("Network error while refreshing baseline", "danger");
        } finally {
            if (button) {
                button.disabled = false;
                button.classList.remove("is-loading");
            }
        }
    }

    /* ---------------------------------------------------------------------
       Snapshot search
       --------------------------------------------------------------------- */
    function wireSnapshotSearch() {
        const input = document.getElementById("baselineSearch");
        const body = document.getElementById("baselineTableBody");
        const count = document.getElementById("baselineFilterCount");
        const noResults = document.getElementById("baselineNoResults");
        if (!input || !body) return;

        const rows = Array.from(body.querySelectorAll("tr"));

        function apply() {
            const query = input.value.trim().toLowerCase();
            let shown = 0;

            rows.forEach(function (row) {
                const haystack = row.getAttribute("data-search") || "";
                const visible = !query || haystack.includes(query);
                row.classList.toggle("hidden", !visible);
                if (visible) shown += 1;
            });

            if (count) count.textContent = shown + " shown";
            noResults?.classList.toggle("hidden", shown !== 0 || !query);
        }

        input.addEventListener("input", apply);
        apply();
    }

    document.addEventListener("DOMContentLoaded", function () {
        document.getElementById("saveSchedulerInline")?.addEventListener("click", saveScheduler);
        document.getElementById("confirmRefreshBaselinedBtn")?.addEventListener("click", refreshBaseline);
        wireSnapshotSearch();
        refreshIcons();

        try {
            const pending = sessionStorage.getItem("aegis:toast");
            if (pending) {
                sessionStorage.removeItem("aegis:toast");
                const parsed = JSON.parse(pending);
                Aegis.showToast && Aegis.showToast(parsed.message, parsed.tone);
            }
        } catch (error) {
            /* noop */
        }
    });
})();
