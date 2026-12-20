"""
Sprint 3 - Comparabilidad temporal, desempeno por sucursal, SSS y productividad por m2.

Proposito de negocio (Parte B.1 + Aporte adicional):
    1) Evalua la variacion Oct vs Nov 2026 en Monto Total vs Venta Promedio Diaria
       (VPD = Venta Neta USD / dias operados reales), corrigiendo el efecto calendario
       (31 vs 30 dias), el cierre parcial de S003 (Los Cedros, 10 dias cerrada) y la
       apertura de S008 (Bello Monte, 15 dias operados desde el 16-nov).
    2) Calcula Tiendas Comparables (Same-Store Sales / SSS) bajo criterio estricto
       (6 tiendas con meses completos) y ampliado (7 tiendas existentes por VPD),
       y descompone exactamente la variacion neta mensual de la cadena.
    3) [APORTE ADICIONAL] Evalua productividad por piso de venta (USD / m2 / dia)
       por sucursal, formato (Plus, Super, Express) y zona, mas control calendario
       de fines de semana.
    4) Exporta 3 graficos ejecutivos (PNG 300 DPI, paleta corporativa 2A) en
       salidas/graficos/.

Uso:
    python src/03_sucursales_sss.py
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


RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
CARPETA_DATOS = RAIZ_PROYECTO / "datos"
CARPETA_PROCESADOS = RAIZ_PROYECTO / "salidas" / "datos_procesados"
CARPETA_REPORTES = RAIZ_PROYECTO / "salidas" / "reportes"
CARPETA_GRAFICOS = RAIZ_PROYECTO / "salidas" / "graficos"
ARCHIVO_REPORTE = CARPETA_REPORTES / "03_sucursales_sss.txt"

# Paleta corporativa sobria oficial del proyecto (seleccionada en validacion visual)
PALETA: dict[str, str] = {
    "oct": "#8FA3BF",        # Azul acero suave (referencia Octubre)
    "nov": "#1B365D",        # Azul marino corporativo (foco Noviembre)
    "total": "#1B365D",      # Barras totales en cascada
    "pos": "#1F7A6F",        # Verde teal sobrio (mejoras / variacion positiva)
    "neg": "#C83737",        # Rojo terracota sobrio (caidas / ajustes negativos)
    "acento": "#D97706",     # Ambar sobrio (etiquetas especiales ej. apertura)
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
        borde = "=" * 86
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


def formatear_tabla(columnas: list[str], filas: list[tuple], max_ancho: int = 38) -> str:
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


def conectar_y_cargar() -> duckdb.DuckDBPyConnection:
    """Abre DuckDB en memoria y registra las tablas limpias Parquet (Sprint 2)."""
    req_parquet = ["ventas_limpias.parquet", "sucursales_limpias.parquet"]
    faltantes = [f for f in req_parquet if not (CARPETA_PROCESADOS / f).exists()]
    if faltantes:
        raise FileNotFoundError(
            f"Faltan tablas limpias en salidas/datos_procesados/: {faltantes}. "
            "Ejecuta primero: python src/02_etl_limpieza.py"
        )

    con = duckdb.connect(database=":memory:")
    con.execute(
        f"""
        CREATE VIEW ventas AS
        SELECT * FROM read_parquet({q_str((CARPETA_PROCESADOS / 'ventas_limpias.parquet').as_posix())});

        CREATE VIEW sucursales AS
        SELECT * FROM read_parquet({q_str((CARPETA_PROCESADOS / 'sucursales_limpias.parquet').as_posix())});
        """
    )
    return con


def obtener_datos_cascada_noviembre(con: duckdb.DuckDBPyConnection) -> dict[str, float]:
    """
    Reconstruye desde los CSV originales y ventas_limpias.parquet la cascada exacta
    de Noviembre 2026 (sin numeros quemados en codigo) para el Grafico 1.
    """
    ruta_v = (CARPETA_DATOS / "ventas_oct_nov_2026.csv").as_posix()
    ruta_p = (CARPETA_DATOS / "maestro_productos.csv").as_posix()

    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE v_raw AS
        SELECT * FROM read_csv_auto({q_str(ruta_v)}, header=true, delim=',', encoding='utf-8');

        CREATE OR REPLACE TEMP TABLE p_raw AS
        SELECT * FROM read_csv_auto({q_str(ruta_p)}, header=true, delim=',', encoding='utf-8');
        """
    )

    fila = con.execute(
        """
        WITH v_num AS (
            SELECT
                STRFTIME(CAST(fecha AS DATE), '%Y-%m') AS mes,
                TRIM(CAST(moneda_registro AS VARCHAR)) AS moneda_registro,
                TRIM(CAST(estado_transaccion AS VARCHAR)) AS estado_transaccion,
                CAST(monto_sin_iva AS DOUBLE) AS monto_sin_iva,
                ROW_NUMBER() OVER (
                    PARTITION BY
                        TRIM(CAST(id_transaccion AS VARCHAR)),
                        CAST(fecha AS DATE),
                        TRIM(CAST(id_sucursal AS VARCHAR)),
                        TRIM(CAST(id_cliente AS VARCHAR)),
                        TRIM(CAST(id_producto AS VARCHAR)),
                        CAST(cantidad AS DOUBLE),
                        TRIM(CAST(moneda_registro AS VARCHAR)),
                        CAST(monto_sin_iva AS DOUBLE),
                        CAST(monto_iva AS DOUBLE),
                        CAST(monto_con_iva AS DOUBLE),
                        TRIM(CAST(metodo_pago AS VARCHAR)),
                        TRIM(CAST(estado_transaccion AS VARCHAR))
                ) AS rn
            FROM v_raw
        ),
        fin AS (
            SELECT
                SUM(CAST(v.monto_sin_iva AS DOUBLE)) FILTER (
                    WHERE STRFTIME(CAST(v.fecha AS DATE), '%Y-%m') = '2026-10'
                ) AS fin_oct,
                SUM(CAST(v.monto_sin_iva AS DOUBLE)) FILTER (
                    WHERE STRFTIME(CAST(v.fecha AS DATE), '%Y-%m') = '2026-11'
                ) AS fin_nov
            FROM v_raw v
            LEFT JOIN p_raw p
                ON TRIM(CAST(v.id_producto AS VARCHAR)) = TRIM(CAST(p.id_producto AS VARCHAR))
        ),
        raw_nov AS (
            SELECT SUM(CAST(monto_sin_iva AS DOUBLE)) AS raw_nov
            FROM v_raw
            WHERE STRFTIME(CAST(fecha AS DATE), '%Y-%m') = '2026-11'
        ),
        dup_nov AS (
            SELECT COALESCE(SUM(monto_sin_iva), 0.0) AS dup_nov
            FROM v_num
            WHERE mes = '2026-11' AND rn > 1
        ),
        to_nov AS (
            SELECT COALESCE(SUM(monto_sin_iva), 0.0) AS to_nov
            FROM v_num
            WHERE mes = '2026-11' AND rn = 1 AND estado_transaccion <> 'COMPLETADA'
        ),
        real_tot AS (
            SELECT
                SUM(monto_sin_iva_usd) FILTER (WHERE mes = '2026-10') AS real_oct,
                SUM(monto_sin_iva_usd) FILTER (WHERE mes = '2026-11') AS real_nov,
                SUM(monto_sin_iva_usd - monto_sin_iva_orig) FILTER (
                    WHERE mes = '2026-11' AND moneda_registro = 'VES'
                ) AS fx_nov
            FROM ventas
        )
        SELECT
            fin.fin_oct,
            fin.fin_nov,
            -(fin.fin_nov - raw_nov.raw_nov) AS adj_1n_nov,
            -dup_nov.dup_nov AS adj_dup_nov,
            -to_nov.to_nov AS adj_to_nov,
            real_tot.fx_nov AS adj_fx_nov,
            real_tot.real_oct,
            real_tot.real_nov
        FROM fin, raw_nov, dup_nov, to_nov, real_tot
        """
    ).fetchone()

    datos = {
        "fin_oct": float(fila[0]),
        "fin_nov": float(fila[1]),
        "adj_1n_nov": float(fila[2]),
        "adj_dup_nov": float(fila[3]),
        "adj_to_nov": float(fila[4]),
        "adj_fx_nov": float(fila[5]),
        "real_oct": float(fila[6]),
        "real_nov": float(fila[7]),
    }
    check = (
        datos["fin_nov"]
        + datos["adj_1n_nov"]
        + datos["adj_dup_nov"]
        + datos["adj_to_nov"]
        + datos["adj_fx_nov"]
    )
    assert abs(check - datos["real_nov"]) < 0.01, "Descuadre en cascada de Noviembre"
    return datos


