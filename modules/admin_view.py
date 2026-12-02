import streamlit as st
import base64
import pandas as pd
import io
import uuid
from datetime import date, datetime

from database.connection import get_db
from modules.auth import ROLE_NAMES
from modules.validators import normalize_patente, validate_patente_detailed
from modules.checklist_view import create_digital_signature_stamp
from modules.email_notifier import send_test_email


def generate_fleet_template_excel() -> bytes:
    """Genera una plantilla Excel (.xlsx) de ejemplo para la carga masiva de flota."""
    df_tpl = pd.DataFrame([
        {
            "Interno": "INT-104",
            "Patente": "AE452CD",
            "Marca": "Toyota",
            "Modelo": "Hilux 4x4 D/C",
            "Km_Actual": 48250,
            "VTV_Vencimiento": "2026-11-15",
            "Seguro_Vencimiento": "2026-10-30",
            "Seguro_Poliza": "Allianz - Póliza #994821"
        },
        {
            "Interno": "INT-108",
            "Patente": "AF892KL",
            "Marca": "Ford",
            "Modelo": "Ranger XLS 3.2",
            "Km_Actual": 62100,
            "VTV_Vencimiento": "2026-09-25",
            "Seguro_Vencimiento": "2026-12-01",
            "Seguro_Poliza": "La Caja - Póliza #331902"
        },
        {
            "Interno": "INT-112",
            "Patente": "AD311ZZ",
            "Marca": "Volkswagen",
            "Modelo": "Amarok 2.0 TDI",
            "Km_Actual": 91500,
            "VTV_Vencimiento": "2026-09-18",
            "Seguro_Vencimiento": "2026-09-28",
            "Seguro_Poliza": "Zurich - Póliza #772819"
        }
    ])
    try:
        out = io.BytesIO()
        with pd.ExcelWriter(out, engine='openpyxl') as writer:
            df_tpl.to_excel(writer, sheet_name="Plantilla_Flota", index=False)
        return out.getvalue()
    except Exception as e:
        print(f"Template excel export fallback: {e}")
        return df_tpl.to_csv(index=False).encode('utf-8')


def render_profile_view(current_user: dict):
    db = get_db()
    is_generic = current_user.get("role") == "inspector_generico"

    st.markdown("## 👤 Mi Perfil y Firma Digital")
    st.caption("Configuración personal de cuenta y firma digital para reportes oficiales FSSA 106.")

    if is_generic:
        st.info(
            "ℹ️ **Cuenta de Inspector Genérico / Multiusuario**: Este usuario está diseñado para la confección "
            "de inspecciones y reportes sobre múltiples unidades de la flota. Las opciones de cambio de clave "
            "y vehículo asignado están reservadas exclusivamente a los Administradores para evitar bloqueos a otros usuarios."
        )

    c_p1, c_p2 = st.columns([1, 1])
    with c_p1:
        st.markdown("### 📋 Datos Personales")
        st.markdown(f"**Nombre:** `{current_user['name']}`")
        st.markdown(f"**Correo:** `{current_user['email']}`")
        st.markdown(f"**Rol:** `{ROLE_NAMES.get(current_user['role'], current_user['role'])}`")
        if not is_generic and current_user.get("assigned_vehicle_id"):
            v = db.get_vehicle_by_id(current_user["assigned_vehicle_id"])
            if v:
                st.markdown(f"**Vehículo Asignado:** `{v['interno']}` ({v['patente']} - {v['marca']} {v['modelo']})")

    with c_p2:
        st.markdown("### 🖋️ Firma Digital Registrada")
        if current_user.get("signature_png"):
            st.image(f"data:image/png;base64,{current_user['signature_png']}", width=250, caption="Firma activa en el sistema")
            if st.button("🗑️ Eliminar firma guardada"):
                db.update_user(current_user["id"], {"signature_png": ""})
                current_user["signature_png"] = ""
                st.session_state["user"] = current_user
                st.success("Firma eliminada.")
                st.rerun()
        else:
            st.info("Aún no registraste una firma personal. Podés subir una imagen o generar un sello digital certificado abajo.")

    st.markdown("---")
    st.markdown("### ⚙️ Actualizar o Generar Firma")
    tab_upload, tab_cert = st.tabs(["📁 Subir Imagen de Firma (PNG/JPG)", "🛡️ Generar Sello Digital Certificado"])

    with tab_upload:
        new_sig_file = st.file_uploader(
            "Seleccione un archivo de imagen de su firma (fondo blanco o transparente recomendado)",
            type=["png", "jpg", "jpeg"],
            key="profile_sig_upload"
        )
        if new_sig_file:
            sig_b64 = base64.b64encode(new_sig_file.getvalue()).decode("utf-8")
            st.image(new_sig_file, width=220, caption="Vista previa de firma a guardar")
            if st.button("💾 Guardar Firma Subida en Mi Perfil", type="primary", key="btn_save_uploaded_sig"):
                db.update_user(current_user["id"], {"signature_png": sig_b64})
                current_user["signature_png"] = sig_b64
                st.session_state["user"] = current_user
                st.success("¡Firma actualizada y guardada con éxito!")
                st.rerun()

    with tab_cert:
        st.caption("Podés generar un sello digital certificado oficial de Sullair Argentina para firmar automáticamente:")
        cert_preview_b64 = create_digital_signature_stamp(current_user["name"], datetime.now().strftime("%d/%m/%Y %H:%M"))
        st.image(f"data:image/png;base64,{cert_preview_b64}", width=320, caption="Vista previa del Sello Certificado")
        if st.button("🛡️ Activar este Sello Certificado en Mi Perfil", type="primary", key="btn_save_cert_sig"):
            db.update_user(current_user["id"], {"signature_png": cert_preview_b64})
            current_user["signature_png"] = cert_preview_b64
            st.session_state["user"] = current_user
            st.success("¡Sello digital certificado guardado en tu perfil!")
            st.rerun()

    # --- CAMBIO DE CONTRASEÑA POR EL USUARIO (Oculto para inspector genérico) ---
    if not is_generic:
        st.markdown("---")
        st.markdown("### 🔒 Cambiar Mi Contraseña")
        st.caption("Actualizá tu clave de acceso al sistema cuando lo desees.")
        with st.form("form_change_password"):
            col_pwd1, col_pwd2, col_pwd3 = st.columns(3)
            with col_pwd1:
                old_pwd = st.text_input("Contraseña Actual *", type="password", placeholder="••••••••")
            with col_pwd2:
                new_pwd = st.text_input("Nueva Contraseña *", type="password", placeholder="••••••••")
            with col_pwd3:
                confirm_pwd = st.text_input("Confirmar Nueva Contraseña *", type="password", placeholder="••••••••")

            submit_pwd = st.form_submit_button("Actualizar Mi Contraseña", type="primary", use_container_width=True)
            if submit_pwd:
                if not old_pwd or not new_pwd or not confirm_pwd:
                    st.error("Por favor complete todos los campos requeridos.")
                elif new_pwd != confirm_pwd:
                    st.error("La nueva contraseña y su confirmación no coinciden.")
                elif len(new_pwd) < 4:
                    st.error("La nueva contraseña debe tener al menos 4 caracteres.")
                else:
                    ok, msg = db.update_user_password(current_user["id"], old_pwd, new_pwd)
                    if ok:
                        st.success("¡Tu contraseña ha sido actualizada con éxito!")
                    else:
                        st.error(f"Error: {msg}")


