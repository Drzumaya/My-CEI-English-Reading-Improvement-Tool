# ==============================================================================
# asistencia_cei.py — SISTEMA ACADÉMICO DE PASE DE LISTA Y ASISTENCIA CEI / RVOE
# Career English Institute (CEI) • Agua Prieta, Sonora, México
# ==============================================================================
import hashlib
import hmac
import io
import os
import random
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import qrcode
import streamlit as st
from fpdf import FPDF

try:
    import psycopg
except Exception:
    psycopg = None


ESTADOS_ASISTENCIA = {
    "Presente": {"sigla": "P", "peso": 1.0, "emoji": "✅"},
    "Retardo": {"sigla": "R", "peso": 0.80, "emoji": "⏰"},
    "Justificada": {"sigla": "J", "peso": 1.0, "emoji": "📄"},
    "Falta": {"sigla": "F", "peso": 0.0, "emoji": "❌"},
}


def _open_asist_pg():
    """Reutiliza la conexión PostgreSQL activa de CEI."""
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

    candidatos = []

    def _scan(obj):
        if isinstance(obj, str):
            s = obj.strip()
            if s.startswith("postgres://") or s.startswith("postgresql://"):
                candidatos.append(s)
        elif hasattr(obj, "items"):
            for _, v in obj.items():
                _scan(v)

    try:
        _scan(st.secrets)
    except Exception:
        pass

    for db_url in dict.fromkeys(candidatos):
        try:
            c_str = db_url if "sslmode=" in db_url else (f"{db_url}&sslmode=require" if "?" in db_url else f"{db_url}?sslmode=require")
            return psycopg.connect(c_str, connect_timeout=8)
        except Exception:
            try:
                return psycopg.connect(db_url, connect_timeout=8)
            except Exception:
                continue
    return None


def ensure_asistencia_schema_y_permiso():
    """Crea la tabla de pase de lista y registra la capacidad Pasar_Lista_Asistencia en RBAC."""
    conn = _open_asist_pg()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_asistencia_pase_lista (
                        id SERIAL PRIMARY KEY,
                        folio_sesion TEXT NOT NULL,
                        fecha_sesion DATE NOT NULL,
                        hora_registro TIME WITHOUT TIME ZONE DEFAULT CURRENT_TIME,
                        docente_usuario TEXT NOT NULL,
                        usuario_estudiante TEXT NOT NULL,
                        matricula_estudiante TEXT DEFAULT '',
                        nombre_estudiante TEXT NOT NULL,
                        nivel_cefr TEXT DEFAULT 'B1',
                        modalidad_programa TEXT DEFAULT 'CURSO_INGLES',
                        asignatura_modulo TEXT DEFAULT 'Sesión Regular CEI',
                        estatus_asistencia TEXT NOT NULL DEFAULT 'Presente',
                        puntaje_sesion NUMERIC(5,2) DEFAULT 100.0,
                        observacion_docente TEXT DEFAULT '',
                        updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE (fecha_sesion, asignatura_modulo, usuario_estudiante)
                    );
                """)
                # Añadir columna Pasar_Lista_Asistencia a permissions_matrix si existe
                cur.execute("""
                    DO $$
                    BEGIN
                        IF EXISTS (
                            SELECT 1 FROM information_schema.tables
                            WHERE table_name = 'permissions_matrix'
                        ) THEN
                            ALTER TABLE permissions_matrix
                            ADD COLUMN IF NOT EXISTS "Pasar_Lista_Asistencia" BOOLEAN DEFAULT FALSE;

                            UPDATE permissions_matrix
                            SET "Pasar_Lista_Asistencia" = TRUE
                            WHERE LOWER(TRIM(perfil)) IN ('total', 'owner', 'administrador', 'admin', 'docente', 'teacher');
                        END IF;
                    END $$;
                """)
        return True
    except Exception:
        return False
    finally:
        try:
            conn.close()
        except Exception:
            pass


def calcular_metricas_asistencia_estudiante(usuario_estudiante: str) -> dict:
    """Algoritmo académico de cálculo de asistencia (Presente=100%, Justificada=100%, Retardo=80%, Falta=0%)."""
    ensure_asistencia_schema_y_permiso()
    u_clean = str(usuario_estudiante or "").strip()
    res = {
        "total_sesiones": 0,
        "presentes": 0,
        "retardos": 0,
        "justificadas": 0,
        "faltas": 0,
        "porcentaje_asistencia": 100.0,
        "cumple_minimo_rvoe": True,
        "semaforo": "🟢 Óptimo (≥ 90%)",
        "historial": [],
    }
    if not u_clean:
        return res

    conn = _open_asist_pg()
    if not conn:
        return res
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT folio_sesion, fecha_sesion, asignatura_modulo, nivel_cefr,
                       docente_usuario, estatus_asistencia, puntaje_sesion,
                       COALESCE(observacion_docente, '')
                FROM cei_asistencia_pase_lista
                WHERE LOWER(TRIM(usuario_estudiante)) = LOWER(TRIM(%s))
                ORDER BY fecha_sesion DESC, id DESC;
            """, (u_clean,))
            rows = cur.fetchall()
            if not rows:
                return res

            suma_pts = 0.0
            for r in rows:
                f_ses, fec_s, asig_s, niv_s, doc_s, est_s, pts_s, obs_s = r
                est_norm = str(est_s or "Presente").strip()
                peso_map = ESTADOS_ASISTENCIA.get(est_norm, {"peso": 1.0})["peso"]
                pts_val = float(pts_s) if pts_s is not None else round(peso_map * 100.0, 2)
                suma_pts += pts_val

                if est_norm == "Presente":
                    res["presentes"] += 1
                elif est_norm == "Retardo":
                    res["retardos"] += 1
                elif est_norm == "Justificada":
                    res["justificadas"] += 1
                else:
                    res["faltas"] += 1

                res["historial"].append({
                    "Folio Sesión": f_ses,
                    "Fecha": str(fec_s),
                    "Módulo / Asignatura": asig_s,
                    "CEFR": niv_s,
                    "Estatus": f"{ESTADOS_ASISTENCIA.get(est_norm, {}).get('emoji', '•')} {est_norm}",
                    "Valor %": f"{pts_val:.0f}%",
                    "Docente": doc_s,
                    "Observación": obs_s,
                })

            total_s = len(rows)
            pct_final = round(suma_pts / total_s, 1) if total_s > 0 else 100.0
            res["total_sesiones"] = total_s
            res["porcentaje_asistencia"] = pct_final
            res["cumple_minimo_rvoe"] = (pct_final >= 80.0)
            if pct_final >= 90.0:
                res["semaforo"] = "🟢 Óptimo (≥ 90%)"
            elif pct_final >= 80.0:
                res["semaforo"] = "🟡 Preventivo (80% – 89.9%)"
            else:
                res["semaforo"] = "🔴 Riesgo Normativo (< 80% RVOE)"
        return res
    except Exception:
        return res
    finally:
        try:
            conn.close()
        except Exception:
            pass
