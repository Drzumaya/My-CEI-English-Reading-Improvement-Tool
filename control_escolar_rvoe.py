# ==============================================================================
# control_escolar_rvoe.py — MÓDULO DE CONTROL ESCOLAR RVOE (SEC SONORA / SEP)
# Career English Institute (CEI) • Agua Prieta, Sonora, México
# ==============================================================================
import base64
import hashlib
import hmac
import io
import json
import os
import random
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import qrcode
import streamlit as st
from fpdf import FPDF
from rvoe_planeador_ia import render_planeador_mensual_y_semanal_rvoe

try:
    import psycopg
except Exception:
    psycopg = None


def _open_rvoe_pg():
    """Reutiliza exactamente la conexión PostgreSQL activa de ceigrammarly.py / legal_terms_manager.py."""
    import sys

    for mod_name, fn_name in (
        ("ceigrammarly", "_open_legal_pg_conn"),
        ("__main__", "_open_legal_pg_conn"),
        ("legal_terms_manager", "_open_pg_conn"),
    ):
        try:
            mod_obj = sys.modules.get(mod_name)
            if mod_obj is None and mod_name == "legal_terms_manager":
                import legal_terms_manager as mod_obj
            fn_conn = getattr(mod_obj, fn_name, None) if mod_obj else None
            if callable(fn_conn):
                c_ok = fn_conn()
                if c_ok is not None:
                    return c_ok
        except Exception:
            pass

    if psycopg is None:
        return None

    candidatos_url = []
    candidatos_kwargs = []

    def _scan_secrets_obj(obj):
        if isinstance(obj, str):
            s = obj.strip()
            if s.startswith("postgres://") or s.startswith("postgresql://"):
                candidatos_url.append(s)
        elif hasattr(obj, "items"):
            d_local = {str(k).lower(): v for k, v in obj.items()}
            if "host" in d_local and ("password" in d_local or "pwd" in d_local):
                candidatos_kwargs.append({
                    "host": str(d_local.get("host") or "").strip(),
                    "port": int(d_local.get("port") or 5432),
                    "dbname": str(d_local.get("dbname") or d_local.get("database") or "postgres").strip(),
                    "user": str(d_local.get("user") or d_local.get("username") or "postgres").strip(),
                    "password": str(d_local.get("password") or d_local.get("pwd") or "").strip(),
                    "sslmode": str(d_local.get("sslmode") or "require").strip(),
                    "connect_timeout": 8,
                })
            for _, v in obj.items():
                _scan_secrets_obj(v)

    try:
        _scan_secrets_obj(st.secrets)
    except Exception:
        pass

    for env_k in ("DATABASE_URL", "SUPABASE_DB_URL", "POSTGRES_URL"):
        env_v = str(os.environ.get(env_k) or "").strip()
        if env_v.startswith("postgres"):
            candidatos_url.append(env_v)

    for db_url in dict.fromkeys(candidatos_url):
        try:
            conn_str = (
                db_url
                if "sslmode=" in db_url
                else (f"{db_url}&sslmode=require" if "?" in db_url else f"{db_url}?sslmode=require")
            )
            return psycopg.connect(conn_str, connect_timeout=8)
        except Exception:
            try:
                return psycopg.connect(db_url, connect_timeout=8)
            except Exception:
                continue

    for kw in candidatos_kwargs:
        try:
            return psycopg.connect(**kw)
        except Exception:
            continue

    return None


