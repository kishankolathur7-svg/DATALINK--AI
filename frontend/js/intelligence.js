const dataset = document.getElementById("dataset");
const target = document.getElementById("target");
const button = document.getElementById("analyze");
const status = document.getElementById("status");
const results = document.getElementById("results");
const chartColumn = document.getElementById("distribution-column");
const chartBins = document.getElementById("distribution-bins");
let chartRequest = 0;
let scatterRequest = 0;
let driftRequest = 0;
let latestDistribution = null;
let scatterDownloadUrl = null;
let initialDataset = new URLSearchParams(window.location.search).get("dataset");
let featureColumns = [];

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
        document.getElementById("drift-current").replaceChildren(...data.files.map(file => new Option(file.name, file.id)));

        button.disabled = data.files.length === 0;

        const requested = initialDataset;
        initialDataset = null;
        if (requested && data.files.some(file => String(file.id) === requested)) {
            dataset.value = requested;
            await analyze();
            return;
        }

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

    const modelGroup = document.getElementById("model-group");
    const previousGroup = modelGroup.value;
    modelGroup.replaceChildren(new Option("No entity grouping", ""), ...intelligence.schema.map(column => new Option(column.name, column.position)));
    if ([...modelGroup.options].some(option => option.value === previousGroup)) modelGroup.value = previousGroup;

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

        const [data, exploration] = await Promise.all([
            api(url),
            api(`/api/files/${encodeURIComponent(dataset.value)}/explore`)
        ]);

        renderReport(data.report);
        document.getElementById("repair-link").href = `/repair.html?dataset=${encodeURIComponent(dataset.value)}`;
        chartColumn.replaceChildren(...exploration.analysis.columns.map(column =>
            new Option(column.name, column.position)
        ));
        document.getElementById("structure-column").replaceChildren(...exploration.analysis.columns.map(column => new Option(column.name, column.position)));
        document.getElementById("structure-destination").replaceChildren(...exploration.analysis.columns.map(column => new Option(`${column.position + 1}: ${column.name}`, column.position)));
        featureColumns = exploration.analysis.columns;
        document.getElementById("clean-token-column").replaceChildren(...exploration.analysis.columns
            .filter(column => column.kind === "categorical")
            .map(column => new Option(column.name, column.position)));
        updateFeatureColumns();
        for (const id of ["scatter-x", "scatter-y"]) {
            document.getElementById(id).replaceChildren(...exploration.analysis.columns
                .filter(column => column.kind === "numeric")
                .map(column => new Option(column.name, column.position)));
        }
        if (document.getElementById("scatter-y").options.length > 1) {
            document.getElementById("scatter-y").selectedIndex = 1;
        }
        const lineage = await api(`/api/files/${encodeURIComponent(dataset.value)}/lineage`);
        document.getElementById("feature-lineage").textContent = lineage.parent
            ? `Derived from dataset #${lineage.parent.id}: ${lineage.parent.operation.operation}${lineage.parent.operation.name ? ` → ${lineage.parent.operation.name}` : ""}.`
            : "Original uploaded dataset.";
        await loadVersions();
        await loadMonitor();
        await renderDistribution();
        document.getElementById("statistics-download").href =
            `/api/files/${encodeURIComponent(dataset.value)}/statistics.csv`;
        document.getElementById("report-download").href =
            `/api/files/${encodeURIComponent(dataset.value)}/report.html`;

        const format = value => typeof value === "number"
            ? Number(value.toPrecision(6)) : (value ?? "—");
        renderTable("exploration", exploration.analysis.columns.map(column => [
            column.name, column.dtype, column.missing, column.unique,
            format(column.mean), format(column.median), format(column.standard_deviation),
            column.minimum == null ? "—" : `${format(column.minimum)} to ${format(column.maximum)}`
        ]));
        const findings = document.getElementById("exploration-findings");
        findings.replaceChildren();
        for (const observation of exploration.analysis.findings || []) {
            const item = document.createElement("li");
            item.textContent = observation.message;
            findings.appendChild(item);
        }

        results.hidden = false;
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

    chartRequest++;
    document.getElementById("repair-link").href = `/repair.html?dataset=${encodeURIComponent(dataset.value)}`;
    latestDistribution = null;
    document.getElementById("distribution-export").disabled = true;
    document.getElementById("model-group").replaceChildren(new Option("No entity grouping", ""));
    scatterRequest++;
    driftRequest++;
    document.getElementById("scatter-chart").replaceChildren();
    document.getElementById("scatter-summary").replaceChildren();
    document.getElementById("scatter-status").textContent = "";
    if (scatterDownloadUrl) URL.revokeObjectURL(scatterDownloadUrl);
    scatterDownloadUrl = null;
    document.getElementById("scatter-download").hidden = true;
    document.getElementById("model-result").replaceChildren();
    document.getElementById("experiment-history").replaceChildren();
    document.getElementById("model-status").textContent = "";
    document.getElementById("drift-table").replaceChildren();
    document.getElementById("drift-status").textContent = "";
    document.getElementById("version-list").replaceChildren();
    document.getElementById("version-status").textContent = "";

    target.replaceChildren(
        new Option("No target selected", "")
    );

    results.hidden = true;
    status.textContent = "Select Analyze dataset.";
});

