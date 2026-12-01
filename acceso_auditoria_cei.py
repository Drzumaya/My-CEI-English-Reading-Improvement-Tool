# ==============================================================================
# acceso_auditoria_cei.py — SISTEMA DE DETECCIÓN, TELEMETRÍA Y AUDITORÍA DE INGRESOS
# Career English Institute (CEI) • Agua Prieta, Sonora, México
# Estándar ISO/IEC 27001 + Control Escolar RVOE SEC Sonora / SEP
# ==============================================================================
import hashlib
import io
import random
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

try:
    import psycopg
except Exception:
    psycopg = None


def _open_access_pg():
    """Reutiliza la conexión PostgreSQL institucional de CEI."""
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


def ensure_bitacora_ingresos_schema():
    """Crea la tabla forense cei_bitacora_ingresos si aún no existe."""
    conn = _open_access_pg()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_bitacora_ingresos (
                        id SERIAL PRIMARY KEY,
                        folio_acceso TEXT UNIQUE NOT NULL,
                        fecha_local DATE NOT NULL,
                        hora_local TEXT NOT NULL,
                        usuario TEXT NOT NULL,
                        nombre_completo TEXT DEFAULT '',
                        matricula TEXT DEFAULT '',
                        rol_usuario TEXT DEFAULT 'Estudiante',
                        categoria_perfil TEXT DEFAULT 'Estudiante',
                        modalidad_programa TEXT DEFAULT 'CURSO_INGLES',
                        canal_acceso TEXT DEFAULT 'Plataforma Web / App CEI',
                        minutos_desde_hora_en_punto INTEGER DEFAULT 0,
                        estatus_puntualidad TEXT DEFAULT 'Ingreso Regular',
                        huella_sha256 TEXT NOT NULL,
                        created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                    );
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_cei_bitacora_fecha_usr
                    ON cei_bitacora_ingresos (fecha_local DESC, usuario);
                """)
        return True
    except Exception:
        return False
    finally:
        try:
            conn.close()
        except Exception:
            pass


def registrar_ingreso_sesion_cei(
    usuario: str,
    rol_raw: str = "Estudiante",
    is_owner: bool = False,
    canal_acceso: str = "Plataforma Web / App CEI",
) -> dict:
    """Detecta y registra el ingreso de un docente o estudiante una sola vez por sesión activa."""
    usr_clean = str(usuario or "").strip()
    if not usr_clean:
        return {"registrado": False}

    session_flag = f"_ingreso_auditado_{usr_clean.lower()}"
    if st.session_state.get(session_flag):
        return st.session_state.get(f"{session_flag}_data", {"registrado": True})

    ensure_bitacora_ingresos_schema()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    fecha_hoy = ahora_son.date()
    hora_str = ahora_son.strftime("%H:%M:%S")
    mins_hora = int(ahora_son.minute)

    r_low = str(rol_raw or "").strip().lower()
    if is_owner or r_low in ("owner", "propietario"):
        cat_perfil = "Propietario / Owner"
    elif r_low in ("docente", "teacher", "profesor"):
        cat_perfil = "Docente"
    elif r_low in ("admin", "administrador", "academico", "certificador", "auditoria"):
        cat_perfil = "Administrativo"
    elif r_low in ("socio", "afiliado", "partner", "socio afiliado"):
        cat_perfil = "Socio Afiliado"
    else:
        cat_perfil = "Estudiante"

    if cat_perfil == "Docente":
        est_punt = "Puntual (<= 15 min)" if mins_hora <= 15 else f"Tolerancia Excedida (+{mins_hora} min)"
    else:
        est_punt = "Acceso Verificado"

    nombre_full = usr_clean
    matricula_of = ""
    mod_prog = "CURSO_INGLES"

    conn = _open_access_pg()
    if not conn:
        return {"registrado": False}

    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM users_padron WHERE LOWER(TRIM(usuario)) = LOWER(TRIM(%s)) LIMIT 1;", (usr_clean,))
            cols_u = [d.name.lower() for d in (cur.description or [])]
            row_u = cur.fetchone()
            if row_u:
                rd = dict(zip(cols_u, row_u))
                nombre_full = str(rd.get("nombre_completo") or rd.get("nombre") or usr_clean).strip()
                matricula_of = str(rd.get("matricula") or "").strip()
                mod_prog = str(rd.get("modalidad_programa") or "CURSO_INGLES").strip()

        folio_acc = f"ACC-{ahora_son.strftime('%Y%m%d-%H%M%S')}-{random.randint(100, 999)}"
        payload_hash = f"{folio_acc}|{usr_clean}|{cat_perfil}|{fecha_hoy}|{hora_str}|CEI-RVOE-AUDIT"
        sha_acc = hashlib.sha256(payload_hash.encode("utf-8")).hexdigest()

        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO cei_bitacora_ingresos (
                        folio_acceso, fecha_local, hora_local, usuario, nombre_completo,
                        matricula, rol_usuario, categoria_perfil, modalidad_programa,
                        canal_acceso, minutos_desde_hora_en_punto, estatus_puntualidad, huella_sha256
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                """, (
                    folio_acc, fecha_hoy, hora_str, usr_clean, nombre_full,
                    matricula_of, str(rol_raw or cat_perfil), cat_perfil, mod_prog,
                    canal_acceso, mins_hora, est_punt, sha_acc
                ))

        res_info = {
            "registrado": True,
            "folio_acceso": folio_acc,
            "hora_local": hora_str,
            "categoria_perfil": cat_perfil,
            "estatus_puntualidad": est_punt,
            "sha256": sha_acc,
        }
        st.session_state[session_flag] = True
        st.session_state[f"{session_flag}_data"] = res_info
        return res_info
    except Exception:
        return {"registrado": False}
    finally:
        try:
            conn.close()
        except Exception:
            pass


