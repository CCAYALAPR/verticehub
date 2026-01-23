import os
import hashlib
import smtplib
from email.message import EmailMessage

import pyodbc
import requests
from flask import Flask, request, jsonify, render_template, redirect, url_for, session
from flask_cors import CORS




app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "cambia-esto-luego")

CORS(app, resources={
    r"/leads": {"origins": ["https://verticehubcol.com", "https://www.verticehubcol.com"]},
    r"/eventos": {"origins": ["https://verticehubcol.com", "https://www.verticehubcol.com"]}
})

# -------------------------
# DB
# -------------------------
def get_db_conn():
    server = os.getenv("SQL_SERVER")
    db = os.getenv("SQL_DB")
    user = os.getenv("SQL_USER")
    pwd = os.getenv("SQL_PASS")

    conn_str = (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={server};DATABASE={db};UID={user};PWD={pwd};"
        "Encrypt=yes;TrustServerCertificate=no;Connection Timeout=30;"
    )
    return pyodbc.connect(conn_str)

# -------------------------
# Helpers
# -------------------------
def get_client_ip():
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.remote_addr

def hash_ip(ip: str):
    if not ip:
        return None
    return hashlib.sha256(ip.encode("utf-8")).hexdigest()

def geo_por_ip(ip: str):
    if not ip:
        return (None, None, None)
    try:
        r = requests.get(f"https://ipapi.co/{ip}/json/", timeout=3)
        if r.status_code != 200:
            return (None, None, None)
        data = r.json()
        return (data.get("country_name"), data.get("region"), data.get("city"))
    except Exception:
        return (None, None, None)

def enviar_correo(lead: dict):
    smtp_host = os.getenv("SMTP_HOST")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER")
    smtp_pass = os.getenv("SMTP_PASS")
    mail_to = os.getenv("MAIL_TO")

    if not (smtp_host and smtp_user and smtp_pass and mail_to):
        return  # no rompe el flujo

    msg = EmailMessage()
    msg["Subject"] = f"Nuevo lead: {lead.get('nombre')} – {lead.get('servicio')}"
    msg["From"] = smtp_user
    msg["To"] = mail_to

    msg.set_content(
        f"""Nuevo lead desde la web Vértice Hub

Nombre: {lead.get('nombre')}
Empresa: {lead.get('empresa')}
Email: {lead.get('email')}
Teléfono: {lead.get('telefono')}
Servicio: {lead.get('servicio')}

Mensaje:
{lead.get('mensaje')}

Ubicación aprox:
{lead.get('pais')} - {lead.get('region')} - {lead.get('ciudad')}
"""
    )

    with smtplib.SMTP(smtp_host, smtp_port) as s:
        s.starttls()
        s.login(smtp_user, smtp_pass)
        s.send_message(msg)

# -------------------------
# API
# -------------------------
@app.get("/health")
def health():
    return jsonify({"ok": True})

@app.get("/db_test")
def db_test():
    try:
        with get_db_conn() as conn:
            cur = conn.cursor()
            cur.execute("SELECT 1;")
            r = cur.fetchone()
        return jsonify({"ok": True, "db": r[0]})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/leads")
