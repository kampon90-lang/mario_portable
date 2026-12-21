"""
Optional domain helpers pre-installed in marimo-portable-launcher.
ไม่มีการ autoload อัตโนมัติ — เรียกใช้งานเมื่อต้องการด้วย:

    import etl_helpers as etl

ทุกฟังก์ชันใช้ lazy import เพื่อไม่ดึงไลบรารีหนักเข้า RAM จนกว่าจะถูกเรียกใช้จริง
"""

from __future__ import annotations

import datetime
import decimal
import html as _html
import io
import json
import keyword
import math
import pathlib
import re
import unicodedata
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterator
    import polars as pl

_MAP_PALETTE = [
    "#38bdf8",
    "#f97316",
    "#22c55e",
    "#eab308",
    "#a855f7",
    "#ec4899",
    "#14b8a6",
    "#f43f5e",
    "#84cc16",
    "#6366f1",
    "#fb923c",
    "#2dd4bf",
]
_TRANSPARENT_TILE = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def _resolve_col_name(columns: list[Any], target: str):
    if target in columns:
        return target
    t_lower = target.lower()
    for col in columns:
        if str(col).lower() == t_lower:
            return col
    return None


def _to_float_safe(val: Any):
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    try:
        s = str(val).strip()
        if not s:
            return None
        f = float(s)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return None


def _sanitize_scalar(val: Any):
    if val is None or isinstance(val, (bool, int, str)):
        return val
    if isinstance(val, float):
        return None if (math.isnan(val) or math.isinf(val)) else val
    if isinstance(val, (datetime.datetime, datetime.date, datetime.time)):
        return val.isoformat()
    if isinstance(val, (datetime.timedelta, decimal.Decimal)):
        return str(val)
    if hasattr(val, "item") and callable(val.item):
        try:
            return _sanitize_scalar(val.item())
        except Exception:
            pass
    if hasattr(val, "wkt") and hasattr(val, "geom_type"):
        try:
            wkt = str(val.wkt)
            return wkt if len(wkt) <= 72 else wkt[:69] + "..."
        except Exception:
            return f"<{getattr(val, 'geom_type', 'Geometry')}>"
    if isinstance(val, (list, tuple)):
        return [_sanitize_scalar(x) for x in val]
    if isinstance(val, dict):
        return {str(k): _sanitize_scalar(v) for k, v in val.items()}
    return str(val)


def _pl_to_pandas(df):
    import pandas as pd

    try:
        return df.to_pandas()
    except ModuleNotFoundError:
        return pd.DataFrame(df.to_dict(as_series=False))


def _load_offline_leaflet_assets() -> tuple[str, str, str] | None:
    vendor_dir = pathlib.Path(__file__).resolve().parent / "_etl_vendor"
    css_p = vendor_dir / "leaflet.css"
    js_p = vendor_dir / "leaflet.js"
    heat_p = vendor_dir / "leaflet-heat.js"
    if css_p.is_file() and js_p.is_file() and heat_p.is_file():
        return (
            css_p.read_text(encoding="utf-8", errors="replace"),
            js_p.read_text(encoding="utf-8", errors="replace"),
            heat_p.read_text(encoding="utf-8", errors="replace"),
        )
    return None


