"""
Sprint 2 - ETL reproducible, pruebas de integridad y conciliacion de Finanzas.

Proposito de negocio:
    Construye las 5 tablas limpias en formato Parquet usando las reglas
    acordadas tras la auditoria cruda (Sprint 1):
      1) maestro_productos: conserva unicamente estado_catalogo = 'ACTIVO'
         para eliminar la duplicacion 1:N (P0001, P0009, P0017).
      2) tasas_bcv: conversion cambiaria de VES a USD usando la tasa exacta
         de la fecha de cada transaccion.
      3) ventas: elimina duplicados exactos de fila, excluye registros
         ERROR_TIMEOUT_POS y conserva CLI_GENERICO_CAJA marcado mediante
         la bandera booleana es_cliente_fidelizado.
      4) inventario y sucursales: tipado estricto y validacion 1:1.

    Ademas, reproduce y concilia en cascada las cifras reportadas por
    Finanzas ($107.367,21 en Octubre y $119.012,07 en Noviembre) hasta llegar
    a la Venta Neta sin IVA real en USD y el Margen Bruto ($ y %).

Salidas:
    - 5 archivos Parquet en salidas/datos_procesados/ (ignorados en Git).
    - Resumen en consola y copia en salidas/reportes/02_etl_conciliacion.txt
      (ignorada en Git).

Uso:
    python src/02_etl_limpieza.py
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sys
import duckdb


# Rutas relativas a la ubicacion del script para asegurar reproducibilidad
RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
CARPETA_DATOS = RAIZ_PROYECTO / "datos"
CARPETA_PROCESADOS = RAIZ_PROYECTO / "salidas" / "datos_procesados"
CARPETA_REPORTES = RAIZ_PROYECTO / "salidas" / "reportes"
ARCHIVO_REPORTE = CARPETA_REPORTES / "02_etl_conciliacion.txt"

ARCHIVOS_ENTRADA: dict[str, str] = {
    "ventas_raw": "ventas_oct_nov_2026.csv",
    "productos_raw": "maestro_productos.csv",
    "sucursales_raw": "maestro_sucursales.csv",
    "tasas_raw": "tasas_bcv.csv",
    "inventario_raw": "inventario_cierre_nov2026.csv",
}

# Cifras de referencia de Finanzas citadas en el enunciado para conciliacion
FINANZAS_OCT_REF = 107367.21
FINANZAS_NOV_REF = 119012.07


class ReporteETL:
    """Acumula la salida de consola para imprimirla y guardarla en disco."""

    def __init__(self, ruta_salida: Path) -> None:
        self.ruta_salida = ruta_salida
        self.lineas: list[str] = []

    def escribir(self, texto: str = "") -> None:
        """Registra e imprime una linea tolerando codificaciones de Windows."""
        self.lineas.append(texto)
        try:
            print(texto)
        except UnicodeEncodeError:
            enc = sys.stdout.encoding or "utf-8"
            print(texto.encode(enc, errors="replace").decode(enc, errors="replace"))

    def titulo(self, texto: str) -> None:
        """Agrega un encabezado de seccion principal."""
        borde = "=" * 82
        self.escribir("")
        self.escribir(borde)
        self.escribir(texto)
        self.escribir(borde)

    def subtitulo(self, texto: str) -> None:
        """Agrega un encabezado de subseccion."""
        self.escribir("")
        self.escribir(f"--- {texto} ---")

    def guardar(self) -> None:
        """Escribe el reporte completo en UTF-8."""
        self.ruta_salida.parent.mkdir(parents=True, exist_ok=True)
        self.ruta_salida.write_text("\n".join(self.lineas) + "\n", encoding="utf-8")


def q_ident(nombre: str) -> str:
    """Escapa identificadores SQL con comillas dobles."""
    return '"' + nombre.replace('"', '""') + '"'


def q_str(valor: str) -> str:
    """Escapa literales de texto SQL con comillas simples."""
    return "'" + valor.replace("'", "''") + "'"


def formatear_tabla(columnas: list[str], filas: list[tuple], max_ancho: int = 38) -> str:
    """Renderiza una tabla alineada en texto plano."""
    if not columnas:
        return "(sin columnas)"
    if not filas:
        return "(0 filas)"

    matriz: list[list[str]] = []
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

    separador = "-+-".join("-" * a for a in anchos)
    encabezado = " | ".join(columnas[i].ljust(anchos[i]) for i in range(len(columnas)))
    cuerpo = [
        " | ".join(fila_txt[i].ljust(anchos[i]) for i in range(len(columnas)))
        for fila_txt in matriz
    ]
    return "\n".join([encabezado, separador, *cuerpo])


def ejecutar_y_mostrar(
    con: duckdb.DuckDBPyConnection,
    sql: str,
    reporte: ReporteETL,
    max_ancho: int = 38,
) -> list[tuple]:
    """Ejecuta una consulta DuckDB, imprime el resultado y devuelve las filas."""
    cursor = con.execute(sql)
    columnas = [d[0] for d in cursor.description]
    filas = cursor.fetchall()
    reporte.escribir(formatear_tabla(columnas, filas, max_ancho=max_ancho))
    return filas


def cargar_tablas_crudas(con: duckdb.DuckDBPyConnection, reporte: ReporteETL) -> None:
    """Carga los 5 CSV originales en DuckDB y valida encabezados limpios."""
    faltantes = [
        archivo for archivo in ARCHIVOS_ENTRADA.values()
        if not (CARPETA_DATOS / archivo).exists()
    ]
    if faltantes:
        raise FileNotFoundError(f"Faltan archivos requeridos en datos/: {faltantes}")

    for tabla, archivo in ARCHIVOS_ENTRADA.items():
        ruta = (CARPETA_DATOS / archivo).as_posix()
        con.execute(
            f"""
            CREATE OR REPLACE TABLE {q_ident(tabla)} AS
            SELECT * FROM read_csv_auto(
                {q_str(ruta)},
                header=true,
                delim=',',
                encoding='utf-8'
            )
            """
        )
        # [APORTE ADICIONAL] Valida que ningun encabezado conserve BOM ni espacios
        cols = [r[0] for r in con.execute(f"DESCRIBE {q_ident(tabla)}").fetchall()]
        assert all(c == c.strip() and not c.startswith("\ufeff") for c in cols), (
            f"Encabezados sucios detectados en {tabla}: {cols}"
        )

    reporte.escribir("Carga inicial completada: 5 tablas crudas con encabezados verificados.")


def construir_dimensiones_y_hechos(con: duckdb.DuckDBPyConnection) -> None:
    """
    Aplica las reglas de limpieza acordadas y genera las 5 tablas limpias.
    Se conserva trazabilidad de cada paso mediante tablas intermedias en memoria.
    """
    # Regla 1A: conservar solo catalogo ACTIVO evita multiplicar filas en cruces 1:N
    con.execute(
        """
        CREATE OR REPLACE TABLE productos_limpios AS
        SELECT
            TRIM(CAST(id_producto AS VARCHAR)) AS id_producto,
            TRIM(CAST(descripcion AS VARCHAR)) AS descripcion,
            TRIM(CAST(id_categoria AS VARCHAR)) AS id_categoria,
            TRIM(CAST(categoria AS VARCHAR)) AS categoria,
            TRIM(CAST(gerencia AS VARCHAR)) AS gerencia,
            TRIM(CAST(unidad_medida AS VARCHAR)) AS unidad_medida,
            CAST(costo_unitario_usd AS DOUBLE) AS costo_unitario_usd,
            CAST(precio_ref_sin_iva_usd AS DOUBLE) AS precio_ref_sin_iva_usd,
            CAST(tasa_iva AS DOUBLE) AS tasa_iva,
            TRIM(CAST(estado_catalogo AS VARCHAR)) AS estado_catalogo,
            CAST(fecha_actualizacion AS DATE) AS fecha_actualizacion
        FROM productos_raw
        WHERE TRIM(CAST(estado_catalogo AS VARCHAR)) = 'ACTIVO'
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE sucursales_limpias AS
        SELECT
            TRIM(CAST(id_sucursal AS VARCHAR)) AS id_sucursal,
            TRIM(CAST(nombre_sucursal AS VARCHAR)) AS nombre_sucursal,
            TRIM(CAST(formato AS VARCHAR)) AS formato,
            CAST(m2_piso AS INTEGER) AS m2_piso,
            TRIM(CAST(zona AS VARCHAR)) AS zona
        FROM sucursales_raw
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE tasas_limpias AS
        SELECT
            CAST(fecha AS DATE) AS fecha,
            CAST(tasa_bcv_bs_usd AS DOUBLE) AS tasa_bcv_bs_usd
        FROM tasas_raw
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE inventario_limpio AS
        SELECT
            CAST(fecha_corte AS DATE) AS fecha_corte,
            TRIM(CAST(id_sucursal AS VARCHAR)) AS id_sucursal,
            TRIM(CAST(id_producto AS VARCHAR)) AS id_producto,
            CAST(stock_disponible AS DOUBLE) AS stock_disponible,
            CAST(stock_en_transito AS DOUBLE) AS stock_en_transito,
            TRIM(CAST(unidad_medida AS VARCHAR)) AS unidad_medida
        FROM inventario_raw
        """
    )

    # Identifica exactamente cuales filas son duplicados de fila completa para trazabilidad
    con.execute(
        """
        CREATE OR REPLACE TABLE ventas_numeradas AS
        SELECT
            TRIM(CAST(id_transaccion AS VARCHAR)) AS id_transaccion,
            CAST(fecha AS DATE) AS fecha,
            TRIM(CAST(id_sucursal AS VARCHAR)) AS id_sucursal,
            TRIM(CAST(id_cliente AS VARCHAR)) AS id_cliente,
            TRIM(CAST(id_producto AS VARCHAR)) AS id_producto,
            CAST(cantidad AS DOUBLE) AS cantidad,
            TRIM(CAST(moneda_registro AS VARCHAR)) AS moneda_registro,
            CAST(monto_sin_iva AS DOUBLE) AS monto_sin_iva_orig,
            CAST(monto_iva AS DOUBLE) AS monto_iva_orig,
            CAST(monto_con_iva AS DOUBLE) AS monto_con_iva_orig,
            TRIM(CAST(metodo_pago AS VARCHAR)) AS metodo_pago,
            TRIM(CAST(estado_transaccion AS VARCHAR)) AS estado_transaccion,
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
            ) AS rn_duplicado
        FROM ventas_raw
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE ventas_dedup AS
        SELECT * EXCLUDE (rn_duplicado)
        FROM ventas_numeradas
        WHERE rn_duplicado = 1
        """
    )

    # Reglas 2A y 3: excluir ERROR_TIMEOUT_POS, convertir VES con tasa BCV diaria,
    # conservar CLI_GENERICO_CAJA identificado con es_cliente_fidelizado y enriquecer 1:1.
    con.execute(
        """
        CREATE OR REPLACE TABLE ventas_limpias AS
        SELECT
            v.id_transaccion,
            v.fecha,
            STRFTIME(v.fecha, '%Y-%m') AS mes,
            v.id_sucursal,
            s.nombre_sucursal,
            s.formato,
            s.m2_piso,
            s.zona,
            v.id_cliente,
            (v.id_cliente <> 'CLI_GENERICO_CAJA') AS es_cliente_fidelizado,
            v.id_producto,
            p.descripcion,
            p.id_categoria,
            p.categoria,
            p.gerencia,
            p.unidad_medida,
            v.cantidad,
            v.moneda_registro,
            v.metodo_pago,
            v.estado_transaccion,
            t.tasa_bcv_bs_usd,
            v.monto_sin_iva_orig,
            v.monto_iva_orig,
            v.monto_con_iva_orig,
            CASE
                WHEN v.moneda_registro = 'USD' THEN v.monto_sin_iva_orig
                WHEN v.moneda_registro = 'VES' THEN v.monto_sin_iva_orig / t.tasa_bcv_bs_usd
                ELSE NULL
            END AS monto_sin_iva_usd,
            CASE
                WHEN v.moneda_registro = 'USD' THEN v.monto_iva_orig
                WHEN v.moneda_registro = 'VES' THEN v.monto_iva_orig / t.tasa_bcv_bs_usd
                ELSE NULL
            END AS monto_iva_usd,
            CASE
                WHEN v.moneda_registro = 'USD' THEN v.monto_con_iva_orig
                WHEN v.moneda_registro = 'VES' THEN v.monto_con_iva_orig / t.tasa_bcv_bs_usd
                ELSE NULL
            END AS monto_con_iva_usd,
            p.costo_unitario_usd,
            p.precio_ref_sin_iva_usd,
            p.tasa_iva,
            v.cantidad * p.costo_unitario_usd AS costo_total_usd,
            (
                CASE
                    WHEN v.moneda_registro = 'USD' THEN v.monto_sin_iva_orig
                    WHEN v.moneda_registro = 'VES' THEN v.monto_sin_iva_orig / t.tasa_bcv_bs_usd
                    ELSE NULL
                END
            ) - (v.cantidad * p.costo_unitario_usd) AS margen_bruto_usd,
            (
                CASE
                    WHEN v.moneda_registro = 'USD' THEN v.monto_sin_iva_orig
                    WHEN v.moneda_registro = 'VES' THEN v.monto_sin_iva_orig / t.tasa_bcv_bs_usd
                    ELSE NULL
                END
            ) / v.cantidad AS precio_unitario_usd
        FROM ventas_dedup v
        LEFT JOIN productos_limpios p ON v.id_producto = p.id_producto
        LEFT JOIN sucursales_limpias s ON v.id_sucursal = s.id_sucursal
        LEFT JOIN tasas_limpias t ON v.fecha = t.fecha
        WHERE v.estado_transaccion = 'COMPLETADA'
        """
    )


def validar_integridad(con: duckdb.DuckDBPyConnection, reporte: ReporteETL) -> None:
    """
    [APORTE ADICIONAL] Suite automatizada de pruebas assert sobre las tablas limpias.
    Detiene el pipeline de inmediato si se rompe alguna regla critica de negocio.
    """
    reporte.titulo("[APORTE ADICIONAL] PRUEBAS AUTOMATIZADAS DE INTEGRIDAD (ASSERT)")

    # 1. Unicidad y vigencia del catalogo de productos
    p_rows, p_unicos, p_min_f, p_max_f, p_inv = con.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT id_producto),
            MIN(fecha_actualizacion),
            MAX(fecha_actualizacion),
            COUNT(*) FILTER (
                WHERE costo_unitario_usd <= 0
                   OR precio_ref_sin_iva_usd <= 0
                   OR tasa_iva NOT IN (0.0, 0.08, 0.16)
            )
        FROM productos_limpios
        """
    ).fetchone()
    assert p_rows == 40 and p_unicos == 40, f"Catalogo invalido: {p_rows} filas / {p_unicos} unicos"
    assert str(p_min_f) == "2026-10-01" and str(p_max_f) == "2026-10-01", (
        f"Fechas de actualizacion inesperadas en catalogo activo: {p_min_f} .. {p_max_f}"
    )
    assert p_inv == 0, f"Productos con costo, precio ref o IVA invalidos: {p_inv}"

    # 2. Maestro de sucursales
    s_rows, s_unicos, s_m2_inv = con.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT id_sucursal),
            COUNT(*) FILTER (WHERE m2_piso <= 0)
        FROM sucursales_limpias
        """
    ).fetchone()
    assert s_rows == 8 and s_unicos == 8 and s_m2_inv == 0, "Maestro de sucursales inconsistente"

    # 3. Calendario continuo de tasas BCV (61 dias entre Oct y Nov 2026)
    t_rows, t_unicos, t_span, t_inv = con.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT fecha),
            DATEDIFF('day', MIN(fecha), MAX(fecha)) + 1,
            COUNT(*) FILTER (WHERE tasa_bcv_bs_usd <= 0)
        FROM tasas_limpias
        """
    ).fetchone()
    assert t_rows == 61 and t_unicos == 61 and t_span == 61 and t_inv == 0, (
        f"Tasas BCV incompletas o invalidas: filas={t_rows}, span={t_span}, inv={t_inv}"
    )

    # 4. Inventario 1:1 con maestros y coherencia de unidad de medida
    i_rows, i_unicos, i_neg, i_huerf, i_un_dif = con.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT (i.id_sucursal || '|' || i.id_producto)),
            COUNT(*) FILTER (WHERE i.stock_disponible < 0 OR i.stock_en_transito < 0),
            COUNT(*) FILTER (WHERE p.id_producto IS NULL OR s.id_sucursal IS NULL),
            COUNT(*) FILTER (WHERE i.unidad_medida <> p.unidad_medida)
        FROM inventario_limpio i
        LEFT JOIN productos_limpios p ON i.id_producto = p.id_producto
        LEFT JOIN sucursales_limpias s ON i.id_sucursal = s.id_sucursal
        """
    ).fetchone()
    assert i_rows == 320 and i_unicos == 320, "Inventario no cumple unicidad 8x40"
    assert i_neg == 0 and i_huerf == 0 and i_un_dif == 0, (
        f"Inventario inconsistente: neg={i_neg}, huerf={i_huerf}, dif_unidad={i_un_dif}"
    )

    # 5. Conservacion de filas y unicidad en ventas_limpias
    n_raw = con.execute("SELECT COUNT(*) FROM ventas_raw").fetchone()[0]
    n_dup = con.execute("SELECT COUNT(*) FROM ventas_numeradas WHERE rn_duplicado > 1").fetchone()[0]
    n_timeout_dedup = con.execute(
        "SELECT COUNT(*) FROM ventas_dedup WHERE estado_transaccion <> 'COMPLETADA'"
    ).fetchone()[0]
    v_rows, v_unicos, v_no_comp, v_fuera, v_num_inv, v_huerf, v_dif_iva = con.execute(
        """
        SELECT
            COUNT(*),
            COUNT(DISTINCT (id_transaccion || '|' || id_producto)),
            COUNT(*) FILTER (WHERE estado_transaccion <> 'COMPLETADA'),
            COUNT(*) FILTER (WHERE fecha < DATE '2026-10-01' OR fecha > DATE '2026-11-30'),
            COUNT(*) FILTER (WHERE cantidad <= 0 OR monto_sin_iva_usd <= 0 OR costo_unitario_usd <= 0),
            COUNT(*) FILTER (WHERE descripcion IS NULL OR nombre_sucursal IS NULL OR tasa_bcv_bs_usd IS NULL),
            COUNT(*) FILTER (WHERE ABS(monto_con_iva_usd - (monto_sin_iva_usd + monto_iva_usd)) > 0.02)
        FROM ventas_limpias
        """
    ).fetchone()
    assert v_rows == n_raw - n_dup - n_timeout_dedup, (
        f"No cuadra conservacion de filas: {v_rows} vs {n_raw - n_dup - n_timeout_dedup}"
    )
    assert v_rows == v_unicos, f"Persisten duplicados (id_transaccion, id_producto): {v_rows - v_unicos}"
    assert v_no_comp == 0 and v_fuera == 0 and v_num_inv == 0 and v_huerf == 0, (
        f"Fallo de calidad en ventas_limpias: no_comp={v_no_comp}, fuera={v_fuera}, "
        f"num_inv={v_num_inv}, huerf={v_huerf}"
    )
    assert v_dif_iva == 0, f"Inconsistencia fiscal > $0.02 en {v_dif_iva} filas"

    # 6. Cero nulos en todas las columnas de las 5 tablas limpias
    for tabla in [
        "productos_limpios",
        "sucursales_limpias",
        "tasas_limpias",
        "inventario_limpio",
        "ventas_limpias",
    ]:
        cols = [r[0] for r in con.execute(f"DESCRIBE {q_ident(tabla)}").fetchall()]
        expresion_nulos = " + ".join(
            f"COUNT(*) FILTER (WHERE {q_ident(c)} IS NULL)" for c in cols
        )
        total_nulos = con.execute(f"SELECT {expresion_nulos} FROM {q_ident(tabla)}").fetchone()[0]
        assert total_nulos == 0, f"Se encontraron {total_nulos} valores NULL en {tabla}"

    # 7. Verificacion diagnostica de coherencia ticket e IVA contra catalogo (informativo)
    tickets_inconsist = con.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT id_transaccion
            FROM ventas_limpias
            GROUP BY id_transaccion
            HAVING COUNT(DISTINCT fecha) > 1
                OR COUNT(DISTINCT id_sucursal) > 1
                OR COUNT(DISTINCT id_cliente) > 1
                OR COUNT(DISTINCT metodo_pago) > 1
        )
        """
    ).fetchone()[0]
    iva_dif_catalogo = con.execute(
        """
        SELECT
            COUNT(*) FILTER (WHERE ABS(monto_iva_usd - (monto_sin_iva_usd * tasa_iva)) > 0.02) AS dif_02,
            COUNT(*) FILTER (WHERE ABS(monto_iva_usd - (monto_sin_iva_usd * tasa_iva)) > 0.05) AS dif_05,
            ROUND(MAX(ABS(monto_iva_usd - (monto_sin_iva_usd * tasa_iva))), 4) AS max_dif
        FROM ventas_limpias
        """
    ).fetchone()

    reporte.escribir(
        f"[OK] productos_limpios: {p_rows} SKUs activos unicos (2026-10-01), costos y tasas IVA validos."
    )
    reporte.escribir(
        f"[OK] sucursales_limpias: {s_rows} sucursales unicas con m2_piso > 0."
    )
    reporte.escribir(
        f"[OK] tasas_limpias: {t_rows} dias continuos (2026-10-01 a 2026-11-30)."
    )
    reporte.escribir(
        f"[OK] inventario_limpio: {i_rows} registros (8x40), cero negativos y unidad_medida coincidente."
    )
    reporte.escribir(
        f"[OK] ventas_limpias: {v_rows:,} filas ({n_raw:,} crudas - {n_dup} dup - {n_timeout_dedup} timeouts), "
        f"cero duplicados/nulos/huerfanos/descuadres fiscales."
    )
    reporte.escribir(
        f"[INFO] Tickets con >1 fecha/sucursal/cliente/metodo_pago: {tickets_inconsist}"
    )
    reporte.escribir(
        f"[INFO] Diferencias IVA vs (monto_sin_iva_usd * tasa_iva): "
        f">0.02 USD = {iva_dif_catalogo[0]} | >0.05 USD = {iva_dif_catalogo[1]} | max = {iva_dif_catalogo[2]} USD"
    )