button.addEventListener("click", analyze);

async function renderDistribution() {
    if (!dataset.value || chartColumn.value === "") return;
    const requestId = ++chartRequest;
    const message = document.getElementById("distribution-status");
    const chart = document.getElementById("distribution-chart");
    latestDistribution = null;
    document.getElementById("distribution-export").disabled = true;
    renderBoxplot(null, "");
    message.textContent = "Loading distribution...";
    try {
        const data = await api(`/api/files/${encodeURIComponent(dataset.value)}/distribution?column=${encodeURIComponent(chartColumn.value)}&bins=${encodeURIComponent(chartBins.value)}`);
        if (requestId !== chartRequest) return;
        const distribution = data.distribution;
        const format = value => Number(value.toPrecision(5)).toString();
        const rows = distribution.kind === "numeric"
            ? distribution.bins.map((bin, index) => [
                `${format(bin.lower)} to ${format(bin.upper)}${index === distribution.bins.length - 1 ? " (inclusive)" : ""}`,
                bin.count
            ])
            : distribution.values.map(item => [item.label, item.count]);
        if (distribution.other_count) rows.push(["Other categories", distribution.other_count]);
        latestDistribution = {name: distribution.name, rows};
        document.getElementById("distribution-export").disabled = rows.length === 0;
        renderTable("distribution-table", rows);
        chart.replaceChildren();
        const maximum = Math.max(1, ...rows.map(row => row[1]));
        for (const [label, count] of rows) {
            const barRow = document.createElement("div");
            barRow.className = "distribution-row";
            const caption = document.createElement("span");
            caption.textContent = label;
            const track = document.createElement("div");
            track.className = "distribution-track";
            const bar = document.createElement("div");
            bar.className = "distribution-bar";
            bar.style.width = `${count / maximum * 100}%`;
            track.appendChild(bar);
            const value = document.createElement("span");
            value.textContent = count;
            barRow.append(caption, track, value);
            chart.appendChild(barRow);
        }
        chartBins.disabled = distribution.kind !== "numeric";
        renderBoxplot(distribution.box, distribution.name);
        message.textContent = `${distribution.missing} missing value(s).` +
            (distribution.excluded_nonfinite ? ` ${distribution.excluded_nonfinite} non-finite value(s) excluded.` : "");
    } catch (error) {
        if (requestId !== chartRequest) return;
        chart.replaceChildren();
        document.getElementById("distribution-table").replaceChildren();
        latestDistribution = null;
        document.getElementById("distribution-export").disabled = true;
        renderBoxplot(null, "");
        message.textContent = error.message;
    }
}

function renderBoxplot(box, name) {
    const panel = document.getElementById("boxplot-panel");
    const chart = document.getElementById("boxplot-chart");
    chart.replaceChildren();
    panel.hidden = !box;
    if (!box) return;
    const format = value => Number(value.toPrecision(6));
    renderTable("boxplot-summary", [["Lower whisker", format(box.lower_whisker)], ["First quartile", format(box.q1)],
        ["Median", format(box.median)], ["Third quartile", format(box.q3)], ["Upper whisker", format(box.upper_whisker)],
        ["Outliers", box.outlier_count], ["Finite observations", box.observations]]);
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("xmlns", ns);
    svg.setAttribute("viewBox", "0 0 640 160");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", `Box plot of ${name}, median ${format(box.median)}, ${box.outlier_count} outliers`);
    const rect = (x, y, width, height, fill) => {
        const element = document.createElementNS(ns, "rect");
        for (const [key, value] of Object.entries({x, y, width, height, fill})) element.setAttribute(key, value);
        svg.appendChild(element);
    };
    const range = box.upper_whisker / 2 - box.lower_whisker / 2;
    const scale = value => range ? 70 + 500 * ((value / 2 - box.lower_whisker / 2) / range) : 320;
    rect(0, 0, 640, 160, "#ffffff");
    const left = scale(box.lower_whisker), right = scale(box.upper_whisker);
    const q1 = scale(box.q1), q3 = scale(box.q3), median = scale(box.median);
    rect(left, 78, Math.max(0, right - left), 4, "#334155");
    rect(left - 2, 61, 4, 38, "#334155"); rect(right - 2, 61, 4, 38, "#334155");
    rect(q1, 55, Math.max(1, q3 - q1), 50, "#818cf8"); rect(median - 2, 55, 4, 50, "#1e1b4b");
    const label = document.createElementNS(ns, "text");
    label.setAttribute("x", "70"); label.setAttribute("y", "135");
    label.setAttribute("font-size", "13"); label.setAttribute("fill", "#172033");
    label.textContent = `${name}: ${format(box.lower_whisker)} to ${format(box.upper_whisker)}`;
    svg.appendChild(label);
    chart.appendChild(svg);
}

