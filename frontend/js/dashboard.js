/* AegisChain — Integrity Overview */
(function () {
    "use strict";

    const Aegis = window.Aegis || {};
    const escapeHtml = Aegis.escapeHtml || function (value) { return String(value == null ? "" : value); };

    function iconMarkup(name) {
        return '<i data-lucide="' + escapeHtml(name) + '" aria-hidden="true"></i>';
    }

    function activityMeta(message) {
        const text = String(message || "").toLowerCase();
        let category = "System";
        let icon = "activity";

        if (text.includes("monitor")) {
            category = "Monitoring";
            icon = "activity";
        } else if (text.includes("verif") || text.includes("tamper") || text.includes("integrity")) {
            category = "Verification";
            icon = "shield-check";
        } else if (["baseline", "snapshot", "merkle", "blockchain", "anchor"].some(function (token) { return text.includes(token); })) {
            category = "Baseline";
            icon = "database";
        } else if (["schedul", "automatic", "refresh"].some(function (token) { return text.includes(token); })) {
            category = "Scheduler";
            icon = "clock";
        }

        let tone = "info";

        if (["fail", "error", "tamper", "violation", "detected"].some(function (token) { return text.includes(token); })) {
            tone = "danger";
            icon = "alert-triangle";
        } else if (["unavailable", "warning", "could not", "retry"].some(function (token) { return text.includes(token); })) {
            tone = "warning";
            if (text.includes("warning")) icon = "alert-triangle";
        } else if (["passed", "secure", "created", "recorded", "refreshed", "started", "enabled", "success"].some(function (token) { return text.includes(token); })) {
            tone = "success";
        } else if (text.includes("stopped") || text.includes("disabled")) {
            tone = "neutral";
            icon = "power";
        }

        return { tone: tone, icon: icon, category: category };
    }

    function emptyState(icon, title, description, compact) {
        return (
            '<div class="empty-state' + (compact ? " empty-state--compact empty-state--borderless" : "") + '">' +
                '<span class="empty-icon">' + iconMarkup(icon) + "</span>" +
                '<div class="empty-copy">' +
                    '<span class="empty-title">' + escapeHtml(title) + "</span>" +
                    '<span class="empty-desc">' + escapeHtml(description) + "</span>" +
                "</div>" +
            "</div>"
        );
    }

    function renderActivity(entries) {
        if (!Array.isArray(entries) || !entries.length) {
            return emptyState("activity", "No activity yet", "Verification, baseline and monitoring events will appear here.", true);
        }

        return entries.slice(0, 10).map(function (entry) {
            const message = typeof entry === "string" ? entry : (entry.message || "");
            const time = typeof entry === "string" ? "Unknown" : (entry.time || "Unknown");
            const meta = activityMeta(message);

            return (
                '<div class="timeline-row">' +
                    '<span class="timeline-icon tone-' + meta.tone + '">' + iconMarkup(meta.icon) + "</span>" +
                    '<div class="timeline-body">' +
                        '<div class="timeline-message">' + escapeHtml(message) + "</div>" +
                        '<div class="timeline-sub">' + escapeHtml(meta.category) + "</div>" +
                    "</div>" +
                    '<span class="timeline-time">' + escapeHtml(time) + "</span>" +
                "</div>"
            );
        }).join("");
    }

    function setIcon(id, icon, tone) {
        const node = document.getElementById(id);
        if (!node) return;
        node.className = "metric-icon" + (tone && tone !== "neutral" ? " tone-" + tone : "");
        node.innerHTML = iconMarkup(icon);
    }

    function updateStatus(data) {
        const meta = (Aegis.statusMeta || function () { return { tone: "neutral", label: "Awaiting verification" }; })(data.status);
        const alerts = Array.isArray(data.alerts) ? data.alerts : [];
        const alertCount = alerts.length;
        const monitorRunning = Boolean(data.monitor_running);
        const verificationLogs = (data.command_logs && Array.isArray(data.command_logs.verification)) ? data.command_logs.verification : [];
        const latestVerification = verificationLogs[0] || null;

        /* Integrity metric */
        const integrityValue = document.getElementById("integrityValue");
        if (integrityValue) {
            integrityValue.textContent = meta.label;
            integrityValue.classList.remove("tone-success", "tone-danger", "tone-warning");
            if (meta.tone !== "neutral") integrityValue.classList.add("tone-" + meta.tone);
        }
        setIcon("integrityIcon", meta.icon === "shield" ? "shield" : meta.icon, meta.tone);

        const integrityMeta = document.getElementById("integrityMeta");
        if (integrityMeta) {
            integrityMeta.className = "metric-foot" + (meta.tone === "danger" ? " tone-danger" : meta.tone === "warning" ? " tone-warning" : "");
            integrityMeta.innerHTML = iconMarkup("clock") + "<span>" +
                (latestVerification ? "Last compared " + escapeHtml(latestVerification.time || "Unknown") : "No verification comparison recorded") +
                "</span>";
        }

        /* Verification hero */
        const hero = document.getElementById("verificationHero");
        if (hero) {
            hero.className = "verification-hero tone-" + meta.tone;
            const heroIcon = hero.querySelector(".verification-hero-icon");
            if (heroIcon) heroIcon.innerHTML = iconMarkup(meta.icon);
            const title = document.getElementById("verificationTitle");
            if (title) title.textContent = meta.label;
            const desc = document.getElementById("verificationDescription");
            if (desc) desc.textContent = meta.description;
            const pill = document.getElementById("verificationPill");
            if (pill) {
                pill.className = "pill pill--lg tone-" + meta.tone;
                pill.textContent = meta.short;
            }
        }

        /* Monitoring metric */
        const monitorValue = document.getElementById("monitorValue");
        if (monitorValue) monitorValue.textContent = monitorRunning ? "Active" : "Inactive";

        setIcon("monitorIcon", "activity", monitorRunning ? "success" : "neutral");

        const monitorBadge = document.getElementById("monitorBadge");
        if (monitorBadge) {
            monitorBadge.className = "pill" + (monitorRunning ? " tone-success" : "");
            monitorBadge.innerHTML =
                '<span class="status-dot' + (monitorRunning ? " tone-success is-live" : "") + '" aria-hidden="true"></span>' +
                (monitorRunning ? "Watching" : "Stopped");
        }

        const monitorMeta = document.getElementById("monitorMeta");
        if (monitorMeta) {
            monitorMeta.innerHTML = iconMarkup("info") + "<span>" +
                (monitorRunning ? "Background monitor process is running." : "No background monitor process is running.") +
                "</span>";
        }

        /* Alerts metric */
        const alertValue = document.getElementById("alertValue");
        if (alertValue) {
            alertValue.textContent = String(alertCount);
            alertValue.classList.toggle("tone-danger", alertCount > 0);
        }
        setIcon("alertIcon", "alert-triangle", alertCount > 0 ? "danger" : "neutral");

        const alertMeta = document.getElementById("alertMeta");
        if (alertMeta) {
            alertMeta.className = "metric-foot" + (alertCount > 0 ? " tone-danger" : "");
            alertMeta.innerHTML = iconMarkup(alertCount > 0 ? "alert-triangle" : "check") + "<span>" +
                (alertCount > 0 ? "Open violations require investigation." : "No active integrity alerts.") +
                "</span>";
        }

        /* Recent activity */
        const activityNode = document.getElementById("dashboardActivity");
        if (activityNode) {
            activityNode.innerHTML = renderActivity(data.recent_activity || []);
        }

        const activitySummary = document.getElementById("activitySummary");
        if (activitySummary) {
            if (Array.isArray(data.recent_activity) && data.recent_activity.length) {
                const first = data.recent_activity[0];
                const message = typeof first === "string" ? first : (first.message || "");
                const time = typeof first === "string" ? "Unknown" : (first.time || "Unknown");
                activitySummary.textContent = "Latest: " + time + " · " + message;
            } else {
                activitySummary.textContent = "No recent activity recorded.";
            }
        }

        /* Last updated */
        const lastUpdated = document.getElementById("lastUpdatedText");
        if (lastUpdated) {
            lastUpdated.textContent = "State updated " + (data.updated_at || "—");
        }

        /* Quick action */
        const startButton = document.getElementById("dashboardStartMonitor");
        const startLabel = document.getElementById("dashboardStartMonitorLabel");
        if (startButton) startButton.disabled = monitorRunning;
        if (startLabel) startLabel.textContent = monitorRunning ? "Monitoring active" : "Start monitoring";

        if (Aegis.refreshIcons) Aegis.refreshIcons();
    }

    async function refreshDashboard() {
        try {
            const response = await fetch("/api/status", { cache: "no-store" });
            if (!response.ok) throw new Error("Status request failed");
            const data = await response.json();
            updateStatus(data);
        } catch (error) {
            /* Keep the last known values visible. */
        }
    }

    /* ---------------------------------------------------------------------
       Event explorer
       --------------------------------------------------------------------- */
    function renderEvents(events) {
        if (!Array.isArray(events) || !events.length) {
            return emptyState("files", "No events in this snapshot", "This snapshot does not contain any event records.", false);
        }

        const rows = events.map(function (row) {
            const normalized = row.normalized
                ? JSON.stringify(row.normalized, null, 2)
                : "Normalized event not available for this snapshot format.";

            return (
                "<tr>" +
                    '<td class="cell-num">' + escapeHtml(row.event_id == null ? "N/A" : row.event_id) + "</td>" +
                    '<td class="cell-mono break-anywhere">' + escapeHtml(row.hash || "N/A") + "</td>" +
                    "<td>" +
                        '<details class="tech-details" style="margin-top: 0; border-top: 0; padding-top: 0;">' +
                            "<summary>View payload</summary>" +
                            '<pre class="terminal mt-2">' + escapeHtml(normalized) + "</pre>" +
                        "</details>" +
                    "</td>" +
                "</tr>"
            );
        }).join("");

        return (
            '<div class="table-card">' +
                '<div class="table-scroll table-scroll--tall">' +
                    "<table>" +
                        "<caption class=\"sr-only\">Snapshot event records</caption>" +
                        "<thead><tr><th>Record ID</th><th>Event hash</th><th>Normalized event</th></tr></thead>" +
                        "<tbody>" + rows + "</tbody>" +
                    "</table>" +
                "</div>" +
            "</div>"
        );
    }

    async function loadSnapshotEvents() {
        const selector = document.getElementById("snapshotSelector");
        const explorer = document.getElementById("eventExplorer");
        if (!selector || !explorer) return;

        const snapshot = selector.value;
        if (!snapshot) {
            explorer.innerHTML = emptyState("files", "No snapshot selected", "Choose a snapshot above to inspect its events.", true);
            Aegis.refreshIcons && Aegis.refreshIcons();
            return;
        }

        explorer.innerHTML =
            '<div class="empty-state empty-state--compact">' +
                '<span class="spinner" aria-hidden="true"></span>' +
                '<div class="empty-copy"><span class="empty-title">Loading events</span><span class="empty-desc">Reading ' + escapeHtml(snapshot) + "</span></div>" +
            "</div>";

        try {
            const response = await fetch("/api/events/" + encodeURIComponent(snapshot), { cache: "no-store" });
            const data = await response.json();

            if (!response.ok) {
                explorer.innerHTML = emptyState("alert-triangle", "Unable to load events", data.error || "The snapshot could not be read.", true);
            } else {
                explorer.innerHTML = renderEvents(data.events);
            }
        } catch (error) {
            explorer.innerHTML = emptyState("alert-triangle", "Unable to load events", "A network error occurred while reading the snapshot.", true);
        }

        Aegis.refreshIcons && Aegis.refreshIcons();
    }

    function wireSnapshotInspect() {
        document.querySelectorAll("[data-inspect-snapshot]").forEach(function (button) {
            button.addEventListener("click", function () {
                const snapshot = button.getAttribute("data-inspect-snapshot");
                const selector = document.getElementById("snapshotSelector");
                if (selector) selector.value = snapshot;
                loadSnapshotEvents();
                document.getElementById("eventExplorer")?.scrollIntoView({ behavior: "smooth", block: "center" });
            });
        });
    }

    function wireQuickActions() {
        const startButton = document.getElementById("dashboardStartMonitor");
        if (!startButton) return;

        startButton.addEventListener("click", async function () {
            if (startButton.disabled) return;
            const label = document.getElementById("dashboardStartMonitorLabel");
            const previous = label ? label.textContent : "Start monitoring";
            if (label) label.textContent = "Starting monitor…";
            startButton.disabled = true;

            try {
                const response = await fetch("/api/monitor/start", { method: "POST" });
                const data = await response.json();
                if (!response.ok || !data.success) throw new Error(data.message || "Monitor could not start");
                Aegis.showToast && Aegis.showToast(data.message || "Monitor started", "success");
                await refreshDashboard();
            } catch (error) {
                if (label) label.textContent = previous;
                startButton.disabled = false;
                Aegis.showToast && Aegis.showToast(error.message || "Monitor could not start", "danger");
            }
        });
    }

    document.addEventListener("DOMContentLoaded", function () {
        wireSnapshotInspect();
        wireQuickActions();

        const loadButton = document.getElementById("loadEventsBtn");
        loadButton?.addEventListener("click", loadSnapshotEvents);

        Aegis.refreshIcons && Aegis.refreshIcons();
        refreshDashboard();
        window.setInterval(refreshDashboard, 5000);
    });
})();
