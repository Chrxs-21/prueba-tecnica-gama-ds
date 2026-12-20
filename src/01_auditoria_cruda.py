"""
Sprint 1 - Auditoria cruda inicial de las 5 tablas.

Proposito de negocio:
    Antes de calcular indicadores o conciliar la diferencia entre Finanzas y
    Operaciones, necesitamos ver la estructura real, calidad de datos,
    duplicados, posibles cruces 1:N y anomalias en los archivos originales
    sin aplicar ninguna limpieza previa.

Salidas:
    - Resumen completo en consola.
    - Copia identica en salidas/reportes/01_auditoria_cruda.txt (ignorada en Git).

Uso:
    python src/01_auditoria_cruda.py
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
import sys
import duckdb


# Rutas calculadas desde la ubicacion del script para que funcione desde cualquier carpeta
RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
CARPETA_DATOS = RAIZ_PROYECTO / "datos"
CARPETA_REPORTES = RAIZ_PROYECTO / "salidas" / "reportes"
ARCHIVO_REPORTE = CARPETA_REPORTES / "01_auditoria_cruda.txt"

ARCHIVOS_ESPERADOS: dict[str, str] = {
    "ventas": "ventas_oct_nov_2026.csv",
    "productos": "maestro_productos.csv",
    "sucursales": "maestro_sucursales.csv",
    "tasas": "tasas_bcv.csv",
    "inventario": "inventario_cierre_nov2026.csv",
}

# Valores de texto que suelen ocultar datos faltantes en exportaciones de caja/ERP
CENTINELAS_NULO = (
    "nan", "null", "none", "n/a", "na", "-", "--", "s/n",
    "sin dato", "desconocido", "nd", "n.a.", "nil",
)


class ReporteAuditoria:
    """Acumula la salida de texto para imprimirla en consola y guardarla en disco."""

    def __init__(self, ruta_salida: Path) -> None:
        self.ruta_salida = ruta_salida
        self.lineas: list[str] = []

    def escribir(self, texto: str = "") -> None:
        """Registra e imprime una linea evitando errores de codificacion en Windows."""
        self.lineas.append(texto)
        try:
            print(texto)
        except UnicodeEncodeError:
            print(texto.encode(sys.stdout.encoding or "utf-8", errors="replace").decode(
                sys.stdout.encoding or "utf-8", errors="replace"
            ))

    def titulo(self, texto: str) -> None:
        """Imprime un separador visual de seccion principal."""
        borde = "=" * 78
        self.escribir("")
        self.escribir(borde)
        self.escribir(texto)
        self.escribir(borde)

    def subtitulo(self, texto: str) -> None:
        """Imprime un subtitulo de bloque."""
        self.escribir("")
        self.escribir(f"--- {texto} ---")

    def guardar(self) -> None:
        """Guarda el reporte completo en UTF-8 dentro de salidas/reportes/."""
        self.ruta_salida.parent.mkdir(parents=True, exist_ok=True)
        self.ruta_salida.write_text("\n".join(self.lineas) + "\n", encoding="utf-8")


def q_ident(nombre: str) -> str:
    """Escapa identificadores SQL con comillas dobles para tolerar espacios o mayusculas."""
    return '"' + nombre.replace('"', '""') + '"'


def q_str(valor: str) -> str:
    """Escapa literales de texto SQL con comillas simples."""
    return "'" + valor.replace("'", "''") + "'"


def fmt_num(valor: object, decimales: int = 2) -> str:
    """Formatea numeros de forma segura cuando DuckDB devuelve None."""
    if valor is None:
        return "NULL"
    try:
        return f"{float(valor):,.{decimales}f}"
    except (TypeError, ValueError):
        return str(valor)


def formatear_tabla(columnas: list[str], filas: list[tuple], max_ancho: int = 34) -> str:
    """Construye una tabla alineada en texto plano sin depender de configuraciones de pandas."""
    if not columnas:
        return "(sin columnas)"
    if not filas:
        return "(0 filas)"

    matriz: list[list[str]] = []
    for fila in filas:
        fila_txt = []
        for celda in fila:
            txt = "NULL" if celda is None else str(celda)
            txt = txt.replace("\n", "\\n").replace("\r", "\\r")
            if len(txt) > max_ancho:
                txt = txt[: max_ancho - 3] + "..."
            fila_txt.append(txt)
        matriz.append(fila_txt)

    anchos = [len(c) for c in columnas]
    for fila_txt in matriz:
        for i, txt in enumerate(fila_txt):
            if len(txt) > anchos[i]:
                anchos[i] = len(txt)

    linea_sep = "-+-".join("-" * a for a in anchos)
    encabezado = " | ".join(columnas[i].ljust(anchos[i]) for i in range(len(columnas)))
    cuerpo = [
        " | ".join(fila_txt[i].ljust(anchos[i]) for i in range(len(columnas)))
        for fila_txt in matriz
    ]
    return "\n".join([encabezado, linea_sep, *cuerpo])


def ejecutar_y_mostrar(
    con: duckdb.DuckDBPyConnection,
    sql: str,
    reporte: ReporteAuditoria,
    max_ancho: int = 34,
) -> list[tuple]:
    """Ejecuta una consulta DuckDB y muestra el resultado formateado."""
    cursor = con.execute(sql)
    columnas = [desc[0] for desc in cursor.description]
    filas = cursor.fetchall()
    reporte.escribir(formatear_tabla(columnas, filas, max_ancho=max_ancho))
    return filas


def inspeccionar_archivo_fisico(ruta: Path) -> dict[str, object]:
    """Detecta encoding, BOM, salto de linea, delimitador y primeras lineas crudas."""
    raw = ruta.read_bytes()
    tiene_bom = raw.startswith(b"\xef\xbb\xbf")
    encoding = "utf-8-sig" if tiene_bom else "utf-8"
    try:
        texto = raw.decode(encoding)
    except UnicodeDecodeError:
        encoding = "latin-1"
        texto = raw.decode(encoding, errors="replace")

    salto = "CRLF (Windows)" if b"\r\n" in raw else "LF (Unix)"
    muestra_lineas = texto.splitlines()[:5]
    primera = muestra_lineas[0] if muestra_lineas else ""

    delimitador = ","
    try:
        dialecto = csv.Sniffer().sniff("\n".join(muestra_lineas), delimiters=",;|\t")
        delimitador = dialecto.delimiter
    except csv.Error:
        conteos = {d: primera.count(d) for d in [",", ";", "|", "\t"]}
        delimitador = max(conteos, key=conteos.get)

    return {
        "tamano_kb": round(len(raw) / 1024, 2),
        "encoding": encoding,
        "tiene_bom": tiene_bom,
        "salto_linea": salto,
        "delimitador": "\\t" if delimitador == "\t" else delimitador,
        "delimitador_raw": delimitador,
        "primeras_lineas": muestra_lineas,
    }


def cargar_tabla_en_duckdb(
    con: duckdb.DuckDBPyConnection,
    nombre_tabla: str,
    ruta: Path,
    info: dict[str, object],
    reporte: ReporteAuditoria,
) -> list[str]:
    """
    Carga el CSV en DuckDB forzando todas las columnas a VARCHAR para no ocultar
    errores de formato (ej. comas decimales o textos dentro de montos).
    """
    ruta_posix = ruta.as_posix()
    enc_duckdb = "utf-8" if str(info["encoding"]).startswith("utf-8") else "latin-1"
    try:
        con.execute(
            f"""
            CREATE OR REPLACE TABLE {q_ident(nombre_tabla)} AS
            SELECT * FROM read_csv_auto(
                {q_str(ruta_posix)},
                all_varchar=true,
                header=true,
                delim={q_str(str(info["delimitador_raw"]))},
                encoding={q_str(enc_duckdb)}
            )
            """
        )
    except Exception as err:
        # Respaldo seguro con pandas si algun archivo trae encoding o comillas atipicas
        reporte.escribir(f"  [Aviso] Fallo read_csv_auto directo ({err}). Usando respaldo pandas.")
        import pandas as pd  # noqa: PLC0415

        df_tmp = pd.read_csv(
            ruta,
            dtype=str,
            keep_default_na=False,
            encoding=str(info["encoding"]),
            sep=str(info["delimitador_raw"]),
        )
        con.register(f"tmp_{nombre_tabla}", df_tmp)
        con.execute(
            f"CREATE OR REPLACE TABLE {q_ident(nombre_tabla)} AS SELECT * FROM {q_ident(f'tmp_{nombre_tabla}')}"
        )

    cols = [r[0] for r in con.execute(f"DESCRIBE {q_ident(nombre_tabla)}").fetchall()]
    return cols


def perfilar_tabla(
    con: duckdb.DuckDBPyConnection,
    nombre_tabla: str,
    ruta: Path,
    columnas: list[str],
    reporte: ReporteAuditoria,
) -> None:
    """Audita tipos inferidos, nulos, vacios, centinelas, espacios y duplicados exactos."""
    total_filas = con.execute(f"SELECT COUNT(*) FROM {q_ident(nombre_tabla)}").fetchone()[0]
    filas_unicas = con.execute(
        f"SELECT COUNT(*) FROM (SELECT DISTINCT * FROM {q_ident(nombre_tabla)})"
    ).fetchone()[0]
    duplicados_exactos = total_filas - filas_unicas

    reporte.escribir(
        f"Total filas: {total_filas:,} | Filas distintas: {filas_unicas:,} "
        f"| Duplicados exactos de fila completa: {duplicados_exactos:,}"
    )

    # Verifica si algun encabezado trae espacios o BOM escondido
    headers_raros = [c for c in columnas if c != c.strip() or c.startswith("\ufeff")]
    if headers_raros:
        reporte.escribir(f"[ALERTA] Encabezados con espacios o BOM: {headers_raros}")

    # Tipos que DuckDB inferiria si se cargara sin all_varchar
    tipos_inferidos: dict[str, str] = {}
    try:
        desc_auto = con.execute(
            f"DESCRIBE SELECT * FROM read_csv_auto({q_str(ruta.as_posix())}, header=true)"
        ).fetchall()
        tipos_inferidos = {r[0]: r[1] for r in desc_auto}
    except Exception as err:
        reporte.escribir(f"[Aviso] No se pudo inferir tipos automaticos: {err}")

    centinelas_sql = ", ".join(q_str(c) for c in CENTINELAS_NULO)
    filas_perfil: list[tuple] = []
    for col in columnas:
        qc = q_ident(col)
        sql_col = f"""
            SELECT
                COUNT(*) FILTER (WHERE {qc} IS NULL) AS nulos,
                COUNT(*) FILTER (WHERE {qc} IS NOT NULL AND TRIM({qc}) = '') AS vacios,
                COUNT(*) FILTER (
                    WHERE {qc} IS NOT NULL AND LOWER(TRIM({qc})) IN ({centinelas_sql})
                ) AS centinelas,
                COUNT(*) FILTER (WHERE {qc} IS NOT NULL AND {qc} <> TRIM({qc})) AS esp_extremos,
                COUNT(DISTINCT NULLIF(TRIM({qc}), '')) AS distintos,
                MIN(NULLIF(TRIM({qc}), '')) AS min_txt,
                MAX(NULLIF(TRIM({qc}), '')) AS max_txt
            FROM {q_ident(nombre_tabla)}
        """
        r = con.execute(sql_col).fetchone()
        filas_perfil.append((
            col,
            tipos_inferidos.get(col, "N/D"),
            r[0], r[1], r[2], r[3], r[4], r[5], r[6],
        ))

    reporte.subtitulo("Perfil por columna (cargado como texto literal)")
    reporte.escribir(
        formatear_tabla(
            [
                "columna", "tipo_auto", "nulos", "vacios",
                "centinelas", "esp_ext", "distintos", "min_txt", "max_txt",
            ],
            filas_perfil,
            max_ancho=24,
        )
    )

    # Frecuencias de columnas categoricas de baja cardinalidad para ver valores reales
    reporte.subtitulo("Valores unicos en columnas categoricas (<= 25 distintos)")
    encontro_cat = False
    for fila in filas_perfil:
        col, _, _, _, _, _, distintos, _, _ = fila
        if 0 < distintos <= 25:
            encontro_cat = True
            qc = q_ident(col)
            reporte.escribir(f"\n  Columna '{col}' ({distintos} valores distintos no vacios):")
            ejecutar_y_mostrar(
                con,
                f"""
                SELECT
                    CASE
                        WHEN {qc} IS NULL THEN '<NULL>'
                        WHEN TRIM({qc}) = '' THEN '<VACIO>'
                        ELSE {qc}
                    END AS valor_literal,
                    COUNT(*) AS filas
                FROM {q_ident(nombre_tabla)}
                GROUP BY 1
                ORDER BY filas DESC, valor_literal ASC
                """,
                reporte,
                max_ancho=40,
            )
    if not encontro_cat:
        reporte.escribir("(Ninguna columna con <= 25 valores distintos)")


def auditar_duplicados_clave(
    con: duckdb.DuckDBPyConnection,
    nombre_tabla: str,
    columnas_clave: list[str],
    reporte: ReporteAuditoria,
    mostrar_ejemplos: bool = True,
    limite_ejemplos: int = 10,
) -> None:
    """Detecta duplicados sobre una llave candidata y muestra filas de ejemplo."""
    cols_sql = ", ".join(f"COALESCE(TRIM({q_ident(c)}), '<NULL>')" for c in columnas_clave)
    etiqueta = " + ".join(columnas_clave)
    res = con.execute(
        f"""
        SELECT
            COUNT(*) AS llaves_repetidas,
            COALESCE(SUM(n - 1), 0) AS filas_excedentes
        FROM (
            SELECT {cols_sql}, COUNT(*) AS n
            FROM {q_ident(nombre_tabla)}
            GROUP BY {cols_sql}
            HAVING COUNT(*) > 1
        )
        """
    ).fetchone()
    reporte.escribir(
        f"Llave [{etiqueta}] -> llaves repetidas: {res[0]:,} | filas excedentes: {res[1]:,}"
    )

    if mostrar_ejemplos and res[0] > 0:
        if len(columnas_clave) == 1:
            qc = q_ident(columnas_clave[0])
            ejecutar_y_mostrar(
                con,
                f"""
                WITH rep AS (
                    SELECT TRIM({qc}) AS k
                    FROM {q_ident(nombre_tabla)}
                    GROUP BY 1
                    HAVING COUNT(*) > 1
                    ORDER BY COUNT(*) DESC, k ASC
                    LIMIT {limite_ejemplos}
                )
                SELECT t.*
                FROM {q_ident(nombre_tabla)} t
                INNER JOIN rep ON TRIM(t.{qc}) = rep.k
                ORDER BY TRIM(t.{qc})
                LIMIT 30
                """,
                reporte,
                max_ancho=24,
            )
        else:
            join_cond = " AND ".join(
                f"COALESCE(TRIM(t.{q_ident(c)}), '<NULL>') = rep.k{i}"
                for i, c in enumerate(columnas_clave)
            )
            sel_rep = ", ".join(
                f"COALESCE(TRIM({q_ident(c)}), '<NULL>') AS k{i}"
                for i, c in enumerate(columnas_clave)
            )
            grp_rep = ", ".join(f"k{i}" for i in range(len(columnas_clave)))
            ejecutar_y_mostrar(
                con,
                f"""
                WITH rep AS (
                    SELECT {sel_rep}, COUNT(*) AS n
                    FROM {q_ident(nombre_tabla)}
                    GROUP BY {grp_rep}
                    HAVING COUNT(*) > 1
                    ORDER BY n DESC
                    LIMIT {limite_ejemplos}
                )
                SELECT t.*
                FROM {q_ident(nombre_tabla)} t
                INNER JOIN rep ON {join_cond}
                LIMIT 30
                """,
                reporte,
                max_ancho=24,
            )


def auditar_especificos_ventas(
    con: duckdb.DuckDBPyConnection,
    cols: list[str],
    reporte: ReporteAuditoria,
) -> None:
    """Ejecuta chequeos propios del archivo transaccional de caja."""
    reporte.titulo("AUDITORIA ESPECIFICA: ventas_oct_nov_2026")

    if "id_transaccion" in cols:
        auditar_duplicados_clave(con, "ventas", ["id_transaccion"], reporte, limite_ejemplos=5)
    if "id_transaccion" in cols and "id_producto" in cols:
        auditar_duplicados_clave(
            con, "ventas", ["id_transaccion", "id_producto"], reporte, limite_ejemplos=5
        )

    # Patrones de fecha reales (detecta formatos mezclados como DD/MM/YYYY vs YYYY-MM-DD)
    if "fecha" in cols:
        reporte.subtitulo("Patrones de formato en columna 'fecha'")
        ejecutar_y_mostrar(
            con,
            """
            SELECT
                REGEXP_REPLACE(
                    REGEXP_REPLACE(TRIM("fecha"), '[0-9]', '9', 'g'),
                    '[A-Za-z]', 'A', 'g'
                ) AS patron,
                COUNT(*) AS filas,
                MIN(TRIM("fecha")) AS min_ej,
                MAX(TRIM("fecha")) AS max_ej
            FROM "ventas"
            GROUP BY 1
            ORDER BY filas DESC
            LIMIT 15
            """,
            reporte,
        )

        # Chequeo rapido de fechas fuera de Oct-Nov 2026 o no parseables como ISO
        reporte.subtitulo("Validacion ISO DATE en 'fecha'")
        ejecutar_y_mostrar(
            con,
            """
            SELECT
                COUNT(*) AS total_filas,
                COUNT(*) FILTER (WHERE TRY_CAST(TRIM("fecha") AS DATE) IS NULL) AS no_parseables_iso,
                COUNT(*) FILTER (
                    WHERE TRY_CAST(TRIM("fecha") AS DATE) < DATE '2026-10-01'
                       OR TRY_CAST(TRIM("fecha") AS DATE) > DATE '2026-11-30'
                ) AS fuera_oct_nov_2026,
                MIN(TRY_CAST(TRIM("fecha") AS DATE)) AS min_fecha_iso,
                MAX(TRY_CAST(TRIM("fecha") AS DATE)) AS max_fecha_iso
            FROM "ventas"
            """,
            reporte,
        )

    # Chequeo de parseo numerico, negativos y ceros en cantidad y montos
    cols_num = [
        c for c in ["cantidad", "monto_sin_iva", "monto_iva", "monto_con_iva"]
        if c in cols
    ]
    if cols_num:
        reporte.subtitulo("Calidad numerica en cantidad y montos (texto crudo)")
        filas_num = []
        for c in cols_num:
            qc = q_ident(c)
            r = con.execute(
                f"""
                SELECT
                    COUNT(*) FILTER (WHERE TRY_CAST(TRIM({qc}) AS DOUBLE) IS NULL) AS no_num_punto,
                    COUNT(*) FILTER (
                        WHERE TRY_CAST(TRIM({qc}) AS DOUBLE) IS NULL
                          AND TRY_CAST(REPLACE(TRIM({qc}), ',', '.') AS DOUBLE) IS NOT NULL
                    ) AS si_parsea_coma,
                    COUNT(*) FILTER (WHERE TRY_CAST(TRIM({qc}) AS DOUBLE) < 0) AS negativos,
                    COUNT(*) FILTER (WHERE TRY_CAST(TRIM({qc}) AS DOUBLE) = 0) AS ceros,
                    MIN(TRY_CAST(TRIM({qc}) AS DOUBLE)) AS minimo,
                    MAX(TRY_CAST(TRIM({qc}) AS DOUBLE)) AS maximo
                FROM "ventas"
                """
            ).fetchone()
            filas_num.append((
                c, r[0], r[1], r[2], r[3], fmt_num(r[4]), fmt_num(r[5]),
            ))
        reporte.escribir(
            formatear_tabla(
                ["columna", "no_num_punto", "parsea_coma", "negativos", "ceros", "min", "max"],
                filas_num,
            )
        )

        # Muestras de valores que no parsean como numero con punto decimal
        for c in cols_num:
            qc = q_ident(c)
            raros = con.execute(
                f"""
                SELECT {qc} AS valor_no_numerico, COUNT(*) AS filas
                FROM "ventas"
                WHERE {qc} IS NOT NULL AND TRY_CAST(TRIM({qc}) AS DOUBLE) IS NULL
                GROUP BY 1
                ORDER BY filas DESC
                LIMIT 5
                """
            ).fetchall()
            if raros:
                reporte.escribir(f"  Ejemplos no numericos en '{c}': {raros}")

    # Consistencia aritmetica fiscal cruda: monto_con_iva vs monto_sin_iva + monto_iva
    if all(c in cols for c in ["monto_sin_iva", "monto_iva", "monto_con_iva"]):
        reporte.subtitulo("Consistencia fiscal cruda: monto_con_iva vs (sin_iva + iva)")
        ejecutar_y_mostrar(
            con,
            """
            WITH calc AS (
                SELECT
                    TRY_CAST(TRIM("monto_sin_iva") AS DOUBLE) AS sin_iva,
                    TRY_CAST(TRIM("monto_iva") AS DOUBLE) AS iva,
                    TRY_CAST(TRIM("monto_con_iva") AS DOUBLE) AS con_iva
                FROM "ventas"
            )
            SELECT
                COUNT(*) FILTER (WHERE sin_iva IS NOT NULL AND iva IS NOT NULL AND con_iva IS NOT NULL) AS evaluables,
                COUNT(*) FILTER (WHERE ABS(con_iva - (sin_iva + iva)) > 0.02) AS dif_mayor_0_02,
                MAX(ABS(con_iva - (sin_iva + iva))) AS max_diferencia_abs
            FROM calc
            """,
            reporte,
        )

    # Top 15 clientes para detectar IDs genericos o anonimos en caja (clave para Parte B.3)
    if "id_cliente" in cols:
        reporte.subtitulo("Top 15 id_cliente mas frecuentes (detector de clientes genericos)")
        col_ticket = (
            'COUNT(DISTINCT TRIM("id_transaccion")) AS tickets'
            if "id_transaccion" in cols
            else "NULL AS tickets"
        )
        ejecutar_y_mostrar(
            con,
            f"""
            SELECT
                CASE
                    WHEN "id_cliente" IS NULL THEN '<NULL>'
                    WHEN TRIM("id_cliente") = '' THEN '<VACIO>'
                    ELSE TRIM("id_cliente")
                END AS id_cliente,
                COUNT(*) AS filas,
                {col_ticket}
            FROM "ventas"
            GROUP BY 1
            ORDER BY filas DESC
            LIMIT 15
            """,
            reporte,
        )

    # Dias con registro por sucursal y mes (sin limpiar todavia)
    if "id_sucursal" in cols and "fecha" in cols:
        reporte.subtitulo("Dias con al menos 1 registro crudo por sucursal y mes")
        ejecutar_y_mostrar(
            con,
            """
            SELECT
                COALESCE(TRIM("id_sucursal"), '<NULL>') AS id_sucursal,
                LEFT(TRIM("fecha"), 7) AS prefijo_mes,
                COUNT(*) AS filas_crudas,
                COUNT(DISTINCT TRIM("fecha")) AS fechas_distintas
            FROM "ventas"
            GROUP BY 1, 2
            ORDER BY 1, 2
            """,
            reporte,
        )

    # [APORTE ADICIONAL] Diagnostico de mezcla de monedas, medios de pago y estados
    if all(c in cols for c in ["moneda_registro", "monto_sin_iva"]):
        reporte.subtitulo("[APORTE ADICIONAL] Resumen crudo por moneda, estado y metodo de pago")
        col_est = 'TRIM("estado_transaccion")' if "estado_transaccion" in cols else "'N/D'"
        col_met = 'TRIM("metodo_pago")' if "metodo_pago" in cols else "'N/D'"
        ejecutar_y_mostrar(
            con,
            f"""
            SELECT
                COALESCE(TRIM("moneda_registro"), '<NULL>') AS moneda,
                COALESCE({col_est}, '<NULL>') AS estado,
                COALESCE({col_met}, '<NULL>') AS metodo_pago,
                COUNT(*) AS filas,
                ROUND(MEDIAN(TRY_CAST(TRIM("monto_sin_iva") AS DOUBLE)), 2) AS mediana_sin_iva,
                ROUND(SUM(TRY_CAST(TRIM("monto_sin_iva") AS DOUBLE)), 2) AS suma_cruda_sin_iva
            FROM "ventas"
            GROUP BY 1, 2, 3
            ORDER BY moneda, estado, filas DESC
            """,
            reporte,
            max_ancho=24,
        )


def auditar_especificos_maestros_e_inv(
    con: duckdb.DuckDBPyConnection,
    cols_map: dict[str, list[str]],
    reporte: ReporteAuditoria,
) -> None:
    """Revisa llaves, rangos numericos y calendario en maestros, tasas e inventario."""
    reporte.titulo("AUDITORIA ESPECIFICA: MAESTROS, TASAS BCV E INVENTARIO")

    # 1. Maestro de productos
    p_cols = cols_map.get("productos", [])
    if "id_producto" in p_cols:
        reporte.subtitulo("maestro_productos: unicidad de id_producto (clave para riesgo 1:N)")
        auditar_duplicados_clave(con, "productos", ["id_producto"], reporte, limite_ejemplos=20)
    if "costo_unitario_usd" in p_cols:
        reporte.subtitulo("maestro_productos: calidad de costo_unitario_usd")
        ejecutar_y_mostrar(
            con,
            """
            SELECT
                COUNT(*) FILTER (WHERE TRY_CAST(TRIM("costo_unitario_usd") AS DOUBLE) IS NULL) AS no_num,
                COUNT(*) FILTER (WHERE TRY_CAST(TRIM("costo_unitario_usd") AS DOUBLE) <= 0) AS menor_o_igual_0,
                ROUND(MIN(TRY_CAST(TRIM("costo_unitario_usd") AS DOUBLE)), 4) AS min_costo,
                ROUND(MEDIAN(TRY_CAST(TRIM("costo_unitario_usd") AS DOUBLE)), 4) AS med_costo,
                ROUND(MAX(TRY_CAST(TRIM("costo_unitario_usd") AS DOUBLE)), 4) AS max_costo
            FROM "productos"
            """,
            reporte,
        )

    # 2. Maestro de sucursales (suele tener 8 filas: se imprime completo)
    if "sucursales" in cols_map:
        reporte.subtitulo("maestro_sucursales: tabla completa")
        ejecutar_y_mostrar(con, 'SELECT * FROM "sucursales" ORDER BY 1', reporte, max_ancho=26)

    # 3. Tasas BCV (61 dias calendario esperados en Oct-Nov 2026)
    t_cols = cols_map.get("tasas", [])
    if "fecha" in t_cols:
        reporte.subtitulo("tasas_bcv: cobertura de calendario Oct-Nov 2026 y rango")
        auditar_duplicados_clave(con, "tasas", ["fecha"], reporte, limite_ejemplos=10)
        col_tasa = (
            'TRY_CAST(TRIM("tasa_bcv_bs_usd") AS DOUBLE)'
            if "tasa_bcv_bs_usd" in t_cols
            else "NULL"
        )
        ejecutar_y_mostrar(
            con,
            f"""
            SELECT
                LEFT(TRIM("fecha"), 7) AS mes,
                COUNT(*) AS registros,
                ROUND(MIN({col_tasa}), 4) AS min_tasa,
                ROUND(AVG({col_tasa}), 4) AS avg_tasa,
                ROUND(MAX({col_tasa}), 4) AS max_tasa,
                COUNT(*) FILTER (WHERE {col_tasa} IS NULL OR {col_tasa} <= 0) AS invalidas
            FROM "tasas"
            GROUP BY 1
            ORDER BY 1
            """,
            reporte,
        )
        ejecutar_y_mostrar(
            con,
            """
            WITH cal AS (
                SELECT CAST(d AS DATE) AS fecha_cal
                FROM generate_series(DATE '2026-10-01', DATE '2026-11-30', INTERVAL 1 DAY) AS t(d)
            )
            SELECT cal.fecha_cal AS fecha_faltante_en_tasas
            FROM cal
            LEFT JOIN (
                SELECT DISTINCT TRY_CAST(TRIM("fecha") AS DATE) AS f
                FROM "tasas"
            ) b ON cal.fecha_cal = b.f
            WHERE b.f IS NULL
            ORDER BY 1
            """,
            reporte,
        )

    # 4. Inventario cierre nov 2026
    i_cols = cols_map.get("inventario", [])
    if "id_sucursal" in i_cols and "id_producto" in i_cols:
        reporte.subtitulo("inventario_cierre_nov2026: unicidad de (id_sucursal, id_producto)")
        auditar_duplicados_clave(
            con, "inventario", ["id_sucursal", "id_producto"], reporte, limite_ejemplos=10
        )
    cols_stock = [c for c in i_cols if "stock" in c.lower()]
    if cols_stock:
        reporte.subtitulo("inventario_cierre_nov2026: rangos de columnas de stock")
        filas_stk = []
        for c in cols_stock:
            qc = q_ident(c)
            r = con.execute(
                f"""
                SELECT
                    COUNT(*) FILTER (WHERE TRY_CAST(TRIM({qc}) AS DOUBLE) IS NULL) AS no_num,
                    COUNT(*) FILTER (WHERE TRY_CAST(TRIM({qc}) AS DOUBLE) < 0) AS negativos,
                    COUNT(*) FILTER (WHERE TRY_CAST(TRIM({qc}) AS DOUBLE) = 0) AS ceros,
                    MIN(TRY_CAST(TRIM({qc}) AS DOUBLE)) AS min_val,
                    MAX(TRY_CAST(TRIM({qc}) AS DOUBLE)) AS max_val
                FROM "inventario"
                """
            ).fetchone()
            filas_stk.append((c, r[0], r[1], r[2], fmt_num(r[3]), fmt_num(r[4])))
        reporte.escribir(
            formatear_tabla(["columna", "no_num", "negativos", "ceros", "min", "max"], filas_stk)
        )


def auditar_cruces_relacionales(
    con: duckdb.DuckDBPyConnection,
    cols_map: dict[str, list[str]],
    reporte: ReporteAuditoria,
) -> None:
    """
    Audita cardinalidad 1:N, registros huerfanos y replica el cruce crudo directo
    para verificar el origen de la cifra reportada por Finanzas ($107.367,21 / $119.012,07).
    """
    reporte.titulo("AUDITORIA RELACIONAL: CARDINALIDAD 1:N Y HUERFANOS")

    v_cols = cols_map.get("ventas", [])
    p_cols = cols_map.get("productos", [])
    s_cols = cols_map.get("sucursales", [])
    t_cols = cols_map.get("tasas", [])
    i_cols = cols_map.get("inventario", [])

    # Cruce crudo ventas x maestro_productos
    if "id_producto" in v_cols and "id_producto" in p_cols:
        reporte.subtitulo("Cruce directo ventas LEFT JOIN productos (efecto de duplicados 1:N)")
        ejecutar_y_mostrar(
            con,
            """
            SELECT
                (SELECT COUNT(*) FROM "ventas") AS filas_ventas_antes,
                COUNT(*) AS filas_tras_left_join,
                COUNT(*) - (SELECT COUNT(*) FROM "ventas") AS filas_multiplicadas,
                COUNT(*) FILTER (WHERE p."id_producto" IS NULL) AS ventas_huerfanas_sin_prod
            FROM "ventas" v
            LEFT JOIN "productos" p
                ON TRIM(v."id_producto") = TRIM(p."id_producto")
            """,
            reporte,
        )

        # Contraste por mes del monto crudo antes vs despues del JOIN directo
        if "fecha" in v_cols and "monto_sin_iva" in v_cols:
            reporte.subtitulo("Suma cruda monto_sin_iva por mes: ANTES vs DESPUES del JOIN directo")
            ejecutar_y_mostrar(
                con,
                """
                WITH antes AS (
                    SELECT
                        LEFT(TRIM("fecha"), 7) AS mes,
                        COUNT(*) AS filas_antes,
                        ROUND(SUM(TRY_CAST(TRIM("monto_sin_iva") AS DOUBLE)), 2) AS suma_antes
                    FROM "ventas"
                    GROUP BY 1
                ),
                despues AS (
                    SELECT
                        LEFT(TRIM(v."fecha"), 7) AS mes,
                        COUNT(*) AS filas_despues,
                        ROUND(SUM(TRY_CAST(TRIM(v."monto_sin_iva") AS DOUBLE)), 2) AS suma_despues
                    FROM "ventas" v
                    LEFT JOIN "productos" p
                        ON TRIM(v."id_producto") = TRIM(p."id_producto")
                    GROUP BY 1
                )
                SELECT
                    COALESCE(a.mes, d.mes) AS mes,
                    a.filas_antes,
                    d.filas_despues,
                    a.suma_antes,
                    d.suma_despues,
                    ROUND(d.suma_despues - a.suma_antes, 2) AS dif_inflada_por_join
                FROM antes a
                FULL OUTER JOIN despues d ON a.mes = d.mes
                ORDER BY 1
                """,
                reporte,
            )

    # Cruce ventas x maestro_sucursales
    if "id_sucursal" in v_cols and "id_sucursal" in s_cols:
        reporte.subtitulo("Cruce ventas x sucursales")
        ejecutar_y_mostrar(
            con,
            """
            SELECT
                COUNT(*) FILTER (WHERE s."id_sucursal" IS NULL) AS ventas_sin_sucursal,
                COUNT(DISTINCT v."id_sucursal") AS sucursales_en_ventas,
                (SELECT COUNT(DISTINCT "id_sucursal") FROM "sucursales") AS sucursales_en_maestro
            FROM "ventas" v
            LEFT JOIN "sucursales" s
                ON TRIM(v."id_sucursal") = TRIM(s."id_sucursal")
            """,
            reporte,
        )

    # Cruce ventas x tasas_bcv por fecha
    if "fecha" in v_cols and "fecha" in t_cols:
        reporte.subtitulo("Cruce ventas x tasas_bcv (fechas sin tasa)")
        ejecutar_y_mostrar(
            con,
            """
            SELECT
                COUNT(*) FILTER (WHERE t."fecha" IS NULL) AS ventas_sin_tasa,
                COUNT(DISTINCT TRIM(v."fecha")) FILTER (WHERE t."fecha" IS NULL) AS fechas_distintas_sin_tasa
            FROM "ventas" v
            LEFT JOIN "tasas" t
                ON TRY_CAST(TRIM(v."fecha") AS DATE) = TRY_CAST(TRIM(t."fecha") AS DATE)
            """,
            reporte,
        )

    # Cruce inventario x productos y sucursales
    if "id_producto" in i_cols and "id_producto" in p_cols:
        reporte.subtitulo("Cruce inventario x productos y sucursales")
        col_suc_inv = (
            'COUNT(*) FILTER (WHERE s."id_sucursal" IS NULL) AS inv_sin_sucursal'
            if ("id_sucursal" in i_cols and "id_sucursal" in s_cols)
            else "NULL AS inv_sin_sucursal"
        )
        join_suc = (
            'LEFT JOIN "sucursales" s ON TRIM(i."id_sucursal") = TRIM(s."id_sucursal")'
            if ("id_sucursal" in i_cols and "id_sucursal" in s_cols)
            else ""
        )
        ejecutar_y_mostrar(
            con,
            f"""
            SELECT
                (SELECT COUNT(*) FROM "inventario") AS filas_inv_antes,
                COUNT(*) AS filas_inv_tras_join_prod,
                COUNT(*) FILTER (WHERE p."id_producto" IS NULL) AS inv_sin_producto,
                {col_suc_inv}
            FROM "inventario" i
            LEFT JOIN "productos" p
                ON TRIM(i."id_producto") = TRIM(p."id_producto")
            {join_suc}
            """,
            reporte,
        )


def main() -> None:
    """Orquesta la auditoria cruda inicial y guarda el reporte local."""
    reporte = ReporteAuditoria(ARCHIVO_REPORTE)
    reporte.titulo("REPORTE DE AUDITORIA CRUDA - SUPERMERCADOS GAMA (SPRINT 1)")
    reporte.escribir(f"Fecha de ejecucion: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    reporte.escribir(f"Python: {sys.version.split()[0]} | DuckDB: {duckdb.__version__}")
    reporte.escribir(f"Carpeta de datos: {CARPETA_DATOS}")

    # Verifica que esten presentes los 5 CSV antes de abrir consultas
    faltantes = [
        archivo for archivo in ARCHIVOS_ESPERADOS.values()
        if not (CARPETA_DATOS / archivo).exists()
    ]
    if faltantes:
        reporte.escribir(f"[ERROR] Faltan archivos en datos/: {faltantes}")
        reporte.guardar()
        sys.exit(1)

    con = duckdb.connect(database=":memory:")
    cols_map: dict[str, list[str]] = {}

    for nombre_tabla, nombre_archivo in ARCHIVOS_ESPERADOS.items():
        ruta = CARPETA_DATOS / nombre_archivo
        reporte.titulo(f"TABLA '{nombre_tabla}' <- {nombre_archivo}")
        info = inspeccionar_archivo_fisico(ruta)
        reporte.escribir(
            f"Tamano: {info['tamano_kb']} KB | Encoding: {info['encoding']} "
            f"| BOM: {info['tiene_bom']} | Fin de linea: {info['salto_linea']} "
            f"| Delimitador: '{info['delimitador']}'"
        )
        reporte.subtitulo("Primeras 5 lineas crudas del archivo")
        for idx, linea in enumerate(info["primeras_lineas"], start=1):
            reporte.escribir(f"  L{idx}: {linea}")

        cols = cargar_tabla_en_duckdb(con, nombre_tabla, ruta, info, reporte)
        cols_map[nombre_tabla] = cols
        perfilar_tabla(con, nombre_tabla, ruta, cols, reporte)

    auditar_especificos_ventas(con, cols_map.get("ventas", []), reporte)
    auditar_especificos_maestros_e_inv(con, cols_map, reporte)
    auditar_cruces_relacionales(con, cols_map, reporte)

    con.close()
    reporte.titulo("FIN DE LA AUDITORIA CRUDA")
    reporte.escribir(f"Reporte guardado localmente en: {ARCHIVO_REPORTE}")
    reporte.guardar()


if __name__ == "__main__":
    main()