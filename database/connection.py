import os
import json
import sqlite3
import uuid
from datetime import datetime
from types import SimpleNamespace
from typing import Dict, Any, List, Optional
import bcrypt
import requests

from modules.validators import normalize_patente

# Intentar importar Supabase
try:
    from supabase import create_client, Client
    SUPABASE_AVAILABLE = True
except ImportError:
    SUPABASE_AVAILABLE = False
    Client = Any


class _RestSupabaseQuery:
    """Adaptador PostgREST ligero vía `requests` compatible con claves sb_secret_, sb_publishable_ y JWT."""

    def __init__(self, base_url: str, headers: dict, table_name: str):
        self._url = f"{base_url.rstrip('/')}/rest/v1/{table_name}"
        self._headers = dict(headers)
        self._method = "GET"
        self._params: list[tuple[str, str]] = []
        self._payload = None

    def select(self, columns: str = "*"):
        self._method = "GET"
        self._params.append(("select", columns))
        return self

    def insert(self, data: Any):
        self._method = "POST"
        self._payload = data
        self._headers["Prefer"] = "return=representation"
        return self

    def upsert(self, data: Any):
        self._method = "POST"
        self._payload = data
        self._headers["Prefer"] = "resolution=merge-duplicates,return=representation"
        return self

    def update(self, data: Any):
        self._method = "PATCH"
        self._payload = data
        self._headers["Prefer"] = "return=representation"
        return self

    def delete(self):
        self._method = "DELETE"
        self._headers["Prefer"] = "return=representation"
        return self

    def eq(self, column: str, value: Any):
        self._params.append((column, f"eq.{value}"))
        return self

    def or_(self, expr: str):
        self._params.append(("or", f"({expr})"))
        return self

    def order(self, column: str, desc: bool = False):
        dir_str = "desc" if desc else "asc"
        existing = [v for k, v in self._params if k == "order"]
        new_clause = f"{column}.{dir_str}"
        if existing:
            self._params = [(k, v) for k, v in self._params if k != "order"]
            new_clause = f"{existing[0]},{new_clause}"
        self._params.append(("order", new_clause))
        return self

    def limit(self, count: int):
        self._params.append(("limit", str(int(count))))
        return self

    def execute(self):
        resp = requests.request(
            method=self._method,
            url=self._url,
            headers=self._headers,
            params=self._params,
            json=self._payload,
            timeout=12,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"PostgREST HTTP {resp.status_code}: {resp.text[:250]}")
        data = resp.json() if resp.text.strip() else []
        return SimpleNamespace(data=data)


class _RestSupabaseClient:
    """Cliente PostgREST mínimo para mantener conectividad Supabase sin depender de versión de supabase-py."""

    def __init__(self, url: str, key: str):
        self.base_url = url.rstrip("/")
        self.headers = {
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }

    def table(self, name: str) -> _RestSupabaseQuery:
        return _RestSupabaseQuery(self.base_url, self.headers, name)

DB_FILE = os.path.join(os.path.dirname(__file__), "sullair_local.db")
SCHEMA_FILE = os.path.join(os.path.dirname(__file__), "schema.sql")

# Configuración oficial de Supabase
DEFAULT_SUPABASE_URL = "https://kgdbgjuezooecsobfwfy.supabase.co"
DEFAULT_SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImtnZGJnanVlem9vZWNzb2Jmd2Z5Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3ODU3NjE2NjAsImV4cCI6MjEwMTMzNzY2MH0.sBop0Ktko7uH6phKvZ6P141wNYdbytyHeYl1t7OutCE"


