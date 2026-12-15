// Default to the crisp Light Sage theme unless the user explicitly chose dark
(function initTheme() {
    const saved = localStorage.getItem("studyhub-theme") || "light";
    document.documentElement.setAttribute("data-theme", saved);
})();

function toggleTheme(event) {
    const current = document.documentElement.getAttribute("data-theme") || "light";
    const next = current === "light" ? "dark" : "light";

    // Smooth circular reveal transition (like the video) if supported by the browser
    if (document.startViewTransition && event) {
        const x = event.clientX;
        const y = event.clientY;
        const endRadius = Math.hypot(
            Math.max(x, window.innerWidth - x),
            Math.max(y, window.innerHeight - y)
        );
        const transition = document.startViewTransition(() => {
            document.documentElement.setAttribute("data-theme", next);
            localStorage.setItem("studyhub-theme", next);
            updateThemeIcon();
        });
        transition.ready.then(() => {
            document.documentElement.animate(
                {
                    clipPath: [
                        `circle(0px at ${x}px ${y}px)`,
                        `circle(${endRadius}px at ${x}px ${y}px)`
                    ]
                },
                {
                    duration: 450,
                    easing: "cubic-bezier(0.22, 1, 0.36, 1)",
                    pseudoElement: "::view-transition-new(root)"
                }
            );
        });
    } else {
        document.documentElement.setAttribute("data-theme", next);
        localStorage.setItem("studyhub-theme", next);
        updateThemeIcon();
    }
}

function updateThemeIcon() {
    const btn = document.getElementById("themeToggleBtn");
    if (!btn) return;
    const isLight = (document.documentElement.getAttribute("data-theme") || "light") === "light";
    btn.textContent = isLight ? "🌙" : "☀️";
    btn.title = isLight ? "Switch to Dark Mode" : "Switch to Light Mode";
}

function toggleAvatarMenu(e) {
    e.stopPropagation();
    const menu = document.getElementById("avatarMenu");
    if (menu) menu.classList.toggle("show");
}

document.addEventListener("click", () => {
    const menu = document.getElementById("avatarMenu");
    if (menu) menu.classList.remove("show");
});

// Global shortcuts: '/' to focus search, 'N' to create a new note
document.addEventListener("keydown", (e) => {
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select" || e.target.isContentEditable) {
        return;
    }

    if (e.key === "/") {
        const searchBox = document.querySelector("[data-shortcut-search]");
        if (searchBox) {
            e.preventDefault();
            searchBox.focus();
        }
    } else if (e.key.toLowerCase() === "n") {
        e.preventDefault();
        if (window.location.pathname === "/notes") {
            const noteInput = document.getElementById("newNoteContent");
            if (typeof expandCreateBox === "function") expandCreateBox();
            if (noteInput) noteInput.focus();
        } else {
            window.location.href = "/notes?new=1";
        }
    }
});

// Apply smooth staggered entrance animation to cards on page load
document.addEventListener("DOMContentLoaded", () => {
    updateThemeIcon();
    const cards = document.querySelectorAll(
        ".stat-card, .guide-card, .card, .panel-card, .lec-item, .folder-card, .note-item, .mini-fc"
    );
    cards.forEach((card, idx) => {
        card.style.opacity = "0";
        card.style.animation = `cardPopIn 0.42s cubic-bezier(0.22, 1, 0.36, 1) ${Math.min(idx * 45, 450)}ms forwards`;
    });
});