function downloadSvg(svg, filename) {
    const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)], {type: "image/svg+xml"}));
    const link = document.createElement("a");
    link.href = url; link.download = filename; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

document.getElementById("boxplot-export").addEventListener("click", () => {
    const svg = document.querySelector("#boxplot-chart svg");
    if (svg) downloadSvg(svg, "box-plot.svg");
});

document.getElementById("distribution-export").addEventListener("click", () => {
    if (!latestDistribution || !latestDistribution.rows.length) return;
    const ns = "http://www.w3.org/2000/svg";
    const {name, rows} = latestDistribution;
    const svg = document.createElementNS(ns, "svg");
    const height = 70 + rows.length * 34;
    svg.setAttribute("xmlns", ns); svg.setAttribute("viewBox", `0 0 900 ${height}`);
    svg.setAttribute("role", "img"); svg.setAttribute("aria-label", `Distribution of ${name}`);
    function node(tag, attributes, text) {
        const element = document.createElementNS(ns, tag);
        for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
        if (text !== undefined) element.textContent = text;
        svg.appendChild(element);
        return element;
    }
    node("rect", {x: 0, y: 0, width: 900, height, fill: "#ffffff"});
    node("text", {x: 20, y: 28, fill: "#172033", "font-size": 18}, `Distribution: ${name}`);
    const max = Math.max(1, ...rows.map(row => row[1]));
    rows.forEach(([label, count], index) => {
        const y = 55 + index * 34;
        const fullLabel = String(label);
        const text = node("text", {x: 20, y: y + 14, fill: "#172033", "font-size": 13},
            fullLabel.length > 42 ? fullLabel.slice(0, 39) + "…" : fullLabel);
        const title = document.createElementNS(ns, "title"); title.textContent = fullLabel; text.appendChild(title);
        node("rect", {x: 330, y, width: count / max * 480, height: 20, fill: "#5145cd"});
        node("text", {x: 820, y: y + 15, fill: "#172033", "font-size": 13}, String(count));
    });
    downloadSvg(svg, "distribution.svg");
});

chartColumn.addEventListener("change", renderDistribution);
chartBins.addEventListener("change", renderDistribution);

async function loadVersions() {
    const list = document.getElementById("version-list");
    const message = document.getElementById("version-status");
    list.replaceChildren();
    try {
        const data = await api(`/api/files/${encodeURIComponent(dataset.value)}/versions`);
        for (const version of data.versions) {
            const item = document.createElement("li");
            item.style.marginLeft = `${Math.min(version.depth, 8) * 1.25}rem`;
            const text = `${version.name} (#${version.id})${version.operation ? ` — ${version.operation.operation}` : " — original"}${version.archived ? " (archived)" : ""}`;
            if (version.archived || String(version.id) === dataset.value) {
                item.textContent = text + (String(version.id) === dataset.value ? " (current)" : "");
            } else {
                const open = document.createElement("button");
                open.type = "button";
                open.textContent = text;
                open.addEventListener("click", async () => {
                    dataset.value = String(version.id);
                    dataset.dispatchEvent(new Event("change"));
                    await analyze();
                });
                item.appendChild(open);
            }
            list.appendChild(item);
        }
        message.textContent = data.truncated ? "Showing the first 1,000 versions." : "";
    } catch (error) { message.textContent = error.message; }
}