class DatabaseManager:
    def __init__(self, supabase_url: Optional[str] = None, supabase_key: Optional[str] = None):
        url = supabase_url
        key = supabase_key

        def _pick_secret_key(mapping) -> Optional[str]:
            for candidate in (
                "SUPABASE_SECRET_KEY",
                "SUPABASE_SERVICE_KEY",
                "SUPABASE_KEY",
                "SUPABASE_PUBLISHABLE_KEY",
                "SUPABASE_ANON_KEY",
                "secret_key",
                "key",
                "publishable_key",
            ):
                val = mapping.get(candidate) if hasattr(mapping, "get") else None
                if val and str(val).strip():
                    return str(val).strip()
            return None

        if not url or not key:
            try:
                import streamlit as st
                if hasattr(st, "secrets"):
                    if "supabase" in st.secrets:
                        sec = st.secrets["supabase"]
                        url = url or sec.get("url") or sec.get("SUPABASE_URL")
                        key = key or _pick_secret_key(sec)
                    url = url or st.secrets.get("SUPABASE_URL")
                    key = key or _pick_secret_key(st.secrets)
            except Exception:
                pass

        url = url or os.environ.get("SUPABASE_URL")
        key = key or _pick_secret_key(os.environ)

        self.supabase_url = str(url).strip() if url else DEFAULT_SUPABASE_URL
        self.supabase_key = str(key).strip() if key else DEFAULT_SUPABASE_KEY
        self.supabase_client: Optional[Any] = None
        self.use_supabase = False
        self.connection_backend = "sqlite-fallback"
        self.last_supabase_error: Optional[str] = None
        
        self._init_sqlite()
        self._try_init_supabase()
        try:
            self._seed_default_data()
        except Exception as e:
            print(f"Aviso seed default data: {e}")

    def _init_sqlite(self):
        """Inicializa la base de datos local SQLite con el esquema definido."""
        try:
            os.makedirs(os.path.dirname(DB_FILE), exist_ok=True)
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            cursor.executescript("""
                CREATE TABLE IF NOT EXISTS sullair_vehicles (
                    id TEXT PRIMARY KEY,
                    interno TEXT NOT NULL,
                    patente TEXT UNIQUE NOT NULL,
                    marca TEXT NOT NULL,
                    modelo TEXT NOT NULL,
                    km_actual INTEGER DEFAULT 0,
                    vtv_vencimiento TEXT,
                    seguro_vencimiento TEXT,
                    seguro_poliza TEXT,
                    tarjeta_verde BOOLEAN DEFAULT 1,
                    manual BOOLEAN DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS sullair_users (
                    id TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'comercial',
                    password_hash TEXT NOT NULL,
                    assigned_vehicle_id TEXT,
                    signature_png TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS sullair_inspections (
                    id TEXT PRIMARY KEY,
                    fecha TEXT NOT NULL,
                    mes_periodo TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    user_name TEXT NOT NULL,
                    vehicle_id TEXT,
                    interno TEXT NOT NULL,
                    patente TEXT NOT NULL,
                    marca TEXT NOT NULL,
                    modelo TEXT NOT NULL,
                    km INTEGER NOT NULL DEFAULT 0,
                    tarjeta_verde_si_no TEXT DEFAULT 'SI',
                    manual_si_no TEXT DEFAULT 'SI',
                    vtv_si_no TEXT DEFAULT 'SI',
                    vtv_vencimiento TEXT,
                    seguro_si_no TEXT DEFAULT 'SI',
                    seguro_vencimiento TEXT,
                    observaciones TEXT,
                    realizo_nombre TEXT,
                    realizo_firma_png TEXT,
                    responsable_sitio_nombre TEXT,
                    responsable_sitio_firma_png TEXT,
                    status TEXT DEFAULT 'pendiente_revision',
                    nc_count INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS sullair_inspection_items (
                    id TEXT PRIMARY KEY,
                    inspection_id TEXT NOT NULL,
                    section TEXT NOT NULL,
                    item_name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'C',
                    has_photo BOOLEAN DEFAULT 0,
                    observation TEXT,
                    FOREIGN KEY (inspection_id) REFERENCES sullair_inspections(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS sullair_inspection_photos (
                    id TEXT PRIMARY KEY,
                    inspection_id TEXT NOT NULL,
                    item_name TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    image_base64 TEXT NOT NULL,
                    caption TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (inspection_id) REFERENCES sullair_inspections(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS sullair_quick_reports (
                    id TEXT PRIMARY KEY,
                    fecha TEXT NOT NULL,
                    fecha_hora TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    user_name TEXT NOT NULL,
                    vehicle_id TEXT,
                    interno TEXT NOT NULL,
                    patente TEXT NOT NULL,
                    marca TEXT NOT NULL,
                    modelo TEXT NOT NULL,
                    km INTEGER NOT NULL DEFAULT 0,
                    tipo TEXT NOT NULL DEFAULT 'correctivo',
                    categoria TEXT NOT NULL,
                    descripcion TEXT NOT NULL,
                    fotos_json TEXT DEFAULT '[]',
                    firma_png TEXT,
                    status TEXT DEFAULT 'pendiente',
                    resolucion_notas TEXT,
                    resolucion_fecha TEXT,
                    resolucion_user TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS sullair_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            conn.commit()
            conn.close()
        except Exception as e:
            print(f"Aviso init sqlite: {e}")

    def _try_init_supabase(self):
        """Prueba la conexión a Supabase (SDK oficial y fallback REST) verificando tablas sullair_*."""
        if not (self.supabase_url and self.supabase_key):
            self.last_supabase_error = "Falta SUPABASE_URL o SUPABASE_KEY en Secrets."
            return

        sdk_err = None
        if SUPABASE_AVAILABLE:
            try:
                client = create_client(self.supabase_url, self.supabase_key)
                client.table("sullair_users").select("id").limit(1).execute()
                self.supabase_client = client
                self.use_supabase = True
                self.connection_backend = "supabase-py"
                self.last_supabase_error = None
                print("Conectado exitosamente a Supabase (SDK) con tablas sullair_*.")
                return
            except Exception as e:
                sdk_err = str(e)

        # Fallback directo por REST API (soporta sb_secret_, sb_publishable_ y JWT aunque supabase-py falle)
        try:
            rest_client = _RestSupabaseClient(self.supabase_url, self.supabase_key)
            rest_client.table("sullair_users").select("id").limit(1).execute()
            self.supabase_client = rest_client
            self.use_supabase = True
            self.connection_backend = "supabase-rest"
            self.last_supabase_error = None
            print("Conectado exitosamente a Supabase (REST API) con tablas sullair_*.")
        except Exception as rest_e:
            self.last_supabase_error = f"SDK: {sdk_err or 'N/A'} | REST: {rest_e}"
            print(f"Aviso Supabase: {self.last_supabase_error}. Utilizando SQLite local.")
            self.use_supabase = False
            self.connection_backend = "sqlite-fallback"

    def _hash_password(self, password: str) -> str:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    def verify_password(self, password: str, hashed: str) -> bool:
        try:
            return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
        except Exception:
            return password == hashed

    def _seed_default_data(self):
        """Asegura únicamente las cuentas oficiales iniciales requeridas (clean slate)."""
        # 1. Limpiar usuarios mock/demo antiguos de SQLite
        try:
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            cursor.execute("DELETE FROM sullair_users WHERE email IN ('comercial@sullair.com.ar', 'cass@sullair.com.ar', 'flota@sullair.com.ar', 'admin@sullair.com.ar', 'test@sullair.com.ar')")
            conn.commit()
            conn.close()
        except Exception:
            pass

        # 2. Cuentas principales requeridas (autenticación real vía SullApps SSO):
        seed_pwd = os.environ.get("SEGUCHECK_SEED_PASSWORD") or uuid.uuid4().hex
        user_seeds = [
            ("fcendra@sullair.com.ar", "Federico Cendra", "admin", seed_pwd, None),
            ("ltoto@sullair.com.ar", "Lourdes Toto", "gestor_cass", seed_pwd, None),
            ("inspector@sullair.com.ar", "Inspector Genérico (Turno)", "inspector_generico", seed_pwd, None),
        ]

        for email, name, role, pwd, veh_id in user_seeds:
            existing = self.get_user_by_email(email)
            if not existing:
                self.create_user(email=email, name=name, role=role, password=pwd, assigned_vehicle_id=veh_id)
            else:
                if existing.get("role") != role or existing.get("name") != name:
                    self.update_user(existing["id"], {"name": name, "role": role})

    # --- USUARIOS ---
    def get_user_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        """Busca un usuario por su nombre de usuario (ej: 'fcendra', 'ltoto') o por correo."""
        if not username:
            return None
        clean_user = username.strip().lower()
        if "@" in clean_user:
            clean_user = clean_user.split("@")[0]
        
        email_pattern = f"{clean_user}@sullair.com.ar"
        
        # 1. Intentar en Supabase
        if self.use_supabase and self.supabase_client:
            try:
                res = self.supabase_client.table("sullair_users").select("*").or_(f"email.eq.{email_pattern},email.ilike.{clean_user}@%").execute()
                if res.data and len(res.data) > 0:
                    return res.data[0]
            except Exception as e:
                print(f"Supabase get_user_by_username fallback: {e}")

        # 2. Fallback local SQLite
        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM sullair_users WHERE LOWER(email) = ? OR LOWER(email) LIKE ?", (email_pattern, f"{clean_user}@%"))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    def get_user_by_email(self, identifier: str) -> Optional[Dict[str, Any]]:
        """Busca un usuario por correo electrónico exacto o por nombre de usuario."""
        return self.get_user_by_username(identifier)

    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        if self.use_supabase and self.supabase_client:
            try:
                res = self.supabase_client.table("sullair_users").select("*").eq("id", user_id).execute()
                if res.data and len(res.data) > 0:
                    return res.data[0]
            except Exception as e:
                print(f"Supabase get_user_by_id fallback: {e}")

        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM sullair_users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    def get_all_users(self) -> List[Dict[str, Any]]:
        if self.use_supabase and self.supabase_client:
            try:
                res = self.supabase_client.table("sullair_users").select("*").order("name").execute()
                if res.data:
                    return res.data
            except Exception as e:
                print(f"Supabase get_all_users fallback: {e}")

        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM sullair_users ORDER BY name ASC")
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def create_user(self, email: str, name: str, role: str, password: str, assigned_vehicle_id: Optional[str] = None) -> str:
        user_id = str(uuid.uuid4())
        pwd_hash = self._hash_password(password)
        clean_email = email.strip().lower()
        clean_name = name.strip()

        # Guardar en Supabase
        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_users").insert({
                    "id": user_id,
                    "email": clean_email,
                    "name": clean_name,
                    "role": role,
                    "password_hash": pwd_hash,
                    "assigned_vehicle_id": assigned_vehicle_id
                }).execute()
            except Exception as e:
                print(f"Supabase create_user error: {e}")

        # Guardar en SQLite local
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO sullair_users (id, email, name, role, password_hash, assigned_vehicle_id)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (user_id, clean_email, clean_name, role, pwd_hash, assigned_vehicle_id))
        conn.commit()
        conn.close()
        return user_id

    def update_user(self, user_id: str, data: Dict[str, Any]) -> bool:
        update_payload = {}
        fields = []
        values = []
        for k, v in data.items():
            if k == "password" and v:
                h = self._hash_password(v)
                update_payload["password_hash"] = h
                fields.append("password_hash = ?")
                values.append(h)
            elif k in ["name", "email", "role", "assigned_vehicle_id", "signature_png"]:
                update_payload[k] = v
                fields.append(f"{k} = ?")
                values.append(v)
        if not update_payload:
            return False

        # Actualizar en Supabase
        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_users").update(update_payload).eq("id", user_id).execute()
            except Exception as e:
                print(f"Supabase update_user error: {e}")

        # Actualizar en SQLite
        values.append(user_id)
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute(f"UPDATE sullair_users SET {', '.join(fields)} WHERE id = ?", values)
        conn.commit()
        conn.close()
        return True

    def delete_user(self, user_id: str) -> bool:
        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_users").delete().eq("id", user_id).execute()
            except Exception as e:
                print(f"Supabase delete_user error: {e}")

        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM sullair_users WHERE id = ?", (user_id,))
        conn.commit()
        conn.close()
        return True

    # --- VEHÍCULOS ---
    def get_vehicles(self) -> List[Dict[str, Any]]:
        if self.use_supabase and self.supabase_client:
            try:
                res = self.supabase_client.table("sullair_vehicles").select("*").order("interno").execute()
                if res.data and len(res.data) > 0:
                    return res.data
            except Exception as e:
                print(f"Supabase get_vehicles fallback: {e}")

        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM sullair_vehicles ORDER BY interno ASC")
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def get_vehicle_by_id(self, vehicle_id: str) -> Optional[Dict[str, Any]]:
        if self.use_supabase and self.supabase_client:
            try:
                res = self.supabase_client.table("sullair_vehicles").select("*").eq("id", vehicle_id).execute()
                if res.data and len(res.data) > 0:
                    return res.data[0]
            except Exception as e:
                print(f"Supabase get_vehicle_by_id fallback: {e}")

        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM sullair_vehicles WHERE id = ?", (vehicle_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    def get_vehicle_by_patente(self, patente: str) -> Optional[Dict[str, Any]]:
        clean_pat = normalize_patente(patente)
        if not clean_pat:
            return None

        # 1. Supabase
        if self.use_supabase and self.supabase_client:
            try:
                res = self.supabase_client.table("sullair_vehicles").select("*").or_(f"patente.eq.{clean_pat},patente.ilike.%{clean_pat}%").execute()
                if res.data and len(res.data) > 0:
                    for v in res.data:
                        if normalize_patente(v.get("patente", "")) == clean_pat:
                            return v
            except Exception as e:
                print(f"Supabase get_vehicle_by_patente fallback: {e}")

        # 2. SQLite local
        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM sullair_vehicles")
        rows = cursor.fetchall()
        conn.close()
        for r in rows:
            if normalize_patente(r["patente"]) == clean_pat:
                return dict(r)
        return None

    def create_vehicle(self, data: Dict[str, Any]) -> str:
        clean_patente = normalize_patente(data.get("patente", ""))
        clean_interno = data.get("interno", "").strip()
        clean_marca = data.get("marca", "").strip()
        clean_modelo = data.get("modelo", "").strip()
        km_val = int(data.get("km_actual", 0))
        vtv_val = data.get("vtv_vencimiento", "")
        seg_val = data.get("seguro_vencimiento", "")
        poliza_val = data.get("seguro_poliza", "")
        tarjeta_v = True if data.get("tarjeta_verde", True) else False
        manual_v = True if data.get("manual", True) else False

        # Verificar si la unidad ya existe por patente normalizada para evitar duplicados
        existing = self.get_vehicle_by_patente(clean_patente)
        if existing:
            self.update_vehicle(existing["id"], {
                "interno": clean_interno or existing["interno"],
                "marca": clean_marca or existing["marca"],
                "modelo": clean_modelo or existing.get("modelo", ""),
                "km_actual": max(km_val, int(existing.get("km_actual") or 0)),
                "vtv_vencimiento": vtv_val or existing.get("vtv_vencimiento", ""),
                "seguro_vencimiento": seg_val or existing.get("seguro_vencimiento", ""),
                "seguro_poliza": poliza_val or existing.get("seguro_poliza", "")
            })
            return existing["id"]

        v_id = str(uuid.uuid4())

        # Guardar en Supabase
        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_vehicles").insert({
                    "id": v_id,
                    "interno": clean_interno,
                    "patente": clean_patente,
                    "marca": clean_marca,
                    "modelo": clean_modelo,
                    "km_actual": km_val,
                    "vtv_vencimiento": vtv_val,
                    "seguro_vencimiento": seg_val,
                    "seguro_poliza": poliza_val,
                    "tarjeta_verde": tarjeta_v,
                    "manual": manual_v
                }).execute()
            except Exception as e:
                print(f"Supabase create_vehicle error: {e}")

        # Guardar en SQLite local
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO sullair_vehicles (id, interno, patente, marca, modelo, km_actual, vtv_vencimiento, seguro_vencimiento, seguro_poliza, tarjeta_verde, manual)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (v_id, clean_interno, clean_patente, clean_marca, clean_modelo, km_val, vtv_val, seg_val, poliza_val, 1 if tarjeta_v else 0, 1 if manual_v else 0))
        conn.commit()
        conn.close()
        return v_id

    def bulk_create_vehicles(self, vehicles_data: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Inserta o actualiza un lote de vehículos (ej: provenientes de archivo Excel).
        Retorna estadísticas de procesamiento.
        """
        created = 0
        updated = 0
        errors = []

        for row in vehicles_data:
            try:
                patente_raw = row.get("patente", "")
                clean_pat = normalize_patente(patente_raw)
                if not clean_pat:
                    errors.append(f"Fila omitida: patente vacía o inválida ({row})")
                    continue

                existing = self.get_vehicle_by_patente(clean_pat)
                v_payload = {
                    "interno": str(row.get("interno", "")).strip(),
                    "patente": clean_pat,
                    "marca": str(row.get("marca", "")).strip(),
                    "modelo": str(row.get("modelo", "")).strip(),
                    "km_actual": int(row.get("km_actual") or 0),
                    "vtv_vencimiento": str(row.get("vtv_vencimiento", "")).strip(),
                    "seguro_vencimiento": str(row.get("seguro_vencimiento", "")).strip(),
                    "seguro_poliza": str(row.get("seguro_poliza", "")).strip(),
                    "tarjeta_verde": True if row.get("tarjeta_verde", True) else False,
                    "manual": True if row.get("manual", True) else False
                }

                if existing:
                    self.update_vehicle(existing["id"], v_payload)
                    updated += 1
                else:
                    self.create_vehicle(v_payload)
                    created += 1
            except Exception as e:
                errors.append(f"Error procesando {row.get('patente', 'desconocido')}: {e}")

        return {
            "created": created,
            "updated": updated,
            "total_processed": created + updated,
            "errors": errors
        }

    def update_vehicle(self, vehicle_id: str, data: Dict[str, Any]) -> bool:
        update_payload = {}
        fields = []
        values = []
        for k in ["interno", "patente", "marca", "modelo", "km_actual", "vtv_vencimiento", "seguro_vencimiento", "seguro_poliza", "tarjeta_verde", "manual"]:
            if k in data:
                val = data[k]
                if k == "patente":
                    val = normalize_patente(str(val))
                if k in ["tarjeta_verde", "manual"]:
                    val_bool = bool(val)
                    val_int = 1 if val else 0
                    update_payload[k] = val_bool
                    fields.append(f"{k} = ?")
                    values.append(val_int)
                elif k == "km_actual":
                    v_km = int(val or 0)
                    update_payload[k] = v_km
                    fields.append(f"{k} = ?")
                    values.append(v_km)
                else:
                    update_payload[k] = str(val).strip() if isinstance(val, str) else val
                    fields.append(f"{k} = ?")
                    values.append(update_payload[k])
        if not update_payload:
            return False

        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_vehicles").update(update_payload).eq("id", vehicle_id).execute()
            except Exception as e:
                print(f"Supabase update_vehicle error: {e}")

        values.append(vehicle_id)
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute(f"UPDATE sullair_vehicles SET {', '.join(fields)} WHERE id = ?", values)
        conn.commit()
        conn.close()
        return True

    def delete_vehicle(self, vehicle_id: str) -> bool:
        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_vehicles").delete().eq("id", vehicle_id).execute()
            except Exception as e:
                print(f"Supabase delete_vehicle error: {e}")

        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM sullair_vehicles WHERE id = ?", (vehicle_id,))
        conn.commit()
        conn.close()
        return True

    # --- INSPECCIONES ---
    def save_inspection(self, data: Dict[str, Any], items: List[Dict[str, Any]], photos: List[Dict[str, Any]] = None) -> str:
        insp_id = str(uuid.uuid4())
        nc_count = sum(1 for it in items if it.get("status") == "NC")
        status = "observado" if nc_count > 0 else "pendiente_revision"

        from modules.time_utils import now_arg
        ahora_arg = now_arg()

        insp_record = {
            "id": insp_id,
            "fecha": data.get("fecha", ahora_arg.strftime("%Y-%m-%d")),
            "mes_periodo": data.get("mes_periodo", ahora_arg.strftime("%Y-%m")),
            "user_id": data.get("user_id", ""),
            "user_name": data.get("user_name", ""),
            "vehicle_id": data.get("vehicle_id", ""),
            "interno": data.get("interno", ""),
            "patente": data.get("patente", ""),
            "marca": data.get("marca", ""),
            "modelo": data.get("modelo", ""),
            "km": int(data.get("km", 0)),
            "tarjeta_verde_si_no": data.get("tarjeta_verde_si_no", "SI"),
            "manual_si_no": data.get("manual_si_no", "SI"),
            "vtv_si_no": data.get("vtv_si_no", "SI"),
            "vtv_vencimiento": data.get("vtv_vencimiento", ""),
            "seguro_si_no": data.get("seguro_si_no", "SI"),
            "seguro_vencimiento": data.get("seguro_vencimiento", ""),
            "observaciones": data.get("observaciones", ""),
            "realizo_nombre": data.get("realizo_nombre", ""),
            "realizo_firma_png": data.get("realizo_firma_png", ""),
            "responsable_sitio_nombre": data.get("responsable_sitio_nombre", ""),
            "responsable_sitio_firma_png": data.get("responsable_sitio_firma_png", ""),
            "status": status,
            "nc_count": nc_count
        }

        items_records = []
        for it in items:
            items_records.append({
                "id": str(uuid.uuid4()),
                "inspection_id": insp_id,
                "section": it.get("section", ""),
                "item_name": it.get("item_name", ""),
                "status": it.get("status", "C"),
                "has_photo": bool(it.get("has_photo")),
                "observation": it.get("observation", "")
            })

        photos_records = []
        photos_records_supabase = []
        if photos:
            for p in photos:
                p_id = str(uuid.uuid4())
                base_photo = {
                    "id": p_id,
                    "inspection_id": insp_id,
                    "item_name": p.get("item_name", ""),
                    "file_name": p.get("file_name", ""),
                    "image_base64": p.get("image_base64", ""),
                }
                # En Supabase la tabla sullair_inspection_photos tiene 5 columnas (sin 'caption')
                photos_records_supabase.append(base_photo)
                photos_records.append({
                    **base_photo,
                    "caption": p.get("caption", ""),
                })

        self.last_photo_save_error = ""
        self.last_photos_saved_cloud = 0

        # 1. Guardar en Supabase (bloques independientes para que un error parcial no aborte el resto)
        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_inspections").insert(insp_record).execute()
            except Exception as e:
                print(f"Supabase save_inspection (header) error: {e}")

            if items_records:
                try:
                    self.supabase_client.table("sullair_inspection_items").insert(items_records).execute()
                except Exception as e:
                    print(f"Supabase save_inspection (items) error: {e}")

            if photos_records_supabase:
                try:
                    self.supabase_client.table("sullair_inspection_photos").insert(photos_records_supabase).execute()
                    self.last_photos_saved_cloud = len(photos_records_supabase)
                except Exception as e_batch:
                    print(f"Supabase save_inspection (photos batch) fallback foto por foto: {e_batch}")
                    errores_fotos = []
                    for p_rec in photos_records_supabase:
                        try:
                            self.supabase_client.table("sullair_inspection_photos").insert(p_rec).execute()
                            self.last_photos_saved_cloud += 1
                        except Exception as e_one:
                            errores_fotos.append(str(e_one))
                    if errores_fotos:
                        self.last_photo_save_error = "; ".join(errores_fotos[:2])

            if data.get("vehicle_id") and data.get("km"):
                try:
                    self.supabase_client.table("sullair_vehicles").update({"km_actual": int(data["km"])}).eq("id", data["vehicle_id"]).execute()
                except Exception as e:
                    print(f"Supabase update km error: {e}")

        # 2. Guardar en SQLite local
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO sullair_inspections (
                id, fecha, mes_periodo, user_id, user_name, vehicle_id,
                interno, patente, marca, modelo, km,
                tarjeta_verde_si_no, manual_si_no, vtv_si_no, vtv_vencimiento,
                seguro_si_no, seguro_vencimiento, observaciones,
                realizo_nombre, realizo_firma_png, responsable_sitio_nombre,
                responsable_sitio_firma_png, status, nc_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, tuple(insp_record.values()))

        for it in items_records:
            cursor.execute("""
                INSERT INTO sullair_inspection_items (id, inspection_id, section, item_name, status, has_photo, observation)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (it["id"], it["inspection_id"], it["section"], it["item_name"], it["status"], 1 if it["has_photo"] else 0, it["observation"]))

        for p in photos_records:
            cursor.execute("""
                INSERT INTO sullair_inspection_photos (id, inspection_id, item_name, file_name, image_base64, caption)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (p["id"], p["inspection_id"], p["item_name"], p["file_name"], p["image_base64"], p["caption"]))

        if data.get("vehicle_id") and data.get("km"):
            cursor.execute("UPDATE sullair_vehicles SET km_actual = ? WHERE id = ?", (int(data["km"]), data["vehicle_id"]))

        conn.commit()
        conn.close()
        return insp_id

    def get_inspections(self, user_id: Optional[str] = None, mes_periodo: Optional[str] = None, search: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.use_supabase and self.supabase_client:
            try:
                query = self.supabase_client.table("sullair_inspections").select("*")
                if user_id:
                    query = query.eq("user_id", user_id)
                if mes_periodo:
                    query = query.eq("mes_periodo", mes_periodo)
                if search:
                    query = query.or_(f"patente.ilike.%{search}%,interno.ilike.%{search}%,user_name.ilike.%{search}%")
                res = query.order("fecha", desc=True).order("created_at", desc=True).execute()
                if res.data is not None:
                    return res.data
            except Exception as e:
                print(f"Supabase get_inspections fallback: {e}")

        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        query = "SELECT * FROM sullair_inspections WHERE 1=1"
        params = []
        if user_id:
            query += " AND user_id = ?"
            params.append(user_id)
        if mes_periodo:
            query += " AND mes_periodo = ?"
            params.append(mes_periodo)
        if search:
            query += " AND (patente LIKE ? OR interno LIKE ? OR user_name LIKE ?)"
            s_param = f"%{search}%"
            params.extend([s_param, s_param, s_param])
            
        query += " ORDER BY fecha DESC, created_at DESC"
        cursor.execute(query, params)
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def get_inspection_by_id(self, inspection_id: str) -> Optional[Dict[str, Any]]:
        if self.use_supabase and self.supabase_client:
            try:
                res = self.supabase_client.table("sullair_inspections").select("*").eq("id", inspection_id).execute()
                if res.data and len(res.data) > 0:
                    return res.data[0]
            except Exception as e:
                print(f"Supabase get_inspection_by_id fallback: {e}")

        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM sullair_inspections WHERE id = ?", (inspection_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    def get_inspection_items(self, inspection_id: str) -> List[Dict[str, Any]]:
        if self.use_supabase and self.supabase_client:
            try:
                res = self.supabase_client.table("sullair_inspection_items").select("*").eq("inspection_id", inspection_id).execute()
                if res.data:
                    return res.data
            except Exception as e:
                print(f"Supabase get_inspection_items fallback: {e}")

        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM sullair_inspection_items WHERE inspection_id = ?", (inspection_id,))
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def get_inspection_photos(self, inspection_id: str) -> List[Dict[str, Any]]:
        if self.use_supabase and self.supabase_client:
            try:
                res = self.supabase_client.table("sullair_inspection_photos").select("*").eq("inspection_id", inspection_id).execute()
                if res.data:
                    return res.data
            except Exception as e:
                print(f"Supabase get_inspection_photos fallback: {e}")

        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM sullair_inspection_photos WHERE inspection_id = ?", (inspection_id,))
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def sign_as_responsible(self, inspection_id: str, responsible_name: str, signature_png: str) -> bool:
        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_inspections").update({
                    "responsable_sitio_nombre": responsible_name,
                    "responsable_sitio_firma_png": signature_png,
                    "status": "aprobado"
                }).eq("id", inspection_id).execute()
            except Exception as e:
                print(f"Supabase sign_as_responsible error: {e}")

        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE sullair_inspections
            SET responsable_sitio_nombre = ?, responsable_sitio_firma_png = ?, status = 'aprobado'
            WHERE id = ?
        """, (responsible_name, signature_png, inspection_id))
        conn.commit()
        conn.close()
        return True

    # --- REPORTES RÁPIDOS Y DESVÍOS (Preventivos y Correctivos) ---
    def save_quick_report(self, data: Dict[str, Any], photos: List[Dict[str, Any]] = None) -> str:
        report_id = str(uuid.uuid4())
        now = datetime.now()
        clean_pat = normalize_patente(data.get("patente", ""))
        fotos_json_str = json.dumps(photos or [])

        report_record = {
            "id": report_id,
            "fecha": data.get("fecha", now.strftime("%Y-%m-%d")),
            "fecha_hora": data.get("fecha_hora", now.strftime("%Y-%m-%d %H:%M:%S")),
            "user_id": data.get("user_id", ""),
            "user_name": data.get("user_name", ""),
            "vehicle_id": data.get("vehicle_id", ""),
            "interno": data.get("interno", "").strip(),
            "patente": clean_pat,
            "marca": data.get("marca", "").strip(),
            "modelo": data.get("modelo", "").strip(),
            "km": int(data.get("km", 0)),
            "tipo": data.get("tipo", "correctivo").lower(),
            "categoria": data.get("categoria", "General").strip(),
            "descripcion": data.get("descripcion", "").strip(),
            "fotos_json": fotos_json_str,
            "firma_png": data.get("firma_png", ""),
            "status": data.get("status", "pendiente"),
            "resolucion_notas": "",
            "resolucion_fecha": "",
            "resolucion_user": ""
        }

        # 1. Supabase
        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_quick_reports").insert(report_record).execute()
                if data.get("vehicle_id") and data.get("km"):
                    self.supabase_client.table("sullair_vehicles").update({"km_actual": int(data["km"])}).eq("id", data["vehicle_id"]).execute()
            except Exception as e:
                print(f"Supabase save_quick_report error: {e}")

        # 2. SQLite local
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO sullair_quick_reports (
                id, fecha, fecha_hora, user_id, user_name, vehicle_id,
                interno, patente, marca, modelo, km, tipo, categoria,
                descripcion, fotos_json, firma_png, status,
                resolucion_notas, resolucion_fecha, resolucion_user
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, tuple(report_record.values()))

        if data.get("vehicle_id") and data.get("km"):
            cursor.execute("UPDATE sullair_vehicles SET km_actual = MAX(km_actual, ?) WHERE id = ?", (int(data["km"]), data["vehicle_id"]))

        conn.commit()
        conn.close()
        return report_id

    def get_quick_reports(
        self,
        user_id: Optional[str] = None,
        vehicle_id: Optional[str] = None,
        tipo: Optional[str] = None,
        status: Optional[str] = None,
        search: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        # 1. Supabase
        if self.use_supabase and self.supabase_client:
            try:
                query = self.supabase_client.table("sullair_quick_reports").select("*")
                if user_id:
                    query = query.eq("user_id", user_id)
                if vehicle_id:
                    query = query.eq("vehicle_id", vehicle_id)
                if tipo:
                    query = query.eq("tipo", tipo)
                if status:
                    query = query.eq("status", status)
                if search:
                    query = query.or_(f"patente.ilike.%{search}%,interno.ilike.%{search}%,user_name.ilike.%{search}%,categoria.ilike.%{search}%,descripcion.ilike.%{search}%")
                res = query.order("fecha_hora", desc=True).order("created_at", desc=True).execute()
                if res.data is not None:
                    # Parsear fotos_json
                    results = []
                    for r in res.data:
                        r_dict = dict(r)
                        if isinstance(r_dict.get("fotos_json"), str):
                            try:
                                r_dict["fotos"] = json.loads(r_dict["fotos_json"])
                            except Exception:
                                r_dict["fotos"] = []
                        else:
                            r_dict["fotos"] = r_dict.get("fotos_json") or []
                        results.append(r_dict)
                    return results
            except Exception as e:
                print(f"Supabase get_quick_reports fallback: {e}")

        # 2. SQLite local
        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        query = "SELECT * FROM sullair_quick_reports WHERE 1=1"
        params = []
        if user_id:
            query += " AND user_id = ?"
            params.append(user_id)
        if vehicle_id:
            query += " AND vehicle_id = ?"
            params.append(vehicle_id)
        if tipo:
            query += " AND tipo = ?"
            params.append(tipo)
        if status:
            query += " AND status = ?"
            params.append(status)
        if search:
            query += " AND (patente LIKE ? OR interno LIKE ? OR user_name LIKE ? OR categoria LIKE ? OR descripcion LIKE ?)"
            s_param = f"%{search}%"
            params.extend([s_param, s_param, s_param, s_param, s_param])

        query += " ORDER BY fecha_hora DESC, created_at DESC"
        cursor.execute(query, params)
        rows = cursor.fetchall()
        conn.close()

        results = []
        for row in rows:
            d = dict(row)
            if isinstance(d.get("fotos_json"), str):
                try:
                    d["fotos"] = json.loads(d["fotos_json"])
                except Exception:
                    d["fotos"] = []
            else:
                d["fotos"] = []
            results.append(d)
        return results

    def get_quick_report_by_id(self, report_id: str) -> Optional[Dict[str, Any]]:
        if self.use_supabase and self.supabase_client:
            try:
                res = self.supabase_client.table("sullair_quick_reports").select("*").eq("id", report_id).execute()
                if res.data and len(res.data) > 0:
                    d = res.data[0]
                    if isinstance(d.get("fotos_json"), str):
                        try:
                            d["fotos"] = json.loads(d["fotos_json"])
                        except Exception:
                            d["fotos"] = []
                    return d
            except Exception as e:
                print(f"Supabase get_quick_report_by_id fallback: {e}")

        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM sullair_quick_reports WHERE id = ?", (report_id,))
        row = cursor.fetchone()
        conn.close()
        if not row:
            return None
        d = dict(row)
        if isinstance(d.get("fotos_json"), str):
            try:
                d["fotos"] = json.loads(d["fotos_json"])
            except Exception:
                d["fotos"] = []
        return d

    def update_quick_report_status(self, report_id: str, status: str, notes: str = "", user_name: str = "") -> bool:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        update_payload = {
            "status": status,
            "resolucion_notas": notes,
            "resolucion_fecha": now_str,
            "resolucion_user": user_name
        }

        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_quick_reports").update(update_payload).eq("id", report_id).execute()
            except Exception as e:
                print(f"Supabase update_quick_report_status error: {e}")

        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE sullair_quick_reports
            SET status = ?, resolucion_notas = ?, resolucion_fecha = ?, resolucion_user = ?
            WHERE id = ?
        """, (status, notes, now_str, user_name, report_id))
        conn.commit()
        conn.close()
        return True

    def delete_quick_report(self, report_id: str) -> bool:
        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_quick_reports").delete().eq("id", report_id).execute()
            except Exception as e:
                print(f"Supabase delete_quick_report error: {e}")

        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM sullair_quick_reports WHERE id = ?", (report_id,))
        conn.commit()
        conn.close()
        return True

    # --- CONFIGURACIONES / SETTINGS & SMTP & DESTINATARIOS ---
    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        if self.use_supabase and self.supabase_client:
            # 1. Intentar sullair_settings si la tabla existe
            try:
                res = self.supabase_client.table("sullair_settings").select("value").eq("key", key).execute()
                if res.data and len(res.data) > 0:
                    return res.data[0]["value"]
            except Exception:
                pass
            # 2. Fallback a taller_config en Supabase
            try:
                res = self.supabase_client.table("taller_config").select("valor_texto").eq("nombre_clave", f"sullair_{key}").execute()
                if res.data and len(res.data) > 0:
                    return res.data[0]["valor_texto"]
            except Exception:
                pass
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM sullair_settings WHERE key = ?", (key,))
        row = cursor.fetchone()
        conn.close()
        return row[0] if row else default

    def set_setting(self, key: str, value: str) -> None:
        if self.use_supabase and self.supabase_client:
            # 1. Intentar sullair_settings
            try:
                self.supabase_client.table("sullair_settings").upsert({"key": key, "value": value}).execute()
            except Exception:
                pass
            # 2. Guardar en taller_config en Supabase para persistencia garantizada en la nube
            try:
                existing = self.supabase_client.table("taller_config").select("id").eq("nombre_clave", f"sullair_{key}").execute()
                if existing.data and len(existing.data) > 0:
                    self.supabase_client.table("taller_config").update({"valor_texto": value}).eq("id", existing.data[0]["id"]).execute()
                else:
                    self.supabase_client.table("taller_config").insert({"nombre_clave": f"sullair_{key}", "valor_texto": value}).execute()
            except Exception as e:
                print(f"Supabase set_setting error: {e}")
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        cursor.execute("INSERT OR REPLACE INTO sullair_settings (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)", (key, value))
        conn.commit()
        conn.close()

    def get_smtp_config(self) -> Dict[str, Any]:
        val = self.get_setting("smtp_config")
        if val:
            try:
                return json.loads(val)
            except Exception:
                pass
        return {}

    def set_smtp_config(self, config: Dict[str, Any]) -> None:
        self.set_setting("smtp_config", json.dumps(config))

    def get_extra_recipients(self) -> List[str]:
        val = self.get_setting("extra_notification_emails")
        if val:
            try:
                emails = json.loads(val)
                if isinstance(emails, list):
                    return [e.strip().lower() for e in emails if e and "@" in e]
            except Exception:
                pass
        return []

    def add_extra_recipient(self, email: str) -> bool:
        clean = email.strip().lower()
        if not clean or "@" not in clean:
            return False
        curr = self.get_extra_recipients()
        if clean not in curr:
            curr.append(clean)
            self.set_setting("extra_notification_emails", json.dumps(curr))
            return True
        return False

    def remove_extra_recipient(self, email: str) -> bool:
        clean = email.strip().lower()
        curr = self.get_extra_recipients()
        if clean in curr:
            curr.remove(clean)
            self.set_setting("extra_notification_emails", json.dumps(curr))
            return True
        return False

    def update_user_password(self, user_id: str, old_password: str, new_password: str) -> tuple[bool, str]:
        user = self.get_user_by_id(user_id)
        if not user:
            return False, "Usuario no encontrado."
        if not self.verify_password(old_password, user.get("password_hash", "")):
            return False, "La contraseña actual no es correcta."
        if not new_password or len(new_password) < 4:
            return False, "La nueva contraseña debe tener al menos 4 caracteres."
        
        self.update_user(user_id, {"password": new_password})
        return True, "Contraseña actualizada exitosamente."

    # --- SUCURSALES PROPIAS Y LISTAS DE ENVÍO DE CORREO POR SUCURSAL ---
    DEFAULT_SUCURSALES = [
        "CABA - Oficina Central (Admin. y Ventas)",
        "CABA - Oficina Central Alquiler (Pedro de Luján)",
        "Panamericana (GBA - Alquileres)",
        "Neuquén y Valle (Alquileres)",
        "Añelo (Neuquén - Alquileres)",
        "Comodoro Rivadavia (Chubut - Alquileres)",
        "Bahía Blanca (Buenos Aires - Alquileres)",
        "Mar del Plata (Buenos Aires - Alquileres)",
        "Olavarría (Buenos Aires - Alquileres)",
        "Córdoba (Alquileres y Ventas)",
        "Mendoza (Maipú - Alquileres)",
        "San Juan (Alquileres)",
        "Salta (Alquileres y Ventas)",
        "Tucumán (Alquileres)",
    ]

    def get_sucursales(self) -> List[str]:
        raw = self.get_setting("sucursales_catalog")
        if raw:
            try:
                lst = json.loads(raw)
                if isinstance(lst, list) and lst:
                    return [str(x).strip() for x in lst if str(x).strip()]
            except Exception:
                pass
        return list(self.DEFAULT_SUCURSALES)

    def set_sucursales(self, sucursales: List[str]) -> None:
        clean = list(dict.fromkeys(str(x).strip() for x in sucursales if str(x).strip()))
        if clean:
            self.set_setting("sucursales_catalog", json.dumps(clean, ensure_ascii=False))

    def _get_branch_assignments(self) -> Dict[str, Dict[str, str]]:
        raw = self.get_setting("branch_assignments")
        if raw:
            try:
                data = json.loads(raw)
                if isinstance(data, dict):
                    return {
                        "users": data.get("users", {}) if isinstance(data.get("users"), dict) else {},
                        "vehicles": data.get("vehicles", {}) if isinstance(data.get("vehicles"), dict) else {},
                    }
            except Exception:
                pass
        return {"users": {}, "vehicles": {}}

    def _save_branch_assignments(self, data: Dict[str, Dict[str, str]]) -> None:
        self.set_setting("branch_assignments", json.dumps(data, ensure_ascii=False))

    def get_user_branch(self, user_obj_or_id: Any) -> str:
        if isinstance(user_obj_or_id, dict):
            if user_obj_or_id.get("sucursal"):
                return str(user_obj_or_id["sucursal"]).strip()
            uid = str(user_obj_or_id.get("id") or user_obj_or_id.get("email") or "").strip()
        else:
            uid = str(user_obj_or_id or "").strip()
        if not uid:
            return ""
        return self._get_branch_assignments()["users"].get(uid, "")

    def set_user_branch(self, user_id: str, sucursal: str) -> None:
        uid = str(user_id or "").strip()
        if not uid:
            return
        data = self._get_branch_assignments()
        if sucursal and sucursal.strip():
            data["users"][uid] = sucursal.strip()
        else:
            data["users"].pop(uid, None)
        self._save_branch_assignments(data)
        # Intentar persistir también en columna sucursal de Supabase si ya fue agregada
        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_users").update({"sucursal": sucursal.strip()}).eq("id", uid).execute()
            except Exception:
                pass

    def get_vehicle_branch(self, vehicle_obj_or_id: Any) -> str:
        if isinstance(vehicle_obj_or_id, dict):
            if vehicle_obj_or_id.get("sucursal"):
                return str(vehicle_obj_or_id["sucursal"]).strip()
            vid = str(vehicle_obj_or_id.get("id") or vehicle_obj_or_id.get("patente") or "").strip()
        else:
            vid = str(vehicle_obj_or_id or "").strip()
        if not vid:
            return ""
        return self._get_branch_assignments()["vehicles"].get(vid, "")

    def set_vehicle_branch(self, vehicle_id: str, sucursal: str) -> None:
        vid = str(vehicle_id or "").strip()
        if not vid:
            return
        data = self._get_branch_assignments()
        if sucursal and sucursal.strip():
            data["vehicles"][vid] = sucursal.strip()
        else:
            data["vehicles"].pop(vid, None)
        self._save_branch_assignments(data)
        if self.use_supabase and self.supabase_client:
            try:
                self.supabase_client.table("sullair_vehicles").update({"sucursal": sucursal.strip()}).eq("id", vid).execute()
            except Exception:
                pass

    def get_mailing_lists(self) -> Dict[str, Any]:
        """Devuelve {'global': [...], 'by_branch': {sucursal: [...]}}."""
        raw = self.get_setting("mailing_lists_config")
        if raw:
            try:
                data = json.loads(raw)
                if isinstance(data, dict):
                    glob = [e.strip().lower() for e in (data.get("global") or []) if e and "@" in e]
                    by_b = {}
                    for b, lst in (data.get("by_branch") or {}).items():
                        if isinstance(lst, list):
                            by_b[str(b).strip()] = list(dict.fromkeys(e.strip().lower() for e in lst if e and "@" in e))
                    return {"global": list(dict.fromkeys(glob)), "by_branch": by_b}
            except Exception:
                pass
        return {"global": [], "by_branch": {}}

    def set_mailing_lists(self, config: Dict[str, Any]) -> None:
        clean_glob = list(dict.fromkeys(e.strip().lower() for e in (config.get("global") or []) if e and "@" in e))
        clean_by_b = {}
        for b, lst in (config.get("by_branch") or {}).items():
            b_clean = str(b).strip()
            if not b_clean:
                continue
            emails_b = list(dict.fromkeys(e.strip().lower() for e in (lst or []) if e and "@" in e))
            if emails_b:
                clean_by_b[b_clean] = emails_b
        self.set_setting("mailing_lists_config", json.dumps({"global": clean_glob, "by_branch": clean_by_b}, ensure_ascii=False))

    def set_branch_mailing_list(self, sucursal: str, emails: List[str]) -> None:
        cfg = self.get_mailing_lists()
        b_clean = str(sucursal or "").strip()
        if not b_clean:
            return
        clean_emails = list(dict.fromkeys(e.strip().lower() for e in emails if e and "@" in e))
        if clean_emails:
            cfg["by_branch"][b_clean] = clean_emails
        else:
            cfg["by_branch"].pop(b_clean, None)
        self.set_mailing_lists(cfg)

    def resolve_recipients_for_branch(
        self,
        sucursal: str = "",
        inspector_email: str = "",
        include_extra_legacy: bool = True,
    ) -> List[str]:
        """
        Resuelve destinatarios de correo respetando:
        1. Lista de la sucursal configurada por CASS/Admin (si existe).
        2. Lista global opcional (copia central) + extra_notification_emails previos.
        3. Fallback retrocompatible: si la sucursal no tiene lista propia, usa los perfiles gestor_cass.
        4. Copia al inspector si tiene email válido.
        """
        cfg = self.get_mailing_lists()
        recips: List[str] = []

        branch_clean = str(sucursal or "").strip()
        branch_emails = cfg["by_branch"].get(branch_clean, []) if branch_clean else []

        if branch_emails:
            recips.extend(branch_emails)
        else:
            # Fallback retrocompatible: perfiles CASS registrados
            cass_users = [u for u in self.get_all_users() if u.get("role") == "gestor_cass" and u.get("email")]
            recips.extend([u["email"] for u in cass_users])

        # Copia global opcional + lista extra previa (nada se rompe)
        recips.extend(cfg.get("global", []))
        if include_extra_legacy:
            recips.extend(self.get_extra_recipients())

        if inspector_email and "@" in inspector_email:
            recips.append(inspector_email)

        return list(dict.fromkeys(r.strip().lower() for r in recips if r and "@" in r))


# Instancia singleton
_db_instance = None

def get_db() -> DatabaseManager:
    global _db_instance
    if _db_instance is None:
        _db_instance = DatabaseManager()
    return _db_instance