def _ensure_rvoe_tables():
    """Crea automáticamente las tablas oficiales de Control Escolar RVOE en Supabase."""
    conn = _open_rvoe_pg()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_rvoe_acuerdos (
                        id SERIAL PRIMARY KEY,
                        numero_acuerdo TEXT UNIQUE NOT NULL,
                        autoridad_emisora TEXT DEFAULT 'SEC Sonora / SEP',
                        nombre_programa TEXT NOT NULL,
                        nivel_educativo TEXT DEFAULT 'Formación para el Trabajo / Idiomas',
                        modalidad TEXT DEFAULT 'No Escolarizada (100% en Línea) / Mixta',
                        clave_cct TEXT DEFAULT '',
                        fecha_otorgamiento DATE,
                        duracion_meses INTEGER DEFAULT 9,
                        total_horas INTEGER DEFAULT 360,
                        creditos_totales NUMERIC(6,2) DEFAULT 24.0,
                        estatus TEXT DEFAULT 'Vigente',
                        observaciones TEXT DEFAULT '',
                        created_by TEXT DEFAULT '',
                        updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                    );
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_rvoe_expedientes (
                        id SERIAL PRIMARY KEY,
                        usuario_estudiante TEXT UNIQUE NOT NULL,
                        matricula_oficial TEXT DEFAULT '',
                        nombre_completo TEXT NOT NULL,
                        curp TEXT DEFAULT '',
                        fecha_nacimiento DATE,
                        lugar_nacimiento TEXT DEFAULT '',
                        sexo TEXT DEFAULT '',
                        nacionalidad TEXT DEFAULT 'Mexicana',
                        escolaridad_previa TEXT DEFAULT '',
                        acuerdo_rvoe TEXT DEFAULT '',
                        grupo_ciclo TEXT DEFAULT '2026-A',
                        doc_acta_nacimiento BOOLEAN DEFAULT FALSE,
                        doc_curp_oficial BOOLEAN DEFAULT FALSE,
                        doc_certificado_previo BOOLEAN DEFAULT FALSE,
                        doc_identificacion BOOLEAN DEFAULT FALSE,
                        doc_comprobante_domicilio BOOLEAN DEFAULT FALSE,
                        estatus_expediente TEXT DEFAULT 'Incompleto',
                        folio_libro TEXT DEFAULT '',
                        foja_numero TEXT DEFAULT '',
                        observaciones_control TEXT DEFAULT '',
                        updated_by TEXT DEFAULT '',
                        updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                    );
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_rvoe_actas (
                        id SERIAL PRIMARY KEY,
                        folio_acta TEXT UNIQUE NOT NULL,
                        acuerdo_rvoe TEXT NOT NULL,
                        ciclo_escolar TEXT NOT NULL,
                        asignatura_modulo TEXT NOT NULL,
                        nivel_cefr TEXT DEFAULT 'B1',
                        docente_titular TEXT NOT NULL,
                        usuario_estudiante TEXT NOT NULL,
                        matricula_oficial TEXT DEFAULT '',
                        nombre_estudiante TEXT NOT NULL,
                        curp_estudiante TEXT DEFAULT '',
                        asistencia_pct NUMERIC(5,2) DEFAULT 100.0,
                        calificacion_num NUMERIC(4,1) DEFAULT 9.5,
                        calificacion_letra TEXT DEFAULT 'NUEVE PUNTO CINCO',
                        resultado TEXT DEFAULT 'ACREDITADO',
                        sello_hmac TEXT DEFAULT '',
                        emitido_por TEXT DEFAULT '',
                        fecha_emision TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                    );
                """)
        return True
    except Exception:
        return False
    finally:
        try:
            conn.close()
        except Exception:
            pass


def validar_curp_mexicana(curp_str: str) -> tuple[bool, str]:
    """Valida estructura oficial RENAPO de 18 caracteres para CURP."""
    c = str(curp_str or "").strip().upper()
    if not c:
        return False, "CURP vacía"
    patron = r"^[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d$"
    if not re.match(patron, c):
        return False, "Formato CURP inválido (debe tener 18 caracteres RENAPO)."
    return True, "CURP válida (18 caracteres RENAPO)"


def convertir_promedio_100_a_sep(score_100: float) -> tuple[float, str]:
    """Convierte porcentaje CEI (0-100) a escala oficial SEP/SEC (5.0 a 10.0 con 1 decimal)."""
    pct = max(0.0, min(100.0, float(score_100 or 0.0)))
    if pct < 60.0:
        cal_sep = 5.0
    else:
        cal_sep = round(pct / 10.0, 1)
    unidades = {
        5: "CINCO", 6: "SEIS", 7: "SIETE", 8: "OCHO", 9: "NUEVE", 10: "DIEZ"
    }
    ent = int(cal_sep)
    dec = int(round((cal_sep - ent) * 10))
    txt_ent = unidades.get(ent, str(ent))
    txt_dec = unidades.get(dec, "CERO") if dec > 0 else "CERO"
    letra = f"{txt_ent} PUNTO {txt_dec}"
    return cal_sep, letra


def _generar_sello_acta_rvoe(folio_acta: str, acuerdo: str, matricula: str, calif: str) -> str:
    sec_key = "CEI-SONORA-RVOE-2026-SECURE"
    try:
        sec_key = str(st.secrets.get("CERT_HMAC_SECRET") or st.secrets.get("GEMINI_API_KEY") or sec_key)
    except Exception:
        pass
    cadena = f"{folio_acta}|{acuerdo}|{matricula}|{calif}"
    return hmac.new(sec_key.encode("utf-8"), cadena.encode("utf-8"), hashlib.sha256).hexdigest().upper()
def _safe_pdf_latin1(txt: str) -> str:
    """Normaliza caracteres Unicode para compatibilidad limpia con FPDF estándar."""
    s = str(txt or "")
    reemplazos = {
        "—": "-", "–": "-", "“": '"', "”": '"', "‘": "'", "’": "'",
        "•": "*", "…": "...", "✅": "[OK]", "❌": "[X]"
    }
    for k, v in reemplazos.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "replace").decode("latin-1")


def generar_pdf_acta_rvoe(
    acuerdo_info: dict,
    ciclo_escolar: str,
    asignatura: str,
    nivel_cefr: str,
    docente_titular: str,
    filas_alumnos: list[dict],
    institute_address: str = "Agua Prieta, Sonora, México",
    emisor_nombre: str = "Control Escolar CEI"
) -> tuple[bytes, str]:
    """Genera el Acta Oficial de Calificaciones RVOE (SEC Sonora / SEP) en PDF tamaño Carta."""
    ahora_loc = datetime.now(ZoneInfo("America/Hermosillo"))
    folio_acta = f"ACTA-RVOE-{ahora_loc.strftime('%Y%m%d')}-{random.randint(1000, 9999)}"
    num_acuerdo = str(acuerdo_info.get("numero_acuerdo") or "EN-TRAMITE-SEC-SON").strip()
    nom_prog = str(acuerdo_info.get("nombre_programa") or "Programa de Lengua Inglesa").strip()
    autoridad = str(acuerdo_info.get("autoridad_emisora") or "SEC Sonora / SEP").strip()
    cct = str(acuerdo_info.get("clave_cct") or "S/CCT").strip()

    sello_global = _generar_sello_acta_rvoe(
        folio_acta, num_acuerdo, f"{len(filas_alumnos)}_ALUMNOS", ciclo_escolar
    )

    pdf = FPDF(orientation="P", unit="mm", format="Letter")
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    # Marco institucional superior
    pdf.set_fill_color(15, 34, 64)
    pdf.rect(12, 10, 192, 24, style="F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_xy(15, 13)
    pdf.cell(186, 6, _safe_pdf_latin1("CAREER ENGLISH INSTITUTE (CEI) - CONTROL ESCOLAR"), ln=True, align="C")
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_x(15)
    pdf.cell(
        186, 5,
        _safe_pdf_latin1(f"ACTA OFICIAL DE EVALUACION Y ACREDITACION ({autoridad})"),
        ln=True, align="C"
    )
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_x(15)
    pdf.cell(186, 4.5, _safe_pdf_latin1(institute_address), ln=True, align="C")

    # Bloque de metadatos regulatorios RVOE
    pdf.set_text_color(20, 25, 35)
    pdf.set_fill_color(244, 247, 252)
    pdf.set_draw_color(180, 195, 215)
    pdf.rect(12, 37, 192, 28, style="FD")

    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_xy(15, 39.5)
    pdf.cell(95, 5, _safe_pdf_latin1(f"Folio de Acta: {folio_acta}"))
    pdf.cell(90, 5, _safe_pdf_latin1(f"Acuerdo RVOE: {num_acuerdo} | CCT: {cct}"), ln=True)

    pdf.set_x(15)
    pdf.cell(95, 5, _safe_pdf_latin1(f"Programa: {nom_prog[:48]}"))
    pdf.cell(90, 5, _safe_pdf_latin1(f"Ciclo / Periodo: {ciclo_escolar}"), ln=True)

    pdf.set_x(15)
    pdf.cell(95, 5, _safe_pdf_latin1(f"Asignatura / Modulo: {asignatura[:45]} ({nivel_cefr})"))
    pdf.cell(90, 5, _safe_pdf_latin1(f"Docente Titular: {docente_titular[:38]}"), ln=True)

    pdf.set_x(15)
    pdf.set_font("Helvetica", "", 8)
    pdf.cell(
        185, 5,
        _safe_pdf_latin1(f"Fecha y Hora de Emision: {ahora_loc.strftime('%Y-%m-%d %H:%M:%S')} (Hora Sonora)"),
        ln=True
    )

    # Encabezado de tabla oficial
    y_tbl = 69
    pdf.set_xy(12, y_tbl)
    pdf.set_fill_color(26, 48, 84)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.8)

    w_cols = (10, 26, 54, 38, 16, 16, 32)
    headers = ("No.", "Matricula", "Nombre del Estudiante", "CURP", "Asist.%", "Calif.", "Resultado Oficial")
    for w_c, h_txt in zip(w_cols, headers):
        pdf.cell(w_c, 7, _safe_pdf_latin1(h_txt), border=1, align="C", fill=True)
    pdf.ln()


    # Filas de alumnos
    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", "", 7.5)
    for idx_a, al in enumerate(filas_alumnos, start=1):
        if idx_a % 2 == 0:
            pdf.set_fill_color(248, 250, 253)
        else:
            pdf.set_fill_color(255, 255, 255)
        pdf.set_x(12)
        asist_v = float(al.get("asistencia_pct") or 100.0)
        cal_v = float(al.get("calificacion_num") or 9.0)
        res_v = str(al.get("resultado") or ("ACREDITADO" if (cal_v >= 6.0 and asist_v >= 80.0) else "NO ACREDITADO")).upper()

        row_vals = [
            str(idx_a),
            str(al.get("matricula") or "S/M")[:16],
            str(al.get("nombre") or "")[:32],
            str(al.get("curp") or "SIN-CURP")[:18],
            f"{asist_v:.0f}%",
            f"{cal_v:.1f}",
            res_v[:22]
        ]
        aligns = ["C", "C", "L", "C", "C", "C", "C"]
        for w_c, val_c, al_c in zip(w_cols, row_vals, aligns):
            pdf.cell(w_c, 6.2, _safe_pdf_latin1(val_c), border=1, align=al_c, fill=True)
        pdf.ln()

    # Firmas autógrafas y sello QR
    y_after = pdf.get_y() + 14
    if y_after > 225:
        pdf.add_page()
        y_after = 30

    pdf.set_draw_color(60, 60, 60)
    pdf.line(20, y_after + 14, 88, y_after + 14)
    pdf.line(116, y_after + 14, 184, y_after + 14)

    pdf.set_font("Helvetica", "B", 8)
    pdf.set_xy(20, y_after + 15.5)
    pdf.cell(68, 4.5, _safe_pdf_latin1(docente_titular[:36]), align="C")
    pdf.set_xy(116, y_after + 15.5)
    pdf.cell(68, 4.5, _safe_pdf_latin1(emisor_nombre[:36]), align="C")

    pdf.set_font("Helvetica", "", 7.5)
    pdf.set_xy(20, y_after + 20)
    pdf.cell(68, 4, _safe_pdf_latin1("DOCENTE TITULAR DE ASIGNATURA"), align="C")
    pdf.set_xy(116, y_after + 20)
    pdf.cell(68, 4, _safe_pdf_latin1("DIRECCION / CONTROL ESCOLAR CEI"), align="C")

    # QR y Sello Digital HMAC-SHA256
    url_verif = f"https://streamlit.app{folio_acta}"
    qr_buf = io.BytesIO()
    qrcode.make(url_verif).save(qr_buf, format="PNG")
    qr_buf.seek(0)

    y_seal = y_after + 28
    pdf.image(qr_buf, x=14, y=y_seal, w=22)
    pdf.set_xy(39, y_seal + 1)
    pdf.set_font("Helvetica", "B", 7.5)
    pdf.cell(160, 4, _safe_pdf_latin1("TIMBRE CRIPTOGRAFICO INSTITUCIONAL (HMAC-SHA256) - VALIDEZ CONTROL ESCOLAR"), ln=True)
    pdf.set_x(39)
    pdf.set_font("Helvetica", "", 7)
    pdf.multi_cell(
        162, 3.8,
        _safe_pdf_latin1(
            f"Folio Acta: {folio_acta} | Acuerdo RVOE: {num_acuerdo} | Sello Digital: {sello_global}\n"
            f"Verificacion en linea: {url_verif}"
        )
    )

    out_bytes = bytes(pdf.output())
    return out_bytes, folio_acta


def render_control_escolar_rvoe_cei(
    usuario_actual: str,
    is_owner: bool = False,
    institute_address: str = "Agua Prieta, Sonora, México",
):
    """Renderiza el módulo integral de Control Escolar RVOE (SEC Sonora / SEP) dentro de CEI."""
    _ensure_rvoe_tables()
    hoy_sonora = datetime.now(ZoneInfo("America/Hermosillo")).date()

    st.caption(
        "Gestión normativa de Acuerdos RVOE (SEC Sonora / SEP — Acuerdo 17/11/17), validación de CURP RENAPO, "
        "integración de expedientes físicos/digitales, emisión de Actas Oficiales con timbre HMAC-SHA256 + QR y Libros de Registro."
    )

    conn = _open_rvoe_pg()
    if not conn:
        st.error("⚠️ No hay conexión activa con PostgreSQL en Supabase. Verifica `DATABASE_URL` en tus Secrets.")
        return

    # Cargar catálogos activos desde PostgreSQL
    acuerdos_list = []
    expedientes_list = []
    actas_list = []
    padron_estudiantes = []
    padron_docentes = []

    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, numero_acuerdo, autoridad_emisora, nombre_programa, nivel_educativo,
                       modalidad, clave_cct, fecha_otorgamiento, duracion_meses, total_horas,
                       creditos_totales, estatus, observaciones
                FROM cei_rvoe_acuerdos
                ORDER BY id DESC;
            """)
            for r in cur.fetchall():
                (
                    r_id, r_num, r_aut, r_prog, r_niv, r_mod, r_cct,
                    r_fec, r_mes, r_hor, r_cred, r_est, r_obs
                ) = r
                acuerdos_list.append({
                    "id": r_id,
                    "numero_acuerdo": r_num,
                    "autoridad_emisora": r_aut,
                    "nombre_programa": r_prog,
                    "nivel_educativo": r_niv,
                    "modalidad": r_mod,
                    "clave_cct": r_cct,
                    "fecha_otorgamiento": r_fec,
                    "duracion_meses": r_mes,
                    "total_horas": r_hor,
                    "creditos_totales": float(r_cred or 0.0),
                    "estatus": r_est,
                    "observaciones": r_obs or "",
                })

            cur.execute("""
                SELECT id, usuario_estudiante, matricula_oficial, nombre_completo, curp,
                       fecha_nacimiento, lugar_nacimiento, sexo, nacionalidad, escolaridad_previa,
                       acuerdo_rvoe, grupo_ciclo, doc_acta_nacimiento, doc_curp_oficial,
                       doc_certificado_previo, doc_identificacion, doc_comprobante_domicilio,
                       estatus_expediente, folio_libro, foja_numero, observaciones_control
                FROM cei_rvoe_expedientes
                ORDER BY nombre_completo ASC;
            """)
            for r in cur.fetchall():
                (
                    e_id, e_usr, e_mat, e_nom, e_curp, e_fnac, e_lnac, e_sex, e_nac,
                    e_esc, e_ac, e_grp, d_act, d_curp, d_cert, d_id, d_dom,
                    e_stat, e_lib, e_foj, e_obs
                ) = r
                expedientes_list.append({
                    "id": e_id,
                    "usuario_estudiante": e_usr,
                    "matricula_oficial": e_mat or "",
                    "nombre_completo": e_nom or e_usr,
                    "curp": e_curp or "",
                    "fecha_nacimiento": e_fnac,
                    "lugar_nacimiento": e_lnac or "",
                    "sexo": e_sex or "",
                    "nacionalidad": e_nac or "Mexicana",
                    "escolaridad_previa": e_esc or "",
                    "acuerdo_rvoe": e_ac or "",
                    "grupo_ciclo": e_grp or "2026-A",
                    "doc_acta_nacimiento": bool(d_act),
                    "doc_curp_oficial": bool(d_curp),
                    "doc_certificado_previo": bool(d_cert),
                    "doc_identificacion": bool(d_id),
                    "doc_comprobante_domicilio": bool(d_dom),
                    "estatus_expediente": e_stat or "Incompleto",
                    "folio_libro": e_lib or "",
                    "foja_numero": e_foj or "",
                    "observaciones_control": e_obs or "",
                })

            cur.execute("""
                SELECT id, folio_acta, acuerdo_rvoe, ciclo_escolar, asignatura_modulo,
                       nivel_cefr, docente_titular, usuario_estudiante, matricula_oficial,
                       nombre_estudiante, curp_estudiante, asistencia_pct, calificacion_num,
                       calificacion_letra, resultado, sello_hmac, fecha_emision
                FROM cei_rvoe_actas
                ORDER BY id DESC
                LIMIT 300;
            """)
            for r in cur.fetchall():
                (
                    a_id, a_fol, a_ac, a_cic, a_asig, a_niv, a_doc, a_usr, a_mat,
                    a_nom, a_curp, a_asis, a_cal, a_let, a_res, a_sel, a_fec
                ) = r
                actas_list.append({
                    "id": a_id,
                    "folio_acta": a_fol,
                    "acuerdo_rvoe": a_ac,
                    "ciclo_escolar": a_cic,
                    "asignatura_modulo": a_asig,
                    "nivel_cefr": a_niv,
                    "docente_titular": a_doc,
                    "usuario_estudiante": a_usr,
                    "matricula_oficial": a_mat,
                    "nombre_estudiante": a_nom,
                    "curp_estudiante": a_curp,
                    "asistencia_pct": float(a_asis or 0.0),
                    "calificacion_num": float(a_cal or 0.0),
                    "calificacion_letra": a_let or "",
                    "resultado": a_res or "",
                    "sello_hmac": a_sel or "",
                    "fecha_emision": str(a_fec or "")[:19],
                })

            cur.execute("SELECT * FROM users_padron;")
            cols_pad = [desc.name.lower() for desc in (cur.description or [])]
            for r in cur.fetchall():
                row_d = dict(zip(cols_pad, r))
                est_u_act = str(row_d.get("estatus") or "Activo").strip().lower()
                if est_u_act != "activo":
                    continue
                rol_l = str(row_d.get("rol") or "Estudiante").strip().lower()
                u_str = str(row_d.get("usuario") or "").strip()
                if not u_str:
                    continue
                item_u = {
                    "usuario": u_str,
                    "matricula": str(row_d.get("matricula") or "").strip(),
                    "nombre": str(row_d.get("nombre_completo") or u_str).strip(),
                    "rol": str(row_d.get("rol") or "").strip(),
                    "nivel": str(row_d.get("nivel") or "B1").strip(),
                    "grado": str(row_d.get("grado_academico") or "").strip(),
                }
                if rol_l in ("estudiante", "student", "alumno"):
                    padron_estudiantes.append(item_u)
                elif rol_l in ("docente", "teacher", "profesor", "owner", "propietario"):
                    padron_docentes.append(item_u)
    except Exception as e_load:
        st.error(f"Error al consultar Control Escolar RVOE: {e_load}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


    # KPIs superiores
    exp_completos = sum(1 for e in expedientes_list if e["estatus_expediente"] == "Completo / Validado")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("📜 Acuerdos RVOE", f"{len(acuerdos_list)}", "SEC Sonora / SEP")
    k2.metric("🗂️ Expedientes RVOE", f"{len(expedientes_list)}", f"{exp_completos} completos")
    k3.metric("🎓 Padrón Activo", f"{len(padron_estudiantes)} alumnos", f"{len(padron_docentes)} docentes")
    k4.metric("📑 Actas Timbradas", f"{len(actas_list)}", "Con Sello HMAC + QR")

    st.divider()

    tab_acuerdos, tab_expedientes, tab_actas, tab_libros = st.tabs([
        "1️⃣ Acuerdos RVOE y Planes de Estudio",
        "2️⃣ Expedientes Digitales (CURP y Documentos)",
        "3️⃣ Actas Oficiales y Asistencia",
        "4️⃣ Libros de Registro y Exportación SEC/SEP",
    ])

    # ==========================================================================
    # PESTAÑA 1: ACUERDOS RVOE Y PLANES DE ESTUDIO
    # ==========================================================================
    with tab_acuerdos:
        st.markdown("#### 📜 Registro de Acuerdos RVOE y Programas Académicos (SEC Sonora / SEP)")
        with st.form("form_nuevo_acuerdo_rvoe", clear_on_submit=True):
            fa1, fa2 = st.columns(2)
            with fa1:
                in_num_ac = st.text_input("🆔 Número de Acuerdo RVOE / Oficio:", placeholder="Ej: RVOE-SEC-SON-2026-014")
                in_nom_prog = st.text_input("📚 Nombre Oficial del Programa / Plan:", placeholder="Ej: Diplomado Superior en Lengua Inglesa y Comunicación Académica")
                in_aut = st.selectbox("🏛️ Autoridad Emisora:", ["SEC Sonora (Secretaría de Educación y Cultura)", "SEP Federal (DGAIR / DGP)", "En Trámite ante SEC Sonora"])
                in_cct = st.text_input("🏫 Clave de Centro de Trabajo (CCT):", placeholder="Ej: 26PBT0123X")
            with fa2:
                in_niv_ed = st.selectbox("🎓 Tipo / Nivel Educativo:", [
                    "Formación para el Trabajo (Capacitación)",
                    "Educación Media Superior / Bachillerato",
                    "Licenciatura / Educación Superior",
                    "Posgrado / Especialidad",
                ])
                in_mod = st.selectbox("🌐 Modalidad Autorizada:", [
                    "No Escolarizada (100% en Línea)",
                    "Mixta (Híbrida Aula + Plataforma IA)",
                    "Escolarizada (Presencial)",
                ])
                c_h1, c_h2, c_h3 = st.columns(3)
                in_meses = c_h1.number_input("Meses:", min_value=1, max_value=60, value=9)
                in_horas = c_h2.number_input("Horas totales:", min_value=20, max_value=4000, value=360, step=20)
                in_cred = c_h3.number_input("Créditos:", min_value=1.0, max_value=350.0, value=24.0, step=1.0)
                in_fec_ot = st.date_input("📅 Fecha de Otorgamiento / Solicitud:", value=hoy_sonora)
                in_est_ac = st.selectbox("🏷️ Estatus del Acuerdo:", ["Vigente", "En Trámite", "Actualización de Plan", "Suspendido"])

            in_obs_ac = st.text_input("📝 Observaciones / Líneas de Formación CEFR:", placeholder="Ej: Niveles A1 a C2 Marco Común Europeo (36 semanas por nivel)")

            if st.form_submit_button("💾 Guardar Acuerdo RVOE en Base de Datos", type="primary", width="stretch"):
                if not in_num_ac.strip() or not in_nom_prog.strip():
                    st.warning("⚠️ Debes capturar al menos el Número de Acuerdo y el Nombre del Programa.")
                else:
                    c_ins = _open_rvoe_pg()
                    if c_ins:
                        try:
                            with c_ins:
                                with c_ins.cursor() as cur:
                                    cur.execute("""
                                        INSERT INTO cei_rvoe_acuerdos (
                                            numero_acuerdo, autoridad_emisora, nombre_programa, nivel_educativo,
                                            modalidad, clave_cct, fecha_otorgamiento, duracion_meses, total_horas,
                                            creditos_totales, estatus, observaciones, created_by, updated_at
                                        )
                                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                                        ON CONFLICT (numero_acuerdo) DO UPDATE SET
                                            autoridad_emisora = EXCLUDED.autoridad_emisora,
                                            nombre_programa = EXCLUDED.nombre_programa,
                                            nivel_educativo = EXCLUDED.nivel_educativo,
                                            modalidad = EXCLUDED.modalidad,
                                            clave_cct = EXCLUDED.clave_cct,
                                            fecha_otorgamiento = EXCLUDED.fecha_otorgamiento,
                                            duracion_meses = EXCLUDED.duracion_meses,
                                            total_horas = EXCLUDED.total_horas,
                                            creditos_totales = EXCLUDED.creditos_totales,
                                            estatus = EXCLUDED.estatus,
                                            observaciones = EXCLUDED.observaciones,
                                            updated_at = CURRENT_TIMESTAMP;
                                    """, (
                                        in_num_ac.strip().upper(), in_aut, in_nom_prog.strip(), in_niv_ed,
                                        in_mod, in_cct.strip().upper(), in_fec_ot, int(in_meses), int(in_horas),
                                        float(in_cred), in_est_ac, in_obs_ac.strip(), usuario_actual
                                    ))
                            st.success(f"✅ Acuerdo RVOE `{in_num_ac.strip().upper()}` registrado correctamente.")
                            st.rerun()
                        except Exception as e_ac:
                            st.error(f"Error al guardar acuerdo RVOE: {e_ac}")
                        finally:
                            c_ins.close()

        if acuerdos_list:
            st.markdown("##### 📋 Acuerdos RVOE Registrados")
            df_ac = pd.DataFrame([
                {
                    "Acuerdo RVOE": a["numero_acuerdo"],
                    "Programa": a["nombre_programa"],
                    "Autoridad": a["autoridad_emisora"],
                    "CCT": a["clave_cct"],
                    "Modalidad": a["modalidad"],
                    "Horas / Créditos": f"{a['total_horas']}h / {a['creditos_totales']} cr.",
                    "Estatus": a["estatus"],
                }
                for a in acuerdos_list
            ])
            st.dataframe(df_ac, width="stretch", hide_index=True)

    # ==========================================================================
    # PESTAÑA 2: EXPEDIENTES DIGITALES (CURP Y DOCUMENTOS OBLIGATORIOS SEP)
    # ==========================================================================
    with tab_expedientes:
        st.markdown("#### 🗂️ Integración de Expediente Individual del Estudiante (Normativa SEC / SEP)")
        if not padron_estudiantes:
            st.info("No hay estudiantes activos en el padrón todavía.")
        else:
            mapa_est_exp = {
                f"{e['matricula'] or 'SIN-MAT'} — {e['nombre']} (@{e['usuario']})": e
                for e in padron_estudiantes
            }
            sel_est_exp_lbl = st.selectbox("🎓 Seleccionar Estudiante para Integrar/Auditar Expediente:", list(mapa_est_exp.keys()), key="sb_rvoe_exp_est")
            est_obj = mapa_est_exp[sel_est_exp_lbl]
            exp_prev = next((x for x in expedientes_list if x["usuario_estudiante"].lower() == est_obj["usuario"].lower()), {})

            acuerdos_opts = ["SIN-ACUERDO-ASIGNADO"] + [a["numero_acuerdo"] for a in acuerdos_list]
            idx_ac_exp = acuerdos_opts.index(exp_prev.get("acuerdo_rvoe")) if exp_prev.get("acuerdo_rvoe") in acuerdos_opts else 0

            with st.form(f"form_exp_rvoe_{est_obj['usuario']}"):
                ce1, ce2 = st.columns(2)
                with ce1:
                    e_nom = st.text_input("👤 Nombre Completo (según Acta de Nacimiento):", value=exp_prev.get("nombre_completo") or est_obj["nombre"])
                    e_curp = st.text_input("🆔 CURP (18 caracteres RENAPO):", value=exp_prev.get("curp") or "", max_chars=18)
                    e_nac = st.date_input("🎂 Fecha de Nacimiento:", value=exp_prev.get("fecha_nacimiento") or datetime(2000, 1, 1).date())
                    e_lug = st.text_input("📍 Lugar de Nacimiento (Municipio, Estado):", value=exp_prev.get("lugar_nacimiento") or "Agua Prieta, Sonora")
                    e_sexo = st.selectbox("Sexo:", ["M", "H"], index=1 if exp_prev.get("sexo") == "H" else 0)
                with ce2:
                    e_acuerdo = st.selectbox("📜 Acuerdo RVOE Asignado:", acuerdos_opts, index=idx_ac_exp)
                    e_ciclo = st.text_input("🗓️ Ciclo Escolar / Generación:", value=exp_prev.get("grupo_ciclo") or "2026-A")
                    e_esc = st.text_input("🎓 Escolaridad Previa Acreditada:", value=exp_prev.get("escolaridad_previa") or est_obj["grado"])
                    c_lb1, c_lb2 = st.columns(2)
                    e_libro = c_lb1.text_input("📘 Libro de Registro No.:", value=exp_prev.get("folio_libro") or "L-01")
                    e_foja = c_lb2.text_input("📄 Foja No.:", value=exp_prev.get("foja_numero") or "")

                st.markdown("**📎 Cotejo Documental Obligatorio en Expediente Físico/Digital:**")
                cd1, cd2, cd3, cd4, cd5 = st.columns(5)
                chk_acta = cd1.checkbox("Acta Nacimiento", value=bool(exp_prev.get("doc_acta_nacimiento")))
                chk_curp = cd2.checkbox("CURP Oficial", value=bool(exp_prev.get("doc_curp_oficial")))
                chk_cert = cd3.checkbox("Certificado Previo", value=bool(exp_prev.get("doc_certificado_previo")))
                chk_id = cd4.checkbox("Identificación INE/Esc.", value=bool(exp_prev.get("doc_identificacion")))
                chk_dom = cd5.checkbox("Comp. Domicilio", value=bool(exp_prev.get("doc_comprobante_domicilio")))

                e_obs = st.text_input("Observaciones de Control Escolar:", value=exp_prev.get("observaciones_control") or "")

                if st.form_submit_button("💾 Guardar y Validar Expediente RVOE", type="primary", width="stretch"):
                    curp_limpia = e_curp.strip().upper()
                    ok_curp, msg_curp = validar_curp_mexicana(curp_limpia)
                    docs_completos = all([chk_acta, chk_curp, chk_cert, chk_id])
                    estatus_exp_final = "Completo / Validado" if (ok_curp and docs_completos) else "Incompleto / En Revisión"
                    c_ex = _open_rvoe_pg()
                    if c_ex:
                        try:
                            with c_ex:
                                with c_ex.cursor() as cur:
                                    cur.execute("""
                                        INSERT INTO cei_rvoe_expedientes (
                                            usuario_estudiante, matricula_oficial, nombre_completo, curp,
                                            fecha_nacimiento, lugar_nacimiento, sexo, escolaridad_previa,
                                            acuerdo_rvoe, grupo_ciclo, doc_acta_nacimiento, doc_curp_oficial,
                                            doc_certificado_previo, doc_identificacion, doc_comprobante_domicilio,
                                            estatus_expediente, folio_libro, foja_numero, observaciones_control,
                                            updated_by, updated_at
                                        )
                                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                                        ON CONFLICT (usuario_estudiante) DO UPDATE SET
                                            matricula_oficial = EXCLUDED.matricula_oficial,
                                            nombre_completo = EXCLUDED.nombre_completo,
                                            curp = EXCLUDED.curp,
                                            fecha_nacimiento = EXCLUDED.fecha_nacimiento,
                                            lugar_nacimiento = EXCLUDED.lugar_nacimiento,
                                            sexo = EXCLUDED.sexo,
                                            escolaridad_previa = EXCLUDED.escolaridad_previa,
                                            acuerdo_rvoe = EXCLUDED.acuerdo_rvoe,
                                            grupo_ciclo = EXCLUDED.grupo_ciclo,
                                            doc_acta_nacimiento = EXCLUDED.doc_acta_nacimiento,
                                            doc_curp_oficial = EXCLUDED.doc_curp_oficial,
                                            doc_certificado_previo = EXCLUDED.doc_certificado_previo,
                                            doc_identificacion = EXCLUDED.doc_identificacion,
                                            doc_comprobante_domicilio = EXCLUDED.doc_comprobante_domicilio,
                                            estatus_expediente = EXCLUDED.estatus_expediente,
                                            folio_libro = EXCLUDED.folio_libro,
                                            foja_numero = EXCLUDED.foja_numero,
                                            observaciones_control = EXCLUDED.observaciones_control,
                                            updated_by = EXCLUDED.updated_by,
                                            updated_at = CURRENT_TIMESTAMP;
                                    """, (
                                        est_obj["usuario"], est_obj["matricula"], e_nom.strip(), curp_limpia,
                                        e_nac, e_lug.strip(), e_sexo, e_esc.strip(),
                                        e_acuerdo, e_ciclo.strip(), chk_acta, chk_curp,
                                        chk_cert, chk_id, chk_dom,
                                        estatus_exp_final, e_libro.strip(), e_foja.strip(), e_obs.strip(),
                                        usuario_actual
                                    ))
                            if not ok_curp:
                                st.warning(f"⚠️ Expediente guardado como **{estatus_exp_final}**, pero revisa la CURP: {msg_curp}")
                            else:
                                st.success(f"✅ Expediente de **{e_nom.strip()}** guardado ({estatus_exp_final}).")
                            st.rerun()
                        except Exception as e_save_ex:
                            st.error(f"Error al guardar expediente: {e_save_ex}")
                        finally:
                            c_ex.close()

        if expedientes_list:
            st.markdown("##### 📋 Resumen de Expedientes Integrados")
            df_ex = pd.DataFrame([
                {
                    "Matrícula": x["matricula_oficial"],
                    "Nombre Completo": x["nombre_completo"],
                    "CURP": x["curp"],
                    "Acuerdo RVOE": x["acuerdo_rvoe"],
                    "Libro / Foja": f"{x['folio_libro']} / {x['foja_numero']}",
                    "Estatus": x["estatus_expediente"],
                }
                for x in expedientes_list
            ])
            st.dataframe(df_ex, width="stretch", hide_index=True)

    # ==========================================================================
    # PESTAÑA 3: ACTAS OFICIALES DE CALIFICACIÓN Y ASISTENCIA (PDF + TIMBRE QR)
    # ==========================================================================
    with tab_actas:
        st.markdown("#### 📑 Generación de Acta Oficial de Calificaciones (Escala SEP 5.0–10.0 y Mínimo 80% Asistencia)")
        if not padron_estudiantes:
            st.info("No hay estudiantes activos para generar actas.")
        else:
            ac_map = {a["numero_acuerdo"]: a for a in acuerdos_list}
            ac_opts_acta = list(ac_map.keys()) if ac_map else ["EN-TRAMITE-SEC-SON"]
            doc_opts_acta = [d["nombre"] for d in padron_docentes] if padron_docentes else ["Jacob Zumaya Prianti"]

            ca1, ca2 = st.columns(2)
            with ca1:
                sel_ac_acta = st.selectbox("📜 Acuerdo RVOE:", ac_opts_acta, key="sb_acta_acuerdo")
                in_ciclo_acta = st.text_input("🗓️ Ciclo Escolar:", value="2026-A", key="in_acta_ciclo")
                in_asig_acta = st.text_input("📘 Asignatura / Módulo Evaluado:", value="Academic English Grammar & Applied Discourse I", key="in_acta_asig")
            with ca2:
                sel_niv_acta = st.selectbox("🎯 Nivel CEFR:", ["A1", "A2", "B1", "B2", "C1", "C2"], index=2, key="sb_acta_cefr")
                sel_doc_acta = st.selectbox("🧑‍🏫 Docente Titular que Firma:", doc_opts_acta, key="sb_acta_docente")

            alumnos_nivel = [e for e in padron_estudiantes if sel_niv_acta in str(e["nivel"]).upper()] or padron_estudiantes
            filas_previas_editor = []
            exp_by_u = {x["usuario_estudiante"].lower(): x for x in expedientes_list}
            for al in alumnos_nivel:
                ex_al = exp_by_u.get(al["usuario"].lower(), {})
                filas_previas_editor.append({
                    "Incluir": True,
                    "Usuario": al["usuario"],
                    "Matricula": al["matricula"],
                    "Nombre": ex_al.get("nombre_completo") or al["nombre"],
                    "CURP": ex_al.get("curp") or "",
                    "Asistencia_%": 100.0,
                    "Promedio_CEI_100": 95.0,
                })

            st.caption("Edita el porcentaje de asistencia (mínimo 80% normativo) y promedio CEI (0–100) antes de timbrar el Acta:")
            df_edit_acta = st.data_editor(
                pd.DataFrame(filas_previas_editor),
                width="stretch",
                hide_index=True,
                key="ed_tabla_acta_rvoe"
            )

            if st.button("🔏 Timbrar Acta Oficial RVOE y Generar PDF (SEC Sonora / SEP)", type="primary", width="stretch", key="btn_emitir_acta_rvoe"):
                seleccionados = df_edit_acta[df_edit_acta["Incluir"] == True]
                if seleccionados.empty:
                    st.warning("⚠️ Selecciona al menos un estudiante en la tabla para emitir el Acta.")
                else:
                    filas_pdf_acta = []
                    for _, row_a in seleccionados.iterrows():
                        asist_val = float(row_a.get("Asistencia_%") or 0.0)
                        prom_100 = float(row_a.get("Promedio_CEI_100") or 0.0)
                        cal_sep, cal_letra = convertir_promedio_100_a_sep(prom_100)
                        acreditado = (cal_sep >= 6.0 and asist_val >= 80.0)
                        res_txt = "ACREDITADO" if acreditado else ("NO ACREDITADO (INASISTENCIA)" if asist_val < 80.0 else "NO ACREDITADO")
                        filas_pdf_acta.append({
                            "usuario": str(row_a.get("Usuario") or "").strip(),
                            "matricula": str(row_a.get("Matricula") or "").strip(),
                            "nombre": str(row_a.get("Nombre") or "").strip(),
                            "curp": str(row_a.get("CURP") or "").strip(),
                            "asistencia_pct": asist_val,
                            "calificacion_num": cal_sep,
                            "calificacion_letra": cal_letra,
                            "resultado": res_txt,
                        })

                    ac_info_obj = ac_map.get(sel_ac_acta, {"numero_acuerdo": sel_ac_acta, "nombre_programa": "Programa Oficial de Inglés CEI"})
                    pdf_acta_bytes, folio_acta_gen = generar_pdf_acta_rvoe(
                        acuerdo_info=ac_info_obj,
                        ciclo_escolar=in_ciclo_acta.strip(),
                        asignatura=in_asig_acta.strip(),
                        nivel_cefr=sel_niv_acta,
                        docente_titular=sel_doc_acta,
                        filas_alumnos=filas_pdf_acta,
                        institute_address=institute_address,
                        emisor_nombre=usuario_actual,
                    )

                    c_act = _open_rvoe_pg()
                    if c_act:
                        try:
                            with c_act:
                                with c_act.cursor() as cur:
                                    for idx_f, item_f in enumerate(filas_pdf_acta, start=1):
                                        folio_ind = f"{folio_acta_gen}-{idx_f:02d}"
                                        sello_ind = _generar_sello_acta_rvoe(
                                            folio_ind, sel_ac_acta, item_f["matricula"], str(item_f["calificacion_num"])
                                        )
                                        cur.execute("""
                                            INSERT INTO cei_rvoe_actas (
                                                folio_acta, acuerdo_rvoe, ciclo_escolar, asignatura_modulo,
                                                nivel_cefr, docente_titular, usuario_estudiante, matricula_oficial,
                                                nombre_estudiante, curp_estudiante, asistencia_pct, calificacion_num,
                                                calificacion_letra, resultado, sello_hmac, emitido_por
                                            )
                                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                                        """, (
                                            folio_ind, sel_ac_acta, in_ciclo_acta.strip(), in_asig_acta.strip(),
                                            sel_niv_acta, sel_doc_acta, item_f["usuario"], item_f["matricula"],
                                            item_f["nombre"], item_f["curp"], item_f["asistencia_pct"],
                                            item_f["calificacion_num"], item_f["calificacion_letra"],
                                            item_f["resultado"], sello_ind, usuario_actual
                                        ))
                        except Exception as e_act_db:
                            st.warning(f"⚠️ PDF generado, pero hubo un aviso al guardar filas en PostgreSQL: {e_act_db}")
                        finally:
                            c_act.close()

                    st.session_state["last_acta_rvoe_pdf"] = pdf_acta_bytes
                    st.session_state["last_acta_rvoe_folio"] = folio_acta_gen
                    st.success(f"✅ Acta Oficial **{folio_acta_gen}** timbrada y registrada en Control Escolar.")

        if st.session_state.get("last_acta_rvoe_pdf"):
            f_act_dl = st.session_state.get("last_acta_rvoe_folio", "ACTA-RVOE")
            st.download_button(
                label=f"📥 Descargar Acta Oficial RVOE Timbrada ({f_act_dl}.pdf)",
                data=st.session_state["last_acta_rvoe_pdf"],
                file_name=f"{f_act_dl}.pdf",
                mime="application/pdf",
                type="primary",
                width="stretch",
                key="btn_dl_last_acta_rvoe_pdf"
            )

    # ==========================================================================
    # PESTAÑA 4: LIBROS DE REGISTRO Y EXPORTACIÓN PARA SUPERVISIÓN SEC SONORA / SEP
    # ==========================================================================
    with tab_libros:
        st.markdown("#### 📘 Libros Oficiales de Registro Escolar y Exportación para Inspección SEC / SEP")
        if not actas_list:
            st.info("Aún no se han emitido Actas Oficiales RVOE. Genera la primera en la pestaña **3️⃣ Actas Oficiales y Asistencia**.")
        else:
            df_lib = pd.DataFrame([
                {
                    "Folio Acta": a["folio_acta"],
                    "Acuerdo RVOE": a["acuerdo_rvoe"],
                    "Ciclo": a["ciclo_escolar"],
                    "Asignatura": a["asignatura_modulo"],
                    "CEFR": a["nivel_cefr"],
                    "Matrícula": a["matricula_oficial"],
                    "Estudiante": a["nombre_estudiante"],
                    "CURP": a["curp_estudiante"],
                    "Asistencia": f"{a['asistencia_pct']:.0f}%",
                    "Calif. SEP": f"{a['calificacion_num']:.1f}",
                    "Con Letra": a["calificacion_letra"],
                    "Resultado": a["resultado"],
                    "Docente": a["docente_titular"],
                    "Fecha Emisión": a["fecha_emision"],
                }
                for a in actas_list
            ])
            st.dataframe(df_lib, width="stretch", hide_index=True)

            csv_sec = df_lib.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                label="📥 Exportar Libro Oficial de Calificaciones para SEC Sonora / SEP (CSV / Excel)",
                data=csv_sec,
                file_name=f"Libro_Control_Escolar_RVOE_CEI_{hoy_sonora.strftime('%Y%m%d')}.csv",
                mime="text/csv",
                type="primary",
                width="stretch",
                key="btn_dl_libro_rvoe_csv"
            )

