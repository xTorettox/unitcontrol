import streamlit as st
from database.connection import get_db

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

    # Persistencia de sesión ante 'Atrás' o recarga de navegador
    if not st.session_state["authenticated"] or not st.session_state["user"]:
        session_uid = st.query_params.get("session_uid")
        if session_uid:
            try:
                db = get_db()
                user = db.get_user_by_id(session_uid)
                if user:
                    st.session_state["user"] = user
                    st.session_state["authenticated"] = True
            except Exception as e:
                print(f"Error recuperando sesión persistente: {e}")

def login_user(username: str, password: str) -> bool:
    db = get_db()
    user = db.get_user_by_username(username)
    if user and db.verify_password(password, user["password_hash"]):
        st.session_state["user"] = user
        st.session_state["authenticated"] = True
        try:
            st.query_params["session_uid"] = user["id"]
        except Exception:
            pass
        return True
    return False

def logout_user():
    st.session_state["user"] = None
    st.session_state["authenticated"] = False
    try:
        if "session_uid" in st.query_params:
            del st.query_params["session_uid"]
    except Exception:
        pass
    st.rerun()

def get_current_user():
    return st.session_state.get("user")

def is_authenticated():
    return st.session_state.get("authenticated", False)

def has_role(allowed_roles: list) -> bool:
    user = get_current_user()
    if not user:
        return False
    return user.get("role") in allowed_roles
