# SignalDesk

**An explainable server incident classifier for a college SDP mini project.** Load a server reading, classify its current condition, and follow the comparisons the model made. The project includes the original dataset, trained decision tree, searchable observations, source code and a two-page submission report.

## Run on Windows

1. Install Python 3.11 or newer if you do not have it. On the GitHub repository page, select **Code → Download ZIP**.
2. Right-click the downloaded ZIP, select **Extract All**, and open the folder containing **START.bat** and **app.py**.
3. Double-click **START.bat**. The dashboard opens in your browser. Keep the terminal open during the demo.

The dashboard runs offline using the Python standard library. On first launch, SignalDesk automatically expands and verifies the bundled database in the `artifacts` folder. Leave the compressed files in `data` and `artifacts` as they are. Allow 50 MB of free space after extraction. No training or package installation is needed to run the dashboard.

**VS Code** users can open the same folder and run `.\START.bat` in the PowerShell terminal. If the included VS Code task is available, **Ctrl + Shift + B** also starts the app. On macOS and Linux, run `python3 app.py`.

If the browser does not open automatically, follow the local address printed in the terminal. Press **Ctrl + C** there to stop the server.

## Two-minute college demo

| Step | Show in the app | What to explain |
| --- | --- | --- |
| 1 | **Fleet overview** → choose a date | The chart shows the fraction of hourly readings labeled as incidents. Several readings can belong to one incident episode. |
| 2 | **Incident lab** → **Load a test example** → **Disk overload** | This loads test record `OBS-0144065`. The model predicts disk overload. Read the decision path from top to bottom and point out where disk latency matters. |
| 3 | Change **Disk latency** to **4**, then **Classify reading** | The prediction changes to normal. Compare the two decision paths. **Reset reading** restores the original measured values. |
| 4 | Load the **Memory leak** example | Record `OBS-0144035` is labeled memory leak. The tree predicts normal. This shows how a real error appears in the app. |
| 5 | **Model results** → select the high-CPU row and normal column in the confusion matrix | The model missed 350 high-CPU readings by calling them normal. Macro F1 gives this class the same weight as the far more common normal class. |

**Observation explorer** also lets you open any cleaned record. Filter by date, server, recorded condition or model split, then choose **Inspect**.

## Dataset and method

The supplied archive contains `aiops_enterprise_dataset.csv` and `aiops_data_dictionary.md`. It describes synthetic telemetry generated with seed 42 for 100 servers, sampled every five minutes. The original CSV has 200,000 rows and 50 columns. Removing 2,000 exact duplicates and 300 invalid timestamps leaves 197,700 timestamped readings from 1 September through 7 September 2026, 20:55 UTC.

The target is `incident_type`. The model uses ten current numeric inputs covering CPU, memory, disk, network, database and application telemetry. See `engine.py` for the ten field names, units and input ranges. All four target columns, identifiers and time are excluded from the feature set. Invalid numbers and placeholders become missing values. The cleaning bounds for network latency (800 ms) and response time (2,500 ms) come from this synthetic dataset's dictionary. The explorer retains missing readings as blanks, shown as a dash in tables. Classification substitutes the training median for each blank field.

| Final split | UTC period | Readings |
| --- | --- | ---: |
| Training | 1 Sep 00:00 to 5 Sep 23:25 | 143,182 |
| Time gap | 5 Sep 23:30 to 23:55 | 598 |
| Test | 6 Sep 00:00 to 7 Sep 20:55 | 53,920 |

The training code compares decision tree depths 5, 7, 9 and 11. It fits candidates on readings before 4 Sep 23:30 UTC, computes candidate medians only on that fit period, and selects by macro F1 on 5 Sep 00:00–23:25 UTC. It refits depth 11 on the full training split with fresh training medians. The tree uses a minimum of 25 training examples per leaf and random seed 42. The final two calendar dates are reserved for evaluation. The dataset examples in the lab are the first complete test observations of each recorded class in chronological order.

| Held-out metric | Decision tree | Always predict normal |
| --- | ---: | ---: |
| Accuracy | 98.28% | 86.75% |
| Macro F1 | 94.20% | 10.32% |

The tree classified 52,992 of 53,920 held-out observations correctly. The dashboard includes per-class precision, recall and F1, plus the full confusion matrix. These results describe current-incident classification on later readings of the same simulated servers. Testing on other fleets and real telemetry is necessary to assess transfer.

## Project files

| Path | Purpose |
| --- | --- |
| `START.bat` and `.vscode/tasks.json` | Windows launcher and the default VS Code run task |
| `app.py` | Local HTTP endpoints and read-only SQLite queries |
| `engine.py` | Feature validation, median substitution, tree traversal and decision paths |
| `web/` | Browser dashboard built with HTML, CSS and JavaScript |
| `artifacts/signaldesk.sqlite3.gz` | Compressed database with observations, trained tree, medians, evaluation and charts. The app creates `artifacts/signaldesk.sqlite3` at first use. |
| `data/aiops_dataset.zip` | Original dataset and its dictionary |
| `train.py` and `requirements-training.txt` | Reproducible cleaning, model selection and evaluation |
| `test_project.py` | Regression checks including a replay of every test prediction |
| `Project_Report.pdf` | Two-page project report for submission |

## Optional verification and training

From the project folder in Windows PowerShell, run `py -3 -m unittest -v` to replay the bundled model evaluation. This check uses the Python standard library.

To rebuild the model from the supplied CSV, close the dashboard and run the commands below. Only this optional step downloads training packages. Use 64-bit Python 3.11 or 3.12.

```powershell
py -3.11 -m venv .trainenv
.\.trainenv\Scripts\python.exe -m pip install -r requirements-training.txt
.\.trainenv\Scripts\python.exe train.py
.\.trainenv\Scripts\python.exe -m unittest -v
```

For a Python 3.12 training environment, use `py -3.12` for the first command. The training script builds a temporary SQLite file and updates the local database after validation. The compressed original remains available. Restart SignalDesk to use the rebuilt model.
