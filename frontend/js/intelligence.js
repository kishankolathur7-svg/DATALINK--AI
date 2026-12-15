const dataset = document.getElementById("dataset");
const target = document.getElementById("target");
const button = document.getElementById("analyze");
const status = document.getElementById("status");
const results = document.getElementById("results");

async function api(url) {

    const response = await fetch(url, {
        credentials: "same-origin"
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


function setText(id, value) {

    document.getElementById(id).textContent =
        value ?? "—";
}


function renderTable(id, rows) {

    const body = document.getElementById(id);

    body.replaceChildren();

    if (rows.length === 0) {

        const tr = document.createElement("tr");
        const td = document.createElement("td");

        td.textContent = "No applicable results";

        td.colSpan = 4;

        tr.appendChild(td);
        body.appendChild(tr);

        return;
    }

    for (const row of rows) {

        const tr = document.createElement("tr");

        for (const value of row) {

            const td = document.createElement("td");

            td.textContent = value ?? "—";

            tr.appendChild(td);
        }

        body.appendChild(tr);
    }
}


async function loadDatasets() {

    try {

        const account = await api("/api/auth/me");

        const data = await api(
            "/api/files/list?user_id=" +
            encodeURIComponent(account.user.id)
        );

        dataset.replaceChildren();

        for (const file of data.files) {

            const option = document.createElement(
                "option"
            );

            option.value = file.id;
            option.textContent = file.name;

            dataset.appendChild(option);
        }

        button.disabled = data.files.length === 0;

        status.textContent = data.files.length
            ? "Select a dataset to analyze."
            : "Upload a dataset from the main dashboard.";

    } catch (error) {

        status.textContent = error.message;
    }
}


function renderReport(report) {

    const summary = report.profile.summary;

    const intelligence = report.intelligence;

    const ml = intelligence.ml_anomalies;

    setText("quality", report.quality.score);
    setText("rows", summary.rows);
    setText("missing", summary.missing_values);

    setText(
        "anomalies",
        ml.status === "ok"
            ? ml.anomaly_count
            : "Not evaluated"
    );

    setText(
        "sample-info",
        ml.status === "ok"
            ? `${ml.analyzed_rows} of ${ml.total_rows} rows analyzed`
            : ml.reason
    );

    renderTable(
        "schema",
        intelligence.schema.map(column => [
            column.name,
            column.dtype,
            column.semantic_type
        ])
    );

    renderTable(
        "outliers",
        intelligence.statistical_outliers.map(item => [
            item.column,
            item.iqr_count,
            item.zscore_count
        ])
    );

    renderTable(
        "correlations",
        report.correlations.pairs.map(pair => [
            pair.left,
            pair.right,
            pair.correlation,
            pair.observations
        ])
    );

    const previousTarget = target.value;

    target.replaceChildren(
        new Option("No target selected", "")
    );

    for (const column of intelligence.schema) {

        target.appendChild(
            new Option(
                column.name,
                column.position
            )
        );
    }

    target.value = previousTarget;

    const leakage = document.getElementById(
        "leakage"
    );

    leakage.replaceChildren();

    const messages =
        report.leakage.status === "target_required"
            ? ["Select a prediction target and analyze again."]
            : report.leakage.warnings.length
                ? report.leakage.warnings.map(
                    warning =>
                        `${warning.column}: ${warning.reason}`
                )
                : ["No warnings identified by these checks."];

    for (const message of messages) {

        const item = document.createElement("li");

        item.textContent = message;

        leakage.appendChild(item);
    }

    results.hidden = false;
}


async function analyze() {

    if (!dataset.value) {
        return;
    }

    button.disabled = true;
    dataset.disabled = true;
    target.disabled = true;

    status.textContent = "Analyzing dataset...";

    let url =
        `/api/files/${encodeURIComponent(dataset.value)}/intelligence`;

    if (target.value !== "") {

        url += "?target=" +
            encodeURIComponent(target.value);
    }

    try {

        const data = await api(url);

        renderReport(data.report);

        status.textContent = "Analysis complete.";

    } catch (error) {

        results.hidden = true;
        status.textContent = error.message;

    } finally {

        button.disabled = false;
        dataset.disabled = false;
        target.disabled = false;
    }
}


dataset.addEventListener("change", () => {

    target.replaceChildren(
        new Option("No target selected", "")
    );

    results.hidden = true;
    status.textContent = "Select Analyze dataset.";
});

button.addEventListener("click", analyze);

loadDatasets();