import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from datetime import datetime, date, timedelta
import io
import os

from database.connection import get_db
from modules.pdf_generator import generate_sullair_pdf
from modules.checklist_view import render_pdf_download_block, sanitize_filename, create_digital_signature_stamp
from modules.time_utils import now_arg, format_date_dmy, format_datetime_arg, format_time_arg


def build_excel_export_bytes(inspections: list, quick_reports: list, vehicles: list) -> bytes:
    """Genera un archivo Excel (.xlsx) estructurado con múltiples pestañas para análisis y auditoría."""
    try:
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            # Pestaña 1: Reportes Rápidos y Desvíos
            if quick_reports:
                qr_rows = []
                for qr in quick_reports:
                    qr_rows.append({
                        "ID": qr.get("id"),
                        "Fecha": format_date_dmy(qr.get("fecha")),
                        "Fecha y Hora": format_datetime_arg(qr.get("fecha_hora") or qr.get("created_at") or qr.get("fecha")),
                        "Interno": qr.get("interno"),
                        "Patente": qr.get("patente"),
                        "Marca": qr.get("marca"),
                        "Modelo": qr.get("modelo"),
                        "Km": qr.get("km"),
                        "Tipo": str(qr.get("tipo", "")).upper(),
                        "Categoría": qr.get("categoria"),
                        "Descripción del Desvío": qr.get("descripcion"),
                        "Inspector / Reportante": qr.get("user_name"),
                        "Estado": str(qr.get("status", "pendiente")).upper(),
                        "Notas de Resolución": qr.get("resolucion_notas", ""),
                        "Fecha Resolución": qr.get("resolucion_fecha", ""),
                        "Resuelto Por": qr.get("resolucion_user", "")
                    })
                df_qr = pd.DataFrame(qr_rows)
            else:
                df_qr = pd.DataFrame(columns=["ID", "Fecha", "Interno", "Patente", "Marca", "Km", "Tipo", "Categoría", "Descripción", "Inspector", "Estado"])
            df_qr.to_excel(writer, sheet_name="Desvíos y Reportes Rápidos", index=False)

            # Pestaña 2: Inspecciones FSSA 106
            if inspections:
                insp_rows = []
                for ins in inspections:
                    insp_rows.append({
                        "ID": ins.get("id"),
                        "Fecha": format_date_dmy(ins.get("fecha")),
                        "Período": ins.get("mes_periodo"),
                        "Interno": ins.get("interno"),
                        "Patente": ins.get("patente"),
                        "Marca": ins.get("marca"),
                        "Modelo": ins.get("modelo"),
                        "Km": ins.get("km"),
                        "Inspector": ins.get("user_name"),
                        "Estado": ins.get("status"),
                        "No Conformidades (NC)": ins.get("nc_count", 0),
                        "VTV Vence": ins.get("vtv_vencimiento"),
                        "Seguro Vence": ins.get("seguro_vencimiento"),
                        "Observaciones": ins.get("observaciones", ""),
                        "Firmado Responsable": ins.get("responsable_sitio_nombre", "")
                    })
                df_insp = pd.DataFrame(insp_rows)
            else:
                df_insp = pd.DataFrame(columns=["ID", "Fecha", "Período", "Interno", "Patente", "Marca", "Km", "Inspector", "Estado", "NC"])
            df_insp.to_excel(writer, sheet_name="Inspecciones FSSA 106", index=False)

            # Pestaña 3: Flota de Vehículos
            if vehicles:
                veh_rows = []
                for v in vehicles:
                    veh_rows.append({
                        "Interno": v.get("interno"),
                        "Patente": v.get("patente"),
                        "Marca": v.get("marca"),
                        "Modelo": v.get("modelo"),
                        "Km Registrado": v.get("km_actual", 0),
                        "Vto VTV": v.get("vtv_vencimiento"),
                        "Vto Seguro": v.get("seguro_vencimiento"),
                        "Póliza Seguro": v.get("seguro_poliza", ""),
                        "Tarjeta Verde": "SÍ" if v.get("tarjeta_verde") else "NO",
                        "Manual": "SÍ" if v.get("manual") else "NO"
                    })
                df_veh = pd.DataFrame(veh_rows)
            else:
                df_veh = pd.DataFrame(columns=["Interno", "Patente", "Marca", "Modelo", "Km", "VTV", "Seguro"])
            df_veh.to_excel(writer, sheet_name="Flota de Vehículos", index=False)

        return output.getvalue()
    except Exception as e:
        # Fallback a CSV si openpyxl no está disponible
        print(f"Excel export fallback: {e}")
        df_fb = pd.DataFrame(inspections or [{"info": "Sin inspecciones"}])
        return df_fb.to_csv(index=False).encode('utf-8')


