"""
Sprint 4 - Diagnostico por Categoria (Precio vs Volumen), Clientes Fidelizados y Margen.

Proposito de negocio (Partes B.2, B.3 + Aporte adicional):
    1) Desglosa las 5 categorias en Venta Promedio Diaria (VPD $), Volumen Diario
       (respetando unidad de medida UN vs KG) y Precio Promedio Implicito (PPU = Venta / Cant),
       tanto en Total Cadena (31d vs 30d) como en SSS Estricto (6 tiendas completas).
    2) Ejecuta la descomposicion exacta Precio vs. Volumen a nivel SKU:
           Delta VPD_i = (q_nov - q_oct) * p_oct  [Efecto Volumen]
                       + (p_nov - p_oct) * q_nov  [Efecto Precio real]
       para separar cambios reales de precio de cambios de mix interno, e identifica
       que categorias, SKUs y sucursales explican los mayores saltos y contracciones.
    3) Audita id_cliente (Fidelizados vs CLI_GENERICO_CAJA / nulos) y calcula Ticket
       Promedio agrupando estrictamente por id_transaccion unico, Frecuencia y Gasto
       Mensual por Cliente Unico Fidelizado (mas comparacion con la cifra sesgada sin depurar).
    4) [APORTE ADICIONAL] Cuantifica la contribucion y variacion del Margen Bruto ($) y (%)
       por categoria para explicar el salto de rentabilidad de Noviembre.
    5) Exporta 3 graficos ejecutivos (PNG 300 DPI, paleta corporativa 2A) en
       salidas/graficos/.

Uso:
    python src/04_categorias_clientes.py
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

# Evita que Matplotlib interprete pares de signos "$" como formulas LaTeX en titulos/etiquetas
plt.rcParams["text.parse_math"] = False


RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
CARPETA_DATOS = RAIZ_PROYECTO / "datos"
CARPETA_PROCESADOS = RAIZ_PROYECTO / "salidas" / "datos_procesados"
CARPETA_REPORTES = RAIZ_PROYECTO / "salidas" / "reportes"
CARPETA_GRAFICOS = RAIZ_PROYECTO / "salidas" / "graficos"
ARCHIVO_REPORTE = CARPETA_REPORTES / "04_categorias_clientes.txt"

# Paleta corporativa sobria oficial del proyecto (Paleta 2A)
PALETA: dict[str, str] = {
    "oct": "#8FA3BF",        # Azul acero suave (referencia Octubre)
    "nov": "#1B365D",        # Azul marino corporativo (foco Noviembre)
    "pos": "#1F7A6F",        # Verde teal sobrio (mejoras / variacion positiva)
    "neg": "#C83737",        # Rojo terracota sobrio (caidas / alertas)
    "acento": "#D97706",     # Ambar sobrio (destacados / no fidelizados)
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
        borde = "=" * 92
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


def fmt_usd_signo(valor: float, decimales: int = 0) -> str:
    """Formatea montos USD con signo delante del simbolo (ej. +$2.309 o -$598)."""
    prefijo = "+" if valor >= 0 else "-"
    return f"{prefijo}${fmt_es(abs(valor), decimales)}"


def formatear_tabla(columnas: list[str], filas: list[tuple], max_ancho: int = 34) -> str:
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
    obligatoria: bool = True,
) -> str | None:
    """Identifica el nombre real de una columna en la tabla sin asumir variantes."""
    mapa_lower = {c.lower(): c for c in columnas_disponibles}
    for cand in candidatos:
        if cand.lower() in mapa_lower:
            return mapa_lower[cand.lower()]
    if obligatoria:
        raise KeyError(
            f"No se encontro columna para '{etiqueta}'. "
            f"Candidatos={candidatos}; disponibles={sorted(columnas_disponibles)}"
        )
    return None


def conectar_y_preparar_vistas() -> tuple[duckdb.DuckDBPyConnection, dict[str, str | None]]:
    """
    Carga las tablas Parquet limpias de Sprint 2 y expone una vista unificada `ventas_enr`
    con atributos de producto (categoria, nombre, unidad) y sucursal (nombre_corto).
    """
    ruta_v = CARPETA_PROCESADOS / "ventas_limpias.parquet"
    ruta_s = CARPETA_PROCESADOS / "sucursales_limpias.parquet"
    ruta_p = CARPETA_PROCESADOS / "productos_limpios.parquet"

    if not ruta_v.exists() or not ruta_s.exists():
        raise FileNotFoundError(
            "Faltan tablas limpias en salidas/datos_procesados/. "
            "Ejecuta primero: python src/02_etl_limpieza.py"
        )

    con = duckdb.connect(database=":memory:")
    con.execute(
        f"""
        CREATE VIEW ventas_base AS SELECT * FROM read_parquet({q_str(ruta_v.as_posix())});
        CREATE VIEW sucursales AS SELECT * FROM read_parquet({q_str(ruta_s.as_posix())});
        """
    )

    cols_v = {r[0] for r in con.execute("DESCRIBE ventas_base").fetchall()}
    col_cat = resolver_columna(cols_v, ["categoria", "categoria_producto"], "categoria", obligatoria=False)
    col_um = resolver_columna(cols_v, ["unidad_medida", "unidad", "um"], "unidad_medida", obligatoria=False)
    col_nom = resolver_columna(
        cols_v,
        ["nombre_producto", "producto", "descripcion", "nombre_sku"],
        "nombre_producto",
        obligatoria=False,
    )

    necesita_join_prod = any(c is None for c in (col_cat, col_um, col_nom))
    if necesita_join_prod:
        if ruta_p.exists():
            con.execute(f"CREATE VIEW productos AS SELECT * FROM read_parquet({q_str(ruta_p.as_posix())});")
        else:
            ruta_p_csv = CARPETA_DATOS / "maestro_productos.csv"
            con.execute(
                f"""
                CREATE VIEW productos AS
                SELECT * FROM read_csv_auto({q_str(ruta_p_csv.as_posix())}, header=true, delim=',', encoding='utf-8')
                WHERE UPPER(TRIM(CAST(estado_registro AS VARCHAR))) = 'ACTIVO';
                """
            )
        cols_p = {r[0] for r in con.execute("DESCRIBE productos").fetchall()}
        col_cat_p = resolver_columna(cols_p, ["categoria", "categoria_producto"], "categoria")
        col_um_p = resolver_columna(cols_p, ["unidad_medida", "unidad", "um"], "unidad_medida")
        col_nom_p = resolver_columna(
            cols_p,
            ["nombre_producto", "producto", "descripcion", "nombre_sku"],
            "nombre_producto",
        )
        expr_cat = f"v.{col_cat}" if col_cat else f"p.{col_cat_p}"
        expr_um = f"v.{col_um}" if col_um else f"p.{col_um_p}"
        expr_nom = f"v.{col_nom}" if col_nom else f"p.{col_nom_p}"
        join_prod_sql = "LEFT JOIN productos p ON v.id_producto = p.id_producto"
    else:
        expr_cat = f"v.{col_cat}"
        expr_um = f"v.{col_um}"
        expr_nom = f"v.{col_nom}"
        join_prod_sql = ""

    con.execute(
        f"""
        CREATE VIEW ventas_enr AS
        SELECT
            v.id_transaccion,
            v.fecha,
            v.mes,
            v.id_sucursal,
            REPLACE(s.nombre_sucursal, 'Sucursal ', '') AS nombre_corto,
            s.formato,
            v.id_cliente,
            v.id_producto,
            TRIM(CAST({expr_nom} AS VARCHAR)) AS nombre_producto,
            TRIM(CAST({expr_cat} AS VARCHAR)) AS categoria,
            UPPER(TRIM(CAST({expr_um} AS VARCHAR))) AS unidad_medida,
            CAST(v.cantidad AS DOUBLE) AS cantidad,
            CAST(v.monto_sin_iva_usd AS DOUBLE) AS monto_sin_iva_usd,
            CAST(v.margen_bruto_usd AS DOUBLE) AS margen_bruto_usd,
            CAST(v.monto_sin_iva_usd - v.margen_bruto_usd AS DOUBLE) AS costo_total_usd
        FROM ventas_base v
        LEFT JOIN sucursales s ON v.id_sucursal = s.id_sucursal
        {join_prod_sql}
        """
    )

    n_base = con.execute("SELECT COUNT(*) FROM ventas_base").fetchone()[0]
    n_enr = con.execute("SELECT COUNT(*) FROM ventas_enr").fetchone()[0]
    assert n_base == n_enr, f"Cruce inesperado en ventas_enr: {n_base} vs {n_enr}"

    meta = {"n_filas": str(n_enr)}
    return con, meta


def analizar_categorias_precio_volumen(
    con: duckdb.DuckDBPyConnection,
    reporte: ReporteTexto,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Resuelve Parte B.2 y [Aporte adicional] de Margen por Categoria:
      - VPD ($), Volumen diario (respetando UN/KG) y PPU implicito por categoria.
      - Descomposicion exacta Precio vs Volumen a nivel SKU (Total Cadena y SSS 6).
      - Top SKUs y desglose por sucursal en las categorias clave.
    """
    reporte.titulo("PARTE B.2: DIAGNOSTICO POR CATEGORIA (PRECIO VS VOLUMEN) Y MARGEN")

    um_check = con.execute(
        """
        SELECT
            categoria,
            STRING_AGG(DISTINCT unidad_medida, ', ' ORDER BY unidad_medida) AS unidades,
            COUNT(DISTINCT unidad_medida) AS n_unidades,
            COUNT(DISTINCT id_producto) AS skus_vendidos
        FROM ventas_enr
        GROUP BY 1
        ORDER BY 1
        """
    ).fetchall()
    reporte.subtitulo("Control de Unidades de Medida (UN vs KG) por categoria")
    reporte.escribir(formatear_tabla(["categoria", "unidades_medida", "n_um", "skus"], um_check))

    df_cat = con.execute(
        """
        WITH sku_mes AS (
            SELECT
                categoria,
                id_producto,
                MIN(unidad_medida) AS um,
                COALESCE(SUM(monto_sin_iva_usd) FILTER (WHERE mes = '2026-10'), 0.0) AS vta_oct,
                COALESCE(SUM(monto_sin_iva_usd) FILTER (WHERE mes = '2026-11'), 0.0) AS vta_nov,
                COALESCE(SUM(margen_bruto_usd) FILTER (WHERE mes = '2026-10'), 0.0) AS mgn_oct,
                COALESCE(SUM(margen_bruto_usd) FILTER (WHERE mes = '2026-11'), 0.0) AS mgn_nov,
                COALESCE(SUM(cantidad) FILTER (WHERE mes = '2026-10'), 0.0) AS cant_oct,
                COALESCE(SUM(cantidad) FILTER (WHERE mes = '2026-11'), 0.0) AS cant_nov
            FROM ventas_enr
            GROUP BY 1, 2
        ),
        sku_decomp AS (
            SELECT
                *,
                vta_oct / 31.0 AS vpd_oct,
                vta_nov / 30.0 AS vpd_nov,
                cant_oct / 31.0 AS qd_oct,
                cant_nov / 30.0 AS qd_nov,
                CASE
                    WHEN cant_oct > 0 AND cant_nov > 0
                        THEN ((cant_nov / 30.0) - (cant_oct / 31.0)) * (vta_oct / cant_oct)
                    WHEN cant_oct = 0 AND cant_nov > 0
                        THEN vta_nov / 30.0
                    ELSE -(vta_oct / 31.0)
                END AS ef_vol_vpd,
                CASE
                    WHEN cant_oct > 0 AND cant_nov > 0
                        THEN ((vta_nov / cant_nov) - (vta_oct / cant_oct)) * (cant_nov / 30.0)
                    ELSE 0.0
                END AS ef_pre_vpd
            FROM sku_mes
        ),
        cat_agg AS (
            SELECT
                categoria,
                STRING_AGG(DISTINCT um, '/' ORDER BY um) AS unidades,
                SUM(vta_oct) AS vta_oct,
                SUM(vta_nov) AS vta_nov,
                SUM(mgn_oct) AS mgn_oct,
                SUM(mgn_nov) AS mgn_nov,
                SUM(cant_oct) AS cant_oct,
                SUM(cant_nov) AS cant_nov,
                SUM(vpd_oct) AS vpd_oct,
                SUM(vpd_nov) AS vpd_nov,
                SUM(qd_oct) AS qd_oct,
                SUM(qd_nov) AS qd_nov,
                SUM(ef_vol_vpd) AS ef_vol_vpd,
                SUM(ef_pre_vpd) AS ef_pre_vpd
            FROM sku_decomp
            GROUP BY 1
        )
        SELECT
            *,
            (vpd_nov - vpd_oct) AS delta_vpd,
            (vpd_nov / NULLIF(vpd_oct, 0) - 1.0) * 100.0 AS var_vpd_pct,
            (qd_nov / NULLIF(qd_oct, 0) - 1.0) * 100.0 AS var_vol_pct,
            vta_oct / NULLIF(cant_oct, 0) AS ppu_oct,
            vta_nov / NULLIF(cant_nov, 0) AS ppu_nov,
            ((vta_nov / NULLIF(cant_nov, 0)) / NULLIF(vta_oct / NULLIF(cant_oct, 0), 0) - 1.0) * 100.0 AS var_ppu_pct,
            (ef_vol_vpd / NULLIF(vpd_oct, 0)) * 100.0 AS ef_vol_pct_base,
            (ef_pre_vpd / NULLIF(vpd_oct, 0)) * 100.0 AS ef_pre_pct_base,
            (mgn_oct / NULLIF(vta_oct, 0)) * 100.0 AS mgn_pct_oct,
            (mgn_nov / NULLIF(vta_nov, 0)) * 100.0 AS mgn_pct_nov,
            (mgn_nov - mgn_oct) AS delta_mgn_usd,
            (mgn_nov / 30.0) AS mgn_dia_nov,
            (mgn_oct / 31.0) AS mgn_dia_oct
        FROM cat_agg
        ORDER BY var_vpd_pct DESC
        """
    ).df()

    err_decomp = (df_cat["ef_vol_vpd"] + df_cat["ef_pre_vpd"] - df_cat["delta_vpd"]).abs().max()
    assert err_decomp < 0.01, f"Descuadre en descomposicion Precio/Volumen: {err_decomp}"

    tot_vta_oct_chk, tot_vta_nov_chk = con.execute(
        """
        SELECT
            SUM(monto_sin_iva_usd) FILTER (WHERE mes = '2026-10'),
            SUM(monto_sin_iva_usd) FILTER (WHERE mes = '2026-11')
        FROM ventas_enr
        """
    ).fetchone()
    assert abs(float(df_cat["vta_oct"].sum()) - float(tot_vta_oct_chk)) < 0.01
    assert abs(float(df_cat["vta_nov"].sum()) - float(tot_vta_nov_chk)) < 0.01

    reporte.subtitulo("Tabla 1: Desempeno por Categoria - Total Cadena (31d Oct vs 30d Nov)")
    filas_t1 = []
    for _, r in df_cat.iterrows():
        filas_t1.append((
            r["categoria"],
            r["unidades"],
            f"{r['vpd_oct']:,.2f}",
            f"{r['vpd_nov']:,.2f}",
            f"{r['var_vpd_pct']:+.2f}%",
            f"{r['qd_oct']:,.1f}",
            f"{r['qd_nov']:,.1f}",
            f"{r['var_vol_pct']:+.2f}%",
            f"{r['ppu_oct']:.2f}",
            f"{r['ppu_nov']:.2f}",
            f"{r['var_ppu_pct']:+.2f}%",
        ))
    reporte.escribir(
        formatear_tabla(
            [
                "categoria", "um", "vpd_oct", "vpd_nov", "var_vpd",
                "vol/d_O", "vol/d_N", "var_vol", "ppu_O", "ppu_N", "var_ppu",
            ],
            filas_t1,
        )
    )

    reporte.subtitulo("Tabla 2: Descomposicion exacta Precio vs Volumen a nivel SKU (USD/dia y % sobre VPD Oct)")
    filas_t2 = []
    for _, r in df_cat.iterrows():
        filas_t2.append((
            r["categoria"],
            f"{r['delta_vpd']:+,.2f}",
            f"{r['ef_vol_vpd']:+,.2f}",
            f"{r['ef_pre_vpd']:+,.2f}",
            f"{r['ef_vol_pct_base']:+.2f}%",
            f"{r['ef_pre_pct_base']:+.2f}%",
            f"{r['var_vpd_pct']:+.2f}%",
        ))
    filas_t2.append((
        "TOTAL CADENA",
        f"{df_cat['delta_vpd'].sum():+,.2f}",
        f"{df_cat['ef_vol_vpd'].sum():+,.2f}",
        f"{df_cat['ef_pre_vpd'].sum():+,.2f}",
        f"{(df_cat['ef_vol_vpd'].sum() / df_cat['vpd_oct'].sum()) * 100:+.2f}%",
        f"{(df_cat['ef_pre_vpd'].sum() / df_cat['vpd_oct'].sum()) * 100:+.2f}%",
        f"{(df_cat['delta_vpd'].sum() / df_cat['vpd_oct'].sum()) * 100:+.2f}%",
    ))
    reporte.escribir(
        formatear_tabla(
            ["categoria", "delta_vpd$", "ef_vol$", "ef_precio$", "ef_vol%", "ef_pre%", "var_vpd%"],
            filas_t2,
        )
    )

    df_cat_sss = con.execute(
        """
        WITH sku_mes AS (
            SELECT
                categoria,
                id_producto,
                COALESCE(SUM(monto_sin_iva_usd) FILTER (WHERE mes = '2026-10'), 0.0) AS vta_oct,
                COALESCE(SUM(monto_sin_iva_usd) FILTER (WHERE mes = '2026-11'), 0.0) AS vta_nov,
                COALESCE(SUM(cantidad) FILTER (WHERE mes = '2026-10'), 0.0) AS cant_oct,
                COALESCE(SUM(cantidad) FILTER (WHERE mes = '2026-11'), 0.0) AS cant_nov
            FROM ventas_enr
            WHERE id_sucursal NOT IN ('S003', 'S008')
            GROUP BY 1, 2
        ),
        sku_decomp AS (
            SELECT
                *,
                vta_oct / 31.0 AS vpd_oct,
                vta_nov / 30.0 AS vpd_nov,
                cant_oct / 31.0 AS qd_oct,
                cant_nov / 30.0 AS qd_nov,
                CASE
                    WHEN cant_oct > 0 AND cant_nov > 0
                        THEN ((cant_nov / 30.0) - (cant_oct / 31.0)) * (vta_oct / cant_oct)
                    WHEN cant_oct = 0 AND cant_nov > 0
                        THEN vta_nov / 30.0
                    ELSE -(vta_oct / 31.0)
                END AS ef_vol_vpd,
                CASE
                    WHEN cant_oct > 0 AND cant_nov > 0
                        THEN ((vta_nov / cant_nov) - (vta_oct / cant_oct)) * (cant_nov / 30.0)
                    ELSE 0.0
                END AS ef_pre_vpd
            FROM sku_mes
        )
        SELECT
            categoria,
            ROUND(SUM(vpd_oct), 2) AS vpd_oct_sss,
            ROUND(SUM(vpd_nov), 2) AS vpd_nov_sss,
            ROUND((SUM(vpd_nov) / NULLIF(SUM(vpd_oct), 0) - 1.0) * 100.0, 2) AS var_vpd_sss_pct,
            ROUND((SUM(qd_nov) / NULLIF(SUM(qd_oct), 0) - 1.0) * 100.0, 2) AS var_vol_sss_pct,
            ROUND(((SUM(vta_nov) / NULLIF(SUM(cant_nov), 0)) / NULLIF(SUM(vta_oct) / NULLIF(SUM(cant_oct), 0), 0) - 1.0) * 100.0, 2) AS var_ppu_sss_pct,
            ROUND((SUM(ef_vol_vpd) / NULLIF(SUM(vpd_oct), 0)) * 100.0, 2) AS ef_vol_sss_pct,
            ROUND((SUM(ef_pre_vpd) / NULLIF(SUM(vpd_oct), 0)) * 100.0, 2) AS ef_pre_sss_pct
        FROM sku_decomp
        GROUP BY 1
        ORDER BY var_vpd_sss_pct DESC
        """
    ).df()
    reporte.subtitulo("Tabla 3: Validacion en Tiendas Comparables SSS (6 tiendas sin S003 ni S008)")
    filas_t3 = [
        (
            r["categoria"],
            f"{r['vpd_oct_sss']:,.2f}",
            f"{r['vpd_nov_sss']:,.2f}",
            f"{r['var_vpd_sss_pct']:+.2f}%",
            f"{r['var_vol_sss_pct']:+.2f}%",
            f"{r['var_ppu_sss_pct']:+.2f}%",
            f"{r['ef_vol_sss_pct']:+.2f}%",
            f"{r['ef_pre_sss_pct']:+.2f}%",
        )
        for _, r in df_cat_sss.iterrows()
    ]
    reporte.escribir(
        formatear_tabla(
            ["categoria", "vpd_O_sss", "vpd_N_sss", "var_vpd%", "var_vol%", "var_ppu%", "ef_vol%", "ef_pre%"],
            filas_t3,
        )
    )

    cat_top_crec = str(df_cat.iloc[0]["categoria"])
    cat_top_caida_vol = str(df_cat.sort_values("var_vol_pct", ascending=True).iloc[0]["categoria"])

    reporte.subtitulo(
        f"Tabla 4: Top SKUs que explican la variacion en '{cat_top_crec}' y '{cat_top_caida_vol}'"
    )
    filas_skus = con.execute(
        f"""
        WITH base AS (
            SELECT
                categoria,
                id_producto,
                MIN(nombre_producto) AS nombre,
                MIN(unidad_medida) AS um,
                COALESCE(SUM(monto_sin_iva_usd) FILTER (WHERE mes = '2026-10'), 0.0) AS vta_oct,
                COALESCE(SUM(monto_sin_iva_usd) FILTER (WHERE mes = '2026-11'), 0.0) AS vta_nov,
                COALESCE(SUM(cantidad) FILTER (WHERE mes = '2026-10'), 0.0) AS cant_oct,
                COALESCE(SUM(cantidad) FILTER (WHERE mes = '2026-11'), 0.0) AS cant_nov,
                COALESCE(SUM(margen_bruto_usd) FILTER (WHERE mes = '2026-10'), 0.0) AS mgn_oct,
                COALESCE(SUM(margen_bruto_usd) FILTER (WHERE mes = '2026-11'), 0.0) AS mgn_nov
            FROM ventas_enr
            WHERE categoria IN ({q_str(cat_top_crec)}, {q_str(cat_top_caida_vol)})
            GROUP BY 1, 2
        )
        SELECT
            categoria,
            id_producto,
            nombre,
            um,
            ROUND(vta_oct / 31.0, 2) AS vpd_oct,
            ROUND(vta_nov / 30.0, 2) AS vpd_nov,
            ROUND(((cant_nov / 30.0) / NULLIF(cant_oct / 31.0, 0) - 1.0) * 100.0, 1) AS var_vol_pct,
            ROUND(((vta_nov / NULLIF(cant_nov, 0)) / NULLIF(vta_oct / NULLIF(cant_oct, 0), 0) - 1.0) * 100.0, 1) AS var_ppu_pct,
            ROUND(mgn_oct / NULLIF(vta_oct, 0) * 100.0, 1) AS mgn_oct_pct,
            ROUND(mgn_nov / NULLIF(vta_nov, 0) * 100.0, 1) AS mgn_nov_pct
        FROM base
        ORDER BY categoria, ABS(vta_nov / 30.0 - vta_oct / 31.0) DESC
        """
    ).fetchall()
    reporte.escribir(
        formatear_tabla(
            ["categoria", "sku", "producto", "um", "vpd_O", "vpd_N", "vol%", "ppu%", "mgnO%", "mgnN%"],
            filas_skus,
            max_ancho=26,
        )
    )

    reporte.subtitulo(
        f"Tabla 5: Impacto por Sucursal (VPD real) en '{cat_top_caida_vol}' y '{cat_top_crec}'"
    )
    df_cat_suc = con.execute(
        f"""
        WITH dias_suc AS (
            SELECT id_sucursal, mes, COUNT(DISTINCT fecha) AS dias_op
            FROM ventas_enr
            GROUP BY 1, 2
        ),
        agg AS (
            SELECT
                v.categoria,
                v.id_sucursal,
                MIN(v.nombre_corto) AS sucursal,
                v.mes,
                SUM(v.monto_sin_iva_usd) AS vta,
                SUM(v.cantidad) AS cant,
                MAX(d.dias_op) AS dias_op
            FROM ventas_enr v
            JOIN dias_suc d ON v.id_sucursal = d.id_sucursal AND v.mes = d.mes
            WHERE v.categoria IN ({q_str(cat_top_crec)}, {q_str(cat_top_caida_vol)})
            GROUP BY 1, 2, 4
        )
        SELECT
            categoria,
            id_sucursal,
            MIN(sucursal) AS sucursal,
            ROUND(MAX(vta / dias_op) FILTER (WHERE mes = '2026-10'), 2) AS vpd_oct,
            ROUND(MAX(vta / dias_op) FILTER (WHERE mes = '2026-11'), 2) AS vpd_nov,
            ROUND(
                (MAX(vta / dias_op) FILTER (WHERE mes = '2026-11')
                / NULLIF(MAX(vta / dias_op) FILTER (WHERE mes = '2026-10'), 0) - 1.0) * 100.0, 2
            ) AS var_vpd_pct,
            ROUND(
                (MAX(cant / dias_op) FILTER (WHERE mes = '2026-11')
                / NULLIF(MAX(cant / dias_op) FILTER (WHERE mes = '2026-10'), 0) - 1.0) * 100.0, 2
            ) AS var_vol_pct,
            ROUND(
                (MAX(vta / NULLIF(cant, 0)) FILTER (WHERE mes = '2026-11')
                / NULLIF(MAX(vta / NULLIF(cant, 0)) FILTER (WHERE mes = '2026-10'), 0) - 1.0) * 100.0, 2
            ) AS var_ppu_pct
        FROM agg
        GROUP BY 1, 2
        ORDER BY categoria, var_vol_pct ASC NULLS LAST
        """
    ).df()
    filas_t5 = []
    for _, r in df_cat_suc.iterrows():
        vpd_o = "N/A" if pd.isna(r["vpd_oct"]) else f"{r['vpd_oct']:,.2f}"
        vpd_n = "N/A" if pd.isna(r["vpd_nov"]) else f"{r['vpd_nov']:,.2f}"
        vvpd = "APERTURA" if pd.isna(r["var_vpd_pct"]) else f"{r['var_vpd_pct']:+.2f}%"
        vvol = "APERTURA" if pd.isna(r["var_vol_pct"]) else f"{r['var_vol_pct']:+.2f}%"
        vppu = "APERTURA" if pd.isna(r["var_ppu_pct"]) else f"{r['var_ppu_pct']:+.2f}%"
        filas_t5.append((r["categoria"], r["id_sucursal"], r["sucursal"], vpd_o, vpd_n, vvpd, vvol, vppu))
    reporte.escribir(
        formatear_tabla(
            ["categoria", "id", "sucursal", "vpd_O", "vpd_N", "var_vpd%", "var_vol%", "var_ppu%"],
            filas_t5,
        )
    )

    reporte.titulo("[APORTE ADICIONAL] CONTRIBUCION Y VARIACION DEL MARGEN BRUTO POR CATEGORIA")
    df_mgn_ord = df_cat.sort_values("delta_mgn_usd", ascending=False)
    tot_mgn_oct = float(df_cat["mgn_oct"].sum())
    tot_mgn_nov = float(df_cat["mgn_nov"].sum())
    tot_vta_oct = float(df_cat["vta_oct"].sum())
    tot_vta_nov = float(df_cat["vta_nov"].sum())

    filas_mgn = []
    for _, r in df_mgn_ord.iterrows():
        delta_pp = float(r["mgn_pct_nov"] - r["mgn_pct_oct"])
        peso_nov = float(r["mgn_nov"]) / tot_mgn_nov * 100.0
        filas_mgn.append((
            r["categoria"],
            f"{r['mgn_oct']:,.2f}",
            f"{r['mgn_nov']:,.2f}",
            f"{r['delta_mgn_usd']:+,.2f}",
            f"{r['mgn_pct_oct']:.2f}%",
            f"{r['mgn_pct_nov']:.2f}%",
            f"{delta_pp:+.2f} pp",
            f"{peso_nov:.1f}%",
        ))
    filas_mgn.append((
        "TOTAL CADENA",
        f"{tot_mgn_oct:,.2f}",
        f"{tot_mgn_nov:,.2f}",
        f"{tot_mgn_nov - tot_mgn_oct:+,.2f}",
        f"{tot_mgn_oct / tot_vta_oct * 100:.2f}%",
        f"{tot_mgn_nov / tot_vta_nov * 100:.2f}%",
        f"{(tot_mgn_nov / tot_vta_nov - tot_mgn_oct / tot_vta_oct) * 100:+.2f} pp",
        "100.0%",
    ))
    reporte.escribir(
        formatear_tabla(
            ["categoria", "mgn$_oct", "mgn$_nov", "delta_mgn$", "mgn%_O", "mgn%_N", "delta_pp", "peso_mgn_N"],
            filas_mgn,
        )
    )

    return df_cat, df_cat_sss, df_cat_suc


