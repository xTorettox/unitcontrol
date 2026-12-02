import streamlit as st
import io
import os
from datetime import datetime, timedelta

from database.connection import get_db
from modules.pdf_generator import generate_sullair_pdf
from modules.checklist_view import render_pdf_download_block, sanitize_filename
from modules.email_notifier import send_inspection_email_detailed
from modules.time_utils import now_arg, format_date_dmy, format_time_arg


def render_history_view(user: dict):
    db = get_db()
    st.markdown("## 📚 Historial de Inspecciones")
    st.caption("Consulte, reimprima, reenvíe por correo y descargue los reportes mensuales oficiales.")

    is_admin_or_gestor = user.get("role") in ["admin", "gestor_cass", "responsable_flota"]

    today_now = now_arg()
    dynamic_months = [(today_now.replace(day=1) - timedelta(days=30*i)).strftime("%Y-%m") for i in range(6)]
    c_h1, c_h2 = st.columns([1, 2])
    with c_h1:
        mes_filtro = st.selectbox(
            "Filtrar por Mes",
            options=["Todos"] + dynamic_months,
            key="hist_mes"
        )
    with c_h2:
        search = st.text_input("Buscar por Patente, Interno o Inspector", key="hist_search")

    filter_user_id = None if is_admin_or_gestor else user["id"]
    filter_mes = None if mes_filtro == "Todos" else mes_filtro

    inspections = db.get_inspections(user_id=filter_user_id, mes_periodo=filter_mes, search=search if search else None)

    if not inspections:
        st.info("No se registraron inspecciones que coincidan con los criterios de búsqueda.")
        return

    st.markdown(f"**Total de reportes encontrados:** {len(inspections)}")

    reports_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "reports")
    os.makedirs(reports_dir, exist_ok=True)

    # Pre-cargar destinatarios configurados para el botón "Enviar reporte"
    all_users_cache = db.get_all_users()
    cass_emails = [u["email"] for u in all_users_cache if u.get("role") == "gestor_cass" and u.get("email")]
    extra_emails = db.get_extra_recipients()

    for ins in inspections:
        items = db.get_inspection_items(ins["id"])
        photos = db.get_inspection_photos(ins["id"])
        nc_count = ins.get("nc_count", 0)
        km_val = int(ins.get("km") or 0)

        fecha_dmy = format_date_dmy(ins.get("fecha"))
        hora_arg = format_time_arg(ins.get("created_at"))
        fecha_con_hora = f"{fecha_dmy} · {hora_arg} hs (Arg.)" if hora_arg else fecha_dmy

        with st.container():
            st.markdown(
                f"""
                <div class="mobile-card">
                    <div class="mobile-card-header">
                        <span>🗓️ {fecha_con_hora} — {ins['interno']} ({ins['patente']})</span>
                        <span class="status-badge {'badge-nc' if nc_count > 0 else 'badge-c'}">
                            {f'{nc_count} No Conformidades' if nc_count > 0 else 'Aprobado sin fallas'}
                        </span>
                    </div>
                    <div style="font-size: 0.95rem; line-height: 1.5;">
                        <strong>Vehículo:</strong> {ins['marca']} {ins['modelo']} | <strong>Km:</strong> {km_val:,} km<br/>
                        <strong>Inspector:</strong> {ins['user_name']} | <strong>Período:</strong> {ins['mes_periodo']}<br/>
                        <strong>Firma CASS / Sitio:</strong> {'✅ Firmado (' + ins['responsable_sitio_nombre'] + ')' if ins.get('responsable_sitio_nombre') else '⏳ Pendiente de firma'}
                    </div>
                </div>
                """,
                unsafe_allow_html=True
            )

            # Generar PDF para descarga y envío por correo
            pdf_buf = io.BytesIO()
            logo_p = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "logo_sullair.png")
            pdf_payload = dict(ins)
            pdf_payload["fecha"] = fecha_dmy

            generate_sullair_pdf(pdf_payload, items, pdf_buf, logo_p)
            pdf_data = pdf_buf.getvalue()

            clean_pat = sanitize_filename(ins['patente']).replace(".pdf", "")
            clean_date = str(ins['fecha']).replace('-', '').replace('/', '')
            pdf_filename = f"FSSA106_{clean_pat}_{clean_date}_{ins['id'][:8]}.pdf"
            pdf_file_path = os.path.join(reports_dir, pdf_filename)
            try:
                if not os.path.exists(pdf_file_path):
                    with open(pdf_file_path, "wb") as f_out:
                        f_out.write(pdf_data)
            except Exception:
                pass

            c_act1, c_act2 = st.columns([1, 1])
            with c_act1:
                if nc_count > 0:
                    st.markdown("**Detalle de fallas registradas:**")
                    for it in items:
                        if it["status"] == "NC":
                            st.markdown(f"- 🔴 **{it['item_name']}**: {it.get('observation') or 'Sin observación'}")

                if photos:
                    st.markdown(f"**Fotos adjuntas ({len(photos)}):**")
                    cols = st.columns(min(len(photos), 3))
                    for i, p in enumerate(photos):
                        with cols[i % 3]:
                            cap_txt = p.get("caption") or p.get("item_name") or p.get("file_name") or ""
                            st.image(f"data:image/jpeg;base64,{p['image_base64']}", caption=cap_txt, use_container_width=True)

            with c_act2:
                render_pdf_download_block(
                    pdf_bytes=pdf_data,
                    filename=pdf_filename,
                    saved_path=pdf_file_path,
                    key_prefix=f"hist_{ins['id'][:8]}",
                    show_preview=True
                )

                # Botón "Enviar reporte" por correo (ruteado por Sucursal + copia global + inspector)
                email_status_key = f"hist_email_res_{ins['id'][:8]}"
                if st.button("📧 Enviar reporte por correo", key=f"btn_send_hist_{ins['id'][:8]}", use_container_width=True):
                    insp_u = next((u for u in all_users_cache if u.get("id") == ins.get("user_id")), None)
                    branch_target = (
                        db.get_vehicle_branch(ins.get("vehicle_id"))
                        or (db.get_user_branch(insp_u) if insp_u else "")
                        or db.get_user_branch(user)
                        or ""
                    )
                    recips = db.resolve_recipients_for_branch(
                        sucursal=branch_target,
                        inspector_email=(insp_u.get("email") if insp_u else "") or (user.get("email") or ""),
                    )
                    if user.get("email") and user["email"].strip().lower() not in recips:
                        recips.append(user["email"].strip().lower())

                    email_payload = dict(ins)
                    email_payload["fecha"] = fecha_dmy
                    email_payload["nc_items"] = [it for it in items if it.get("status") == "NC"]

                    with st.spinner("Enviando reporte por correo..."):
                        ok_mail, detail_mail = send_inspection_email_detailed(
                            email_payload, pdf_data, pdf_filename, recips
                        )
                    st.session_state[email_status_key] = (ok_mail, detail_mail)

                if email_status_key in st.session_state:
                    ok_m, det_m = st.session_state[email_status_key]
                    if ok_m:
                        st.success(f"✅ Correo enviado: {det_m}")
                    else:
                        st.error(f"❌ No se pudo enviar el correo: {det_m}")

            st.markdown("---")
