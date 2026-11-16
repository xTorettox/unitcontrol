import os
import sys

# Asegurar que el directorio raíz del proyecto esté en sys.path para compatibilidad con Streamlit Cloud / Linux
_app_dir = os.path.dirname(os.path.abspath(__file__))
if _app_dir not in sys.path:
    sys.path.insert(0, _app_dir)

import streamlit as st
from PIL import Image
from sullapps_ui import (
    inject_custom_css,
    verify_sullapps_sso,
    render_sullapps_portal_notice,
    sullapps_spinner,
    celebrate_success,
)

# Configuración de página
_SEGUCHECK_ICON = os.path.join(_app_dir, "assets", "logo_segucheck_mini.png")
st.set_page_config(
    page_title="SeguCheck | Control de Unidades - Sullair",
    page_icon=_SEGUCHECK_ICON if os.path.exists(_SEGUCHECK_ICON) else "🚗",
    layout="wide",
    initial_sidebar_state="auto"
)
inject_custom_css()

# Cargar estilos CSS personalizados
css_path = os.path.join(_app_dir, "assets", "style.css")
if os.path.exists(css_path):
    with open(css_path, "r", encoding="utf-8") as f:
        st.markdown(f"<style>{f.read()}</style>", unsafe_allow_html=True)

from database.connection import get_db
from modules.auth import init_auth_state, logout_user, get_current_user, is_authenticated, ROLE_NAMES
from modules.checklist_view import render_checklist_view
from modules.quick_report_view import render_quick_report_view
from modules.dashboard_view import render_dashboard_view
from modules.history_view import render_history_view
from modules.admin_view import render_admin_view, render_profile_view


def main():
    sso_identity = verify_sullapps_sso()
    init_auth_state()

    if not sso_identity or not is_authenticated():
        render_sullapps_portal_notice(app_slug="segucheck")
        st.stop()
        return

    user = get_current_user()
    role = user.get("role", "comercial")

    # --- ENCABEZADO SUPERIOR ---
    logo_path = os.path.join(os.path.dirname(__file__), "assets", "logo_sullair.png")
    segucheck_logo_path = os.path.join(os.path.dirname(__file__), "assets", "logo_segucheck_full.png")
    c_h1, c_h2, c_h3 = st.columns([1.3, 1.7, 1])
    with c_h1:
        b_col1, b_col2 = st.columns([1, 1.2])
        with b_col1:
            if os.path.exists(logo_path):
                st.image(logo_path, width=155)
        with b_col2:
            if os.path.exists(segucheck_logo_path):
                st.image(segucheck_logo_path, width=175)
    with c_h2:
        st.markdown(
            f"""
            <div style="text-align: center; padding-top: 5px;">
                <span style="font-size: 1.1rem; font-weight: 700; color: #005A2A;">Sistema de Control de Vehículos</span><br/>
                <span style="font-size: 0.85rem; color: #4B5563;">Usuario: <strong>{user['name']}</strong> ({ROLE_NAMES.get(role, role)})</span>
            </div>
            """,
            unsafe_allow_html=True
        )
    with c_h3:
        st.markdown(
            f"""
            <div style="text-align: right; padding-top: 8px;">
                <span style="background: #E6F4EA; color: #006837; border: 1px solid #BBF7D0; padding: 4px 10px; border-radius: 999px; font-size: 0.76rem; font-weight: 700;">
                    🔐 SSO SullApps (@{user.get('username', 'usuario')})
                </span>
            </div>
            """,
            unsafe_allow_html=True
        )

    st.markdown("---")

    # --- NAVEGACIÓN SEGÚN ROL ---
    if role == "comercial":
        nav_options = ["📋 Nueva Inspección", "⚡ Reporte Rápido", "📚 Mi Historial", "👤 Mi Perfil y Firma"]
    elif role == "inspector_generico":
        nav_options = ["📋 Cargar Inspección", "⚡ Reporte Rápido", "📚 Historial de Inspecciones", "👤 Mi Perfil y Firma"]
    elif role in ["gestor_cass", "responsable_flota"]:
        nav_options = ["📊 Dashboard CASS", "📋 Cargar Inspección", "⚡ Reporte Rápido", "📚 Historial de Flota", "👤 Mi Perfil y Firma"]
    else:  # admin
        nav_options = ["📊 Dashboard CASS", "📋 Cargar Inspección", "⚡ Reporte Rápido", "📚 Historial de Flota", "⚙️ Administración", "👤 Mi Perfil y Firma"]

    # Redirección programática si viene de confirmación de envío
    default_nav_idx = 0
    if st.session_state.get("nav_redirect") == "historial":
        del st.session_state["nav_redirect"]
        if role in ["comercial", "inspector_generico"]:
            default_nav_idx = 2
        else:
            default_nav_idx = 3

    # Barra lateral / Selector de vista
    with st.sidebar:
        st.markdown(f"### 📍 Navegación")
        selected_nav = st.radio("Secciones", options=nav_options, index=default_nav_idx, label_visibility="collapsed")
        
        st.markdown("---")
        st.markdown(f"**Conectado como:**")
        st.markdown(f"👤 `{user['name']}`")
        st.markdown(f"🏷️ `{ROLE_NAMES.get(role, role)}`")
        db = get_db()
        if getattr(db, "use_supabase", False):
            st.caption(f"🟢 BD Cloud: Supabase (`{getattr(db, 'connection_backend', 'online')}`)")
        else:
            st.warning(f"🟠 BD Local (Mocks/SQLite): {getattr(db, 'last_supabase_error', 'sin conexión')}")
        if user.get("assigned_vehicle_id") and role != "inspector_generico":
            v = db.get_vehicle_by_id(user["assigned_vehicle_id"])
            if v:
                st.markdown(f"🚙 Asignado: **{v['interno']}** ({v['patente']})")

    # --- RENDERIZADO DE VISTA SELECCIONADA ---
    if selected_nav in ["📋 Nueva Inspección", "📋 Cargar Inspección"]:
        render_checklist_view(user)
    elif selected_nav == "⚡ Reporte Rápido":
        render_quick_report_view(user)
    elif selected_nav == "📊 Dashboard CASS":
        render_dashboard_view(user)
    elif selected_nav in ["📚 Mi Historial", "📚 Historial de Flota", "📚 Historial de Inspecciones"]:
        render_history_view(user)
    elif selected_nav == "⚙️ Administración":
        render_admin_view(user)
    elif selected_nav == "👤 Mi Perfil y Firma":
        render_profile_view(user)


if __name__ == "__main__":
    main()