def analizar_clientes_fidelizados(
    con: duckdb.DuckDBPyConnection,
    reporte: ReporteTexto,
) -> dict[str, object]:
    """
    Resuelve Parte B.3:
      - Audita codigos genericos / nulos en id_cliente.
      - Calcula Ticket Promedio agrupando estrictamente por id_transaccion unico.
      - Calcula Clientes Unicos, Frecuencia y Gasto Mensual por Cliente Fidelizado
        (Total Cadena y control SSS 6 tiendas), mas la trampa si no se depura.
    """
    reporte.titulo("PARTE B.3: CLIENTES FIDELIZADOS, TICKET PROMEDIO Y GASTO MENSUAL")

    chk_tkt = con.execute(
        """
        SELECT COUNT(*) AS tickets_con_conflicto
        FROM (
            SELECT id_transaccion
            FROM ventas_enr
            GROUP BY 1
            HAVING COUNT(DISTINCT mes) > 1
                OR COUNT(DISTINCT id_sucursal) > 1
                OR COUNT(DISTINCT COALESCE(TRIM(CAST(id_cliente AS VARCHAR)), '__NULL__')) > 1
        )
        """
    ).fetchone()[0]
    assert chk_tkt == 0, f"Existen {chk_tkt} transacciones con mes/sucursal/cliente inconsistente"

    aud_cli = con.execute(
        """
        SELECT
            CASE
                WHEN id_cliente IS NULL OR TRIM(CAST(id_cliente AS VARCHAR)) = '' THEN '<NULO/VACIO>'
                WHEN UPPER(TRIM(CAST(id_cliente AS VARCHAR))) LIKE '%GENERICO%' THEN TRIM(CAST(id_cliente AS VARCHAR))
                ELSE 'FIDELIZADO (id valido)'
            END AS tipo_id,
            mes,
            COUNT(*) AS lineas,
            COUNT(DISTINCT id_transaccion) AS tickets,
            COUNT(DISTINCT id_cliente) AS ids_distintos,
            ROUND(SUM(monto_sin_iva_usd), 2) AS venta_usd
        FROM ventas_enr
        GROUP BY 1, 2
        ORDER BY 2, 1
        """
    ).fetchall()
    reporte.subtitulo("Tabla 6: Auditoria de id_cliente (Fidelizados vs CLI_GENERICO_CAJA)")
    reporte.escribir(
        formatear_tabla(["tipo_id", "mes", "lineas", "tickets", "ids_distintos", "venta_usd"], aud_cli)
    )

    df_seg = con.execute(
        """
        WITH tickets AS (
            SELECT
                mes,
                id_sucursal,
                id_transaccion,
                MIN(TRIM(CAST(id_cliente AS VARCHAR))) AS id_cliente,
                CASE
                    WHEN MIN(id_cliente) IS NULL
                      OR TRIM(CAST(MIN(id_cliente) AS VARCHAR)) = ''
                      OR UPPER(TRIM(CAST(MIN(id_cliente) AS VARCHAR))) LIKE '%GENERICO%'
                    THEN 'NO_FIDELIZADO'
                    ELSE 'FIDELIZADO'
                END AS segmento,
                SUM(monto_sin_iva_usd) AS venta_tkt,
                SUM(margen_bruto_usd) AS margen_tkt,
                COUNT(*) AS lineas_tkt
            FROM ventas_enr
            GROUP BY 1, 2, 3
        )
        SELECT
            mes,
            segmento,
            COUNT(*) AS tickets,
            COUNT(DISTINCT id_cliente) AS clientes_unicos,
            SUM(venta_tkt) AS venta_usd,
            AVG(venta_tkt) AS ticket_promedio,
            MEDIAN(venta_tkt) AS ticket_mediano,
            AVG(lineas_tkt) AS lineas_por_ticket,
            COUNT(*) * 1.0 / NULLIF(COUNT(DISTINCT id_cliente), 0) AS frecuencia,
            SUM(venta_tkt) / NULLIF(COUNT(DISTINCT id_cliente), 0) AS gasto_mensual_cli
        FROM tickets
        GROUP BY 1, 2
        ORDER BY 1, 2
        """
    ).df()

    df_tot_mes = con.execute(
        """
        WITH tickets AS (
            SELECT
                mes,
                id_transaccion,
                MIN(TRIM(CAST(id_cliente AS VARCHAR))) AS id_cliente,
                SUM(monto_sin_iva_usd) AS venta_tkt,
                COUNT(*) AS lineas_tkt
            FROM ventas_enr
            GROUP BY 1, 2
        )
        SELECT
            mes,
            COUNT(*) AS tickets_tot,
            COUNT(DISTINCT id_cliente) AS ids_con_generico,
            SUM(venta_tkt) AS venta_tot,
            AVG(venta_tkt) AS ticket_prom_tot,
            SUM(venta_tkt) / NULLIF(COUNT(DISTINCT id_cliente), 0) AS gasto_sesgado_con_generico
        FROM tickets
        GROUP BY 1
        ORDER BY 1
        """
    ).df()

    for mes in ("2026-10", "2026-11"):
        sub = df_seg[df_seg["mes"] == mes]
        tot = df_tot_mes[df_tot_mes["mes"] == mes].iloc[0]
        assert abs(float(sub["venta_usd"].sum()) - float(tot["venta_tot"])) < 0.01
        assert int(sub["tickets"].sum()) == int(tot["tickets_tot"])
        fid = sub[sub["segmento"] == "FIDELIZADO"].iloc[0]
        assert abs(float(fid["ticket_promedio"] * fid["frecuencia"]) - float(fid["gasto_mensual_cli"])) < 0.01

    fid_o = df_seg[(df_seg["mes"] == "2026-10") & (df_seg["segmento"] == "FIDELIZADO")].iloc[0]
    fid_n = df_seg[(df_seg["mes"] == "2026-11") & (df_seg["segmento"] == "FIDELIZADO")].iloc[0]
    gen_o = df_seg[(df_seg["mes"] == "2026-10") & (df_seg["segmento"] == "NO_FIDELIZADO")].iloc[0]
    gen_n = df_seg[(df_seg["mes"] == "2026-11") & (df_seg["segmento"] == "NO_FIDELIZADO")].iloc[0]
    tot_o = df_tot_mes[df_tot_mes["mes"] == "2026-10"].iloc[0]
    tot_n = df_tot_mes[df_tot_mes["mes"] == "2026-11"].iloc[0]

    part_fid_o = float(fid_o["venta_usd"]) / float(tot_o["venta_tot"]) * 100.0
    part_fid_n = float(fid_n["venta_usd"]) / float(tot_n["venta_tot"]) * 100.0

    def var_s(a: float, b: float) -> str:
        return f"{(b / a - 1.0) * 100.0:+.2f}%"

    reporte.subtitulo("Tabla 7: KPIs de Clientes Fidelizados vs No Fidelizados (agrupado por id_transaccion)")
    filas_cli = [
        (
            "Fidelizados - Clientes Unicos Activos",
            f"{int(fid_o['clientes_unicos']):,}",
            f"{int(fid_n['clientes_unicos']):,}",
            var_s(float(fid_o["clientes_unicos"]), float(fid_n["clientes_unicos"])),
        ),
        (
            "Fidelizados - Tickets Unicos",
            f"{int(fid_o['tickets']):,}",
            f"{int(fid_n['tickets']):,}",
            var_s(float(fid_o["tickets"]), float(fid_n["tickets"])),
        ),
        (
            "Fidelizados - Venta Neta USD (% cadena)",
            f"${fid_o['venta_usd']:,.2f} ({part_fid_o:.1f}%)",
            f"${fid_n['venta_usd']:,.2f} ({part_fid_n:.1f}%)",
            var_s(float(fid_o["venta_usd"]), float(fid_n["venta_usd"])),
        ),
        (
            "Fidelizados - Ticket Promedio ($)",
            f"${fid_o['ticket_promedio']:,.2f}",
            f"${fid_n['ticket_promedio']:,.2f}",
            var_s(float(fid_o["ticket_promedio"]), float(fid_n["ticket_promedio"])),
        ),
        (
            "Fidelizados - Frecuencia (tickets / cliente)",
            f"{fid_o['frecuencia']:.2f}",
            f"{fid_n['frecuencia']:.2f}",
            var_s(float(fid_o["frecuencia"]), float(fid_n["frecuencia"])),
        ),
        (
            "Fidelizados - Gasto Mensual / Cliente ($)",
            f"${fid_o['gasto_mensual_cli']:,.2f}",
            f"${fid_n['gasto_mensual_cli']:,.2f}",
            var_s(float(fid_o["gasto_mensual_cli"]), float(fid_n["gasto_mensual_cli"])),
        ),
        (
            "Fidelizados - Lineas (SKUs) por Ticket",
            f"{fid_o['lineas_por_ticket']:.2f}",
            f"{fid_n['lineas_por_ticket']:.2f}",
            var_s(float(fid_o["lineas_por_ticket"]), float(fid_n["lineas_por_ticket"])),
        ),
        (
            "No Fidelizados (CLI_GENERICO_CAJA) - Venta USD",
            f"${gen_o['venta_usd']:,.2f} ({100 - part_fid_o:.1f}%)",
            f"${gen_n['venta_usd']:,.2f} ({100 - part_fid_n:.1f}%)",
            var_s(float(gen_o["venta_usd"]), float(gen_n["venta_usd"])),
        ),
        (
            "No Fidelizados - Ticket Promedio ($)",
            f"${gen_o['ticket_promedio']:,.2f}",
            f"${gen_n['ticket_promedio']:,.2f}",
            var_s(float(gen_o["ticket_promedio"]), float(gen_n["ticket_promedio"])),
        ),
        (
            "Total Cadena - Ticket Promedio Global ($)",
            f"${tot_o['ticket_prom_tot']:,.2f}",
            f"${tot_n['ticket_prom_tot']:,.2f}",
            var_s(float(tot_o["ticket_prom_tot"]), float(tot_n["ticket_prom_tot"])),
        ),
        (
            "[CONTROL TRAMPA] Gasto/ID SIN excluir generico",
            f"${tot_o['gasto_sesgado_con_generico']:,.2f}",
            f"${tot_n['gasto_sesgado_con_generico']:,.2f}",
            f"Sesgo: +{(float(tot_n['gasto_sesgado_con_generico']) / float(fid_n['gasto_mensual_cli']) - 1) * 100:.1f}%",
        ),
    ]
    reporte.escribir(formatear_tabla(["indicador", "2026-10", "2026-11", "variacion"], filas_cli, max_ancho=48))

    cohorte = con.execute(
        """
        WITH cli_mes AS (
            SELECT DISTINCT
                mes,
                TRIM(CAST(id_cliente AS VARCHAR)) AS id_cliente
            FROM ventas_enr
            WHERE id_cliente IS NOT NULL
              AND TRIM(CAST(id_cliente AS VARCHAR)) <> ''
              AND UPPER(TRIM(CAST(id_cliente AS VARCHAR))) NOT LIKE '%GENERICO%'
        ),
        oct AS (SELECT id_cliente FROM cli_mes WHERE mes = '2026-10'),
        nov AS (SELECT id_cliente FROM cli_mes WHERE mes = '2026-11')
        SELECT
            (SELECT COUNT(*) FROM oct) AS cli_oct,
            (SELECT COUNT(*) FROM nov) AS cli_nov,
            (SELECT COUNT(*) FROM oct INNER JOIN nov USING (id_cliente)) AS retenidos,
            (SELECT COUNT(*) FROM oct LEFT JOIN nov USING (id_cliente) WHERE nov.id_cliente IS NULL) AS no_volvieron,
            (SELECT COUNT(*) FROM nov LEFT JOIN oct USING (id_cliente) WHERE oct.id_cliente IS NULL) AS nuevos_nov
        """
    ).fetchone()
    tasa_ret = float(cohorte[2]) / float(cohorte[0]) * 100.0
    reporte.subtitulo("Tabla 8: Dinamica de Retencion de Clientes Fidelizados (Oct -> Nov 2026)")
    reporte.escribir(
        formatear_tabla(
            ["cli_oct", "cli_nov", "retenidos_ambos", "tasa_retencion", "solo_oct", "nuevos_nov"],
            [(cohorte[0], cohorte[1], cohorte[2], f"{tasa_ret:.1f}%", cohorte[3], cohorte[4])],
        )
    )

    sss_cli = con.execute(
        """
        WITH tickets AS (
            SELECT
                mes,
                id_transaccion,
                MIN(TRIM(CAST(id_cliente AS VARCHAR))) AS id_cliente,
                SUM(monto_sin_iva_usd) AS venta_tkt
            FROM ventas_enr
            WHERE id_sucursal NOT IN ('S003', 'S008')
              AND id_cliente IS NOT NULL
              AND TRIM(CAST(id_cliente AS VARCHAR)) <> ''
              AND UPPER(TRIM(CAST(id_cliente AS VARCHAR))) NOT LIKE '%GENERICO%'
            GROUP BY 1, 2
        )
        SELECT
            mes,
            COUNT(DISTINCT id_cliente) AS cli_unicos_sss,
            COUNT(*) AS tickets_sss,
            ROUND(AVG(venta_tkt), 2) AS tkt_prom_sss,
            ROUND(COUNT(*) * 1.0 / COUNT(DISTINCT id_cliente), 2) AS freq_sss,
            ROUND(SUM(venta_tkt) / COUNT(DISTINCT id_cliente), 2) AS gasto_mensual_sss
        FROM tickets
        GROUP BY 1
        ORDER BY 1
        """
    ).fetchall()
    reporte.subtitulo("Control SSS (6 tiendas): Clientes Fidelizados sin efecto S003/S008")
    reporte.escribir(
        formatear_tabla(["mes", "cli_unicos", "tickets", "tkt_prom$", "freq", "gasto_cli$"], sss_cli)
    )

    return {
        "fid_o": fid_o,
        "fid_n": fid_n,
        "gen_o": gen_o,
        "gen_n": gen_n,
        "tot_o": tot_o,
        "tot_n": tot_n,
        "part_fid_o": part_fid_o,
        "part_fid_n": part_fid_n,
        "tasa_ret": tasa_ret,
    }


