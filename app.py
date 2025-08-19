
# -*- coding: utf-8 -*-
import sqlite3
import pandas as pd
import streamlit as st
import datetime as dt
from io import BytesIO

DB_PATH = "mi_hogar_en_orden.db"

# ===================== DB UTILS & MIGRATIONS =====================
def init_db():
    with sqlite3.connect(DB_PATH) as con:
        cur = con.cursor()
        # Inventario
        cur.execute("""
        CREATE TABLE IF NOT EXISTS inventory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT,
            quantity REAL DEFAULT 0,
            unit TEXT,
            location TEXT,
            date_added TEXT,
            expiry_date TEXT,
            low_stock_threshold REAL DEFAULT 0,
            avg_duration_days INTEGER,
            notes TEXT
        )
        """)
        # Compras
        cur.execute("""
        CREATE TABLE IF NOT EXISTS purchases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            store TEXT,
            total REAL,
            notes TEXT,
            created_at TEXT
        )
        """)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS purchase_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            purchase_id INTEGER NOT NULL,
            item_name TEXT NOT NULL,
            category TEXT,
            quantity REAL,
            unit TEXT,
            unit_price REAL,
            subtotal REAL,
            FOREIGN KEY(purchase_id) REFERENCES purchases(id) ON DELETE CASCADE
        )
        """)
        # Ajustes globales
        cur.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
        """)
        # Presupuestos por categoría (mejora)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS category_budgets (
            category TEXT PRIMARY KEY,
            monthly_budget REAL DEFAULT 0
        )
        """)
        # Valores por defecto
        cur.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", ("alert_days", "7"))
        cur.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", ("monthly_budget", "0"))
        con.commit()

def get_setting(key, default=None):
    with sqlite3.connect(DB_PATH) as con:
        cur = con.cursor()
        cur.execute("SELECT value FROM settings WHERE key=?", (key,))
        row = cur.fetchone()
        return row[0] if row else default

def set_setting(key, value):
    with sqlite3.connect(DB_PATH) as con:
        cur = con.cursor()
        cur.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )
        con.commit()

def set_category_budget(category, amount):
    with sqlite3.connect(DB_PATH) as con:
        cur = con.cursor()
        cur.execute(
            "INSERT INTO category_budgets(category, monthly_budget) VALUES(?,?) ON CONFLICT(category) DO UPDATE SET monthly_budget=excluded.monthly_budget",
            (category, float(amount or 0)),
        )
        con.commit()

def get_category_budgets():
    with sqlite3.connect(DB_PATH) as con:
        return pd.read_sql_query("SELECT * FROM category_budgets", con)

# ===================== QUERIES =====================
def df_inventory():
    with sqlite3.connect(DB_PATH) as con:
        df = pd.read_sql_query("SELECT * FROM inventory", con)
    if not df.empty:
        today = pd.to_datetime(dt.date.today())
        df["date_added"] = pd.to_datetime(df["date_added"], errors="coerce")
        df["expiry_date"] = pd.to_datetime(df["expiry_date"], errors="coerce")
        df["días_para_vencer"] = (df["expiry_date"] - today).dt.days
        df["fecha_agotamiento_est"] = pd.NaT
        mask = df["date_added"].notna() & df["avg_duration_days"].notna()
        df.loc[mask, "fecha_agotamiento_est"] = df.loc[mask, "date_added"] + pd.to_timedelta(df.loc[mask, "avg_duration_days"], unit="D")
        df["días_para_agotar"] = (df["fecha_agotamiento_est"] - today).dt.days
    return df

def inventory_distinct(field):
    with sqlite3.connect(DB_PATH) as con:
        cur = con.cursor()
        cur.execute(f"SELECT DISTINCT {field} FROM inventory WHERE {field} IS NOT NULL AND TRIM({field})<>''")
        vals = [r[0] for r in cur.fetchall()]
        # También desde items de compras
        if field == "category":
            cur.execute("SELECT DISTINCT category FROM purchase_items WHERE category IS NOT NULL AND TRIM(category)<>''")
            vals += [r[0] for r in cur.fetchall()]
        if field == "location":
            pass
    return sorted(list({v for v in vals if v is not None}))

def upsert_inventory(rec, rec_id=None):
    with sqlite3.connect(DB_PATH) as con:
        cur = con.cursor()
        if rec_id is None:
            cur.execute("""
                INSERT INTO inventory(name,category,quantity,unit,location,date_added,expiry_date,low_stock_threshold,avg_duration_days,notes)
                VALUES(?,?,?,?,?,?,?,?,?,?)
            """, rec)
            con.commit()
            return cur.lastrowid
        else:
            cur.execute("""
                UPDATE inventory SET
                    name=?, category=?, quantity=?, unit=?, location=?, date_added=?, expiry_date=?, low_stock_threshold=?, avg_duration_days=?, notes=?
                WHERE id=?
            """, rec + (rec_id,))
            con.commit()
            return rec_id

def delete_inventory(rec_id):
    with sqlite3.connect(DB_PATH) as con:
        cur = con.cursor()
        cur.execute("DELETE FROM inventory WHERE id=?", (rec_id,))
        con.commit()

def adjust_quantity(rec_id, delta):
    with sqlite3.connect(DB_PATH) as con:
        cur = con.cursor()
        cur.execute("UPDATE inventory SET quantity = COALESCE(quantity,0) + ? WHERE id=?", (delta, rec_id))
        con.commit()

def insert_purchase(date, store, items, notes, update_inventory=True):
    with sqlite3.connect(DB_PATH) as con:
        cur = con.cursor()
        total = sum((i.get("quantity") or 0) * (i.get("unit_price") or 0) for i in items)
        cur.execute("INSERT INTO purchases(date, store, total, notes, created_at) VALUES(?,?,?,?,?)",
                    (date, store, total, notes, dt.datetime.now().isoformat()))
        pid = cur.lastrowid
        for i in items:
            qty = i.get("quantity") or 0
            price = i.get("unit_price") or 0
            cur.execute("""
                INSERT INTO purchase_items(purchase_id,item_name,category,quantity,unit,unit_price,subtotal)
                VALUES(?,?,?,?,?,?,?)
            """, (pid, i.get("item_name"), i.get("category"), qty, i.get("unit"), price, qty*price))
            if update_inventory and i.get("item_name"):
                cur.execute("SELECT id FROM inventory WHERE name=? AND IFNULL(unit,'')=IFNULL(?, '')", (i.get("item_name"), i.get("unit")))
                row = cur.fetchone()
                if row:
                    cur.execute("UPDATE inventory SET quantity = COALESCE(quantity,0) + ? WHERE id=?", (qty, row[0]))
                else:
                    cur.execute("""
                        INSERT INTO inventory(name,category,quantity,unit,location,date_added,low_stock_threshold,notes)
                        VALUES(?,?,?,?,?,?,?,?)
                    """, (i.get("item_name"), i.get("category"), qty, i.get("unit"), "Despensa", dt.date.today().isoformat(), 0, "Añadido desde compra"))
        con.commit()
        return pid, total

def df_purchases():
    with sqlite3.connect(DB_PATH) as con:
        pur = pd.read_sql_query("SELECT * FROM purchases ORDER BY date DESC, id DESC", con)
        items = pd.read_sql_query("SELECT * FROM purchase_items", con)
    return pur, items

# ===================== UI =====================
st.set_page_config(page_title="Mi Hogar en Orden • Plus", page_icon="🧺", layout="wide")
init_db()

PAGES = ["📊 Dashboard", "📦 Inventario", "🧾 Compras", "🛒 Lista de compras", "📈 Reportes", "⚙️ Configuración", "⏫ Exportar / Importar"]
mod = st.sidebar.radio("Módulo", PAGES)

# ---------- DASHBOARD ----------
if mod == "📊 Dashboard":
    inv = df_inventory()
    pur, items = df_purchases()

    col1, col2, col3, col4 = st.columns(4)
    total_items = int(inv["quantity"].sum()) if not inv.empty else 0
    productos = inv["name"].nunique() if not inv.empty else 0
    cats = inv["category"].nunique() if not inv.empty else 0
    compras_mes = 0.0
    if not pur.empty:
        pur["date"] = pd.to_datetime(pur["date"], errors="coerce")
        pur["AñoMes"] = pur["date"].dt.to_period("M").astype(str)
        mes_actual = dt.date.today().strftime("%Y-%m")
        compras_mes = float(pur.loc[pur["AñoMes"]==mes_actual, "total"].sum())
    with col1: st.metric("Unidades en inventario", total_items)
    with col2: st.metric("Productos únicos", productos)
    with col3: st.metric("Categorías", cats)
    with col4: st.metric(f"Gasto del mes ({dt.date.today():%Y-%m})", f"${compras_mes:,.2f}")

    st.subheader("⚠️ Alertas")
    alert_days = int(get_setting("alert_days", 7) or 7)
    if inv.empty:
        st.info("No hay productos en inventario todavía.")
    else:
        low_stock = inv[(inv["quantity"] <= inv["low_stock_threshold"].fillna(-1))]
        expiring = inv[(inv["expiry_date"].notna()) & (inv["días_para_vencer"] <= alert_days)]
        runout = inv[(inv["fecha_agotamiento_est"].notna()) & (inv["días_para_agotar"] <= alert_days)]
        colA, colB, colC = st.columns(3)
        with colA:
            st.write("🔻 Bajo stock")
            st.dataframe(low_stock[["name","category","quantity","low_stock_threshold","unit"]] if not low_stock.empty else pd.DataFrame({"Mensaje":["Sin alertas"]}))
        with colB:
            st.write("⏳ Próximos a vencer")
            st.dataframe(expiring[["name","category","expiry_date","días_para_vencer"]] if not expiring.empty else pd.DataFrame({"Mensaje":["Sin alertas"]}))
        with colC:
            st.write("🗓️ Por agotarse (estimado)")
            st.dataframe(runout[["name","category","fecha_agotamiento_est","días_para_agotar"]] if not runout.empty else pd.DataFrame({"Mensaje":["Sin alertas"]}))

    st.divider()
    # Presupuesto por categoría vs gasto actual del mes
    st.subheader("💰 Presupuesto por categoría (mes actual)")
    pur, items = df_purchases()
    budgets = get_category_budgets()
    if not items.empty and not budgets.empty:
        items["subtotal"] = pd.to_numeric(items["subtotal"], errors="coerce").fillna(0.0)
        pur["date"] = pd.to_datetime(pur["date"], errors="coerce")
        items = items.merge(pur[["id","date"]], left_on="purchase_id", right_on="id", suffixes=("","_p"))
        items["Ym"] = items["date"].dt.to_period("M").astype(str)
        ym = dt.date.today().strftime("%Y-%m")
        gasto_cat = items[items["Ym"]==ym].groupby("category")["subtotal"].sum().reset_index(name="gasto")
        merged = budgets.merge(gasto_cat, on="category", how="left").fillna({"gasto":0.0})
        merged["desviación"] = merged["gasto"] - merged["monthly_budget"]
        st.dataframe(merged.rename(columns={"monthly_budget":"presupuesto"}))
    else:
        st.info("Configura presupuestos por categoría en ⚙️ Configuración y registra compras para ver este panel.")

# ---------- INVENTARIO ----------
elif mod == "📦 Inventario":
    inv = df_inventory()
    st.subheader("Agregar / Editar producto")
    # Combos dinámicos con opción "Otro..."
    cats = ["(otro...)"] + inventory_distinct("category")
    locs = ["(otro...)"] + inventory_distinct("location")

    with st.form("inv_form", clear_on_submit=True):
        name = st.text_input("Nombre *")
        sel_cat = st.selectbox("Categoría", cats, index=1 if len(cats)>1 else 0)
        category = st.text_input("Nueva categoría (si elegiste 'otro')") if sel_cat=="(otro...)" else sel_cat
        quantity = st.number_input("Cantidad", min_value=0.0, step=1.0, value=1.0)
        unit = st.text_input("Unidad (ej: u, kg, L, ml)", value="u")
        sel_loc = st.selectbox("Ubicación", locs, index=1 if len(locs)>1 else 0)
        location = st.text_input("Nueva ubicación (si elegiste 'otro')") if sel_loc=="(otro...)" else sel_loc
        date_added = st.date_input("Fecha de ingreso", value=dt.date.today())
        expiry_date = st.date_input("Fecha de vencimiento (opcional)", value=None, format="YYYY-MM-DD")
        low_stock_threshold = st.number_input("Umbral de bajo stock", min_value=0.0, step=1.0, value=0.0)
        avg_duration_days = st.number_input("Duración promedio (días) (opcional)", min_value=0, step=1, value=0)
        notes = st.text_area("Notas")
        submit = st.form_submit_button("Guardar")

    if submit:
        if not name:
            st.error("El nombre es obligatorio.")
        else:
            exp_str = expiry_date.isoformat() if isinstance(expiry_date, dt.date) else None
            rec = (name, category, quantity, unit, location, date_added.isoformat(), exp_str, low_stock_threshold, (avg_duration_days or None), notes)
            rid = upsert_inventory(rec, rec_id=None)
            st.success(f"Producto guardado (ID {rid}).")
            st.experimental_rerun()

    st.divider()
    st.subheader("Listado de inventario")
    if inv.empty:
        st.info("No hay productos en inventario.")
    else:
        # Filtros
        colf1, colf2, colf3 = st.columns(3)
        with colf1:
            fcat = st.multiselect("Filtrar por categoría", sorted([c for c in inv["category"].dropna().unique()]))
        with colf2:
            ftxt = st.text_input("Buscar por nombre/ubicación")
        with colf3:
            solo_alertas = st.checkbox("Solo alertas (bajo stock / vencer / agotar)", value=False)

        df = inv.copy()
        if fcat:
            df = df[df["category"].isin(fcat)]
        if ftxt:
            s = ftxt.lower()
            df = df[df["name"].str.lower().str.contains(s) | df["location"].str.lower().str.contains(s)]
        if solo_alertas:
            alert_days = int(get_setting("alert_days", 7) or 7)
            cond = (df["quantity"] <= df["low_stock_threshold"].fillna(-1)) | \
                   (df["expiry_date"].notna() & (df["días_para_vencer"] <= alert_days)) | \
                   (df["fecha_agotamiento_est"].notna() & (df["días_para_agotar"] <= alert_days))
            df = df[cond]

        st.dataframe(df[["id","name","category","quantity","unit","location","date_added","expiry_date","low_stock_threshold","avg_duration_days","días_para_vencer","fecha_agotamiento_est","días_para_agotar","notes"]])

        st.markdown("**Acciones rápidas**")
        colq1, colq2, colq3, colq4 = st.columns(4)
        with colq1:
            sel_id = st.number_input("ID producto", min_value=1, step=1, value=1)
        with colq2:
            delta = st.number_input("Ajuste de cantidad (+/-)", step=1.0, value=0.0)
        with colq3:
            if st.button("Aplicar ajuste"):
                try:
                    adjust_quantity(int(sel_id), float(delta))
                    st.success("Cantidad actualizada.")
                    st.experimental_rerun()
                except Exception as e:
                    st.error(str(e))
        with colq4:
            if st.button("Eliminar producto"):
                try:
                    delete_inventory(int(sel_id))
                    st.warning("Producto eliminado.")
                    st.experimental_rerun()
                except Exception as e:
                    st.error(str(e))

# ---------- LISTA DE COMPRAS ----------
elif mod == "🛒 Lista de compras":
    st.subheader("Generador de lista de compras")
    inv = df_inventory()
    if inv.empty:
        st.info("Agrega productos al inventario para generar lista.")
    else:
        alert_days = int(get_setting("alert_days", 7) or 7)
        cond = (inv["quantity"] <= inv["low_stock_threshold"].fillna(-1)) | \
               (inv["expiry_date"].notna() & (inv["días_para_vencer"] <= alert_days)) | \
               (inv["fecha_agotamiento_est"].notna() & (inv["días_para_agotar"] <= alert_days))
        lista = inv[cond].copy()
        if lista.empty:
            st.success("No hay productos urgentes. ¡Bien!")
        else:
            lista["sugerido_comprar"] = (lista["low_stock_threshold"].fillna(0) - lista["quantity"].fillna(0)).clip(lower=1)
            cols = ["name","category","unit","location","quantity","low_stock_threshold","sugerido_comprar","expiry_date","fecha_agotamiento_est","notes"]
            st.dataframe(lista[cols])

            # Exportar como CSV/Excel
            csv_data = lista[cols].to_csv(index=False).encode("utf-8")
            st.download_button("Descargar lista (CSV)", csv_data, "lista_compras.csv", "text/csv", use_container_width=True)

            # Excel con BytesIO
            xls_buf = BytesIO()
            with pd.ExcelWriter(xls_buf, engine="openpyxl") as writer:
                lista[cols].to_excel(writer, index=False, sheet_name="Lista compras")
            st.download_button("Descargar lista (Excel)", xls_buf.getvalue(), "lista_compras.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", use_container_width=True)

# ---------- COMPRAS ----------
elif mod == "🧾 Compras":
    st.subheader("Registrar compra")
    with st.form("purchase_form"):
        date = st.date_input("Fecha", value=dt.date.today())
        store = st.text_input("Tienda/Proveedor")
        update_inv = st.checkbox("Actualizar inventario automáticamente", value=True)
        notes = st.text_area("Notas")
        st.write("Items de la compra")
        items = st.data_editor(
            pd.DataFrame([{"item_name":"", "category":"Alimentos", "quantity":0.0, "unit":"u", "unit_price":0.0}]),
            num_rows="dynamic",
            column_config={
                "item_name":"Producto",
                "category": st.column_config.TextColumn("Categoría"),
                "quantity": st.column_config.NumberColumn("Cantidad", step=1.0),
                "unit": "Unidad",
                "unit_price": st.column_config.NumberColumn("Precio Unitario", step=0.01)
            }
        )
        ok = st.form_submit_button("Guardar compra")
    if ok:
        items_list = items.to_dict("records")
        pid, total = insert_purchase(date.isoformat(), store, items_list, notes, update_inventory=update_inv)
        st.success(f"Compra #{pid} guardada. Total: ${total:,.2f}")

    st.divider()
    st.subheader("Histórico de compras")
    pur, items = df_purchases()
    if pur.empty:
        st.info("Aún no hay compras registradas.")
    else:
        st.dataframe(pur)
        with st.expander("Ver items de compra"):
            st.dataframe(items)

# ---------- REPORTES ----------
elif mod == "📈 Reportes":
    st.subheader("Reportes y estadísticas")
    inv = df_inventory()
    pur, items = df_purchases()

    if not pur.empty:
        pur["date"] = pd.to_datetime(pur["date"], errors="coerce")
        pur["AñoMes"] = pur["date"].dt.to_period("M").astype(str)
        colr1, colr2 = st.columns(2)
        with colr1:
            st.write("Gasto mensual total")
            st.bar_chart(pur.groupby("AñoMes")["total"].sum())
        with colr2:
            st.write("Top tiendas por gasto")
            st.bar_chart(pur.groupby("store")["total"].sum().sort_values(ascending=False).head(10))

        if not items.empty:
            items["subtotal"] = pd.to_numeric(items["subtotal"], errors="coerce").fillna(0.0)
            colr3, colr4 = st.columns(2)
            with colr3:
                st.write("Top categorías compradas (subtotal)")
                st.bar_chart(items.groupby("category")["subtotal"].sum())
            with colr4:
                st.write("Top productos comprados (subtotal)")
                st.bar_chart(items.groupby("item_name")["subtotal"].sum().sort_values(ascending=False).head(10))

            st.divider()
            st.subheader("Evolución de precio por producto")
            prod_opciones = sorted([x for x in items["item_name"].dropna().unique()])
            if prod_opciones:
                elegido = st.selectbox("Producto", prod_opciones)
                tmp = items[items["item_name"]==elegido].copy()
                tmp = tmp.merge(pur[["id","date"]], left_on="purchase_id", right_on="id", suffixes=("","_p"))
                tmp["Ym"] = pd.to_datetime(tmp["date"]).dt.to_period("M").astype(str)
                serie = tmp.groupby("Ym")["unit_price"].mean()
                if not serie.empty:
                    st.line_chart(serie)
                else:
                    st.info("No hay suficientes datos de precio para graficar.")
    else:
        st.info("Registra compras para ver reportes.")

    st.divider()
    if not inv.empty:
        st.write("Distribución del inventario por categoría (unidades)")
        st.bar_chart(inv.groupby("category")["quantity"].sum())
    else:
        st.info("No hay datos de inventario aún.")

# ---------- CONFIG ----------
elif mod == "⚙️ Configuración":
    st.subheader("Parámetros de la app")
    alert_days = int(get_setting("alert_days", 7) or 7)
    monthly_budget = float(get_setting("monthly_budget", 0) or 0)

    with st.form("cfg"):
        a = st.number_input("Días de anticipación para alertas (vencimiento/agotamiento)", min_value=1, step=1, value=alert_days)
        b = st.number_input("Presupuesto mensual global ($)", min_value=0.0, step=10.0, value=monthly_budget)
        ok = st.form_submit_button("Guardar ajustes")
    if ok:
        set_setting("alert_days", int(a))
        set_setting("monthly_budget", float(b))
        st.success("Ajustes guardados.")

    st.divider()
    st.subheader("Presupuesto por categoría")
    budgets = get_category_budgets()
    st.dataframe(budgets if not budgets.empty else pd.DataFrame({"category":[],"monthly_budget":[]}))
    with st.form("bud_form", clear_on_submit=True):
        cat = st.text_input("Categoría")
        bud = st.number_input("Presupuesto mensual ($)", min_value=0.0, step=10.0)
        ok2 = st.form_submit_button("Agregar/Actualizar")
    if ok2:
        if cat.strip():
            set_category_budget(cat.strip(), bud)
            st.success("Presupuesto guardado.")
            st.experimental_rerun()
        else:
            st.error("La categoría no puede estar vacía.")

# ---------- EXPORT/IMPORT ----------
elif mod == "⏫ Exportar / Importar":
    st.subheader("Exportar CSV")
    inv = df_inventory()
    pur, items = df_purchases()
    colx1, colx2, colx3 = st.columns(3)
    with colx1:
        st.download_button("Descargar inventario.csv", inv.to_csv(index=False).encode("utf-8"), "inventario.csv", "text/csv", use_container_width=True)
    with colx2:
        st.download_button("Descargar compras.csv", pur.to_csv(index=False).encode("utf-8"), "compras.csv", "text/csv", use_container_width=True)
    with colx3:
        st.download_button("Descargar items_compra.csv", items.to_csv(index=False).encode("utf-8"), "items_compra.csv", "text/csv", use_container_width=True)

    st.divider()
    st.subheader("Exportar Excel (.xlsx) — multihoja")
    xls_buf = BytesIO()
    with pd.ExcelWriter(xls_buf, engine="openpyxl") as writer:
        inv.to_excel(writer, index=False, sheet_name="Inventario")
        pur.to_excel(writer, index=False, sheet_name="Compras")
        items.to_excel(writer, index=False, sheet_name="Items")
        get_category_budgets().to_excel(writer, index=False, sheet_name="PresupuestosCat")
    st.download_button("Descargar paquete.xlsx", xls_buf.getvalue(), "paquete_datos.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", use_container_width=True)

    st.divider()
    st.subheader("Importar inventario (CSV)")
    st.caption("Estructura: name,category,quantity,unit,location,date_added,expiry_date,low_stock_threshold,avg_duration_days,notes")
    up = st.file_uploader("Selecciona un CSV", type=["csv"])
    if up is not None:
        try:
            df = pd.read_csv(up)
            req_cols = {"name","category","quantity","unit","location","date_added","expiry_date","low_stock_threshold","avg_duration_days","notes"}
            if not req_cols.issubset(df.columns):
                st.error(f"Columnas requeridas faltantes: {req_cols - set(df.columns)}")
            else:
                n = 0
                for _,r in df.iterrows():
                    rec = (
                        r.get("name"), r.get("category"),
                        float(r.get("quantity") or 0), r.get("unit"),
                        r.get("location"), str(r.get("date_added") or ""),
                        str(r.get("expiry_date") or "" if pd.notna(r.get("expiry_date")) else None),
                        float(r.get("low_stock_threshold") or 0),
                        int(r.get("avg_duration_days") or 0), r.get("notes")
                    )
                    upsert_inventory(rec, rec_id=None)
                    n += 1
                st.success(f"Importados {n} registros.")
        except Exception as e:
            st.error(str(e))

st.caption("Mi Hogar en Orden — Plus v2")
