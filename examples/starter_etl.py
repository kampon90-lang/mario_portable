import marimo

__generated_with = "0.10.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    import polars as pl
    import etl_helpers as etl

    mo.md(
        """
        # ตัวอย่างงาน ETL + SQL (DuckDB) + GIS + ระบาดวิทยาบน Marimo Portable
        - ทุกไลบรารี (`polars`, `duckdb`, `geopandas`, `altair`, `scipy`, `etl_helpers`) ถูกติดตั้งไว้ล่วงหน้าใน Runtime แยกขาดจากเครื่องหลัก
        - **ไม่มีการ autoload อัตโนมัติ** — พิมพ์ `import` เฉพาะไลบรารีที่ใช้ใน Cell ได้เองตามต้องการ
        """
    )
    return etl, mo, pl


@app.cell
def _(etl, pl):
    df = pl.DataFrame(
        {
            "ตำบล": ["ดอนยายหนู", "ดอนยายหนู", "กุยบุรี", "สามกระทาย"],
            "โคเนื้อ": [2, 12, 18, 9],
            "ไก่พื้นเมือง": [28, 0, 45, 15],
            "LAT": [12.1438, 12.1495, 12.0750, 12.1210],
            "LONG": [99.9370, 99.9412, 99.8560, 99.8920],
        }
    )
    c = etl.cols(df)
    df.filter(c.โคเนื้อ >= 5).select(c.ตำบล, c.โคเนื้อ, c.ไก่พื้นเมือง)
    return c, df


@app.cell
def _(df, mo):
    summary_sql = mo.sql(
        f"""
        SELECT
            "ตำบล",
            COUNT(*) AS farm_count,
            SUM("โคเนื้อ") AS total_cattle,
            SUM("ไก่พื้นเมือง") AS total_poultry
        FROM df
        GROUP BY "ตำบล"
        ORDER BY total_cattle DESC
        """
    )
    return (summary_sql,)


@app.cell
def _(df, etl):
    # ตัวอย่างเรียกใช้ etl_helpers แบบเลือกเรียกเอง (แผนที่ + ตาราง 2x2)
    m = etl.plot_map(
        df,
        lat_col="LAT",
        lon_col="LONG",
        color_col="ตำบล",
        size_col="โคเนื้อ",
        title="ตัวอย่างแผนที่พิกัดฟาร์ม",
    )
    m
    return (m,)


@app.cell
def _(etl):
    etl.epi_2x2(a=22, b=38, c=6, d=84)
    return


if __name__ == "__main__":
    app.run()
