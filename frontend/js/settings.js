/* AegisChain — Settings */
(function () {
    "use strict";

    const Aegis = window.Aegis || {};

    function updateSchedulerUI(scheduler) {
        const pill = document.getElementById("settingsSchedulerPill");
        if (pill) {
            pill.className = "pill" + (scheduler.enabled ? " tone-success" : "");
            pill.textContent = scheduler.enabled ? "Enabled" : "Disabled";
        }

        const next = document.getElementById("settingsSchedulerNext");
        if (next) next.textContent = scheduler.next_refresh || "Not scheduled";
    }

    async function saveScheduler() {
        const enabledInput = document.getElementById("settingsSchedulerEnabled");
        const intervalInput = document.getElementById("settingsSchedulerInterval");
        const button = document.getElementById("settingsSaveScheduler");
        if (!enabledInput || !intervalInput) return;

        if (button) {
            button.disabled = true;
            button.classList.add("is-loading");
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
            if (button) {
                button.disabled = false;
                button.classList.remove("is-loading");
            }
        }
    }

    document.addEventListener("DOMContentLoaded", function () {
        document.getElementById("settingsSaveScheduler")?.addEventListener("click", saveScheduler);
        Aegis.refreshIcons && Aegis.refreshIcons();
    });
})();
