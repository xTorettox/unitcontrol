import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication
from typing import List, Dict, Any, Tuple
import streamlit as st
from database.connection import get_db
from modules.time_utils import format_date_dmy, format_datetime_arg

LAST_EMAIL_ERROR: str = ""

def get_last_email_error() -> str:
    return LAST_EMAIL_ERROR


def get_effective_smtp_config() -> Dict[str, Any]:
    """
    Obtiene la configuración SMTP activa priorizando:
    1. Streamlit Secrets (.streamlit/secrets.toml) si está configurado con credenciales válidas.
    2. Base de datos Supabase / sullair_settings (guardado desde el Panel de Administrador).
    3. Variables de entorno.
    """
    # 1. Intentar st.secrets
    try:
        if hasattr(st, "secrets") and "email" in st.secrets:
            sec = st.secrets["email"]
            if sec.get("smtp_server") and sec.get("smtp_user") and sec.get("smtp_password"):
                return {
                    "smtp_server": str(sec.get("smtp_server", "")).strip(),
                    "smtp_port": int(sec.get("smtp_port", 587)),
                    "smtp_user": str(sec.get("smtp_user", "")).strip(),
                    "smtp_password": str(sec.get("smtp_password", "")),
                    "smtp_from": str(sec.get("smtp_from", sec.get("smtp_user", ""))).strip(),
                    "sender_name": str(sec.get("sender_name", "Sullair Argentina - Flota")).strip(),
                    "use_tls": sec.get("use_tls", True)
                }
    except Exception:
        pass

    # 2. Base de datos
    db = get_db()
    db_config = db.get_smtp_config()
    if db_config and db_config.get("smtp_server") and db_config.get("smtp_user") and db_config.get("smtp_password"):
        return db_config

    # 3. Variables de entorno
    return {
        "smtp_server": os.environ.get("SMTP_SERVER", "").strip(),
        "smtp_port": int(os.environ.get("SMTP_PORT", 587)),
        "smtp_user": os.environ.get("SMTP_USER", "").strip(),
        "smtp_password": os.environ.get("SMTP_PASSWORD", ""),
        "smtp_from": os.environ.get("SMTP_FROM", os.environ.get("SMTP_USER", "")).strip(),
        "sender_name": os.environ.get("SMTP_SENDER_NAME", "Sullair Argentina - Flota").strip(),
        "use_tls": True
    }