def render_monitor_ingresos_cei(usuario_actual: str, is_owner: bool = False):
    """Tablero Ejecutivo de Detección, Puntualidad y Auditoría de Ingresos (Docentes y Estudiantes)."""
    ensure_bitacora_ingresos_schema()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    hoy_dt = ahora_son.date()

    st.markdown("### 📡 Sistema de Detección, Puntualidad y Auditoría de Ingresos (Docentes y Estudiantes)")
    st.caption(
        f"Monitoreo en tiempo real en horario oficial de Agua Prieta, Sonora (`{ahora_son.strftime('%Y-%m-%d %H:%M hrs')}`) • "
        "Trazabilidad forense SHA-256 y detección automática de inactividad."
    )

    conn = _open_access_pg()
    if not conn:
        st.error("❌ No hay conexión activa con PostgreSQL en Supabase.")
        return

    c_f1, c_f2, c_f3 = st.columns([1.1, 1.1, 1.3])
    with c_f1:
        fecha_desde = st.date_input("📅 Desde fecha:", value=hoy_dt - timedelta(days=7), key="dt_acc_desde")
    with c_f2:
        fecha_hasta = st.date_input("📅 Hasta fecha:", value=hoy_dt, key="dt_acc_hasta")
    with c_f3:
        filtro_perfil = st.selectbox(
            "🎯 Filtrar Perfil:",
            ["Todos", "Docente", "Estudiante", "Administrativo", "Socio Afiliado", "Propietario / Owner"],
            key="sb_acc_perfil_fil",
        )

    registros_bitacora = []
    padron_activos = []

    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT folio_acceso, fecha_local, hora_local, usuario, nombre_completo,
                       matricula, categoria_perfil, modalidad_programa, canal_acceso,
                       estatus_puntualidad, huella_sha256
                FROM cei_bitacora_ingresos
                WHERE fecha_local BETWEEN %s AND %s
                ORDER BY id DESC
                LIMIT 1000;
            """, (fecha_desde, fecha_hasta))
            for r in cur.fetchall():
                registros_bitacora.append({
                    "Folio Acceso": r[0],
                    "Fecha": str(r[1]),
                    "Hora (Sonora)": r[2],
                    "Usuario": r[3],
                    "Nombre Completo": r[4],
                    "Matrícula": r[5] or "S/M",
                    "Perfil": r[6],
                    "Programa": "Prepa RVOE" if str(r[7]) == "RVOE_PREPA" else "Inglés CEI",
                    "Canal": r[8],
                    "Puntualidad / Estado": r[9],
                    "Huella SHA-256": str(r[10])[:16] + "...",
                })

            cur.execute("SELECT * FROM users_padron;")
            cols_p = [d.name.lower() for d in (cur.description or [])]
            for rp in cur.fetchall():
                rd = dict(zip(cols_p, rp))
                if str(rd.get("estatus") or "Activo").strip().lower() != "activo":
                    continue
                u_p = str(rd.get("usuario") or "").strip()
                if not u_p:
                    continue
                rol_p = str(rd.get("rol") or "Estudiante").strip().lower()
                if rol_p in ("docente", "teacher", "profesor"):
                    perf_p = "Docente"
                elif rol_p in ("estudiante", "student", "alumno"):
                    perf_p = "Estudiante"
                else:
                    continue
                padron_activos.append({
                    "usuario": u_p,
                    "nombre": str(rd.get("nombre_completo") or u_p).strip(),
                    "matricula": str(rd.get("matricula") or "S/M").strip(),
                    "perfil": perf_p,
                    "nivel": str(rd.get("nivel") or "B1").strip(),
                })
    except Exception as e_q:
        st.error(f"Error al consultar bitácora de ingresos: {e_q}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

    df_bit = pd.DataFrame(registros_bitacora)
    if not df_bit.empty and filtro_perfil != "Todos":
        df_bit = df_bit[df_bit["Perfil"] == filtro_perfil]

    # KPIs Ejecutivos del Día de Hoy
    hoy_str = str(hoy_dt)
    df_hoy = pd.DataFrame([x for x in registros_bitacora if x["Fecha"] == hoy_str])
    docs_hoy = df_hoy[df_hoy["Perfil"] == "Docente"]["Usuario"].str.lower().nunique() if not df_hoy.empty else 0
    ests_hoy = df_hoy[df_hoy["Perfil"] == "Estudiante"]["Usuario"].str.lower().nunique() if not df_hoy.empty else 0
    total_docs_act = sum(1 for p in padron_activos if p["perfil"] == "Docente")
    total_ests_act = sum(1 for p in padron_activos if p["perfil"] == "Estudiante")

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("📥 Ingresos en Rango", len(df_bit), f"Hoy: {len(df_hoy)}")
    k2.metric("🧑‍🏫 Docentes Activos Hoy", f"{docs_hoy} / {total_docs_act}", "En plataforma hoy")
    k3.metric("🎓 Estudiantes Activos Hoy", f"{ests_hoy} / {total_ests_act}", "En plataforma hoy")
    k4.metric("🛡️ Integridad Forense", "100% SHA-256", "Sonora UTC-7")

    # Radar de Ausencias / Inactividad Hoy (Docentes y Estudiantes sin ingreso hoy)
    usuarios_entraron_hoy = set(df_hoy["Usuario"].str.lower()) if not df_hoy.empty else set()
    sin_ingreso_hoy = [
        {
            "Perfil": p["perfil"],
            "Matrícula": p["matricula"],
            "Nombre": p["nombre"],
            "Usuario": p["usuario"],
            "Nivel": p["nivel"],
            "Estado Hoy": "⚠️ Sin ingreso registrado hoy",
        }
        for p in padron_activos
        if p["usuario"].lower() not in usuarios_entraron_hoy
    ]

    with st.expander(f"🚨 Radar de Docentes y Estudiantes SIN Ingreso Hoy ({len(sin_ingreso_hoy)} pendientes)", expanded=False):
        if not sin_ingreso_hoy:
            st.success("✅ El 100% de docentes y estudiantes activos han ingresado hoy a la plataforma.")
        else:
            st.dataframe(pd.DataFrame(sin_ingreso_hoy), width="stretch", hide_index=True)

    st.markdown("#### 📜 Bitácora Cronológica de Ingresos Verificados")
    if df_bit.empty:
        st.info("ℹ️ No hay registros de ingreso en el rango y perfil seleccionados.")
    else:
        st.dataframe(df_bit, width="stretch", hide_index=True)
        csv_acc = df_bit.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 Descargar Bitácora Oficial de Ingresos (CSV / Excel)",
            data=csv_acc,
            file_name=f"Bitacora_Ingresos_CEI_{fecha_desde}_{fecha_hasta}.csv",
            mime="text/csv",
            type="primary",
            width="stretch",
            key="btn_dl_bitacora_ingresos_csv",
        )
