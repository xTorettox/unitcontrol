import streamlit as st
import base64
import io
import os
from datetime import datetime, date
from PIL import Image

from database.connection import get_db
from modules.validators import normalize_patente, validate_patente_detailed
from modules.checklist_view import stamp_photo, create_digital_signature_stamp
from modules.email_notifier import send_quick_report_email, send_quick_report_email_detailed
from modules.time_utils import now_arg
from sullapps_ui import sullapps_spinner


def render_quick_report_view(user: dict):
    db = get_db()
    st.markdown("## ⚡ Reporte Rápido de Desvíos y Novedades")
    st.caption("Carga ágil de incidencias, anomalías mecánicas, roturas o necesidades de mantenimiento preventivo y correctivo.")

    # PANTALLA DE CONFIRMACIÓN DE ENVÍO
    if st.session_state.get("last_quick_report"):
        sub = st.session_state["last_quick_report"]
        tipo_badge_color = "#dc2626" if sub.get("tipo") == "correctivo" else "#0284c7"
        
        st.markdown(
            f"""
            <div style="background-color: #F0FDF4; border: 2px solid #00853E; border-radius: 10px; padding: 22px; margin-bottom: 25px; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);">
                <div style="display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; margin-bottom: 12px;">
                    <h3 style="color: #005A2A; margin: 0; font-size: 1.35rem;">🎉 ¡Reporte Rápido Registrado Exitosamente!</h3>
                    <span style="background-color: {tipo_badge_color}; color: #ffffff; padding: 4px 12px; border-radius: 12px; font-weight: bold; font-size: 0.85rem;">
                        {sub.get('tipo', '').upper()}
                    </span>
                </div>
                <div style="color: #1F2937; font-size: 0.95rem; line-height: 1.6; margin-bottom: 15px;">
                    <p style="margin: 0 0 5px 0;">
                        🚙 <strong>Unidad:</strong> {sub['interno']} ({sub['patente']} - {sub['marca']} {sub['modelo']})<br/>
                        🏷️ <strong>Categoría:</strong> {sub['categoria']}<br/>
                        📅 <strong>Fecha y Hora:</strong> {sub['fecha_hora']} | <strong>Inspector:</strong> {sub['inspector']}<br/>
                        📏 <strong>Kilometraje:</strong> {int(sub.get('km', 0)):,} km
                    </p>
                    <div style="background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 6px; padding: 10px 14px; margin-top: 10px;">
                        <strong>Detalle del Desvío:</strong><br/>
                        <span style="color: #475569;">{sub.get('descripcion')}</span>
                    </div>
                </div>
                <p style="margin: 0; font-size: 0.88rem; color: #15803d;">
                    💾 <strong>Respaldo:</strong> El reporte quedó guardado en la base de datos y se notificó al equipo de CASS y mantenimiento.
                </p>
            </div>
            """,
            unsafe_allow_html=True
        )

        # Mostrar fotos subidas si existen
        if sub.get("photos"):
            st.markdown(f"**📸 Evidencias Fotográficas Adjuntas ({len(sub['photos'])}):**")
            cols_p = st.columns(min(len(sub["photos"]), 3))
            for idx, p in enumerate(sub["photos"]):
                with cols_p[idx % 3]:
                    st.image(f"data:image/jpeg;base64,{p['image_base64']}", caption=p.get("caption", "Foto de evidencia"), use_container_width=True)

        st.markdown("<div style='height: 15px;'></div>", unsafe_allow_html=True)
        c_btn1, c_btn2 = st.columns(2)
        with c_btn1:
            if st.button("➕ Cargar Otro Reporte Rápido", type="primary", use_container_width=True):
                del st.session_state["last_quick_report"]
                st.session_state["qr_form_ver"] = st.session_state.get("qr_form_ver", 1) + 1
                st.rerun()
        with c_btn2:
            if st.button("📊 Ver Historial / Dashboard CASS", use_container_width=True):
                del st.session_state["last_quick_report"]
                st.session_state["qr_form_ver"] = st.session_state.get("qr_form_ver", 1) + 1
                st.session_state["nav_redirect"] = "historial"
                st.rerun()
        return

    qr_ver = st.session_state.get("qr_form_ver", 1)
    is_generic_inspector = user.get("role") == "inspector_generico"

    # --- 1. DATOS DEL VEHÍCULO ---
    vehicles = db.get_vehicles()
    assigned_v = None
    if user.get("assigned_vehicle_id") and not is_generic_inspector:
        assigned_v = db.get_vehicle_by_id(user["assigned_vehicle_id"])

    with st.expander("🚗 1. Unidad / Vehículo Afectado", expanded=True):
        veh_map = {}
        veh_options = ["(Seleccionar de la flota)"] + [f"{v['interno']} - {v['patente']} ({v['marca']} {v.get('modelo', '')})".strip() for v in vehicles]
        veh_options.append("➕ (Cargar unidad nueva / manual)")

        default_idx = 0
        if assigned_v:
            for idx, opt in enumerate(veh_options):
                if assigned_v["patente"] in opt:
                    default_idx = idx
                    break

        sel_opt = st.selectbox(
            "Seleccionar Vehículo de la Flota *",
            options=veh_options,
            index=default_idx,
            key=f"qr_sel_veh_{qr_ver}"
        )

        matched_v = None
        if sel_opt not in ["(Seleccionar de la flota)", "➕ (Cargar unidad nueva / manual)"]:
            for v in vehicles:
                if v["patente"] in sel_opt:
                    matched_v = v
                    break

        def_int = str(matched_v.get("interno", "")).strip() if matched_v else ""
        def_pat = str(matched_v.get("patente", "")).strip() if matched_v else ""
        def_mar = str(matched_v.get("marca", "")).strip() if matched_v else ""
        def_mod = str(matched_v.get("modelo", "") or "").strip() if matched_v else ""
        def_km = int(matched_v.get("km_actual") or 0) if matched_v else 0

        c_v1, c_v2, c_v3 = st.columns(3)
        with c_v1:
            v_int = st.text_input("N° Interno *", value=def_int, placeholder="Ej: INT-104", key=f"qr_int_{qr_ver}")
            v_mar = st.text_input("Marca *", value=def_mar, placeholder="Ej: Toyota", key=f"qr_mar_{qr_ver}")
        with c_v2:
            v_pat = st.text_input("Patente *", value=def_pat, placeholder="Ej: AE 452 CD", key=f"qr_pat_{qr_ver}")
            v_mod = st.text_input("Modelo", value=def_mod, placeholder="Ej: Hilux 4x4", key=f"qr_mod_{qr_ver}")
        with c_v3:
            v_km = st.number_input(
                "Kilometraje Actual del Vehículo *",
                value=def_km,
                min_value=0,
                step=100,
                key=f"qr_km_{qr_ver}",
                help="Kilometraje aproximado registrado en el odómetro al momento de reportar la falla."
            )

    # --- 2. TIPO Y CATEGORÍA DEL DESVÍO ---
    st.markdown("---")
    st.markdown("### ⚠️ 2. Clasificación del Reporte")

    c_t1, c_t2 = st.columns([1, 1.5])
    with c_t1:
        tipo_reporte = st.radio(
            "Tipo de Reporte *",
            options=["🔴 Correctivo (Falla, rotura o avería)", "🟢 Preventivo (Mantenimiento o desgaste)"],
            key=f"qr_tipo_{qr_ver}"
        )
        tipo_code = "correctivo" if "Correctivo" in tipo_reporte else "preventivo"

    with c_t2:
        categorias_list = [
            "💡 Luces / Ópticas / Focos",
            "🪞 Espejos y Retrovisores",
            "🪟 Parabrisas y Cristales",
            "🛞 Neumáticos / Ruedas / Auxilio",
            "🛑 Frenos y Seguridad Activa",
            "⚙️ Motor / Mecánica / Transmisión",
            "🎨 Chapa y Pintura / Golpes / Carrocería",
            "🛢️ Fluidos / Cambio de Aceite / Refrigerante",
            "📄 VTV / Seguro / Documentación",
            "🧰 Equipamiento / Herramientas / Accesorios",
            "❓ Otro / Desvío General"
        ]
        categoria_sel = st.selectbox(
            "Categoría del Problema / Sistema Afectado *",
            options=categorias_list,
            key=f"qr_cat_{qr_ver}"
        )

    # --- 3. DESCRIPCIÓN DETALLADA ---
    st.markdown("---")
    st.markdown("### 📝 3. Descripción de la Falla o Trabajo Requerido")
    descripcion_val = st.text_area(
        "Detalle claramente el problema detectado, ruido, rotura o servicio requerido *",
        placeholder="Ej: Espejo lateral derecho roto tras maniobra en obrador. Se requiere reemplazo urgente del cristal y carcasa...",
        height=120,
        key=f"qr_desc_{qr_ver}"
    )

    # --- 4. FOTOS DE EVIDENCIA ---
    st.markdown("---")
    st.markdown("### 📸 4. Fotos de Evidencia")
    st.caption("Adjunte una o más fotografías para ilustrar el caso (se estampará automáticamente fecha, patente y categoría).")

    uploaded_files = st.file_uploader(
        "Subir fotos desde el dispositivo o cámara",
        type=["jpg", "jpeg", "png"],
        accept_multiple_files=True,
        key=f"qr_photos_{qr_ver}"
    )

    photos_processed = []
    if uploaded_files:
        st.markdown(f"**Imágenes cargadas ({len(uploaded_files)}):**")
        cols_preview = st.columns(min(len(uploaded_files), 4))
        fecha_today_str = date.today().strftime("%d/%m/%Y")

        for idx, file in enumerate(uploaded_files):
            clean_tag = f"{tipo_code.upper()} - {categoria_sel.split(' ')[1] if ' ' in categoria_sel else categoria_sel}"
            b64_stamped = stamp_photo(file, clean_tag, fecha_today_str)
            if b64_stamped:
                photos_processed.append({
                    "item_name": categoria_sel,
                    "file_name": file.name,
                    "image_base64": b64_stamped,
                    "caption": f"Evidencia {categoria_sel}"
                })
            with cols_preview[idx % 4]:
                st.image(file, use_container_width=True, caption=file.name)

    # --- 5. FIRMA E IDENTIFICACIÓN DEL INSPECTOR ---
    st.markdown("---")
    st.markdown("### ✍️ 5. Inspector y Firma")

    c_sig1, c_sig2 = st.columns([1, 1])
    with c_sig1:
        if is_generic_inspector:
            inspector_name_val = st.text_input(
                "Nombre y Apellido del Inspector / Operario de Turno *",
                value=st.session_state.get(f"qr_custom_name_{qr_ver}", ""),
                placeholder="Ej: Juan Pérez - Taller Central",
                key=f"qr_custom_name_{qr_ver}",
                help="Dado que este es un perfil genérico, indique su nombre real para el registro oficial."
            )
        else:
            inspector_name_val = user.get("name", "Inspector")
            st.markdown(f"**Inspector:** `{inspector_name_val}` ({user.get('email', '')})")

        sig_options = [
            "🛡️ Generar Firma / Sello Digital Certificado",
            "📁 Subir imagen de firma"
        ]
        if user.get("signature_png") and not is_generic_inspector:
            sig_options.insert(0, "⭐ Usar firma de mi perfil")
        sig_options.append("✏️ Dibujar firma táctil")

        selected_sig_mode = st.radio("Formato de firma:", options=sig_options, key=f"qr_sig_mode_{qr_ver}")

    final_sig_b64 = ""
    with c_sig2:
        final_inspector_display = inspector_name_val.strip() if inspector_name_val.strip() else user.get("name", "Inspector")

        if "perfil" in selected_sig_mode and user.get("signature_png"):
            st.image(f"data:image/png;base64,{user['signature_png']}", width=200, caption="Firma de perfil")
            final_sig_b64 = user["signature_png"]
        elif "Certificado" in selected_sig_mode or not selected_sig_mode:
            cert_sig = create_digital_signature_stamp(final_inspector_display, datetime.now().strftime("%d/%m/%Y %H:%M"))
            st.image(f"data:image/png;base64,{cert_sig}", width=260, caption="Sello digital certificado")
            final_sig_b64 = cert_sig
        elif "Subir" in selected_sig_mode:
            sig_up = st.file_uploader("Subir imagen de firma", type=["png", "jpg", "jpeg"], key=f"qr_up_sig_{qr_ver}")
            if sig_up:
                final_sig_b64 = base64.b64encode(sig_up.getvalue()).decode("utf-8")
                st.image(sig_up, width=180)
        elif "Dibujar" in selected_sig_mode:
            try:
                from streamlit_drawable_canvas import st_canvas
                canvas_result = st_canvas(
                    fill_color="rgba(255, 255, 255, 0)",
                    stroke_width=2,
                    stroke_color="#000000",
                    background_color="#FFFFFF",
                    height=120,
                    width=280,
                    drawing_mode="freedraw",
                    key=f"qr_canvas_sig_{qr_ver}",
                    update_streamlit=True
                )
                if canvas_result is not None and canvas_result.image_data is not None:
                    img_pil = Image.fromarray(canvas_result.image_data.astype('uint8'), 'RGBA')
                    buf = io.BytesIO()
                    img_pil.save(buf, format="PNG")
                    final_sig_b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
            except Exception:
                final_sig_b64 = create_digital_signature_stamp(final_inspector_display, datetime.now().strftime("%d/%m/%Y %H:%M"))

    if not final_sig_b64:
        final_sig_b64 = create_digital_signature_stamp(final_inspector_display, datetime.now().strftime("%d/%m/%Y %H:%M"))

    # --- 6. BOTÓN DE ENVÍO ---
    st.markdown("---")
    if st.button("🚀 Registrar Reporte Rápido y Notificar a CASS", type="primary", use_container_width=True, key=f"btn_submit_qr_{qr_ver}"):
        # Validaciones
        if not v_int or not v_pat or not v_mar:
            st.error("⚠️ Complete los datos obligatorios del vehículo (Interno, Patente y Marca).")
            st.toast("⚠️ Complete los datos del vehículo.", icon="⚠️")
            return

        is_pat_ok, clean_pat, err_pat = validate_patente_detailed(v_pat)
        if not is_pat_ok:
            st.error(f"⚠️ {err_pat}")
            st.toast(f"⚠️ Patente inválida: {err_pat}", icon="⚠️")
            return

        if not descripcion_val.strip():
            st.error("⚠️ Ingrese una descripción detallada del problema.")
            st.toast("⚠️ Falta la descripción del desvío.", icon="⚠️")
            return

        if is_generic_inspector and not inspector_name_val.strip():
            st.error("⚠️ Indique su nombre y apellido en el campo de Inspector.")
            st.toast("⚠️ Indique su nombre de inspector.", icon="⚠️")
            return

        with sullapps_spinner("reports"):
            # 1. Asegurar o actualizar vehículo en base de datos
            veh_payload = {
                "interno": v_int.strip(),
                "patente": clean_pat,
                "marca": v_mar.strip(),
                "modelo": v_mod.strip(),
                "km_actual": int(v_km)
            }
            final_veh_id = db.create_vehicle(veh_payload)

            # 2. Guardar Reporte Rápido (hora oficial de Argentina UTC-3)
            now_dt = now_arg()
            qr_data = {
                "fecha": now_dt.strftime("%Y-%m-%d"),
                "fecha_hora": now_dt.strftime("%d/%m/%Y %H:%M"),
                "user_id": user["id"],
                "user_name": final_inspector_display,
                "vehicle_id": final_veh_id,
                "interno": v_int.strip(),
                "patente": clean_pat,
                "marca": v_mar.strip(),
                "modelo": v_mod.strip(),
                "km": int(v_km),
                "tipo": tipo_code,
                "categoria": categoria_sel,
                "descripcion": descripcion_val.strip(),
                "firma_png": final_sig_b64,
                "status": "pendiente"
            }

            rep_id = db.save_quick_report(qr_data, photos_processed)

            # 3. Notificar por correo
            try:
                cass_users = [u for u in db.get_all_users() if u.get("role") == "gestor_cass"]
                recipients = [u["email"] for u in cass_users if u.get("email")]
                if user.get("email") and not is_generic_inspector:
                    recipients.append(user["email"])
                recipients.extend(db.get_extra_recipients())
                recipients = list(dict.fromkeys([r.strip().lower() for r in recipients if r and "@" in r]))

                if recipients:
                    send_quick_report_email(qr_data, recipients)
            except Exception as e:
                print(f"Aviso email quick report: {e}")

            # 4. Guardar confirmación en session_state y refrescar
            st.session_state["last_quick_report"] = {
                "id": rep_id,
                "interno": v_int.strip(),
                "patente": clean_pat,
                "marca": v_mar.strip(),
                "modelo": v_mod.strip(),
                "km": int(v_km),
                "tipo": tipo_code,
                "categoria": categoria_sel,
                "descripcion": descripcion_val.strip(),
                "fecha_hora": now_dt.strftime("%d/%m/%Y %H:%M"),
                "inspector": final_inspector_display,
                "photos": photos_processed
            }

            st.balloons()
            st.rerun()
