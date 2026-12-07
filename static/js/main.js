let currentLectureId = null;
let hasPdf = false;
let showingPdf = true;

function toggleModal(id) {
    document.getElementById(id).classList.toggle("show");
}

function toggleDrawer() {
    document.getElementById("libraryDrawer").classList.toggle("collapsed");
}

function openUploadModal() {
    toggleModal("lectureModal");
}

function selectSubjectChip(subId, btnEl) {
    document.getElementById("selectedSubjectId").value = subId;
    document.querySelectorAll(".sub-choice").forEach(b => b.classList.remove("selected"));
    btnEl.classList.add("selected");
}

function toggleNewSubForm() {
    const box = document.getElementById("newSubInline");
    const isHidden = box.style.display === "none";
    box.style.display = isHidden ? "flex" : "none";
    if (isHidden) document.getElementById("newSubNameInput").focus();
}

async function createNewSubject() {
    const input = document.getElementById("newSubNameInput");
    const name = input.value.trim();
    if (!name) return;

    const formData = new FormData();
    formData.append("name", name);

    const res = await fetch("/api/subjects", { method: "POST", body: formData });
    if (res.ok) {
        const sub = await res.json();
        const chipList = document.getElementById("subjectChipList");
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "sub-choice";
        btn.dataset.id = sub.id;
        btn.textContent = sub.name;
        btn.onclick = () => selectSubjectChip(sub.id, btn);
        chipList.appendChild(btn);

        selectSubjectChip(sub.id, btn);
        input.value = "";
        document.getElementById("newSubInline").style.display = "none";
    }
}

function filterLectures() {
    const q = document.getElementById("searchLectureInput").value.toLowerCase().trim();
    document.querySelectorAll(".subject-block").forEach(block => {
        const subName = block.dataset.subName || "";
        const cards = block.querySelectorAll(".lec-card");
        let visibleCount = 0;

        cards.forEach(card => {
            const title = card.dataset.title || "";
            if (subName.includes(q) || title.includes(q)) {
                card.style.display = "flex";
                visibleCount++;
            } else {
                card.style.display = "none";
            }
        });

        block.style.display = (subName.includes(q) || visibleCount > 0) ? "block" : "none";
    });
}

const dropZone = document.getElementById("dropZone");
const fileInput = document.getElementById("slideFileInput");

["dragenter", "dragover"].forEach(evt => {
    dropZone.addEventListener(evt, (e) => {
        e.preventDefault();
        dropZone.classList.add("dragover");
    });
});

["dragleave", "drop"].forEach(evt => {
    dropZone.addEventListener(evt, (e) => {
        e.preventDefault();
        dropZone.classList.remove("dragover");
    });
});

dropZone.addEventListener("drop", (e) => {
    if (e.dataTransfer.files.length) {
        fileInput.files = e.dataTransfer.files;
        handleFileSelected(e.dataTransfer.files[0]);
    }
});

fileInput.addEventListener("change", () => {
    if (fileInput.files.length) handleFileSelected(fileInput.files[0]);
});

function handleFileSelected(file) {
    const ext = file.name.split(".").pop().toLowerCase();
    const sizeMB = (file.size / (1024 * 1024)).toFixed(2);

    const iconEl = document.getElementById("sfcIcon");
    iconEl.textContent = ext.toUpperCase();
    iconEl.className = `file-type-icon type-${ext === "pdf" ? "pdf" : "pptx"}`;

    document.getElementById("sfcName").textContent = file.name;
    document.getElementById("sfcSize").textContent = `${sizeMB} MB`;

    dropZone.style.display = "none";
    document.getElementById("selectedFileCard").style.display = "flex";

    const titleInput = document.getElementById("lectureTitleInput");
    if (!titleInput.value.trim()) {
        titleInput.value = file.name.replace(/\.[^/.]+$/, "").replace(/[_-]+/g, " ");
    }
}

function clearSelectedFile() {
    fileInput.value = "";
    document.getElementById("selectedFileCard").style.display = "none";
    dropZone.style.display = "block";
}

document.getElementById("lectureForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const subjectId = document.getElementById("selectedSubjectId").value;
    if (!subjectId) {
        alert("Vui lòng tạo hoặc chọn một môn học trước khi lưu.");
        return;
    }

    const btn = document.getElementById("btnUploadLecture");
    btn.textContent = "Đang tải lên...";
    btn.disabled = true;

    const res = await fetch("/api/lectures", { method: "POST", body: new FormData(e.target) });
    if (res.ok) {
        const data = await res.json();
        window.location.href = `/?lecture=${data.id}`;
    } else {
        const err = await res.json();
        alert(err.error || "Lỗi khi tải bài giảng");
        btn.textContent = "Lưu bài giảng";
        btn.disabled = false;
    }
});