def _safe_lat1(txt: str) -> str:
    s = str(txt or "")
    for k, v in {"—": "-", "–": "-", "•": "*", "…": "..."}.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "replace").decode("latin-1")


def verificar_alerta_pase_lista_15min(docente_usuario: str, hora_inicio_clase_str: str = "") -> dict:
    """Comprueba si ya pasaron >= 15 min desde el inicio de clase y el docente aún no pasa lista hoy."""
    ensure_asistencia_schema_y_permiso()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    hoy_dt = ahora_son.date()
    doc_clean = str(docente_usuario or "").strip()

    # Determinar hora de inicio de la clase actual (si no se especifica, toma el inicio de la hora en curso)
    if hora_inicio_clase_str and ":" in hora_inicio_clase_str:
        try:
            hh, mm = [int(x) for x in hora_inicio_clase_str.split(":")[:2]]
            inicio_clase = ahora_son.replace(hour=hh, minute=mm, second=0, microsecond=0)
        except Exception:
            inicio_clase = ahora_son.replace(minute=0, second=0, microsecond=0)
    else:
        inicio_clase = ahora_son.replace(minute=0, second=0, microsecond=0)

    minutos_transcurridos = int((ahora_son - inicio_clase).total_seconds() // 60)
    ya_paso_lista_hoy = False

    if doc_clean:
        conn = _open_asist_pg()
        if conn:
            try:
                with conn.cursor() as cur:
                    cur.execute("""
                        SELECT COUNT(*)
                        FROM cei_asistencia_pase_lista
                        WHERE fecha_sesion = %s
                          AND LOWER(TRIM(docente_usuario)) = LOWER(TRIM(%s));
                    """, (hoy_dt, doc_clean))
                    cnt = cur.fetchone()
                    ya_paso_lista_hoy = bool(cnt and int(cnt or 0) > 0)
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

    mostrar_alerta = (not ya_paso_lista_hoy) and (minutos_transcurridos >= 15)
    return {
        "mostrar_alerta": mostrar_alerta,
        "ya_paso_lista_hoy": ya_paso_lista_hoy,
        "minutos_transcurridos": max(0, minutos_transcurridos),
        "hora_inicio": inicio_clase.strftime("%H:%M"),
        "hora_actual": ahora_son.strftime("%H:%M"),
        "fecha_hoy": str(hoy_dt),
    }


def render_banner_recordatorio_15min(docente_usuario: str, key_prefix: str = "doc_15m"):
    """Muestra el banner de recordatorio automático cuando han transcurrido >= 15 min de clase sin pase de lista."""
    hora_prog = st.session_state.get("hora_inicio_clase_docente", "")
    info_al = verificar_alerta_pase_lista_15min(docente_usuario, hora_prog)
    if info_al["mostrar_alerta"]:
        st.warning(
            f"⏰ **RECORDATORIO ACADÉMICO (+{info_al['minutos_transcurridos']} min de clase):** "
            f"La sesión inició a las **`{info_al['hora_inicio']} hrs`** (hora actual `{info_al['hora_actual']}`) "
            f"y aún no se ha registrado el **Pase de Lista** del día **`{info_al['fecha_hoy']}`**."
        )


def generar_pdf_lista_asistencia(
    folio_sesion: str,
    fecha_sesion: str,
    docente_nombre: str,
    asignatura: str,
    nivel_cefr: str,
    filas_asistencia: list[dict],
    institute_address: str = "Agua Prieta, Sonora, México",
) -> bytes:
    """Genera el Acta Oficial de Pase de Lista en PDF tamaño Carta con sello QR."""
    pdf = FPDF(orientation="P", unit="mm", format="Letter")
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    pdf.set_fill_color(15, 34, 64)
    pdf.rect(12, 10, 192, 22, style="F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 12.5)
    pdf.set_xy(15, 13)
    pdf.cell(186, 6, _safe_lat1("CAREER ENGLISH INSTITUTE (CEI) - CONTROL DE ASISTENCIA"), ln=True, align="C")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_x(15)
    pdf.cell(186, 5, _safe_lat1(f"REGISTRO OFICIAL DE PASE DE LISTA Y PUNTUALIDAD | {institute_address}"), ln=True, align="C")

    pdf.set_text_color(20, 25, 35)
    pdf.set_fill_color(244, 247, 252)
    pdf.rect(12, 35, 192, 20, style="FD")
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_xy(15, 37.5)
    pdf.cell(95, 5, _safe_lat1(f"Folio Sesion: {folio_sesion}"))
    pdf.cell(90, 5, _safe_lat1(f"Fecha de Clase: {fecha_sesion}"), ln=True)
    pdf.set_x(15)
    pdf.cell(95, 5, _safe_lat1(f"Modulo / Asignatura: {asignatura[:42]} ({nivel_cefr})"))
    pdf.cell(90, 5, _safe_lat1(f"Docente Titular: {docente_nombre[:36]}"), ln=True)
    pdf.set_x(15)
    pdf.set_font("Helvetica", "", 7.8)
    pdf.cell(185, 4.5, _safe_lat1("Criterio Normativo: Presente=100% | Justificada=100% | Retardo=80% | Falta=0% (Minimo RVOE: 80%)"), ln=True)

    pdf.set_xy(12, 58)
    pdf.set_fill_color(26, 48, 84)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 8)
    w_cols = (12, 28, 62, 26, 18, 46)
    headers = ("No.", "Matricula", "Nombre del Estudiante", "Asistencia", "Valor", "Observacion Docente")
    for w_c, h_t in zip(w_cols, headers):
        pdf.cell(w_c, 7, _safe_lat1(h_t), border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", "", 7.8)
    for idx_r, row_r in enumerate(filas_asistencia, start=1):
        pdf.set_fill_color(248, 250, 253) if idx_r % 2 == 0 else pdf.set_fill_color(255, 255, 255)
        pdf.set_x(12)
        vals = (
            str(idx_r),
            str(row_r.get("matricula") or "S/M")[:16],
            str(row_r.get("nombre") or "")[:36],
            str(row_r.get("estatus") or "Presente"),
            f"{float(row_r.get('puntaje') or 100.0):.0f}%",
            str(row_r.get("observacion") or "")[:28],
        )
        aligns = ("C", "C", "L", "C", "C", "L")
        for w_c, v_c, a_c in zip(w_cols, vals, aligns):
            pdf.cell(w_c, 6.2, _safe_lat1(v_c), border=1, align=a_c, fill=True)
        pdf.ln()

    pdf.ln(14)
    y_f = pdf.get_y()
    pdf.line(68, y_f + 10, 144, y_f + 10)
    pdf.set_xy(68, y_f + 11.5)
    pdf.set_font("Helvetica", "B", 8)
    pdf.cell(76, 4.5, _safe_lat1(docente_nombre[:38]), align="C", ln=True)
    pdf.set_x(68)
    pdf.set_font("Helvetica", "", 7.5)
    pdf.cell(76, 4, _safe_lat1("FIRMA DEL DOCENTE TITULAR"), align="C")

    return bytes(pdf.output())