def aplicar_estilo_base(ax: plt.Axes, eje_grid: str = "x") -> None:
    """Aplica estetica sobria de junta directiva consistente con los graficos de Sprint 3."""
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#CBD5E1")
    ax.spines["bottom"].set_color("#CBD5E1")
    ax.grid(axis=eje_grid, linestyle="--", linewidth=0.6, color=PALETA["grid"], alpha=0.9)
    ax.set_axisbelow(True)
    ax.tick_params(colors="#1F2937", labelsize=9.2)


def graficar_categorias_precio_volumen(df_cat: pd.DataFrame, ruta_salida: Path) -> None:
    """Grafico 4: Variacion % en Volumen Diario, PPU Implicito y VPD ($) por categoria."""
    df_p = df_cat.sort_values("var_vpd_pct", ascending=False).reset_index(drop=True)
    etiquetas_y = [f"{r['categoria']}\n({r['unidades']})" for _, r in df_p.iterrows()]

    y = np.arange(len(df_p))
    alto = 0.25

    fig, ax = plt.subplots(figsize=(11.8, 7.4), facecolor="white")
    aplicar_estilo_base(ax, eje_grid="x")

    vol_vals = df_p["var_vol_pct"].to_numpy(dtype=float)
    ppu_vals = df_p["var_ppu_pct"].to_numpy(dtype=float)
    vpd_vals = df_p["var_vpd_pct"].to_numpy(dtype=float)

    ax.barh(y - alto, vol_vals, height=alto, color=PALETA["neg"], label="Volumen Diario (UN/KG)")
    ax.barh(y, ppu_vals, height=alto, color=PALETA["acento"], label="Precio Promedio (PPU)")
    ax.barh(y + alto, vpd_vals, height=alto, color=PALETA["nov"], label="Venta Promedio Diaria (VPD $)")

    ax.axvline(0.0, color="#334155", linewidth=1.0, zorder=4)

    todos = np.concatenate([vol_vals, ppu_vals, vpd_vals])
    min_x = min(float(todos.min()), -5.0)
    max_x = max(float(todos.max()), 5.0)
    rango = max_x - min_x

    for idx in range(len(df_p)):
        series = [
            (vol_vals[idx], idx - alto, PALETA["neg"], "normal"),
            (ppu_vals[idx], idx, "#B45309", "normal"),
            (vpd_vals[idx], idx + alto, "#111827", "bold"),
        ]
        for val, y_pos, color_t, peso in series:
            if val >= 0:
                ax.text(
                    val + rango * 0.012,
                    y_pos,
                    f"{fmt_es(val, 1, signo=True)}%",
                    va="center",
                    ha="left",
                    fontsize=8.5,
                    fontweight=peso,
                    color=color_t,
                )
            else:
                ax.text(
                    val - rango * 0.012,
                    y_pos,
                    f"{fmt_es(val, 1, signo=True)}%",
                    va="center",
                    ha="right",
                    fontsize=8.5,
                    fontweight=peso,
                    color=color_t,
                )

    ax.set_yticks(y)
    ax.set_yticklabels(etiquetas_y, fontsize=9.3, fontweight="bold")
    ax.invert_yaxis()
    ax.set_xlim(min_x - rango * 0.20, max_x + rango * 0.22)
    ax.xaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"{fmt_es(v, 0, signo=(v != 0))}%"))
    ax.set_xlabel(
        "Variacion porcentual Noviembre vs. Octubre 2026 (normalizado a 30d vs 31d)",
        fontsize=9.3,
        color="#374151",
        labelpad=7,
    )

    # Leyenda horizontal arriba del area de barras
    ax.legend(
        loc="lower left",
        bbox_to_anchor=(0.0, 1.02),
        frameon=False,
        fontsize=8.9,
        ncol=3,
        columnspacing=1.5,
    )

    lider = df_p.iloc[0]
    caida_vol = df_p.sort_values("var_vol_pct", ascending=True).iloc[0]

    # Recuadro de descomposicion ubicado FUERA del area de barras (debajo del eje X)
    caja_decomp = (
        "Descomposicion exacta a nivel SKU (sobre VPD Oct):   "
        f"{lider['categoria']}: Volumen {fmt_es(lider['ef_vol_pct_base'], 1, signo=True)}% | Precio real {fmt_es(lider['ef_pre_pct_base'], 1, signo=True)}%   •   "
        f"{caida_vol['categoria']}: Volumen {fmt_es(caida_vol['ef_vol_pct_base'], 1, signo=True)}% | Precio real {fmt_es(caida_vol['ef_pre_pct_base'], 1, signo=True)}%"
    )
    fig.text(
        0.05,
        0.052,
        caja_decomp,
        ha="left",
        va="bottom",
        fontsize=8.4,
        color="#1F2937",
        bbox={"boxstyle": "round,pad=0.45", "facecolor": PALETA["fondo_caja"], "edgecolor": "#CBD5E1", "lw": 0.9},
    )

    fig.suptitle(
        f"{lider['categoria']} impulso la VPD ({fmt_es(lider['var_vpd_pct'], 1, signo=True)}%), mientras {caida_vol['categoria']} contrajo volumen ({fmt_es(caida_vol['var_vol_pct'], 1, signo=True)}%)",
        x=0.05,
        y=0.97,
        ha="left",
        fontsize=11.5,
        fontweight="bold",
        color="#111827",
    )
    fig.text(
        0.05,
        0.922,
        "Efecto Volumen vs. Precio Promedio Implicito (PPU) y Venta Promedio Diaria (VPD $) en las 5 categorias",
        fontsize=9.5,
        color=PALETA["gris"],
    )
    fig.text(
        0.05,
        0.015,
        "Fuente: ventas_limpias.parquet | Unidades de medida (UN / KG) separadas por categoria; PPU = Venta USD / Cantidad.",
        fontsize=7.9,
        color=PALETA["gris"],
    )

    plt.subplots_adjust(left=0.22, right=0.97, top=0.82, bottom=0.21)
    fig.savefig(ruta_salida, dpi=300)
    plt.close(fig)