def analizar_sucursales_y_sss(
    con: duckdb.DuckDBPyConnection,
    reporte: ReporteTexto,
) -> tuple[pd.DataFrame, dict[str, float]]:
    """Ejecuta las consultas SQL de la Parte B.1 y el aporte adicional por m2 y formato."""
    reporte.titulo("PARTE B.1: DESEMPENO POR SUCURSAL, DIAS OPERADOS Y VPD")

    df_suc = con.execute(
        """
        WITH agg_mes AS (
            SELECT
                id_sucursal,
                mes,
                COUNT(DISTINCT fecha) AS dias_op,
                COUNT(DISTINCT id_transaccion) AS tickets,
                SUM(monto_sin_iva_usd) AS venta_usd,
                SUM(margen_bruto_usd) AS margen_usd
            FROM ventas
            GROUP BY 1, 2
        ),
        piv AS (
            SELECT
                s.id_sucursal,
                s.nombre_sucursal,
                REPLACE(s.nombre_sucursal, 'Sucursal ', '') AS nombre_corto,
                s.formato,
                s.zona,
                s.m2_piso,
                COALESCE(MAX(a.dias_op) FILTER (WHERE a.mes = '2026-10'), 0) AS dias_oct,
                COALESCE(MAX(a.dias_op) FILTER (WHERE a.mes = '2026-11'), 0) AS dias_nov,
                COALESCE(MAX(a.venta_usd) FILTER (WHERE a.mes = '2026-10'), 0.0) AS venta_oct,
                COALESCE(MAX(a.venta_usd) FILTER (WHERE a.mes = '2026-11'), 0.0) AS venta_nov,
                COALESCE(MAX(a.margen_usd) FILTER (WHERE a.mes = '2026-10'), 0.0) AS margen_oct,
                COALESCE(MAX(a.margen_usd) FILTER (WHERE a.mes = '2026-11'), 0.0) AS margen_nov,
                COALESCE(MAX(a.tickets) FILTER (WHERE a.mes = '2026-10'), 0) AS tickets_oct,
                COALESCE(MAX(a.tickets) FILTER (WHERE a.mes = '2026-11'), 0) AS tickets_nov
            FROM sucursales s
            LEFT JOIN agg_mes a ON s.id_sucursal = a.id_sucursal
            GROUP BY 1, 2, 3, 4, 5, 6
        )
        SELECT
            *,
            CASE
                WHEN dias_oct = 31 AND dias_nov = 30 THEN 'SSS_ESTRICTA'
                WHEN dias_oct > 0 AND dias_nov > 0 THEN 'PARCIAL_NOV'
                ELSE 'APERTURA_NOV'
            END AS grupo_comparabilidad,
            venta_oct / NULLIF(dias_oct, 0) AS vpd_oct,
            venta_nov / NULLIF(dias_nov, 0) AS vpd_nov,
            (venta_nov - venta_oct) AS delta_venta_usd,
            CASE WHEN venta_oct > 0 THEN (venta_nov / venta_oct - 1.0) * 100.0 ELSE NULL END AS var_venta_pct,
            CASE
                WHEN dias_oct > 0 AND dias_nov > 0
                THEN ((venta_nov / dias_nov) / (venta_oct / dias_oct) - 1.0) * 100.0
                ELSE NULL
            END AS var_vpd_pct,
            CASE WHEN venta_oct > 0 THEN margen_oct / venta_oct * 100.0 ELSE NULL END AS margen_pct_oct,
            CASE WHEN venta_nov > 0 THEN margen_nov / venta_nov * 100.0 ELSE NULL END AS margen_pct_nov,
            tickets_oct / NULLIF(CAST(dias_oct AS DOUBLE), 0) AS tpd_oct,
            tickets_nov / NULLIF(CAST(dias_nov AS DOUBLE), 0) AS tpd_nov,
            (venta_oct / NULLIF(dias_oct, 0)) / m2_piso AS usd_m2_dia_oct,
            (venta_nov / NULLIF(dias_nov, 0)) / m2_piso AS usd_m2_dia_nov
        FROM piv
        ORDER BY id_sucursal
        """
    ).df()

    filas_suc = []
    for _, r in df_suc.iterrows():
        vpd_oct_s = "N/A" if pd.isna(r["vpd_oct"]) else f"{r['vpd_oct']:,.2f}"
        vpd_nov_s = "N/A" if pd.isna(r["vpd_nov"]) else f"{r['vpd_nov']:,.2f}"
        var_tot_s = "APERTURA" if pd.isna(r["var_venta_pct"]) else f"{r['var_venta_pct']:+.2f}%"
        var_vpd_s = "APERTURA" if pd.isna(r["var_vpd_pct"]) else f"{r['var_vpd_pct']:+.2f}%"
        mgn_oct_s = "N/A" if pd.isna(r["margen_pct_oct"]) else f"{r['margen_pct_oct']:.2f}%"
        mgn_nov_s = "N/A" if pd.isna(r["margen_pct_nov"]) else f"{r['margen_pct_nov']:.2f}%"
        filas_suc.append((
            r["id_sucursal"],
            r["nombre_corto"],
            r["formato"],
            f"{int(r['dias_oct'])}/{int(r['dias_nov'])}",
            f"{r['venta_oct']:,.2f}",
            f"{r['venta_nov']:,.2f}",
            var_tot_s,
            vpd_oct_s,
            vpd_nov_s,
            var_vpd_s,
            f"{mgn_oct_s}->{mgn_nov_s}",
        ))

    reporte.subtitulo("Tabla 1: Venta Total, Dias Operados, VPD y Margen % por sucursal")
    reporte.escribir(
        formatear_tabla(
            [
                "id", "sucursal", "fmt", "dias(O/N)",
                "vta_oct", "vta_nov", "var_tot",
                "vpd_oct", "vpd_nov", "var_vpd", "mgn_%(O->N)",
            ],
            filas_suc,
        )
    )

    reporte.subtitulo("Tabla 2: Calendario operativo real de S003 (Los Cedros) y S008 (Bello Monte)")
    fechas_s003_falt = con.execute(
        """
        WITH cal_nov AS (
            SELECT CAST(d AS DATE) AS fecha
            FROM generate_series(DATE '2026-11-01', DATE '2026-11-30', INTERVAL 1 DAY) AS t(d)
        ),
        op_s003 AS (
            SELECT DISTINCT fecha FROM ventas WHERE id_sucursal = 'S003' AND mes = '2026-11'
        )
        SELECT c.fecha, DAYNAME(c.fecha) AS dia_semana
        FROM cal_nov c
        LEFT JOIN op_s003 o ON c.fecha = o.fecha
        WHERE o.fecha IS NULL
        ORDER BY 1
        """
    ).fetchall()
    reporte.escribir(f"S003 Los Cedros - Dias SIN ventas en Noviembre ({len(fechas_s003_falt)} dias):")
    reporte.escribir(formatear_tabla(["fecha_sin_venta", "dia_semana"], fechas_s003_falt))

    rango_s008 = con.execute(
        """
        SELECT
            id_sucursal,
            MIN(fecha) AS primera_venta,
            MAX(fecha) AS ultima_venta,
            COUNT(DISTINCT fecha) AS dias_con_venta,
            DATEDIFF('day', MIN(fecha), MAX(fecha)) + 1 AS dias_calendario_en_rango
        FROM ventas
        WHERE id_sucursal = 'S008'
        GROUP BY 1
        """
    ).fetchall()
    reporte.escribir("\nS008 Bello Monte - Ventana real de operacion:")
    reporte.escribir(
        formatear_tabla(
            ["id", "primera_venta", "ultima_venta", "dias_con_venta", "dias_cal_rango"],
            rango_s008,
        )
    )

    reporte.titulo("RESUMEN DE COMPARABILIDAD TEMPORAL Y TIENDAS COMPARABLES (SSS)")

    vta_oct_tot = float(df_suc["venta_oct"].sum())
    vta_nov_tot = float(df_suc["venta_nov"].sum())
    mgn_oct_tot = float(df_suc["margen_oct"].sum())
    mgn_nov_tot = float(df_suc["margen_nov"].sum())
    dias_tienda_oct = int(df_suc["dias_oct"].sum())
    dias_tienda_nov = int(df_suc["dias_nov"].sum())

    # Criterio estricto SSS: 6 sucursales con operacion completa en ambos meses (31 y 30 dias)
    df_sss6 = df_suc[df_suc["grupo_comparabilidad"] == "SSS_ESTRICTA"]
    vta_oct_sss6 = float(df_sss6["venta_oct"].sum())
    vta_nov_sss6 = float(df_sss6["venta_nov"].sum())
    mgn_oct_sss6 = float(df_sss6["margen_oct"].sum())
    mgn_nov_sss6 = float(df_sss6["margen_nov"].sum())
    vpd_oct_sss6 = vta_oct_sss6 / 31.0
    vpd_nov_sss6 = vta_nov_sss6 / 30.0

    # Criterio ampliado (7 tiendas existentes, excluyendo apertura S008)
    df_ex7 = df_suc[df_suc["id_sucursal"] != "S008"]
    vta_oct_ex7 = float(df_ex7["venta_oct"].sum())
    vta_nov_ex7 = float(df_ex7["venta_nov"].sum())
    suma_vpd_oct_ex7 = float(df_ex7["vpd_oct"].sum())
    suma_vpd_nov_ex7 = float(df_ex7["vpd_nov"].sum())

    vpd_cal_oct = vta_oct_tot / 31.0
    vpd_cal_nov = vta_nov_tot / 30.0
    vta_diatienda_oct = vta_oct_tot / dias_tienda_oct
    vta_diatienda_nov = vta_nov_tot / dias_tienda_nov

    resumen_sss = [
        (
            "Total Cadena (8 tiendas) - Monto Mensual",
            f"{vta_oct_tot:,.2f}",
            f"{vta_nov_tot:,.2f}",
            f"{vta_nov_tot - vta_oct_tot:+,.2f}",
            f"{(vta_nov_tot / vta_oct_tot - 1) * 100:+.2f}%",
        ),
        (
            "Total Cadena - VPD Calendario (31d vs 30d)",
            f"{vpd_cal_oct:,.2f}",
            f"{vpd_cal_nov:,.2f}",
            f"{vpd_cal_nov - vpd_cal_oct:+,.2f}",
            f"{(vpd_cal_nov / vpd_cal_oct - 1) * 100:+.2f}%",
        ),
        (
            f"Total Cadena - Venta/Dia-Tienda ({dias_tienda_oct} vs {dias_tienda_nov} d-t)",
            f"{vta_diatienda_oct:,.2f}",
            f"{vta_diatienda_nov:,.2f}",
            f"{vta_diatienda_nov - vta_diatienda_oct:+,.2f}",
            f"{(vta_diatienda_nov / vta_diatienda_oct - 1) * 100:+.2f}%",
        ),
        (
            "SSS Estricto (6 tiendas completas) - Total",
            f"{vta_oct_sss6:,.2f}",
            f"{vta_nov_sss6:,.2f}",
            f"{vta_nov_sss6 - vta_oct_sss6:+,.2f}",
            f"{(vta_nov_sss6 / vta_oct_sss6 - 1) * 100:+.2f}%",
        ),
        (
            "SSS Estricto (6 tiendas) - VPD (31d vs 30d)",
            f"{vpd_oct_sss6:,.2f}",
            f"{vpd_nov_sss6:,.2f}",
            f"{vpd_nov_sss6 - vpd_oct_sss6:+,.2f}",
            f"{(vpd_nov_sss6 / vpd_oct_sss6 - 1) * 100:+.2f}%",
        ),
        (
            "SSS Estricto (6 tiendas) - Margen Bruto ($)",
            f"{mgn_oct_sss6:,.2f}",
            f"{mgn_nov_sss6:,.2f}",
            f"{mgn_nov_sss6 - mgn_oct_sss6:+,.2f}",
            f"{(mgn_nov_sss6 / mgn_oct_sss6 - 1) * 100:+.2f}%",
        ),
        (
            "Red Existente (7 tiendas sin S008) - Total",
            f"{vta_oct_ex7:,.2f}",
            f"{vta_nov_ex7:,.2f}",
            f"{vta_nov_ex7 - vta_oct_ex7:+,.2f}",
            f"{(vta_nov_ex7 / vta_oct_ex7 - 1) * 100:+.2f}%",
        ),
        (
            "Red Existente (7 tiendas) - Suma de VPDs",
            f"{suma_vpd_oct_ex7:,.2f}",
            f"{suma_vpd_nov_ex7:,.2f}",
            f"{suma_vpd_nov_ex7 - suma_vpd_oct_ex7:+,.2f}",
            f"{(suma_vpd_nov_ex7 / suma_vpd_oct_ex7 - 1) * 100:+.2f}%",
        ),
    ]
    reporte.escribir(
        formatear_tabla(["indicador", "2026-10", "2026-11", "delta_abs", "delta_pct"], resumen_sss, max_ancho=46)
    )

    # Puente exacto de variacion mensual: separa efecto calendario, desempeno SSS, cierre S003 y apertura S008
    s003 = df_suc[df_suc["id_sucursal"] == "S003"].iloc[0]
    s008 = df_suc[df_suc["id_sucursal"] == "S008"].iloc[0]

    delta_total = vta_nov_tot - vta_oct_tot
    efecto_sss6_cal = vpd_oct_sss6 * (30 - 31)
    efecto_sss6_vpd = (vpd_nov_sss6 - vpd_oct_sss6) * 30
    efecto_s003_cal_cierre = float(s003["vpd_oct"]) * (int(s003["dias_nov"]) - int(s003["dias_oct"]))
    efecto_s003_vpd = (float(s003["vpd_nov"]) - float(s003["vpd_oct"])) * int(s003["dias_nov"])
    efecto_s008_apertura = float(s008["venta_nov"])

    suma_puente = (
        efecto_sss6_cal
        + efecto_sss6_vpd
        + efecto_s003_cal_cierre
        + efecto_s003_vpd
        + efecto_s008_apertura
    )
    assert abs(suma_puente - delta_total) < 0.01, (
        f"Puente de variacion descuadrado: {suma_puente:.2f} vs {delta_total:.2f}"
    )

    reporte.subtitulo("Descomposicion exacta de la variacion mensual de la Cadena (Puente USD)")
    filas_puente = [
        ("Venta Neta Octubre 2026 (base)", f"{vta_oct_tot:,.2f}"),
        ("  1) Efecto calendario 30 vs 31 dias en SSS (6 tiendas)", f"{efecto_sss6_cal:+,.2f}"),
        ("  2) Efecto desempeno diario (VPD) en SSS (6 tiendas)", f"{efecto_sss6_vpd:+,.2f}"),
        ("  3) Efecto dias perdidos en S003 Los Cedros (20 vs 31d)", f"{efecto_s003_cal_cierre:+,.2f}"),
        ("  4) Efecto desempeno diario (VPD) en S003 (20d operados)", f"{efecto_s003_vpd:+,.2f}"),
        ("  5) Aporte apertura S008 Bello Monte (15d operados)", f"{efecto_s008_apertura:+,.2f}"),
        ("= Variacion neta total Oct -> Nov", f"{delta_total:+,.2f}"),
        ("Venta Neta Noviembre 2026 (cierre)", f"{vta_nov_tot:,.2f}"),
    ]
    reporte.escribir(formatear_tabla(["componente_puente", "usd"], filas_puente, max_ancho=58))

    # [APORTE ADICIONAL] Productividad por piso de venta (USD / m2 / dia) por tienda, formato y zona
    reporte.titulo("[APORTE ADICIONAL] PRODUCTIVIDAD POR PISO DE VENTA (USD / m2 / DIA) Y CALENDARIO")

    df_m2_ord = df_suc.sort_values("usd_m2_dia_nov", ascending=False)
    filas_m2 = []
    for _, r in df_m2_ord.iterrows():
        oct_m2 = "N/A" if pd.isna(r["usd_m2_dia_oct"]) else f"{r['usd_m2_dia_oct']:.3f}"
        nov_m2 = f"{r['usd_m2_dia_nov']:.3f}"
        var_m2 = "APERTURA" if pd.isna(r["var_vpd_pct"]) else f"{r['var_vpd_pct']:+.2f}%"
        filas_m2.append((
            r["id_sucursal"],
            r["nombre_corto"],
            r["formato"],
            r["zona"],
            f"{int(r['m2_piso']):,}",
            oct_m2,
            nov_m2,
            var_m2,
            f"{r['tpd_nov']:.1f}",
        ))
    reporte.subtitulo("Ranking de productividad por sucursal (ordenado por Nov USD / m2 / dia)")
    reporte.escribir(
        formatear_tabla(
            ["id", "sucursal", "formato", "zona", "m2", "usd_m2_d_oct", "usd_m2_d_nov", "var_%", "tkt/dia_nov"],
            filas_m2,
        )
    )

    reporte.subtitulo("Productividad agregada por Formato (Plus / Super / Express)")
    filas_fmt = con.execute(
        """
        WITH base AS (
            SELECT
                id_sucursal,
                formato,
                m2_piso,
                mes,
                COUNT(DISTINCT fecha) AS dias_op,
                SUM(monto_sin_iva_usd) AS venta_usd,
                SUM(margen_bruto_usd) AS margen_usd,
                COUNT(DISTINCT id_transaccion) AS tickets
            FROM ventas
            GROUP BY 1, 2, 3, 4
        )
        SELECT
            formato,
            mes,
            COUNT(DISTINCT id_sucursal) AS tiendas_activas,
            SUM(m2_piso) AS m2_activos,
            ROUND(SUM(venta_usd), 2) AS venta_usd,
            ROUND(SUM(venta_usd) / SUM(m2_piso * dias_op), 3) AS usd_m2_dia_pond,
            ROUND(SUM(margen_usd) / SUM(venta_usd) * 100.0, 2) AS margen_pct,
            ROUND(SUM(tickets) / CAST(SUM(dias_op) AS DOUBLE), 1) AS tkt_dia_tienda
        FROM base
        GROUP BY 1, 2
        ORDER BY 1, 2
        """
    ).fetchall()
    reporte.escribir(
        formatear_tabla(
            ["formato", "mes", "tiendas", "m2_tot", "venta_usd", "usd_m2_dia", "mgn_%", "tkt/dia_tda"],
            filas_fmt,
        )
    )

    reporte.subtitulo("Control calendario: composicion de dias de semana y venta promedio diaria (SSS 6)")
    filas_dow = con.execute(
        """
        WITH diario AS (
            SELECT
                mes,
                fecha,
                DAYOFWEEK(fecha) AS dow_num,
                DAYNAME(fecha) AS dia_sem,
                SUM(monto_sin_iva_usd) AS venta_dia_sss6
            FROM ventas
            WHERE id_sucursal NOT IN ('S003', 'S008')
            GROUP BY 1, 2, 3, 4
        )
        SELECT
            mes,
            CASE WHEN dow_num IN (0, 6) THEN 'Fin de semana (Sab-Dom)' ELSE 'Entre semana (Lun-Vie)' END AS tipo_dia,
            COUNT(*) AS dias_en_mes,
            ROUND(AVG(venta_dia_sss6), 2) AS vpd_prom_sss6
        FROM diario
        GROUP BY 1, 2
        ORDER BY 1, 2
        """
    ).fetchall()
    reporte.escribir(formatear_tabla(["mes", "tipo_dia", "dias", "vpd_prom_sss6"], filas_dow))

    kpis = {
        "vta_oct_tot": vta_oct_tot,
        "vta_nov_tot": vta_nov_tot,
        "var_tot_pct": (vta_nov_tot / vta_oct_tot - 1) * 100.0,
        "vpd_cal_oct": vpd_cal_oct,
        "vpd_cal_nov": vpd_cal_nov,
        "var_vpd_cal_pct": (vpd_cal_nov / vpd_cal_oct - 1) * 100.0,
        "vpd_oct_sss6": vpd_oct_sss6,
        "vpd_nov_sss6": vpd_nov_sss6,
        "var_vpd_sss6_pct": (vpd_nov_sss6 / vpd_oct_sss6 - 1) * 100.0,
        "var_tot_sss6_pct": (vta_nov_sss6 / vta_oct_sss6 - 1) * 100.0,
        "var_vpd_ex7_pct": (suma_vpd_nov_ex7 / suma_vpd_oct_ex7 - 1) * 100.0,
        "mgn_pct_oct": mgn_oct_tot / vta_oct_tot * 100.0,
        "mgn_pct_nov": mgn_nov_tot / vta_nov_tot * 100.0,
        "prom_m2_dia_nov": float(
            df_suc["venta_nov"].sum() / (df_suc["m2_piso"] * df_suc["dias_nov"]).sum()
        ),
    }
    return df_suc, kpis


