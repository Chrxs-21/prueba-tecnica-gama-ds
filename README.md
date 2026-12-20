# Análisis Comercial — Supermercados Gama (Octubre vs. Noviembre 2026)

Informe ejecutivo y pipeline analítico reproducible de extremo a extremo para conciliar las diferencias reportadas entre **Finanzas (+10,85%)** y **Operaciones (~-3%)**, evaluar el desempeño real por sucursal, categoría y clientes, y definir las prioridades de inventario y precios para diciembre.

---

## Resumen Ejecutivo

* **Venta neta real conciliada (USD sin IVA):** pasó de **USD 100.739,45** en octubre a **USD 97.427,16** en noviembre (**-3,29%** mensual). El falso crecimiento reportado por Finanzas se originó por cruces 1:N en el catálogo histórico, duplicados exactos, cobros fallidos (`ERROR_TIMEOUT_POS`) y 30 líneas en bolívares sumadas sin convertir.
* **Rentabilidad en expansión:** el margen bruto creció de **USD 28.788,45 (28,58%)** a **USD 30.109,67 (30,90%)**, es decir, **+USD 1.321,22 (+4,59% | +2,33 pp)**.
* **Desempeño comparable (SSS) positivo:** al descontar el día calendario menos de noviembre (30 vs. 31), el cierre temporal de **Los Cedros (S003)** durante 10 días y la apertura de **Bello Monte (S008)** el 16 de noviembre, las **6 tiendas comparables** crecieron **+1,99%** en venta promedio diaria y **+6,77%** en margen bruto.
* **Clientes fielizados sanos:** tras aislar las ventas genéricas en caja (`CLI_GENERICO_CAJA`, ~20% de los ingresos), la retención octubre–noviembre superó el **93%** con ticket promedio al alza.
* **Salud del inventario:** **308 de 320 combinaciones tienda-producto (96,2%)** están en rango saludable y no hay stock muerto. Los desbalances se concentran en **6 quiebres de Bebidas** y **6 focos de sobre-stock en Cuidado Personal**.

### 3 Prioridades para Diciembre

1. **Abastecimiento de Bebidas (S001 Altamira Sur y S004 Valle Arriba):** priorizar la recepción de los **6 pedidos en tránsito** (~14 días de cobertura) para proteger **USD 134,59/día** en ventas en riesgo (**USD 942,16 por semana de retraso**).
2. **Liberación de capital en Cuidado Personal (S002 Parque Central y S007 Prados del Este):** frenar compras, redistribuir excedentes y activar promociones sobre `P0033`, `P0034` y `P0035` para liberar hasta **USD 3.487,00** (llevando cobertura de 98–135 días a 30 días).
3. **Ajuste selectivo de precios en Charcutería e identificación en caja:** moderar el alza de +20% en las tiendas más sensibles al volumen sin sacrificar margen en Valle Arriba, e incentivar el registro de clientes en caja para capturar parte del ~20% de ventas no identificadas.

---

## Cómo reproducir el proyecto (1 clic)

El repositorio incluye los datos de origen (`datos/`) para facilitar la revisión en un entorno privado y está diseñado para ejecutarse completo con **Run All**.

1. **Crear y activar el entorno virtual e instalar dependencias** (verificado en Python 3.14.3):
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
   *(En macOS/Linux: `source .venv/bin/activate`)*

2. **Abrir el notebook principal:**
   * En VS Code: abre `analisis_comercial_gama.ipynb` y selecciona el kernel `.venv`.
   * O en el navegador: ejecuta `jupyter notebook` y abre `analisis_comercial_gama.ipynb`.

3. **Ejecutar todo (`Restart Kernel & Run All`):**
   La primera celda corre automáticamente el pipeline completo (`src/01` a `src/05`) usando `sys.executable`, regenera los archivos `.parquet`, reportes `.txt` y gráficos `.png`, y carga las tablas limpias con **DuckDB** (sin requerir `pyarrow` ni `fastparquet`).

---

## Estructura del Repositorio

```text
├── datos/                                 # 5 CSV originales (ventas, maestros, tasas BCV e inventario)
├── src/
│   ├── 01_auditoria_cruda.py              # Perfilado literal y auditoría de cardinalidad 1:N
│   ├── 02_etl_limpieza.py                 # Limpieza, conversión VES->USD, asserts y conciliación
│   ├── 03_sucursales_sss.py               # Análisis por sucursal, días operados y Tiendas Comparables
│   ├── 04_categorias_clientes.py          # Efecto precio vs. volumen (UN/KG) y fidelización
│   ├── 05_inventario_capital_trabajo.py   # DOI ajustado, quiebres y sobre-stock
│   └── 06_generar_notebook.py             # Generador automático del notebook final
├── salidas/
│   ├── graficos/                          # 8 visualizaciones ejecutivas (.png a 300 DPI)
│   ├── reportes/                          # Respaldos tabulares en texto (.txt) de cada sprint
│   └── datos_procesados/                  # Tablas Parquet (ignoradas en Git; se regeneran con Run All)
├── analisis_comercial_gama.ipynb          # Informe ejecutivo principal (ya ejecutado con salidas visibles)
├── requirements.txt                       # Dependencias exactas del entorno
└── .gitignore                             # Exclusión de entorno virtual y archivos regenerables
```

---

## Hallazgos Clave de Calidad de Datos Corregidos

| Anomalía en origen | Magnitud detectada | Tratamiento aplicado |
| :--- | :--- | :--- |
| Catálogo histórico repetido (`maestro_productos.csv`) | 3 SKUs (`P0001`, `P0009`, `P0017`), 43 filas para 40 productos (+1.604 filas al cruzar) | Filtro a `estado_catalogo = 'ACTIVO'` antes del cruce |
| Ventas en bolívares mezcladas con dólares | 30 líneas el 14-nov-2026 en S005 (`15.476,98 Bs`) | Conversión con tasa oficial BCV del día (**47,15 Bs/USD** = **USD 328,25**) |
| Duplicados exactos en caja | 50 filas (26 en oct, 24 en nov) | Deduplicación de fila completa antes de filtrar |
| Cobros fallidos (`ERROR_TIMEOUT_POS`) | 60 líneas (33 en oct, 27 en nov) | Conservación exclusiva de `estado_transaccion = 'COMPLETADA'` |
| Compras sin cliente identificado (`CLI_GENERICO_CAJA`) | 4.360 filas / 2.541 tickets (~20%) | Se incluyen en venta total, pero se excluyen de métricas de fidelización |

---

## Stack Tecnológico

* **Python 3.14.3**
* **DuckDB 2.0.1** (SQL analítico y lectura/escritura nativa de Parquet)
* **Pandas 3.1.2**, **Matplotlib 3.11.2**, **Seaborn 0.13.2**
* **Jupyter / ipykernel** (informe interactivo reproducible)