document.getElementById("scatter-show").addEventListener("click", async () => {
    const x = document.getElementById("scatter-x").value;
    const y = document.getElementById("scatter-y").value;
    const message = document.getElementById("scatter-status");
    const chart = document.getElementById("scatter-chart");
    const download = document.getElementById("scatter-download");
    const requestId = ++scatterRequest;
    if (scatterDownloadUrl) URL.revokeObjectURL(scatterDownloadUrl);
    scatterDownloadUrl = null;
    download.hidden = true;
    chart.replaceChildren();
    document.getElementById("scatter-summary").replaceChildren();
    if (x === "" || y === "") { message.textContent = "Select numeric columns."; return; }
    message.textContent = "Preparing scatter plot...";
    try {
        const data = await api(`/api/files/${encodeURIComponent(dataset.value)}/scatter?x=${encodeURIComponent(x)}&y=${encodeURIComponent(y)}`);
        if (requestId !== scatterRequest) return;
        const result = data.scatter;
        message.textContent = `Showing ${result.displayed_pairs} of ${result.total_pairs} finite pairs.`;
        if (!result.points.length) return;
        const xs = result.points.map(point => point[0]), ys = result.points.map(point => point[1]);
        const xMin = Math.min(...xs), xMax = Math.max(...xs), yMin = Math.min(...ys), yMax = Math.max(...ys);
        const fmt = value => Number(value.toPrecision(5));
        renderTable("scatter-summary", [[result.x_name, fmt(xMin), fmt(xMax)], [result.y_name, fmt(yMin), fmt(yMax)]]);
        const ns = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(ns, "svg");
        svg.setAttribute("xmlns", ns);
        svg.setAttribute("viewBox", "0 0 640 400");
        svg.setAttribute("role", "img");
        svg.setAttribute("aria-label", `${result.y_name} against ${result.x_name}, ${result.displayed_pairs} displayed points`);
        const background = document.createElementNS(ns, "rect");
        for (const [name, value] of Object.entries({x: 0, y: 0, width: 640, height: 400, fill: "#ffffff"})) background.setAttribute(name, value);
        svg.appendChild(background);
        const scale = (value, min, max, start, length) => {
            const range = max / 2 - min / 2;
            return range ? start + ((value / 2 - min / 2) / range) * length : start + length / 2;
        };
        for (const [xValue, yValue] of result.points) {
            const point = document.createElementNS(ns, "circle");
            point.setAttribute("cx", scale(xValue, xMin, xMax, 70, 530));
            point.setAttribute("cy", 350 - scale(yValue, yMin, yMax, 0, 300));
            point.setAttribute("r", "3");
            point.setAttribute("fill", "#4338ca");
            point.setAttribute("fill-opacity", "0.6");
            svg.appendChild(point);
        }
        function label(text, xPos, yPos) {
            const element = document.createElementNS(ns, "text");
            element.setAttribute("x", xPos); element.setAttribute("y", yPos);
            element.setAttribute("font-size", "13"); element.setAttribute("fill", "#172033");
            element.textContent = text;
            svg.appendChild(element);
        }
        label(`${result.x_name}: ${fmt(xMin)} to ${fmt(xMax)}`, 70, 385);
        label(`${result.y_name}: ${fmt(yMin)} to ${fmt(yMax)}`, 70, 24);
        chart.appendChild(svg);
        scatterDownloadUrl = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)], {type: "image/svg+xml"}));
        download.href = scatterDownloadUrl;
        download.hidden = false;
    } catch (error) { if (requestId === scatterRequest) message.textContent = error.message; }
});

async function loadExperiments() {
    const list = document.getElementById("experiment-history");
    list.replaceChildren();
    try {
        const data = await api(`/api/files/${encodeURIComponent(dataset.value)}/experiments`);
        if (!data.experiments.length) list.textContent = "No experiments yet.";
        for (const experiment of data.experiments) {
            const item = document.createElement("li");
            const show = document.createElement("button");
            show.type = "button";
            show.textContent = `${experiment.created_at} UTC — ${experiment.result.target}: ${experiment.result.selected_model}`;
            show.addEventListener("click", () => showExperiment(experiment.result));
            const download = document.createElement("a");
            download.href = `/api/files/${encodeURIComponent(dataset.value)}/experiments/${experiment.id}/report.html`;
            download.download = "experiment-report.html";
            download.textContent = " Download report";
            item.append(show, download);
            if (experiment.model_available) {
                const trainingId = dataset.value;
                const label = document.createElement("label");
                label.textContent = " Prediction dataset ";
                const select = document.createElement("select");
                select.setAttribute("aria-label", `Prediction dataset for experiment ${experiment.id}`);
                for (const option of dataset.options) select.add(new Option(option.textContent, option.value));
                const predict = document.createElement("button");
                predict.type = "button";
                predict.textContent = "Download predictions";
                predict.addEventListener("click", async () => {
                    const message = document.getElementById("model-status");
                    predict.disabled = true;
                    message.textContent = "Generating predictions...";
                    try {
                        const response = await fetch(`/api/files/${encodeURIComponent(trainingId)}/experiments/${experiment.id}/predict?dataset=${encodeURIComponent(select.value)}`);
                        if (!response.ok) {
                            const body = await response.json();
                            throw new Error(body.message || "Prediction failed");
                        }
                        const url = URL.createObjectURL(await response.blob());
                        const link = document.createElement("a");
                        link.href = url; link.download = "predictions.csv"; link.click();
                        setTimeout(() => URL.revokeObjectURL(url), 1000);
                        message.textContent = "Predictions downloaded. Row numbers correspond to the input dataset.";
                    } catch (error) { message.textContent = error.message; }
                    finally { predict.disabled = false; }
                });
                const rowLabel = document.createElement("label");
                rowLabel.textContent = " Row number (starting at 1) ";
                const rowNumber = document.createElement("input");
                rowNumber.type = "number"; rowNumber.min = "1"; rowNumber.step = "1"; rowNumber.value = "1";
                rowLabel.appendChild(rowNumber);
                const explain = document.createElement("button");
                explain.type = "button"; explain.textContent = "Explain row";
                const explanation = document.createElement("div");
                explain.addEventListener("click", async () => {
                    explanation.replaceChildren();
                    explain.disabled = true;
                    try {
                        const data = await api(`/api/files/${encodeURIComponent(trainingId)}/experiments/${experiment.id}/explain?dataset=${encodeURIComponent(select.value)}&row=${encodeURIComponent(rowNumber.value)}`);
                        const heading = document.createElement("p");
                        const output = data.explanation.output;
                        heading.textContent = output.kind === "class_probability"
                            ? `Row ${data.explanation.row_number}: predicted ${output.class_label}, model probability ${output.value.toFixed(4)}.`
                            : `Row ${data.explanation.row_number}: prediction ${Number(output.value.toPrecision(6))}.`;
                        const note = document.createElement("p");
                        note.textContent = "Each difference compares this prediction with one feature replaced by its training median or most common category. Differences are not causal or additive, and model probabilities may not be calibrated.";
                        const values = document.createElement("ul");
                        for (const effect of data.explanation.effects) {
                            const entry = document.createElement("li");
                            entry.textContent = `${effect.column}: ${Number(effect.difference.toPrecision(5))}`;
                            values.appendChild(entry);
                        }
                        explanation.append(heading, note, values);
                    } catch (error) { explanation.textContent = error.message; }
                    finally { explain.disabled = false; }
                });
                label.appendChild(select);
                item.append(label, predict, rowLabel, explain, explanation);
            }
            list.appendChild(item);
        }
    } catch (error) { list.textContent = error.message; }
}

