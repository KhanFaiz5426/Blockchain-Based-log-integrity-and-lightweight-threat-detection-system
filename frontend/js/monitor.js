/* AegisChain — Monitoring workspace */
(function () {
    "use strict";

    const Aegis = window.Aegis || {};
    const escapeHtml = Aegis.escapeHtml || function (value) { return String(value == null ? "" : value); };

    function iconMarkup(name) {
        return '<i data-lucide="' + escapeHtml(name) + '" aria-hidden="true"></i>';
    }

    function refreshIcons() {
        Aegis.refreshIcons && Aegis.refreshIcons();
    }

    function setMetricIcon(id, tone) {
        const node = document.getElementById(id);
        if (!node) return;
        node.className = "metric-icon" + (tone ? " tone-" + tone : "");
    }

    function renderAlerts(alerts) {
        if (!Array.isArray(alerts) || !alerts.length) {
            return (
                '<div class="empty-state empty-state--compact empty-state--borderless">' +
                    '<span class="empty-icon">' + iconMarkup("shield-check") + "</span>" +
                    '<div class="empty-copy">' +
                        '<span class="empty-title">No alerts reported</span>' +
                        '<span class="empty-desc">Brute-force and integrity alerts will appear here when detected.</span>' +
                    "</div>" +
                "</div>"
            );
        }

        return alerts.map(function (rawAlert) {
            const alert = String(rawAlert == null ? "" : rawAlert);
            const isBruteforce = alert.startsWith("Bruteforce-");
            const user = isBruteforce ? alert.replace("Bruteforce-", "") : "";

            const title = isBruteforce ? "Brute-force login attempt" : "Security alert";
            const detail = isBruteforce
                ? 'Multiple failed logons detected for user <strong>' + escapeHtml(user) + "</strong>."
                : escapeHtml(alert);

            return (
                '<div class="alert-item">' +
                    '<span class="alert-item-icon">' + iconMarkup("shield-alert") + "</span>" +
                    '<div class="alert-item-copy">' +
                        '<div class="alert-item-title">' + title + "</div>" +
                        '<div class="alert-item-meta">' + detail + "</div>" +
                    "</div>" +
                    '<span class="pill tone-danger">High</span>' +
                "</div>"
            );
        }).join("");
    }

    function updateMonitorUI(data) {
        const running = Boolean(data.monitor_running);
        const alerts = Array.isArray(data.alerts) ? data.alerts : [];
        const alertCount = alerts.length;

        const hero = document.getElementById("monitorHero");
        hero?.classList.toggle("is-active", running);

        const heroDot = document.getElementById("monitorHeroDot");
        if (heroDot) {
            heroDot.className = "status-dot" + (running ? " tone-success is-live" : "");
        }

        const heroTitle = document.getElementById("monitorHeroTitle");
        if (heroTitle) heroTitle.textContent = running ? "Monitoring is active" : "Monitoring is stopped";

        const heroDesc = document.getElementById("monitorHeroDesc");
        if (heroDesc) {
            heroDesc.textContent = running
                ? "The background process is watching new security events and will report threshold alerts."
                : "Start the monitor to watch new Windows Security events as they are written.";
        }

        const statePill = document.getElementById("monitorStatePill");
        if (statePill) {
            statePill.className = "pill pill--lg" + (running ? " tone-success" : "");
            statePill.innerHTML =
                '<span class="status-dot' + (running ? " tone-success is-live" : "") + '" aria-hidden="true"></span>' +
                (running ? "Running" : "Stopped");
        }

        const startButton = document.getElementById("startMonitorBtn");
        const stopButton = document.getElementById("stopMonitorBtn");
        if (startButton) startButton.disabled = running;
        if (stopButton) stopButton.disabled = !running;

        const processValue = document.getElementById("monitorProcessValue");
        if (processValue) processValue.textContent = running ? "Running" : "Stopped";
        setMetricIcon("monitorProcessIcon", running ? "success" : null);

        const processMeta = document.getElementById("monitorProcessMeta");
        if (processMeta) {
            processMeta.className = "metric-foot";
            processMeta.innerHTML = iconMarkup("info") + "<span>" +
                (running ? "The monitor process is active in the background." : "No monitor process is currently running.") +
                "</span>";
        }

        const alertValue = document.getElementById("monitorAlertValue");
        if (alertValue) {
            alertValue.textContent = String(alertCount);
            alertValue.classList.toggle("tone-danger", alertCount > 0);
        }

        setMetricIcon("monitorAlertIcon", alertCount > 0 ? "danger" : null);

        const alertMeta = document.getElementById("monitorAlertMeta");
        if (alertMeta) {
            alertMeta.className = "metric-foot" + (alertCount > 0 ? " tone-danger" : "");
            alertMeta.innerHTML = iconMarkup(alertCount > 0 ? "alert-triangle" : "check") + "<span>" +
                (alertCount > 0 ? "Review the alert list below." : "No alerts have been reported.") +
                "</span>";
        }

        const alertPill = document.getElementById("monitorAlertCountPill");
        if (alertPill) {
            alertPill.className = "pill" + (alertCount > 0 ? " tone-danger" : "");
            alertPill.textContent = alertCount + " alert" + (alertCount === 1 ? "" : "s");
        }

        const alertList = document.getElementById("alertList");
        if (alertList) alertList.innerHTML = renderAlerts(alerts);

        refreshIcons();
    }

    async function refreshMonitor() {
        try {
            const response = await fetch("/api/status", { cache: "no-store" });
            if (!response.ok) throw new Error("Status request failed");
            const data = await response.json();
            updateMonitorUI(data);
        } catch (error) {
            const heroTitle = document.getElementById("monitorHeroTitle");
            if (heroTitle) heroTitle.textContent = "Monitor status unavailable";
            const heroDesc = document.getElementById("monitorHeroDesc");
            if (heroDesc) heroDesc.textContent = "The dashboard could not read the current monitor state. Retrying automatically.";
        }
    }

    async function controlMonitor(action) {
        const startButton = document.getElementById("startMonitorBtn");
        const stopButton = document.getElementById("stopMonitorBtn");

        if (startButton) startButton.disabled = true;
        if (stopButton) stopButton.disabled = true;

        try {
            const response = await fetch("/api/monitor/" + action, { method: "POST" });
            const data = await response.json();

            if (!response.ok || !data.success) throw new Error(data.message || "Monitor command failed");

            Aegis.showToast && Aegis.showToast(data.message || (action === "start" ? "Monitor started" : "Monitor stopped"), "success");
            await refreshMonitor();
        } catch (error) {
            Aegis.showToast && Aegis.showToast(error.message || "Monitor command failed", "danger");
            await refreshMonitor();
        }
    }

    document.addEventListener("DOMContentLoaded", function () {
        document.getElementById("startMonitorBtn")?.addEventListener("click", function () {
            controlMonitor("start");
        });

        document.getElementById("stopMonitorBtn")?.addEventListener("click", function () {
            controlMonitor("stop");
        });

        refreshIcons();
        refreshMonitor();
        window.setInterval(refreshMonitor, 4000);
    });
})();
