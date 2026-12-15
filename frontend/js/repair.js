"use strict";

let currentUser = null;

let datasets = [];

let selectedFileId = null;

let previewToken = null;

let busy = false;


function element(id) {

    return document.getElementById(id);

}


function showStatus(message, type = "") {

    const status = element("status");

    status.textContent = message;

    status.className = `status ${type}`;

}


function updateControls() {

    const ready = Boolean(
        selectedFileId &&
        element("confirm-columns").checked
    );

    element("dataset-select").disabled = busy;

    element("method-select").disabled = busy;

    element("confirm-columns").disabled = busy;

    document.querySelectorAll(
        "#protected-columns input"
    ).forEach(input => {

        input.disabled = busy;

    });

    element("benchmark-btn").disabled =
        busy || !ready;

    element("preview-btn").disabled =
        busy || !ready;

    element("download-btn").disabled =
        busy ||
        !ready ||
        !previewToken ||
        !element("approve-repair").checked;

    element("save-btn").disabled = element("download-btn").disabled;

    element("approve-repair").disabled = busy;

}


function setBusy(value) {

    busy = value;

    updateControls();

}


function invalidatePreview() {

    previewToken = null;

    element("approve-repair").checked = false;

    element("preview-section").hidden = true;
    element("saved-version-link").hidden = true;

    updateControls();

}


async function apiRequest(url, options = {}) {

    const response = await fetch(url, {

        credentials: "same-origin",

        ...options,

        headers: {

            "Accept": "application/json",

            ...(options.headers || {})

        }

    });

    if (response.status === 401) {

        window.location.href = "/login.html";

        throw new Error("Please log in again.");

    }

    const data = await response.json();

    if (!response.ok || !data.success) {

        throw new Error(
            data.message || "Request failed"
        );

    }

    return data;

}


function postJSON(url, data) {

    return apiRequest(url, {

        method: "POST",

        headers: {
            "Content-Type": "application/json"
        },

        body: JSON.stringify(data)

    });

}


function getExcludedPositions() {

    return Array.from(

        document.querySelectorAll(
            "#protected-columns input:checked"
        )

    ).map(input => Number(input.value));

}


function appendRow(tableBody, values) {

    const row = document.createElement("tr");

    values.forEach(value => {

        const cell = document.createElement("td");

        cell.textContent = String(value ?? "—");

        row.appendChild(cell);

    });

    tableBody.appendChild(row);

}


function formatNumber(value) {

    return typeof value === "number" &&
        Number.isFinite(value)

        ? value.toFixed(4)

        : "—";

}


// ============================================================
// LOAD AVAILABLE DATASETS
// ============================================================

async function initialize() {

    setBusy(true);

    try {

        const auth = await apiRequest("/api/auth/me");

        currentUser = auth.user;

        const result = await apiRequest(

            `/api/files/list?user_id=${
                encodeURIComponent(currentUser.id)
            }`

        );

        datasets = result.files || [];

        const select = element("dataset-select");

        datasets.forEach(file => {

            const option = document.createElement("option");

            option.value = file.id;

            option.textContent = file.name;

            select.appendChild(option);

        });

        const requested = new URLSearchParams(window.location.search).get("dataset");
        if (requested && datasets.some(file => String(file.id) === requested)) {
            select.value = requested;
            await loadSchema();
            return;
        }

        if (datasets.length === 0) {

            showStatus(
                "Upload a dataset from the dashboard first."
            );

        } else {

            showStatus(
                "Select a dataset to begin."
            );

        }

    } catch (error) {

        showStatus(error.message, "error");

    } finally {

        setBusy(false);

    }

}


// ============================================================
// LOAD DATASET SCHEMA
// ============================================================

async function loadSchema() {

    invalidatePreview();

    element("confirm-columns").checked = false;

    element("benchmark-section").hidden = true;

    element("protected-columns").replaceChildren();

    const id = Number(
        element("dataset-select").value
    );

    selectedFileId = null;

    element("dataset-rows").textContent = "--";

    element("dataset-columns").textContent = "--";

    element("dataset-missing").textContent = "--";

    if (!Number.isInteger(id) || id <= 0) {

        showStatus("Select a dataset.");

        updateControls();

        return;

    }

    setBusy(true);

    try {

        showStatus("Loading dataset schema...");

        const result = await apiRequest(

            `/api/files/${id}/repair/schema`

        );

        selectedFileId = id;

        element("dataset-rows").textContent =
            result.rows;

        element("dataset-columns").textContent =
            result.columns.length;

        const missing = result.columns.reduce(

            (total, column) =>
                total + column.missing_values,

            0

        );

        element("dataset-missing").textContent =
            missing;

        const container = element("protected-columns");

        result.columns.forEach(column => {

            const label = document.createElement("label");

            label.className = "check-row";

            const checkbox = document.createElement("input");

            checkbox.type = "checkbox";

            checkbox.value = column.position;

            checkbox.checked =
                /(^|[^a-z0-9])(id|target|label|phone|mobile|postal|account|code)([^a-z0-9]|$)/i
                    .test(column.name);

            checkbox.addEventListener("change", () => {

                element("confirm-columns").checked = false;

                element("benchmark-section").hidden = true;

                invalidatePreview();

            });

            const text = document.createElement("span");

            text.textContent =

                `${column.name} (${column.dtype}) — ` +
                `${column.missing_values} missing`;

            label.appendChild(checkbox);

            label.appendChild(text);

            container.appendChild(label);

        });

        showStatus(
            "Review protected columns before benchmarking.",
            "success"
        );

    } catch (error) {

        selectedFileId = null;

        showStatus(error.message, "error");

    } finally {

        setBusy(false);

    }

}