def render_admin_view(current_user: dict):
    db = get_db()
    st.markdown("## ⚙️ Panel de Administración")
    st.caption("Gestión integral de usuarios, roles, flota de vehículos y configuración de notificaciones Sullair Argentina.")

    tab_users, tab_vehicles, tab_emails = st.tabs([
        "👥 Gestión de Usuarios",
        "🚙 Gestión de Flota y Carga Masiva",
        "📧 Configuración de Correos y SMTP"
    ])

    role_options_list = ["comercial", "gestor_cass", "responsable_flota", "inspector_generico", "admin"]

    # --- TAB 1: USUARIOS ---
    with tab_users:
        st.markdown("### Usuarios Registrados")
        users = db.get_all_users()
        vehicles = db.get_vehicles()
        veh_dict = {v["id"]: f"{v['interno']} ({v['patente']})" for v in vehicles}

        sucursales_opts = db.get_sucursales()
        user_rows = []
        for u in users:
            v_name = veh_dict.get(u.get("assigned_vehicle_id"), "Ninguno")
            user_rows.append({
                "Nombre": u["name"],
                "Email": u["email"],
                "Rol": ROLE_NAMES.get(u["role"], u["role"]),
                "Sucursal": db.get_user_branch(u) or "Sin asignar",
                "Vehículo Asignado": v_name,
                "Tiene Firma": "✅ Sí" if u.get("signature_png") else "❌ No"
            })
        st.dataframe(pd.DataFrame(user_rows), use_container_width=True, hide_index=True)

        st.markdown("---")
        st.markdown("### ➕ Crear Perfil / Rol en SeguCheck")
        st.caption("🔑 La contraseña de ingreso se gestiona desde **SullApps Hub (`admin.php`)**. Usá el correo `<usuario>@sullair.com.ar` coincidiendo con el `@usuario` de SullApps para que el rol se vincule automáticamente al ingresar por SSO.")
        with st.form("form_create_user"):
            c_u1, c_u2 = st.columns(2)
            with c_u1:
                new_name = st.text_input("Nombre Completo *", placeholder="Ej: Juan Pérez")
                new_email = st.text_input("Correo Electrónico (debe coincidir con @usuario) *", placeholder="jperez@sullair.com.ar")
                new_sucursal = st.selectbox("Sucursal Sullair", options=["(Sin asignar)"] + sucursales_opts)
            with c_u2:
                new_role = st.selectbox(
                    "Rol en el Sistema *",
                    options=role_options_list,
                    format_func=lambda x: ROLE_NAMES.get(x, x)
                )
                veh_select_opts = ["(Sin vehículo asignado)"] + [f"{v['interno']} - {v['patente']} ({v['marca']})" for v in vehicles]
                new_veh_choice = st.selectbox("Vehículo Asignado por Defecto", options=veh_select_opts)

            submitted_user = st.form_submit_button("Crear Perfil en SeguCheck", type="primary", use_container_width=True)
            if submitted_user:
                if not new_name or not new_email:
                    st.error("Por favor complete el Nombre Completo y el Correo Electrónico.")
                else:
                    chosen_v_id = None
                    if new_veh_choice != "(Sin vehículo asignado)":
                        pat = new_veh_choice.split("-")[1].split("(")[0].strip()
                        for v in vehicles:
                            if v["patente"] == pat:
                                chosen_v_id = v["id"]
                                break

                    try:
                        uid = db.create_user(
                            email=new_email,
                            name=new_name,
                            role=new_role,
                            password=uuid.uuid4().hex,
                            assigned_vehicle_id=chosen_v_id
                        )
                        if new_sucursal != "(Sin asignar)":
                            db.set_user_branch(uid, new_sucursal)
                        st.success(f"¡Perfil '{new_name}' creado exitosamente! Al ingresar vía SullApps tomará su rol y sucursal asignados.")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Error creando usuario: {e}")

        # Modificar o Eliminar Usuario existente
        if len(users) > 1:
            st.markdown("---")
            st.markdown("### ✏️ Modificar o Eliminar Usuario")
            user_select_opts = [f"{u['name']} ({u['email']})" for u in users]
            sel_u_label = st.selectbox("Seleccionar Usuario para Administrar", options=user_select_opts, key="admin_sel_user")
            sel_u_email = sel_u_label.split("(")[-1].replace(")", "").strip()
            target_user = next((u for u in users if u["email"] == sel_u_email), None)

            if target_user:
                col_m1, col_m2 = st.columns(2)
                with col_m1:
                    edit_role = st.selectbox(
                        "Cambiar Rol",
                        options=role_options_list,
                        index=role_options_list.index(target_user["role"]) if target_user["role"] in role_options_list else 0,
                        format_func=lambda x: ROLE_NAMES.get(x, x),
                        key="edit_role"
                    )
                    st.caption("🔒 Contraseña administrada únicamente vía SullApps SSO.")
                with col_m2:
                    curr_veh_idx = 0
                    if target_user.get("assigned_vehicle_id") and target_user["assigned_vehicle_id"] in veh_dict:
                        target_v_str = veh_dict[target_user["assigned_vehicle_id"]]
                        for idx, opt in enumerate(veh_select_opts):
                            if target_v_str.split("(")[0].strip() in opt:
                                curr_veh_idx = idx
                                break
                    edit_veh = st.selectbox("Reasignar Vehículo", options=veh_select_opts, index=curr_veh_idx, key="edit_veh")
                    curr_u_branch = db.get_user_branch(target_user)
                    branch_opts_edit = ["(Sin asignar)"] + sucursales_opts
                    curr_b_idx = branch_opts_edit.index(curr_u_branch) if curr_u_branch in branch_opts_edit else 0
                    edit_u_branch = st.selectbox("Sucursal Sullair", options=branch_opts_edit, index=curr_b_idx, key="edit_u_branch")

                col_btn1, col_btn2 = st.columns([1, 1])
                with col_btn1:
                    if st.button("💾 Guardar Cambios en Usuario", key="btn_save_user_edit", type="primary", use_container_width=True):
                        update_dict = {"role": edit_role}
                        if edit_veh != "(Sin vehículo asignado)":
                            pat = edit_veh.split("-")[1].split("(")[0].strip()
                            for v in vehicles:
                                if v["patente"] == pat:
                                    update_dict["assigned_vehicle_id"] = v["id"]
                                    break
                        else:
                            update_dict["assigned_vehicle_id"] = None

                        db.update_user(target_user["id"], update_dict)
                        db.set_user_branch(target_user["id"], "" if edit_u_branch == "(Sin asignar)" else edit_u_branch)
                        st.success(f"¡Usuario {target_user['name']} actualizado correctamente!")
                        st.rerun()

                with col_btn2:
                    if target_user["id"] != current_user["id"]:
                        if st.button("🗑️ Eliminar Usuario", key="btn_del_user", type="secondary", use_container_width=True):
                            db.delete_user(target_user["id"])
                            st.warning(f"Usuario {target_user['name']} eliminado.")
                            st.rerun()

    # --- TAB 2: FLOTA Y CARGA MASIVA ---
    with tab_vehicles:
        st.markdown("### Flota de Vehículos Registrados")
        vehicles = db.get_vehicles()
        if vehicles:
            df_v = pd.DataFrame(vehicles)[["interno", "patente", "marca", "modelo", "km_actual", "vtv_vencimiento", "seguro_vencimiento", "seguro_poliza"]]
            df_v.columns = ["Interno", "Patente", "Marca", "Modelo", "Km Actual", "Vto VTV", "Vto Seguro", "Póliza"]
            st.dataframe(df_v, use_container_width=True, hide_index=True)

        # 1. CARGA MASIVA DESDE EXCEL
        st.markdown("---")
        with st.expander("📥 Carga Masiva de Flota mediante Archivo Excel / CSV (Exclusivo Admin)", expanded=True):
            st.markdown(
                "Podés importar o actualizar múltiples vehículos a la base de datos de manera masiva subiendo un archivo Excel (`.xlsx`) o CSV. "
                "Las patentes serán automáticamente sanitizadas (mayúsculas sin espacios) y se verificarán duplicados."
            )

            col_down1, col_down2 = st.columns([1, 2])
            with col_down1:
                tpl_bytes = generate_fleet_template_excel()
                st.download_button(
                    "📥 Descargar Plantilla Excel Modelo (.xlsx)",
                    data=tpl_bytes,
                    file_name="plantilla_flota_sullair.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True,
                    help="Descarga un archivo Excel con el formato de columnas requerido y datos de ejemplo."
                )

            uploaded_fleet_file = st.file_uploader(
                "Subir archivo Excel (.xlsx) o CSV con las unidades",
                type=["xlsx", "xls", "csv"],
                key="admin_fleet_excel_uploader"
            )

            if uploaded_fleet_file:
                try:
                    if uploaded_fleet_file.name.endswith(".csv"):
                        df_uploaded = pd.read_csv(uploaded_fleet_file)
                    else:
                        df_uploaded = pd.read_excel(uploaded_fleet_file)

                    # Normalizar nombres de columnas a minúsculas
                    col_mapping = {}
                    for col in df_uploaded.columns:
                        c_clean = str(col).strip().lower().replace(" ", "_").replace(".", "")
                        col_mapping[col] = c_clean
                    df_uploaded.rename(columns=col_mapping, inplace=True)

                    # Mapear columnas requeridas
                    rows_to_process = []
                    preview_data = []

                    existing_patentes = {normalize_patente(v["patente"]): v for v in vehicles}

                    for idx, r in df_uploaded.iterrows():
                        raw_int = str(r.get("interno", "")).strip()
                        raw_pat = str(r.get("patente", "")).strip()
                        raw_mar = str(r.get("marca", "")).strip()
                        raw_mod = str(r.get("modelo", "")).strip()
                        raw_km = r.get("km_actual", r.get("km", 0))
                        raw_vtv = str(r.get("vtv_vencimiento", r.get("vtv", ""))).strip()
                        raw_seg = str(r.get("seguro_vencimiento", r.get("seguro", ""))).strip()
                        raw_pol = str(r.get("seguro_poliza", r.get("poliza", ""))).strip()

                        # Validar patente
                        is_ok, clean_pat, err_msg = validate_patente_detailed(raw_pat)
                        
                        status_label = "✅ Válido (Crear)"
                        if not is_ok:
                            status_label = f"❌ Error: {err_msg}"
                        elif clean_pat in existing_patentes:
                            status_label = "🔄 Ya existe (Se actualizará)"

                        # Formatear fechas
                        def _clean_date_str(d_val):
                            if not d_val or d_val.lower() in ["nan", "none", "nat", ""]:
                                return ""
                            if isinstance(d_val, (datetime, date)):
                                return d_val.strftime("%Y-%m-%d")
                            d_str = str(d_val).split(" ")[0].strip()
                            for fmt in ["%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y"]:
                                try:
                                    return datetime.strptime(d_str, fmt).strftime("%Y-%m-%d")
                                except Exception:
                                    pass
                            return d_str

                        clean_vtv_str = _clean_date_str(raw_vtv)
                        clean_seg_str = _clean_date_str(raw_seg)

                        row_dict = {
                            "interno": raw_int,
                            "patente": clean_pat,
                            "marca": raw_mar,
                            "modelo": raw_mod,
                            "km_actual": int(raw_km or 0) if pd.notna(raw_km) else 0,
                            "vtv_vencimiento": clean_vtv_str,
                            "seguro_vencimiento": clean_seg_str,
                            "seguro_poliza": raw_pol if raw_pol != "nan" else ""
                        }

                        if is_ok and raw_int and raw_mar:
                            rows_to_process.append(row_dict)

                        preview_data.append({
                            "Fila": idx + 1,
                            "Interno": raw_int,
                            "Patente": clean_pat,
                            "Marca": raw_mar,
                            "Modelo": raw_mod,
                            "Km": row_dict["km_actual"],
                            "VTV": clean_vtv_str,
                            "Seguro": clean_seg_str,
                            "Estado": status_label
                        })

                    st.markdown(f"**Previsualización del archivo ({len(preview_data)} filas encontradas):**")
                    st.dataframe(pd.DataFrame(preview_data), use_container_width=True, hide_index=True)

                    if rows_to_process:
                        if st.button(f"🚀 Confirmar e Importar {len(rows_to_process)} Unidades Válidas a la Base de Datos", type="primary", use_container_width=True):
                            with st.spinner("Procesando e insertando vehículos en base de datos..."):
                                res_bulk = db.bulk_create_vehicles(rows_to_process)
                                st.success(f"🎉 ¡Carga masiva finalizada con éxito! Unidades creadas: {res_bulk['created']} | Unidades actualizadas: {res_bulk['updated']}.")
                                if res_bulk["errors"]:
                                    st.warning(f"Advertencias: {', '.join(res_bulk['errors'])}")
                                st.balloons()
                                st.rerun()
                    else:
                        st.error("No se encontraron filas con datos y patentes válidas para importar.")

                except Exception as e:
                    st.error(f"Error procesando el archivo Excel/CSV: {e}")

        # 2. REGISTRAR NUEVA UNIDAD MANUALMENTE
        st.markdown("---")
        st.markdown("### ➕ Registrar Nueva Unidad Individual")
        with st.form("form_create_vehicle"):
            c_v1, c_v2, c_v3 = st.columns(3)
            with c_v1:
                v_interno = st.text_input("N° Interno *", placeholder="Ej: INT-120")
                v_marca = st.text_input("Marca *", placeholder="Ej: Toyota")
                v_vtv = st.date_input("Vencimiento VTV / RTO", value=date.today())
            with c_v2:
                v_patente = st.text_input("Patente *", placeholder="Ej: AF123ZZ o ABC123")
                v_modelo = st.text_input("Modelo *", placeholder="Ej: Hilux 4x4")
                v_seguro = st.date_input("Vencimiento Seguro", value=date.today())
            with c_v3:
                v_km = st.number_input("Kilometraje Inicial", value=0, min_value=0, step=500)
                v_poliza = st.text_input("Compañía / N° Póliza", placeholder="Ej: Allianz #883912")

            submitted_veh = st.form_submit_button("Guardar Vehículo", type="primary", use_container_width=True)
            if submitted_veh:
                if not v_interno or not v_patente or not v_marca:
                    st.error("Por favor complete los campos obligatorios de Interno, Patente y Marca.")
                else:
                    is_ok_pat, clean_p, err_p = validate_patente_detailed(v_patente)
                    if not is_ok_pat:
                        st.error(f"⚠️ {err_p}")
                    else:
                        try:
                            db.create_vehicle({
                                "interno": v_interno.strip(),
                                "patente": clean_p,
                                "marca": v_marca.strip(),
                                "modelo": v_modelo.strip(),
                                "km_actual": v_km,
                                "vtv_vencimiento": v_vtv.strftime("%Y-%m-%d"),
                                "seguro_vencimiento": v_seguro.strftime("%Y-%m-%d"),
                                "seguro_poliza": v_poliza.strip(),
                                "tarjeta_verde": True,
                                "manual": True
                            })
                            st.success(f"¡Vehículo {v_interno} ({clean_p}) registrado con éxito!")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error registrando vehículo: {e}")

        # 3. MODIFICAR O ELIMINAR UNIDAD
        if vehicles:
            st.markdown("---")
            st.markdown("### ✏️ Modificar o Eliminar Unidad de Flota")
            veh_manage_opts = [f"{v['interno']} - {v['patente']} ({v['marca']} {v.get('modelo', '')})" for v in vehicles]
            sel_vm_label = st.selectbox("Seleccionar Vehículo a Administrar", options=veh_manage_opts, key="admin_sel_veh")
            sel_vm_pat = normalize_patente(sel_vm_label.split("-")[1].split("(")[0])
            target_veh = db.get_vehicle_by_patente(sel_vm_pat)

            if target_veh:
                c_ev1, c_ev2, c_ev3 = st.columns(3)
                with c_ev1:
                    ev_interno = st.text_input("N° Interno", value=target_veh["interno"], key="ev_int")
                    ev_marca = st.text_input("Marca", value=target_veh["marca"], key="ev_mar")
                with c_ev2:
                    ev_patente = st.text_input("Patente", value=target_veh["patente"], key="ev_pat")
                    ev_modelo = st.text_input("Modelo", value=target_veh.get("modelo", ""), key="ev_mod")
                with c_ev3:
                    ev_km = st.number_input("Km Actual", value=int(target_veh.get("km_actual") or 0), step=100, key="ev_km")
                    ev_poliza = st.text_input("Póliza Seguro", value=target_veh.get("seguro_poliza", ""), key="ev_pol")

                col_vbtn1, col_vbtn2 = st.columns([1, 1])
                with col_vbtn1:
                    if st.button("💾 Guardar Cambios de Unidad", key="btn_save_veh_edit", type="primary", use_container_width=True):
                        is_ok_evp, clean_evp, err_evp = validate_patente_detailed(ev_patente)
                        if not is_ok_evp:
                            st.error(f"⚠️ {err_evp}")
                        else:
                            db.update_vehicle(target_veh["id"], {
                                "interno": ev_interno.strip(),
                                "patente": clean_evp,
                                "marca": ev_marca.strip(),
                                "modelo": ev_modelo.strip(),
                                "km_actual": int(ev_km),
                                "seguro_poliza": ev_poliza.strip()
                            })
                            st.success(f"¡Vehículo {ev_interno} ({clean_evp}) actualizado correctamente!")
                            st.rerun()

                with col_vbtn2:
                    if st.button("🗑️ Eliminar Unidad de Flota", key="btn_del_veh", type="secondary", use_container_width=True):
                        db.delete_vehicle(target_veh["id"])
                        st.warning(f"Vehículo {target_veh['interno']} ({target_veh['patente']}) eliminado de la base de datos.")
                        st.rerun()

    # --- TAB 3: CORREOS Y SERVIDOR SMTP ---
    with tab_emails:
        st.markdown("### 📧 Gestión de Notificaciones y Casilla de Envío")
        st.caption("Configurá los destinatarios de los reportes oficiales y la casilla institucional emisora de correos.")

        # 1. LISTAS DE ENVÍO POR SUCURSAL + COPIA GLOBAL
        st.markdown("---")
        st.markdown("#### 📍 1. Listas de Envío por Sucursal + Copia Global")
        st.info(
            "ℹ️ **Cómo funciona el ruteo inteligente:**\n"
            "- Si la **sucursal** del vehículo/inspector tiene una lista configurada, el reporte se envía a **esa lista** + la **Copia Global** + el **inspector**.\n"
            "- Si una sucursal aún no tiene lista propia, se mantiene el envío automático a todos los perfiles **CASS** (retrocompatibilidad total)."
        )

        ml_cfg = db.get_mailing_lists()
        suc_list_mail = db.get_sucursales()

        col_ml1, col_ml2 = st.columns(2)
        with col_ml1:
            st.markdown("**🌐 Lista de Copia Global (recibe todas las sucursales):**")
            glob_txt = st.text_area(
                "Correos globales (uno por línea o separados por coma)",
                value="\n".join(ml_cfg.get("global", [])),
                height=110,
                key="admin_ml_global",
            )
            if st.button("💾 Guardar Lista Global", key="btn_save_ml_global", use_container_width=True):
                parsed_glob = [x.strip().lower() for x in glob_txt.replace(",", "\n").splitlines() if x.strip() and "@" in x]
                ml_cfg["global"] = parsed_glob
                db.set_mailing_lists(ml_cfg)
                st.success(f"Lista global actualizada ({len(parsed_glob)} correo(s)).")
                st.rerun()

        with col_ml2:
            st.markdown("**📍 Lista por Sucursal:**")
            sel_suc_ml = st.selectbox("Elegir Sucursal", options=suc_list_mail, key="admin_sel_suc_ml")
            curr_suc_emails = ml_cfg.get("by_branch", {}).get(sel_suc_ml, [])
            suc_txt = st.text_area(
                f"Destinatarios para {sel_suc_ml} (uno por línea)",
                value="\n".join(curr_suc_emails),
                height=110,
                key=f"admin_ml_branch_{sel_suc_ml}",
            )
            if st.button("💾 Guardar Lista de Sucursal", key="btn_save_ml_branch", type="primary", use_container_width=True):
                parsed_b = [x.strip().lower() for x in suc_txt.replace(",", "\n").splitlines() if x.strip() and "@" in x]
                db.set_branch_mailing_list(sel_suc_ml, parsed_b)
                st.success(f"Lista de '{sel_suc_ml}' guardada ({len(parsed_b)} correo(s)).")
                st.rerun()

        # 2. DESTINATARIOS ADICIONALES (LEGADO)
        st.markdown("---")
        st.markdown("#### 📬 2. Perfiles CASS y Correos Adicionales Globales")

        all_u = db.get_all_users()
        cass_users = [u for u in all_u if u.get("role") == "gestor_cass"]
        if cass_users:
            st.markdown("**Perfiles CASS Activos (Receptores automáticos):**")
            cass_tags = " ".join([f"`{u['name']} ({u['email']})`" for u in cass_users])
            st.markdown(cass_tags)
        else:
            st.warning("⚠️ No hay usuarios registrados con el rol CASS actualmente. Podés crearlos en la pestaña 'Gestión de Usuarios'.")

        st.markdown("<div style='height: 10px;'></div>", unsafe_allow_html=True)
        st.markdown("**Correos Adicionales Registrados:**")
        extra_emails = db.get_extra_recipients()
        
        if extra_emails:
            for em in extra_emails:
                c_em1, c_em2 = st.columns([4, 1])
                with c_em1:
                    st.markdown(f"✉️ `{em}`")
                with c_em2:
                    if st.button("🗑️ Eliminar", key=f"del_extra_mail_{em}", use_container_width=True):
                        db.remove_extra_recipient(em)
                        st.success(f"Correo {em} eliminado.")
                        st.rerun()
        else:
            st.caption("No hay correos adicionales cargados.")

        with st.form("form_add_extra_email"):
            c_ne1, c_ne2 = st.columns([3, 1])
            with c_ne1:
                new_extra_mail = st.text_input("Agregar Nuevo Correo Adicional", placeholder="ejemplo@sullair.com.ar")
            with c_ne2:
                st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                submit_add_mail = st.form_submit_button("➕ Agregar", type="primary", use_container_width=True)
            
            if submit_add_mail:
                if not new_extra_mail or "@" not in new_extra_mail:
                    st.error("Ingrese una dirección de correo electrónico válida.")
                else:
                    if db.add_extra_recipient(new_extra_mail):
                        st.success(f"¡Correo '{new_extra_mail}' agregado a los destinatarios!")
                        st.rerun()
                    else:
                        st.warning("El correo ya se encuentra en la lista de destinatarios adicionales.")

        # 2. CASILLA DE ENVÍO / SMTP
        st.markdown("---")
        st.markdown("#### ⚙️ 2. Casilla de Envío de Mails (Servidor SMTP)")
        st.caption("Configure los datos de la casilla institucional que despachará los avisos y reportes en PDF adjunto.")

        curr_smtp = db.get_smtp_config()

        with st.form("form_smtp_config"):
            c_s1, c_s2 = st.columns(2)
            with c_s1:
                smtp_serv = st.text_input("Servidor SMTP *", value=curr_smtp.get("smtp_server", ""), placeholder="Ej: smtp.office365.com / smtp-mail.outlook.com")
                smtp_port = st.number_input("Puerto SMTP *", value=int(curr_smtp.get("smtp_port") or 587), min_value=1, max_value=65535, step=1)
            with c_s2:
                smtp_user = st.text_input("Casilla / Usuario SMTP *", value=curr_smtp.get("smtp_user", ""), placeholder="Ej: test@sullair.com.ar / fcendra@sullair.com.ar")
                smtp_pass = st.text_input("Contraseña de Aplicación / SMTP *", value=curr_smtp.get("smtp_password", ""), type="password", placeholder="••••••••••••")

            smtp_tls = st.checkbox("Habilitar STARTTLS / Seguridad", value=curr_smtp.get("use_tls", True))

            submit_smtp = st.form_submit_button("💾 Guardar Configuración SMTP", type="primary", use_container_width=True)
            if submit_smtp:
                if not smtp_serv or not smtp_user or not smtp_pass:
                    st.error("Por favor complete los campos obligatorios: Servidor SMTP, Usuario y Contraseña.")
                else:
                    db.set_smtp_config({
                        "smtp_server": smtp_serv.strip(),
                        "smtp_port": int(smtp_port),
                        "smtp_user": smtp_user.strip(),
                        "smtp_password": smtp_pass.strip(),
                        "use_tls": smtp_tls
                    })
                    st.success("¡Configuración de casilla SMTP guardada exitosamente en la base de datos Supabase!")
                    st.rerun()

        # Prueba de conexión SMTP
        st.markdown("<div style='height: 10px;'></div>", unsafe_allow_html=True)
        with st.expander("🧪 Probar Envío de Correo de Prueba"):
            c_t1, c_t2 = st.columns([3, 1])
            with c_t1:
                test_dest_email = st.text_input("Enviar correo de prueba a:", value=current_user.get("email", ""), key="test_dest_mail")
            with c_t2:
                st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                btn_test_smtp = st.button("🚀 Enviar Prueba", key="btn_run_test_smtp", use_container_width=True)

            if btn_test_smtp:
                if not test_dest_email or "@" not in test_dest_email:
                    st.error("Ingrese una dirección de correo válida para la prueba.")
                else:
                    with st.spinner("Conectando con el servidor SMTP y enviando correo..."):
                        ok, msg_res = send_test_email(test_dest_email.strip())
                        if ok:
                            st.success(msg_res)
                        else:
                            st.error(msg_res)


