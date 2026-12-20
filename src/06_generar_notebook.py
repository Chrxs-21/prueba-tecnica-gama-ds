"""Genera analisis_comercial_gama.ipynb (reproducible con Run All de un clic).

En su primera celda de código ejecuta src/01 a src/05 usando sys.executable
para regenerar salidas/datos_procesados/*.parquet, salidas/reportes/*.txt y
salidas/graficos/*.png desde datos/, y luego lee los Parquet con DuckDB (sin
depender de pyarrow ni fastparquet).

Uso desde la raíz del proyecto:
    python src/06_generar_notebook.py
"""

from __future__ import annotations

import json
from pathlib import Path


RAIZ = Path(__file__).resolve().parent.parent
RUTA_NOTEBOOK = RAIZ / "analisis_comercial_gama.ipynb"


def _lineas(texto: str) -> list[str]:
    limpio = texto.strip("\n")
    if not limpio:
        return []
    return [f"{linea}\n" for linea in limpio.splitlines()]


def celda_md(texto: str) -> dict:
    return {
        "cell_type": "markdown",
        "metadata": {},
        "source": _lineas(texto),
    }


def celda_code(codigo: str) -> dict:
    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": _lineas(codigo),
    }


def construir_celdas() -> list[dict]:
    celdas: list[dict] = []

    # =========================================================================
    # SECCIÓN 1: PORTADA Y RESUMEN EJECUTIVO
    # =========================================================================
    celdas.append(
        celda_md(
            """
# Análisis Comercial — Supermercados Gama (Octubre vs. Noviembre 2026)

**Informe ejecutivo reproducible | Ejecución completa con *Run All***

## 1. Resumen ejecutivo

En el cierre mensual surgieron dos lecturas opuestas sobre el desempeño de la cadena: **Finanzas** reportó un crecimiento de **+10,85%** en ventas, mientras que **Operaciones** advirtió una caída cercana al **-3%** y una baja pronunciada en la sucursal Los Cedros.

Tras depurar los datos y comparar periodos equivalentes, la conclusión de negocio es clara: **ninguna de las dos lecturas iniciales mostraba la historia completa**.

* **Ventas reales de la cadena (USD sin IVA):** pasaron de **USD 100.739,45** en octubre a **USD 97.427,16** en noviembre (**-3,29%** mensual). El salto aparente de Finanzas ocurrió por registros históricos repetidos en el catálogo, cobros fallidos en caja y montos en bolívares sumados como si fueran dólares.
* **Rentabilidad en crecimiento:** aunque la venta mensual bajó levemente, el **margen bruto** (la ganancia luego de descontar el costo de la mercancía) subió de **USD 28.788,45 (28,58%)** a **USD 30.109,67 (30,90%)**, es decir, **+USD 1.321,22 (+4,59%)**.
* **Ritmo comercial saludable:** noviembre tuvo un día calendario menos que octubre y **Los Cedros (S003)** cerró 10 días de forma temporal. En las **6 tiendas comparables** que abrieron ambos meses completos, la venta promedio diaria **creció +1,99%**.
* **Focos inmediatos para diciembre:** asegurar la reposición de **6 quiebres de stock** en Bebidas (**USD 134,59/día** en riesgo), liberar hasta **USD 3.487,00** de capital atrapado en sobre-stock de Cuidado Personal y ajustar selectivamente precios en Charcutería según la sensibilidad de cada tienda.

> **Reproducibilidad:** la siguiente celda ejecuta automáticamente el pipeline completo (`src/01` a `src/05`) desde `datos/`, regenera los archivos procesados, reportes y gráficos en `salidas/`, y carga las tablas limpias con **DuckDB**.
"""
        )
    )

    celdas.append(
        celda_code(
            """
# Ejecución automática del pipeline (src/01 a src/05) y carga vía DuckDB
from pathlib import Path
import subprocess
import sys
import duckdb
import pandas as pd
from IPython.display import display, Image, Markdown

pd.set_option("display.max_columns", 50)
pd.set_option("display.width", 140)
pd.set_option("display.float_format", lambda x: f"{x:,.2f}")

RAIZ = Path.cwd()
if not (RAIZ / "src").exists() and (RAIZ.parent / "src").exists():
    RAIZ = RAIZ.parent

SCRIPTS_PIPELINE = [
    "src/01_auditoria_cruda.py",
    "src/02_etl_limpieza.py",
    "src/03_sucursales_sss.py",
    "src/04_categorias_clientes.py",
    "src/05_inventario_capital_trabajo.py",
]

print("Ejecutando pipeline completo desde datos/ ...")
for rel_path in SCRIPTS_PIPELINE:
    script = RAIZ / rel_path
    assert script.exists(), f"No se encontró el script: {script}"
    subprocess.run([sys.executable, str(script)], cwd=str(RAIZ), check=True)
    print(f"  [OK] {rel_path}")

DIR_PARQUET = RAIZ / "salidas" / "datos_procesados"
DIR_GRAFICOS = RAIZ / "salidas" / "graficos"
DIR_REPORTES = RAIZ / "salidas" / "reportes"

def cargar_parquet(nombre_archivo: str) -> pd.DataFrame:
    ruta = DIR_PARQUET / nombre_archivo
    assert ruta.exists(), f"No se encontró el archivo generado: {ruta}"
    return duckdb.read_parquet(str(ruta)).df()

def mostrar_grafico(nombre_archivo: str, ancho: int = 920) -> None:
    ruta = DIR_GRAFICOS / nombre_archivo
    if ruta.exists():
        display(Image(filename=str(ruta), width=ancho))
    else:
        display(Markdown(f"*Gráfico no encontrado: `{ruta.relative_to(RAIZ)}`*"))

def fmt_usd(valor: float) -> str:
    return f"USD {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

ventas = cargar_parquet("ventas_limpias.parquet")
productos = cargar_parquet("productos_limpios.parquet")
sucursales = cargar_parquet("sucursales_limpias.parquet")
tasas = cargar_parquet("tasas_limpias.parquet")
inventario = cargar_parquet("inventario_limpio.parquet")

ventas["fecha"] = pd.to_datetime(ventas["fecha"])
tasas["fecha"] = pd.to_datetime(tasas["fecha"])

resumen_archivos = pd.DataFrame([
    {"Tabla limpia": "ventas_limpias.parquet", "Filas": len(ventas), "Columnas": ventas.shape[1]},
    {"Tabla limpia": "productos_limpios.parquet", "Filas": len(productos), "Columnas": productos.shape[1]},
    {"Tabla limpia": "sucursales_limpias.parquet", "Filas": len(sucursales), "Columnas": sucursales.shape[1]},
    {"Tabla limpia": "tasas_limpias.parquet", "Filas": len(tasas), "Columnas": tasas.shape[1]},
    {"Tabla limpia": "inventario_limpio.parquet", "Filas": len(inventario), "Columnas": inventario.shape[1]},
])
display(resumen_archivos)
"""
        )
    )

    # =========================================================================
    # SECCIÓN 2: CALIDAD DE LOS DATOS Y LIMPIEZA APLICADA
    # =========================================================================
    celdas.append(
        celda_md(
            """
## 2. Calidad de los datos y limpieza aplicada

Antes de analizar ventas, clientes o inventario, el paso de auditoría (`src/01_auditoria_cruda.py`, reporte completo en `salidas/reportes/01_auditoria_cruda.txt`) detectó **cinco problemas** en los archivos de origen que distorsionaban cualquier resultado si no se corregían:

| Problema detectado en origen | Cantidad afectada | Impacto si no se corregía | Corrección aplicada |
| :--- | :---: | :--- | :--- |
| **Productos con registros históricos repetidos** (`maestro_productos.csv`) | 3 SKUs (`P0001`, `P0009`, `P0017`) / 43 filas para 40 productos | Al cruzar ventas con el catálogo se multiplicaban **1.604 filas** e inflaban ingresos | Se conservó únicamente 1 registro vigente por producto (`estado_catalogo = 'ACTIVO'`) |
| **Ventas en bolívares mezcladas con dólares** | 30 líneas el 14-nov-2026 en El Paraíso (S005) | Sumaba 15.476,98 Bs como si fueran dólares | Se convirtieron a dólares con la tasa oficial BCV de esa fecha (**47,15 Bs/USD** = **USD 328,25**) |
| **Registros duplicados exactos en caja** | 50 filas idénticas (26 en oct, 24 en nov) | Contaba dos veces la misma línea de compra | Se eliminaron las copias repetidas antes de filtrar o sumar |
| **Cobros fallidos por error de punto de venta** | 60 líneas (`ERROR_TIMEOUT_POS`: 33 oct, 27 nov) | Registraba ventas que nunca se concretaron | Se conservaron únicamente ventas con estado **COMPLETADA** |
| **Compras sin cliente identificado** | 4.360 filas / 2.541 tickets (`CLI_GENERICO_CAJA`, ~20%) | Si se tomaba como una sola persona, inflaba el gasto promedio por cliente | Se mantuvo para la venta total, pero se separó al analizar fidelización |

Además, todas las cifras comerciales se expresan en **dólares (USD) sin IVA**, ya que el impuesto recaudado no es ingreso propio del supermercado. A continuación se ejecutan controles automáticos sobre los datos limpios y se muestra el extracto real de la auditoría relacional.
"""
        )
    )

    celdas.append(
        celda_code(
            """
# Controles automáticos de integridad sobre los datos limpios
assert productos["id_producto"].is_unique, "Error: hay productos repetidos en el catálogo limpio."
assert len(productos) == 40, f"Se esperaban 40 productos activos, hay {len(productos)}."
assert (productos["estado_catalogo"] == "ACTIVO").all(), "Error: hay productos no activos en catálogo limpio."
assert (ventas["estado_transaccion"] == "COMPLETADA").all(), "Error: hay transacciones no completadas."
assert (ventas["cantidad"] > 0).all(), "Error: existen cantidades en cero o negativas."
assert (ventas["monto_sin_iva_usd"] > 0).all(), "Error: existen ventas en cero o negativas."
assert (inventario["stock_disponible"] >= 0).all(), "Error: existe stock negativo."

# Verificar consistencia de unidades de medida por categoría (no mezclar UN con KG)
um_por_cat = productos.groupby("categoria")["unidad_medida"].nunique()
assert (um_por_cat == 1).all(), "Error: alguna categoría mezcla UN y KG."

# Evidencia directa de la conversión de bolívares a dólares en ventas limpias
ves_convertidas = ventas[ventas["moneda_registro"] == "VES"]
resumen_ves = pd.DataFrame([{
    "Líneas originalmente en VES": len(ves_convertidas),
    "Total nominal (Bs)": ves_convertidas["monto_sin_iva_orig"].sum(),
    "Tasa BCV aplicada (Bs/USD)": ves_convertidas["tasa_bcv_bs_usd"].mean(),
    "Total convertido (USD sin IVA)": ves_convertidas["monto_sin_iva_usd"].sum(),
}])
print("Verificación de líneas en bolívares convertidas a dólares:")
display(resumen_ves)

controles = pd.DataFrame([
    {"Control de integridad": "Catálogo sin duplicados y 100% activo", "Resultado": f"{len(productos)} / 40 productos", "Estado": "OK"},
    {"Control de integridad": "Transacciones 100% completadas", "Resultado": f"{len(ventas):,} líneas", "Estado": "OK"},
    {"Control de integridad": "Cobertura continua de tasas oficiales BCV", "Resultado": f"{len(tasas)} días", "Estado": "OK"},
    {"Control de integridad": "Unidades consistentes por categoría (UN o KG)", "Resultado": "5 / 5 categorías", "Estado": "OK"},
    {"Control de integridad": "Combinaciones tienda-producto en inventario", "Resultado": f"{len(inventario)} pares", "Estado": "OK"},
])
display(controles)

# Evidencia directa generada por src/01_auditoria_cruda.py (sin duplicar lógica)
auditoria_txt = (DIR_REPORTES / "01_auditoria_cruda.txt").read_text(encoding="utf-8")
marcador_1n = "AUDITORIA RELACIONAL: CARDINALIDAD 1:N Y HUERFANOS"
print("\\nExtracto real de salidas/reportes/01_auditoria_cruda.txt (Cruce 1:N e integridad):")
print(auditoria_txt[auditoria_txt.index(marcador_1n):auditoria_txt.index("FIN DE LA AUDITORIA CRUDA")].strip())
"""
        )
    )

    # =========================================================================
    # SECCIÓN 3: CONCILIACIÓN DE FINANZAS Y RENTABILIDAD REAL
    # =========================================================================
    celdas.append(
        celda_md(
            """
## 3. Conciliación con Finanzas y rentabilidad real

Al descontar uno por uno los errores detectados en el punto anterior, las cifras preliminares de Finanzas cuadran exactamente con las ventas reales en dólares sin IVA:

* **Octubre 2026:** Finanzas reportó **USD 107.367,21**, pero la venta neta real fue **USD 100.739,45**. La diferencia (**+USD 6.627,76**) proviene de registros históricos del catálogo (+USD 6.084,88), cobros fallidos (+USD 318,13) y duplicados exactos (+USD 224,75).
* **Noviembre 2026:** Finanzas reportó **USD 119.012,07**, pero la venta neta real fue **USD 97.427,16**. La diferencia (**+USD 21.584,91**) combina catálogo repetido (+USD 5.994,18), duplicados (+USD 229,65), cobros fallidos (+USD 212,35) y los **bolívares sumados sin convertir (+USD 15.148,73)**.

> **Conclusión clave:** el falso crecimiento de **+10,85%** reportado por Finanzas nació principalmente por sumar bolívares como dólares solo en noviembre. En realidad, la venta mensual total bajó levemente, pero **la ganancia bruta en dólares creció**.
"""
        )
    )

    celdas.append(
        celda_code(
            """
mensual = (
    ventas.groupby("mes", as_index=False)
    .agg(
        dias_operacion=("fecha", "nunique"),
        facturas_unicas=("id_transaccion", "nunique"),
        venta_neta_usd=("monto_sin_iva_usd", "sum"),
        costo_usd=("costo_total_usd", "sum"),
        margen_bruto_usd=("margen_bruto_usd", "sum"),
    )
    .sort_values("mes")
)
mensual["margen_pct"] = (mensual["margen_bruto_usd"] / mensual["venta_neta_usd"]) * 100
mensual["vpd_usd"] = mensual["venta_neta_usd"] / mensual["dias_operacion"]
display(mensual)

oct_row = mensual.loc[mensual["mes"] == "2026-10"].iloc[0]
nov_row = mensual.loc[mensual["mes"] == "2026-11"].iloc[0]

delta_venta = nov_row["venta_neta_usd"] - oct_row["venta_neta_usd"]
delta_venta_pct = delta_venta / oct_row["venta_neta_usd"] * 100
delta_margen = nov_row["margen_bruto_usd"] - oct_row["margen_bruto_usd"]
delta_margen_pct = delta_margen / oct_row["margen_bruto_usd"] * 100
delta_margen_pp = nov_row["margen_pct"] - oct_row["margen_pct"]

# Cascada exacta leída directamente del reporte generado por src/02_etl_limpieza.py
concil_txt = (DIR_REPORTES / "02_etl_conciliacion.txt").read_text(encoding="utf-8")
inicio_c = concil_txt.index("--- Cascada exacta")
fin_c = concil_txt.index("[APORTE ADICIONAL] VALIDACION CAMBIARIA")
print("Conciliación exacta generada por src/02_etl_limpieza.py:")
print(concil_txt[inicio_c:fin_c].strip())

print(f"\\nVariación mensual real en ventas: {fmt_usd(delta_venta)} ({delta_venta_pct:+.2f}%)")
print(f"Variación mensual real en margen bruto: {fmt_usd(delta_margen)} ({delta_margen_pct:+.2f}% | {delta_margen_pp:+.2f} pp)")

mostrar_grafico("01_cascada_conciliacion_nov.png")
"""
        )
    )

    # =========================================================================
    # SECCIÓN 4: DESEMPEÑO POR SUCURSAL, DÍAS OPERADOS Y TIENDAS COMPARABLES
    # =========================================================================
    celdas.append(
        celda_md(
            """
## 4. Desempeño por sucursal, días operados y Tiendas Comparables

Una variación mensual puede confundir si no se toma en cuenta **cuántos días abrió realmente cada tienda**. Al revisar sucursal por sucursal aparecen tres hechos clave:

1. **Noviembre tuvo un día calendario menos (30 vs. 31 días):** solo ese día explica una baja mecánica de **-3,23%** en la venta mensual. En **Venta Promedio Diaria (VPD)** toda la cadena se mantuvo prácticamente igual (**USD 3.249,66** vs. **USD 3.247,57/día**, apenas **-0,06%**).
2. **Los Cedros (S003) no se desplomó:** su caída mensual de **-38,01%** ocurrió porque estuvo **cerrada los primeros 10 días de noviembre** (operó 20 días frente a 31 en octubre). En los días que sí abrió, su venta diaria bajó solo **-3,92%** (**USD 451,12** a **USD 433,43/día**), un ajuste moderado parecido al de Altamira Sur.
3. **Bello Monte (S008) es una apertura reciente:** inició operaciones el 16 de noviembre (15 días abiertos y 0 en octubre). Debe analizarse por separado al medir el crecimiento orgánico, aunque debutó como la tienda **más eficiente por metro cuadrado** de la cadena.

Al aislar las **6 Tiendas Comparables** (las que abrieron ambos meses completos, sin S003 ni S008), la operación real **creció +1,99% en venta diaria** y **+6,77% en margen bruto**. Ambos meses tuvieron exactamente **9 días de fin de semana**, y el crecimiento se dio tanto entre semana como los sábados y domingos.
"""
        )
    )

    celdas.append(
        celda_code(
            """
suc_mes = (
    ventas.groupby(["id_sucursal", "nombre_sucursal", "formato", "m2_piso", "mes"], as_index=False)
    .agg(
        dias_operados=("fecha", "nunique"),
        venta_usd=("monto_sin_iva_usd", "sum"),
        margen_usd=("margen_bruto_usd", "sum"),
    )
)
suc_mes["vpd_usd"] = suc_mes["venta_usd"] / suc_mes["dias_operados"]
suc_mes["usd_m2_dia"] = suc_mes["vpd_usd"] / suc_mes["m2_piso"]

oct_s = suc_mes[suc_mes["mes"] == "2026-10"].rename(columns={
    "dias_operados": "dias_oct", "venta_usd": "venta_oct", "margen_usd": "margen_oct",
    "vpd_usd": "vpd_oct", "usd_m2_dia": "m2_dia_oct"
})
nov_s = suc_mes[suc_mes["mes"] == "2026-11"].rename(columns={
    "dias_operados": "dias_nov", "venta_usd": "venta_nov", "margen_usd": "margen_nov",
    "vpd_usd": "vpd_nov", "usd_m2_dia": "m2_dia_nov"
})

tabla_suc = oct_s[["id_sucursal", "nombre_sucursal", "formato", "m2_piso", "dias_oct", "venta_oct", "margen_oct", "vpd_oct"]].merge(
    nov_s[["id_sucursal", "nombre_sucursal", "formato", "m2_piso", "dias_nov", "venta_nov", "margen_nov", "vpd_nov", "m2_dia_nov"]],
    on=["id_sucursal", "nombre_sucursal", "formato", "m2_piso"],
    how="outer",
).fillna(0)

tabla_suc["var_vpd_pct"] = tabla_suc.apply(
    lambda r: ((r["vpd_nov"] - r["vpd_oct"]) / r["vpd_oct"] * 100) if r["vpd_oct"] > 0 else float("nan"),
    axis=1,
)
tabla_suc["grupo"] = tabla_suc["id_sucursal"].apply(
    lambda s: "Cierre temporal" if s == "S003" else ("Apertura Nov" if s == "S008" else "Comparable (SSS)")
)
display(tabla_suc.sort_values("id_sucursal"))

# Tiendas Comparables (SSS: 6 tiendas completas ambos meses)
sss = tabla_suc[tabla_suc["grupo"] == "Comparable (SSS)"]
vpd_sss_oct = sss["vpd_oct"].sum()
vpd_sss_nov = sss["vpd_nov"].sum()
var_sss_vpd = (vpd_sss_nov - vpd_sss_oct) / vpd_sss_oct * 100
var_sss_margen = (sss["margen_nov"].sum() - sss["margen_oct"].sum()) / sss["margen_oct"].sum() * 100
print(f"SSS (6 tiendas) VPD Oct -> Nov: {fmt_usd(vpd_sss_oct)} -> {fmt_usd(vpd_sss_nov)} ({var_sss_vpd:+.2f}%)")
print(f"SSS (6 tiendas) Margen bruto variación: {var_sss_margen:+.2f}%")

# Control de fines de semana en SSS
sss_base = ventas[ventas["id_sucursal"].isin(set(sss["id_sucursal"]))].copy()
sss_base["es_fds"] = sss_base["fecha"].dt.dayofweek >= 5
fds = (
    sss_base.groupby(["mes", "es_fds"], as_index=False)
    .agg(dias=("fecha", "nunique"), venta_usd=("monto_sin_iva_usd", "sum"))
)
fds["vpd_usd"] = fds["venta_usd"] / fds["dias"]
fds["tipo_dia"] = fds["es_fds"].map({True: "Fin de semana", False: "Entre semana"})
display(fds[["mes", "tipo_dia", "dias", "vpd_usd"]].sort_values(["tipo_dia", "mes"]))

# Puente exacto de la variación mensual total (-USD 3.312,29)
impacto_calendario_sss = -vpd_sss_oct
impacto_crecimiento_sss = (vpd_sss_nov - vpd_sss_oct) * 30
s003 = tabla_suc[tabla_suc["id_sucursal"] == "S003"].iloc[0]
impacto_cierre_s003 = (s003["dias_nov"] - s003["dias_oct"]) * s003["vpd_oct"]
impacto_ritmo_s003 = (s003["vpd_nov"] - s003["vpd_oct"]) * s003["dias_nov"]
impacto_apertura_s008 = tabla_suc[tabla_suc["id_sucursal"] == "S008"]["venta_nov"].iloc[0]

puente_total = (
    impacto_calendario_sss + impacto_crecimiento_sss +
    impacto_cierre_s003 + impacto_ritmo_s003 + impacto_apertura_s008
)
delta_real = tabla_suc["venta_nov"].sum() - tabla_suc["venta_oct"].sum()
assert abs(puente_total - delta_real) < 0.05, "El puente de ventas no cuadra."

puente_df = pd.DataFrame([
    {"Factor explicativo": "1 día calendario menos en SSS (31 -> 30)", "Impacto USD": impacto_calendario_sss},
    {"Factor explicativo": "Crecimiento diario orgánico en SSS", "Impacto USD": impacto_crecimiento_sss},
    {"Factor explicativo": "Días cerrados en Los Cedros (S003: 11 días menos)", "Impacto USD": impacto_cierre_s003},
    {"Factor explicativo": "Ajuste diario en Los Cedros (días abiertos)", "Impacto USD": impacto_ritmo_s003},
    {"Factor explicativo": "Apertura de Bello Monte (S008: 15 días)", "Impacto USD": impacto_apertura_s008},
    {"Factor explicativo": "Variación mensual neta total", "Impacto USD": puente_total},
])
display(puente_df)

mostrar_grafico("02_vpd_sucursales_oct_vs_nov.png")
mostrar_grafico("03_productividad_m2_extra.png")
"""
        )
    )

    # =========================================================================
    # SECCIÓN 5: DIAGNÓSTICO POR CATEGORÍA (PRECIO VS. VOLUMEN) Y MARGEN
    # =========================================================================
    celdas.append(
        celda_md(
            """
## 5. Diagnóstico por categoría: efecto precio vs. volumen

Cada categoría se mide en su propia unidad natural (**unidades `UN`** en Bebidas, Despensa Seca y Cuidado Personal; **kilogramos `KG`** en Carnicería y Charcutería), sin mezclar kilos con unidades.

El movimiento comercial estuvo marcado por **dos cambios opuestos de precio**:

* **Bebidas y Licores (UN) — Rebaja de ~5% que disparó el volumen:** la venta diaria en unidades creció **+16,89%** y la venta promedio diaria en dólares subió **+9,85%** (**+12,02%** en SSS). Su margen bruto cedió **-3,35 pp**, pero el salto de demanda agotó 3 productos en Valle Arriba (S004) y Altamira Sur (S001).
* **Charcutería y Lácteos (KG) — Alza de +20% que frenó volumen pero impulsó la ganancia:** el volumen cayó **-23,20%** (con mayor golpe en Altamira Sur, Sabana Grande, Los Cedros y Parque Central), pero el margen subió de **27,66% a 39,73% (+12,07 pp)**, sumando **+USD 2.032,61** adicionales de margen bruto. Esta sola categoría explica toda la mejora de rentabilidad de la cadena.
* **Carnicería, Despensa Seca y Cuidado Personal:** mantuvieron precios prácticamente estables con leves variaciones de volumen.
"""
        )
    )

    celdas.append(
        celda_code(
            """
dias_mes = {"2026-10": 31, "2026-11": 30}
cat_mes = (
    ventas.groupby(["categoria", "unidad_medida", "mes"], as_index=False)
    .agg(
        volumen=("cantidad", "sum"),
        venta_usd=("monto_sin_iva_usd", "sum"),
        margen_usd=("margen_bruto_usd", "sum"),
    )
)
cat_mes["dias"] = cat_mes["mes"].map(dias_mes)
cat_mes["vol_dia"] = cat_mes["volumen"] / cat_mes["dias"]
cat_mes["vpd_usd"] = cat_mes["venta_usd"] / cat_mes["dias"]
cat_mes["precio_prom"] = cat_mes["venta_usd"] / cat_mes["volumen"]
cat_mes["margen_pct"] = (cat_mes["margen_usd"] / cat_mes["venta_usd"]) * 100

cat_oct = cat_mes[cat_mes["mes"] == "2026-10"].drop(columns=["mes", "dias"])
cat_nov = cat_mes[cat_mes["mes"] == "2026-11"].drop(columns=["mes", "dias"])
tabla_cat = cat_oct.merge(cat_nov, on=["categoria", "unidad_medida"], suffixes=("_oct", "_nov"))

tabla_cat["var_precio_pct"] = (tabla_cat["precio_prom_nov"] - tabla_cat["precio_prom_oct"]) / tabla_cat["precio_prom_oct"] * 100
tabla_cat["var_vol_dia_pct"] = (tabla_cat["vol_dia_nov"] - tabla_cat["vol_dia_oct"]) / tabla_cat["vol_dia_oct"] * 100
tabla_cat["var_vpd_pct"] = (tabla_cat["vpd_usd_nov"] - tabla_cat["vpd_usd_oct"]) / tabla_cat["vpd_usd_oct"] * 100
tabla_cat["efecto_vol_dia_usd"] = (tabla_cat["vol_dia_nov"] - tabla_cat["vol_dia_oct"]) * tabla_cat["precio_prom_oct"]
tabla_cat["efecto_precio_dia_usd"] = (tabla_cat["precio_prom_nov"] - tabla_cat["precio_prom_oct"]) * tabla_cat["vol_dia_nov"]
tabla_cat["delta_margen_usd"] = tabla_cat["margen_usd_nov"] - tabla_cat["margen_usd_oct"]
tabla_cat["delta_margen_pp"] = tabla_cat["margen_pct_nov"] - tabla_cat["margen_pct_oct"]

cols = [
    "categoria", "unidad_medida", "var_precio_pct", "var_vol_dia_pct", "var_vpd_pct",
    "efecto_vol_dia_usd", "efecto_precio_dia_usd", "delta_margen_usd", "delta_margen_pp"
]
display(tabla_cat[cols].sort_values("var_vpd_pct", ascending=False))

mostrar_grafico("04_categorias_precio_vs_volumen.png")
mostrar_grafico("06_margen_categorias_pareto_extra.png")
"""
        )
    )

    # =========================================================================
    # SECCIÓN 6: CLIENTES FIDELIZADOS
    # =========================================================================
    celdas.append(
        celda_md(
            """
## 6. Comportamiento de los clientes fidelizados

Para medir correctamente si los clientes están gastando más o menos, se aplicaron dos reglas clave:

1. **Separar las compras sin identificación (`CLI_GENERICO_CAJA`):** representan cerca del **20% de las ventas**. Si se mezclaran como si fueran una sola persona, el gasto promedio mensual parecería **+24,1% más alto** de lo que realmente es.
2. **Calcular el Ticket Promedio por factura completa:** nunca por línea de producto, ya que cada factura agrupa en promedio más de un artículo.

Sobre la base fidelizada (~80% de los ingresos), la cartera se mantiene **sana y leal**: el ticket promedio por visita creció, la retención de octubre a noviembre superó el **93%** y en las 6 tiendas comparables el gasto mensual por cliente aumentó ligeramente.
"""
        )
    )

    celdas.append(
        celda_code(
            """
fidelizados = ventas[ventas["es_cliente_fidelizado"]].copy()
tx_global = ventas.groupby(["mes", "id_transaccion"], as_index=False)["monto_sin_iva_usd"].sum()
tx_fid = fidelizados.groupby(["mes", "id_transaccion", "id_cliente"], as_index=False)["monto_sin_iva_usd"].sum()

resumen_cli = []
for m in ["2026-10", "2026-11"]:
    tg = tx_global[tx_global["mes"] == m]
    tf = tx_fid[tx_fid["mes"] == m]
    venta_fid = tf["monto_sin_iva_usd"].sum()
    venta_gen = ventas[(ventas["mes"] == m) & (~ventas["es_cliente_fidelizado"])]["monto_sin_iva_usd"].sum()
    n_cli = tf["id_cliente"].nunique()
    resumen_cli.append({
        "Mes": m,
        "Clientes fidelizados únicos": n_cli,
        "Ticket prom. global (USD)": tg["monto_sin_iva_usd"].mean(),
        "Ticket prom. fidelizado (USD)": tf["monto_sin_iva_usd"].mean(),
        "Frecuencia (visitas/cliente)": len(tf) / n_cli,
        "Gasto mensual/cliente (USD)": venta_fid / n_cli,
        "Venta genérica caja (%)": venta_gen / (venta_fid + venta_gen) * 100,
    })
display(pd.DataFrame(resumen_cli))

cli_oct = set(fidelizados[fidelizados["mes"] == "2026-10"]["id_cliente"])
cli_nov = set(fidelizados[fidelizados["mes"] == "2026-11"]["id_cliente"])
retenidos = len(cli_oct & cli_nov)
retencion_pct = retenidos / len(cli_oct) * 100

nov_all = ventas[ventas["mes"] == "2026-11"]
gasto_real_nov = fidelizados[fidelizados["mes"] == "2026-11"]["monto_sin_iva_usd"].sum() / len(cli_nov)
gasto_sesgado_nov = nov_all["monto_sin_iva_usd"].sum() / nov_all["id_cliente"].nunique()
sesgo_pct = (gasto_sesgado_nov - gasto_real_nov) / gasto_real_nov * 100

print(f"Retención Oct -> Nov: {retenidos:,} de {len(cli_oct):,} clientes ({retencion_pct:.1f}%)")
print(f"Control de sesgo (noviembre): sin genérico = {fmt_usd(gasto_real_nov)} vs. con genérico = {fmt_usd(gasto_sesgado_nov)} ({sesgo_pct:+.1f}%)")

mostrar_grafico("05_clientes_fidelizados.png")
"""
        )
    )

    # =========================================================================
    # SECCIÓN 7: SALUD DEL INVENTARIO Y PRIORIDADES PARA DICIEMBRE
    # =========================================================================
    celdas.append(
        celda_md(
            """
## 7. Salud del inventario y 3 prioridades para diciembre

Para calcular cuántos días alcanza el inventario actual (**Días de Inventario o DOI**), dividimos el stock disponible entre la venta diaria real de noviembre **usando los días que abrió cada tienda** (30 días en las 6 tiendas completas, **20 en Los Cedros** y **15 en Bello Monte**). Dividir a ciegas entre 30 duplicaría la cobertura aparente de Bello Monte y crearía falsas alertas.

La salud general del surtido al 30 de noviembre es sólida: **308 de 320 combinaciones tienda-producto (96,2%) están en rango saludable** (7 a 60 días), sin stock muerto. Todo el desbalance se concentra en **12 casos**:

* **6 quiebres de stock (0 unidades disponibles):** todos en **Bebidas y Licores** (`P0025`, `P0026`, `P0027`) en **Valle Arriba (S004)** y **Altamira Sur (S001)**. Ponen en riesgo **USD 134,59 diarios** en ventas (**USD 942,16 por semana de retraso**), pero ya cuentan con pedidos en tránsito (~14 días de cobertura).
* **6 focos de sobre-stock severo (más de 60 días):** todos en **Cuidado Personal** (`P0033`, `P0034`, `P0035`) en **Parque Central (S002)** y **Prados del Este (S007)**, con **USD 4.626,50** atrapados (98 a 135 días de cobertura). Llevarlos a un techo sano de 30 días libera hasta **USD 3.487,00** en capital de trabajo.

Como **no hay productos en común** entre los quiebres y el sobre-stock, cada grupo requiere su propia acción.
"""
        )
    )

    celdas.append(
        celda_code(
            """
dias_nov_suc = (
    ventas[ventas["mes"] == "2026-11"]
    .groupby("id_sucursal")["fecha"]
    .nunique()
    .rename("dias_operados_nov")
)
venta_nov_sp = (
    ventas[ventas["mes"] == "2026-11"]
    .groupby(["id_sucursal", "id_producto"], as_index=False)
    .agg(
        unidades_nov=("cantidad", "sum"),
        venta_nov_usd=("monto_sin_iva_usd", "sum"),
        margen_nov_usd=("margen_bruto_usd", "sum"),
    )
)

inv = (
    inventario
    .merge(productos[["id_producto", "descripcion", "categoria", "costo_unitario_usd"]], on="id_producto", how="left")
    .merge(sucursales[["id_sucursal", "nombre_sucursal"]], on="id_sucursal", how="left")
    .merge(dias_nov_suc, on="id_sucursal", how="left")
    .merge(venta_nov_sp, on=["id_sucursal", "id_producto"], how="left")
)

inv["unidades_nov"] = inv["unidades_nov"].fillna(0.0)
inv["venta_nov_usd"] = inv["venta_nov_usd"].fillna(0.0)
inv["margen_nov_usd"] = inv["margen_nov_usd"].fillna(0.0)
inv["demanda_diaria_un"] = inv["unidades_nov"] / inv["dias_operados_nov"]
inv["venta_diaria_usd"] = inv["venta_nov_usd"] / inv["dias_operados_nov"]
inv["capital_disp_usd"] = inv["stock_disponible"] * inv["costo_unitario_usd"]
inv["capital_transito_usd"] = inv["stock_en_transito"] * inv["costo_unitario_usd"]

inv["doi_dias"] = inv.apply(
    lambda r: (r["stock_disponible"] / r["demanda_diaria_un"]) if r["demanda_diaria_un"] > 0 else float("inf"),
    axis=1,
)
inv["cobertura_transito_dias"] = inv.apply(
    lambda r: (r["stock_en_transito"] / r["demanda_diaria_un"]) if r["demanda_diaria_un"] > 0 else 0.0,
    axis=1,
)

quiebres = inv[inv["stock_disponible"] == 0].copy()
stock_muerto = inv[(inv["stock_disponible"] > 0) & (inv["unidades_nov"] == 0)].copy()
sobrestock = inv[(inv["demanda_diaria_un"] > 0) & (inv["doi_dias"] > 60)].copy()
sobrestock["capital_excedente_30d"] = (
    (sobrestock["stock_disponible"] - 30 * sobrestock["demanda_diaria_un"]) * sobrestock["costo_unitario_usd"]
).clip(lower=0)

print(f"Capital total en stock disponible: {fmt_usd(inv['capital_disp_usd'].sum())}")
print(f"Capital total en tránsito: {fmt_usd(inv['capital_transito_usd'].sum())}")
print(f"Quiebres (stock = 0): {len(quiebres)} | Venta diaria en riesgo: {fmt_usd(quiebres['venta_diaria_usd'].sum())}")
print(f"Stock muerto (stock > 0 sin venta): {len(stock_muerto)}")
print(f"Sobre-stock severo (DOI > 60d): {len(sobrestock)} | Capital atrapado: {fmt_usd(sobrestock['capital_disp_usd'].sum())} | Liberable a 30d: {fmt_usd(sobrestock['capital_excedente_30d'].sum())}")
print(f"Productos en común entre quiebres y sobre-stock: {len(set(quiebres['id_producto']) & set(sobrestock['id_producto']))}")

print("\\n--- Quiebres críticos (Bebidas) ---")
display(quiebres[["id_sucursal", "nombre_sucursal", "id_producto", "descripcion", "venta_diaria_usd", "stock_en_transito", "cobertura_transito_dias"]].sort_values("venta_diaria_usd", ascending=False))

print("\\n--- Focos de sobre-stock (Cuidado Personal) ---")
display(sobrestock[["id_sucursal", "nombre_sucursal", "id_producto", "descripcion", "doi_dias", "capital_disp_usd", "capital_excedente_30d"]].sort_values("capital_disp_usd", ascending=False))

mostrar_grafico("07_inventario_quiebres_riesgo.png")
mostrar_grafico("08_inventario_sobrestock_capital.png")
"""
        )
    )

    celdas.append(
        celda_md(
            """
### Plan de acción recomendado para diciembre (3 prioridades cuantificadas)

1. **Asegurar el abastecimiento inmediato de Bebidas en Altamira Sur (S001) y Valle Arriba (S004):** dar prioridad de descarga y reposición a los **6 pedidos en tránsito** (~14 días de cobertura) y subir temporalmente el stock de seguridad para temporada alta. Esto protege **USD 134,59 diarios** en ventas (**USD 942,16 por semana de retraso**).
2. **Liberar hasta USD 3.487,00 de capital atrapado en Cuidado Personal (Parque Central S002 y Prados del Este S007):** frenar nuevas compras de `P0033`, `P0034` y `P0035` en esas dos tiendas, redistribuir excedentes a las otras 6 sucursales y activar combos o descuentos aprovechando su margen saludable.
3. **Diferenciar precios en Charcutería por tienda y ampliar la identificación en caja:** moderar selectivamente el alza de +20% en las sucursales más sensibles al precio (Altamira Sur, Sabana Grande, Los Cedros y Parque Central) sin sacrificar el margen obtenido en Valle Arriba, e impulsar el registro de clientes en caja para captar parte del ~20% de ventas hoy no identificadas.
"""
        )
    )

    return celdas


def generar_notebook() -> None:
    notebook = {
        "cells": construir_celdas(),
        "metadata": {
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {
                "name": "python",
                "version": "3.14",
                "mimetype": "text/x-python",
                "file_extension": ".py",
            },
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }

    RUTA_NOTEBOOK.write_text(
        json.dumps(notebook, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Notebook generado exitosamente en: {RUTA_NOTEBOOK}")
    print(f"Total de celdas: {len(notebook['cells'])}")


if __name__ == "__main__":
    generar_notebook()