function showExperiment(result) {
    const container = document.getElementById("model-result");
    container.replaceChildren();
    const summary = document.createElement("p");
    summary.textContent = `${result.selected_model}; ${result.rows_used} rows${result.sampled ? " (sampled)" : ""}; train ${result.split.train}, validation ${result.split.validation}, test ${result.split.test}.`;
    container.appendChild(summary);
    if (result.split_method === "grouped_feature_vectors") {
        const grouping = document.createElement("p");
        grouping.textContent = `${result.duplicate_feature_rows} repeated feature rows were grouped to keep identical input vectors in the same split. Grouped splits may have unequal class proportions.`;
        container.appendChild(grouping);
    } else if (result.split_method === "chronological") {
        const ordering = document.createElement("p");
        ordering.textContent = "Rows were split in their existing order. Verify that the file is sorted oldest to newest and contains no future information in the features.";
        container.appendChild(ordering);
    } else if (result.split_method === "grouped_entity") {
        const grouping = document.createElement("p");
        grouping.textContent = `Records were grouped by ${result.group_column}, which was excluded from model inputs. Identical feature values for different entities may still appear in different splits.`;
        container.appendChild(grouping);
    }
    const provenance = document.createElement("p");
    provenance.textContent = `Dataset SHA-256: ${result.dataset_sha256}. ${result.model_saved ? "Model saved for prediction." : "This earlier experiment has no saved model."}`;
    container.appendChild(provenance);
    const metrics = document.createElement("p");
    metrics.textContent = "Held-out test metrics: " + Object.entries(result.test_metrics).map(([key, value]) => `${key}: ${Number(value.toPrecision(5))}`).join(", ");
    container.appendChild(metrics);
    if (result.evaluation && result.task === "classification") {
        const label = document.createElement("h3");
        label.textContent = "Confusion matrix (actual rows, predicted columns)";
        container.appendChild(label);
        const table = document.createElement("table");
        const header = document.createElement("tr");
        for (const text of ["Actual / predicted", ...result.evaluation.labels]) {
            const cell = document.createElement("th");
            cell.textContent = text;
            cell.scope = "col";
            header.appendChild(cell);
        }
        const head = document.createElement("thead");
        head.appendChild(header);
        table.appendChild(head);
        const body = document.createElement("tbody");
        result.evaluation.confusion_matrix.forEach((counts, index) => {
            const row = document.createElement("tr");
            const name = document.createElement("th");
            name.scope = "row";
            name.textContent = result.evaluation.labels[index];
            row.appendChild(name);
            counts.forEach(count => { const cell = document.createElement("td"); cell.textContent = count; row.appendChild(cell); });
            body.appendChild(row);
        });
        table.appendChild(body);
        const wrapper = document.createElement("div");
        wrapper.className = "table-wrapper";
        wrapper.appendChild(table);
        container.appendChild(wrapper);
        const classMetrics = document.createElement("ul");
        for (const item of result.evaluation.classes) {
            const line = document.createElement("li");
            line.textContent = `${item.label}: precision ${item.precision.toFixed(3)}, recall ${item.recall.toFixed(3)}, F1 ${item.f1.toFixed(3)}, support ${item.support}`;
            classMetrics.appendChild(line);
        }
        container.appendChild(classMetrics);
        if (result.evaluation.roc) {
            const roc = result.evaluation.roc;
            const rocHeading = document.createElement("h3");
            rocHeading.textContent = `Held-out ROC curve — positive class: ${roc.positive_class}`;
            container.appendChild(rocHeading);
            const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
            svg.setAttribute("viewBox", "0 0 420 400");
            svg.setAttribute("role", "img");
            svg.setAttribute("aria-label", `ROC curve for ${roc.positive_class}. Area under curve ${result.test_metrics.roc_auc.toFixed(3)}.`);
            const background = document.createElementNS("http://www.w3.org/2000/svg", "rect");
            background.setAttribute("width", "420"); background.setAttribute("height", "400"); background.setAttribute("fill", "white");
            svg.appendChild(background);
            const diagonal = document.createElementNS("http://www.w3.org/2000/svg", "line");
            for (const [key, value] of Object.entries({x1: 60, y1: 340, x2: 360, y2: 40, stroke: "#64748b", "stroke-dasharray": "5 5"})) diagonal.setAttribute(key, value);
            svg.appendChild(diagonal);
            const curve = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
            curve.setAttribute("points", roc.points.map(([x, y]) => `${60 + 300 * x},${340 - 300 * y}`).join(" "));
            curve.setAttribute("fill", "none"); curve.setAttribute("stroke", "#4338ca"); curve.setAttribute("stroke-width", "3");
            svg.appendChild(curve);
            for (const [text, x, y] of [["False positive rate (0 to 1)", 90, 380], ["True positive rate (0 to 1)", 60, 20]]) {
                const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
                label.setAttribute("x", x); label.setAttribute("y", y); label.setAttribute("fill", "#172033"); label.setAttribute("font-size", "13");
                label.textContent = text; svg.appendChild(label);
            }
            const wrapper = document.createElement("div"); wrapper.className = "scatter-wrapper";
            wrapper.appendChild(svg); container.appendChild(wrapper);
            const caption = document.createElement("p");
            caption.textContent = "ROC AUC measures ranking on the held-out test split; it does not establish probability calibration.";
            container.appendChild(caption);
        }
    } else if (result.evaluation && result.task === "regression") {
        const residuals = document.createElement("p");
        residuals.textContent = "Held-out residuals: " + Object.entries(result.evaluation).map(([key, value]) => `${key}: ${Number(value.toPrecision(5))}`).join(", ");
        container.appendChild(residuals);
    }
    const validation = document.createElement("p");
    validation.textContent = `Validation ${result.selection_metric}: ` + result.leaderboard.map(item => `${item.model} ${Number(item.validation_score.toPrecision(5))}`).join(", ");
    container.appendChild(validation);
    const heading = document.createElement("h3");
    heading.textContent = `Permutation importance on the held-out test set (${result.importance_metric || (result.task === "classification" ? "accuracy" : "negative_mae")})`;
    container.appendChild(heading);
    const explanation = document.createElement("p");
    explanation.textContent = "Higher values indicate a larger reduction in the scoring metric when the feature is shuffled. Importance is not a causal effect.";
    container.appendChild(explanation);
    const list = document.createElement("ul");
    for (const feature of result.feature_importance) {
        const item = document.createElement("li");
        item.textContent = `${feature.column}: ${Number(feature.importance.toPrecision(5))}`;
        list.appendChild(item);
    }
    container.appendChild(list);
    if (result.excluded_columns.length) {
        const excluded = document.createElement("p");
        excluded.textContent = `Empty or high-cardinality columns excluded: ${result.excluded_columns.join(", ")}`;
        container.appendChild(excluded);
    }
}

