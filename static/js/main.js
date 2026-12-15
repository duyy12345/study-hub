(function initTheme() {
    const saved = localStorage.getItem("studyhub-theme") || "light";
    document.documentElement.setAttribute("data-theme", saved);
})();

function toggleTheme(event) {
    const current = document.documentElement.getAttribute("data-theme") || "light";
    const next = current === "light" ? "dark" : "light";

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
                    duration: 520,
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

// Hiệu ứng đếm số mượt mà cho các thẻ KPI (giống số liệu trong video)
function animateCounter(el, target, suffix = "", duration = 850) {
    if (!el) return;
    const startTime = performance.now();
    function tick(now) {
        const progress = Math.min((now - startTime) / duration, 1);
        const eased = 1 - Math.pow(1 - progress, 4);
        const currentVal = Math.round(eased * target);
        el.textContent = currentVal + suffix;
        if (progress < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
}

// Tự động định vị thanh chỉ báo xanh trên Icon Rail & kích hoạt stagger cards
document.addEventListener("DOMContentLoaded", () => {
    updateThemeIcon();

    const activeBtn = document.querySelector(".rail-btn.active");
    const indicator = document.getElementById("railIndicator");
    if (activeBtn && indicator) {
        indicator.style.transform = `translateY(${activeBtn.offsetTop + 8}px)`;
    }

    const staggerNodes = document.querySelectorAll(".stagger-item");
    staggerNodes.forEach((node, idx) => {
        node.style.animationDelay = `${Math.min(idx * 55, 500)}ms`;
    });
});