class MapView:
    """แผนที่ Interactive ด้วย Leaflet ที่แสดงผลใน Marimo ได้ทันทีผ่าน _repr_html_() และส่งออก .html ได้"""

    def __init__(self, payload: dict[str, Any], height: int = 480):
        self.payload = payload
        self.height = int(height)

    def to_html(self) -> str:
        safe_data = json.dumps(self.payload, ensure_ascii=False).replace("</script", "<\\/script")
        doc_title = _html.escape(str(self.payload.get("title") or "Interactive Map"))
        offline = _load_offline_leaflet_assets()
        if offline is not None:
            l_css, l_js, l_heat = offline
            safe_l_js = l_js.replace("</script", "<\\/script")
            safe_l_heat = l_heat.replace("</script", "<\\/script")
            head_leaflet = f"<style>{l_css}</style>"
            body_leaflet = f"<script>{safe_l_js}</script>\n<script>{safe_l_heat}</script>"
        else:
            head_leaflet = '<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css" />'
            body_leaflet = (
                '<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>\n'
                '<script src="https://cdn.jsdelivr.net/npm/leaflet.heat@0.2.0/dist/leaflet-heat.js"></script>'
            )

        return f"""<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{doc_title}</title>
  {head_leaflet}
  <style>
    html, body, #map {{ margin: 0; padding: 0; width: 100%; height: 100%; background: #0f131a; font-family: "Sarabun", "Noto Sans Thai", sans-serif; }}
    .leaflet-container {{ background: #0f131a !important; }}
    .leaflet-popup-content-wrapper, .leaflet-popup-tip {{ background: #1c1e24 !important; color: #e2e4e9 !important; border: 1px solid #3c4250; }}
    .leaflet-control-layers {{ background: rgba(28, 30, 36, 0.94) !important; color: #e2e4e9 !important; border: 1px solid #3c4250 !important; }}
    .map-popup-table {{ border-collapse: collapse; font-size: 13px; }}
    .map-popup-table th {{ text-align: left; color: #9bb4cb; padding: 2px 8px 2px 0; white-space: nowrap; }}
    .map-popup-table td {{ color: #eceef2; padding: 2px 0; }}
    .map-legend {{ background: rgba(24,26,32,0.92); color: #e2e4e9; border: 1px solid #3c4250; border-radius: 6px; padding: 8px 10px; font-size: 12px; max-height: 220px; overflow-y: auto; }}
    .map-legend-title {{ font-weight: 700; margin-bottom: 4px; color: #b5cadb; }}
    .map-legend-item {{ display: flex; align-items: center; gap: 6px; white-space: nowrap; }}
    .map-legend-swatch {{ width: 11px; height: 11px; border-radius: 50%; display: inline-block; }}
  </style>
</head>
<body>
  <div id="map"></div>
  {body_leaflet}
  <script>
    const MAP_DATA = {safe_data};
    const PALETTE = {json.dumps(_MAP_PALETTE)};
    const TRANSPARENT_TILE = "{_TRANSPARENT_TILE}";
    function esc(s){{return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");}}
    function popupHtml(obj){{
      if(!obj) return "";
      const rows = Object.entries(obj).map(([k,v]) => "<tr><th>"+esc(k)+"</th><td>"+(v===null||v===undefined?"<i>null</i>":esc(v))+"</td></tr>").join("");
      return rows ? '<table class="map-popup-table">'+rows+'</table>' : "";
    }}
    const map = L.map("map", {{ preferCanvas: true }});
    const darkCanvas = L.gridLayer();
    darkCanvas.createTile = () => {{ const d = document.createElement("div"); d.style.background = "#0f131a"; return d; }};
    const osmTile = L.tileLayer("https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png", {{ maxZoom: 19, errorTileUrl: TRANSPARENT_TILE, attribution: "&copy; OpenStreetMap" }});
    const cfg = MAP_DATA.config || {{}};
    const startOffline = cfg.offline_basemap === true || (cfg.offline_basemap == null && typeof navigator !== "undefined" && navigator.onLine === false);
    (startOffline ? darkCanvas : osmTile).addTo(map);
    const baseMaps = {{ "OpenStreetMap (Online)": osmTile, "Dark Canvas (Offline)": darkCanvas }};
    const overlays = {{}};
    const bounds = L.latLngBounds([]);

    (MAP_DATA.geojson_layers || []).forEach((layer) => {{
      const gl = L.geoJSON(layer.geojson, {{
        style: () => ({{ color: layer.color || "#38bdf8", fillColor: layer.fill_color || layer.color || "#38bdf8", fillOpacity: layer.fill_opacity ?? 0.18, weight: layer.weight ?? 2 }}),
        onEachFeature: (f, l) => {{ const h = popupHtml(f.properties); if(h) l.bindPopup(h); }}
      }}).addTo(map);
      overlays[layer.name + " (" + layer.feature_count + ")"] = gl;
      try {{ const gb = gl.getBounds(); if(gb.isValid()) bounds.extend(gb); }} catch(_){{}}
    }});

    const pts = MAP_DATA.points || [];
    if (pts.length > 0) {{
      const colorMap = new Map();
      let cIdx = 0;
      const sizeVals = pts.map(p => p.size_val).filter(v => typeof v === "number" && isFinite(v));
      const minS = sizeVals.length ? Math.min(...sizeVals) : 0;
      const maxS = sizeVals.length ? Math.max(...sizeVals) : 0;
      const grp = L.layerGroup();
      const heatPts = [];

      pts.forEach((p) => {{
        let col = "#38bdf8";
        if (cfg.color_col) {{
          const key = p.color_val ?? "null";
          if (!colorMap.has(key)) {{ colorMap.set(key, PALETTE[cIdx % PALETTE.length]); cIdx++; }}
          col = colorMap.get(key);
        }}
        let rad = 6;
        if (cfg.size_col && typeof p.size_val === "number" && isFinite(p.size_val)) {{
          rad = maxS > minS ? 5 + ((p.size_val - minS) / (maxS - minS)) * 13 : 8;
        }}
        const m = L.circleMarker([p.lat, p.lon], {{ radius: rad, color: "#0b1220", weight: 1, fillColor: col, fillOpacity: 0.85 }});
        const h = popupHtml(p.popup);
        if (h) m.bindPopup(h);
        m.addTo(grp);
        bounds.extend([p.lat, p.lon]);
        const hw = (cfg.size_col && typeof p.size_val === "number" && maxS > 0) ? Math.max(0.2, p.size_val / maxS) : 0.7;
        heatPts.push([p.lat, p.lon, hw]);
      }});

      grp.addTo(map);
      const ptsLabel = cfg.total_points && cfg.total_points > pts.length
        ? "จุดพิกัด (สุ่มแสดง " + pts.length.toLocaleString() + " / " + cfg.total_points.toLocaleString() + ")"
        : "จุดพิกัด (" + pts.length.toLocaleString() + ")";
      overlays[ptsLabel] = grp;

      if (cfg.heatmap && typeof L.heatLayer === "function") {{
        const hl = L.heatLayer(heatPts, {{ radius: 22, blur: 16, maxZoom: 15 }}).addTo(map);
        overlays["Heatmap ความหนาแน่น"] = hl;
      }}

      if (cfg.color_col && colorMap.size > 0) {{
        const legend = L.control({{ position: "bottomright" }});
        legend.onAdd = () => {{
          const div = L.DomUtil.create("div", "map-legend");
          let h = '<div class="map-legend-title">' + esc(cfg.color_col) + '</div>';
          colorMap.forEach((hex, k) => {{ h += '<div class="map-legend-item"><span class="map-legend-swatch" style="background:'+hex+'"></span><span>'+esc(k)+'</span></div>'; }});
          div.innerHTML = h;
          return div;
        }};
        legend.addTo(map);
      }}
    }}

    L.control.layers(baseMaps, overlays, {{ collapsed: false }}).addTo(map);
    if (bounds.isValid()) map.fitBounds(bounds, {{ padding: [24, 24], maxZoom: 15 }});
    else map.setView([13.75, 100.5], 6);
  </script>
</body>
</html>"""

    def save_html(self, out_path: str | pathlib.Path) -> pathlib.Path:
        dest = pathlib.Path(out_path)
        dest.write_text(self.to_html(), encoding="utf-8")
        return dest

    def _repr_html_(self) -> str:
        srcdoc = _html.escape(self.to_html(), quote=True)
        return (
            f'<iframe srcdoc="{srcdoc}" '
            f'style="width:100%;height:{self.height}px;border:1px solid #334155;border-radius:8px;" '
            f'loading="lazy"></iframe>'
        )

    def __repr__(self) -> str:
        pts = len(self.payload.get("points", []))
        layers = len(self.payload.get("geojson_layers", []))
        return f"<MapView points={pts}, geojson_layers={layers}>"


# ======================== THAI CSV & GIS HELPERS ========================