def aplicar_estilo_base(ax: plt.Axes, eje_grid: str = "y") -> None:
    """Aplica estetica sobria de junta directiva (sin bordes superiores ni ruido visual)."""
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#CBD5E1")
    ax.spines["bottom"].set_color("#CBD5E1")
    ax.grid(axis=eje_grid, linestyle="--", linewidth=0.6, color=PALETA["grid"], alpha=0.9)
    ax.set_axisbelow(True)
    ax.tick_params(colors="#1F2937", labelsize=9.5)


def graficar_cascada_noviembre(datos: dict[str, float], ruta_salida: Path) -> None:
    """Grafico 1: Cascada exacta de conciliacion Noviembre 2026 (Finanzas -> Real USD)."""
    etiquetas = [
        "Finanzas crudo\n(sin limpiar)",
        "Cruce 1:N\nmaestro prod.\n(-777 filas)",
        "Duplicados\nexactos\n(-24 filas)",
        "Errores\ntimeout POS\n(-27 filas)",
        "Conversion\nVES -> USD\n(30 filas S005)",
        "Venta Neta\nReal (USD)\nNov 2026",
    ]
    valores = [
        datos["fin_nov"],
        datos["adj_1n_nov"],
        datos["adj_dup_nov"],
        datos["adj_to_nov"],
        datos["adj_fx_nov"],
        datos["real_nov"],
    ]

    bottoms = [0.0]
    heights = [valores[0]]
    colores = [PALETA["total"]]
    acum = valores[0]
    for val in valores[1:-1]:
        nuevo_acum = acum + val
        bottoms.append(min(acum, nuevo_acum))
        heights.append(abs(val))
        colores.append(PALETA["neg"] if val < 0 else PALETA["pos"])
        acum = nuevo_acum
    bottoms.append(0.0)
    heights.append(valores[-1])
    colores.append(PALETA["pos"])

    fig, ax = plt.subplots(figsize=(11.2, 6.2), facecolor="white")
    aplicar_estilo_base(ax, eje_grid="y")

    x = np.arange(len(etiquetas))
    ancho = 0.56
    for i in range(len(etiquetas)):
        ax.bar(
            x[i],
            heights[i],
            bottom=bottoms[i],
            width=ancho,
            color=colores[i],
            edgecolor=colores[i],
            linewidth=1.4,
            zorder=3,
        )

    niveles_cierre = [
        valores[0],
        valores[0] + valores[1],
        valores[0] + valores[1] + valores[2],
        valores[0] + valores[1] + valores[2] + valores[3],
        datos["real_nov"],
    ]
    for i, nivel in enumerate(niveles_cierre):
        ax.plot(
            [x[i] + ancho / 2, x[i + 1] - ancho / 2],
            [nivel, nivel],
            color="#94A3B8",
            linestyle=":",
            linewidth=1.1,
            zorder=2,
        )

    for i, val in enumerate(valores):
        tope = bottoms[i] + heights[i]
        if i in (0, len(valores) - 1):
            txt = f"${fmt_es(val, 2)}"
            y_txt = tope + 2200
            color_txt = "#111827"
            peso = "bold"
        else:
            txt = f"-${fmt_es(abs(val), 2)}"
            offset = 3200 if i == 2 else (7600 if i == 3 else 2200)
            y_txt = tope + offset
            color_txt = PALETA["neg"]
            peso = "bold"
            if i in (2, 3):
                ax.annotate(
                    "",
                    xy=(x[i], tope + 400),
                    xytext=(x[i], y_txt - 900),
                    arrowprops={"arrowstyle": "-", "color": "#94A3B8", "lw": 0.9},
                )
        ax.text(
            x[i],
            y_txt,
            txt,
            ha="center",
            va="bottom",
            fontsize=9.5,
            fontweight=peso,
            color=color_txt,
        )

    var_fin = (datos["fin_nov"] / datos["fin_oct"] - 1) * 100
    var_real = (datos["real_nov"] / datos["real_oct"] - 1) * 100
    sobreest = datos["fin_nov"] - datos["real_nov"]

    resumen_box = (
        f"Octubre -> Noviembre 2026\n"
        f"• Finanzas crudo: ${fmt_es(datos['fin_oct'], 0)} -> ${fmt_es(datos['fin_nov'], 0)} ({fmt_es(var_fin, 2, signo=True)}%)\n"
        f"• Venta Neta real: ${fmt_es(datos['real_oct'], 0)} -> ${fmt_es(datos['real_nov'], 0)} ({fmt_es(var_real, 2, signo=True)}%)\n"
        f"• Sobreestimacion Nov: +${fmt_es(sobreest, 2)}"
    )
    ax.text(
        0.985,
        0.04,
        resumen_box,
        transform=ax.transAxes,
        ha="right",
        va="bottom",
        fontsize=8.8,
        color="#1F2937",
        bbox={"boxstyle": "round,pad=0.55", "facecolor": PALETA["fondo_caja"], "edgecolor": "#CBD5E1", "lw": 0.9},
    )

    ax.set_xticks(x)
    ax.set_xticklabels(etiquetas, fontsize=9)
    ax.set_ylim(0, datos["fin_nov"] * 1.18)
    ax.yaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"${fmt_es(v, 0)}"))
    ax.set_ylabel("Monto sin IVA (USD / nominal en cifra cruda)", fontsize=9.5, color="#374151")

    fig.suptitle(
        f"Noviembre se sobreestimo en ${fmt_es(sobreest, 0)}: la venta real cayo {fmt_es(abs(var_real), 2)}%, no subio {fmt_es(var_fin, 2)}%",
        x=0.06,
        y=0.97,
        ha="left",
        fontsize=12.8,
        fontweight="bold",
        color="#111827",
    )
    fig.text(
        0.06,
        0.915,
        "Conciliacion paso a paso de la cifra de Finanzas hasta Venta Neta sin IVA real en USD (Noviembre 2026)",
        fontsize=9.8,
        color=PALETA["gris"],
    )
    fig.text(
        0.06,
        0.015,
        "Fuente: ventas_oct_nov_2026.csv, maestro_productos.csv y tasas_bcv.csv | Supermercados Gama (Oct-Nov 2026)",
        fontsize=8.0,
        color=PALETA["gris"],
    )

    plt.subplots_adjust(left=0.10, right=0.97, top=0.84, bottom=0.14)
    fig.savefig(ruta_salida, dpi=300)
    plt.close(fig)