document.getElementById("load-experiments").addEventListener("click", loadExperiments);
document.getElementById("model-split").addEventListener("change", event => {
    const group = document.getElementById("model-group");
    group.disabled = event.target.value === "chronological";
    if (group.disabled) group.value = "";
});
async function loadMonitor() {
    const message = document.getElementById("monitor-status");
    const events = document.getElementById("monitor-events");
    try {
        const data = await api("/api/files/drift-monitor");
        const config = data.monitor;
        message.textContent = config && config.enabled
            ? `Monitoring uploads against dataset #${config.baseline_file_id} with threshold ${config.threshold}.`
            : "Automatic monitoring is disabled.";
        if (config) document.getElementById("monitor-threshold").value = config.threshold;
        events.replaceChildren();
        for (const event of data.events) {
            const item = document.createElement("li");
            const summary = event.summary;
            const changes = (summary.flagged_columns || []).map(column => `${column.column}: ${column.distance.toFixed(3)}`).join(", ");
            const schema = [...(summary.reference_only || []).map(name => `missing ${name}`),
                ...(summary.current_only || []).map(name => `added ${name}`),
                ...(summary.type_mismatch || []).map(name => `type change ${name}`),
                ...(summary.insufficient_columns || []).map(name => `insufficient observations ${name}`)].join(", ");
            item.textContent = `${event.created_at} UTC — ${event.current_name} vs ${event.baseline_name}: ${event.status}. ` +
                (summary.message || [changes, schema].filter(Boolean).join("; ") || `${summary.compared_columns} column(s) compared.`);
            events.appendChild(item);
        }
    } catch (error) { message.textContent = error.message; }
}