def read_csv_encoded(
    path: str | pathlib.Path,
    encoding: str = "cp874",
    chunk_size: int = 1024 * 1024,
    **kwargs,
):
    """อ่านไฟล์ CSV รหัสภาษาไทย (เช่น cp874 / tis-620) แปลงเป็น UTF-8 แบบ streaming เข้า Polars"""
    import os
    import tempfile
    import polars as pl

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", suffix=".csv", delete=False) as tmp_fh:
            tmp_path = tmp_fh.name
            with open(path, "r", encoding=encoding, errors="replace", newline="") as src_fh:
                while True:
                    chunk = src_fh.read(chunk_size)
                    if not chunk:
                        break
                    tmp_fh.write(chunk.encode("utf-8"))
        return pl.read_csv(tmp_path, **kwargs)
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def to_geodf(
    df,
    lat_col: str = "LAT",
    lon_col: str = "LONG",
    crs: str = "EPSG:4326",
):
    """แปลง Polars/Pandas DataFrame ที่มีพิกัด LAT/LONG เป็น GeoPandas GeoDataFrame"""
    import geopandas as gpd
    import pandas as pd
    import polars as pl

    if isinstance(df, pl.LazyFrame):
        df = df.collect()
    if isinstance(df, pl.DataFrame):
        pdf = _pl_to_pandas(df)
    elif isinstance(df, gpd.GeoDataFrame):
        return df.copy()
    elif isinstance(df, pd.DataFrame):
        pdf = df.copy()
    else:
        raise TypeError("to_geodf() รองรับเฉพาะ Polars DataFrame/LazyFrame หรือ Pandas DataFrame")

    cols = list(pdf.columns)
    actual_lat = _resolve_col_name(cols, lat_col)
    actual_lon = _resolve_col_name(cols, lon_col)
    if actual_lat is None or actual_lon is None:
        raise KeyError(
            f"ไม่พบคอลัมน์พิกัด '{lat_col}' หรือ '{lon_col}' ในตาราง (คอลัมน์ที่มี: {cols})"
        )

    lat_num = pd.to_numeric(pdf[actual_lat].astype(str).str.strip(), errors="coerce")
    lon_num = pd.to_numeric(pdf[actual_lon].astype(str).str.strip(), errors="coerce")
    valid_mask = (
        lat_num.notna()
        & lon_num.notna()
        & (lat_num >= -90.0)
        & (lat_num <= 90.0)
        & (lon_num >= -180.0)
        & (lon_num <= 180.0)
    )
    clean_pdf = pdf.loc[valid_mask].copy()
    clean_pdf[actual_lat] = lat_num.loc[valid_mask]
    clean_pdf[actual_lon] = lon_num.loc[valid_mask]

    return gpd.GeoDataFrame(
        clean_pdf,
        geometry=gpd.points_from_xy(clean_pdf[actual_lon], clean_pdf[actual_lat]),
        crs=crs,
    )


def plot_chart(
    df,
    chart_type: str = "bar",
    x: str | None = None,
    y: str | None = None,
    color: str | None = None,
    tooltip: list[str] | None = None,
    title: str = "",
    width: int = 640,
    height: int = 380,
):
    """สร้างกราฟ Interactive (bar, line, scatter, area, heatmap) ด้วย Altair / Vega-Lite"""
    import altair as alt
    import pandas as pd
    import polars as pl

    try:
        import geopandas as gpd
    except ImportError:
        gpd = None

    if isinstance(df, pl.LazyFrame):
        df = df.collect()
    if gpd is not None and isinstance(df, gpd.GeoDataFrame):
        chart_df = pd.DataFrame(df.drop(columns=[df.geometry.name], errors="ignore"))
    elif isinstance(df, pl.DataFrame):
        chart_df = _pl_to_pandas(df)
    elif isinstance(df, pd.DataFrame):
        chart_df = df.copy()
    else:
        raise TypeError("plot_chart() รองรับ Polars DataFrame/LazyFrame หรือ Pandas/GeoDataFrame")

    cols = list(chart_df.columns)
    if not cols:
        raise ValueError("ตารางข้อมูลว่างเปล่า ไม่มีคอลัมน์สำหรับสร้างกราฟ")

    x_col = x or cols[0]
    y_col = y or (cols[1] if len(cols) > 1 else cols[0])
    ctype = (chart_type or "bar").strip().lower()
    tooltip_cols = [c for c in [x_col, y_col, color] if c and c in cols] if tooltip is None else list(tooltip)

    base = alt.Chart(chart_df)
    if ctype == "bar":
        mark_chart = base.mark_bar()
    elif ctype == "line":
        mark_chart = base.mark_line(point=True)
    elif ctype in ("scatter", "point"):
        mark_chart = base.mark_circle(size=70)
    elif ctype == "area":
        mark_chart = base.mark_area(opacity=0.7)
    elif ctype in ("heatmap", "rect"):
        mark_chart = base.mark_rect()
    else:
        raise ValueError(f"ไม่รองรับ chart_type='{chart_type}' (รองรับ: bar, line, scatter, area, heatmap)")

    enc: dict[str, Any] = {"x": x_col, "y": y_col}
    if color:
        enc["color"] = color
    elif ctype in ("heatmap", "rect"):
        numeric_candidates = [c for c in cols if c not in (x_col, y_col)]
        if numeric_candidates:
            enc["color"] = alt.Color(numeric_candidates[0], scale=alt.Scale(scheme="viridis"))
    if tooltip_cols:
        enc["tooltip"] = tooltip_cols

    chart = mark_chart.encode(**enc).properties(width=width, height=height)
    if title:
        chart = chart.properties(title=title)
    if ctype not in ("heatmap", "rect"):
        chart = chart.interactive()
    return chart


def _serialize_gdf_layer(layer_spec, index: int) -> dict[str, Any]:
    import geopandas as gpd

    if isinstance(layer_spec, gpd.GeoDataFrame):
        gdf = layer_spec
        name = f"ชั้นข้อมูลพื้นที่ {index + 1}"
        color = _MAP_PALETTE[index % len(_MAP_PALETTE)]
        fill_color = color
        fill_opacity = 0.18
        weight = 2.0
        popup_cols = None
    elif isinstance(layer_spec, dict):
        gdf = layer_spec.get("gdf")
        if not isinstance(gdf, gpd.GeoDataFrame):
            raise TypeError("ค่า 'gdf' ใน gdf_layers ต้องเป็น geopandas.GeoDataFrame")
        name = str(layer_spec.get("name") or f"ชั้นข้อมูลพื้นที่ {index + 1}")
        color = str(layer_spec.get("color") or _MAP_PALETTE[index % len(_MAP_PALETTE)])
        fill_color = str(layer_spec.get("fill_color") or color)
        fill_opacity = float(layer_spec.get("fill_opacity", 0.18))
        weight = float(layer_spec.get("weight", 2))
        popup_cols = layer_spec.get("popup_cols")
    else:
        raise TypeError("gdf_layers ต้องเป็น GeoDataFrame หรือ list ของ GeoDataFrame / dict")

    work = gdf.copy()
    if work.crs is not None and str(work.crs).upper() != "EPSG:4326":
        try:
            work = work.to_crs("EPSG:4326")
        except Exception:
            pass

    geom_col = work.geometry.name
    work = work[work[geom_col].notna() & (~work[geom_col].is_empty)].copy()
    non_geom_cols = [c for c in work.columns if c != geom_col]
    keep_cols = [c for c in popup_cols if c in non_geom_cols] if popup_cols is not None else non_geom_cols[:8]

    clean_data = {str(col): [_sanitize_scalar(v) for v in work[col].tolist()] for col in keep_cols}
    clean_gdf = gpd.GeoDataFrame(clean_data, geometry=work[geom_col].values, crs="EPSG:4326")
    return {
        "name": name,
        "color": color,
        "fill_color": fill_color,
        "fill_opacity": fill_opacity,
        "weight": weight,
        "feature_count": len(clean_gdf),
        "geojson": json.loads(clean_gdf.to_json()),
    }