def exportar_tablas_parquet(con: duckdb.DuckDBPyConnection, reporte: ReporteETL) -> None:
    """Exporta las 5 tablas limpias a Parquet y verifica lectura de vuelta."""
    reporte.subtitulo("Exportacion a Parquet (salidas/datos_procesados/)")
    CARPETA_PROCESADOS.mkdir(parents=True, exist_ok=True)
    filas_resumen = []

    for tabla in [
        "ventas_limpias",
        "productos_limpios",
        "sucursales_limpias",
        "tasas_limpias",
        "inventario_limpio",
    ]:
        ruta = CARPETA_PROCESADOS / f"{tabla}.parquet"
        con.execute(f"COPY {q_ident(tabla)} TO {q_str(ruta.as_posix())} (FORMAT PARQUET)")
        n_mem = con.execute(f"SELECT COUNT(*) FROM {q_ident(tabla)}").fetchone()[0]
        n_pq = con.execute(
            f"SELECT COUNT(*) FROM read_parquet({q_str(ruta.as_posix())})"
        ).fetchone()[0]
        assert n_mem == n_pq, f"Error de exportacion Parquet en {tabla}: {n_mem} vs {n_pq}"
        tam_kb = round(ruta.stat().st_size / 1024, 2)
        filas_resumen.append((f"{tabla}.parquet", n_pq, f"{tam_kb:.2f} KB"))

    reporte.escribir(formatear_tabla(["archivo", "filas", "tamano"], filas_resumen))