// ============================================================
// BENCHMARK ALGORITHMS
// ============================================================

async function runBenchmark() {

    if (!selectedFileId || busy) return;

    invalidatePreview();

    setBusy(true);

    element("benchmark-section").hidden = true;

    try {

        showStatus(
            "Benchmarking median, KNN and iterative imputation..."
        );

        const result = await postJSON(

            `/api/files/${selectedFileId}/repair/benchmark`,

            {
                excluded_positions: getExcludedPositions()
            }

        );

        const report = result.benchmark;

        const body = element("benchmark-results");

        body.replaceChildren();

        element("benchmark-section").hidden = false;

        if (report.status !== "ok") {

            element("recommendation").textContent =

                "Not enough eligible observations to compare methods reliably.";

            showStatus(
                "Benchmark skipped. Review the dataset."
            );

            return;

        }

        (report.results || []).forEach(item => {

            appendRow(body, [

                item.method,

                formatNumber(item.normalized_mae),

                formatNumber(item.normalized_rmse)

            ]);

        });

        const method = report.recommended_method;

        element("recommendation").textContent = method

            ? `Recommended method: ${method.toUpperCase()} — based on masked-value validation.`

            : "No reliable recommendation available.";

        if (["median", "knn", "iterative"].includes(method)) {

            element("method-select").value = method;

        }

        showStatus(
            "Benchmark completed successfully.",
            "success"
        );

    } catch (error) {

        showStatus(error.message, "error");

    } finally {

        setBusy(false);

    }

}


// ============================================================
// PREVIEW REPAIRED VALUES
// ============================================================

async function generatePreview() {

    if (!selectedFileId || busy) return;

    invalidatePreview();

    setBusy(true);

    try {

        showStatus("Generating intelligent repair preview...");

        const result = await postJSON(

            `/api/files/${selectedFileId}/repair/preview`,

            {

                method: element("method-select").value,

                excluded_positions: getExcludedPositions()

            }

        );

        previewToken = result.preview_token;

        const summary = result.summary;

        element("missing-before").textContent =
            summary.missing_before;

        element("missing-after").textContent =
            summary.missing_after;

        element("repaired-values").textContent =
            summary.repaired_values;

        const body = element("preview-results");

        body.replaceChildren();

        (result.changes || []).forEach(change => {

            appendRow(body, [

                change.row_position + 1,

                change.column,

                "Missing",

                formatNumber(change.after)

            ]);

        });

        if (!result.changes || result.changes.length === 0) {

            appendRow(body, [

                "—",

                "No values were repaired",

                "—",

                "—"

            ]);

        }

        element("preview-section").hidden = false;

        showStatus(

            "Preview ready. Review and approve before downloading.",

            "success"

        );

    } catch (error) {

        invalidatePreview();

        showStatus(error.message, "error");

    } finally {

        setBusy(false);

    }

}

async function downloadDataset() {

    if (
        !selectedFileId ||
        !previewToken ||
        !element("approve-repair").checked ||
        busy
    ) {

        return;

    }

    setBusy(true);

    try {

        showStatus("Preparing repaired CSV...");

        const response = await fetch(

            `/api/files/${selectedFileId}/repair/download`,

            {

                method: "POST",

                credentials: "same-origin",

                headers: {

                    "Content-Type": "application/json"

                },

                body: JSON.stringify({

                    preview_token: previewToken

                })

            }

        );

        if (response.status === 401) {

            window.location.href = "/login.html";

            return;

        }

        if (!response.ok) {

            const data = await response.json();

            throw new Error(
                data.message || "Download failed"
            );

        }

        const contentType =
            response.headers.get("Content-Type") || "";

        if (!contentType.includes("text/csv")) {

            throw new Error(
                "The server did not return a CSV file."
            );

        }

        const blob = await response.blob();

        const url = URL.createObjectURL(blob);

        const link = document.createElement("a");

        link.href = url;

        link.download =

            `dataset_${selectedFileId}_${
                element("method-select").value
            }_repaired.csv`;

        document.body.appendChild(link);

        link.click();

        link.remove();

        setTimeout(() => URL.revokeObjectURL(url), 1000);

        showStatus(

            "Repaired dataset downloaded successfully.",

            "success"

        );

    } catch (error) {

        showStatus(error.message, "error");

    } finally {

        setBusy(false);

    }

}


// ============================================================
async function saveDatasetVersion() {
    if (!selectedFileId || !previewToken || !element("approve-repair").checked || busy) return;
    setBusy(true);
    try {
        showStatus("Saving repaired dataset version...");
        const data = await postJSON(`/api/files/${selectedFileId}/repair/save`, {preview_token: previewToken});
        const id = Number(data.file.id);
        if (!Number.isInteger(id) || id <= 0) throw new Error("Invalid saved dataset response");
        const link = element("saved-version-link");
        link.href = `/intelligence.html?dataset=${encodeURIComponent(id)}`;
        link.hidden = false;
        showStatus(`Saved ${data.file.name} as a new version.`, "success");
    } catch (error) {
        showStatus(error.message, "error");
    } finally {
        setBusy(false);
    }
}

element("dataset-select").addEventListener(

    "change",

    loadSchema

);

element("confirm-columns").addEventListener(

    "change",

    () => {

        invalidatePreview();

        updateControls();

    }

);

element("method-select").addEventListener(

    "change",

    invalidatePreview

);

element("benchmark-btn").addEventListener(

    "click",

    runBenchmark

);

element("preview-btn").addEventListener(

    "click",

    generatePreview

);

element("approve-repair").addEventListener(

    "change",

    updateControls

);

element("download-btn").addEventListener(

    "click",

    downloadDataset

);

element("save-btn").addEventListener("click", saveDatasetVersion);

initialize();
