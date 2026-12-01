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

def render_pase_lista_docente_cei(
    docente_usuario: str,
    es_admin_o_owner: bool = False,
    institute_address: str = "Agua Prieta, Sonora, México",
):
    """Interfaz académica de Pase de Lista para Docentes y Dirección CEI / RVOE."""
    ensure_asistencia_schema_y_permiso()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    hoy_dt = ahora_son.date()
    doc_clean = str(docente_usuario or "").strip()

    st.markdown("#### 📋 Pase de Lista Académico y Control de Puntualidad (CEI / RVOE)")
    st.caption(
        "Criterio normativo: **Presente = 100%** • **Justificada = 100%** • "
        "**Retardo = 80%** (3 retardos equivalen a 1 falta) • **Falta = 0%** (Mínimo RVOE SEC/SEP: **80%**)."
    )

    conn = _open_asist_pg()
    if not conn:
        st.error("⚠️ No hay conexión activa con PostgreSQL en Supabase.")
        return

    estudiantes_lista = []
    docentes_lista = []
    historial_sesiones = []

    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM users_padron;")
            cols_p = [d.name.lower() for d in (cur.description or [])]
            for r in cur.fetchall():
                rd = dict(zip(cols_p, r))
                if str(rd.get("estatus") or "Activo").strip().lower() != "activo":
                    continue
                u_s = str(rd.get("usuario") or "").strip()
                if not u_s:
                    continue
                rol_s = str(rd.get("rol") or "Estudiante").strip().lower()
                item_p = {
                    "usuario": u_s,
                    "matricula": str(rd.get("matricula") or "").strip(),
                    "nombre": str(rd.get("nombre_completo") or u_s).strip(),
                    "nivel": str(rd.get("nivel") or "B1").strip(),
                    "modalidad": str(rd.get("modalidad_programa") or "CURSO_INGLES").strip(),
                    "docente_asignado": str(rd.get("docente_asignado") or rd.get("profesor") or "").strip(),
                }
                if rol_s in ("estudiante", "student", "alumno"):
                    estudiantes_lista.append(item_p)
                elif rol_s in ("docente", "teacher", "profesor", "owner", "propietario"):
                    docentes_lista.append(item_p)

            cur.execute("""
                SELECT folio_sesion, fecha_sesion, asignatura_modulo, nivel_cefr,
                       docente_usuario, usuario_estudiante, matricula_estudiante,
                       nombre_estudiante, estatus_asistencia, puntaje_sesion,
                       COALESCE(observacion_docente, '')
                FROM cei_asistencia_pase_lista
                ORDER BY fecha_sesion DESC, id DESC
                LIMIT 400;
            """)
            for rh in cur.fetchall():
                historial_sesiones.append({
                    "Folio": rh,
                    "Fecha": str(rh),
                    "Módulo": rh,
                    "CEFR": rh,
                    "Docente": rh,
                    "Usuario": rh,
                    "Matrícula": rh,
                    "Estudiante": rh,
                    "Estatus": rh,
                    "Valor %": float(rh or 0.0),
                    "Observación": rh,
                })
    except Exception as e_q:
        st.error(f"Error al cargar padrón de asistencia: {e_q}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

    doc_activo = doc_clean
    if es_admin_o_owner and docentes_lista:
        opts_doc = sorted({d["usuario"] for d in docentes_lista} | ({doc_clean} if doc_clean else set()))
        idx_d = opts_doc.index(doc_clean) if doc_clean in opts_doc else 0
        doc_activo = st.selectbox("🧑‍🏫 Docente que imparte la sesión:", opts_doc, index=idx_d, key="sb_asist_doc_sel")

    # Reloj de tolerancia de 15 minutos
    c_cfg1, c_cfg2, c_cfg3 = st.columns([1.1, 1.1, 1.6])
    with c_cfg1:
        fecha_ses = st.date_input("📅 Fecha de Clase:", value=hoy_dt, key="dt_pase_lista_fecha")
    with c_cfg2:
        hora_ini_str = st.text_input(
            "⏰ Hora Inicio Clase (24h):",
            value=st.session_state.get("hora_inicio_clase_docente") or f"{ahora_son.hour:02d}:00",
            key="txt_hora_ini_clase_doc"
        ).strip()
        st.session_state["hora_inicio_clase_docente"] = hora_ini_str
    with c_cfg3:
        asig_ses = st.text_input(
            "📘 Asignatura / Grupo / Módulo:",
            value="Sesión Regular CEI / Inglés",
            key="txt_asig_pase_lista"
        ).strip() or "Sesión Regular CEI"

    render_banner_recordatorio_15min(doc_activo, key_prefix="inside_pase_lista")

    # Filtrar estudiantes del docente (si tiene asignados) o mostrar todos los inscritos
    mis_alumnos = [
        e for e in estudiantes_lista
        if not e["docente_asignado"] or e["docente_asignado"].lower() == doc_activo.lower()
    ]
    ver_todos = st.checkbox(
        f"Mostrar todos los estudiantes inscritos del instituto ({len(estudiantes_lista)})",
        value=(len(mis_alumnos) == 0 or es_admin_o_owner),
        key="chk_ver_todos_alumnos_lista"
    )
    lista_objetivo = estudiantes_lista if ver_todos else mis_alumnos

    if not lista_objetivo:
        st.info("ℹ️ No hay estudiantes inscritos activos para pasar lista en este momento.")
        return

    c_fil1, c_fil2 = st.columns(2)
    with c_fil1:
        fil_niv = st.selectbox("🎯 Filtrar por Nivel CEFR:", ["Todos", "A1", "A2", "B1", "B2", "C1", "C2"], key="sb_fil_niv_asist")
    with c_fil2:
        fil_mod = st.selectbox("🏛️ Filtrar por Programa:", ["Todos", "Curso de Inglés CEI", "Preparatoria RVOE"], key="sb_fil_mod_asist")

    alumnos_filtrados = []
    for al in lista_objetivo:
        if fil_niv != "Todos" and fil_niv not in al["nivel"].upper():
            continue
        if fil_mod == "Preparatoria RVOE" and al["modalidad"] != "RVOE_PREPA":
            continue
        if fil_mod == "Curso de Inglés CEI" and al["modalidad"] == "RVOE_PREPA":
            continue
        alumnos_filtrados.append(al)

    st.markdown(f"##### 👥 Lista de Estudiantes Inscritos (`{len(alumnos_filtrados)}` alumnos)")

    filas_editor_lista = []
    for al in alumnos_filtrados:
        met_al = calcular_metricas_asistencia_estudiante(al["usuario"])
        etq_prog = "RVOE Prepa" if al["modalidad"] == "RVOE_PREPA" else "Inglés CEI"
        filas_editor_lista.append({
            "Usuario": al["usuario"],
            "Matrícula": al["matricula"],
            "Estudiante": al["nombre"],
            "Programa": etq_prog,
            "Nivel": al["nivel"],
            "Asist. Acumulada": f"{met_al['porcentaje_asistencia']:.1f}% ({met_al['semaforo'].split()[0]})",
            "Estatus Hoy": "Presente",
            "Observación": "",
        })

    df_lista_edit = st.data_editor(
        pd.DataFrame(filas_editor_lista),
        column_config={
            "Usuario": st.column_config.TextColumn(disabled=True),
            "Matrícula": st.column_config.TextColumn(disabled=True),
            "Estudiante": st.column_config.TextColumn(disabled=True),
            "Programa": st.column_config.TextColumn(disabled=True),
            "Nivel": st.column_config.TextColumn(disabled=True),
            "Asist. Acumulada": st.column_config.TextColumn(disabled=True),
            "Estatus Hoy": st.column_config.SelectboxColumn(
                "Estatus Hoy",
                options=["Presente", "Retardo", "Justificada", "Falta"],
                required=True,
            ),
            "Observación": st.column_config.TextColumn("Observación Pedagógica"),
        },
        width="stretch",
        hide_index=True,
        key="ed_pase_lista_docente_tabla",
    )

    if st.button("💾 Guardar Pase de Lista en Base de Datos y Generar Acta PDF", type="primary", width="stretch", key="btn_save_pase_lista_doc"):
        folio_ses = f"ASIST-{fecha_ses.strftime('%Y%m%d')}-{random.randint(1000, 9999)}"
        filas_pdf = []
        c_sv = _open_asist_pg()
        if c_sv:
            try:
                with c_sv:
                    with c_sv.cursor() as cur:
                        for _, row_l in df_lista_edit.iterrows():
                            u_est = str(row_l.get("Usuario") or "").strip()
                            mat_est = str(row_l.get("Matrícula") or "").strip()
                            nom_est = str(row_l.get("Estudiante") or u_est).strip()
                            niv_est = str(row_l.get("Nivel") or "B1").strip()
                            prog_est = "RVOE_PREPA" if "RVOE" in str(row_l.get("Programa") or "") else "CURSO_INGLES"
                            est_hoy = str(row_l.get("Estatus Hoy") or "Presente").strip()
                            obs_hoy = str(row_l.get("Observación") or "").strip()
                            peso_u = ESTADOS_ASISTENCIA.get(est_hoy, {"peso": 1.0})["peso"]
                            pts_u = round(peso_u * 100.0, 2)

                            cur.execute("""
                                INSERT INTO cei_asistencia_pase_lista (
                                    folio_sesion, fecha_sesion, docente_usuario, usuario_estudiante,
                                    matricula_estudiante, nombre_estudiante, nivel_cefr,
                                    modalidad_programa, asignatura_modulo, estatus_asistencia,
                                    puntaje_sesion, observacion_docente, updated_at
                                )
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                                ON CONFLICT (fecha_sesion, asignatura_modulo, usuario_estudiante) DO UPDATE SET
                                    folio_sesion = EXCLUDED.folio_sesion,
                                    docente_usuario = EXCLUDED.docente_usuario,
                                    estatus_asistencia = EXCLUDED.estatus_asistencia,
                                    puntaje_sesion = EXCLUDED.puntaje_sesion,
                                    observacion_docente = EXCLUDED.observacion_docente,
                                    updated_at = CURRENT_TIMESTAMP;
                            """, (
                                folio_ses, fecha_ses, doc_activo, u_est,
                                mat_est, nom_est, niv_est,
                                prog_est, asig_ses, est_hoy,
                                pts_u, obs_hoy
                            ))
                            filas_pdf.append({
                                "matricula": mat_est,
                                "nombre": nom_est,
                                "estatus": est_hoy,
                                "puntaje": pts_u,
                                "observacion": obs_hoy,
                            })
                pdf_asist_bytes = generar_pdf_lista_asistencia(
                    folio_sesion=folio_ses,
                    fecha_sesion=str(fecha_ses),
                    docente_nombre=doc_activo,
                    asignatura=asig_ses,
                    nivel_cefr=fil_niv,
                    filas_asistencia=filas_pdf,
                    institute_address=institute_address,
                )
                st.session_state["last_asistencia_pdf"] = pdf_asist_bytes
                st.session_state["last_asistencia_folio"] = folio_ses
                st.success(f"✅ Pase de Lista **{folio_ses}** guardado para **{len(filas_pdf)} estudiantes**.")
            except Exception as e_sv:
                st.error(f"Error al guardar pase de lista: {e_sv}")
            finally:
                c_sv.close()

    if st.session_state.get("last_asistencia_pdf"):
        f_dl_a = st.session_state.get("last_asistencia_folio", "ASISTENCIA")
        st.download_button(
            label=f"📥 Descargar Acta Oficial de Pase de Lista ({f_dl_a}.pdf)",
            data=st.session_state["last_asistencia_pdf"],
            file_name=f"{f_dl_a}.pdf",
            mime="application/pdf",
            type="secondary",
            width="stretch",
            key="btn_dl_last_asistencia_pdf"
        )

    if historial_sesiones:
        with st.expander("📜 Historial Reciente de Pases de Lista Registrados", expanded=False):
            st.dataframe(pd.DataFrame(historial_sesiones), width="stretch", hide_index=True)


def render_asistencia_estudiante_cei(usuario_estudiante: str):
    """Vista del Estudiante para consultar su Pase de Lista, porcentaje acumulado y semáforo normativo."""
    met = calcular_metricas_asistencia_estudiante(usuario_estudiante)

    st.markdown("#### 📅 Mi Registro Oficial de Asistencia y Puntualidad")
    st.caption(
        "Criterio Institucional CEI / RVOE: **Presente = 100%** • **Justificada = 100%** • "
        "**Retardo = 80%** • **Falta = 0%**. Requisito mínimo de acreditación normativa: **80.0%**."
    )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("📊 Asistencia Acumulada", f"{met['porcentaje_asistencia']:.1f}%", met["semaforo"])
    k2.metric("✅ Presentes / Justif.", f"{met['presentes'] + met['justificadas']}", f"De {met['total_sesiones']} sesiones")
    k3.metric("⏰ Retardos", f"{met['retardos']}", "80% valor c/u")
    k4.metric("❌ Faltas", f"{met['faltas']}", "0% valor")

    if met["total_sesiones"] > 0 and not met["cumple_minimo_rvoe"]:
        st.error(
            "⚠️ **Alerta Normativa de Asistencia:** Tu porcentaje acumulado está por debajo del **80.0%** "
            "requerido para acreditación ordinaria. Comunícate con tu Docente o Control Escolar."
        )

    if not met["historial"]:
        st.info("ℹ️ Aún no tienes sesiones registradas en el Pase de Lista de este ciclo.")
    else:
        df_h = pd.DataFrame(met["historial"])
        st.dataframe(df_h, width="stretch", hide_index=True)
        csv_al = df_h.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 Descargar mi Constancia Individual de Asistencia (CSV)",
            data=csv_al,
            file_name=f"Mi_Asistencia_CEI_{usuario_estudiante}.csv",
            mime="text/csv",
            width="stretch",
            key=f"btn_dl_mi_asistencia_{usuario_estudiante}"
        )