def plot_map(
    df=None,
    lat_col: str = "LAT",
    lon_col: str = "LONG",
    popup_cols: list[str] | None = None,
    color_col: str | None = None,
    size_col: str | None = None,
    heatmap: bool = False,
    gdf_layers=None,
    title: str = "",
    height: int = 480,
    offline_basemap: bool | None = None,
    max_points: int | None = 20_000,
) -> MapView:
    """วาดแผนที่พิกัด Interactive ด้วย Leaflet (แสดงผลใน Marimo โดยตรง และเรียก .save_html() ได้)"""
    import pandas as pd
    import polars as pl

    try:
        import geopandas as gpd
    except ImportError:
        gpd = None

    points: list[dict[str, Any]] = []
    serialized_layers: list[dict[str, Any]] = []

    if gdf_layers is not None:
        layer_list = gdf_layers if isinstance(gdf_layers, list) else [gdf_layers]
        for idx, spec in enumerate(layer_list):
            serialized_layers.append(_serialize_gdf_layer(spec, idx))

    if df is not None:
        if isinstance(df, pl.LazyFrame):
            df = df.collect()
        if gpd is not None and isinstance(df, gpd.GeoDataFrame):
            cols = [str(c) for c in df.columns]
            has_ll = _resolve_col_name(cols, lat_col) is not None and _resolve_col_name(cols, lon_col) is not None
            geom_types = set(df.geometry.dropna().geom_type.unique().tolist())
            if not has_ll and not geom_types.issubset({"Point"}):
                serialized_layers.insert(
                    0,
                    _serialize_gdf_layer(
                        {"name": title or "ชั้นข้อมูลพื้นที่", "gdf": df, "popup_cols": popup_cols},
                        len(serialized_layers),
                    ),
                )
                df = None
            elif not has_ll and geom_types.issubset({"Point"}):
                work_pts = df.copy()
                if work_pts.crs is not None and str(work_pts.crs).upper() != "EPSG:4326":
                    work_pts = work_pts.to_crs("EPSG:4326")
                work_pts = work_pts[work_pts.geometry.notna() & (~work_pts.geometry.is_empty)].copy()
                work_pts["__auto_lat__"] = work_pts.geometry.y
                work_pts["__auto_lon__"] = work_pts.geometry.x
                df = pd.DataFrame(work_pts.drop(columns=[work_pts.geometry.name], errors="ignore"))
                lat_col = "__auto_lat__"
                lon_col = "__auto_lon__"

    if df is not None:
        if isinstance(df, pl.DataFrame):
            cols = list(df.columns)
            records_iter = df.iter_rows(named=True)
        elif isinstance(df, pd.DataFrame):
            work_df = (
                df.drop(columns=[df.geometry.name], errors="ignore")
                if (gpd is not None and isinstance(df, gpd.GeoDataFrame))
                else df
            )
            cols = [str(c) for c in work_df.columns]
            records_iter = work_df.to_dict(orient="records")
        else:
            raise TypeError("plot_map() รองรับ Polars DataFrame/LazyFrame, Pandas DataFrame หรือ GeoDataFrame")

        actual_lat = _resolve_col_name(cols, lat_col)
        actual_lon = _resolve_col_name(cols, lon_col)
        if actual_lat is None or actual_lon is None:
            raise KeyError(f"ไม่พบคอลัมน์พิกัด '{lat_col}' หรือ '{lon_col}' (คอลัมน์ที่มี: {cols})")

        actual_color = _resolve_col_name(cols, color_col) if color_col else None
        actual_size = _resolve_col_name(cols, size_col) if size_col else None
        if popup_cols is None:
            auto_popup = [
                c for c in cols if c not in (actual_lat, actual_lon, "__auto_lat__", "__auto_lon__")
            ][:6]
        else:
            auto_popup = [r for c in popup_cols if (r := _resolve_col_name(cols, c)) is not None]

        for row in records_iter:
            lat_val = _to_float_safe(row.get(actual_lat))
            lon_val = _to_float_safe(row.get(actual_lon))
            if lat_val is None or lon_val is None:
                continue
            if not (-90.0 <= lat_val <= 90.0 and -180.0 <= lon_val <= 180.0):
                continue
            pt: dict[str, Any] = {
                "lat": lat_val,
                "lon": lon_val,
                "popup": {str(c): _sanitize_scalar(row.get(c)) for c in auto_popup},
            }
            if actual_color is not None:
                cv = _sanitize_scalar(row.get(actual_color))
                pt["color_val"] = "null" if cv is None else str(cv)
            if actual_size is not None:
                pt["size_val"] = _to_float_safe(row.get(actual_size))
            points.append(pt)

    total_points = len(points)
    if max_points is not None and max_points > 0 and total_points > max_points:
        import warnings

        step = total_points / max_points
        points = [points[int(i * step)] for i in range(max_points)]
        warnings.warn(
            f"plot_map(): พบจุดพิกัด {total_points:,} จุด เกินขีดจำกัด max_points={max_points:,} — สุ่มแสดง {len(points):,} จุดเพื่อป้องกันเบราว์เซอร์ค้าง (ตั้ง max_points=None หากต้องการแสดงทั้งหมด)",
            UserWarning,
            stacklevel=2,
        )

    return MapView(
        {
            "title": title or "",
            "points": points,
            "geojson_layers": serialized_layers,
            "config": {
                "lat_col": lat_col,
                "lon_col": lon_col,
                "color_col": color_col,
                "size_col": size_col,
                "heatmap": bool(heatmap),
                "offline_basemap": offline_basemap,
                "total_points": total_points,
            },
        },
        height=height,
    )