def graficar_vpd_sucursales(
    df_suc: pd.DataFrame,
    kpis: dict[str, float],
    ruta_salida: Path,
) -> None:
    """Grafico 2: VPD (USD/dia operado) por sucursal Oct vs Nov, destacando S003, S008 y SSS."""
    df_plot = df_suc.sort_values("vpd_nov", ascending=False).reset_index(drop=True)

    etiquetas_y = []
    for _, r in df_plot.iterrows():
        nota = ""
        if r["id_sucursal"] == "S003":
            nota = "  [20d en Nov]"
        elif r["id_sucursal"] == "S008":
            nota = "  [Apertura 15d]"
        etiquetas_y.append(f"{r['id_sucursal']} · {r['nombre_corto']} ({r['formato']}){nota}")

    y = np.arange(len(df_plot))
    alto = 0.36

    fig, ax = plt.subplots(figsize=(11.5, 6.6), facecolor="white")
    aplicar_estilo_base(ax, eje_grid="x")

    vpd_oct_vals = df_plot["vpd_oct"].fillna(0.0).to_numpy(dtype=float)
    vpd_nov_vals = df_plot["vpd_nov"].fillna(0.0).to_numpy(dtype=float)

    ax.barh(y - alto / 2, vpd_oct_vals, height=alto, color=PALETA["oct"], label="Octubre 2026 (VPD)")
    ax.barh(y + alto / 2, vpd_nov_vals, height=alto, color=PALETA["nov"], label="Noviembre 2026 (VPD)")

    max_vpd = max(float(vpd_oct_vals.max()), float(vpd_nov_vals.max()))
    for idx, r in df_plot.iterrows():
        v_oct = r["vpd_oct"]
        v_nov = r["vpd_nov"]
        if pd.notna(v_oct):
            ax.text(
                v_oct + max_vpd * 0.012,
                idx - alto / 2,
                f"${fmt_es(v_oct, 0)}",
                va="center",
                ha="left",
                fontsize=8.5,
                color=PALETA["gris"],
            )
        ax.text(
            v_nov + max_vpd * 0.012,
            idx + alto / 2,
            f"${fmt_es(v_nov, 0)}",
            va="center",
            ha="left",
            fontsize=8.8,
            fontweight="bold",
            color="#111827",
        )

        x_badge = max(0.0 if pd.isna(v_oct) else float(v_oct), float(v_nov)) + max_vpd * 0.13
        if pd.isna(r["var_vpd_pct"]):
            ax.text(
                x_badge,
                idx,
                "Nueva (Nov)",
                va="center",
                ha="left",
                fontsize=8.8,
                fontweight="bold",
                color=PALETA["acento"],
            )
        else:
            var = float(r["var_vpd_pct"])
            color_var = PALETA["pos"] if var >= 0 else PALETA["neg"]
            ax.text(
                x_badge,
                idx,
                f"{fmt_es(var, 1, signo=True)}%",
                va="center",
                ha="left",
                fontsize=9.2,
                fontweight="bold",
                color=color_var,
            )

    caja_sss = (
        "Resumen Cadena vs. SSS (Venta Neta USD)\n"
        f"• Total Mensual (8 tdas): {fmt_es(kpis['var_tot_pct'], 2, signo=True)}%\n"
        f"• VPD Calendario (31d vs 30d): {fmt_es(kpis['var_vpd_cal_pct'], 2, signo=True)}%\n"
        f"• SSS Estricto (6 tdas · VPD): {fmt_es(kpis['var_vpd_sss6_pct'], 2, signo=True)}%\n"
        f"• Red Existente (7 tdas · Suma VPD): {fmt_es(kpis['var_vpd_ex7_pct'], 2, signo=True)}%"
    )
    ax.text(
        0.985,
        0.04,
        caja_sss,
        transform=ax.transAxes,
        ha="right",
        va="bottom",
        fontsize=8.8,
        color="#1F2937",
        bbox={"boxstyle": "round,pad=0.55", "facecolor": PALETA["fondo_caja"], "edgecolor": "#CBD5E1", "lw": 0.9},
    )

    ax.set_yticks(y)
    ax.set_yticklabels(etiquetas_y, fontsize=9.2)
    ax.invert_yaxis()
    ax.set_xlim(0, max_vpd * 1.34)
    ax.xaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"${fmt_es(v, 0)}"))
    ax.set_xlabel("Venta Promedio Diaria sin IVA (USD / dia operado real)", fontsize=9.5, color="#374151")
    ax.legend(loc="upper right", frameon=False, fontsize=9.2, ncol=2)

    signo_sss = "crecio" if kpis["var_vpd_sss6_pct"] >= 0 else "cayo"
    fig.suptitle(
        f"En ritmo diario comparable (SSS), la cadena {signo_sss} {fmt_es(kpis['var_vpd_sss6_pct'], 2, signo=True)}% — el cierre parcial de S003 explica la caida mensual",
        x=0.05,
        y=0.97,
        ha="left",
        fontsize=12.0,
        fontweight="bold",
        color="#111827",
    )
    fig.text(
        0.05,
        0.918,
        "Venta Promedio Diaria (VPD) por sucursal: Octubre vs. Noviembre 2026 (normalizada por dias operados reales)",
        fontsize=9.6,
        color=PALETA["gris"],
    )
    fig.text(
        0.05,
        0.015,
        "Nota: SSS Estricto incluye las 6 sucursales con operacion completa (31d Oct / 30d Nov); excluye S003 (cerrada 01-10 nov) y S008 (apertura 16-nov).",
        fontsize=7.9,
        color=PALETA["gris"],
    )

    plt.subplots_adjust(left=0.31, right=0.97, top=0.85, bottom=0.12)
    fig.savefig(ruta_salida, dpi=300)
    plt.close(fig)


