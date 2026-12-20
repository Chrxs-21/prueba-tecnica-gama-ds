"""
Sprint 5 - Analisis de Inventario, Dias de Inventario (DOI) y Capital de Trabajo.

Proposito de negocio (Parte C + Aportes adicionales):
    1) Cruza la foto de cierre de inventario (inventario_cierre_nov2026.csv al 2026-11-30)
       con la Venta Promedio Diaria de Noviembre normalizada estrictamente por los
       dias realmente operados de cada sucursal (30d SSS, 20d S003, 15d S008).
    2) Calcula DOI = Stock Disponible / Venta Diaria en Unidades y Capital Inmovilizado
       a Costo = Stock Disponible * Costo Unitario USD, evitando errores de division
       por cero y aislando explicitamente el Stock Muerto (stock > 0 y venta_diaria == 0).
    3) Identifica:
       - Quiebres de Stock (stock_disponible == 0) y venta diaria en USD en riesgo.
       - Sobre-stock severo (DOI > 60 dias) + Stock Muerto y capital atrapado por tienda/SKU.
    4) [APORTES ADICIONALES]
       - Cobertura en dias del stock en transito y riesgo de quiebre inminente (0 < DOI < 7d).
       - Oportunidades de redistribucion interna entre sucursales (sobre-stock -> quiebre).
       - Control metodologico del sesgo de dividir por 30 dias calendario en S003 y S008.
    5) Exporta 2 graficos ejecutivos (PNG 300 DPI, paleta corporativa 2A) en
       salidas/graficos/.

Uso:
    python src/05_inventario_capital_trabajo.py
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sys

import duckdb
import matplotlib
import numpy as np
import pandas as pd

# Backend sin ventana interactiva para exportar PNGs a 300 DPI de forma reproducible
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker as mtick  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

# Evita que Matplotlib interprete pares de signos "$" como formulas LaTeX
plt.rcParams["text.parse_math"] = False


RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
CARPETA_DATOS = RAIZ_PROYECTO / "datos"
CARPETA_PROCESADOS = RAIZ_PROYECTO / "salidas" / "datos_procesados"
CARPETA_REPORTES = RAIZ_PROYECTO / "salidas" / "reportes"
CARPETA_GRAFICOS = RAIZ_PROYECTO / "salidas" / "graficos"
ARCHIVO_REPORTE = CARPETA_REPORTES / "05_inventario_capital_trabajo.txt"

# Paleta corporativa sobria oficial del proyecto (Paleta 2A)
PALETA: dict[str, str] = {
    "oct": "#8FA3BF",        # Azul acero suave (stock saludable / secundario)
    "nov": "#1B365D",        # Azul marino corporativo (principal)
    "pos": "#1F7A6F",        # Verde teal sobrio (saludable / optimo)
    "neg": "#C83737",        # Rojo terracota sobrio (quiebres / sobre-stock critico)
    "acento": "#D97706",     # Ambar sobrio (riesgo inminente / alerta media)
    "muerto": "#6B7280",     # Gris pizarra oscuro (stock muerto)
    "gris": "#5A6570",       # Texto secundario / notas
    "grid": "#E5E7EB",       # Lineas guia suaves
    "fondo_caja": "#F8FAFC", # Caja de resumen KPI
}


class ReporteTexto:
    """Acumula salida en consola y guarda copia UTF-8 en salidas/reportes/."""

    def __init__(self, ruta_salida: Path) -> None:
        self.ruta_salida = ruta_salida
        self.lineas: list[str] = []

    def escribir(self, texto: str = "") -> None:
        """Imprime de forma segura en consolas Windows y guarda la linea."""
        self.lineas.append(texto)
        try:
            print(texto)
        except UnicodeEncodeError:
            enc = sys.stdout.encoding or "utf-8"
            print(texto.encode(enc, errors="replace").decode(enc, errors="replace"))

    def titulo(self, texto: str) -> None:
        borde = "=" * 96
        self.escribir("")
        self.escribir(borde)
        self.escribir(texto)
        self.escribir(borde)

    def subtitulo(self, texto: str) -> None:
        self.escribir("")
        self.escribir(f"--- {texto} ---")

    def guardar(self) -> None:
        self.ruta_salida.parent.mkdir(parents=True, exist_ok=True)
        self.ruta_salida.write_text("\n".join(self.lineas) + "\n", encoding="utf-8")


def q_str(valor: str) -> str:
    """Escapa literales SQL con comillas simples."""
    return "'" + valor.replace("'", "''") + "'"


def fmt_es(valor: float, decimales: int = 2, signo: bool = False) -> str:
    """Formatea numeros al estilo ejecutivo en espanol (punto miles, coma decimal)."""
    fmt = f"{valor:+,.{decimales}f}" if signo else f"{valor:,.{decimales}f}"
    return fmt.replace(",", "_").replace(".", ",").replace("_", ".")


def formatear_tabla(columnas: list[str], filas: list[tuple], max_ancho: int = 30) -> str:
    """Renderiza una tabla alineada en texto plano."""
    if not columnas:
        return "(sin columnas)"
    if not filas:
        return "(0 filas)"

    matriz = []
    for fila in filas:
        fila_txt = []
        for celda in fila:
            txt = "NULL" if celda is None else str(celda)
            if len(txt) > max_ancho:
                txt = txt[: max_ancho - 3] + "..."
            fila_txt.append(txt)
        matriz.append(fila_txt)

    anchos = [len(c) for c in columnas]
    for fila_txt in matriz:
        for i, txt in enumerate(fila_txt):
            if len(txt) > anchos[i]:
                anchos[i] = len(txt)

    sep = "-+-".join("-" * a for a in anchos)
    enc = " | ".join(columnas[i].ljust(anchos[i]) for i in range(len(columnas)))
    cuerpo = [
        " | ".join(fila_txt[i].ljust(anchos[i]) for i in range(len(columnas)))
        for fila_txt in matriz
    ]
    return "\n".join([enc, sep, *cuerpo])


def resolver_columna(
    columnas_disponibles: set[str],
    candidatos: list[str],
    etiqueta: str,
) -> str:
    """Identifica el nombre real de una columna sin asumir variantes de escritura."""
    mapa_lower = {c.lower(): c for c in columnas_disponibles}
    for cand in candidatos:
        if cand.lower() in mapa_lower:
            return mapa_lower[cand.lower()]
    raise KeyError(
        f"No se encontro columna para '{etiqueta}'. "
        f"Candidatos={candidatos}; disponibles={sorted(columnas_disponibles)}"
    )


def conectar_y_cargar_tablas() -> duckdb.DuckDBPyConnection:
    """
    Carga ventas limpias, sucursales, maestro de productos activo y la foto de
    inventario (leyendo utf-8-sig para limpiar el BOM de forma garantizada).
    """
    ruta_v = CARPETA_PROCESADOS / "ventas_limpias.parquet"
    ruta_s = CARPETA_PROCESADOS / "sucursales_limpias.parquet"
    ruta_p = CARPETA_PROCESADOS / "productos_limpios.parquet"
    ruta_inv = CARPETA_DATOS / "inventario_cierre_nov2026.csv"

    for ruta in (ruta_v, ruta_s, ruta_inv):
        if not ruta.exists():
            raise FileNotFoundError(f"Archivo requerido no encontrado: {ruta}")

    df_inv = pd.read_csv(ruta_inv, encoding="utf-8-sig")
    df_inv.columns = [c.strip() for c in df_inv.columns]

    con = duckdb.connect(database=":memory:")
    con.register("inventario_raw", df_inv)
    con.execute(
        f"""
        CREATE VIEW ventas AS SELECT * FROM read_parquet({q_str(ruta_v.as_posix())});
        CREATE VIEW sucursales AS SELECT * FROM read_parquet({q_str(ruta_s.as_posix())});
        """
    )

    if ruta_p.exists():
        con.execute(f"CREATE VIEW productos_src AS SELECT * FROM read_parquet({q_str(ruta_p.as_posix())});")
    else:
        ruta_p_csv = CARPETA_DATOS / "maestro_productos.csv"
        df_p = pd.read_csv(ruta_p_csv, encoding="utf-8-sig")
        df_p.columns = [c.strip() for c in df_p.columns]
        con.register("productos_csv_raw", df_p)
        con.execute(
            """
            CREATE VIEW productos_src AS
            SELECT * FROM productos_csv_raw
            WHERE UPPER(TRIM(CAST(estado_registro AS VARCHAR))) = 'ACTIVO';
            """
        )

    cols_p = {r[0] for r in con.execute("DESCRIBE productos_src").fetchall()}
    col_nom = resolver_columna(cols_p, ["nombre_producto", "producto", "descripcion", "nombre_sku"], "nombre_producto")
    col_cat = resolver_columna(cols_p, ["categoria", "categoria_producto"], "categoria")
    col_um = resolver_columna(cols_p, ["unidad_medida", "unidad", "um"], "unidad_medida")
    col_costo = resolver_columna(cols_p, ["costo_unitario_usd", "costo_usd", "costo_unitario"], "costo_unitario_usd")

    con.execute(
        f"""
        CREATE VIEW productos AS
        SELECT
            TRIM(CAST(id_producto AS VARCHAR)) AS id_producto,
            TRIM(CAST({col_nom} AS VARCHAR)) AS nombre_producto,
            TRIM(CAST({col_cat} AS VARCHAR)) AS categoria,
            UPPER(TRIM(CAST({col_um} AS VARCHAR))) AS unidad_medida_prod,
            CAST({col_costo} AS DOUBLE) AS costo_unitario_usd
        FROM productos_src;

        CREATE VIEW inventario AS
        SELECT
            CAST(fecha_corte AS DATE) AS fecha_corte,
            TRIM(CAST(id_sucursal AS VARCHAR)) AS id_sucursal,
            TRIM(CAST(id_producto AS VARCHAR)) AS id_producto,
            CAST(stock_disponible AS DOUBLE) AS stock_disponible,
            CAST(stock_en_transito AS DOUBLE) AS stock_en_transito,
            UPPER(TRIM(CAST(unidad_medida AS VARCHAR))) AS unidad_medida_inv
        FROM inventario_raw;
        """
    )

    return con


def construir_base_inventario(
    con: duckdb.DuckDBPyConnection,
    reporte: ReporteTexto,
) -> pd.DataFrame:
    """
    Audita inventario_cierre_nov2026.csv y construye la tabla maestra SKU x Sucursal
    con DOI normalizado por dias operados reales, capital a costo y estado de salud.
    """
    reporte.titulo("AUDITORIA DE INVENTARIO (2026-11-30) Y CONSTRUCCION DE METRICAS DOI")

    aud = con.execute(
        """
        SELECT
            COUNT(*) AS total_filas,
            COUNT(DISTINCT id_sucursal || '|' || id_producto) AS llaves_unicas,
            COUNT(DISTINCT id_sucursal) AS sucursales,
            COUNT(DISTINCT id_producto) AS skus,
            MIN(fecha_corte) AS fecha_min,
            MAX(fecha_corte) AS fecha_max,
            SUM(CASE WHEN stock_disponible IS NULL OR stock_en_transito IS NULL THEN 1 ELSE 0 END) AS nulos_stock,
            SUM(CASE WHEN stock_disponible < 0 OR stock_en_transito < 0 THEN 1 ELSE 0 END) AS negativos_stock
        FROM inventario
        """
    ).fetchone()

    assert aud[0] == aud[1], f"Llaves duplicadas en inventario: {aud[0]} vs {aud[1]}"
    assert aud[6] == 0, f"Existen {aud[6]} nulos en columnas de stock"
    assert aud[7] == 0, f"Existen {aud[7]} valores negativos en stock"

    mismatch_um = con.execute(
        """
        SELECT COUNT(*)
        FROM inventario i
        JOIN productos p ON i.id_producto = p.id_producto
        WHERE i.unidad_medida_inv <> p.unidad_medida_prod
        """
    ).fetchone()[0]
    assert mismatch_um == 0, f"Inconsistencia de unidad de medida en {mismatch_um} filas"

    huerfanos_vta = con.execute(
        """
        SELECT COUNT(*)
        FROM (SELECT DISTINCT id_sucursal, id_producto FROM ventas WHERE mes = '2026-11') v
        LEFT JOIN inventario i USING (id_sucursal, id_producto)
        WHERE i.id_producto IS NULL
        """
    ).fetchone()[0]
    assert huerfanos_vta == 0, f"{huerfanos_vta} pares SKU-Sucursal vendidos en Nov no estan en inventario"

    reporte.escribir(
        f"Filas: {aud[0]} | Llaves unicas (sucursal x SKU): {aud[1]} ({aud[2]} tiendas x {aud[3]} SKUs) | "
        f"Fecha corte: {aud[4]} | Nulos: {aud[6]} | Negativos: {aud[7]} | Discrepancias UM: {mismatch_um}"
    )

    df_inv = con.execute(
        """
        WITH dias_nov AS (
            SELECT
                id_sucursal,
                COUNT(DISTINCT fecha) AS dias_op_nov
            FROM ventas
            WHERE mes = '2026-11'
            GROUP BY 1
        ),
        vta_nov AS (
            SELECT
                id_sucursal,
                id_producto,
                SUM(cantidad) AS cant_nov,
                SUM(monto_sin_iva_usd) AS vta_nov_usd,
                SUM(margen_bruto_usd) AS mgn_nov_usd,
                COUNT(DISTINCT fecha) AS dias_con_vta_sku
            FROM ventas
            WHERE mes = '2026-11'
            GROUP BY 1, 2
        ),
        vta_oct AS (
            SELECT
                id_sucursal,
                id_producto,
                SUM(cantidad) AS cant_oct,
                SUM(monto_sin_iva_usd) AS vta_oct_usd
            FROM ventas
            WHERE mes = '2026-10'
            GROUP BY 1, 2
        ),
        base AS (
            SELECT
                i.fecha_corte,
                i.id_sucursal,
                REPLACE(s.nombre_sucursal, 'Sucursal ', '') AS nombre_corto,
                s.formato,
                s.zona,
                i.id_producto,
                p.nombre_producto,
                p.categoria,
                i.unidad_medida_inv AS um,
                p.costo_unitario_usd,
                d.dias_op_nov,
                i.stock_disponible,
                i.stock_en_transito,
                COALESCE(vn.cant_nov, 0.0) AS cant_nov,
                COALESCE(vn.vta_nov_usd, 0.0) AS vta_nov_usd,
                COALESCE(vn.mgn_nov_usd, 0.0) AS mgn_nov_usd,
                COALESCE(vn.dias_con_vta_sku, 0) AS dias_con_vta_sku,
                COALESCE(vo.cant_oct, 0.0) AS cant_oct,
                COALESCE(vo.vta_oct_usd, 0.0) AS vta_oct_usd,
                COALESCE(vn.cant_nov, 0.0) / d.dias_op_nov AS vta_dia_unid,
                COALESCE(vn.vta_nov_usd, 0.0) / d.dias_op_nov AS vta_dia_usd,
                COALESCE(vn.mgn_nov_usd, 0.0) / d.dias_op_nov AS mgn_dia_usd,
                i.stock_disponible * p.costo_unitario_usd AS capital_disp_usd,
                i.stock_en_transito * p.costo_unitario_usd AS capital_trans_usd
            FROM inventario i
            JOIN sucursales s ON i.id_sucursal = s.id_sucursal
            JOIN productos p ON i.id_producto = p.id_producto
            JOIN dias_nov d ON i.id_sucursal = d.id_sucursal
            LEFT JOIN vta_nov vn ON i.id_sucursal = vn.id_sucursal AND i.id_producto = vn.id_producto
            LEFT JOIN vta_oct vo ON i.id_sucursal = vo.id_sucursal AND i.id_producto = vo.id_producto
        )
        SELECT
            *,
            CASE WHEN vta_dia_unid > 0 THEN stock_disponible / vta_dia_unid ELSE NULL END AS doi_disp,
            CASE WHEN vta_dia_unid > 0 THEN stock_en_transito / vta_dia_unid ELSE NULL END AS cob_trans_dias,
            CASE WHEN vta_dia_unid > 0 THEN (stock_disponible + stock_en_transito) / vta_dia_unid ELSE NULL END AS doi_con_trans,
            CASE WHEN cant_nov > 0 THEN stock_disponible / (cant_nov / 30.0) ELSE NULL END AS doi_ingenuo_30d,
            CASE
                WHEN stock_disponible > 0 AND vta_dia_unid = 0 THEN capital_disp_usd
                WHEN vta_dia_unid > 0 AND (stock_disponible / vta_dia_unid) > 60.0
                    THEN GREATEST(stock_disponible - (30.0 * vta_dia_unid), 0.0) * costo_unitario_usd
                ELSE 0.0
            END AS capital_excedente_30d_usd,
            CASE
                WHEN stock_disponible = 0 THEN 'QUIEBRE (Stock = 0)'
                WHEN stock_disponible > 0 AND vta_dia_unid = 0 THEN 'STOCK_MUERTO (Venta = 0)'
                WHEN (stock_disponible / vta_dia_unid) < 7.0 THEN 'RIESGO_INMINENTE (<7d)'
                WHEN (stock_disponible / vta_dia_unid) <= 60.0 THEN 'SALUDABLE (7-60d)'
                ELSE 'SOBRE_STOCK (>60d)'
            END AS estado_stock
        FROM base
        ORDER BY id_sucursal, id_producto
        """
    ).df()

    assert len(df_inv) == 320, f"Se esperaban 320 registros y salieron {len(df_inv)}"
    assert abs(float(df_inv["capital_disp_usd"].sum()) - float((df_inv["stock_disponible"] * df_inv["costo_unitario_usd"]).sum())) < 0.01

    return df_inv


def generar_tablas_diagnostico(
    df: pd.DataFrame,
    reporte: ReporteTexto,
) -> dict[str, pd.DataFrame]:
    """Calcula e imprime las tablas ejecutivas de Parte C y los aportes adicionales."""
    tot_cap = float(df["capital_disp_usd"].sum())
    tot_trans = float(df["capital_trans_usd"].sum())
    tot_vta_dia = float(df["vta_dia_usd"].sum())

    orden_estados = [
        "QUIEBRE (Stock = 0)",
        "RIESGO_INMINENTE (<7d)",
        "SALUDABLE (7-60d)",
        "SOBRE_STOCK (>60d)",
        "STOCK_MUERTO (Venta = 0)",
    ]
    reporte.subtitulo("Tabla 1: Salud Global del Inventario al 2026-11-30 (320 pares SKU x Sucursal)")
    filas_t1 = []
    for est in orden_estados:
        sub = df[df["estado_stock"] == est]
        cap = float(sub["capital_disp_usd"].sum())
        cap_tr = float(sub["capital_trans_usd"].sum())
        vta_d = float(sub["vta_dia_usd"].sum())
        doi_med = sub["doi_disp"].median()
        doi_txt = "N/A" if pd.isna(doi_med) else f"{doi_med:.1f}d"
        filas_t1.append((
            est,
            f"{len(sub)}",
            f"{len(sub) / len(df) * 100:.1f}%",
            f"${cap:,.2f}",
            f"{cap / tot_cap * 100:.1f}%",
            f"${cap_tr:,.2f}",
            f"${vta_d:,.2f}",
            doi_txt,
        ))
    filas_t1.append((
        "TOTAL CADENA",
        f"{len(df)}",
        "100.0%",
        f"${tot_cap:,.2f}",
        "100.0%",
        f"${tot_trans:,.2f}",
        f"${tot_vta_dia:,.2f}",
        f"{df['doi_disp'].median():.1f}d",
    ))
    reporte.escribir(
        formatear_tabla(
            ["estado_stock", "pares", "%pares", "cap_disp$", "%cap", "cap_trans$", "vta_dia$", "doi_med"],
            filas_t1,
            max_ancho=26,
        )
    )

    reporte.subtitulo("Tabla 2: Capital Inmovilizado, Quiebres y Sobre-stock por Sucursal")
    res_suc = []
    for (id_s, nom_s, fmt_s, dias_s), g in df.groupby(["id_sucursal", "nombre_corto", "formato", "dias_op_nov"]):
        q = g[g["estado_stock"] == "QUIEBRE (Stock = 0)"]
        r = g[g["estado_stock"] == "RIESGO_INMINENTE (<7d)"]
        ss = g[g["estado_stock"] == "SOBRE_STOCK (>60d)"]
        sm = g[g["estado_stock"] == "STOCK_MUERTO (Venta = 0)"]
        cap_tot = float(g["capital_disp_usd"].sum())
        cap_ss = float(ss["capital_disp_usd"].sum())
        cap_sm = float(sm["capital_disp_usd"].sum())
        cap_atrap = cap_ss + cap_sm
        res_suc.append({
            "id_sucursal": id_s,
            "sucursal": nom_s,
            "formato": fmt_s,
            "dias_op": int(dias_s),
            "cap_tot": cap_tot,
            "cap_salud": float(g[g["estado_stock"] == "SALUDABLE (7-60d)"]["capital_disp_usd"].sum()),
            "cap_riesgo": float(r["capital_disp_usd"].sum()),
            "cap_ss": cap_ss,
            "cap_sm": cap_sm,
            "cap_atrap": cap_atrap,
            "pct_atrap": cap_atrap / cap_tot * 100.0 if cap_tot > 0 else 0.0,
            "n_quiebres": len(q),
            "vta_riesgo_quiebre": float(q["vta_dia_usd"].sum()),
            "n_riesgo7": len(r),
            "vta_riesgo_7d": float(r["vta_dia_usd"].sum()),
            "n_ss": len(ss),
            "n_sm": len(sm),
        })
    df_suc_res = pd.DataFrame(res_suc).sort_values("id_sucursal").reset_index(drop=True)
    filas_t2 = [
        (
            r["id_sucursal"],
            r["sucursal"],
            f"{r['dias_op']}d",
            f"${r['cap_tot']:,.0f}",
            f"{r['n_quiebres']} (${r['vta_riesgo_quiebre']:,.0f}/d)",
            f"{r['n_riesgo7']} (${r['vta_riesgo_7d']:,.0f}/d)",
            f"{r['n_ss']}+{r['n_sm']}",
            f"${r['cap_atrap']:,.0f} ({r['pct_atrap']:.1f}%)",
        )
        for _, r in df_suc_res.iterrows()
    ]
    reporte.escribir(
        formatear_tabla(
            ["id", "sucursal", "d_op", "cap_tot$", "quiebres(vta/d)", "riesgo<7d(vta/d)", "ss+sm", "cap_atrap(%tda)"],
            filas_t2,
            max_ancho=24,
        )
    )

    reporte.subtitulo("Tabla 3: Capital Inmovilizado, Quiebres y Sobre-stock por Categoria")
    res_cat = []
    for cat, g in df.groupby("categoria"):
        q = g[g["estado_stock"] == "QUIEBRE (Stock = 0)"]
        r = g[g["estado_stock"] == "RIESGO_INMINENTE (<7d)"]
        ss = g[g["estado_stock"] == "SOBRE_STOCK (>60d)"]
        sm = g[g["estado_stock"] == "STOCK_MUERTO (Venta = 0)"]
        cap_tot = float(g["capital_disp_usd"].sum())
        cap_atrap = float(ss["capital_disp_usd"].sum() + sm["capital_disp_usd"].sum())
        costo_dia = float((g["vta_dia_unid"] * g["costo_unitario_usd"]).sum())
        doi_pond_costo = cap_tot / costo_dia if costo_dia > 0 else np.nan
        res_cat.append({
            "categoria": cat,
            "cap_tot": cap_tot,
            "doi_pond": doi_pond_costo,
            "n_quiebres": len(q),
            "vta_riesgo_quiebre": float(q["vta_dia_usd"].sum()),
            "n_riesgo7": len(r),
            "vta_riesgo_7d": float(r["vta_dia_usd"].sum()),
            "n_ss": len(ss),
            "n_sm": len(sm),
            "cap_atrap": cap_atrap,
            "pct_atrap": cap_atrap / cap_tot * 100.0 if cap_tot > 0 else 0.0,
        })
    df_cat_res = pd.DataFrame(res_cat).sort_values("cap_atrap", ascending=False).reset_index(drop=True)
    filas_t3 = [
        (
            r["categoria"],
            f"${r['cap_tot']:,.0f}",
            f"{r['doi_pond']:.1f}d",
            f"{r['n_quiebres']} (${r['vta_riesgo_quiebre']:,.0f}/d)",
            f"{r['n_riesgo7']} (${r['vta_riesgo_7d']:,.0f}/d)",
            f"{r['n_ss']}+{r['n_sm']}",
            f"${r['cap_atrap']:,.0f} ({r['pct_atrap']:.1f}%)",
        )
        for _, r in df_cat_res.iterrows()
    ]
    reporte.escribir(
        formatear_tabla(
            ["categoria", "cap_tot$", "doi_pond", "quiebres(vta/d)", "riesgo<7d(vta/d)", "ss+sm", "cap_atrap(%cat)"],
            filas_t3,
            max_ancho=24,
        )
    )

    reporte.titulo("PARTE C.1: QUIEBRES DE STOCK (stock_disponible == 0) Y VENTA DIARIA EN RIESGO")
    df_quiebres = df[df["estado_stock"] == "QUIEBRE (Stock = 0)"].sort_values(
        "vta_dia_usd", ascending=False
    ).reset_index(drop=True)

    vta_q_tot = float(df_quiebres["vta_dia_usd"].sum())
    mgn_q_tot = float(df_quiebres["mgn_dia_usd"].sum())
    q_sin_trans = df_quiebres[df_quiebres["stock_en_transito"] <= 0]
    reporte.escribir(
        f"Total pares SKU-Sucursal en quiebre: {len(df_quiebres)} | "
        f"Venta diaria en riesgo: ${vta_q_tot:,.2f}/dia (Margen en riesgo: ${mgn_q_tot:,.2f}/dia) | "
        f"Sin pedido en transito: {len(q_sin_trans)} (${q_sin_trans['vta_dia_usd'].sum():,.2f}/dia)"
    )
    reporte.escribir(
        f"Impacto si el retraso dura 7 dias: ${vta_q_tot * 7:,.2f} en venta perdida "
        f"(${mgn_q_tot * 7:,.2f} en margen bruto)."
    )

    reporte.subtitulo("Tabla 4: Listado de Quiebres de Stock (ordenado por Venta Diaria en Riesgo USD/dia)")
    filas_t4 = []
    for _, r in df_quiebres.head(30).iterrows():
        cob_tr = "SIN TRANS." if r["stock_en_transito"] <= 0 else (
            f"{r['cob_trans_dias']:.1f}d" if pd.notna(r["cob_trans_dias"]) else "N/A"
        )
        filas_t4.append((
            r["id_sucursal"],
            r["nombre_corto"],
            r["id_producto"],
            r["nombre_producto"],
            r["categoria"],
            f"{r['vta_dia_unid']:.1f} {r['um']}",
            f"${r['vta_dia_usd']:,.2f}",
            f"{r['stock_en_transito']:.1f}",
            cob_tr,
        ))
    reporte.escribir(
        formatear_tabla(
            ["suc", "nombre_suc", "sku", "producto", "categoria", "vta/d_u", "vta/d$", "transito", "cob_tr"],
            filas_t4,
            max_ancho=24,
        )
    )

    reporte.titulo("PARTE C.2: SOBRE-STOCK SEVERO (DOI > 60 DIAS) Y STOCK MUERTO")
    df_muerto = df[df["estado_stock"] == "STOCK_MUERTO (Venta = 0)"].sort_values(
        "capital_disp_usd", ascending=False
    ).reset_index(drop=True)
    df_sobre = df[df["estado_stock"] == "SOBRE_STOCK (>60d)"].sort_values(
        "capital_disp_usd", ascending=False
    ).reset_index(drop=True)

    cap_muerto = float(df_muerto["capital_disp_usd"].sum())
    cap_sobre = float(df_sobre["capital_disp_usd"].sum())
    cap_exced = float(df_sobre["capital_excedente_30d_usd"].sum() + cap_muerto)
    reporte.escribir(
        f"Sobre-stock (DOI > 60d): {len(df_sobre)} pares | Capital inmovilizado: ${cap_sobre:,.2f} "
        f"({cap_sobre / tot_cap * 100:.1f}% del capital total)"
    )
    reporte.escribir(
        f"Stock Muerto (Stock > 0, Venta Nov = 0): {len(df_muerto)} pares | Capital inmovilizado: ${cap_muerto:,.2f} "
        f"({cap_muerto / tot_cap * 100:.1f}% del capital total)"
    )
    reporte.escribir(
        f"Total capital atrapado (>60d + Muerto): ${cap_sobre + cap_muerto:,.2f} "
        f"({(cap_sobre + cap_muerto) / tot_cap * 100:.1f}% del total) | "
        f"Capital liberable llevando stock a techo de 30 dias (y liquidando muerto): ${cap_exced:,.2f}"
    )

    reporte.subtitulo("Tabla 5A: Detalle completo de Stock Muerto (Stock > 0 y Venta Noviembre = 0)")
    if len(df_muerto) == 0:
        reporte.escribir("No se encontraron registros con Stock Muerto (todos los SKUs con stock tuvieron venta en Nov).")
    else:
        filas_5a = [
            (
                r["id_sucursal"],
                r["nombre_corto"],
                r["id_producto"],
                r["nombre_producto"],
                r["categoria"],
                f"{r['stock_disponible']:.1f} {r['um']}",
                f"${r['costo_unitario_usd']:.2f}",
                f"${r['capital_disp_usd']:,.2f}",
                f"{r['cant_oct']:.1f}",
            )
            for _, r in df_muerto.head(25).iterrows()
        ]
        reporte.escribir(
            formatear_tabla(
                ["suc", "nombre_suc", "sku", "producto", "categoria", "stock", "costo$", "cap_atrap$", "vta_oct_u"],
                filas_5a,
                max_ancho=24,
            )
        )

    reporte.subtitulo("Tabla 5B: Top 25 combinaciones en Sobre-stock Severo (DOI > 60d, ordenado por Capital $)")
    filas_5b = [
        (
            r["id_sucursal"],
            r["nombre_corto"],
            r["id_producto"],
            r["nombre_producto"],
            r["categoria"],
            f"{r['stock_disponible']:.1f} {r['um']}",
            f"{r['vta_dia_unid']:.2f}",
            f"{r['doi_disp']:.0f}d",
            f"${r['capital_disp_usd']:,.2f}",
            f"${r['capital_excedente_30d_usd']:,.2f}",
        )
        for _, r in df_sobre.head(25).iterrows()
    ]
    reporte.escribir(
        formatear_tabla(
            ["suc", "nombre_suc", "sku", "producto", "categoria", "stock", "vta/d_u", "doi", "cap_disp$", "exced_30d$"],
            filas_5b,
            max_ancho=22,
        )
    )

    reporte.titulo("[APORTE ADICIONAL] RIESGO DE QUIEBRE INMINENTE (0 < DOI < 7d) Y REDISTRIBUCION INTERNA")
    df_riesgo7 = df[df["estado_stock"] == "RIESGO_INMINENTE (<7d)"].sort_values(
        "vta_dia_usd", ascending=False
    ).reset_index(drop=True)
    reporte.subtitulo(
        f"Tabla 6: Pares en Riesgo Inminente (0 < DOI < 7d) — Total: {len(df_riesgo7)} | "
        f"Vta diaria: ${df_riesgo7['vta_dia_usd'].sum():,.2f}/dia"
    )
    if len(df_riesgo7) == 0:
        reporte.escribir("No hay pares en el rango 0 < DOI < 7 dias.")
    else:
        filas_6 = [
            (
                r["id_sucursal"],
                r["nombre_corto"],
                r["id_producto"],
                r["nombre_producto"],
                f"{r['stock_disponible']:.1f} {r['um']}",
                f"{r['doi_disp']:.1f}d",
                f"${r['vta_dia_usd']:,.2f}",
                f"{r['stock_en_transito']:.1f}",
                f"{r['doi_con_trans']:.1f}d" if pd.notna(r["doi_con_trans"]) else "N/A",
            )
            for _, r in df_riesgo7.head(20).iterrows()
        ]
        reporte.escribir(
            formatear_tabla(
                ["suc", "nombre_suc", "sku", "producto", "stock", "doi", "vta/d$", "transito", "doi+tr"],
                filas_6,
                max_ancho=24,
            )
        )

    reporte.subtitulo("Tabla 7: Oportunidades de Transferencia Interna entre Sucursales (mismo SKU)")
    necesitados = df[df["estado_stock"].isin(["QUIEBRE (Stock = 0)", "RIESGO_INMINENTE (<7d)"])].copy()
    excedentes = df[df["estado_stock"].isin(["SOBRE_STOCK (>60d)", "STOCK_MUERTO (Venta = 0)"])].copy()
    excedentes["unid_cedibles"] = np.where(
        excedentes["vta_dia_unid"] == 0,
        excedentes["stock_disponible"],
        np.maximum(excedentes["stock_disponible"] - 30.0 * excedentes["vta_dia_unid"], 0.0),
    )
    excedentes = excedentes[excedentes["unid_cedibles"] > 0]

    skus_match = sorted(set(necesitados["id_producto"]).intersection(set(excedentes["id_producto"])))
    filas_7 = []
    vta_rescatable = 0.0
    cap_movilizable = 0.0
    for sku in skus_match:
        nec_s = necesitados[necesitados["id_producto"] == sku].sort_values("vta_dia_usd", ascending=False)
        exc_s = excedentes[excedentes["id_producto"] == sku].sort_values("unid_cedibles", ascending=False)
        prod_nom = str(nec_s.iloc[0]["nombre_producto"])
        um_s = str(nec_s.iloc[0]["um"])
        costo_s = float(nec_s.iloc[0]["costo_unitario_usd"])
        dest_txt = ", ".join(
            f"{r['id_sucursal']}({'0d' if r['stock_disponible'] == 0 else f'{r['doi_disp']:.0f}d'})"
            for _, r in nec_s.iterrows()
        )
        orig_txt = ", ".join(
            f"{r['id_sucursal']}({'M' if pd.isna(r['doi_disp']) else f'{r['doi_disp']:.0f}d'})"
            for _, r in exc_s.iterrows()
        )
        demanda_15d_dest = float(np.maximum(15.0 * nec_s["vta_dia_unid"] - nec_s["stock_disponible"], 0.0).sum())
        oferta_cedible = float(exc_s["unid_cedibles"].sum())
        unid_transfer = min(demanda_15d_dest, oferta_cedible)
        cap_tr_sku = unid_transfer * costo_s
        vta_d_sku = float(nec_s["vta_dia_usd"].sum())
        vta_rescatable += vta_d_sku
        cap_movilizable += cap_tr_sku
        filas_7.append((
            sku,
            prod_nom,
            dest_txt,
            orig_txt,
            f"{unid_transfer:.1f} {um_s}",
            f"${cap_tr_sku:,.2f}",
            f"${vta_d_sku:,.2f}/d",
        ))
    if not filas_7:
        reporte.escribir("No hay coincidencia directa de SKUs entre sucursales en quiebre/<7d y en sobre-stock.")
    else:
        reporte.escribir(
            f"SKUs con match directo de redistribucion interna: {len(filas_7)} | "
            f"Capital reasignable (cobertura 15d en destino): ${cap_movilizable:,.2f} | "
            f"Venta diaria protegida en destinos: ${vta_rescatable:,.2f}/dia"
        )
        reporte.escribir(
            formatear_tabla(
                ["sku", "producto", "destinos(doi)", "origenes(doi)", "unid_transf", "cap_mov$", "vta_prot"],
                filas_7,
                max_ancho=24,
            )
        )

    reporte.subtitulo("Tabla 8: Control Metodologico - Impacto de normalizar por dias operados reales (S003 y S008)")
    filas_8 = []
    for suc_id in ("S003", "S008"):
        g = df[df["id_sucursal"] == suc_id]
        dias_r = int(g["dias_op_nov"].iloc[0])
        ss_real = int((g["doi_disp"] > 60.0).sum())
        ss_ingenuo = int((g["doi_ingenuo_30d"] > 60.0).sum())
        cap_ss_real = float(g[g["doi_disp"] > 60.0]["capital_disp_usd"].sum())
        cap_ss_ing = float(g[g["doi_ingenuo_30d"] > 60.0]["capital_disp_usd"].sum())
        filas_8.append((
            suc_id,
            str(g["nombre_corto"].iloc[0]),
            f"{dias_r}d vs 30d",
            f"{g['doi_disp'].median():.1f}d",
            f"{g['doi_ingenuo_30d'].median():.1f}d",
            f"{ss_real} -> {ss_ingenuo} (+{ss_ingenuo - ss_real} falsos)",
            f"${cap_ss_real:,.0f} -> ${cap_ss_ing:,.0f}",
        ))
    reporte.escribir(
        formatear_tabla(
            ["id", "sucursal", "denominador", "doi_med_real", "doi_med_30d", "pares_>60d(real->30d)", "cap_>60d(real->30d)"],
            filas_8,
            max_ancho=26,
        )
    )

    return {
        "suc_res": df_suc_res,
        "cat_res": df_cat_res,
        "quiebres": df_quiebres,
        "sobre": df_sobre,
        "muerto": df_muerto,
        "riesgo7": df_riesgo7,
    }


def aplicar_estilo_base(ax: plt.Axes, eje_grid: str = "x") -> None:
    """Aplica estetica sobria de junta directiva consistente con los Sprints 3 y 4."""
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#CBD5E1")
    ax.spines["bottom"].set_color("#CBD5E1")
    ax.grid(axis=eje_grid, linestyle="--", linewidth=0.6, color=PALETA["grid"], alpha=0.9)
    ax.set_axisbelow(True)
    ax.tick_params(colors="#1F2937", labelsize=9.0)


def graficar_quiebres_y_riesgo(
    df_suc_res: pd.DataFrame,
    df_quiebres: pd.DataFrame,
    ruta_salida: Path,
) -> None:
    """Grafico 7: Venta diaria en riesgo por sucursal y detalle de los quiebres activos."""
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.8, 6.6), facecolor="white", gridspec_kw={"width_ratios": [1.05, 1.05]}
    )

    df_s = df_suc_res.copy()
    df_s["vta_riesgo_tot"] = df_s["vta_riesgo_quiebre"] + df_s["vta_riesgo_7d"]
    df_s = df_s.sort_values(["vta_riesgo_tot", "id_sucursal"], ascending=[False, True]).reset_index(drop=True)

    aplicar_estilo_base(ax1, eje_grid="x")
    y1 = np.arange(len(df_s))
    v_q = df_s["vta_riesgo_quiebre"].to_numpy(dtype=float)
    v_r = df_s["vta_riesgo_7d"].to_numpy(dtype=float)

    ax1.barh(y1, v_q, height=0.58, color=PALETA["neg"], label="Quiebre actual (Stock = 0)")
    hay_riesgo7 = float(v_r.sum()) > 0
    if hay_riesgo7:
        ax1.barh(y1, v_r, left=v_q, height=0.58, color=PALETA["acento"], label="Riesgo inminente (<7d)")

    max1 = max(float((v_q + v_r).max()), 10.0)
    for idx, r in df_s.iterrows():
        tot_s = float(r["vta_riesgo_tot"])
        if tot_s > 0:
            etq = (
                f"${fmt_es(tot_s, 0)}/d ({int(r['n_quiebres'])}Q / {int(r['n_riesgo7'])}R)"
                if hay_riesgo7
                else f"${fmt_es(tot_s, 0)}/d ({int(r['n_quiebres'])} SKUs)"
            )
            ax1.text(tot_s + max1 * 0.025, idx, etq, va="center", ha="left", fontsize=8.4, fontweight="bold", color=PALETA["neg"])
        else:
            ax1.text(max1 * 0.025, idx, "$0/d (Sin quiebres)", va="center", ha="left", fontsize=8.1, color=PALETA["pos"])

    ax1.set_yticks(y1)
    ax1.set_yticklabels([f"{r['id_sucursal']} · {r['sucursal']}" for _, r in df_s.iterrows()], fontsize=8.8)
    ax1.invert_yaxis()
    ax1.set_xlim(0, max1 * 1.70)
    ax1.xaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"${fmt_es(v, 0)}"))
    ax1.set_xlabel("Venta Diaria en Riesgo (USD / dia operado)", fontsize=9.0, color="#374151")
    ax1.set_title("Exposicion por Sucursal (Quiebre Actual)", fontsize=10.0, fontweight="bold", color="#111827", pad=26)
    ax1.legend(loc="lower left", bbox_to_anchor=(0.0, 1.01), frameon=False, fontsize=8.3, ncol=2)

    aplicar_estilo_base(ax2, eje_grid="x")
    top_q = df_quiebres.head(10).reset_index(drop=True)
    if len(top_q) == 0:
        ax2.text(0.5, 0.5, "Sin quiebres de stock al 30-nov-2026", ha="center", va="center", fontsize=10)
        ax2.set_axis_off()
    else:
        y2 = np.arange(len(top_q))
        vals2 = top_q["vta_dia_usd"].to_numpy(dtype=float)
        colores2 = [PALETA["neg"] if tr <= 0 else PALETA["nov"] for tr in top_q["stock_en_transito"]]
        ax2.barh(y2, vals2, height=0.56, color=colores2)
        max2 = max(float(vals2.max()), 5.0)
        for idx, r in top_q.iterrows():
            if r["stock_en_transito"] <= 0:
                tr_txt = "SIN TRANSITO"
                c_txt = PALETA["neg"]
            else:
                tr_txt = f"Tr: {fmt_es(float(r['cob_trans_dias']), 0)}d" if pd.notna(r["cob_trans_dias"]) else "Tr>0"
                c_txt = "#1F2937"
            ax2.text(
                vals2[idx] + max2 * 0.025,
                idx,
                f"${fmt_es(vals2[idx], 1)}/d ({tr_txt})",
                va="center",
                ha="left",
                fontsize=8.4,
                fontweight="bold",
                color=c_txt,
            )
        etqs_q = [f"{r['id_sucursal']} · {r['id_producto']}\n{r['nombre_producto']}" for _, r in top_q.iterrows()]
        ax2.set_yticks(y2)
        ax2.set_yticklabels(etqs_q, fontsize=8.3)
        ax2.invert_yaxis()
        ax2.set_xlim(0, max2 * 1.62)
        ax2.xaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"${fmt_es(v, 0)}"))
        ax2.set_xlabel("Venta Diaria en Riesgo en Quiebre Actual (USD / dia)", fontsize=9.0, color="#374151")
        tit_q = (
            f"Los {len(top_q)} Quiebres Actuales (Stock = 0)"
            if len(df_quiebres) <= 10
            else "Top 10 Quiebres Actuales (Stock = 0)"
        )
        ax2.set_title(tit_q, fontsize=10.0, fontweight="bold", color="#111827", pad=26)

        handles_r = [Patch(facecolor=PALETA["nov"], label="Con pedido en transito (~14d)")]
        if (top_q["stock_en_transito"] <= 0).any():
            handles_r.insert(0, Patch(facecolor=PALETA["neg"], label="Sin pedido en transito"))
        ax2.legend(handles=handles_r, loc="lower left", bbox_to_anchor=(0.0, 1.01), frameon=False, fontsize=8.3, ncol=2)

    tot_q_usd = float(df_quiebres["vta_dia_usd"].sum())
    n_q = len(df_quiebres)
    fig.suptitle(
        f"{n_q} quiebres en Bebidas (S001 y S004) ponen en riesgo ${fmt_es(tot_q_usd, 0)}/dia (${fmt_es(tot_q_usd * 7, 0)} por semana de retraso)",
        x=0.04,
        y=0.97,
        ha="left",
        fontsize=11.4,
        fontweight="bold",
        color="#111827",
    )
    fig.text(
        0.04,
        0.916,
        "Venta diaria en riesgo por Quiebre de Stock (Stock = 0) y cobertura de pedidos en transito — Corte 30-Nov-2026 (0 alertas <7d)",
        fontsize=9.3,
        color=PALETA["gris"],
    )
    fig.text(
        0.04,
        0.015,
        "Fuente: inventario_cierre_nov2026.csv + ventas_limpias.parquet | Rotacion normalizada por dias operados reales (S003: 20d, S008: 15d).",
        fontsize=7.9,
        color=PALETA["gris"],
    )

    plt.subplots_adjust(left=0.16, right=0.97, top=0.78, bottom=0.14, wspace=0.52)
    fig.savefig(ruta_salida, dpi=300)
    plt.close(fig)


def graficar_sobrestock_y_capital(
    df_inv: pd.DataFrame,
    df_suc_res: pd.DataFrame,
    ruta_salida: Path,
) -> None:
    """Grafico 8: Capital de trabajo por sucursal (Saludable vs Sobre-stock) y focos atrapados."""
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.8, 6.6), facecolor="white", gridspec_kw={"width_ratios": [1.05, 1.05]}
    )

    # --- Panel Izquierdo: Capital de Trabajo a Costo por Sucursal ---
    df_s = df_suc_res.sort_values(["cap_atrap", "cap_tot"], ascending=[False, False]).reset_index(drop=True)
    aplicar_estilo_base(ax1, eje_grid="x")
    y1 = np.arange(len(df_s))

    c_ok = (df_s["cap_salud"] + df_s["cap_riesgo"]).to_numpy(dtype=float)
    c_ss = df_s["cap_ss"].to_numpy(dtype=float)
    c_sm = df_s["cap_sm"].to_numpy(dtype=float)

    ax1.barh(y1, c_ok, height=0.58, color=PALETA["oct"], label="Saludable (7-60d)")
    ax1.barh(y1, c_ss, left=c_ok, height=0.58, color=PALETA["neg"], label="Sobre-stock (>60d)")
    if float(c_sm.sum()) > 0:
        ax1.barh(y1, c_sm, left=c_ok + c_ss, height=0.58, color=PALETA["muerto"], label="Stock Muerto")

    max1 = max(float((c_ok + c_ss + c_sm).max()), 100.0)
    for idx, r in df_s.iterrows():
        tot_s = float(r["cap_tot"])
        if float(r["cap_atrap"]) > 0:
            etq = f"${fmt_es(tot_s, 0)} ({fmt_es(float(r['pct_atrap']), 0)}% atrap.)"
            peso = "bold"
            color_t = PALETA["neg"]
        else:
            etq = f"${fmt_es(tot_s, 0)}"
            peso = "normal"
            color_t = "#374151"
        ax1.text(
            tot_s + max1 * 0.025,
            idx,
            etq,
            va="center",
            ha="left",
            fontsize=8.4,
            fontweight=peso,
            color=color_t,
        )

    ax1.set_yticks(y1)
    ax1.set_yticklabels([f"{r['id_sucursal']} · {r['sucursal']}" for _, r in df_s.iterrows()], fontsize=8.8)
    ax1.invert_yaxis()
    ax1.set_xlim(0, max1 * 1.72)
    ax1.xaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"${fmt_es(v / 1000, 1)}k"))
    ax1.set_xlabel("Capital en Inventario a Costo (USD)", fontsize=9.0, color="#374151")
    ax1.set_title("Capital a Costo por Sucursal y % Atrapado", fontsize=10.0, fontweight="bold", color="#111827", pad=26)
    ax1.legend(loc="lower left", bbox_to_anchor=(0.0, 1.01), frameon=False, fontsize=8.2, ncol=3, columnspacing=1.0)

    # --- Panel Derecho: Focos SKU-Sucursal en Sobre-stock / Muerto (etiquetas de 2 lineas) ---
    aplicar_estilo_base(ax2, eje_grid="x")
    df_atrap_all = df_inv[
        df_inv["estado_stock"].isin(["SOBRE_STOCK (>60d)", "STOCK_MUERTO (Venta = 0)"])
    ].sort_values("capital_disp_usd", ascending=False).reset_index(drop=True)
    df_atrap = df_atrap_all.head(10).reset_index(drop=True)

    if len(df_atrap) == 0:
        ax2.text(0.5, 0.5, "Sin combinaciones con DOI > 60d o Stock Muerto", ha="center", va="center", fontsize=10)
        ax2.set_axis_off()
    else:
        y2 = np.arange(len(df_atrap))
        vals2 = df_atrap["capital_disp_usd"].to_numpy(dtype=float)
        colores2 = [
            PALETA["muerto"] if est == "STOCK_MUERTO (Venta = 0)" else PALETA["neg"]
            for est in df_atrap["estado_stock"]
        ]
        ax2.barh(y2, vals2, height=0.56, color=colores2)
        max2 = max(float(vals2.max()), 50.0)
        for idx, r in df_atrap.iterrows():
            doi_txt = "MUERTO" if pd.isna(r["doi_disp"]) else f"{fmt_es(float(r['doi_disp']), 0)}d"
            ax2.text(
                vals2[idx] + max2 * 0.025,
                idx,
                f"${fmt_es(vals2[idx], 0)} ({doi_txt})",
                va="center",
                ha="left",
                fontsize=8.4,
                fontweight="bold",
                color="#111827",
            )
        etqs2 = [f"{r['id_sucursal']} · {r['id_producto']}\n{r['nombre_producto']}" for _, r in df_atrap.iterrows()]
        ax2.set_yticks(y2)
        ax2.set_yticklabels(etqs2, fontsize=8.3)
        ax2.invert_yaxis()
        ax2.set_xlim(0, max2 * 1.50)
        ax2.xaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"${fmt_es(v, 0)}"))
        ax2.set_xlabel("Capital Inmovilizado a Costo (USD)", fontsize=9.0, color="#374151")
        tit_a = (
            f"Los {len(df_atrap)} Focos de Capital Atrapado (>60d)"
            if len(df_atrap_all) <= 10
            else "Top 10 Focos de Capital Atrapado (>60d / Muerto)"
        )
        ax2.set_title(tit_a, fontsize=10.0, fontweight="bold", color="#111827", pad=26)

    tot_cap = float(df_inv["capital_disp_usd"].sum())
    cap_atrap_tot = float(df_atrap_all["capital_disp_usd"].sum())
    pct_atrap_tot = cap_atrap_tot / tot_cap * 100.0 if tot_cap > 0 else 0.0
    cap_lib = float(df_inv["capital_excedente_30d_usd"].sum())

    fig.suptitle(
        f"${fmt_es(cap_atrap_tot, 0)} ({fmt_es(pct_atrap_tot, 1)}% del inventario) esta atrapado en Sobre-stock (>60d) de Cuidado Personal",
        x=0.04,
        y=0.97,
        ha="left",
        fontsize=11.4,
        fontweight="bold",
        color="#111827",
    )
    fig.text(
        0.04,
        0.916,
        f"Capital de trabajo a costo al 30-Nov-2026 (Total: ${fmt_es(tot_cap, 0)} | Liberable llevando exceso a 30d: ${fmt_es(cap_lib, 0)} | Stock Muerto: $0)",
        fontsize=9.3,
        color=PALETA["gris"],
    )
    fig.text(
        0.04,
        0.015,
        "Fuente: inventario_cierre_nov2026.csv + maestro_productos.csv | Capital = stock_disponible x costo_unitario_usd.",
        fontsize=7.9,
        color=PALETA["gris"],
    )

    plt.subplots_adjust(left=0.16, right=0.97, top=0.78, bottom=0.14, wspace=0.52)
    fig.savefig(ruta_salida, dpi=300)
    plt.close(fig)


def main() -> None:
    """Orquesta el analisis de la Parte C y exporta los 2 graficos ejecutivos a 300 DPI."""
    reporte = ReporteTexto(ARCHIVO_REPORTE)
    reporte.titulo("REPORTE PARTE C: INVENTARIO, DOI Y CAPITAL DE TRABAJO (SPRINT 5)")
    reporte.escribir(f"Fecha de ejecucion: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    con = conectar_y_cargar_tablas()
    df_inv = construir_base_inventario(con, reporte)
    con.close()

    tablas = generar_tablas_diagnostico(df_inv, reporte)

    CARPETA_GRAFICOS.mkdir(parents=True, exist_ok=True)
    r7 = CARPETA_GRAFICOS / "07_inventario_quiebres_riesgo.png"
    r8 = CARPETA_GRAFICOS / "08_inventario_sobrestock_capital.png"

    graficar_quiebres_y_riesgo(tablas["suc_res"], tablas["quiebres"], r7)
    graficar_sobrestock_y_capital(df_inv, tablas["suc_res"], r8)

    reporte.titulo("GRAFICOS DEFINITIVOS GENERADOS (300 DPI - PALETA CORPORATIVA 2A)")
    reporte.escribir(f"  - {r7}")
    reporte.escribir(f"  - {r8}")
    reporte.guardar()


if __name__ == "__main__":
    main()