def render_dashboard_view(user: dict):
    db = get_db()
    st.markdown("## 📊 Panel de Control y Auditoría CASS")
    st.caption("Monitoreo integral de flota, control de vencimientos, inspecciones mensuales y gestión de desvíos.")

    # 1. Filtros superiores y Exportación
    col_f1, col_f2, col_f3 = st.columns([1.2, 1.8, 1.2])
    with col_f1:
        mes_filtro = st.selectbox(
            "📅 Período Mensual",
            options=[
                "Todos los períodos",
                datetime.now().strftime("%Y-%m"),
                (datetime.now().replace(day=1) - timedelta(days=1)).strftime("%Y-%m"),
                (datetime.now().replace(day=1) - timedelta(days=32)).strftime("%Y-%m"),
            ],
            index=0
        )
    with col_f2:
        search_query = st.text_input("🔍 Buscar por Patente, N° Interno o Inspector", placeholder="Ej: AE 452 CD, INT-104, Martín...")
    
    filter_period = None if mes_filtro == "Todos los períodos" else mes_filtro
    inspections = db.get_inspections(mes_periodo=filter_period, search=search_query if search_query else None)
    quick_reports = db.get_quick_reports(search=search_query if search_query else None)
    all_vehicles = db.get_vehicles()

    with col_f3:
        st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
        # Generar archivo Excel descargable
        excel_bytes = build_excel_export_bytes(inspections, quick_reports, all_vehicles)
        st.download_button(
            label="📥 Exportar Todo a Excel (.xlsx)",
            data=excel_bytes,
            file_name=f"Reporte_Flota_Sullair_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
            help="Descarga un libro de Excel con las hojas de Desvíos, Inspecciones y Flota completa."
        )

    # Tabs principales del Dashboard
    tab_fssa, tab_desvios = st.tabs([
        "📋 Inspecciones Mensuales (FSSA 106)",
        f"⚡ Desvíos y Reportes Rápidos ({len(quick_reports)})"
    ])

    # =========================================================================
    # TAB 1: INSPECCIONES MENSUALES FSSA 106
    # =========================================================================
    with tab_fssa:
        # Calcular vehículos pendientes de inspección en el mes
        inspected_vehicle_ids = set()
        inspected_patentes = set()
        for ins in inspections:
            if ins.get("vehicle_id"):
                inspected_vehicle_ids.add(ins["vehicle_id"])
            if ins.get("patente"):
                inspected_patentes.add(ins["patente"].upper().strip())

        pending_vehicles = [
            v for v in all_vehicles 
            if v["id"] not in inspected_vehicle_ids and v["patente"].upper().strip() not in inspected_patentes
        ]

        # Alertas de vencimiento
        today = date.today()
        alerts_vtv = []
        alerts_seguro = []

        def _parse_date(d_val):
            if not d_val:
                return None
            d_str = str(d_val).strip()
            for fmt in ["%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y"]:
                try:
                    return datetime.strptime(d_str, fmt).date()
                except Exception:
                    pass
            return None

        for v in all_vehicles:
            v_date = _parse_date(v.get("vtv_vencimiento"))
            if v_date:
                days_left = (v_date - today).days
                if days_left <= 30:
                    alerts_vtv.append({
                        "interno": v["interno"],
                        "patente": v["patente"],
                        "vencimiento": v_date.strftime("%d/%m/%Y"),
                        "dias_restantes": days_left,
                        "tipo": "VTV / RTO"
                    })

            s_date = _parse_date(v.get("seguro_vencimiento"))
            if s_date:
                days_left = (s_date - today).days
                if days_left <= 30:
                    alerts_seguro.append({
                        "interno": v["interno"],
                        "patente": v["patente"],
                        "vencimiento": s_date.strftime("%d/%m/%Y"),
                        "dias_restantes": days_left,
                        "poliza": v.get("seguro_poliza", "S/D"),
                        "tipo": "Seguro Vehicular"
                    })

        if alerts_vtv or alerts_seguro:
            with st.expander(f"⚠️ Alertas de Vencimiento de Documentación ({len(alerts_vtv) + len(alerts_seguro)})", expanded=True):
                for a in alerts_vtv:
                    if a["dias_restantes"] < 0:
                        st.error(f"🚨 **VTV VENCIDA**: Unidad **{a['interno']}** ({a['patente']}) venció el {a['vencimiento']} (hace {abs(a['dias_restantes'])} días).")
                    else:
                        st.warning(f"⏳ **VTV por Vencer**: Unidad **{a['interno']}** ({a['patente']}) vence el {a['vencimiento']} ({a['dias_restantes']} días restantes).")

                for a in alerts_seguro:
                    if a["dias_restantes"] < 0:
                        st.error(f"🚨 **SEGURO VENCIDO**: Unidad **{a['interno']}** ({a['patente']}) venció el {a['vencimiento']} - {a.get('poliza')}.")
                    else:
                        st.warning(f"⏳ **Seguro por Vencer**: Unidad **{a['interno']}** ({a['patente']}) vence el {a['vencimiento']} ({a['dias_restantes']} días restantes).")

        # KPIs
        st.markdown("---")
        kpi1, kpi2, kpi3, kpi4 = st.columns(4)
        total_inspections = len(inspections)
        total_nc = sum(ins.get("nc_count", 0) for ins in inspections)
        pct_compliance = 0
        if len(all_vehicles) > 0:
            pct_compliance = int((len(all_vehicles) - len(pending_vehicles)) / len(all_vehicles) * 100)

        with kpi1:
            st.markdown(f"""<div class="kpi-container"><div class="kpi-val" style="color: #00853E;">{total_inspections}</div><div class="kpi-label">Reportes Cargados</div></div>""", unsafe_allow_html=True)
        with kpi2:
            st.markdown(f"""<div class="kpi-container"><div class="kpi-val" style="color: {'#D93025' if len(pending_vehicles) > 0 else '#00853E'};">{len(pending_vehicles)}</div><div class="kpi-label">Pendientes del Mes</div></div>""", unsafe_allow_html=True)
        with kpi3:
            st.markdown(f"""<div class="kpi-container"><div class="kpi-val" style="color: {'#D93025' if total_nc > 0 else '#00853E'};">{total_nc}</div><div class="kpi-label">Fallas / NC Detectadas</div></div>""", unsafe_allow_html=True)
        with kpi4:
            st.markdown(f"""<div class="kpi-container"><div class="kpi-val" style="color: #1A73E8;">{pct_compliance}%</div><div class="kpi-label">Cobertura de Flota</div></div>""", unsafe_allow_html=True)

        st.markdown("---")

        # Gráficos FSSA 106
        c_g1, c_g2 = st.columns([3, 2])
        with c_g1:
            st.markdown("#### 📉 Ranking de Fallas más Frecuentes (No Conformidades)")
            nc_items_list = []
            for ins in inspections:
                items = db.get_inspection_items(ins["id"])
                for it in items:
                    if it.get("status") == "NC":
                        nc_items_list.append({
                            "item_name": it["item_name"],
                            "section": it["section"],
                            "patente": ins["patente"]
                        })

            if nc_items_list:
                df_nc = pd.DataFrame(nc_items_list)
                top_nc = df_nc["item_name"].value_counts().reset_index()
                top_nc.columns = ["Ítem con Falla", "Cantidad"]

                fig = px.bar(
                    top_nc.head(8),
                    x="Cantidad",
                    y="Ítem con Falla",
                    orientation="h",
                    color="Cantidad",
                    color_continuous_scale=["#F9AB00", "#D93025"],
                    text="Cantidad"
                )
                fig.update_layout(
                    margin=dict(l=10, r=10, t=10, b=10),
                    height=260,
                    yaxis=dict(autorange="reversed"),
                    showlegend=False
                )
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("✨ No se registraron no conformidades (NC) en los reportes seleccionados.")

        with c_g2:
            st.markdown("#### ⏳ Estado de Cumplimiento Mensual")
            labels = ["Inspeccionados", "Pendientes"]
            values = [len(all_vehicles) - len(pending_vehicles), len(pending_vehicles)]
            fig_donut = go.Figure(data=[go.Pie(
                labels=labels,
                values=values,
                hole=.6,
                marker_colors=["#00853E", "#E2E8F0"]
            )])
            fig_donut.update_layout(
                margin=dict(l=10, r=10, t=10, b=10),
                height=260,
                showlegend=True,
                legend=dict(orientation="h", yanchor="bottom", y=-0.2, xanchor="center", x=0.5)
            )
            st.plotly_chart(fig_donut, use_container_width=True)

        if pending_vehicles and filter_period:
            with st.expander(f"⚠️ Unidades Pendientes de Inspección en el período {filter_period} ({len(pending_vehicles)})"):
                df_pending = pd.DataFrame(pending_vehicles)[["interno", "patente", "marca", "modelo", "km_actual"]]
                df_pending.columns = ["Interno", "Patente", "Marca", "Modelo", "Km Registrado"]
                st.dataframe(df_pending, use_container_width=True, hide_index=True)

        # Bandeja de Reportes FSSA 106
        st.markdown("---")
        st.markdown("### 📑 Reportes FSSA 106 Registrados")

        if not inspections:
            st.info("No se encontraron inspecciones mensuales registradas para los filtros aplicados.")
        else:
            for ins in inspections:
                items = db.get_inspection_items(ins["id"])
                photos = db.get_inspection_photos(ins["id"])
                nc_count = ins.get("nc_count", 0)

                fecha_dmy_dash = format_date_dmy(ins.get("fecha"))
                hora_arg_dash = format_time_arg(ins.get("created_at"))
                fecha_dash_lbl = f"{fecha_dmy_dash} · {hora_arg_dash} hs (Arg.)" if hora_arg_dash else fecha_dmy_dash
                st.markdown(
                    f"""
                    <div class="mobile-card">
                        <div class="mobile-card-header">
                            <span>🚗 {ins['interno']} - {ins['patente']} ({ins['marca']} {ins['modelo']})</span>
                            <span class="status-badge {'badge-nc' if nc_count > 0 else 'badge-c'}">
                                {f'{nc_count} NC' if nc_count > 0 else 'CUMPLE'}
                            </span>
                        </div>
                        <div>
                            <strong>Fecha:</strong> {fecha_dash_lbl} | <strong>Inspector:</strong> {ins['user_name']} | <strong>Km:</strong> {int(ins.get('km') or 0):,} km<br/>
                            <strong>Estado de firma CASS:</strong> {'✅ Firmado por ' + ins['responsable_sitio_nombre'] if ins.get('responsable_sitio_nombre') else '⏳ Pendiente de firma'}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True
                )

                with st.expander(f"🔍 Ver detalles de inspección {ins['interno']} ({fecha_dmy_dash})"):
                    c_det1, c_det2 = st.columns([2, 1])
                    with c_det1:
                        st.markdown(f"**Observaciones:** {ins.get('observaciones') or 'Sin observaciones registradas.'}")
                        if nc_count > 0:
                            st.markdown("**No Conformidades detectadas:**")
                            for it in items:
                                if it["status"] == "NC":
                                    st.markdown(f"- 🔴 **{it['item_name']}**: {it.get('observation') or 'Sin detalle adicional'}")

                        if photos:
                            st.markdown(f"**📸 Fotos de Evidencia ({len(photos)}):**")
                            cols_ph = st.columns(min(len(photos), 3))
                            for idx, p in enumerate(photos):
                                with cols_ph[idx % 3]:
                                    st.image(
                                        f"data:image/jpeg;base64,{p['image_base64']}",
                                        caption=f"{p['item_name']} - {p.get('caption', '')}",
                                        use_container_width=True
                                    )

                    with c_det2:
                        pdf_buffer = io.BytesIO()
                        logo_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "logo_sullair.png")
                        pdf_payload = dict(ins)
                        try:
                            if "-" in str(ins["fecha"]):
                                dt_obj = datetime.strptime(ins["fecha"], "%Y-%m-%d")
                                pdf_payload["fecha"] = dt_obj.strftime("%d/%m/%Y")
                        except Exception:
                            pass
                        generate_sullair_pdf(pdf_payload, items, pdf_buffer, logo_path)
                        pdf_bytes = pdf_buffer.getvalue()

                        clean_pat = sanitize_filename(ins['patente']).replace(".pdf", "")
                        clean_date = str(ins['fecha']).replace('-', '').replace('/', '')
                        reports_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "reports")
                        os.makedirs(reports_dir, exist_ok=True)
                        pdf_filename = f"FSSA106_{clean_pat}_{clean_date}_{ins['id'][:8]}.pdf"
                        pdf_file_path = os.path.join(reports_dir, pdf_filename)
                        try:
                            if not os.path.exists(pdf_file_path):
                                with open(pdf_file_path, "wb") as f_out:
                                    f_out.write(pdf_bytes)
                        except Exception:
                            pass

                        render_pdf_download_block(
                            pdf_bytes=pdf_bytes,
                            filename=pdf_filename,
                            saved_path=pdf_file_path,
                            key_prefix=f"dash_{ins['id'][:8]}",
                            show_preview=True
                        )

                        if not ins.get("responsable_sitio_nombre"):
                            st.markdown("<div style='margin-top: 10px;'></div>", unsafe_allow_html=True)
                            if st.button("✍️ Firmar como Responsable CASS / Sitio", key=f"btn_sign_{ins['id']}", use_container_width=True):
                                sig_to_use = user.get("signature_png") or create_digital_signature_stamp(user["name"], datetime.now().strftime("%d/%m/%Y %H:%M"))
                                db.sign_as_responsible(ins["id"], user["name"], sig_to_use)
                                st.success("¡Reporte firmado y aprobado con éxito!")
                                st.rerun()

    # =========================================================================
    # TAB 2: DESVÍOS Y REPORTES RÁPIDOS
    # =========================================================================
    with tab_desvios:
        st.markdown("### ⚡ Desvíos y Novedades de Flota")
        st.caption("Seguimiento de problemas preventivos y correctivos reportados por los inspectores.")

        # KPIs de Reportes Rápidos
        total_qr = len(quick_reports)
        prev_count = sum(1 for q in quick_reports if q.get("tipo") == "preventivo")
        corr_count = sum(1 for q in quick_reports if q.get("tipo") == "correctivo")
        pend_count = sum(1 for q in quick_reports if q.get("status") == "pendiente")
        resueltos_count = sum(1 for q in quick_reports if q.get("status") == "resuelto")

        c_qk1, c_qk2, c_qk3, c_qk4 = st.columns(4)
        with c_qk1:
            st.markdown(f"""<div class="kpi-container"><div class="kpi-val" style="color: #00853E;">{total_qr}</div><div class="kpi-label">Desvíos Totales</div></div>""", unsafe_allow_html=True)
        with c_qk2:
            st.markdown(f"""<div class="kpi-container"><div class="kpi-val" style="color: #DC2626;">{corr_count}</div><div class="kpi-label">Correctivos (Fallas)</div></div>""", unsafe_allow_html=True)
        with c_qk3:
            st.markdown(f"""<div class="kpi-container"><div class="kpi-val" style="color: #0284C7;">{prev_count}</div><div class="kpi-label">Preventivos (Mantenim.)</div></div>""", unsafe_allow_html=True)
        with c_qk4:
            st.markdown(f"""<div class="kpi-container"><div class="kpi-val" style="color: {'#D97706' if pend_count > 0 else '#00853E'};">{pend_count}</div><div class="kpi-label">Pendientes de Resolución</div></div>""", unsafe_allow_html=True)

        st.markdown("---")

        # Gráficos Analíticos de Desvíos
        c_qrg1, c_qrg2 = st.columns([1, 1])

        with c_qrg1:
            st.markdown("#### 📊 Distribución: Preventivo vs Correctivo")
            if quick_reports:
                fig_tipo = px.pie(
                    names=["🔴 Correctivo", "🟢 Preventivo"],
                    values=[corr_count, prev_count],
                    hole=0.55,
                    color=["🔴 Correctivo", "🟢 Preventivo"],
                    color_discrete_map={"🔴 Correctivo": "#DC2626", "🟢 Preventivo": "#00853E"}
                )
                fig_tipo.update_layout(
                    margin=dict(l=10, r=10, t=10, b=10),
                    height=250,
                    showlegend=True,
                    legend=dict(orientation="h", yanchor="bottom", y=-0.2, xanchor="center", x=0.5)
                )
                st.plotly_chart(fig_tipo, use_container_width=True)
            else:
                st.info("No hay desvíos registrados para graficar.")

        with c_qrg2:
            st.markdown("#### 🚗 Ranking de Unidades con Desvíos")
            if quick_reports:
                df_qr_temp = pd.DataFrame(quick_reports)
                df_qr_temp["unidad_label"] = df_qr_temp["interno"] + " (" + df_qr_temp["patente"] + ")"
                top_veh = df_qr_temp["unidad_label"].value_counts().reset_index()
                top_veh.columns = ["Unidad", "Cantidad de Desvíos"]

                fig_veh = px.bar(
                    top_veh.head(6),
                    x="Cantidad de Desvíos",
                    y="Unidad",
                    orientation="h",
                    color="Cantidad de Desvíos",
                    color_continuous_scale=["#38BDF8", "#0284C7"],
                    text="Cantidad de Desvíos"
                )
                fig_veh.update_layout(
                    margin=dict(l=10, r=10, t=10, b=10),
                    height=250,
                    yaxis=dict(autorange="reversed"),
                    showlegend=False
                )
                st.plotly_chart(fig_veh, use_container_width=True)
            else:
                st.info("No hay datos de unidades reportadas.")

        st.markdown("---")
        st.markdown("### 📋 Listado de Desvíos y Gestión de Casos")

        if not quick_reports:
            st.info("No hay desvíos o reportes rápidos registrados actualmente.")
        else:
            for qr in quick_reports:
                tipo_str = qr.get("tipo", "correctivo").upper()
                badge_bg = "#FEE2E2" if "CORRECTIVO" in tipo_str else "#E0F2FE"
                badge_color = "#DC2626" if "CORRECTIVO" in tipo_str else "#0284C7"
                status_curr = qr.get("status", "pendiente")

                st.markdown(
                    f"""
                    <div style="background-color: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 8px; padding: 14px 18px; margin-bottom: 12px; box-shadow: 0 1px 3px rgba(0,0,0,0.06);">
                        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; margin-bottom: 8px;">
                            <span style="font-size: 1.05rem; font-weight: 700; color: #1E293B;">
                                🚗 {qr['interno']} - {qr['patente']} ({qr['marca']} {qr.get('modelo', '')}) | <strong>{qr.get('categoria', 'General')}</strong>
                            </span>
                            <div style="display: flex; gap: 8px;">
                                <span style="background-color: {badge_bg}; color: {badge_color}; padding: 3px 10px; border-radius: 12px; font-weight: 700; font-size: 0.8rem;">
                                    {tipo_str}
                                </span>
                                <span style="background-color: {'#FEF3C7' if status_curr == 'pendiente' else ('#E0E7FF' if status_curr == 'en_tratamiento' else '#DCFCE7')}; color: {'#92400E' if status_curr == 'pendiente' else ('#3730A3' if status_curr == 'en_tratamiento' else '#166534')}; padding: 3px 10px; border-radius: 12px; font-weight: 700; font-size: 0.8rem;">
                                    {status_curr.replace('_', ' ').upper()}
                                </span>
                            </div>
                        </div>
                        <div style="font-size: 0.9rem; color: #475569; line-height: 1.5;">
                            <strong>Reportó:</strong> {qr['user_name']} | <strong>Fecha:</strong> {format_datetime_arg(qr.get('fecha_hora') or qr.get('created_at') or qr.get('fecha'))} hs (Arg.) | <strong>Km:</strong> {int(qr.get('km', 0)):,} km<br/>
                            <div style="margin-top: 6px; background-color: #F8FAFC; padding: 8px 12px; border-radius: 6px; border-left: 3px solid {badge_color};">
                                <strong>Descripción:</strong> {qr.get('descripcion')}
                            </div>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True
                )

                with st.expander(f"🔍 Gestionar desvío #{qr['id'][:8]} - {qr['interno']} ({qr.get('categoria')})"):
                    col_qrd1, col_qrd2 = st.columns([1.5, 1])

                    with col_qrd1:
                        photos = qr.get("fotos", [])
                        if photos:
                            st.markdown(f"**📸 Evidencias ({len(photos)}):**")
                            cols_ph = st.columns(min(len(photos), 3))
                            for idx, p in enumerate(photos):
                                with cols_ph[idx % 3]:
                                    st.image(
                                        f"data:image/jpeg;base64,{p['image_base64']}",
                                        caption=p.get("caption", "Evidencia"),
                                        use_container_width=True
                                    )
                        else:
                            st.caption("No se adjuntaron fotos en este reporte.")

                        if qr.get("resolucion_notas"):
                            st.success(f"**Resolución previa:** {qr.get('resolucion_notas')} (por {qr.get('resolucion_user')} el {qr.get('resolucion_fecha')})")

                    with col_qrd2:
                        st.markdown("#### ⚙️ Actualizar Estado del Desvío")
                        status_options = ["pendiente", "en_tratamiento", "resuelto"]
                        status_labels = {"pendiente": "🟡 Pendiente", "en_tratamiento": "🔵 En Tratamiento / Taller", "resuelto": "🟢 Resuelto / Cerrado"}
                        
                        curr_s_idx = status_options.index(status_curr) if status_curr in status_options else 0
                        new_status = st.selectbox(
                            "Nuevo Estado",
                            options=status_options,
                            index=curr_s_idx,
                            format_func=lambda x: status_labels.get(x, x),
                            key=f"status_sel_{qr['id']}"
                        )
                        res_notes = st.text_input("Notas de resolución / trabajo realizado", value=qr.get("resolucion_notas", ""), key=f"res_notes_{qr['id']}")

                        if st.button("💾 Guardar Estado", key=f"btn_save_status_{qr['id']}", type="primary", use_container_width=True):
                            db.update_quick_report_status(qr["id"], new_status, res_notes.strip(), user.get("name", "CASS"))
                            st.success(f"¡Estado del desvío actualizado a '{status_labels.get(new_status)}'!")
                            st.rerun()