def graficar_productividad_m2_extra(
    df_suc: pd.DataFrame,
    kpis: dict[str, float],
    ruta_salida: Path,
) -> None:
    """Grafico 3 [APORTE ADICIONAL]: Productividad por m2 de piso (USD / m2 / dia operado)."""
    df_plot = df_suc.sort_values("usd_m2_dia_nov", ascending=False).reset_index(drop=True)
    etiquetas_y = [
        f"{r['id_sucursal']} · {r['nombre_corto']} ({r['formato']} · {int(r['m2_piso'])} m²)"
        for _, r in df_plot.iterrows()
    ]

    y = np.arange(len(df_plot))
    alto = 0.36

    fig, ax = plt.subplots(figsize=(11.4, 6.4), facecolor="white")
    aplicar_estilo_base(ax, eje_grid="x")

    oct_vals = df_plot["usd_m2_dia_oct"].fillna(0.0).to_numpy(dtype=float)
    nov_vals = df_plot["usd_m2_dia_nov"].fillna(0.0).to_numpy(dtype=float)

    ax.barh(y - alto / 2, oct_vals, height=alto, color=PALETA["oct"], label="Octubre 2026")
    ax.barh(y + alto / 2, nov_vals, height=alto, color=PALETA["nov"], label="Noviembre 2026")

    prom_nov = kpis["prom_m2_dia_nov"]
    ax.axvline(prom_nov, color=PALETA["neg"], linestyle="--", linewidth=1.2, zorder=4)
    ax.text(
        prom_nov + 0.012,
        len(df_plot) - 0.55,
        f"Promedio cadena Nov:\n${fmt_es(prom_nov, 3)} / m² / dia",
        fontsize=8.6,
        fontweight="bold",
        color=PALETA["neg"],
        va="bottom",
        ha="left",
        bbox={"boxstyle": "round,pad=0.35", "facecolor": "white", "edgecolor": PALETA["neg"], "alpha": 0.92, "lw": 0.7},
    )

    max_val = max(float(oct_vals.max()), float(nov_vals.max()))
    for idx, r in df_plot.iterrows():
        v_oct = r["usd_m2_dia_oct"]
        v_nov = r["usd_m2_dia_nov"]
        if pd.notna(v_oct):
            ax.text(
                v_oct + max_val * 0.012,
                idx - alto / 2,
                f"${fmt_es(v_oct, 3)}",
                va="center",
                ha="left",
                fontsize=8.3,
                color=PALETA["gris"],
            )
        ax.text(
            v_nov + max_val * 0.012,
            idx + alto / 2,
            f"${fmt_es(v_nov, 3)}",
            va="center",
            ha="left",
            fontsize=8.8,
            fontweight="bold",
            color="#111827",
        )

    lider = df_plot.iloc[0]
    ax.set_yticks(y)
    ax.set_yticklabels(etiquetas_y, fontsize=9.1)
    ax.invert_yaxis()
    ax.set_xlim(0, max_val * 1.24)
    ax.xaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"${fmt_es(v, 2)}"))
    ax.set_xlabel("Venta Neta sin IVA por metro cuadrado de piso y dia operado (USD / m² / dia)", fontsize=9.3, color="#374151")
    ax.legend(loc="upper right", frameon=False, fontsize=9.2, ncol=2)

    fig.suptitle(
        f"[Aporte adicional] {lider['id_sucursal']} {lider['nombre_corto']} ({lider['formato']}) lidera eficiencia con ${fmt_es(lider['usd_m2_dia_nov'], 3)}/m²/dia en Nov",
        x=0.05,
        y=0.97,
        ha="left",
        fontsize=11.8,
        fontweight="bold",
        color="#111827",
    )
    fig.text(
        0.05,
        0.916,
        "Productividad por piso de venta (USD / m² / dia operado) por sucursal y formato: Octubre vs. Noviembre 2026",
        fontsize=9.6,
        color=PALETA["gris"],
    )
    fig.text(
        0.05,
        0.015,
        "[Aporte adicional al enunciado] Normaliza la venta diaria usando m2_piso de maestro_sucursales.csv y dias operados reales.",
        fontsize=7.9,
        color=PALETA["gris"],
    )

    plt.subplots_adjust(left=0.33, right=0.97, top=0.85, bottom=0.12)
    fig.savefig(ruta_salida, dpi=300)
    plt.close(fig)


