# Marimo Portable Launcher

สภาพแวดล้อม **Python 3.12 + Marimo (SQL / LSP) + Polars + DuckDB + GIS + Epidemiology** แบบพกพา (Single Binary) ที่ทำงาน **Offline 100%** และแยกสภาพแวดล้อมออกจากเครื่องหลักอย่างสมบูรณ์ ออกแบบมาสำหรับใช้งานในออฟฟิศหรือแจกจ่ายให้ทีมโดยไม่ต้องติดตั้ง Python และไม่ต้องใช้สิทธิ์ Administrator

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Built with Rust](https://img.shields.io/badge/Launcher-Rust-orange.svg)](Cargo.toml)
[![Notebook: Marimo](https://img.shields.io/badge/Notebook-Marimo-22c55e.svg)](https://marimo.io)

---

## จุดเด่นหลัก (Key Features)

- **Single Binary & Offline-First:** แพ็ก Python 3.12 และไลบรารีทั้งหมดเป็นไฟล์ `.exe` เดี่ยว (Windows/Linux) หรือชุด Sidecar (macOS Apple Silicon) ดับเบิลคลิกเปิดใช้งานได้ทันทีโดยไม่ต้องต่ออินเทอร์เน็ต
- **Strict Host Environment Isolation:**
  - ล้างตัวแปรแวดล้อมของเครื่องหลัก (`PYTHONPATH`, `PYTHONHOME`, `VIRTUAL_ENV`, `CONDA_*`, `UV_*`, `PIP_*`, `JUPYTER_*`, `MARIMO_CONFIG_PATH`) และกรอง Python/Conda ของเครื่องหลักออกจาก `PATH`
  - แยกโฟลเดอร์ Config/Cache (`marimo.toml`, Matplotlib, Ruff, Jedi, IPython) ไว้ภายใต้ Cache เฉพาะของโปรแกรม ไม่แตะ `~/.marimo.toml` หรือ Python ของเครื่องหลัก
- **Pre-installed Libraries (No Autoload):** ติดตั้งไลบรารีสาย Data / SQL / GIS / สถิติ ไว้ครบในตัว **แต่ไม่ autoload อัตโนมัติ** ผู้ใช้เลือก `import` เฉพาะสิ่งที่ใช้ในแต่ละ Cell ได้เอง
- **Fast Rust LSP (`pyrefly`) & On-Demand Format (`ruff`):** ใช้เอนจิน **`pyrefly`** (ภาษา Rust จาก Meta) ตัวเดียวแทน `pylsp` สำหรับ Autocomplete, Hover Docstring, Go-to-Definition และ Diagnostics พร้อมฝัง **Node.js (`nodejs-wheel`)**, ปรับ `autosave_delay = 3000` และปิด `format_on_save` เพื่อไม่ให้สะดุดระหว่างพิมพ์ (กด **`Alt + F`** จัดโค้ดด้วย `ruff`, `line_length = 100`) และ **DuckDB SQL Cell**
- **Runtime Integrity (SHA-256):** ตรวจสอบความถูกต้องของ `runtime.tar.zst` ด้วย Pure-Rust SHA-256 (FIPS 180-4) แบบ Streaming ระหว่างแตกไฟล์ครั้งแรก
- **Optional Domain Helpers (`etl_helpers`):** รวมเครื่องมืออ่าน CSV ภาษาไทย (`cp874`), แผนที่ Leaflet ออฟไลน์ และชุดวิเคราะห์ทางระบาดวิทยาแบบ Lazy Import

---

## วิธีใช้งาน (Usage)

> **การเปิดใช้งานครั้งแรก:** โปรแกรมจะแตก Python Runtime ลงใน Cache ของเครื่อง (`%LOCALAPPDATA%\marimo-portable-launcher` บน Windows หรือ `~/.cache/marimo-portable-launcher` บน macOS/Linux) ใช้เวลาประมาณ 5–15 วินาที ครั้งถัดไปจะเปิดได้ทันทีภายใน 1–2 วินาที
>
> **หมายเหตุสำหรับ Windows:** หากพบหน้าต่าง Windows SmartScreen แจ้งเตือนไฟล์ที่ยังไม่ได้เซ็น Code Signing ให้กด **More info → Run anyway**

### 1. เปิดใช้งานทั่วไป
ดับเบิลคลิกไฟล์ `marimo-portable-launcher.exe` หรือรันผ่าน Terminal เพื่อเปิด Marimo Editor บน `http://127.0.0.1:8765` (หากพอร์ตไม่ว่างจะสุ่มพอร์ตว่างให้อัตโนมัติ):

```powershell
.\marimo-portable-launcher.exe
```

### 2. คำสั่ง CLI ที่รองรับ

```powershell
# เปิดแก้ไขไฟล์ Notebook ที่ระบุ
.\marimo-portable-launcher.exe .\examples\starter_etl.py

# เปิดโหมด App (ซ่อนโค้ดสำหรับให้เพื่อนร่วมงานกดใช้งานผ่าน UI)
.\marimo-portable-launcher.exe run .\examples\starter_etl.py

# แปลงไฟล์ Jupyter Notebook (.ipynb) เดิมเป็น Marimo (.py)
.\marimo-portable-launcher.exe convert old_notebook.ipynb -o new_notebook.py

# ส่งออกเป็นรายงาน Standalone HTML
.\marimo-portable-launcher.exe export html .\examples\starter_etl.py -o report.html

# รันสคริปต์ Python ด้วย Runtime พกพาที่แยกขาดจากเครื่องหลัก
.\marimo-portable-launcher.exe python .\my_etl_job.py
```

### 3. ตัวเลือกเพิ่มเติม (Flags)

| Flag | คำอธิบาย |
| :--- | :--- |
| `-p, --port <PORT>` | กำหนดพอร์ต localhost เอง (ค่าเริ่มต้น `8765`) |
| `--no-browser` | ไม่เปิดเว็บเบราว์เซอร์อัตโนมัติ (ส่ง `--headless` ให้ Marimo) |
| `--reset-config` | รีเซ็ตไฟล์ `marimo.toml` ในสภาพแวดล้อมแยกกลับเป็นค่าเริ่มต้น |
| `-h, --help` | แสดงวิธีใช้งานทั้งหมด |
| `-V, --version` | แสดงเวอร์ชันโปรแกรม |

---

## ไลบรารีที่ติดตั้งไว้ล่วงหน้า (Pre-installed Packages)

ทุกแพ็กเกจพร้อมให้เรียก `import` ได้ทันทีใน Cell (ดูรายการเต็มได้ที่ [`scripts/requirements.txt`](scripts/requirements.txt)):

| หมวดหมู่ | แพ็กเกจ |
| :--- | :--- |
| **Notebook, SQL & LSP** | `marimo[sql]`, `duckdb`, `sqlglot`, `jedi`, `pyrefly`, `ruff`, `nodejs-wheel` |
| **Data & ETL** | `polars`, `pandas`, `numpy`, `pyarrow`, `fastexcel`, `openpyxl`, `xlsxwriter` |
| **Visualization & GIS** | `altair`, `matplotlib`, `geopandas` |
| **Statistics, ML & Epi** | `scipy`, `scikit-learn`, `statsmodels`, `epiweeks`, `networkx` |

### การเรียกใช้โมดูลเสริม `etl_helpers` (Optional)

โมดูล [`helpers/etl_helpers.py`](helpers/etl_helpers.py) ถูกติดตั้งไว้ใน `site-packages` แบบ Lazy Import สามารถเลือกเรียกใช้เมื่อต้องการ:

```python
import etl_helpers as etl

# 0. ตัวช่วย Autocomplete ชื่อคอลัมน์แทนการพิมพ์ pl.col("...")
c = etl.cols(df)
df.filter(c.โคเนื้อ >= 5).select(c.ตำบล, c.โคเนื้อ)

# 1. อ่านไฟล์ CSV รหัสภาษาไทย (TIS-620 / Windows-874) เข้า Polars
df = etl.read_csv_encoded("data_thai.csv", encoding="cp874")

# 2. แปลงพิกัด LAT/LONG เป็น GeoDataFrame และวาดแผนที่ Interactive (Leaflet ออฟไลน์)
gdf = etl.to_geodf(df, lat_col="LAT", lon_col="LONG")
m = etl.plot_map(df, lat_col="LAT", lon_col="LONG", color_col="ตำบล", heatmap=True)
m.save_html("map_output.html")

# 3. ฟังก์ชันวิเคราะห์ทางระบาดวิทยา
etl.epi_prevalence(cases=28, total=150)
etl.epi_2x2(a=22, b=38, c=6, d=84)
etl.epi_diagnostic(tp=45, fp=5, fn=3, tn=97)
etl.plot_epicurve(df, date_col="onset_date", freq="W")
```

ดูตัวอย่างไฟล์ Notebook ฉบับเต็มได้ที่ [`examples/starter_etl.py`](examples/starter_etl.py)

---

## โครงสร้างโปรเจกต์ (Project Structure)

```text
marimo-portable-launcher/
├── src/
│   ├── main.rs               # Thin Rust Launcher, จัดการพอร์ต, CLI forwarding และ Ctrl+C
│   ├── runtime.rs            # ตรวจจับ Trailer/Sidecar, แตก zstd และตรวจ Pure-Rust SHA-256
│   └── config.rs             # แยก Environment/PATH และจัดการ isolated marimo.toml
├── helpers/
│   └── etl_helpers.py        # โมดูลเสริม Thai CSV / GIS Leaflet / Epidemiology (Lazy Import)
├── scripts/
│   ├── requirements.txt      # รายการแพ็กเกจ Python ที่ติดตั้งล่วงหน้า
│   ├── setup_runtime.ps1/.sh # ดาวน์โหลด Python 3.12, ติดตั้งแพ็กเกจ และบีบอัด runtime.tar.zst
│   └── pack_binary.ps1/.sh   # แพ็ก Single Binary (Windows/Linux) หรือ Sidecar (macOS)
├── examples/
│   └── starter_etl.py        # ตัวอย่าง Marimo Notebook (Polars + DuckDB SQL + etl_helpers)
├── tests/
│   └── test_helpers.py       # Unit tests สำหรับ etl_helpers
└── .github/workflows/
    └── build.yml             # CI/CD ทดสอบและ Build อัตโนมัติครบ 3 OS พร้อมออก Release
```

---

## การ Build จาก Source Code

ดูรายละเอียดเพิ่มเติมได้ที่ [`build.md`](build.md)

### Windows (PowerShell)
```powershell
# 1. เตรียม Python Runtime และแพ็กเกจทั้งหมด -> assets/runtime.tar.zst
powershell -ExecutionPolicy Bypass -File .\scripts\setup_runtime.ps1

# 2. รันชุดทดสอบและคอมไพล์
cargo test
python -m unittest discover -s tests -v
cargo build --release

# 3. แพ็กเป็น Single Binary -> dist/marimo-portable-launcher.exe
powershell -ExecutionPolicy Bypass -File .\scripts\pack_binary.ps1
```

### macOS / Linux
```bash
chmod +x scripts/setup_runtime.sh scripts/pack_binary.sh
./scripts/setup_runtime.sh
cargo test
python3 -m unittest discover -s tests -v
cargo build --release
./scripts/pack_binary.sh
```

### ออกเวอร์ชันผ่าน GitHub Actions
สามารถสั่ง Build อัตโนมัติได้ 2 วิธีผ่าน [`.github/workflows/build.yml`](.github/workflows/build.yml):
1. **Manual Build:** ไปที่แท็บ **Actions** → **Build & Release Marimo Portable** → กด **Run workflow**
2. **Publish Release (พร้อม `SHA256SUMS.txt`):**
   ```bash
   git tag v0.1.0
   git push origin v0.1.0
   ```

---

## License

เผยแพร่ภายใต้สัญญาอนุญาต [MIT License](LICENSE)
