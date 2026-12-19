# Prueba Técnica — Analítica Comercial Supermercados Gama (Oct–Nov 2026)

Análisis reproducible de ventas, desempeño comercial e inventario de una cadena de 8 sucursales para explicar la variación entre **octubre y noviembre de 2026** y resolver la discrepancia entre las cifras de Finanzas y Operaciones.

**Stack técnico:** Python (`pandas`, `matplotlib`, `seaborn`) + SQL embebido con `duckdb`.

---

## Estructura del proyecto

```text
prueba-tecnica-gama-ds/
├── datos/                        # [Ignorado en Git] 5 CSV crudos entregados
├── src/
│   ├── 01_auditoria_cruda.py     # Inspección inicial y calidad de datos (DuckDB SQL)
│   ├── 02_etl_limpieza.py        # Limpieza, validaciones y conciliación de Finanzas
│   ├── 03_sucursales_sss.py      # VPD, días operados reales y tiendas comparables (SSS)
│   ├── 04_categorias_clientes.py # Precio vs. volumen por categoría y clientes fidelizados
│   └── 05_inventario_doi.py      # DOI, capital inmovilizado, quiebres y sobre-stock
├── salidas/
│   ├── datos_procesados/         # [Ignorado en Git] Tablas limpias locales
│   ├── reportes/                 # [Ignorado en Git] Resúmenes temporales de consola
│   └── graficos/                 # [Versionado] Gráficos PNG a 300 DPI
├── entregables/                  # [Versionado] Resumen ejecutivo (máx. 3 láminas)
├── .gitignore
├── requirements.txt
└── README.md
```

---

## Archivos de entrada (carpeta local `datos/`)

Por confidencialidad, los datos originales no se suben a este repositorio. Para reproducir el análisis, deben ubicarse en `datos/` con sus nombres originales:

1. `ventas_oct_nov_2026.csv`
2. `maestro_productos.csv`
3. `maestro_sucursales.csv`
4. `tasas_bcv.csv`
5. `inventario_cierre_nov2026.csv`

---

## Alcance del proyecto (requerimientos del enunciado)

* **Parte A — Auditoría y calidad de datos:** diagnóstico de las 5 tablas, anomalías, duplicados, estados inválidos, monedas y cardinalidad; conciliación de la cifra de Finanzas vs. Venta Neta real en USD y Margen Bruto.
* **Parte B — Desempeño comercial:** comparación en Monto Total y Venta Promedio Diaria (VPD), días operados reales por tienda (incluyendo `S003` Los Cedros y `S008` Bello Monte), Same-Store Sales (SSS), efecto Precio vs. Volumen por categoría y métricas de clientes fidelizados.
* **Parte C — Inventario y capital de trabajo:** Días de Inventario (DOI) usando VPD normalizada de noviembre, capital inmovilizado a costo, quiebres de alta rotación y sobre-stock severo (mayor a 60 días).
* **Parte D — Síntesis ejecutiva:** máximo 3 láminas dirigidas al Gerente General con diagnóstico, focos críticos y 3 recomendaciones cuantificadas para diciembre.

---

## Aportes adicionales al enunciado

Los análisis siguientes **no están pedidos explícitamente en el enunciado**, pero se incluyen como valor agregado para reforzar el rigor técnico y de negocio. Dentro del código, gráficos e informe se identificarán siempre con la etiqueta `[Aporte adicional]` (y sufijo `_extra` en gráficos independientes):

1. **Pruebas automatizadas de integridad (`assert`)** dentro del ETL para validar unicidad de claves, consistencia fiscal (`con IVA` vs. `sin IVA + IVA`), costos válidos e integridad referencial.
2. **Productividad por piso de venta (`USD / m² / día`)** y comparación por formato (`Plus`, `Super`, `Express`) usando `m2_piso`.
3. **Stock muerto puro y DOI con stock en tránsito**, separando SKUs con venta diaria igual a cero y distinguiendo quiebres con reposición en camino de quiebres sin cobertura.
4. **Análisis Pareto (80/20) de capital inmovilizado y contribución al margen en USD**, para priorizar los SKUs y sucursales de mayor impacto real.
5. **Diagnóstico de efecto cambiario y mezcla de medios de pago** con `tasas_bcv.csv`, para verificar si existen distorsiones por moneda de registro o tasa diaria.

---

## Flujo de trabajo en Git

Se utiliza un flujo secuencial por Sprints con ramas `main` (hitos estables) → `develop` (integración por Sprint) → ramas específicas (`chore/...`, `feat/...`, `docs/...`), con commits en español bajo convención *Conventional Commits*.

---

## Reproducción y hallazgos

* **Requisitos e instalación:** pendiente de registrar en `requirements.txt` tras verificar versiones locales.
* **Ejecución:** pendiente de completar al finalizar los scripts en `src/`.
* **Hallazgos principales:** se documentarán aquí una vez concluida la auditoría y el análisis de datos reales.