def reportar_conciliacion(con: duckdb.DuckDBPyConnection, reporte: ReporteETL) -> None:
    """
    Reproduce la cifra de Finanzas y concilia paso a paso hasta llegar a la
    Venta Neta sin IVA real en USD y el Margen Bruto ($ y %) por mes.
    """
    reporte.titulo("CONCILIACION DE LA CIFRA DE FINANZAS (PARTE A.2)")

    filas_cascada = con.execute(
        """
        WITH meses AS (
            SELECT '2026-10' AS mes UNION ALL SELECT '2026-11'
        ),
        p0_finanzas AS (
            SELECT
                STRFTIME(CAST(v.fecha AS DATE), '%Y-%m') AS mes,
                COUNT(*) AS filas_fin,
                SUM(CAST(v.monto_sin_iva AS DOUBLE)) AS monto_fin
            FROM ventas_raw v
            LEFT JOIN productos_raw p
                ON TRIM(CAST(v.id_producto AS VARCHAR)) = TRIM(CAST(p.id_producto AS VARCHAR))
            GROUP BY 1
        ),
        p1_sin_1n AS (
            SELECT
                STRFTIME(CAST(fecha AS DATE), '%Y-%m') AS mes,
                COUNT(*) AS filas_raw,
                SUM(CAST(monto_sin_iva AS DOUBLE)) AS monto_raw
            FROM ventas_raw
            GROUP BY 1
        ),
        p2_dups AS (
            SELECT
                STRFTIME(fecha, '%Y-%m') AS mes,
                COUNT(*) AS filas_dup,
                COUNT(*) FILTER (WHERE moneda_registro = 'VES') AS dup_ves,
                SUM(monto_sin_iva_orig) AS monto_dup_crudo
            FROM ventas_numeradas
            WHERE rn_duplicado > 1
            GROUP BY 1
        ),
        p3_timeouts AS (
            SELECT
                STRFTIME(fecha, '%Y-%m') AS mes,
                COUNT(*) AS filas_to,
                COUNT(*) FILTER (WHERE moneda_registro = 'VES') AS to_ves,
                SUM(monto_sin_iva_orig) AS monto_to_crudo
            FROM ventas_dedup
            WHERE estado_transaccion <> 'COMPLETADA'
            GROUP BY 1
        ),
        p4_fx AS (
            SELECT
                mes,
                COUNT(*) FILTER (WHERE moneda_registro = 'VES') AS filas_ves,
                SUM(monto_sin_iva_orig) FILTER (WHERE moneda_registro = 'VES') AS ves_orig,
                SUM(monto_sin_iva_usd) FILTER (WHERE moneda_registro = 'VES') AS ves_a_usd,
                SUM(monto_sin_iva_usd - monto_sin_iva_orig) FILTER (WHERE moneda_registro = 'VES') AS ajuste_fx
            FROM ventas_limpias
            GROUP BY 1
        ),
        p5_real AS (
            SELECT
                mes,
                COUNT(*) AS filas_limpias,
                COUNT(DISTINCT id_transaccion) AS tickets_unicos,
                SUM(monto_sin_iva_usd) AS venta_neta_usd,
                SUM(monto_iva_usd) AS iva_usd,
                SUM(monto_con_iva_usd) AS venta_con_iva_usd,
                SUM(costo_total_usd) AS cogs_usd,
                SUM(margen_bruto_usd) AS margen_usd
            FROM ventas_limpias
            GROUP BY 1
        )
        SELECT
            m.mes,
            p0.filas_fin, p0.monto_fin,
            p1.filas_raw, p1.monto_raw,
            p0.monto_fin - p1.monto_raw AS inflacion_1n,
            COALESCE(p2.filas_dup, 0) AS filas_dup,
            COALESCE(p2.dup_ves, 0) AS dup_ves,
            COALESCE(p2.monto_dup_crudo, 0.0) AS monto_dup,
            COALESCE(p3.filas_to, 0) AS filas_to,
            COALESCE(p3.to_ves, 0) AS to_ves,
            COALESCE(p3.monto_to_crudo, 0.0) AS monto_to,
            COALESCE(p4.filas_ves, 0) AS filas_ves,
            COALESCE(p4.ves_orig, 0.0) AS ves_orig,
            COALESCE(p4.ves_a_usd, 0.0) AS ves_a_usd,
            COALESCE(p4.ajuste_fx, 0.0) AS ajuste_fx,
            p5.filas_limpias, p5.tickets_unicos,
            p5.venta_neta_usd, p5.iva_usd, p5.venta_con_iva_usd,
            p5.cogs_usd, p5.margen_usd
        FROM meses m
        JOIN p0_finanzas p0 ON m.mes = p0.mes
        JOIN p1_sin_1n p1 ON m.mes = p1.mes
        LEFT JOIN p2_dups p2 ON m.mes = p2.mes
        LEFT JOIN p3_timeouts p3 ON m.mes = p3.mes
        LEFT JOIN p4_fx p4 ON m.mes = p4.mes
        JOIN p5_real p5 ON m.mes = p5.mes
        ORDER BY m.mes
        """
    ).fetchall()

    # Validacion algebraica exacta contra las cifras del enunciado
    por_mes = {fila[0]: fila for fila in filas_cascada}
    assert abs(por_mes["2026-10"][2] - FINANZAS_OCT_REF) <= 0.01, (
        f"Oct Finanzas no coincide: {por_mes['2026-10'][2]:.2f} vs {FINANZAS_OCT_REF:.2f}"
    )
    assert abs(por_mes["2026-11"][2] - FINANZAS_NOV_REF) <= 0.01, (
        f"Nov Finanzas no coincide: {por_mes['2026-11'][2]:.2f} vs {FINANZAS_NOV_REF:.2f}"
    )

    tabla_cascada = []
    for f in filas_cascada:
        (
            mes, filas_fin, monto_fin, filas_raw, monto_raw, inflacion_1n,
            filas_dup, dup_ves, monto_dup, filas_to, to_ves, monto_to,
            filas_ves, ves_orig, ves_a_usd, ajuste_fx,
            filas_limpias, tickets_unicos, venta_neta_usd, iva_usd,
            venta_con_iva_usd, cogs_usd, margen_usd,
        ) = f
        reconciliado = monto_fin - inflacion_1n - monto_dup - monto_to + ajuste_fx
        assert abs(reconciliado - venta_neta_usd) < 0.01, (
            f"Cascada descuadrada en {mes}: {reconciliado:.4f} vs {venta_neta_usd:.4f}"
        )
        tabla_cascada.append((
            mes,
            f"{filas_fin:,} | {monto_fin:,.2f}",
            f"-{filas_fin - filas_raw:,} | -{inflacion_1n:,.2f}",
            f"-{filas_dup} (VES:{dup_ves}) | -{monto_dup:,.2f}",
            f"-{filas_to} (VES:{to_ves}) | -{monto_to:,.2f}",
            f"{filas_ves} filas | {ajuste_fx:,.2f}",
            f"{filas_limpias:,} | {venta_neta_usd:,.2f}",
        ))

    reporte.subtitulo("Cascada exacta desde cifra cruda de Finanzas hasta Venta Neta real (USD)")
    reporte.escribir(
        formatear_tabla(
            [
                "mes",
                "finanzas_crudo (filas|monto)",
                "(-) cruce 1:N",
                "(-) dup exactos",
                "(-) timeout POS",
                "ajuste VES->USD",
                "venta_real_usd (filas|$)",
            ],
            tabla_cascada,
            max_ancho=36,
        )
    )

    # Detalle de conversion VES en cascada para lectura transparente
    reporte.subtitulo("Detalle de las filas en VES dentro de la Venta Neta real")
    filas_ves_det = [
        (
            f[0],
            f[12],
            f"{f[13]:,.2f} Bs",
            f"{f[14]:,.2f} USD",
            f"{f[15]:,.2f}",
        )
        for f in filas_cascada
    ]
    reporte.escribir(
        formatear_tabla(
            ["mes", "filas_ves", "suma_orig_bs", "equivalente_usd", "ajuste_nominal"],
            filas_ves_det,
        )
    )

    # Comparativo ejecutivo Octubre vs Noviembre (incluyendo Margen Bruto $ y %)
    oct_f, nov_f = por_mes["2026-10"], por_mes["2026-11"]
    var_fin_pct = (nov_f[2] / oct_f[2] - 1) * 100
    var_vta_abs = nov_f[18] - oct_f[18]
    var_vta_pct = (nov_f[18] / oct_f[18] - 1) * 100
    var_iva_pct = (nov_f[19] / oct_f[19] - 1) * 100
    var_bruto_pct = (nov_f[20] / oct_f[20] - 1) * 100
    var_cogs_pct = (nov_f[21] / oct_f[21] - 1) * 100
    var_mgn_abs = nov_f[22] - oct_f[22]
    var_mgn_pct = (nov_f[22] / oct_f[22] - 1) * 100
    mgn_oct_pct = oct_f[22] / oct_f[18] * 100
    mgn_nov_pct = nov_f[22] / nov_f[18] * 100
    var_mgn_pp = mgn_nov_pct - mgn_oct_pct

    reporte.subtitulo("Resumen final limpio: Venta Neta USD, Costo y Margen Bruto ($ y %)")
    resumen_final = [
        ("Finanzas crudo (con 1:N, dup, TO, VES)", f"{oct_f[2]:,.2f}", f"{nov_f[2]:,.2f}", f"{nov_f[2]-oct_f[2]:+,.2f}", f"{var_fin_pct:+.2f}%"),
        ("Filas limpias", f"{oct_f[16]:,}", f"{nov_f[16]:,}", f"{nov_f[16]-oct_f[16]:+,}", f"{(nov_f[16]/oct_f[16]-1)*100:+.2f}%"),
        ("Tickets unicos (id_transaccion)", f"{oct_f[17]:,}", f"{nov_f[17]:,}", f"{nov_f[17]-oct_f[17]:+,}", f"{(nov_f[17]/oct_f[17]-1)*100:+.2f}%"),
        ("Venta Neta sin IVA (USD)", f"{oct_f[18]:,.2f}", f"{nov_f[18]:,.2f}", f"{var_vta_abs:+,.2f}", f"{var_vta_pct:+.2f}%"),
        ("IVA (USD)", f"{oct_f[19]:,.2f}", f"{nov_f[19]:,.2f}", f"{nov_f[19]-oct_f[19]:+,.2f}", f"{var_iva_pct:+.2f}%"),
        ("Venta Total con IVA (USD)", f"{oct_f[20]:,.2f}", f"{nov_f[20]:,.2f}", f"{nov_f[20]-oct_f[20]:+,.2f}", f"{var_bruto_pct:+.2f}%"),
        ("Costo de Venta / COGS (USD)", f"{oct_f[21]:,.2f}", f"{nov_f[21]:,.2f}", f"{nov_f[21]-oct_f[21]:+,.2f}", f"{var_cogs_pct:+.2f}%"),
        ("Margen Bruto (USD)", f"{oct_f[22]:,.2f}", f"{nov_f[22]:,.2f}", f"{var_mgn_abs:+,.2f}", f"{var_mgn_pct:+.2f}%"),
        ("Margen Bruto (%)", f"{mgn_oct_pct:.2f}%", f"{mgn_nov_pct:.2f}%", f"{var_mgn_pp:+.2f} pp", "N/A"),
    ]
    reporte.escribir(
        formatear_tabla(["metrica", "2026-10", "2026-11", "delta_abs", "delta_pct"], resumen_final, max_ancho=40)
    )

    # Diferencia entre suma exacta DOUBLE y redondeo linea por linea a 2 decimales
    redondeo = con.execute(
        """
        SELECT
            mes,
            ROUND(SUM(monto_sin_iva_usd), 4) AS suma_exacta,
            ROUND(SUM(ROUND(monto_sin_iva_usd, 2)), 2) AS suma_redondeada_por_linea
        FROM ventas_limpias
        GROUP BY mes
        ORDER BY mes
        """
    ).fetchall()
    reporte.escribir(
        f"  [Control redondeo USD] Oct exacta={redondeo[0][1]} vs linea={redondeo[0][2]} | "
        f"Nov exacta={redondeo[1][1]} vs linea={redondeo[1][2]}"
    )