def main() -> None:
    """Orquesta el analisis de la Parte B.1 y exporta los 3 graficos definitivos a 300 DPI."""
    reporte = ReporteTexto(ARCHIVO_REPORTE)
    reporte.titulo("REPORTE PARTE B.1: SUCURSALES, DIAS OPERADOS, SSS Y M2 (SPRINT 3)")
    reporte.escribir(f"Fecha de ejecucion: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    con = conectar_y_cargar()
    datos_cascada = obtener_datos_cascada_noviembre(con)
    df_suc, kpis = analizar_sucursales_y_sss(con, reporte)
    con.close()

    CARPETA_GRAFICOS.mkdir(parents=True, exist_ok=True)
    r1 = CARPETA_GRAFICOS / "01_cascada_conciliacion_nov.png"
    r2 = CARPETA_GRAFICOS / "02_vpd_sucursales_oct_vs_nov.png"
    r3 = CARPETA_GRAFICOS / "03_productividad_m2_extra.png"

    graficar_cascada_noviembre(datos_cascada, r1)
    graficar_vpd_sucursales(df_suc, kpis, r2)
    graficar_productividad_m2_extra(df_suc, kpis, r3)

    reporte.titulo("GRAFICOS DEFINITIVOS GENERADOS (300 DPI - PALETA CORPORATIVA 2A)")
    reporte.escribir(f"  - {r1}")
    reporte.escribir(f"  - {r2}")
    reporte.escribir(f"  - {r3}")
    reporte.guardar()


if __name__ == "__main__":
    main()