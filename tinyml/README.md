# TinyML — Peak-Surge Classifier (Role 3)

TinyML component of **SmartGrid-Twin**: predicts short-term microgrid surge risk from
telemetry readings and produces an INT8 TFLite model for resource-constrained nodes.

## Files

| File | Status | Purpose |
| :--- | :--- | :--- |
| `generate_dataset.py` | ✅ Step 1 | Synthetic labelled telemetry dataset + class summary |
| `train_model.py` | ✅ Step 2 | Train MLP classifier, report accuracy/precision/recall/F1 + confusion matrix |
| `export_tflite.py` | planned (Step 3) | Export INT8 `.tflite`, `model_header.h`, `metrics.json` footprint |
| `inference_service.py` | planned (Step 3) | Python scorer producing `tinyml_risk` (0–1) |
| `requirements.txt` | ✅ Step 2 | Python dependencies (extended as later steps need them) |

## Dataset

Generated locally into `tinyml/data/microgrid_telemetry.csv` (gitignored) along with
`tinyml/data/dataset_summary.json`.

**Columns:** `sample_id`, `ts`, `zone`, then the 7 frozen contract features
(`solar_kw`, `load_kw`, `grid_import_kw`, `battery_soc`, `voltage_v`, `current_a`, `temp_c`)
and the ground-truth `label`.

`grid_import_kw` is positive when importing from the grid and negative when exporting solar
surplus. `current_a` is the expected total load current (`load_kw * 1000 / voltage_v`) unless
the row is a sensor fault.

**Classes (4):**

| Label | Meaning | Signal characteristics |
| :--- | :--- | :--- |
| `normal` | Normal operating point | Solar follows diurnal curve, load ≤ 6.2 kW, SoC 32–95%, V 228–236 V, T 26–43 °C |
| `peak_surge` | Short-term demand surge | Load 6.8–11.5 kW, voltage sag 222–230.5 V, T 38–56 °C, SoC > 20% |
| `battery_critical` | Battery SoC below shedding threshold (20%) | SoC 4–19.5%, low solar, V 219–228 V, moderate load |
| `sensor_fault` | Physically impossible/inconsistent readings | Voltage out of 180–250 V, T > 80 °C or < 5 °C, negative solar/load, current mismatch > 45%, or stuck sensor |

## Usage

```powershell
# from repo root (Windows)
python tinyml/generate_dataset.py

# custom size / seed / preview
python tinyml/generate_dataset.py --days 21 --interval-min 15 --seed 42 --preview 8
```

Output is printed to the terminal (class balance, feature ranges, first rows) and saved to:
- `tinyml/data/microgrid_telemetry.csv`
- `tinyml/data/dataset_summary.json`

The generator is deterministic for a fixed `--seed`, so every teammate gets identical data.

## Training (Step 2)

```powershell
# generate dataset first if you have not already
python tinyml/generate_dataset.py

# train + evaluate (StandardScaler -> MLP 7 -> 16 -> 8 -> 4)
python tinyml/train_model.py
```

The training script auto-generates the default dataset if `tinyml/data/microgrid_telemetry.csv`
is missing. Useful options: `--hidden 16,8`, `--test-size 0.2`, `--seed 42`, `--out-dir tinyml/artifacts`.

**Outputs** in `tinyml/artifacts/` (gitignored, regenerated locally):
- `model.joblib` — fitted scaler + MLP + feature/class metadata
- `metrics.json` — test accuracy, precision/recall/F1 (macro & weighted), per-class metrics,
  confusion matrix, architecture/parameter count
- `classification_report.txt` — sklearn per-class text report
- `confusion_matrix.png` — dark-theme raw + row-normalised confusion matrix for the report

The model is a tiny MLP (`7 -> 16 -> 8 -> 4`, 300 parameters at default settings) trained with
early stopping on a stratified 80/20 train/test split. Test metrics are printed to the terminal
and written to `metrics.json`.

## Integration target

The trained model scores telemetry rows and returns `tinyml_risk` in `[0, 1]`, which is:
- included in the telemetry payload (`tinyml_risk` field in `docs/INTERFACE_CONTRACT.md`);
- used by Node-RED auto-shed rule (`tinyml_risk > 0.80` → publish `shadow/desired` QoS 2).