def send_test_email(to_email: str, config: Dict[str, Any] = None) -> Tuple[bool, str]:
    """Envía un correo de prueba para validar la configuración SMTP."""
    cfg = config or get_effective_smtp_config()
    server_addr = cfg.get("smtp_server", "").strip()
    port = int(cfg.get("smtp_port") or 587)
    user = cfg.get("smtp_user", "").strip()
    pwd = cfg.get("smtp_password", "")
    from_addr = (cfg.get("smtp_from") or user).strip()
    sender_name = cfg.get("sender_name") or "Sullair Argentina - Flota"
    use_tls = cfg.get("use_tls", True)

    if not server_addr or not user or not pwd:
        return False, "Complete los campos obligatorios de Servidor, Usuario y Contraseña."

    try:
        msg = MIMEMultipart()
        msg["From"] = f"{sender_name} <{from_addr}>"
        msg["To"] = to_email
        msg["Subject"] = "🧪 Prueba de Configuración de Correo - Sullair Flota FSSA 106"
        
        body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; color: #1e293b; padding: 20px;">
            <div style="max-width: 500px; border: 1px solid #86efac; background: #f0fdf4; border-radius: 8px; padding: 20px;">
                <h3 style="color: #166534; margin-top: 0;">✅ Configuración SMTP Exitosa</h3>
                <p>Este es un correo de prueba enviado desde el sistema de <strong>Control de Vehículos Sullair Argentina</strong>.</p>
                <p style="font-size: 0.9rem; color: #374151;">
                    <strong>Servidor:</strong> <code>{server_addr}:{port}</code><br/>
                    <strong>Casilla Emisora:</strong> <code>{from_addr}</code>
                </p>
                <p style="font-size: 0.85rem; color: #15803d; margin-bottom: 0;">
                    La casilla de correos está lista para emitir notificaciones automáticas y reportes FSSA 106.
                </p>
            </div>
        </body>
        </html>
        """
        msg.attach(MIMEText(body, "html"))

        if port == 465:
            server = smtplib.SMTP_SSL(server_addr, port, timeout=12)
        else:
            server = smtplib.SMTP(server_addr, port, timeout=12)
            if use_tls:
                server.starttls()

        server.login(user, pwd)
        server.sendmail(from_addr, [to_email], msg.as_string())
        server.quit()
        return True, f"¡Correo de prueba enviado con éxito a {to_email}!"
    except Exception as e:
        return False, f"Error conectando al servidor SMTP: {str(e)}"


def send_inspection_email_detailed(
    inspection_data: Dict[str, Any],
    pdf_bytes: bytes,
    pdf_filename: str,
    recipient_emails: List[str]
) -> tuple[bool, str]:
    """
    Envía un correo electrónico automático con el resumen de la inspección y el PDF oficial FSSA 106 adjunto.
    Devuelve (exito, mensaje_detalle) para informar claramente en UI si se envió o por qué falló.
    """
    global LAST_EMAIL_ERROR
    LAST_EMAIL_ERROR = ""

    cfg = get_effective_smtp_config()
    smtp_server = cfg.get("smtp_server")
    smtp_port = int(cfg.get("smtp_port", 587))
    smtp_user = cfg.get("smtp_user")
    smtp_password = cfg.get("smtp_password")
    smtp_from = cfg.get("smtp_from") or smtp_user
    use_tls = cfg.get("use_tls", True)

    if not smtp_server or not smtp_user or not smtp_password:
        LAST_EMAIL_ERROR = "Servidor SMTP no configurado (revisá usuario/contraseña en Administración → Configuración de Correo)."
        print(f"[Notificación por Email] {LAST_EMAIL_ERROR}")
        return False, LAST_EMAIL_ERROR

    clean_recipients = [r.strip().lower() for r in recipient_emails if r and "@" in r]
    clean_recipients = list(dict.fromkeys(clean_recipients))

    if not clean_recipients:
        LAST_EMAIL_ERROR = "No se encontraron destinatarios válidos configurados."
        print(f"[Notificación por Email] {LAST_EMAIL_ERROR}")
        return False, LAST_EMAIL_ERROR

    # Datos del remitente: quien generó la inspección
    inspector_name = inspection_data.get("realizo_nombre") or inspection_data.get("user_name") or "Inspector Sullair"
    inspector_email = inspection_data.get("user_email") or smtp_from
    fecha_display = format_date_dmy(inspection_data.get("fecha"))

    try:
        msg = MIMEMultipart()
        # Nombre visible del Inspector + Casilla autenticada en From para compatibilidad total con Office 365
        msg["From"] = f"{inspector_name} <{smtp_from}>"
        msg["Reply-To"] = f"{inspector_name} <{inspector_email}>"
        msg["To"] = ", ".join(clean_recipients)
        
        nc_count = int(inspection_data.get("nc_count", 0))
        status_tag = f"⚠️ CON {nc_count} NO CONFORMIDADES" if nc_count > 0 else "✅ APROBADO SIN FALLAS"
        
        msg["Subject"] = f"[{status_tag}] Control FSSA 106: {inspection_data.get('interno')} ({inspection_data.get('patente')}) - {inspector_name}"

        # Detalle de No Conformidades si existen
        nc_items = inspection_data.get("nc_items", [])
        nc_list_html = ""
        if nc_count > 0 and nc_items:
            nc_rows = ""
            for it in nc_items:
                obs_txt = f" - <em>{it.get('observation')}</em>" if it.get('observation') else ""
                nc_rows += f"<li style='margin-bottom: 5px;'><strong>{it.get('item_name')}</strong>{obs_txt}</li>"
            nc_list_html = f"""
            <div style="background-color: #fee2e2; border-left: 4px solid #ef4444; border-radius: 6px; padding: 12px 16px; margin: 15px 0;">
                <strong style="color: #991b1b; font-size: 0.95rem;">⚠️ Detalle de No Conformidades ({nc_count}):</strong>
                <ul style="margin: 8px 0 0 0; padding-left: 20px; color: #7f1d1d; font-size: 0.9rem;">
                    {nc_rows}
                </ul>
            </div>
            """

        # Cuerpo del correo en HTML institucional
        html_body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; color: #1e293b; line-height: 1.6;">
            <div style="max-width: 600px; margin: 0 auto; border: 1px solid #e2e8f0; border-radius: 8px; overflow: hidden;">
                <div style="background-color: #00853E; padding: 20px; text-align: center; color: #ffffff;">
                    <h2 style="margin: 0;">Sullair Argentina S.A.</h2>
                    <p style="margin: 5px 0 0 0; font-size: 0.95rem;">Control de Vehículos - FSSA 106 Rev. 06</p>
                </div>
                <div style="padding: 24px;">
                    <h3 style="color: #005A2A; margin-top: 0;">Nueva Inspección Mensual Registrada</h3>
                    <p>Se ha cargado un nuevo reporte oficial en el sistema con el siguiente detalle:</p>
                    
                    <table style="width: 100%; border-collapse: collapse; margin: 15px 0;">
                        <tr style="background-color: #f8fafc;">
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Unidad / Interno:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0;">{inspection_data.get('interno')}</td>
                        </tr>
                        <tr>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Patente:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0;">{inspection_data.get('patente')}</td>
                        </tr>
                        <tr style="background-color: #f8fafc;">
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Vehículo:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0;">{inspection_data.get('marca')} {inspection_data.get('modelo')}</td>
                        </tr>
                        <tr>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Kilometraje Actual:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0;">{int(inspection_data.get('km', 0)):,} km</td>
                        </tr>
                        <tr style="background-color: #f8fafc;">
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Inspector:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0;">{inspection_data.get('realizo_nombre', inspection_data.get('user_name'))}</td>
                        </tr>
                        <tr>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Fecha del Control:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0;">{fecha_display}</td>
                        </tr>
                        <tr style="background-color: #f8fafc;">
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Resultado:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; color: {'#dc2626' if nc_count > 0 else '#16a34a'}; font-weight: bold;">
                                {'⚠️ Contiene ' + str(nc_count) + ' No Conformidades' if nc_count > 0 else '✅ Cumple Satisfactoriamente'}
                            </td>
                        </tr>
                    </table>

                    {nc_list_html}

                    {f'<p><strong>Observaciones:</strong> {inspection_data.get("observaciones")}</p>' if inspection_data.get('observaciones') else ''}

                    <div style="background-color: #f0fdf4; border: 1px solid #86efac; border-radius: 8px; padding: 16px; margin: 22px 0; text-align: center;">
                        <p style="margin: 0 0 10px 0; font-size: 0.95rem; color: #166534; font-weight: 600;">
                            Para visualizar el detalle, fotos y estadísticas, ingresar a la app a través del siguiente link:
                        </p>
                        <a href="https://sullapps.fedev.com.ar/apps/segucheck/" target="_blank"
                           style="display: inline-block; background-color: #00853E; color: #ffffff !important; padding: 10px 22px; text-decoration: none !important; font-weight: bold; border-radius: 6px; font-size: 0.95rem; box-shadow: 0 2px 5px rgba(0,0,0,0.15);">
                            🔗 Abrir SeguCheck en SullApps
                        </a>
                        <p style="margin: 8px 0 0 0; font-size: 0.85rem;">
                            <a href="https://sullapps.fedev.com.ar/apps/segucheck/" target="_blank" style="color: #00853E; text-decoration: underline;">https://sullapps.fedev.com.ar/apps/segucheck/</a>
                        </p>
                    </div>

                    <p style="margin-top: 15px; font-size: 0.9rem; color: #64748b;">
                        📄 Se adjunta el documento oficial en formato PDF firmado digitalmente.
                    </p>
                </div>
                <div style="background-color: #f1f5f9; padding: 12px; text-align: center; font-size: 0.8rem; color: #64748b;">
                    Sistema de Gestión de Flota - Sullair Argentina S.A.
                </div>
            </div>
        </body>
        </html>
        """
        msg.attach(MIMEText(html_body, "html"))

        # Adjuntar PDF
        if pdf_bytes:
            part = MIMEApplication(pdf_bytes, Name=pdf_filename)
            part["Content-Disposition"] = f'attachment; filename="{pdf_filename}"'
            msg.attach(part)

        # Enviar vía SMTP
        if smtp_port == 465:
            server = smtplib.SMTP_SSL(smtp_server, smtp_port, timeout=12)
        else:
            server = smtplib.SMTP(smtp_server, smtp_port, timeout=12)
            if use_tls:
                server.starttls()

        server.login(smtp_user, smtp_password)
        server.sendmail(smtp_from, clean_recipients, msg.as_string())
        server.quit()

        print(f"[Notificación por Email] Correo enviado exitosamente a {clean_recipients}")
        return True, f"Enviado a {', '.join(clean_recipients)}"
    except Exception as e:
        LAST_EMAIL_ERROR = str(e)
        print(f"[Notificación por Email] Error enviando correo: {e}")
        return False, LAST_EMAIL_ERROR


