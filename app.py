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
from modules.admin_view import render_admin_view, render_profile_view, render_cass_branch_view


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
        sso_user_display = sso_identity.get("username") or user.get("username") or "usuario"
        st.markdown(
            f"""
            <div style="text-align: right; padding-top: 8px;">
                <span style="background: #E6F4EA; color: #006837; border: 1px solid #BBF7D0; padding: 4px 10px; border-radius: 999px; font-size: 0.76rem; font-weight: 700;">
                    🔐 SSO SullApps (@{sso_user_display})
                </span>
            </div>
            """,
            unsafe_allow_html=True
        )

    # --- NAVEGACIÓN SEGÚN ROL ---
    if role == "comercial":
        nav_options = ["📋 Nueva Inspección", "⚡ Reporte Rápido", "📚 Mi Historial", "👤 Mi Perfil y Firma"]
    elif role == "inspector_generico":
        nav_options = ["📋 Cargar Inspección", "⚡ Reporte Rápido", "📚 Historial de Inspecciones", "👤 Mi Perfil y Firma"]
    elif role == "gestor_cass":
        nav_options = ["📊 Dashboard CASS", "📋 Cargar Inspección", "⚡ Reporte Rápido", "📚 Historial de Flota", "⚙️ Gestión CASS", "👤 Mi Perfil y Firma"]
    elif role == "responsable_flota":
        nav_options = ["📊 Dashboard CASS", "📋 Cargar Inspección", "⚡ Reporte Rápido", "📚 Historial de Flota", "👤 Mi Perfil y Firma"]
    else:  # admin
        nav_options = ["📊 Dashboard CASS", "📋 Cargar Inspección", "⚡ Reporte Rápido", "📚 Historial de Flota", "⚙️ Administración", "👤 Mi Perfil y Firma"]

    # Estado único de navegación sincronizado entre la barra superior (mobile-first) y la barra lateral (desktop)
    if "segucheck_active_nav" not in st.session_state or st.session_state["segucheck_active_nav"] not in nav_options:
        st.session_state["segucheck_active_nav"] = nav_options[0]

    # Redirección programática si viene de confirmación de envío
    if st.session_state.get("nav_redirect") == "historial":
        del st.session_state["nav_redirect"]
        target_idx = 2 if role in ["comercial", "inspector_generico"] else 3
        st.session_state["segucheck_active_nav"] = nav_options[target_idx]
        st.session_state["_sync_sc_sidebar"] = nav_options[target_idx]

    # --- BARRA DE NAVEGACIÓN MOBILE-FIRST (VISIBLE SIEMPRE EN TODAS LAS PANTALLAS) ---
    st.markdown(
        """
        <style>
        .sc-nav-label {
            font-size: 0.74rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #4B5563;
            margin: 0.35rem 0 0.4rem 0;
        }
        @media (max-width: 768px) {
            .block-container {
                padding-top: 1.25rem !important;
            }
        }
        </style>
        <div class="sc-nav-label">📍 Menú de Secciones</div>
        """,
        unsafe_allow_html=True,
    )

    # Grilla táctil de botones (accesible desde cualquier panel en móvil y desktop)
    nav_cols_per_row = 3 if len(nav_options) >= 5 else 2
    for row_start in range(0, len(nav_options), nav_cols_per_row):
        row_items = nav_options[row_start:row_start + nav_cols_per_row]
        cols_nav = st.columns(len(row_items))
        for col_w, opt in zip(cols_nav, row_items):
            is_active = (st.session_state["segucheck_active_nav"] == opt)
            with col_w:
                if st.button(
                    opt,
                    key=f"sc_top_nav_{opt}",
                    use_container_width=True,
                    type="primary" if is_active else "secondary",
                ):
                    if not is_active:
                        st.session_state["segucheck_active_nav"] = opt
                        st.session_state["_sync_sc_sidebar"] = opt
                        st.rerun()

    st.markdown("---")

    # Sincronizar radio de sidebar antes de instanciarlo
    if st.session_state.get("_sync_sc_sidebar") in nav_options:
        st.session_state["sc_sidebar_nav_radio"] = st.session_state.pop("_sync_sc_sidebar")
    elif st.session_state.get("sc_sidebar_nav_radio") not in nav_options:
        st.session_state["sc_sidebar_nav_radio"] = st.session_state["segucheck_active_nav"]

    def _on_sidebar_nav_change():
        val = st.session_state.get("sc_sidebar_nav_radio")
        if val in nav_options:
            st.session_state["segucheck_active_nav"] = val

    # Barra lateral (Desktop) sincronizada con el mismo estado de navegación
    with st.sidebar:
        st.markdown("### 📍 Navegación")
        st.radio(
            "Secciones",
            options=nav_options,
            label_visibility="collapsed",
            key="sc_sidebar_nav_radio",
            on_change=_on_sidebar_nav_change,
        )

        st.markdown("---")
        st.markdown("**Conectado como:**")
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

    selected_nav = st.session_state["segucheck_active_nav"]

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
    elif selected_nav == "⚙️ Gestión CASS":
        render_cass_branch_view(user)
    elif selected_nav == "👤 Mi Perfil y Firma":
        render_profile_view(user)


if __name__ == "__main__":
    main()
