/* AegisChain — Activity audit workspace */
(function () {
    "use strict";

    const Aegis = window.Aegis || {};

    function wireFilters() {
        const search = document.getElementById("activitySearch");
        const category = document.getElementById("activityCategory");
        const outcome = document.getElementById("activityOutcome");
        const rowsContainer = document.getElementById("activityRows");
        const count = document.getElementById("activityFilterCount");
        const noResults = document.getElementById("activityNoResults");

        if (!rowsContainer) return;

        const rows = Array.from(rowsContainer.querySelectorAll(".event-row:not(.event-row-head)"));

        function apply() {
            const query = (search?.value || "").trim().toLowerCase();
            const categoryValue = category?.value || "";
            const outcomeValue = outcome?.value || "";
            let shown = 0;

            rows.forEach(function (row) {
                const haystack = row.getAttribute("data-search") || "";
                const rowCategory = row.getAttribute("data-category") || "";
                const rowTone = row.getAttribute("data-tone") || "";

                const visible =
                    (!query || haystack.includes(query)) &&
                    (!categoryValue || rowCategory === categoryValue) &&
                    (!outcomeValue || rowTone === outcomeValue);

                row.classList.toggle("hidden", !visible);
                if (visible) shown += 1;
            });

            if (count) count.textContent = shown + " shown";
            noResults?.classList.toggle("hidden", shown !== 0);
        }

        search?.addEventListener("input", apply);
        category?.addEventListener("change", apply);
        outcome?.addEventListener("change", apply);
        apply();
    }

    function wireCollapsibleCard(panelId, contentId) {
        const panel = document.getElementById(panelId);
        const content = document.getElementById(contentId);
        if (!panel || !content) return;

        const head = panel.querySelector(".card-head");
        const chevron = panel.querySelector(".card-chevron"); // Target the span, not the <i> inside
        if (!head || !chevron) return;

        let expanded = true;

        function setExpanded(isExpanded) {
            expanded = isExpanded;
            content.classList.toggle("hidden", !expanded);
            head.setAttribute("aria-expanded", expanded);
            chevron.style.transform = expanded ? "rotate(0deg)" : "rotate(-90deg)";
        }

        head.addEventListener("click", function () {
            setExpanded(!expanded);
        });

        head.addEventListener("keydown", function (e) {
            if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                setExpanded(!expanded);
            }
        });

        // Initialize
        setExpanded(true);
    }

    document.addEventListener("DOMContentLoaded", function () {
        wireFilters();
        wireCollapsibleCard("eventTimelinePanel", "eventTimelineContent");
        wireCollapsibleCard("commandAuditPanel", "commandAuditContent");
        Aegis.refreshIcons && Aegis.refreshIcons();
    });
})();
