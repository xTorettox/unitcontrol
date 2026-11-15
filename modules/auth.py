import streamlit as st
from database.connection import get_db
from sullapps_ui import verify_sullapps_sso, clear_sullapps_sso

ROLE_NAMES = {
    "admin": "Administrador General",
    "gestor_cass": "Gestor CASS / Mantenimiento",
    "responsable_flota": "Responsable de Flota",
    "comercial": "Usuario Comercial / Inspector",
    "inspector_generico": "Inspector Genérico (Multiusuario)"
}


def init_auth_state():
    if "user" not in st.session_state:
        st.session_state["user"] = None
    if "authenticated" not in st.session_state:
        st.session_state["authenticated"] = False

    # Verificar SSO unificado desde el Hub SullApps
    sso_identity = verify_sullapps_sso()
    if sso_identity:
        sso_user = sso_identity.get("username", "").lower()
        sso_role = sso_identity.get("role", "user").lower()
        sso_name = sso_identity.get("display_name") or sso_user
        if not st.session_state.get("authenticated") or not st.session_state.get("user") or st.session_state["user"].get("username") != sso_user:
            user = None
            try:
                db = get_db()
                user = db.get_user_by_username(sso_user)
            except Exception:
                user = None
            if not user:
                user = {
                    "id": f"sso_{sso_user}",
                    "username": sso_user,
                    "name": sso_name,
                    "role": "admin" if (sso_role == "admin" or sso_user in ("fcendra", "admin")) else "comercial",
                }
            elif sso_role == "admin" or sso_user in ("fcendra", "admin"):
                user["role"] = "admin"
            st.session_state["user"] = user
            st.session_state["authenticated"] = True


def login_user(username: str, password: str) -> bool:
    db = get_db()
    user = db.get_user_by_username(username)
    if user and db.verify_password(password, user["password_hash"]):
        st.session_state["user"] = user
        st.session_state["authenticated"] = True
        return True
    return False


def logout_user():
    st.session_state["user"] = None
    st.session_state["authenticated"] = False
    clear_sullapps_sso()
    st.rerun()


def get_current_user():
    return st.session_state.get("user")


def is_authenticated():
    return bool(st.session_state.get("authenticated", False) and st.session_state.get("user"))


def has_role(allowed_roles: list) -> bool:
    user = get_current_user()
    if not user:
        return False
    return user.get("role") in allowed_roles