# ======================== EPIDEMIOLOGY HELPERS ========================

def _z_score(conf: float) -> float:
    if not (0.0 < conf < 1.0):
        raise ValueError("ค่า conf ต้องอยู่ระหว่าง 0 ถึง 1 เช่น 0.95")
    try:
        from scipy import stats as scipy_stats

        return float(scipy_stats.norm.ppf(1.0 - (1.0 - conf) / 2.0))
    except ImportError:
        if abs(conf - 0.95) < 1e-6:
            return 1.959963984540054
        if abs(conf - 0.99) < 1e-6:
            return 2.5758293035489004
        return 1.6448536269514722


def _wilson_ci(k: int, n: int, conf: float = 0.95):
    if n <= 0:
        return None, None
    z = _z_score(conf)
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    margin = (z / denom) * math.sqrt((p * (1.0 - p) / n) + (z2 / (4.0 * n * n)))
    return max(0.0, center - margin), min(1.0, center + margin)


def epi_prevalence(cases: int, total: int, conf: float = 0.95):
    """คำนวณความชุก (Prevalence / Attack Rate) พร้อมช่วงเชื่อมั่น Wilson และ Clopper-Pearson Exact CI"""
    import polars as pl

    k, n = int(cases), int(total)
    if n <= 0 or k < 0 or k > n:
        raise ValueError("ต้องระบุ total > 0 และ 0 <= cases <= total")

    p = k / n
    w_lo, w_hi = _wilson_ci(k, n, conf)
    ci_pct = int(round(conf * 100))

    rows = [
        {
            "วิธีคำนวณ": "Wilson Score (แนะนำ)",
            "จำนวนป่วย/บวก": k,
            "กลุ่มตัวอย่าง": n,
            "ความชุก (%)": round(p * 100.0, 2),
            f"{ci_pct}% CI ล่าง (%)": round(w_lo * 100.0, 2),
            f"{ci_pct}% CI บน (%)": round(w_hi * 100.0, 2),
        }
    ]
    try:
        from scipy import stats as scipy_stats

        alpha = 1.0 - conf
        e_lo = 0.0 if k == 0 else float(scipy_stats.beta.ppf(alpha / 2.0, k, n - k + 1))
        e_hi = 1.0 if k == n else float(scipy_stats.beta.ppf(1.0 - alpha / 2.0, k + 1, n - k))
        rows.append(
            {
                "วิธีคำนวณ": "Clopper-Pearson (Exact)",
                "จำนวนป่วย/บวก": k,
                "กลุ่มตัวอย่าง": n,
                "ความชุก (%)": round(p * 100.0, 2),
                f"{ci_pct}% CI ล่าง (%)": round(e_lo * 100.0, 2),
                f"{ci_pct}% CI บน (%)": round(e_hi * 100.0, 2),
            }
        )
    except ImportError:
        pass
    return pl.DataFrame(rows)


def epi_2x2(a: int, b: int, c: int, d: int, conf: float = 0.95):
    """วิเคราะห์ตาราง 2x2 ทางระบาดวิทยา (OR, RR, AR, AFe, Chi-Square, Fisher's Exact)"""
    import polars as pl

    a, b, c, d = int(a), int(b), int(c), int(d)
    if min(a, b, c, d) < 0 or (a + b) == 0 or (c + d) == 0:
        raise ValueError("ค่าในตาราง 2x2 ต้อง >= 0 และผลรวมแต่ละแถว (a+b), (c+d) ต้อง > 0")

    z = _z_score(conf)
    ci_pct = int(round(conf * 100))
    has_zero = min(a, b, c, d) == 0
    aa, bb, cc, dd = (a + 0.5, b + 0.5, c + 0.5, d + 0.5) if has_zero else (float(a), float(b), float(c), float(d))

    r1 = a / (a + b)
    r0 = c / (c + d)
    r1_lo, r1_hi = _wilson_ci(a, a + b, conf)
    r0_lo, r0_hi = _wilson_ci(c, c + d, conf)

    rr = (aa / (aa + bb)) / (cc / (cc + dd))
    se_ln_rr = math.sqrt((1.0 / aa) - (1.0 / (aa + bb)) + (1.0 / cc) - (1.0 / (cc + dd)))
    rr_lo, rr_hi = math.exp(math.log(rr) - z * se_ln_rr), math.exp(math.log(rr) + z * se_ln_rr)

    or_val = (aa * dd) / (bb * cc)
    se_ln_or = math.sqrt((1.0 / aa) + (1.0 / bb) + (1.0 / cc) + (1.0 / dd))
    or_lo, or_hi = math.exp(math.log(or_val) - z * se_ln_or), math.exp(math.log(or_val) + z * se_ln_or)

    rd = r1 - r0
    se_rd = math.sqrt((r1 * (1.0 - r1) / (a + b)) + (r0 * (1.0 - r0) / (c + d)))
    rd_lo, rd_hi = rd - z * se_rd, rd + z * se_rd

    afe = ((rr - 1.0) / rr) * 100.0 if rr > 0 else None
    note_zero = "ปรับ Haldane +0.5 (มีช่องเป็น 0)" if has_zero else ""

    rows = [
        {"ตัวชี้วัด": "Attack Rate กลุ่มสัมผัส (%)", "ค่าประมาณ": round(r1 * 100.0, 2), f"{ci_pct}% CI ล่าง": round(r1_lo * 100.0, 2), f"{ci_pct}% CI บน": round(r1_hi * 100.0, 2), "p-value": None, "หมายเหตุ": f"{a}/{a+b}"},
        {"ตัวชี้วัด": "Attack Rate กลุ่มไม่สัมผัส (%)", "ค่าประมาณ": round(r0 * 100.0, 2), f"{ci_pct}% CI ล่าง": round(r0_lo * 100.0, 2), f"{ci_pct}% CI บน": round(r0_hi * 100.0, 2), "p-value": None, "หมายเหตุ": f"{c}/{c+d}"},
        {"ตัวชี้วัด": "Relative Risk (RR)", "ค่าประมาณ": round(rr, 4), f"{ci_pct}% CI ล่าง": round(rr_lo, 4), f"{ci_pct}% CI บน": round(rr_hi, 4), "p-value": None, "หมายเหตุ": note_zero},
        {"ตัวชี้วัด": "Odds Ratio (OR)", "ค่าประมาณ": round(or_val, 4), f"{ci_pct}% CI ล่าง": round(or_lo, 4), f"{ci_pct}% CI บน": round(or_hi, 4), "p-value": None, "หมายเหตุ": note_zero},
        {"ตัวชี้วัด": "Risk Difference / AR (%)", "ค่าประมาณ": round(rd * 100.0, 2), f"{ci_pct}% CI ล่าง": round(rd_lo * 100.0, 2), f"{ci_pct}% CI บน": round(rd_hi * 100.0, 2), "p-value": None, "หมายเหตุ": "R1 - R0"},
        {"ตัวชี้วัด": "Attributable Fraction (AFe %)", "ค่าประมาณ": round(afe, 2) if afe is not None else None, f"{ci_pct}% CI ล่าง": None, f"{ci_pct}% CI บน": None, "p-value": None, "หมายเหตุ": "(RR - 1) / RR"},
    ]

    try:
        from scipy import stats as scipy_stats

        table = [[a, b], [c, d]]
        try:
            chi2_stat, chi2_p, _, _ = scipy_stats.chi2_contingency(table, correction=False)
            rows.append({"ตัวชี้วัด": "Pearson Chi-Square", "ค่าประมาณ": round(float(chi2_stat), 4), f"{ci_pct}% CI ล่าง": None, f"{ci_pct}% CI บน": None, "p-value": round(float(chi2_p), 6), "หมายเหตุ": "Uncorrected"})
        except Exception:
            pass
        try:
            _, fisher_p = scipy_stats.fisher_exact(table)
            rows.append({"ตัวชี้วัด": "Fisher's Exact Test", "ค่าประมาณ": None, f"{ci_pct}% CI ล่าง": None, f"{ci_pct}% CI บน": None, "p-value": round(float(fisher_p), 6), "หมายเหตุ": "Two-sided"})
        except Exception:
            pass
    except ImportError:
        pass

    return pl.DataFrame(rows, strict=False)