def crear_lead():
    payload = request.get_json(silent=True) or {}

    # Validaciones mínimas
    for k in ["id_usuario", "id_sesion", "nombre", "email"]:
        if not payload.get(k):
            return jsonify({"ok": False, "error": f"Falta {k}"}), 400

    if not payload.get("consentimiento"):
        return jsonify({"ok": False, "error": "Debe aceptar consentimiento"}), 400

    ip = get_client_ip()
    haship = hash_ip(ip)
    pais, region, ciudad = geo_por_ip(ip)

    lead = {
        "id_usuario": payload.get("id_usuario"),
        "id_sesion": payload.get("id_sesion"),
        "nombre": payload.get("nombre"),
        "empresa": payload.get("empresa"),
        "email": payload.get("email"),
        "telefono": payload.get("telefono"),
        "servicio": payload.get("servicio"),
        "mensaje": payload.get("mensaje"),
        "pagina_entrada": payload.get("pagina_entrada"),
        "referente": payload.get("referente"),
        "utm_fuente": payload.get("utm_fuente"),
        "utm_medio": payload.get("utm_medio"),
        "utm_campana": payload.get("utm_campana"),
        "utm_contenido": payload.get("utm_contenido"),
        "utm_termino": payload.get("utm_termino"),
        "pais": pais, "region": region, "ciudad": ciudad,
        "hash_ip": haship
    }

    # Guardar en SQL
    with get_db_conn() as conn:
        cur = conn.cursor()

        # upsert usuario anonimo
        cur.execute("""
            IF NOT EXISTS (SELECT 1 FROM dbo.usuario_anonimo WHERE id_usuario = ?)
            BEGIN
                INSERT INTO dbo.usuario_anonimo (id_usuario, fecha_primera_visita, fecha_ultima_visita)
                VALUES (?, SYSUTCDATETIME(), SYSUTCDATETIME())
            END
            ELSE
            BEGIN
                UPDATE dbo.usuario_anonimo
                SET fecha_ultima_visita = SYSUTCDATETIME()
                WHERE id_usuario = ?
            END
        """, lead["id_usuario"], lead["id_usuario"], lead["id_usuario"])

        # upsert sesion (para que no falle el FK en lead)
        cur.execute("""
            IF NOT EXISTS (SELECT 1 FROM dbo.sesion WHERE id_sesion = ?)
            BEGIN
                INSERT INTO dbo.sesion (
                    id_sesion, id_usuario, fecha_inicio, fecha_fin,
                    pagina_entrada, referente,
                    utm_fuente, utm_medio, utm_campana, utm_contenido, utm_termino
                )
                VALUES (
                    ?, ?, SYSUTCDATETIME(), NULL,
                    ?, ?,
                    ?, ?, ?, ?, ?
                )
            END
        """,
        lead["id_sesion"],
        lead["id_sesion"], lead["id_usuario"],
        lead["pagina_entrada"] or "/", lead["referente"],
        lead["utm_fuente"], lead["utm_medio"], lead["utm_campana"], lead["utm_contenido"], lead["utm_termino"])




        # insertar lead
        cur.execute("""
            INSERT INTO dbo.lead (
                fecha_registro, id_usuario, id_sesion,
                nombre, empresa, email, telefono, servicio, mensaje,
                pagina_entrada, referente,
                utm_fuente, utm_medio, utm_campana, utm_contenido, utm_termino,
                pais, region, ciudad,
                estado, notas,
                consentimiento, fecha_consentimiento
            ) VALUES (
                SYSUTCDATETIME(), ?, ?,
                ?, ?, ?, ?, ?, ?,
                ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?,
                'Nuevo', NULL,
                1, SYSUTCDATETIME()
            )
        """,
        lead["id_usuario"], lead["id_sesion"],
        lead["nombre"], lead["empresa"], lead["email"], lead["telefono"], lead["servicio"], lead["mensaje"],
        lead["pagina_entrada"], lead["referente"],
        lead["utm_fuente"], lead["utm_medio"], lead["utm_campana"], lead["utm_contenido"], lead["utm_termino"],
        lead["pais"], lead["region"], lead["ciudad"])

        conn.commit()

    # correo (si falla, no tumba)
    try:
        enviar_correo(lead)
    except Exception:
        pass

    return jsonify({"ok": True}), 201

# -------------------------
# ADMIN (mini CRM)
# -------------------------
ADMIN_USER = os.getenv("ADMIN_USER", "admin")
ADMIN_PASS = os.getenv("ADMIN_PASS", "admin123")

def require_login():
    return session.get("admin_ok") is True

@app.get("/admin/login")
def admin_login_get():
    return render_template("login.html")

@app.post("/admin/login")
def admin_login_post():
    u = request.form.get("usuario")
    p = request.form.get("clave")
    if u == ADMIN_USER and p == ADMIN_PASS:
        session["admin_ok"] = True
        return redirect(url_for("admin_leads"))
    return render_template("login.html", error="Credenciales inválidas")

@app.get("/admin/leads")
def admin_leads():
    if not require_login():
        return redirect(url_for("admin_login_get"))

    with get_db_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT TOP 200 id_lead, fecha_registro, nombre, empresa, email, telefono, servicio, estado, pais, ciudad, utm_campana
            FROM dbo.lead
            ORDER BY fecha_registro DESC
        """)
        rows = cur.fetchall()

    return render_template("leads.html", leads=rows)