def graficar_clientes_fidelizados(cli: dict[str, object], ruta_salida: Path) -> None:
    """Grafico 5: Panel 1x3 de Ticket Promedio, Gasto Mensual Fidelizado y Mix de Identificacion."""
    fid_o = cli["fid_o"]
    fid_n = cli["fid_n"]
    gen_o = cli["gen_o"]
    gen_n = cli["gen_n"]
    tot_n = cli["tot_n"]
    part_fid_o = float(cli["part_fid_o"])
    part_fid_n = float(cli["part_fid_n"])

    fig, axes = plt.subplots(1, 3, figsize=(12.6, 5.8), facecolor="white")

    ax1 = axes[0]
    aplicar_estilo_base(ax1, eje_grid="y")
    x1 = np.arange(2)
    w1 = 0.34
    o_vals1 = [float(fid_o["ticket_promedio"]), float(gen_o["ticket_promedio"])]
    n_vals1 = [float(fid_n["ticket_promedio"]), float(gen_n["ticket_promedio"])]
    ax1.bar(x1 - w1 / 2, o_vals1, width=w1, color=PALETA["oct"], label="Oct 2026")
    ax1.bar(x1 + w1 / 2, n_vals1, width=w1, color=PALETA["nov"], label="Nov 2026")
    max1 = max(o_vals1 + n_vals1)
    for i in range(2):
        ax1.text(x1[i] - w1 / 2, o_vals1[i] + max1 * 0.025, f"${fmt_es(o_vals1[i], 2)}", ha="center", va="bottom", fontsize=8.5, color=PALETA["gris"])
        ax1.text(x1[i] + w1 / 2, n_vals1[i] + max1 * 0.025, f"${fmt_es(n_vals1[i], 2)}", ha="center", va="bottom", fontsize=8.7, fontweight="bold", color="#111827")
        vp = (n_vals1[i] / o_vals1[i] - 1.0) * 100.0
        ax1.text(
            x1[i],
            max(o_vals1[i], n_vals1[i]) + max1 * 0.13,
            f"{fmt_es(vp, 1, signo=True)}%",
            ha="center",
            va="bottom",
            fontsize=8.8,
            fontweight="bold",
            color=PALETA["pos"] if vp >= 0 else PALETA["neg"],
        )
    ax1.set_xticks(x1)
    ax1.set_xticklabels(["Fidelizados\n(ID valido)", "No Fidelizados\n(Generico)"], fontsize=9)
    ax1.set_ylim(0, max1 * 1.32)
    ax1.yaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"${fmt_es(v, 0)}"))
    ax1.set_title("Ticket Promedio por Transaccion ($)", fontsize=10.2, fontweight="bold", color="#111827", pad=10)
    ax1.legend(loc="upper right", frameon=False, fontsize=8.4)

    ax2 = axes[1]
    aplicar_estilo_base(ax2, eje_grid="y")
    x2 = np.arange(2)
    gastos = [float(fid_o["gasto_mensual_cli"]), float(fid_n["gasto_mensual_cli"])]
    colores2 = [PALETA["oct"], PALETA["nov"]]
    ax2.bar(x2, gastos, width=0.46, color=colores2)
    max2 = max(gastos)
    notas2 = [
        f"{int(fid_o['clientes_unicos'])} clientes\n{fmt_es(float(fid_o['frecuencia']), 2)} tkt/cli",
        f"{int(fid_n['clientes_unicos'])} clientes\n{fmt_es(float(fid_n['frecuencia']), 2)} tkt/cli",
    ]
    for i in range(2):
        ax2.text(x2[i], gastos[i] + max2 * 0.025, f"${fmt_es(gastos[i], 2)}", ha="center", va="bottom", fontsize=9.4, fontweight="bold", color="#111827")
        ax2.text(x2[i], gastos[i] * 0.50, notas2[i], ha="center", va="center", fontsize=8.5, color="white", fontweight="bold")
    var_gasto = (gastos[1] / gastos[0] - 1.0) * 100.0
    ax2.text(
        0.5,
        max2 * 1.15,
        f"Variacion: {fmt_es(var_gasto, 2, signo=True)}%",
        ha="center",
        va="bottom",
        fontsize=9.2,
        fontweight="bold",
        color=PALETA["pos"] if var_gasto >= 0 else PALETA["neg"],
    )
    sesgo_nov = float(tot_n["gasto_sesgado_con_generico"])
    ax2.text(
        0.5,
        0.03,
        f"Sin excluir CLI_GENERICO_CAJA\nel promedio se sesga a ${fmt_es(sesgo_nov, 2)}",
        transform=ax2.transAxes,
        ha="center",
        va="bottom",
        fontsize=7.8,
        color=PALETA["neg"],
        bbox={"boxstyle": "round,pad=0.32", "facecolor": "#FEF2F2", "edgecolor": "#FECACA", "lw": 0.8},
    )
    ax2.set_xticks(x2)
    ax2.set_xticklabels(["Octubre 2026\n(31 dias)", "Noviembre 2026\n(30 dias)"], fontsize=9)
    ax2.set_ylim(0, max2 * 1.32)
    ax2.yaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"${fmt_es(v, 0)}"))
    ax2.set_title("Gasto Mensual / Cliente Fidelizado ($)", fontsize=10.2, fontweight="bold", color="#111827", pad=10)

    ax3 = axes[2]
    aplicar_estilo_base(ax3, eje_grid="y")
    x3 = np.arange(2)
    p_fid = [part_fid_o, part_fid_n]
    p_gen = [100.0 - part_fid_o, 100.0 - part_fid_n]
    ax3.bar(x3, p_fid, width=0.46, color=PALETA["pos"], label="Fidelizados")
    ax3.bar(x3, p_gen, bottom=p_fid, width=0.46, color=PALETA["acento"], label="CLI_GENERICO_CAJA")
    v_fid = [float(fid_o["venta_usd"]), float(fid_n["venta_usd"])]
    v_gen = [float(gen_o["venta_usd"]), float(gen_n["venta_usd"])]
    for i in range(2):
        ax3.text(x3[i], p_fid[i] / 2, f"{fmt_es(p_fid[i], 1)}%\n(${fmt_es(v_fid[i] / 1000, 1)}k)", ha="center", va="center", fontsize=8.6, fontweight="bold", color="white")
        ax3.text(x3[i], p_fid[i] + p_gen[i] / 2, f"{fmt_es(p_gen[i], 1)}%\n(${fmt_es(v_gen[i] / 1000, 1)}k)", ha="center", va="center", fontsize=8.4, fontweight="bold", color="white")
    ax3.set_xticks(x3)
    ax3.set_xticklabels(["Octubre 2026", "Noviembre 2026"], fontsize=9)
    ax3.set_ylim(0, 118)
    ax3.yaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"{int(v)}%"))
    ax3.set_title("Participacion de Venta Neta USD (%)", fontsize=10.2, fontweight="bold", color="#111827", pad=10)
    ax3.legend(loc="upper center", frameon=False, fontsize=8.2, ncol=2)

    var_tkt_fid = (float(fid_n["ticket_promedio"]) / float(fid_o["ticket_promedio"]) - 1.0) * 100.0
    fig.suptitle(
        f"Clientes fidelizados aportan {fmt_es(part_fid_n, 1)}% de la venta: Ticket {fmt_es(var_tkt_fid, 1, signo=True)}% y Gasto Mensual {fmt_es(var_gasto, 1, signo=True)}%",
        x=0.04,
        y=0.97,
        ha="left",
        fontsize=11.8,
        fontweight="bold",
        color="#111827",
    )
    fig.text(
        0.04,
        0.912,
        "Desempeno de Clientes Unicos Fidelizados vs. ventas no identificadas en caja (CLI_GENERICO_CAJA) — Oct vs. Nov 2026",
        fontsize=9.4,
        color=PALETA["gris"],
    )
    fig.text(
        0.04,
        0.015,
        f"Nota: Ticket Promedio calculado agrupando por id_transaccion unico. Retencion Oct->Nov de fidelizados: {fmt_es(float(cli['tasa_ret']), 1)}%.",
        fontsize=7.9,
        color=PALETA["gris"],
    )

    plt.subplots_adjust(left=0.06, right=0.98, top=0.81, bottom=0.14, wspace=0.28)
    fig.savefig(ruta_salida, dpi=300)
    plt.close(fig)