def epi_diagnostic(tp: int, fp: int, fn: int, tn: int, conf: float = 0.95):
    """ประเมินประสิทธิภาพชุดตรวจวินิจฉัย (Sensitivity, Specificity, PPV, NPV, Accuracy, LR+, LR-)"""
    import polars as pl

    tp, fp, fn, tn = int(tp), int(fp), int(fn), int(tn)
    n = tp + fp + fn + tn
    if min(tp, fp, fn, tn) < 0 or n == 0:
        raise ValueError("ค่า tp, fp, fn, tn ต้อง >= 0 และผลรวมต้อง > 0")

    ci_pct = int(round(conf * 100))

    def _pct_row(label: str, num: int, den: int):
        if den <= 0:
            return {"ตัวชี้วัด": label, "ค่าประมาณ": None, f"{ci_pct}% CI ล่าง": None, f"{ci_pct}% CI บน": None, "สัดส่วน": f"{num}/{den}"}
        lo, hi = _wilson_ci(num, den, conf)
        return {
            "ตัวชี้วัด": label,
            "ค่าประมาณ": round((num / den) * 100.0, 2),
            f"{ci_pct}% CI ล่าง": round(lo * 100.0, 2),
            f"{ci_pct}% CI บน": round(hi * 100.0, 2),
            "สัดส่วน": f"{num}/{den}",
        }

    se = tp / (tp + fn) if (tp + fn) > 0 else None
    sp = tn / (tn + fp) if (tn + fp) > 0 else None
    lr_pos = (se / (1.0 - sp)) if (se is not None and sp is not None and sp < 1.0) else None
    lr_neg = ((1.0 - se) / sp) if (se is not None and sp is not None and sp > 0.0) else None

    rows = [
        _pct_row("Sensitivity (%)", tp, tp + fn),
        _pct_row("Specificity (%)", tn, tn + fp),
        _pct_row("PPV — ค่าทำนายผลบวก (%)", tp, tp + fp),
        _pct_row("NPV — ค่าทำนายผลลบ (%)", tn, tn + fn),
        _pct_row("Accuracy (%)", tp + tn, n),
        _pct_row("Apparent Prevalence (%)", tp + fp, n),
        _pct_row("True Prevalence (%)", tp + fn, n),
        {"ตัวชี้วัด": "Positive Likelihood Ratio (LR+)", "ค่าประมาณ": round(lr_pos, 4) if lr_pos is not None else None, f"{ci_pct}% CI ล่าง": None, f"{ci_pct}% CI บน": None, "สัดส่วน": "Se / (1 - Sp)"},
        {"ตัวชี้วัด": "Negative Likelihood Ratio (LR-)", "ค่าประมาณ": round(lr_neg, 4) if lr_neg is not None else None, f"{ci_pct}% CI ล่าง": None, f"{ci_pct}% CI บน": None, "สัดส่วน": "(1 - Se) / Sp"},
    ]
    return pl.DataFrame(rows, strict=False)