def send_inspection_email(
    inspection_data: Dict[str, Any],
    pdf_bytes: bytes,
    pdf_filename: str,
    recipient_emails: List[str]
) -> bool:
    ok, _ = send_inspection_email_detailed(inspection_data, pdf_bytes, pdf_filename, recipient_emails)
    return ok


def send_quick_report_email_detailed(report_data: Dict[str, Any], recipients: List[str]) -> tuple[bool, str]:
    """Envía notificación por correo cuando se carga un Reporte Rápido / Desvío. Devuelve (exito, detalle)."""
    global LAST_EMAIL_ERROR
    LAST_EMAIL_ERROR = ""
    cfg = get_effective_smtp_config()
    smtp_server = cfg.get("smtp_server")
    smtp_port = int(cfg.get("smtp_port") or 587)
    smtp_user = cfg.get("smtp_user")
    smtp_password = cfg.get("smtp_password")
    smtp_from = cfg.get("smtp_from") or smtp_user
    sender_name = cfg.get("sender_name") or "Sullair Argentina - Flota"
    use_tls = cfg.get("use_tls", True)

    if not smtp_server or not smtp_user or not smtp_password:
        LAST_EMAIL_ERROR = "Servidor SMTP no configurado."
        return False, LAST_EMAIL_ERROR

    clean_recipients = [r.strip().lower() for r in recipients if r and "@" in r]
    clean_recipients = list(dict.fromkeys(clean_recipients))
    if not clean_recipients:
        LAST_EMAIL_ERROR = "No hay destinatarios válidos configurados."
        return False, LAST_EMAIL_ERROR

    fecha_hora_display = format_datetime_arg(report_data.get("fecha_hora") or report_data.get("fecha"))

    try:
        msg = MIMEMultipart()
        msg["From"] = f"{sender_name} <{smtp_from}>"
        msg["To"] = ", ".join(clean_recipients)
        
        tipo_str = report_data.get("tipo", "correctivo").upper()
        badge_color = "#dc2626" if "CORRECTIVO" in tipo_str else "#0284c7"
        
        msg["Subject"] = f"⚡ [{tipo_str}] Desvío Vehicular: {report_data.get('interno')} ({report_data.get('patente')}) - {report_data.get('categoria')}"

        html_body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; color: #1e293b; background-color: #f8fafc; padding: 20px;">
            <div style="max-width: 650px; margin: 0 auto; background: #ffffff; border-radius: 8px; border: 1px solid #e2e8f0; overflow: hidden; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);">
                <div style="background-color: #00853E; padding: 18px 24px; color: #ffffff;">
                    <h2 style="margin: 0; font-size: 1.3rem;">SULLAIR ARGENTINA - CONTROL DE FLOTA</h2>
                    <p style="margin: 4px 0 0 0; opacity: 0.9; font-size: 0.85rem;">Aviso de Reporte Rápido / Desvío Vehicular</p>
                </div>
                <div style="padding: 24px;">
                    <div style="display: inline-block; background-color: {badge_color}; color: #ffffff; padding: 4px 12px; border-radius: 20px; font-weight: bold; font-size: 0.85rem; margin-bottom: 12px;">
                        TIPO: {tipo_str}
                    </div>
                    <h3 style="color: #005A2A; margin-top: 0;">Nuevo Desvío Registrado</h3>
                    <p>Se ha generado un nuevo reporte rápido con el siguiente detalle:</p>
                    
                    <table style="width: 100%; border-collapse: collapse; margin: 15px 0;">
                        <tr style="background-color: #f8fafc;">
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Unidad / Interno:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0;">{report_data.get('interno')}</td>
                        </tr>
                        <tr>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Patente:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0;">{report_data.get('patente')}</td>
                        </tr>
                        <tr style="background-color: #f8fafc;">
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Vehículo:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0;">{report_data.get('marca')} {report_data.get('modelo')}</td>
                        </tr>
                        <tr>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Categoría del Desvío:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">{report_data.get('categoria')}</td>
                        </tr>
                        <tr style="background-color: #f8fafc;">
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Kilometraje Actual:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0;">{int(report_data.get('km', 0)):,} km</td>
                        </tr>
                        <tr>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Inspector / Reportante:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0;">{report_data.get('user_name')}</td>
                        </tr>
                        <tr style="background-color: #f8fafc;">
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0; font-weight: bold;">Fecha y Hora:</td>
                            <td style="padding: 8px 12px; border: 1px solid #e2e8f0;">{fecha_hora_display} (Arg.)</td>
                        </tr>
                    </table>

                    <div style="background-color: #fef2f2; border-left: 4px solid {badge_color}; padding: 12px 16px; margin: 15px 0; border-radius: 4px;">
                        <strong style="color: #991b1b;">Descripción del Problema:</strong>
                        <p style="margin: 6px 0 0 0; color: #334155; white-space: pre-line;">{report_data.get('descripcion')}</p>
                    </div>

                    <div style="background-color: #f0fdf4; border: 1px solid #86efac; border-radius: 8px; padding: 16px; margin: 22px 0; text-align: center;">
                        <p style="margin: 0 0 10px 0; font-size: 0.95rem; color: #166534; font-weight: 600;">
                            Para ver el caso, fotos de evidencia y gestionar su resolución en la app:
                        </p>
                        <a href="https://control-vehicular.streamlit.app/" target="_blank"
                           style="display: inline-block; background-color: #00853E; color: #ffffff !important; padding: 10px 22px; text-decoration: none !important; font-weight: bold; border-radius: 6px; font-size: 0.95rem; box-shadow: 0 2px 5px rgba(0,0,0,0.15);">
                            🔗 Abrir Sistema de Control Vehicular
                        </a>
                    </div>
                </div>
                <div style="background-color: #f1f5f9; padding: 12px; text-align: center; font-size: 0.8rem; color: #64748b;">
                    Sistema de Gestión de Flota - Sullair Argentina S.A.
                </div>
            </div>
        </body>
        </html>
        """
        msg.attach(MIMEText(html_body, "html"))

        if smtp_port == 465:
            server = smtplib.SMTP_SSL(smtp_server, smtp_port, timeout=12)
        else:
            server = smtplib.SMTP(smtp_server, smtp_port, timeout=12)
            if use_tls:
                server.starttls()

        server.login(smtp_user, smtp_password)
        server.sendmail(smtp_from, clean_recipients, msg.as_string())
        server.quit()

        print(f"[Notificación Desvío] Correo enviado a {clean_recipients}")
        return True, f"Enviado a {', '.join(clean_recipients)}"
    except Exception as e:
        LAST_EMAIL_ERROR = str(e)
        print(f"[Notificación Desvío] Error enviando correo: {e}")
        return False, LAST_EMAIL_ERROR


def send_quick_report_email(report_data: Dict[str, Any], recipients: List[str]) -> bool:
    ok, _ = send_quick_report_email_detailed(report_data, recipients)
    return ok