def graficar_margen_categorias_extra(df_cat: pd.DataFrame, ruta_salida: Path) -> None:
    """Grafico 6 [APORTE ADICIONAL]: Margen Bruto diario (Oct vs Nov) y Delta mensual ($) por categoria."""
    df_p = df_cat.sort_values("delta_mgn_usd", ascending=False).reset_index(drop=True)
    y = np.arange(len(df_p))
    alto = 0.35

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(12.8, 6.2), facecolor="white", gridspec_kw={"width_ratios": [1.18, 1.05]}
    )

    aplicar_estilo_base(ax1, eje_grid="x")
    m_oct = df_p["mgn_dia_oct"].to_numpy(dtype=float)
    m_nov = df_p["mgn_dia_nov"].to_numpy(dtype=float)
    ax1.barh(y - alto / 2, m_oct, height=alto, color=PALETA["oct"], label="Oct 2026 (USD/dia)")
    ax1.barh(y + alto / 2, m_nov, height=alto, color=PALETA["nov"], label="Nov 2026 (USD/dia)")
    max_m = max(float(m_oct.max()), float(m_nov.max()))
    for idx, r in df_p.iterrows():
        ax1.text(
            m_oct[idx] + max_m * 0.018,
            idx - alto / 2,
            f"${fmt_es(m_oct[idx], 0)} ({fmt_es(r['mgn_pct_oct'], 1)}%)",
            va="center",
            ha="left",
            fontsize=8.1,
            color=PALETA["gris"],
        )
        ax1.text(
            m_nov[idx] + max_m * 0.018,
            idx + alto / 2,
            f"${fmt_es(m_nov[idx], 0)} ({fmt_es(r['mgn_pct_nov'], 1)}%)",
            va="center",
            ha="left",
            fontsize=8.4,
            fontweight="bold",
            color="#111827",
        )
    ax1.set_yticks(y)
    ax1.set_yticklabels(df_p["categoria"], fontsize=9.3, fontweight="bold")
    ax1.invert_yaxis()
    ax1.set_xlim(0, max_m * 1.54)
    ax1.xaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"${fmt_es(v, 0)}"))
    ax1.set_xlabel("Margen Bruto Diario (USD / dia calendario)", fontsize=9.1, color="#374151")
    ax1.set_title("Margen Bruto Diario y Margen %", fontsize=10.2, fontweight="bold", color="#111827", pad=26)
    ax1.legend(
        loc="lower left",
        bbox_to_anchor=(0.0, 1.01),
        frameon=False,
        fontsize=8.5,
        ncol=2,
        columnspacing=1.2,
    )

    aplicar_estilo_base(ax2, eje_grid="x")
    deltas = df_p["delta_mgn_usd"].to_numpy(dtype=float)
    colores_d = [PALETA["pos"] if v >= 0 else PALETA["neg"] for v in deltas]
    ax2.barh(y, deltas, height=0.52, color=colores_d)
    ax2.axvline(0.0, color="#334155", linewidth=1.0, zorder=4)
    min_d = min(float(deltas.min()), -100.0)
    max_d = max(float(deltas.max()), 100.0)
    rango_d = max_d - min_d
    for idx, val in enumerate(deltas):
        delta_pp = float(df_p.iloc[idx]["mgn_pct_nov"] - df_p.iloc[idx]["mgn_pct_oct"])
        etq = f"{fmt_usd_signo(val, 0)} ({fmt_es(delta_pp, 1, signo=True)} pp)"
        if val >= 0:
            ax2.text(
                val + rango_d * 0.025,
                idx,
                etq,
                va="center",
                ha="left",
                fontsize=8.4,
                fontweight="bold",
                color=PALETA["pos"],
            )
        else:
            ax2.text(
                val - rango_d * 0.025,
                idx,
                etq,
                va="center",
                ha="right",
                fontsize=8.4,
                fontweight="bold",
                color=PALETA["neg"],
            )
    ax2.set_yticks(y)
    ax2.set_yticklabels([""] * len(df_p))
    ax2.invert_yaxis()
    ax2.set_xlim(min_d - rango_d * 0.52, max_d + rango_d * 0.68)
    ax2.xaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: fmt_usd_signo(v, 0) if v != 0 else "$0"))
    ax2.set_xlabel("Variacion Mensual de Margen Bruto (Nov - Oct USD)", fontsize=9.1, color="#374151")
    ax2.set_title("Contribucion al Cambio de Margen ($)", fontsize=10.2, fontweight="bold", color="#111827", pad=26)

    delta_tot_mgn = float(df_p["delta_mgn_usd"].sum())
    motor = df_p.iloc[0]
    fig.suptitle(
        f"[Aporte adicional] El Margen Bruto subio {fmt_usd_signo(delta_tot_mgn, 0)} en Nov, liderado por {motor['categoria']} ({fmt_usd_signo(float(motor['delta_mgn_usd']), 0)})",
        x=0.04,
        y=0.97,
        ha="left",
        fontsize=11.4,
        fontweight="bold",
        color="#111827",
    )
    fig.text(
        0.04,
        0.914,
        "Margen Bruto Diario (USD y %) y variacion mensual neta por categoria — Octubre vs. Noviembre 2026",
        fontsize=9.4,
        color=PALETA["gris"],
    )
    fig.text(
        0.04,
        0.015,
        "[Aporte adicional al enunciado] Explica por que la rentabilidad en USD crecio pese a la caida mensual de ventas (-3,29%).",
        fontsize=7.9,
        color=PALETA["gris"],
    )

    plt.subplots_adjust(left=0.19, right=0.97, top=0.77, bottom=0.14, wspace=0.10)
    fig.savefig(ruta_salida, dpi=300)
    plt.close(fig)