def plot_epicurve(
    df,
    date_col: str,
    group_col: str | None = None,
    freq: str = "W",
    title: str = "Epidemic Curve (กราฟการระบาด)",
    width: int = 680,
    height: int = 380,
    fill_zeros: bool = True,
):
    """สร้างกราฟการระบาด (Epidemic Curve) รายวัน ('D'), รายสัปดาห์ระบาดวิทยา ('W'), หรือรายเดือน ('M')"""
    import altair as alt
    import pandas as pd
    import polars as pl

    if isinstance(df, pl.LazyFrame):
        df = df.collect()
    if isinstance(df, pl.DataFrame):
        pdf = _pl_to_pandas(df)
    elif isinstance(df, pd.DataFrame):
        pdf = df.copy()
    else:
        raise TypeError("plot_epicurve() รองรับ Polars DataFrame/LazyFrame หรือ Pandas DataFrame")

    cols = list(pdf.columns)
    actual_date = _resolve_col_name(cols, date_col)
    if actual_date is None:
        raise KeyError(f"ไม่พบคอลัมน์วันที่ '{date_col}' (คอลัมน์ที่มี: {cols})")
    actual_group = _resolve_col_name(cols, group_col) if group_col else None

    dates = pd.to_datetime(pdf[actual_date], errors="coerce")
    valid = pdf.loc[dates.notna()].copy()
    valid_dates = dates.loc[dates.notna()]
    if len(valid) == 0:
        raise ValueError(f"ไม่พบค่าวันที่ที่ถูกต้องในคอลัมน์ '{actual_date}'")

    mode = (freq or "W").strip().upper()
    min_d = valid_dates.min().date()
    max_d = valid_dates.max().date()
    full_periods: list[str] | None = None

    if mode == "D":
        period_labels = valid_dates.dt.strftime("%Y-%m-%d")
        x_title = "วันที่"
        if fill_zeros:
            span = (max_d - min_d).days
            full_periods = [
                (min_d + datetime.timedelta(days=offset)).strftime("%Y-%m-%d")
                for offset in range(span + 1)
            ]
    elif mode == "M":
        period_labels = valid_dates.dt.strftime("%Y-%m")
        x_title = "เดือน"
        if fill_zeros:
            full_periods = []
            y, m = min_d.year, min_d.month
            while (y, m) <= (max_d.year, max_d.month):
                full_periods.append(f"{y:04d}-{m:02d}")
                m += 1
                if m > 12:
                    m = 1
                    y += 1
    elif mode == "W":
        try:
            from epiweeks import Week

            def _week_label(d: datetime.date) -> str:
                w = Week.fromdate(d)
                return f"{w.year}-W{w.week:02d}"

            x_title = "สัปดาห์ระบาดวิทยา (Epi Week)"
        except ImportError:
            def _week_label(d: datetime.date) -> str:
                iso = d.isocalendar()
                return f"{iso[0]}-W{iso[1]:02d}"

            x_title = "สัปดาห์ (ISO Week)"

        period_labels = valid_dates.dt.date.map(_week_label)
        if fill_zeros:
            full_periods = []
            seen_w: set[str] = set()
            span = (max_d - min_d).days
            for offset in range(span + 1):
                lbl = _week_label(min_d + datetime.timedelta(days=offset))
                if lbl not in seen_w:
                    seen_w.add(lbl)
                    full_periods.append(lbl)
    else:
        raise ValueError("ค่า freq ต้องเป็น 'D', 'W' หรือ 'M'")

    valid["__period__"] = period_labels
    x_encoding = (
        alt.X("__period__:O", title=x_title, sort=full_periods, scale=alt.Scale(domain=full_periods))
        if full_periods is not None
        else alt.X("__period__:O", title=x_title, sort=None)
    )

    if actual_group:
        valid[actual_group] = valid[actual_group].fillna("ไม่ระบุ").astype(str)
        agg = (
            valid.groupby(["__period__", actual_group], as_index=False)
            .size()
            .rename(columns={"size": "จำนวนเคส"})
            .sort_values("__period__")
        )
        enc = {
            "x": x_encoding,
            "y": alt.Y("จำนวนเคส:Q", title="จำนวนเคส"),
            "color": alt.Color(f"{actual_group}:N", title=actual_group),
            "tooltip": [
                alt.Tooltip("__period__:O", title=x_title),
                alt.Tooltip(f"{actual_group}:N", title=actual_group),
                alt.Tooltip("จำนวนเคส:Q", title="จำนวนเคส"),
            ],
        }
    else:
        agg = (
            valid.groupby("__period__", as_index=False)
            .size()
            .rename(columns={"size": "จำนวนเคส"})
        )
        if full_periods is not None:
            agg = (
                pd.DataFrame({"__period__": full_periods})
                .merge(agg, on="__period__", how="left")
                .fillna({"จำนวนเคส": 0})
            )
            agg["จำนวนเคส"] = agg["จำนวนเคส"].astype(int)
        else:
            agg = agg.sort_values("__period__")
        enc = {
            "x": x_encoding,
            "y": alt.Y("จำนวนเคส:Q", title="จำนวนเคส"),
            "tooltip": [
                alt.Tooltip("__period__:O", title=x_title),
                alt.Tooltip("จำนวนเคส:Q", title="จำนวนเคส"),
            ],
        }

    return (
        alt.Chart(agg)
        .mark_bar(cornerRadiusTopLeft=2, cornerRadiusTopRight=2)
        .encode(**enc)
        .properties(title=title, width=width, height=height)
        .interactive()
    )




# ======================== COLUMN AUTOCOMPLETE HELPER ========================

def _is_ident_body_char(ch: str) -> bool:
    if ch == "_" or ch.isalnum():
        return True
    return unicodedata.category(ch) in ("Mn", "Mc")


def _sanitize_attr_name(col_name: str, used: set[str]) -> str:
    raw = str(col_name).strip()
    if raw.isidentifier() and not keyword.iskeyword(raw) and not raw.startswith("_"):
        cand = raw
    else:
        # เก็บสระลอย/วรรณยุกต์ภาษาไทย (หมวด Mn/Mc) ไว้ด้วย ไม่ให้ถูก re.sub(\W+) ตัดทิ้ง
        buf: list[str] = []
        prev_sep = False
        for ch in raw:
            if _is_ident_body_char(ch):
                buf.append(ch)
                prev_sep = False
            elif not prev_sep:
                buf.append("_")
                prev_sep = True
        cleaned = "".join(buf).strip("_")
        # ตัดเครื่องหมาย combining ที่หลุดอยู่ตัวแรกสุด (ชื่อตัวแปร Python ห้ามขึ้นต้นด้วย Mn/Mc)
        while cleaned and unicodedata.category(cleaned[0]) in ("Mn", "Mc"):
            cleaned = cleaned[1:]
        if (
            not cleaned
            or cleaned[0].isdigit()
            or keyword.iskeyword(cleaned)
            or cleaned.startswith("_")
            or not cleaned.isidentifier()
        ):
            cleaned = f"c_{cleaned}" if cleaned else "c_col"
        cand = cleaned

    if cand not in used:
        return cand
    suffix = 2
    while f"{cand}_{suffix}" in used:
        suffix += 1
    return f"{cand}_{suffix}"