def render_cass_branch_view(current_user: dict):
    """
    Panel acotado para perfiles CASS (gestor_cass):
    Permite configurar la lista de envío de correos de su sucursal,
    dar de alta/editar inspectores y vehículos de su sucursal, sin tocar SMTP ni otros CASS.
    """
    db = get_db()
    st.markdown("## ⚙️ Gestión CASS — Mi Sucursal y Listas de Correo")
    st.caption("Administrá los correos destinatarios, inspectores y vehículos asignados a tu sucursal.")

    sucursales = db.get_sucursales()
    mi_sucursal = db.get_user_branch(current_user)

    if not mi_sucursal:
        st.warning("📍 Todavía no tenés una sucursal asignada en tu perfil. Elegí tu sucursal principal para comenzar:")
        sel_init_suc = st.selectbox("Seleccioná tu Sucursal Sullair", options=sucursales, key="cass_init_suc")
        if st.button("✅ Asignarme a esta Sucursal", type="primary"):
            db.set_user_branch(current_user["id"], sel_init_suc)
            current_user["sucursal"] = sel_init_suc
            st.success(f"Sucursal asignada: {sel_init_suc}")
            st.rerun()
        return

    st.success(f"📍 **Sucursal activa:** {mi_sucursal}")

    tab_mail, tab_insp, tab_veh = st.tabs([
        "📧 Lista de Correos de Mi Sucursal",
        "👥 Inspectores de Mi Sucursal",
        "🚙 Vehículos de Mi Sucursal",
    ])

    # --- TAB 1: LISTA DE CORREOS DE SU SUCURSAL ---
    with tab_mail:
        st.markdown(f"### 📧 Destinatarios de reportes para **{mi_sucursal}**")
        st.caption("Cada inspección FSSA 106 o reporte rápido de tu sucursal se enviará automáticamente a estas cuentas (+ copia global central si existiera + el inspector).")

        ml_cfg = db.get_mailing_lists()
        curr_emails = ml_cfg.get("by_branch", {}).get(mi_sucursal, [])
        emails_txt = st.text_area(
            "Cuentas de correo (una por línea o separadas por coma)",
            value="\n".join(curr_emails),
            height=150,
            placeholder="cass.neuquen@sullair.com.ar\njefe.operaciones@sullair.com.ar",
            key="cass_branch_emails_ta",
        )
        if st.button("💾 Guardar Lista de Correos de Mi Sucursal", type="primary", use_container_width=True, key="btn_cass_save_ml"):
            parsed = [x.strip().lower() for x in emails_txt.replace(",", "\n").splitlines() if x.strip() and "@" in x]
            db.set_branch_mailing_list(mi_sucursal, parsed)
            st.success(f"✅ Lista de correos guardada para {mi_sucursal} ({len(parsed)} destinatario(s)).")
            st.rerun()

    # --- TAB 2: INSPECTORES DE SU SUCURSAL ---
    with tab_insp:
        st.markdown(f"### 👥 Inspectores asignados a **{mi_sucursal}**")
        all_users = db.get_all_users()
        all_vehicles = db.get_vehicles()
        veh_map = {v["id"]: f"{v['interno']} ({v['patente']})" for v in all_vehicles}

        branch_users = [u for u in all_users if db.get_user_branch(u) == mi_sucursal]
        if branch_users:
            rows_bu = [{
                "Nombre": u["name"],
                "Email": u["email"],
                "Rol": ROLE_NAMES.get(u["role"], u["role"]),
                "Vehículo": veh_map.get(u.get("assigned_vehicle_id"), "Ninguno"),
            } for u in branch_users]
            st.dataframe(pd.DataFrame(rows_bu), use_container_width=True, hide_index=True)
        else:
            st.info("Todavía no hay inspectores vinculados a esta sucursal.")

        st.markdown("---")
        st.markdown("#### ➕ Dar de alta Inspector en Mi Sucursal")
        cass_allowed_roles = ["comercial", "inspector_generico", "responsable_flota"]
        with st.form("form_cass_create_insp"):
            c1, c2 = st.columns(2)
            with c1:
                c_name = st.text_input("Nombre Completo *", placeholder="Ej: Carlos Gómez")
                c_email = st.text_input("Correo Corporativo *", placeholder="cgomez@sullair.com.ar")
            with c2:
                c_role = st.selectbox("Rol *", options=cass_allowed_roles, format_func=lambda x: ROLE_NAMES.get(x, x))
                v_opts = ["(Sin vehículo asignado)"] + [f"{v['interno']} - {v['patente']} ({v['marca']})" for v in all_vehicles]
                c_veh = st.selectbox("Vehículo Asignado", options=v_opts)
            if st.form_submit_button("➕ Crear Perfil en Mi Sucursal", type="primary", use_container_width=True):
                if not c_name or not c_email or "@" not in c_email:
                    st.error("Completá Nombre Completo y un Correo válido.")
                else:
                    chosen_vid = None
                    if c_veh != "(Sin vehículo asignado)":
                        pat = c_veh.split("-")[1].split("(")[0].strip()
                        chosen_vid = next((v["id"] for v in all_vehicles if v["patente"] == pat), None)
                    try:
                        new_uid = db.create_user(
                            email=c_email,
                            name=c_name,
                            role=c_role,
                            password=uuid.uuid4().hex,
                            assigned_vehicle_id=chosen_vid,
                        )
                        db.set_user_branch(new_uid, mi_sucursal)
                        st.success(f"✅ Inspector '{c_name}' creado y vinculado a {mi_sucursal}.")
                        st.rerun()
                    except Exception as e_cu:
                        st.error(f"No se pudo crear el perfil: {e_cu}")

    # --- TAB 3: VEHÍCULOS DE SU SUCURSAL ---
    with tab_veh:
        st.markdown(f"### 🚙 Vehículos de **{mi_sucursal}**")
        all_vehicles = db.get_vehicles()
        branch_vehs = [v for v in all_vehicles if db.get_vehicle_branch(v) == mi_sucursal]
        if branch_vehs:
            df_bv = pd.DataFrame(branch_vehs)[["interno", "patente", "marca", "modelo", "km_actual"]]
            df_bv.columns = ["Interno", "Patente", "Marca", "Modelo", "Km Actual"]
            st.dataframe(df_bv, use_container_width=True, hide_index=True)
        else:
            st.info("Todavía no hay vehículos vinculados a esta sucursal.")

        st.markdown("---")
        st.markdown("#### 🔗 Vincular vehículo existente a Mi Sucursal")
        unassigned_or_other = [v for v in all_vehicles if db.get_vehicle_branch(v) != mi_sucursal]
        if unassigned_or_other:
            v_link_opts = [f"{v['interno']} - {v['patente']} ({v['marca']} {v['modelo']})" for v in unassigned_or_other]
            sel_v_link = st.selectbox("Seleccionar vehículo de la flota", options=v_link_opts, key="cass_link_veh")
            if st.button("📍 Vincular a Mi Sucursal", key="btn_cass_link_veh", use_container_width=True):
                pat_l = sel_v_link.split("-")[1].split("(")[0].strip()
                v_obj = next((v for v in unassigned_or_other if v["patente"] == pat_l), None)
                if v_obj:
                    db.set_vehicle_branch(v_obj["id"], mi_sucursal)
                    st.success(f"✅ Unidad {v_obj['interno']} ({v_obj['patente']}) vinculada a {mi_sucursal}.")
                    st.rerun()