async function loadLecture(lectureId, subjectName = "") {
    currentLectureId = lectureId;

    document.querySelectorAll(".lec-card").forEach(c => c.classList.remove("active"));
    const activeCard = document.getElementById(`lec-card-${lectureId}`);
    if (activeCard) {
        activeCard.classList.add("active");
        if (!subjectName) subjectName = activeCard.dataset.subName || "";
    }

    const res = await fetch(`/api/lectures/${lectureId}`);
    if (!res.ok) return;
    const data = await res.json();

    const subBadge = document.getElementById("activeSubjectBadge");
    if (subjectName) {
        subBadge.textContent = subjectName;
        subBadge.style.display = "inline-block";
    } else {
        subBadge.style.display = "none";
    }

    document.getElementById("currentLectureTitle").textContent = data.title;
    document.getElementById("emptySlideHint").style.display = "none";
    document.getElementById("readerActions").style.display = "flex";
    document.getElementById("reviewCheckbox").checked = data.is_reviewed === 1;

    const pdfFrame = document.getElementById("pdfFrame");
    const textBox = document.getElementById("extractedTextBox");
    const viewSwitcher = document.getElementById("viewSwitcher");
    const btnCopy = document.getElementById("btnCopyText");
    const btnDownload = document.getElementById("btnDownloadOriginal");

    textBox.textContent = data.extracted_text || "Bài giảng này chưa có văn bản trích xuất.";
    btnCopy.style.display = data.extracted_text ? "inline-block" : "none";

    if (data.file_name) {
        btnDownload.style.display = "inline-block";
        btnDownload.href = `/lectures/${lectureId}/file?download=1`;
    } else {
        btnDownload.style.display = "none";
    }

    if (data.mime_type === "application/pdf") {
        hasPdf = true;
        showingPdf = true;
        viewSwitcher.style.display = "flex";
        switchSlideView("pdf");
        pdfFrame.src = `/lectures/${lectureId}/file`;
    } else {
        hasPdf = false;
        showingPdf = false;
        viewSwitcher.style.display = "none";
        pdfFrame.style.display = "none";
        textBox.style.display = "block";
    }
}

function switchSlideView(mode) {
    if (!hasPdf) return;
    const pdfFrame = document.getElementById("pdfFrame");
    const textBox = document.getElementById("extractedTextBox");
    const segPdf = document.getElementById("segPdf");
    const segText = document.getElementById("segText");

    showingPdf = (mode === "pdf");
    pdfFrame.style.display = showingPdf ? "block" : "none";
    textBox.style.display = showingPdf ? "none" : "block";
    segPdf.classList.toggle("active", showingPdf);
    segText.classList.toggle("active", !showingPdf);
}

function copySlideText() {
    navigator.clipboard.writeText(document.getElementById("extractedTextBox").textContent);
    const btn = document.getElementById("btnCopyText");
    btn.textContent = "Đã copy!";
    setTimeout(() => btn.textContent = "Copy Text", 1500);
}

async function toggleCurrentReview() {
    if (!currentLectureId) return;
    const res = await fetch(`/api/lectures/${currentLectureId}/toggle-review`, { method: "POST" });
    if (res.ok) {
        const data = await res.json();
        const card = document.getElementById(`lec-card-${currentLectureId}`);
        if (card) card.classList.toggle("done", data.is_reviewed === 1);
        updateProgressUI();
    }
}

function updateProgressUI() {
    const total = document.querySelectorAll(".lec-card").length;
    const done = document.querySelectorAll(".lec-card.done").length;
    const pct = total > 0 ? Math.round((done / total) * 100) : 0;
    document.getElementById("progressCounter").textContent = `${done}/${total} bài (${pct}%)`;
    document.getElementById("progressBarFill").style.width = `${pct}%`;
}

async function deleteLecture(event, lectureId) {
    event.stopPropagation();
    if (!confirm("Xóa bài giảng này khỏi thư viện?")) return;
    const res = await fetch(`/api/lectures/${lectureId}`, { method: "DELETE" });
    if (res.ok) {
        if (currentLectureId === lectureId) {
            window.location.href = "/";
        } else {
            const card = document.getElementById(`lec-card-${lectureId}`);
            if (card) card.remove();
            updateProgressUI();
        }
    }
}

const autoLecId = new URLSearchParams(window.location.search).get("lecture");
if (autoLecId) loadLecture(parseInt(autoLecId));