async function updateMonitor(enabled) {
    const message = document.getElementById("monitor-status");
    const thresholdText = document.getElementById("monitor-threshold").value.trim();
    const threshold = Number(thresholdText);
    if (enabled && (thresholdText === "" || !Number.isFinite(threshold) || threshold < 0 || threshold > 1)) {
        message.textContent = "Enter a threshold between 0 and 1."; return;
    }
    try {
        const response = await fetch("/api/files/drift-monitor", {method: "PUT", headers: {"Content-Type": "application/json"},
            body: JSON.stringify(enabled ? {enabled: true, baseline_id: Number(dataset.value), threshold} : {enabled: false})});
        const data = await response.json();
        if (!response.ok) throw new Error(data.message || "Could not update monitoring");
        await loadMonitor();
    } catch (error) { message.textContent = error.message; }
}
document.getElementById("monitor-enable").addEventListener("click", () => updateMonitor(true));
document.getElementById("monitor-disable").addEventListener("click", () => updateMonitor(false));
document.getElementById("monitor-refresh").addEventListener("click", loadMonitor);
document.getElementById("drift-current").addEventListener("change", () => {
    driftRequest++;
    document.getElementById("drift-table").replaceChildren();
    document.getElementById("drift-status").textContent = "Select Compare to update the results.";
});
document.getElementById("structure-operation").addEventListener("change", event => {
    document.getElementById("structure-name").disabled = event.target.value !== "rename";
    document.getElementById("structure-destination").disabled = event.target.value !== "reorder";
});
document.getElementById("structure-create").addEventListener("click", async () => {
    const create = document.getElementById("structure-create");
    const message = document.getElementById("structure-status");
    const position = document.getElementById("structure-column").value;
    if (position === "") { message.textContent = "Choose a column."; return; }
    create.disabled = true; dataset.disabled = true; button.disabled = true;
    message.textContent = "Creating structured dataset...";
    try {
        const response = await fetch(`/api/files/${encodeURIComponent(dataset.value)}/structure`, {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({operation: document.getElementById("structure-operation").value,
                position: Number(position), name: document.getElementById("structure-operation").value === "reorder"
                    ? Number(document.getElementById("structure-destination").value)
                    : document.getElementById("structure-name").value})
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.message || "Could not structure dataset");
        await loadDatasets();
        dataset.value = String(data.file.id);
        dataset.dispatchEvent(new Event("change"));
        message.textContent = `Created ${data.file.name}.` +
            (data.transformation.newly_missing == null ? "" : ` ${data.transformation.newly_missing} value(s) became missing.`);
        await analyze();
    } catch (error) { message.textContent = error.message; }
    finally { create.disabled = false; dataset.disabled = false; button.disabled = false; }
});
document.getElementById("model-task").addEventListener("change", event => {
    const choices = event.target.value === "classification"
        ? [["Accuracy", "accuracy"], ["Weighted F1", "f1_weighted"]]
        : [["Negative mean absolute error", "negative_mae"], ["Negative root mean squared error", "negative_rmse"]];
    document.getElementById("model-metric").replaceChildren(...choices.map(([label, value]) => new Option(label, value)));
});
document.getElementById("clean-operation").addEventListener("change", event => {
    document.getElementById("clean-token-controls").hidden = event.target.value !== "replace_missing_token";
});
document.getElementById("clean-version").addEventListener("click", async () => {
    const message = document.getElementById("clean-version-status");
    const create = document.getElementById("clean-version");
    const operation = document.getElementById("clean-operation").value;
    const token = document.getElementById("clean-token-value").value;
    const tokenColumn = document.getElementById("clean-token-column").value;
    if (operation === "replace_missing_token" && (!token || tokenColumn === "")) {
        message.textContent = "Choose a text column and enter the exact text."; return;
    }
    create.disabled = true;
    dataset.disabled = true;
    button.disabled = true;
    message.textContent = "Creating cleaned dataset...";
    try {
        const response = await fetch(`/api/files/${encodeURIComponent(dataset.value)}/clean-version`, {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({operation, ...(operation === "replace_missing_token"
                ? {position: Number(tokenColumn), token} : {})})
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.message || "Cleaning failed");
        await loadDatasets();
        dataset.value = String(data.file.id);
        dataset.dispatchEvent(new Event("change"));
        target.replaceChildren(new Option("No target selected", ""));
        message.textContent = `Created ${data.file.name}. ${JSON.stringify(data.transformation.summary)}`;
        await analyze();
    } catch (error) { message.textContent = error.message; }
    finally { create.disabled = false; dataset.disabled = false; button.disabled = false; }
});
document.getElementById("compare-drift").addEventListener("click", async () => {
    const message = document.getElementById("drift-status");
    const reference = dataset.value;
    const current = document.getElementById("drift-current").value;
    const requestId = ++driftRequest;
    if (!current) { message.textContent = "Choose a comparison dataset."; return; }
    try {
        message.textContent = "Comparing distributions...";
        const data = await api(`/api/files/${encodeURIComponent(reference)}/drift?current=${encodeURIComponent(current)}`);
        if (requestId !== driftRequest || reference !== dataset.value) return;
        const report = data.comparison;
        renderTable("drift-table", report.columns.map(column => [column.column, column.kind,
            column.ks_statistic == null && column.total_variation == null ? "—" : Number((column.ks_statistic ?? column.total_variation).toPrecision(4)),
            `${(column.reference_missing_rate * 100).toFixed(1)}%`, `${(column.current_missing_rate * 100).toFixed(1)}%`]));
        const schemaChanges = [...report.reference_only.map(name => `missing: ${name}`), ...report.current_only.map(name => `added: ${name}`)];
        message.textContent = `Compared ${report.reference_sampled_rows} of ${report.reference_rows} reference rows and ${report.current_sampled_rows} of ${report.current_rows} comparison rows.` +
            (schemaChanges.length ? ` Schema differences: ${schemaChanges.join(", ")}.` : "");
    } catch (error) { if (requestId === driftRequest) message.textContent = error.message; }
});
function updateFeatureColumns() {
    const operation = document.getElementById("feature-operation").value;
    const dateOperation = ["year", "month", "day", "weekday"].includes(operation);
    const first = document.getElementById("feature-first");
    const second = document.getElementById("feature-second");
    first.replaceChildren(...featureColumns.filter(column => dateOperation ? column.kind !== "numeric" : column.kind === "numeric")
        .map(column => new Option(column.name, column.position)));
    second.replaceChildren(...featureColumns.filter(column => column.kind === "numeric")
        .map(column => new Option(column.name, column.position)));
    second.disabled = operation === "log1p" || dateOperation;
}
document.getElementById("feature-operation").addEventListener("change", updateFeatureColumns);
document.getElementById("create-feature").addEventListener("click", async () => {
    const message = document.getElementById("feature-status");
    const create = document.getElementById("create-feature");
    const first = document.getElementById("feature-first").value;
    const second = document.getElementById("feature-second").value;
    if (first === "") { message.textContent = "A compatible column is required."; return; }
    create.disabled = true;
    dataset.disabled = true;
    button.disabled = true;
    message.textContent = "Creating derived dataset...";
    try {
        const response = await fetch(`/api/files/${encodeURIComponent(dataset.value)}/features`, {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({operation: document.getElementById("feature-operation").value,
                first: Number(first), second: second === "" ? null : Number(second),
                name: document.getElementById("feature-name").value})
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.message || "Could not create feature");
        await loadDatasets();
        dataset.value = String(data.file.id);
        dataset.dispatchEvent(new Event("change"));
        target.replaceChildren(new Option("No target selected", ""));
        message.textContent = `Created ${data.file.name}; ${data.transformation.missing} missing values in the new feature.`;
        await analyze();
    } catch (error) { message.textContent = error.message; }
    finally { create.disabled = false; dataset.disabled = false; button.disabled = false; }
});
document.getElementById("run-model").addEventListener("click", async () => {
    const message = document.getElementById("model-status");
    if (target.value === "") { message.textContent = "Select a prediction target first."; return; }
    const run = document.getElementById("run-model");
    run.disabled = true;
    dataset.disabled = true;
    button.disabled = true;
    message.textContent = "Training models; this may take a while...";
    try {
        const response = await fetch(`/api/files/${encodeURIComponent(dataset.value)}/experiments`, {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({target: Number(target.value), task: document.getElementById("model-task").value,
                selection_metric: document.getElementById("model-metric").value,
                split_strategy: document.getElementById("model-split").value,
                group_position: document.getElementById("model-group").value === "" ? null : Number(document.getElementById("model-group").value)})
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.message || "Experiment failed");
        showExperiment(data.result);
        message.textContent = "Experiment complete.";
        await loadExperiments();
    } catch (error) { message.textContent = error.message; }
    finally { run.disabled = false; dataset.disabled = false; button.disabled = false; }
});

loadDatasets();