def reportar_aportes_adicionales(con: duckdb.DuckDBPyConnection, reporte: ReporteETL) -> None:
    """
    [APORTE ADICIONAL] Diagnosticos de soporte tras la limpieza:
      1) Validacion de escala cambiaria (VES convertido vs precio_ref_sin_iva_usd).
      2) Distribucion de ERROR_TIMEOUT_POS por mes, sucursal y fecha pico.
      3) Desglose de duplicados exactos eliminados.
      4) Mezcla limpia de medios de pago en USD por mes.
    """
    reporte.titulo("[APORTE ADICIONAL] VALIDACION CAMBIARIA, TIMEOUTS Y MEDIOS DE PAGO")

    # 1. Compara ratio (precio_unitario_usd / precio_ref_sin_iva_usd) entre USD y VES convertido
    reporte.subtitulo("Validacion FX: ratio (precio_unitario_usd / precio_ref_sin_iva_usd)")
    ejecutar_y_mostrar(
        con,
        """
        SELECT
            moneda_registro,
            COUNT(*) AS filas,
            ROUND(MIN(precio_unitario_usd / precio_ref_sin_iva_usd), 4) AS min_ratio,
            ROUND(QUANTILE_CONT(precio_unitario_usd / precio_ref_sin_iva_usd, 0.05), 4) AS p05_ratio,
            ROUND(MEDIAN(precio_unitario_usd / precio_ref_sin_iva_usd), 4) AS med_ratio,
            ROUND(QUANTILE_CONT(precio_unitario_usd / precio_ref_sin_iva_usd, 0.95), 4) AS p95_ratio,
            ROUND(MAX(precio_unitario_usd / precio_ref_sin_iva_usd), 4) AS max_ratio
        FROM ventas_limpias
        GROUP BY 1
        ORDER BY 1
        """,
        reporte,
    )

    reporte.subtitulo("Detalle completo de las filas en VES convertidas a USD")
    ejecutar_y_mostrar(
        con,
        """
        SELECT
            fecha,
            id_sucursal,
            id_producto,
            ROUND(cantidad, 2) AS cant,
            ROUND(monto_sin_iva_orig, 2) AS bs_orig,
            ROUND(tasa_bcv_bs_usd, 2) AS tasa_bcv,
            ROUND(monto_sin_iva_usd, 2) AS usd_conv,
            ROUND(precio_unitario_usd, 2) AS ppu_usd,
            ROUND(precio_ref_sin_iva_usd, 2) AS p_ref,
            ROUND(precio_unitario_usd / precio_ref_sin_iva_usd, 3) AS ratio
        FROM ventas_limpias
        WHERE moneda_registro = 'VES'
        ORDER BY fecha, id_sucursal, id_producto
        """,
        reporte,
    )

    # 2. Concentracion de ERROR_TIMEOUT_POS por mes/sucursal y top fechas
    reporte.subtitulo("Distribucion de ERROR_TIMEOUT_POS (tras deduplicacion) por mes y sucursal")
    ejecutar_y_mostrar(
        con,
        """
        SELECT
            STRFTIME(fecha, '%Y-%m') AS mes,
            id_sucursal,
            moneda_registro,
            COUNT(*) AS filas_timeout,
            ROUND(SUM(monto_sin_iva_orig), 2) AS monto_excluido
        FROM ventas_dedup
        WHERE estado_transaccion <> 'COMPLETADA'
        GROUP BY 1, 2, 3
        ORDER BY 1, filas_timeout DESC, 2
        """,
        reporte,
    )

    reporte.subtitulo("Top 10 fechas con mas ERROR_TIMEOUT_POS")
    ejecutar_y_mostrar(
        con,
        """
        SELECT
            fecha,
            COUNT(*) AS filas_timeout,
            COUNT(DISTINCT id_sucursal) AS sucursales_afectadas,
            ROUND(SUM(monto_sin_iva_orig), 2) AS monto_excluido
        FROM ventas_dedup
        WHERE estado_transaccion <> 'COMPLETADA'
        GROUP BY 1
        ORDER BY filas_timeout DESC, fecha
        LIMIT 10
        """,
        reporte,
    )

    # 3. Detalle de duplicados exactos eliminados
    reporte.subtitulo("Resumen de duplicados exactos eliminados (rn_duplicado > 1)")
    ejecutar_y_mostrar(
        con,
        """
        SELECT
            STRFTIME(fecha, '%Y-%m') AS mes,
            moneda_registro,
            estado_transaccion,
            COUNT(*) AS filas_dup,
            ROUND(SUM(monto_sin_iva_orig), 2) AS monto_orig_dup
        FROM ventas_numeradas
        WHERE rn_duplicado > 1
        GROUP BY 1, 2, 3
        ORDER BY 1, 2, 3
        """,
        reporte,
    )

    # 4. Mezcla de medios de pago en ventas limpias (Oct vs Nov, %)
    reporte.subtitulo("Mezcla limpia de medios de pago (% de Venta Neta USD por mes)")
    ejecutar_y_mostrar(
        con,
        """
        WITH agg AS (
            SELECT
                mes,
                metodo_pago,
                COUNT(*) AS filas,
                SUM(monto_sin_iva_usd) AS venta_usd
            FROM ventas_limpias
            GROUP BY 1, 2
        ),
        tot AS (
            SELECT mes, SUM(venta_usd) AS tot_usd FROM agg GROUP BY 1
        )
        SELECT
            a.mes,
            a.metodo_pago,
            a.filas,
            ROUND(a.venta_usd, 2) AS venta_usd,
            ROUND(a.venta_usd / t.tot_usd * 100, 2) AS pct_venta
        FROM agg a
        JOIN tot t ON a.mes = t.mes
        ORDER BY a.mes, a.venta_usd DESC
        """,
        reporte,
    )


def main() -> None:
    """Orquesta la ejecucion completa del ETL de limpieza y conciliacion."""
    reporte = ReporteETL(ARCHIVO_REPORTE)
    reporte.titulo("REPORTE ETL, ASSERTS Y CONCILIACION - SUPERMERCADOS GAMA (SPRINT 2)")
    reporte.escribir(f"Fecha de ejecucion: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    reporte.escribir(f"DuckDB: {duckdb.__version__} | Python: {sys.version.split()[0]}")

    con = duckdb.connect(database=":memory:")
    cargar_tablas_crudas(con, reporte)
    construir_dimensiones_y_hechos(con)
    validar_integridad(con, reporte)
    exportar_tablas_parquet(con, reporte)
    reportar_conciliacion(con, reporte)
    reportar_aportes_adicionales(con, reporte)
    con.close()

    reporte.titulo("FIN DEL ETL Y CONCILIACION")
    reporte.escribir(f"Reporte guardado localmente en: {ARCHIVO_REPORTE}")
    reporte.guardar()


if __name__ == "__main__":
    main()