/* AegisChain workspace shell — theme, navigation, shared interactions */
(function () {
    "use strict";

    const THEME_KEY = "aegis-theme";
    const SIDEBAR_KEY = "aegis-sidebar";
    const root = document.documentElement;

    const STATUS_MAP = {
        SECURE: {
            tone: "success",
            label: "Integrity verified",
            short: "Verified",
            icon: "shield-check",
            description: "All anchored snapshots match their blockchain records."
        },
        TAMPERED: {
            tone: "danger",
            label: "Integrity violation",
            short: "Violation",
            icon: "alert-triangle",
            description: "One or more snapshots no longer match their anchors."
        },
        BLOCKCHAIN_UNAVAILABLE: {
            tone: "warning",
            label: "Anchor unavailable",
            short: "Local only",
            icon: "server",
            description: "The blockchain node is unreachable; local data only."
        },
        ERROR: {
            tone: "danger",
            label: "Verification error",
            short: "Error",
            icon: "x",
            description: "The last verification run did not complete."
        },
        IDLE: {
            tone: "neutral",
            label: "Awaiting verification",
            short: "Not run",
            icon: "shield",
            description: "Run a verification to compare logs with trusted anchors."
        }
    };

    function escapeHtml(value) {
        return String(value == null ? "" : value)
            .replaceAll("&", "&amp;")
            .replaceAll("<", "&lt;")
            .replaceAll(">", "&gt;")
            .replaceAll('"', "&quot;")
            .replaceAll("'", "&#39;");
    }

    function refreshIcons() {
        if (window.lucide && typeof window.lucide.createIcons === "function") {
            window.lucide.createIcons();
        }
    }

    /* ---------------------------------------------------------------------
       Theme
       --------------------------------------------------------------------- */
    function currentTheme() {
        return root.getAttribute("data-theme") === "light" ? "light" : "dark";
    }

    function syncThemeControls(theme) {
        const toggle = document.getElementById("themeToggle");
        if (toggle) {
            toggle.setAttribute("aria-label", theme === "light" ? "Switch to dark theme" : "Switch to light theme");
            toggle.setAttribute("title", theme === "light" ? "Switch to dark theme" : "Switch to light theme");
        }

        document.querySelectorAll("[data-theme-option]").forEach(function (option) {
            const active = option.getAttribute("data-theme-option") === theme;
            option.classList.toggle("is-active", active);
            option.setAttribute("aria-pressed", active ? "true" : "false");
        });

        const meta = document.querySelector('meta[name="theme-color"]');
        if (meta) {
            meta.setAttribute("content", theme === "light" ? "#ffffff" : "#101214");
        }
    }

    function setTheme(theme, persist) {
        const next = theme === "light" ? "light" : "dark";
        root.setAttribute("data-theme", next);

        if (persist !== false) {
            try {
                localStorage.setItem(THEME_KEY, next);
            } catch (error) {
                /* Storage can be unavailable in private contexts. */
            }
        }

        syncThemeControls(next);
        window.dispatchEvent(new CustomEvent("aegis:themechange", { detail: { theme: next } }));
    }

    function initTheme() {
        setTheme(currentTheme(), false);

        const toggle = document.getElementById("themeToggle");
        toggle?.addEventListener("click", function () {
            setTheme(currentTheme() === "light" ? "dark" : "light");
        });

        document.querySelectorAll("[data-theme-option]").forEach(function (option) {
            option.addEventListener("click", function () {
                setTheme(option.getAttribute("data-theme-option"));
            });
        });
    }

    /* ---------------------------------------------------------------------
       Navigation Drawer
       --------------------------------------------------------------------- */
    function isDesktop() {
        return window.matchMedia("(min-width: 1025px)").matches;
    }

    function initSidebar() {
        const body = document.body;
        const menuButton = document.getElementById("mobileMenu");
        const navDrawer = document.getElementById("navDrawer");
        const navDrawerClose = document.getElementById("navDrawerClose");
        const navDrawerOverlay = document.getElementById("navDrawerOverlay");

        function setDrawerOpen(open) {
            body.classList.toggle("nav-drawer-open", open);
            menuButton?.setAttribute("aria-expanded", open ? "true" : "false");
            menuButton?.setAttribute("aria-label", open ? "Close navigation menu" : "Open navigation menu");
        }

        function openDrawer() {
            setDrawerOpen(true);
        }

        function closeDrawer() {
            setDrawerOpen(false);
        }

        menuButton?.addEventListener("click", function () {
            openDrawer();
        });

        navDrawerClose?.addEventListener("click", function () {
            closeDrawer();
        });

        // Close on backdrop click
        navDrawerOverlay?.addEventListener("click", function () {
            closeDrawer();
        });

        // Close on nav link click (mobile)
        document.querySelectorAll(".nav-drawer .nav-link").forEach(function (link) {
            link.addEventListener("click", function () {
                if (!isDesktop()) closeDrawer();
            });
        });

        // Close on Escape
        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape" && body.classList.contains("nav-drawer-open")) {
                closeDrawer();
            }
        });

        // Close on resize to desktop
        window.addEventListener("resize", function () {
            if (isDesktop()) closeDrawer();
        });

        // Expose drawer functions globally for testing
        window.Aegis.openDrawer = openDrawer;
        window.Aegis.closeDrawer = closeDrawer;
    }

    /* ---------------------------------------------------------------------
       Tabs
       --------------------------------------------------------------------- */
    function initTabs() {
        document.querySelectorAll("[data-tabs]").forEach(function (group) {
            const buttons = Array.from(group.querySelectorAll("[data-tab]"));
            if (!buttons.length) return;

            // Tab panels are siblings of the tab-bar, not children.
            // Find them in the parent container.
            const container = group.parentElement;

            function activate(targetId) {
                buttons.forEach(function (button) {
                    const active = button.getAttribute("data-tab") === targetId;
                    button.classList.toggle("is-active", active);
                    button.setAttribute("aria-selected", active ? "true" : "false");
                    button.setAttribute("tabindex", active ? "0" : "-1");
                });

                if (container) {
                    container.querySelectorAll(".tab-panel").forEach(function (panel) {
                        panel.classList.toggle("is-active", panel.id === targetId);
                    });
                }
            }

            buttons.forEach(function (button, index) {
                button.setAttribute("aria-controls", button.getAttribute("data-tab"));
                button.addEventListener("click", function () {
                    activate(button.getAttribute("data-tab"));
                });

                button.addEventListener("keydown", function (event) {
                    let nextIndex = null;

                    if (event.key === "ArrowRight") nextIndex = (index + 1) % buttons.length;
                    else if (event.key === "ArrowLeft") nextIndex = (index - 1 + buttons.length) % buttons.length;
                    else if (event.key === "Home") nextIndex = 0;
                    else if (event.key === "End") nextIndex = buttons.length - 1;

                    if (nextIndex === null) return;
                    event.preventDefault();
                    const next = buttons[nextIndex];
                    activate(next.getAttribute("data-tab"));
                    next.focus();
                });
            });

            const initial = buttons.find(function (button) {
                return button.classList.contains("is-active");
            }) || buttons[0];

            if (initial) activate(initial.getAttribute("data-tab"));
        });
    }

    /* ---------------------------------------------------------------------
       Modals
       --------------------------------------------------------------------- */
    let lastFocusedElement = null;
    const FOCUSABLE = "button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";

    function focusableWithin(container) {
        return Array.from(container.querySelectorAll(FOCUSABLE)).filter(function (element) {
            return element.offsetParent !== null || element === document.activeElement;
        });
    }

    function openModal(id) {
        const backdrop = document.getElementById(id);
        if (!backdrop) return;

        lastFocusedElement = document.activeElement;
        backdrop.hidden = false;
        document.body.classList.add("modal-open");

        const focusable = focusableWithin(backdrop)[0];
        window.setTimeout(function () {
            focusable?.focus();
        }, 40);
    }

    function closeModal(backdrop) {
        if (!backdrop) return;
        backdrop.hidden = true;

        if (!document.querySelector(".modal-backdrop:not([hidden])")) {
            document.body.classList.remove("modal-open");
        }

        if (lastFocusedElement && typeof lastFocusedElement.focus === "function") {
            lastFocusedElement.focus();
            lastFocusedElement = null;
        }
    }

    function initModals() {
        document.addEventListener("click", function (event) {
            const opener = event.target.closest("[data-modal-open]");
            if (opener) {
                event.preventDefault();
                openModal(opener.getAttribute("data-modal-open"));
                return;
            }

            const closer = event.target.closest("[data-modal-close]");
            if (closer) {
                event.preventDefault();
                closeModal(closer.closest(".modal-backdrop"));
                return;
            }

            if (event.target.classList.contains("modal-backdrop")) {
                closeModal(event.target);
            }
        });

        document.addEventListener("keydown", function (event) {
            const openBackdrop = document.querySelector(".modal-backdrop:not([hidden])");
            if (!openBackdrop) return;

            if (event.key === "Escape") {
                event.preventDefault();
                closeModal(openBackdrop);
                return;
            }

            if (event.key !== "Tab") return;

            const modal = openBackdrop.querySelector(".modal") || openBackdrop;
            const focusables = focusableWithin(modal);
            if (!focusables.length) return;

            const first = focusables[0];
            const last = focusables[focusables.length - 1];
            const active = document.activeElement;

            if (event.shiftKey && (active === first || !modal.contains(active))) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && (active === last || !modal.contains(active))) {
                event.preventDefault();
                first.focus();
            }
        });
    }

    /* ---------------------------------------------------------------------
       Toasts
       --------------------------------------------------------------------- */
    function showToast(message, tone) {
        const rootNode = document.getElementById("toastRoot");
        if (!rootNode) return;

        const safeTone = ["success", "danger", "warning", "info"].includes(tone) ? tone : "info";
        const icons = {
            success: "check",
            danger: "alert-triangle",
            warning: "alert-triangle",
            info: "info"
        };

        const toast = document.createElement("div");
        toast.className = "toast tone-" + safeTone;
        toast.setAttribute("role", "status");
        toast.innerHTML =
            '<span class="toast-icon"><i data-lucide="' + icons[safeTone] + '" aria-hidden="true"></i></span>' +
            '<div class="toast-copy">' + escapeHtml(message) + "</div>" +
            '<button class="toast-close" type="button" aria-label="Dismiss notification"><i data-lucide="x" aria-hidden="true"></i></button>';

        function dismiss() {
            toast.style.opacity = "0";
            toast.style.transform = "translateY(6px)";
            window.setTimeout(function () {
                toast.remove();
            }, 160);
        }

        toast.querySelector(".toast-close")?.addEventListener("click", dismiss);
        rootNode.appendChild(toast);
        refreshIcons();
        window.setTimeout(dismiss, 4800);
    }

    /* ---------------------------------------------------------------------
       Copy buttons
       --------------------------------------------------------------------- */
    function initCopyButtons() {
        document.addEventListener("click", function (event) {
            const button = event.target.closest("[data-copy]");
            if (!button) return;

            const explicit = button.getAttribute("data-copy");
            const targetSelector = button.getAttribute("data-copy-target");
            let value = explicit;

            if (targetSelector) {
                const target = document.querySelector(targetSelector);
                value = target ? target.textContent.trim() : "";
            }

            if (!value) return;

            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(value).then(function () {
                    showToast("Copied to clipboard", "success");
                }).catch(function () {
                    showToast("Unable to copy value", "warning");
                });
            } else {
                showToast("Clipboard is unavailable in this browser", "warning");
            }
        });
    }

    /* ---------------------------------------------------------------------
       Form loading states
       --------------------------------------------------------------------- */
    function initLoadingForms() {
        document.querySelectorAll("form[data-loading]").forEach(function (form) {
            form.addEventListener("submit", function () {
                const button = form.querySelector('[type="submit"]');
                if (!button || button.disabled) return;

                button.disabled = true;
                button.classList.add("is-loading");
                const label = button.getAttribute("data-loading-label") || "Working...";
                button.innerHTML = '<span class="spinner" aria-hidden="true"></span><span>' + escapeHtml(label) + "</span>";
            });
        });
    }

    /* ---------------------------------------------------------------------
       Collapsible panels
       --------------------------------------------------------------------- */
    function initCollapsePanels() {
        document.querySelectorAll(".collapse-trigger").forEach(function (trigger) {
            const panel = trigger.closest(".collapse-panel");
            const content = panel?.querySelector(".collapse-content");
            if (!panel || !content) return;

            const isOpen = panel.classList.contains("is-open");
            trigger.setAttribute("aria-expanded", isOpen ? "true" : "false");

            trigger.addEventListener("click", function () {
                const willOpen = !panel.classList.contains("is-open");
                panel.classList.toggle("is-open", willOpen);
                trigger.setAttribute("aria-expanded", willOpen ? "true" : "false");
            });

            trigger.addEventListener("keydown", function (event) {
                if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    trigger.click();
                }
            });
        });
    }

    /* ---------------------------------------------------------------------
       Global integrity status
       --------------------------------------------------------------------- */
    function applyStatus(data) {
        const meta = STATUS_MAP[data.status] || STATUS_MAP.IDLE;

        ["topbarStatusDot", "navDrawerStatusDot"].forEach(function (id) {
            const dot = document.getElementById(id);
            if (!dot) return;
            dot.classList.remove("tone-success", "tone-danger", "tone-warning", "tone-info");
            dot.classList.add("tone-" + meta.tone);
            dot.classList.toggle("is-live", data.status === "SECURE");
        });

        const topbarText = document.getElementById("topbarStatusText");
        if (topbarText) topbarText.textContent = meta.label;

        const navDrawerText = document.getElementById("navDrawerStatusText");
        if (navDrawerText) {
            navDrawerText.textContent = meta.label;
            navDrawerText.style.color = meta.tone === "danger"
                ? "var(--danger)"
                : meta.tone === "warning"
                    ? "var(--warning)"
                    : meta.tone === "success"
                        ? "var(--success)"
                        : "";
        }

        const alertBadge = document.getElementById("navAlertBadge");
        if (alertBadge) {
            const count = Array.isArray(data.alerts) ? data.alerts.length : 0;
            alertBadge.textContent = String(count);
            alertBadge.classList.toggle("hidden", count === 0);
        }

        window.dispatchEvent(new CustomEvent("aegis:status", { detail: data }));
    }

    async function refreshStatus() {
        try {
            const response = await fetch("/api/status", { cache: "no-store" });
            if (!response.ok) throw new Error("Status request failed");
            const data = await response.json();
            applyStatus(data);
        } catch (error) {
            const topbarText = document.getElementById("topbarStatusText");
            if (topbarText) topbarText.textContent = "Status unavailable";
        }
    }

    window.Aegis = {
        escapeHtml: escapeHtml,
        refreshIcons: refreshIcons,
        showToast: showToast,
        openModal: openModal,
        setTheme: setTheme,
        currentTheme: currentTheme,
        statusMeta: function (status) {
            const key = String(status || "").toUpperCase();
            return STATUS_MAP[key] || STATUS_MAP.IDLE;
        }
    };

    /* ---------------------------------------------------------------------
       Boot
       --------------------------------------------------------------------- */
    function boot() {
        initTheme();
        initSidebar();
        initTabs();
        initModals();
        initCopyButtons();
        initLoadingForms();
        initCollapsePanels();
        refreshIcons();
        refreshStatus();
        window.setInterval(refreshStatus, 10000);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", boot);
    } else {
        boot();
    }
})();