def obtener_modalidad_estudiante_pg(usuario_login: str) -> str:
    """Devuelve 'RVOE_PREPA' si el estudiante está inscrito en Preparatoria RVOE, o 'CURSO_INGLES'."""
    u_clean = str(usuario_login or "").strip()
    if not u_clean:
        return "CURSO_INGLES"
    conn = _open_rvoe_pg()
    if not conn:
        return "CURSO_INGLES"
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT COALESCE(modalidad_programa, 'CURSO_INGLES')
                FROM users_padron
                WHERE LOWER(TRIM(usuario)) = LOWER(TRIM(%s))
                LIMIT 1;
            """, (u_clean,))
            row = cur.fetchone()
            if row and str(row[0] or "").strip().upper() == "RVOE_PREPA":
                return "RVOE_PREPA"
            cur.execute("""
                SELECT 1
                FROM cei_rvoe_expedientes
                WHERE LOWER(TRIM(usuario_estudiante)) = LOWER(TRIM(%s))
                LIMIT 1;
            """, (u_clean,))
            if cur.fetchone():
                return "RVOE_PREPA"
        return "CURSO_INGLES"
    except Exception:
        return "CURSO_INGLES"
    finally:
        try:
            conn.close()
        except Exception:
            pass


def generar_pdf_kardex_alumno_rvoe(
    exp_info: dict,
    actas_alumno: list[dict],
    institute_address: str = "Agua Prieta, Sonora, México",
) -> tuple[bytes, str]:
    """Genera el Kardex / Historial Académico Individual RVOE en PDF tamaño Carta."""
    ahora_loc = datetime.now(ZoneInfo("America/Hermosillo"))
    folio_kdx = f"KDX-RVOE-{ahora_loc.strftime('%Y%m%d')}-{random.randint(1000, 9999)}"
    nombre_al = str(exp_info.get("nombre_completo") or exp_info.get("usuario_estudiante") or "Estudiante").strip()
    mat_al = str(exp_info.get("matricula_oficial") or "S/M").strip()
    curp_al = str(exp_info.get("curp") or "SIN-CURP").strip()
    acuerdo_al = str(exp_info.get("acuerdo_rvoe") or "RVOE-PREPA-SEC-SON").strip()
    ciclo_al = str(exp_info.get("grupo_ciclo") or "2026-A").strip()

    sello_kdx = _generar_sello_acta_rvoe(folio_kdx, acuerdo_al, mat_al, f"{len(actas_alumno)}_MATERIAS")

    pdf = FPDF(orientation="P", unit="mm", format="Letter")
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    pdf.set_fill_color(15, 34, 64)
    pdf.rect(12, 10, 192, 24, style="F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_xy(15, 13)
    pdf.cell(186, 6, _safe_pdf_latin1("CAREER ENGLISH INSTITUTE (CEI) - BACHILLERATO RVOE"), ln=True, align="C")
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_x(15)
    pdf.cell(186, 5, _safe_pdf_latin1("KARDEX ACADEMICO OFICIAL DE ESTUDIOS (SEC SONORA / SEP)"), ln=True, align="C")
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_x(15)
    pdf.cell(186, 4.5, _safe_pdf_latin1(institute_address), ln=True, align="C")

    pdf.set_text_color(20, 25, 35)
    pdf.set_fill_color(244, 247, 252)
    pdf.set_draw_color(180, 195, 215)
    pdf.rect(12, 37, 192, 26, style="FD")

    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_xy(15, 39.5)
    pdf.cell(110, 5, _safe_pdf_latin1(f"Estudiante: {nombre_al[:45]}"))
    pdf.cell(75, 5, _safe_pdf_latin1(f"Matricula: {mat_al}"), ln=True)

    pdf.set_x(15)
    pdf.cell(110, 5, _safe_pdf_latin1(f"CURP: {curp_al}"))
    pdf.cell(75, 5, _safe_pdf_latin1(f"Acuerdo RVOE: {acuerdo_al}"), ln=True)

    pdf.set_x(15)
    pdf.cell(110, 5, _safe_pdf_latin1(f"Ciclo / Generacion: {ciclo_al}"))
    pdf.cell(75, 5, _safe_pdf_latin1(f"Folio Kardex: {folio_kdx}"), ln=True)

    pdf.set_x(15)
    pdf.set_font("Helvetica", "", 8)
    pdf.cell(185, 5, _safe_pdf_latin1(f"Fecha de Expedicion: {ahora_loc.strftime('%Y-%m-%d %H:%M:%S')}"), ln=True)

    pdf.set_xy(12, 67)
    pdf.set_fill_color(26, 48, 84)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.8)
    w_cols = (14, 24, 68, 18, 18, 22, 28)
    headers = ("No.", "Ciclo", "Asignatura / Modulo", "CEFR", "Asist.", "Calif. SEP", "Resultado")
    for w_c, h_txt in zip(w_cols, headers):
        pdf.cell(w_c, 7, _safe_pdf_latin1(h_txt), border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", "", 7.5)
    suma_cal = 0.0
    for idx_m, mat_row in enumerate(actas_alumno, start=1):
        pdf.set_fill_color(248, 250, 253) if idx_m % 2 == 0 else pdf.set_fill_color(255, 255, 255)
        pdf.set_x(12)
        c_num = float(mat_row.get("calificacion_num") or 0.0)
        suma_cal += c_num
        vals = (
            str(idx_m),
            str(mat_row.get("ciclo_escolar") or "")[:12],
            str(mat_row.get("asignatura_modulo") or "")[:40],
            str(mat_row.get("nivel_cefr") or "B1")[:6],
            f"{float(mat_row.get('asistencia_pct') or 100.0):.0f}%",
            f"{c_num:.1f}",
            str(mat_row.get("resultado") or "ACREDITADO")[:18],
        )
        aligns = ("C", "C", "L", "C", "C", "C", "C")
        for w_c, v_c, a_c in zip(w_cols, vals, aligns):
            pdf.cell(w_c, 6.2, _safe_pdf_latin1(v_c), border=1, align=a_c, fill=True)
        pdf.ln()

    prom_gral = round(suma_cal / len(actas_alumno), 2) if actas_alumno else 0.0
    pdf.set_x(12)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_fill_color(235, 242, 252)
    pdf.cell(142, 7, _safe_pdf_latin1("PROMEDIO GENERAL ACUMULADO (ESCALA OFICIAL SEP 5.0 - 10.0):"), border=1, align="R", fill=True)
    pdf.cell(50, 7, _safe_pdf_latin1(f"{prom_gral:.2f}"), border=1, align="C", fill=True)
    pdf.ln(14)

    url_verif = f"https://streamlit.app{folio_kdx}"
    qr_buf = io.BytesIO()
    qrcode.make(url_verif).save(qr_buf, format="PNG")
    qr_buf.seek(0)

    y_s = pdf.get_y()
    pdf.image(qr_buf, x=14, y=y_s, w=22)
    pdf.set_xy(39, y_s + 1)
    pdf.set_font("Helvetica", "B", 7.5)
    pdf.cell(160, 4, _safe_pdf_latin1("VALIDACION CRIPTOGRAFICA CONTROL ESCOLAR RVOE (HMAC-SHA256)"), ln=True)
    pdf.set_x(39)
    pdf.set_font("Helvetica", "", 7)
    pdf.multi_cell(
        162, 3.8,
        _safe_pdf_latin1(
            f"Folio Kardex: {folio_kdx} | Acuerdo RVOE: {acuerdo_al} | Sello: {sello_kdx}\n"
            f"Verificacion en linea: {url_verif}"
        )
    )
    return bytes(pdf.output()), folio_kdx
def render_portal_estudiante_prepa_rvoe(
    usuario_estudiante: str,
    institute_address: str = "Agua Prieta, Sonora, México",
):
    """Renderiza el Portal Académico exclusivo para estudiantes de Bachillerato / Preparatoria RVOE."""
    _ensure_rvoe_tables()
    u_clean = str(usuario_estudiante or "").strip()
    if not u_clean:
        return

    exp_info = {
        "usuario_estudiante": u_clean,
        "matricula_oficial": "",
        "nombre_completo": u_clean,
        "curp": "",
        "acuerdo_rvoe": "RVOE-PREPA-SEC-SON",
        "grupo_ciclo": "2026-A",
        "doc_acta_nacimiento": False,
        "doc_curp_oficial": False,
        "doc_certificado_previo": False,
        "doc_identificacion": False,
        "doc_comprobante_domicilio": False,
        "estatus_expediente": "Incompleto / En Revisión",
        "folio_libro": "L-01",
        "foja_numero": "Pendiente",
    }
    actas_alumno = []

    conn = _open_rvoe_pg()
    if conn:
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT matricula_oficial, nombre_completo, curp, acuerdo_rvoe, grupo_ciclo,
                           doc_acta_nacimiento, doc_curp_oficial, doc_certificado_previo,
                           doc_identificacion, doc_comprobante_domicilio, estatus_expediente,
                           folio_libro, foja_numero
                    FROM cei_rvoe_expedientes
                    WHERE LOWER(TRIM(usuario_estudiante)) = LOWER(TRIM(%s))
                    LIMIT 1;
                """, (u_clean,))
                row_e = cur.fetchone()
                if row_e:
                    (
                        m_of, n_com, c_curp, ac_rv, grp_c,
                        d_act, d_curp, d_cert, d_id, d_dom,
                        est_ex, f_lib, f_foj
                    ) = row_e
                    exp_info.update({
                        "matricula_oficial": m_of or "",
                        "nombre_completo": n_com or u_clean,
                        "curp": c_curp or "",
                        "acuerdo_rvoe": ac_rv or "RVOE-PREPA-SEC-SON",
                        "grupo_ciclo": grp_c or "2026-A",
                        "doc_acta_nacimiento": bool(d_act),
                        "doc_curp_oficial": bool(d_curp),
                        "doc_certificado_previo": bool(d_cert),
                        "doc_identificacion": bool(d_id),
                        "doc_comprobante_domicilio": bool(d_dom),
                        "estatus_expediente": est_ex or "Incompleto / En Revisión",
                        "folio_libro": f_lib or "L-01",
                        "foja_numero": f_foj or "Pendiente",
                    })

                cur.execute("""
                    SELECT folio_acta, acuerdo_rvoe, ciclo_escolar, asignatura_modulo,
                           nivel_cefr, docente_titular, asistencia_pct, calificacion_num,
                           calificacion_letra, resultado, fecha_emision
                    FROM cei_rvoe_actas
                    WHERE LOWER(TRIM(usuario_estudiante)) = LOWER(TRIM(%s))
                    ORDER BY id ASC;
                """, (u_clean,))
                for r_a in cur.fetchall():
                    (
                        fa, ac, ci, asig, niv, doc, asis, cal, let, res, fec
                    ) = r_a
                    actas_alumno.append({
                        "folio_acta": fa,
                        "acuerdo_rvoe": ac,
                        "ciclo_escolar": ci,
                        "asignatura_modulo": asig,
                        "nivel_cefr": niv,
                        "docente_titular": doc,
                        "asistencia_pct": float(asis or 100.0),
                        "calificacion_num": float(cal or 0.0),
                        "calificacion_letra": let or "",
                        "resultado": res or "ACREDITADO",
                        "fecha_emision": str(fec or "")[:10],
                    })
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    with st.container(border=True):
        st.markdown("### 🏛️ Bachillerato / Preparatoria con RVOE (SEC Sonora / SEP)")
        st.caption(
            f"**Titular:** {exp_info['nombre_completo']}  •  "
            f"**Acuerdo RVOE:** `{exp_info['acuerdo_rvoe']}`  •  "
            f"**Ciclo:** `{exp_info['grupo_ciclo']}`  •  "
            f"**Libro / Foja:** `{exp_info['folio_libro']} / {exp_info['foja_numero']}`"
        )

        prom_sep = (
            round(sum(x["calificacion_num"] for x in actas_alumno) / len(actas_alumno), 2)
            if actas_alumno else 0.0
        )
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("🗂️ Expediente SEP", exp_info["estatus_expediente"])
        m2.metric("🆔 CURP RENAPO", exp_info["curp"] or "Pendiente")
        m3.metric("📘 Materias Acreditadas", f"{len(actas_alumno)}")
        m4.metric("🏆 Promedio SEP", f"{prom_sep:.2f} / 10.0")

        tab_campus, tab_kdx, tab_docs, tab_plan = st.tabs([
            "🎒 1. Aulas, Entregables y Examen Oficial SEP",
            "📑 2. Mi Kárdex y Calificaciones Oficiales",
            "📎 3. Estado de mi Expediente Documental",
            "📚 4. Mapa Curricular (Plan Cuatrimestral 2 Años)"
        ])

        with tab_campus:
            from modules.rvoe_campus_alumno import render_rvoe_campus_alumno
            render_rvoe_campus_alumno(usuario_actual=u_clean, rol_actual="Estudiante", is_owner=False)

        with tab_kdx:
            if not actas_alumno:
                st.info(
                    "ℹ️ Aún no tienes actas oficiales timbradas en el ciclo actual. "
                    "Continúa completando tus módulos y lecciones para que Control Escolar genere tu primera Acta RVOE."
                )
            else:
                df_kdx = pd.DataFrame([
                    {
                        "Folio Acta": x["folio_acta"],
                        "Ciclo": x["ciclo_escolar"],
                        "Asignatura / Módulo": x["asignatura_modulo"],
                        "CEFR": x["nivel_cefr"],
                        "Asistencia": f"{x['asistencia_pct']:.0f}%",
                        "Calif. SEP": f"{x['calificacion_num']:.1f}",
                        "Letra": x["calificacion_letra"],
                        "Resultado": x["resultado"],
                        "Fecha": x["fecha_emision"],
                    }
                    for x in actas_alumno
                ])
                st.dataframe(df_kdx, width="stretch", hide_index=True)

                kdx_bytes, kdx_folio = generar_pdf_kardex_alumno_rvoe(
                    exp_info=exp_info,
                    actas_alumno=actas_alumno,
                    institute_address=institute_address,
                )
                st.download_button(
                    label=f"📥 Descargar Kárdex Oficial RVOE con Sello QR ({kdx_folio}.pdf)",
                    data=kdx_bytes,
                    file_name=f"Kardex_RVOE_{u_clean}_{kdx_folio}.pdf",
                    mime="application/pdf",
                    type="primary",
                    width="stretch",
                    key=f"btn_dl_kardex_student_{u_clean}"
                )

        with tab_docs:
            st.markdown("##### 📎 Cotejo de Documentos Obligatorios (Normativa SEC Sonora / SEP)")
            docs_checklist = [
                ("Acta de Nacimiento (Original / Certificada)", exp_info["doc_acta_nacimiento"]),
                ("CURP Oficial RENAPO (18 caracteres)", exp_info["doc_curp_oficial"]),
                ("Certificado Total de Secundaria", exp_info["doc_certificado_previo"]),
                ("Identificación Oficial Vigente", exp_info["doc_identificacion"]),
                ("Comprobante de Domicilio Reciente", exp_info["doc_comprobante_domicilio"]),
            ]
            for lbl_doc, ok_doc in docs_checklist:
                st.markdown(f"{'✅' if ok_doc else '⏳'} **{lbl_doc}** — {'Validado en expediente' if ok_doc else 'Pendiente de entrega en Control Escolar'}")

        with tab_plan:
            st.markdown("##### 📚 Plan de Estudios Bachillerato General Bilingüe RVOE (6 Cuatrimestres = 2 Años)")
            st.info(
                "Tu programa integra las asignaturas oficiales del Marco Curricular Común (MCCEMS / Acuerdo 450) "
                "en **modalidad cuatrimestral de 2 años (6 cuatrimestres de 4 meses cada uno)** junto con "
                "certificación progresiva de Lengua Inglesa (**CEFR A1 → B2/C1**) 24/7:\n\n"
                "- **Área Comunicación:** Lengua Inglesa I–VI (Gramática Aplicada, Lectura Académica, Comprensión Auditiva y Expresión Oral con IA), Lengua y Comunicación.\n"
                "- **Área Matemáticas y Ciencias:** Pensamiento Matemático I–III, La Materia y sus Interacciones, Conservación de la Energía y Organismos.\n"
                "- **Área Ciencias Sociales y Humanidades:** Ciencias Sociales I–III, Humanidades I–III, Conciencia Histórica y Metodología APA 7."
            )