def main() -> None:
    """Orquesta el analisis de las Partes B.2 y B.3 y exporta los 3 graficos a 300 DPI."""
    reporte = ReporteTexto(ARCHIVO_REPORTE)
    reporte.titulo("REPORTE PARTES B.2 Y B.3: CATEGORIAS, PRECIO VS VOLUMEN Y CLIENTES (SPRINT 4)")
    reporte.escribir(f"Fecha de ejecucion: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    con, _ = conectar_y_preparar_vistas()
    df_cat, _, _ = analizar_categorias_precio_volumen(con, reporte)
    cli = analizar_clientes_fidelizados(con, reporte)
    con.close()

    CARPETA_GRAFICOS.mkdir(parents=True, exist_ok=True)
    r4 = CARPETA_GRAFICOS / "04_categorias_precio_vs_volumen.png"
    r5 = CARPETA_GRAFICOS / "05_clientes_fidelizados.png"
    r6 = CARPETA_GRAFICOS / "06_margen_categorias_pareto_extra.png"

    graficar_categorias_precio_volumen(df_cat, r4)
    graficar_clientes_fidelizados(cli, r5)
    graficar_margen_categorias_extra(df_cat, r6)

    reporte.titulo("GRAFICOS DEFINITIVOS GENERADOS (300 DPI - PALETA CORPORATIVA 2A)")
    reporte.escribir(f"  - {r4}")
    reporte.escribir(f"  - {r5}")
    reporte.escribir(f"  - {r6}")
    reporte.guardar()


if __name__ == "__main__":
    main()