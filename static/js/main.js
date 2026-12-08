// Khởi tạo giao diện Dark / Light từ localStorage
(function initTheme() {
    const saved = localStorage.getItem("studyhub-theme") || "dark";
    document.documentElement.setAttribute("data-theme", saved);
})();

function toggleTheme() {
    const current = document.documentElement.getAttribute("data-theme") || "dark";
    const next = current === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("studyhub-theme", next);
    updateThemeIcon();
}

function updateThemeIcon() {
    const btn = document.getElementById("themeToggleBtn");
    if (!btn) return;
    const isDark = (document.documentElement.getAttribute("data-theme") || "dark") === "dark";
    btn.textContent = isDark ? "☀️" : "🌙";
    btn.title = isDark ? "Chuyển sang giao diện Sáng" : "Chuyển sang giao diện Tối";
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

// Phím tắt toàn cục: '/' để tìm kiếm, 'N' để tạo ghi chú nhanh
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

document.addEventListener("DOMContentLoaded", updateThemeIcon);