def _extract_columns_and_dtypes(obj) -> tuple[list[str], dict[str, str]]:
    try:
        import polars as pl
    except ImportError:
        pl = None

    if pl is not None and isinstance(obj, pl.LazyFrame):
        schema = obj.collect_schema()
        names = list(schema.names())
        dtypes = {str(n): str(dt) for n, dt in zip(names, schema.dtypes())}
        return [str(n) for n in names], dtypes

    if hasattr(obj, "columns"):
        names = [str(c) for c in obj.columns]
        dtypes: dict[str, str] = {}
        raw_dtypes = getattr(obj, "dtypes", None)
        if raw_dtypes is not None:
            try:
                if hasattr(raw_dtypes, "items"):
                    dtypes = {str(k): str(v) for k, v in raw_dtypes.items()}
                else:
                    dtypes = {str(n): str(dt) for n, dt in zip(names, raw_dtypes)}
            except Exception:
                dtypes = {}
        return names, dtypes

    if isinstance(obj, dict):
        names = [str(k) for k in obj.keys()]
        return names, {str(k): str(v) for k, v in obj.items()}

    if isinstance(obj, (list, tuple)):
        names = [str(c) for c in obj]
        return names, {}

    raise TypeError(
        "cols() รองรับ Polars DataFrame/LazyFrame, Pandas/GeoPandas DataFrame, list หรือ dict ของชื่อคอลัมน์"
    )


class ColumnNamespace:
    """
    ตัวช่วยเลือกชื่อคอลัมน์ด้วย Autocomplete แทนการพิมพ์ double quote ใน pl.col("...")

    ตัวอย่างการใช้งาน:
        c = etl.cols(df)
        df.filter(c.monthly_income > 10_000).select(c.farm_id, c.ตำบล)

    - ชื่อคอลัมน์ที่เป็นตัวแปร Python ได้ (ทั้งอังกฤษและไทย) จะเข้าถึงได้ตรงๆ เช่น c.farm_id, c.ตำบล
    - ชื่อคอลัมน์ที่มีเว้นวรรคหรือสัญลักษณ์พิเศษ (เช่น "share_%") จะถูกแปลงเป็น c.share_ พร้อมเก็บชื่อเดิมไว้ใน pl.col("share_%")
    - เรียก c["ชื่อคอลัมน์เดิม"] ได้ทุกกรณี และไม่มีเมธอดสาธารณะชื่อซ้ำกับชื่อคอลัมน์ทั่วไป
    """

    def __init__(self, df_or_cols):
        import polars as pl

        names, dtypes = _extract_columns_and_dtypes(df_or_cols)
        mapping: dict[str, str] = {}
        reverse_mapping: dict[str, str] = {}
        used: set[str] = set()

        for orig in names:
            attr = _sanitize_attr_name(orig, used)
            used.add(attr)
            nfkc = unicodedata.normalize("NFKC", attr)
            used.add(nfkc)
            mapping[attr] = orig
            reverse_mapping[orig] = attr
            expr = pl.col(orig)
            # ตั้งเป็น instance attribute จริงใน __dict__ เพื่อให้ Jedi / pylsp / Marimo autocomplete มองเห็นครบทุกคอลัมน์
            # และเก็บคีย์แบบ NFKC ด้วย เพราะ Python parser แปลง identifier ภาษาไทยที่มีสระอำ (ำ -> ํ+า) เป็น NFKC (PEP 3131)
            self.__dict__[attr] = expr
            if nfkc != attr:
                self.__dict__[nfkc] = expr

        self.__dict__["_columns"] = tuple(names)
        self.__dict__["_dtypes"] = dtypes
        self.__dict__["_mapping"] = mapping
        self.__dict__["_reverse_mapping"] = reverse_mapping

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> pl.Expr: ...

    def __getitem__(self, key: str) -> pl.Expr:
        import polars as pl

        mapping = self.__dict__["_mapping"]
        if key in self.__dict__["_reverse_mapping"]:
            return pl.col(key)
        if key in mapping:
            return pl.col(mapping[key])
        raise KeyError(f"ไม่พบคอลัมน์ '{key}' (คอลัมน์ที่มี: {list(self.__dict__['_columns'])})")

    def __contains__(self, key: object) -> bool:
        return key in self.__dict__["_reverse_mapping"] or key in self.__dict__["_mapping"]

    def __len__(self) -> int:
        return len(self.__dict__["_columns"])

    def __iter__(self) -> Iterator[pl.Expr]:
        import polars as pl

        for orig in self.__dict__["_columns"]:
            yield pl.col(orig)

    def __dir__(self) -> list[str]:
        return list(self.__dict__["_mapping"].keys())

    def _ipython_key_completions_(self) -> list[str]:
        return list(self.__dict__["_columns"])

    def __repr__(self) -> str:
        attrs = list(self.__dict__["_mapping"].keys())
        preview = ", ".join(attrs[:12])
        more = f", ... (+{len(attrs) - 12})" if len(attrs) > 12 else ""
        return f"ColumnNamespace({len(attrs)} cols: {preview}{more})"

    def _repr_html_(self) -> str:
        mapping = self.__dict__["_mapping"]
        dtypes = self.__dict__["_dtypes"]
        rows_html = []
        for attr, orig in mapping.items():
            dt = dtypes.get(orig, "")
            rows_html.append(
                "<tr>"
                f"<td style='padding:4px 10px;font-family:monospace;color:#38bdf8;'>c.{_html.escape(attr)}</td>"
                f"<td style='padding:4px 10px;font-family:monospace;'>{_html.escape(orig)}</td>"
                f"<td style='padding:4px 10px;font-family:monospace;opacity:0.8;'>{_html.escape(dt)}</td>"
                "</tr>"
            )
        body = "".join(rows_html)
        return (
            "<div style='max-height:320px;overflow:auto;border:1px solid #334155;border-radius:8px;'>"
            "<table style='width:100%;border-collapse:collapse;font-size:13px;'>"
            "<thead><tr style='border-bottom:1px solid #334155;text-align:left;'>"
            "<th style='padding:6px 10px;'>Autocomplete Attribute</th>"
            "<th style='padding:6px 10px;'>Original Column (pl.col)</th>"
            "<th style='padding:6px 10px;'>Dtype</th>"
            "</tr></thead>"
            f"<tbody>{body}</tbody>"
            "</table></div>"
        )


def cols(df) -> ColumnNamespace:
    """สร้างตัวช่วย Autocomplete ชื่อคอลัมน์สำหรับ Polars เช่น `c = etl.cols(df)` แล้วพิมพ์ `c.`"""
    return ColumnNamespace(df)


__all__ = [
    "ColumnNamespace",
    "cols",
    "MapView",
    "read_csv_encoded",
    "to_geodf",
    "plot_chart",
    "plot_map",
    "epi_prevalence",
    "epi_2x2",
    "epi_diagnostic",
    "plot_epicurve",
]
