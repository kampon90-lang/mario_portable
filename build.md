# วิธี Build และใช้งาน `marimo-portable-launcher`

## 1. Windows (PowerShell)

```powershell
# 1) เตรียม Python 3.12 + Marimo (SQL/LSP) + Polars + GIS + ML -> assets/runtime.tar.zst
powershell -ExecutionPolicy Bypass -File .\scripts\setup_runtime.ps1

# 2) คอมไพล์ Rust Launcher
cargo build --release

# 3) แพ็กเป็น Single Binary (.exe เดี่ยว) -> dist/marimo-portable-launcher.exe
powershell -ExecutionPolicy Bypass -File .\scripts\pack_binary.ps1

# 4) รันใช้งาน
.\dist\marimo-portable-launcher.exe
```

## 2. macOS / Linux

```bash
chmod +x scripts/setup_runtime.sh scripts/pack_binary.sh
./scripts/setup_runtime.sh
cargo build --release
./scripts/pack_binary.sh
./dist/marimo-portable-launcher
```

## 3. ตัวอย่างคำสั่งใช้งานเพิ่มเติม

```powershell
# เปิดหน้าแก้ไข Marimo ปกติ (ค่าเริ่มต้นพอร์ต 8765 หรือหาพอร์ตว่างอัตโนมัติ)
.\dist\marimo-portable-launcher.exe

# เปิดไฟล์ Notebook เฉพาะเจาะจง
.\dist\marimo-portable-launcher.exe .\examples\starter_etl.py

# เปิดโหมด App (ซ่อนโค้ดให้เพื่อนร่วมงานกดใช้งาน)
.\dist\marimo-portable-launcher.exe run .\examples\starter_etl.py

# แปลงไฟล์ Jupyter (.ipynb) เดิมเป็น Marimo (.py)
.\dist\marimo-portable-launcher.exe convert old_notebook.ipynb -o new_notebook.py

# ส่งออกเป็นรายงาน HTML
.\dist\marimo-portable-launcher.exe export html .\examples\starter_etl.py -o report.html

# รันสคริปต์ Python ด้วย Runtime พกพาที่แยกขาดจากเครื่องหลัก
.\dist\marimo-portable-launcher.exe python .\my_etl_job.py

# กำหนดพอร์ตเอง หรือไม่เปิดเบราว์เซอร์อัตโนมัติ
.\dist\marimo-portable-launcher.exe --port 9000 --no-browser
```
