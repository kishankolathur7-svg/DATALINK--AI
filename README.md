# DATALINK AI

DATALINK AI is a Flask application for uploading CSV and Excel datasets, inspecting data quality and descriptive statistics, and using available cleaning and repair tools. Development is ongoing; see [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) for unfinished features and verification.

## Local setup

Use Python 3.11 or newer and create a virtual environment from the project root. In PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `SECRET_KEY` in `.env` to a unique random value of at least 32 characters. Generate one with `python -c "import secrets; print(secrets.token_hex(32))"`. Keep the key private. Set `APP_ORIGIN` to the exact browser origin you use. The example enables development cookies for local HTTP; production should use HTTPS and a secure deployment configuration.

Start the server with `python backend/app.py` and open `http://127.0.0.1:5000`. Register an account, sign in, and upload a CSV, XLSX, or XLS file. Uploaded files, cleaned outputs, and the SQLite database are local to this installation. Back them up before changing or migrating the installation.

## Tests

From the `backend` directory, run:

```powershell
..\.venv\Scripts\python.exe -m pytest tests -p no:cacheprovider
..\.venv\Scripts\python.exe -m pytest tests/tests_diagnostics.py -p no:cacheprovider
```

Some tests need a writable temporary directory. Local AI model inference has additional hardware and model requirements and is not established by the automated tests.

## Model experiments

On Dataset Intelligence, analyze an uploaded dataset, select a prediction target and choose classification or regression. Experiments compare a baseline and several linear and random-forest configurations using a fixed train/validation/test split; preprocessing is fitted on training data. Choose the validation metric; error metrics are negated so higher scores indicate lower error. The selected model is refitted on training and validation data, then scored on the held-out test set. Results, the input file's SHA-256 and a trained model are stored locally. Experiment history can generate a CSV of predictions for another owned dataset with matching feature names. Runs use at most 5,000 sampled rows and 50 input columns; predictions accept up to 50,000 rows. Empty and high-cardinality categorical features are excluded. Review input columns and leakage warnings yourself. The displayed permutation importance is descriptive, not causal, and repeated use of test results to make modeling decisions can overfit the test set.

When exact input feature vectors repeat, they are grouped into the same split to reduce duplicate leakage. Grouped splits can have different class proportions and require enough distinct feature vectors for every class. This does not detect near-duplicates, related entities, time dependence or leakage through identifiers; choose a suitable evaluation strategy before relying on results.

To evaluate across distinct people, accounts or other entities, select an entity/group column. Records with the same group stay in one split, and the group column is excluded from model inputs. Group identifiers must be present for all usable rows. This option cannot be combined with row-order splitting, and identical feature values belonging to different groups can still cross splits.

For ordered time series, select the existing-row-order split after sorting the input from oldest to newest. The first 60% of usable rows train, the next 20% validate, and the final 20% test; the app does not verify timestamps. Datasets over 5,000 rows are reproducibly sampled before this split, while preserving the sampled rows' original order. This option does not group duplicate inputs, and each classification split must contain every class. Features must not contain information from the future.

Model artifacts live in `models/trained` by default; `MODEL_FOLDER` can override this location. They use Python's joblib serialization and should be protected together with the database and training data. The application loads only its own recorded artifacts after checking their SHA-256; do not replace model files or the database with untrusted content. Model compatibility across Python and scikit-learn versions is not guaranteed. Existing experiments created before model persistence cannot generate predictions.

For newly trained models, experiment history can explain an individual row by replacing one feature at a time with its training median or most common category and measuring how the model output changes. The differences are sensitive to the chosen reference, are not additive or causal, and classification probabilities may not be calibrated. Older saved models lack the reference values and must be retrained for this view.

Training is limited to one experiment at a time among workers using the same SQLite database. A lease expires after two hours to recover from a crashed worker; a run exceeding that time could overlap a later run. This is not a cross-host queue for deployments that use separate databases, and additional resource controls may be needed for those deployments.

The intelligence page also creates derived CSV datasets using basic numeric operations or UTC year, month, day and weekday extraction from date text. The original remains unchanged, and the new dataset retains a link to its parent and transformation. Division by zero, invalid logarithms and unparseable dates become missing values. Weekdays run from Monday (0) to Sunday (6). Derived values can introduce target leakage; choose inputs with care before modeling.

Cleaning on the intelligence page can remove duplicate rows or empty columns, fill missing values, remove incomplete rows, trim text whitespace, or clip numeric values outside 1.5 IQR fences. Each operation creates a separate CSV and records its parent and summary. The original file stays unchanged. Mean and median filling apply to numeric columns; mode filling applies to columns with an available mode. Outliers can be valid observations, so inspect them before clipping.

Intelligent Repair offers median, KNN and iterative imputation, with protected-column selection, benchmarking and a preview. After reviewing and approving the preview, download the result or save it as a new dataset version. The preview expires after 15 minutes and cannot be applied if the original file changes. Imputed values are estimates and should be reviewed before use.

The dataset versions panel shows the original and derived descendants, including archived versions. Restore an archived dataset from the dashboard before opening it. Dataset activity and lineage start when these features were added; older operations cannot be reconstructed automatically.

The structuring panel can rename or remove a column, or convert it to numeric values in a new dataset. Numeric conversion turns values that cannot be parsed into missing values and reports the count. Derived files are CSV and may not preserve Excel formatting or original data types exactly.

## Drift monitoring

In Dataset Intelligence, choose a reference dataset and enable monitoring with a distance threshold between 0 and 1. Future uploads are compared synchronously to that baseline using up to 10,000 rows per dataset. Numeric columns use the Kolmogorov–Smirnov statistic; categorical columns use total variation distance. Distances above the threshold and schema changes are flagged. Columns need at least 10 non-missing observations in each dataset; incomplete comparisons are marked inconclusive. Results are available in the application; there are no external notifications or scheduled checks. If the baseline is archived or unavailable, a check is recorded as skipped. Monitoring only applies to future uploads, not derived versions, and does not establish model degradation or causation.

## Local AI

The dashboard can use a locally installed OpenVINO GenAI Qwen model to suggest data-quality checks from aggregate metadata. Install the compatible `openvino-genai` package and provide a compatible model directory through `LOCAL_MODEL_PATH` in `.env`; set `LOCAL_AI_DEVICE` to `CPU` or `GPU`. If no override is given, the app looks for its configured AI Playground model location and uses the GPU. The first request can take time to load the model. If inference is unavailable, the app labels its statistical fallback. Model suggestions require human review, and model output is not a substitute for measured analysis.
