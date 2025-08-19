
# 🧺 Mi Hogar en Orden — Plus (Streamlit)

**Mejoras clave sobre el MVP:**

- **Presupuesto por categoría** (además del presupuesto mensual global).
- **Categorías y ubicaciones dinámicas** (puedes escribir nuevas; ya no estás limitado a una lista fija).
- **Lista de compras automática** (bajo stock, por vencer o por agotarse) con exportación a **CSV y Excel**.
- **Evolución de precio por producto** (gráfico en Reportes usando el histórico de compras).
- **Exportación a Excel multihoja** (Inventario, Compras, Items, Presupuestos por categoría).
- **Creador de compras** con editor tabular y precios unitarios.
- Compatibilidad con tu base `mi_hogar_en_orden.db` (SQLite).

## 🚀 Cómo ejecutar
1. Requisitos: **Python 3.9+**.
2. Instala dependencias:
   ```bash
   pip install -r requirements.txt
   ```
3. Ejecuta:
   ```bash
   streamlit run app.py
   ```

> Si ya tenías datos de la versión anterior, se reutiliza el mismo archivo `mi_hogar_en_orden.db`.

## 🧩 Módulos
- **Dashboard**: métricas, alertas y panel de presupuesto por categoría.
- **Inventario**: alta/edición con categorías/ubicaciones dinámicas, filtros y acciones rápidas.
- **Compras**: registro con items y precios unitarios, opción de actualizar inventario.
- **Lista de compras**: sugeridos por bajo stock, vencimiento o agotamiento; exportable a CSV/XLSX.
- **Reportes**: gasto mensual, top tiendas, categorías y productos; **evolución de precio** por producto.
- **Configuración**: alertas, presupuesto global y **presupuesto por categoría**.
- **Exportar/Importar**: CSV y **Excel multihoja** + importación de inventario.

## 📄 Notas
- Para la **evolución de precio**, el gráfico usa el promedio mensual de `unit_price` de cada producto.
- Los **presupuestos por categoría** se comparan contra el gasto del mes actual (sumatoria de `subtotal` de items).

## 🪟 Windows (opcional)
Ejecuta `run_app.bat` para abrir la app con doble clic (activa el entorno si existe, instala deps y lanza Streamlit).

