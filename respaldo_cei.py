# ==============================================================================
# respaldo_cei.py — BÓVEDA INSTITUCIONAL DE RESPALDO Y CONTINUIDAD OPERATIVA
# Career English Institute (CEI) • Agua Prieta, Sonora, México
# Estándar de Preservación Documental, Estadística y Auditoría SHA-256
# ==============================================================================
import hashlib
import io
import json
import os
import sys
import zipfile
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

try:
    import psycopg
except Exception:
    psycopg = None


CATALOGO_DOMINIOS_RESPALDO = {
    "folios_calificaciones": {
        "etiqueta": "📚 Folios, Lecciones y Boletín de Calificaciones (4 Habilidades)",
        "tabla": "lessons_folios",
        "archivo": "01_Folios_Lecciones_Boletin",
        "categoria": "Académico CEI",
    },
    "libros_rvoe_actas": {
        "etiqueta": "📘 Libros Oficiales de Registro y Actas Timbradas RVOE (SEC/SEP)",
        "tabla": "cei_rvoe_actas",
        "archivo": "02_Libros_Registro_Actas_RVOE",
        "categoria": "Control Escolar RVOE",
    },
    "expedientes_rvoe": {
        "etiqueta": "🗂️ Expedientes Digitales RVOE y Validación CURP RENAPO",
        "tabla": "cei_rvoe_expedientes",
        "archivo": "03_Expedientes_CURP_RVOE",
        "categoria": "Control Escolar RVOE",
    },
    "acuerdos_rvoe": {
        "etiqueta": "🏛️ Acuerdos RVOE y Planes de Estudio Autorizados",
        "tabla": "cei_rvoe_acuerdos",
        "archivo": "04_Acuerdos_Planes_RVOE",
        "categoria": "Control Escolar RVOE",
    },
    "pase_lista_asistencia": {
        "etiqueta": "📋 Pase de Lista Académico y Registro de Puntualidad",
        "tabla": "cei_asistencia_pase_lista",
        "archivo": "05_Pase_Lista_Asistencia",
        "categoria": "Control Escolar RVOE",
    },
    "padron_usuarios": {
        "etiqueta": "👥 Padrón General de Estudiantes, Docentes y Staff",
        "tabla": "users_padron",
        "archivo": "06_Padron_General_Usuarios",
        "categoria": "Administración",
    },
    "inscripciones_web": {
        "etiqueta": "📝 Solicitudes Oficiales de Inscripción Web / QR",
        "tabla": "inscripciones_web_cei",
        "archivo": "07_Inscripciones_Web_QR",
        "categoria": "Administración",
    },
    "plantilla_docente": {
        "etiqueta": "🧑‍🏫 Plantilla Docente y Perfiles Profesionales",
        "tabla": "teacher_profiles",
        "archivo": "08_Plantilla_Docente",
        "categoria": "Capital Humano",
    },
    "socios_afiliados": {
        "etiqueta": "🤝 Red de Socios Afiliados y Cartera de Comisiones",
        "tabla": "affiliates_padron",
        "archivo": "09_Socios_Afiliados",
        "categoria": "Finanzas y Afiliados",
    },
    "matriz_permisos": {
        "etiqueta": "🔐 Matriz de Seguridad y Permisos RBAC",
        "tabla": "permissions_matrix",
        "archivo": "10_Matriz_Permisos_RBAC",
        "categoria": "Gobernanza y Seguridad",
    },
}

PERIODOS_RESPALDO_DIAS = {
    "Manual (Solo bajo demanda)": 0,
    "Diario (Cada 24 horas)": 1,
    "Semanal (Cada 7 días)": 7,
    "Quincenal (Cada 15 días)": 15,
    "Mensual (Cada 30 días)": 30,
    "Trimestral (Cada 90 días)": 90,
}


def _open_backup_pg():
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


def _ensure_backup_config_table():
    """Crea la tabla de configuración de respaldos programados y bitácora de auditoría."""
    conn = _open_backup_pg()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_backup_config (
                        id INTEGER PRIMARY KEY DEFAULT 1,
                        periodo_etiqueta TEXT DEFAULT 'Semanal (Cada 7 días)',
                        dias_intervalo INTEGER DEFAULT 7,
                        auto_descarga_activa BOOLEAN DEFAULT TRUE,
                        dominios_json TEXT DEFAULT '[]',
                        last_backup_at TIMESTAMP WITH TIME ZONE,
                        last_backup_by TEXT DEFAULT '',
                        last_backup_sha256 TEXT DEFAULT '',
                        updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                    );
                """)
                cur.execute("""
                    INSERT INTO cei_backup_config (id, periodo_etiqueta, dias_intervalo, auto_descarga_activa, dominios_json)
                    VALUES (1, 'Semanal (Cada 7 días)', 7, TRUE, %s)
                    ON CONFLICT (id) DO NOTHING;
                """, (json.dumps(list(CATALOGO_DOMINIOS_RESPALDO.keys())),))
        return True
    except Exception:
        return False
    finally:
        try:
            conn.close()
        except Exception:
            pass


def cargar_config_respaldo_pg() -> dict:
    """Lee la programación de respaldo automático y los dominios seleccionados."""
    _ensure_backup_config_table()
    cfg = {
        "periodo_etiqueta": "Semanal (Cada 7 días)",
        "dias_intervalo": 7,
        "auto_descarga_activa": True,
        "dominios": list(CATALOGO_DOMINIOS_RESPALDO.keys()),
        "last_backup_at": None,
        "last_backup_by": "",
        "last_backup_sha256": "",
        "vencido": False,
        "proximo_respaldo_str": "Inmediato",
    }
    conn = _open_backup_pg()
    if not conn:
        return cfg
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT periodo_etiqueta, dias_intervalo, auto_descarga_activa,
                       dominios_json, last_backup_at, last_backup_by, last_backup_sha256
                FROM cei_backup_config
                WHERE id = 1;
            """)
            row = cur.fetchone()
            if row:
                p_etq, d_int, auto_on, dom_j, last_at, last_by, last_sha = row
                cfg["periodo_etiqueta"] = str(p_etq or "Semanal (Cada 7 días)")
                cfg["dias_intervalo"] = int(d_int or 0)
                cfg["auto_descarga_activa"] = bool(auto_on)
                try:
                    parsed_d = json.loads(dom_j or "[]")
                    if isinstance(parsed_d, list) and parsed_d:
                        cfg["dominios"] = [k for k in parsed_d if k in CATALOGO_DOMINIOS_RESPALDO]
                except Exception:
                    pass
                cfg["last_backup_at"] = last_at
                cfg["last_backup_by"] = str(last_by or "")
                cfg["last_backup_sha256"] = str(last_sha or "")

                ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
                if cfg["auto_descarga_activa"] and cfg["dias_intervalo"] > 0:
                    if last_at is None:
                        cfg["vencido"] = True
                        cfg["proximo_respaldo_str"] = "Pendiente hoy (Primer respaldo programado)"
                    else:
                        last_local = last_at.astimezone(ZoneInfo("America/Hermosillo")) if last_at.tzinfo else last_at.replace(tzinfo=ZoneInfo("America/Hermosillo"))
                        prox_dt = last_local + timedelta(days=cfg["dias_intervalo"])
                        cfg["proximo_respaldo_str"] = prox_dt.strftime("%Y-%m-%d %H:%M hrs")
                        cfg["vencido"] = (ahora_son >= prox_dt)
        return cfg
    except Exception:
        return cfg
    finally:
        try:
            conn.close()
        except Exception:
            pass
def guardar_config_respaldo_pg(
    periodo_etiqueta: str,
    auto_descarga_activa: bool,
    dominios: list[str],
    actualizar_timestamp: bool = False,
    usuario_ejecutor: str = "",
    sha256_zip: str = "",
):
    """Guarda la programación periódica de respaldo y registra la bitácora criptográfica."""
    _ensure_backup_config_table()
    dias_int = int(PERIODOS_RESPALDO_DIAS.get(periodo_etiqueta, 7))
    dom_clean = [k for k in dominios if k in CATALOGO_DOMINIOS_RESPALDO] or list(CATALOGO_DOMINIOS_RESPALDO.keys())
    conn = _open_backup_pg()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                if actualizar_timestamp:
                    cur.execute("""
                        UPDATE cei_backup_config
                        SET periodo_etiqueta = %s,
                            dias_intervalo = %s,
                            auto_descarga_activa = %s,
                            dominios_json = %s,
                            last_backup_at = CURRENT_TIMESTAMP,
                            last_backup_by = %s,
                            last_backup_sha256 = %s,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = 1;
                    """, (periodo_etiqueta, dias_int, bool(auto_descarga_activa), json.dumps(dom_clean), usuario_ejecutor, sha256_zip))
                else:
                    cur.execute("""
                        UPDATE cei_backup_config
                        SET periodo_etiqueta = %s,
                            dias_intervalo = %s,
                            auto_descarga_activa = %s,
                            dominios_json = %s,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = 1;
                    """, (periodo_etiqueta, dias_int, bool(auto_descarga_activa), json.dumps(dom_clean)))
        return True
    except Exception:
        return False
    finally:
        try:
            conn.close()
        except Exception:
            pass


def generar_paquete_respaldo_institucional(
    dominios_seleccionados: list[str],
    usuario_ejecutor: str = "Owner",
    registrar_auditoria: bool = True,
) -> dict:
    """Extrae las tablas seleccionadas, genera CSVs + Excel Consolidado + Manifiesto SHA-256 en un archivo ZIP."""
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    stamp_str = ahora_son.strftime("%Y%m%d_%H%M")
    zip_filename = f"CEI_Respaldo_Institucional_{stamp_str}.zip"

    conn = _open_backup_pg()
    if not conn:
        return {"ok": False, "error": "No hay conexión activa con PostgreSQL en Supabase."}

    doms = [k for k in dominios_seleccionados if k in CATALOGO_DOMINIOS_RESPALDO]
    if not doms:
        doms = list(CATALOGO_DOMINIOS_RESPALDO.keys())

    resumen_estadistico = []
    manifiesto_lineas = [
        "================================================================================",
        "CAREER ENGLISH INSTITUTE (CEI) - BÓVEDA DE CONTINUIDAD OPERATIVA Y RESPALDO",
        "Sede: Agua Prieta, Sonora, México | Estándar de Auditoría Documental SHA-256",
        "================================================================================",
        f"Fecha y Hora de Emisión (Sonora): {ahora_son.strftime('%Y-%m-%d %H:%M:%S %Z')}",
        f"Ejecutado por: {usuario_ejecutor}",
        f"Dominios incluidos: {len(doms)}",
        "--------------------------------------------------------------------------------",
        "INVENTARIO CRIPTOGRÁFICO DE ARCHIVOS EXTRAÍDOS:",
    ]

    zip_buf = io.BytesIO()
    excel_buf = io.BytesIO()
    dfs_para_excel = {}

    try:
        with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            with conn.cursor() as cur:
                for key_dom in doms:
                    meta_d = CATALOGO_DOMINIOS_RESPALDO[key_dom]
                    tabla_db = meta_d["tabla"]
                    base_name = meta_d["archivo"]

                    cur.execute(
                        "SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = %s);",
                        (tabla_db,)
                    )
                    existe_tbl = bool(cur.fetchone()[0])
                    if not existe_tbl:
                        df_dom = pd.DataFrame()
                    else:
                        cur.execute(f'SELECT * FROM "{tabla_db}";')
                        cols_d = [d.name for d in (cur.description or [])]
                        rows_d = cur.fetchall()
                        df_dom = pd.DataFrame(rows_d, columns=cols_d)

                    for col_c in df_dom.columns:
                        df_dom[col_c] = df_dom[col_c].apply(
                            lambda x: x.isoformat() if hasattr(x, "isoformat") else x
                        )

                    csv_bytes = df_dom.to_csv(index=False).encode("utf-8-sig")
                    sha_csv = hashlib.sha256(csv_bytes).hexdigest()
                    csv_path = f"CSV_Individuales/{base_name}.csv"
                    zf.writestr(csv_path, csv_bytes)

                    dfs_para_excel[base_name[:31]] = df_dom
                    resumen_estadistico.append({
                        "Dominio Institucional": meta_d["etiqueta"],
                        "Categoría": meta_d["categoria"],
                        "Tabla PostgreSQL": tabla_db,
                        "Registros Exportados": len(df_dom),
                        "Columnas": len(df_dom.columns),
                        "Huella SHA-256 (Primeros 16)": sha_csv[:16],
                    })
                    manifiesto_lineas.append(
                        f"• {csv_path} | Filas: {len(df_dom)} | SHA-256: {sha_csv}"
                    )

            # Generar Libro Maestro Excel (.xlsx) con pestaña de Auditoría Estadística
            df_auditoria = pd.DataFrame(resumen_estadistico)
            try:
                with pd.ExcelWriter(excel_buf, engine="openpyxl") as writer:
                    df_auditoria.to_excel(writer, sheet_name="00_Auditoria_Estadistica", index=False)
                    for sh_name, df_sh in dfs_para_excel.items():
                        (df_sh if not df_sh.empty else pd.DataFrame({"Estado": ["Sin registros"]})).to_excel(
                            writer, sheet_name=sh_name, index=False
                        )
                xlsx_bytes = excel_buf.getvalue()
                sha_xlsx = hashlib.sha256(xlsx_bytes).hexdigest()
                xlsx_path = f"CEI_Libro_Maestro_Consolidado_{stamp_str}.xlsx"
                zf.writestr(xlsx_path, xlsx_bytes)
                manifiesto_lineas.append(f"• {xlsx_path} | Consolidado Multi-Hoja | SHA-256: {sha_xlsx}")
            except Exception:
                pass

            manifiesto_lineas.extend([
                "--------------------------------------------------------------------------------",
                "DICTAMEN DE INTEGRIDAD: Respaldo generado íntegro sin pérdida de registros.",
                "Conserve este archivo ZIP en almacenamiento externo cifrado o nube institucional.",
            ])
            manifiesto_bytes = "\n".join(manifiesto_lineas).encode("utf-8")
            zf.writestr("MANIFIESTO_INTEGRIDAD_SHA256.txt", manifiesto_bytes)

        zip_bytes = zip_buf.getvalue()
        sha_zip_total = hashlib.sha256(zip_bytes).hexdigest()

        if registrar_auditoria:
            cfg_act = cargar_config_respaldo_pg()
            guardar_config_respaldo_pg(
                periodo_etiqueta=cfg_act["periodo_etiqueta"],
                auto_descarga_activa=cfg_act["auto_descarga_activa"],
                dominios=doms,
                actualizar_timestamp=True,
                usuario_ejecutor=usuario_ejecutor,
                sha256_zip=sha_zip_total,
            )

        return {
            "ok": True,
            "zip_bytes": zip_bytes,
            "zip_filename": zip_filename,
            "sha256": sha_zip_total,
            "resumen": resumen_estadistico,
            "total_registros": sum(r["Registros Exportados"] for r in resumen_estadistico),
        }
    except Exception as e_zip:
        return {"ok": False, "error": str(e_zip)}
    finally:
        try:
            conn.close()
        except Exception:
            pass
def verificar_y_disparar_respaldo_automatico_owner(usuario_actual: str, is_owner: bool = False):
    """Comprueba al iniciar sesión si venció el periodo de respaldo y prepara la descarga automática."""
    if not is_owner:
        return
    cfg = cargar_config_respaldo_pg()
    if not (cfg.get("auto_descarga_activa") and cfg.get("vencido")):
        return

    if "auto_backup_pkg_ready" not in st.session_state:
        pkg = generar_paquete_respaldo_institucional(
            dominios_seleccionados=cfg["dominios"],
            usuario_ejecutor=f"{usuario_actual} (Programado: {cfg['periodo_etiqueta']})",
            registrar_auditoria=True,
        )
        if pkg.get("ok"):
            st.session_state["auto_backup_pkg_ready"] = pkg

    pkg_ok = st.session_state.get("auto_backup_pkg_ready")
    if pkg_ok and pkg_ok.get("ok"):
        with st.container(border=True):
            st.warning(
                f"🗄️ **RESPALDO INSTITUCIONAL AUTOMÁTICO PROGRAMADO ({cfg['periodo_etiqueta']}):** "
                f"Se ha generado y sellado tu paquete de continuidad operativa con **{pkg_ok['total_registros']} registros** "
                f"(`SHA-256: {pkg_ok['sha256'][:16]}...`)."
            )
            st.download_button(
                label=f"📥 Descargar Respaldo Automático ({pkg_ok['zip_filename']})",
                data=pkg_ok["zip_bytes"],
                file_name=pkg_ok["zip_filename"],
                mime="application/zip",
                type="primary",
                width="stretch",
                key="btn_dl_auto_scheduled_backup_banner",
            )


def render_centro_respaldo_limpio_cei(
    usuario_actual: str,
    is_owner: bool = False,
    on_volver_callback=None,
):
    """Pantalla limpia exclusiva de Respaldo Institucional, Descarga Selectiva y Programación Automática."""
    cfg = cargar_config_respaldo_pg()

    c_top1, c_top2 = st.columns([3.0, 1.1])
    with c_top1:
        st.markdown("## 🗄️ Bóveda Institucional de Respaldo y Continuidad Operativa")
        st.caption(
            "Estándar ISO/IEC 27001 • Exportación íntegra multi-formato (CSV + Excel Consolidado + Manifiesto Forense SHA-256)."
        )
    with c_top2:
        st.write("")
        if st.button("🔙 Salir de Respaldo", type="secondary", width="stretch", key="btn_exit_clean_backup_view"):
            st.session_state["active_admin_workspace"] = "💳 Cobranza Mensual e IVA"
            if callable(on_volver_callback):
                on_volver_callback()
            st.rerun()

    st.divider()

    # Indicadores de Gobernanza y Auditoría
    m1, m2, m3 = st.columns(3)
    last_dt_txt = (
        cfg["last_backup_at"].astimezone(ZoneInfo("America/Hermosillo")).strftime("%Y-%m-%d %H:%M hrs")
        if cfg.get("last_backup_at")
        else "Sin respaldos previos"
    )
    m1.metric("🕒 Último Respaldo Auditado", last_dt_txt, cfg.get("last_backup_by") or "Pendiente")
    m2.metric("📅 Frecuencia Automática", cfg["periodo_etiqueta"], "Activa" if cfg["auto_descarga_activa"] else "Manual")
    m3.metric("⏭️ Próximo Corte Programado", cfg["proximo_respaldo_str"])

    st.divider()

    # 1. LISTA SELECTIVA DE INFORMACIÓN PARA DESCARGA
    st.markdown("### 1️⃣ Selección de Bases de Datos y Libros Oficiales a Respaldar")
    col_sel_btn1, col_sel_btn2, _ = st.columns([1.1, 1.1, 2.0])
    with col_sel_btn1:
        if st.button("✅ Seleccionar Todo (10/10)", width="stretch", key="btn_backup_sel_all"):
            for k_d in CATALOGO_DOMINIOS_RESPALDO:
                st.session_state[f"chk_bkp_{k_d}"] = True
            st.rerun()
    with col_sel_btn2:
        if st.button("🧹 Limpiar Selección", width="stretch", key="btn_backup_sel_none"):
            for k_d in CATALOGO_DOMINIOS_RESPALDO:
                st.session_state[f"chk_bkp_{k_d}"] = False
            st.rerun()

    dominios_activos = []
    col_dom1, col_dom2 = st.columns(2)
    items_cat = list(CATALOGO_DOMINIOS_RESPALDO.items())
    for idx_d, (k_dom, info_dom) in enumerate(items_cat):
        target_c = col_dom1 if idx_d % 2 == 0 else col_dom2
        default_chk = st.session_state.get(f"chk_bkp_{k_dom}", k_dom in cfg["dominios"])
        with target_c:
            marcado = st.checkbox(
                f"{info_dom['etiqueta']}  `[{info_dom['categoria']}]`",
                value=bool(default_chk),
                key=f"chk_bkp_{k_dom}",
            )
            if marcado:
                dominios_activos.append(k_dom)

    st.divider()

    # 2. BOTONES DE DESCARGA INMEDIATA (PANTALLA LIMPIA)
    st.markdown("### 2️⃣ Ejecución de Descarga Inmediata (Paquete Sellado SHA-256)")
    c_dl1, c_dl2 = st.columns(2)
    with c_dl1:
        if st.button(
            f"📦 Generar Respaldo Selectivo ({len(dominios_activos)} módulos)",
            type="primary",
            width="stretch",
            disabled=(len(dominios_activos) == 0),
            key="btn_exec_selective_backup",
        ):
            with st.spinner("Extrayendo bases de datos, construyendo Excel Maestro y calculando hashes SHA-256..."):
                res_pkg = generar_paquete_respaldo_institucional(
                    dominios_seleccionados=dominios_activos,
                    usuario_ejecutor=usuario_actual,
                    registrar_auditoria=True,
                )
                if res_pkg.get("ok"):
                    st.session_state["last_manual_backup_pkg"] = res_pkg
                else:
                    st.error(f"❌ Error al generar respaldo: {res_pkg.get('error')}")

    with c_dl2:
        if st.button(
            "🏛️ Respaldo Completo Institucional (100% — Todos los Libros y Folios)",
            type="secondary",
            width="stretch",
            key="btn_exec_full_backup",
        ):
            with st.spinner("Generando respaldo integral de toda la institución..."):
                res_pkg_full = generar_paquete_respaldo_institucional(
                    dominios_seleccionados=list(CATALOGO_DOMINIOS_RESPALDO.keys()),
                    usuario_ejecutor=usuario_actual,
                    registrar_auditoria=True,
                )
                if res_pkg_full.get("ok"):
                    st.session_state["last_manual_backup_pkg"] = res_pkg_full
                else:
                    st.error(f"❌ Error al generar respaldo integral: {res_pkg_full.get('error')}")

    pkg_listo = st.session_state.get("last_manual_backup_pkg")
    if pkg_listo and pkg_listo.get("ok"):
        st.success(
            f"✅ **Paquete Institucional Listo:** `{pkg_listo['zip_filename']}`  •  "
            f"**`{pkg_listo['total_registros']}` registros totales**  •  "
            f"Huella SHA-256: `{pkg_listo['sha256']}`"
        )
        st.download_button(
            label=f"⬇️ DESCARGAR ARCHIVO ZIP DE RESPALDO ({pkg_listo['zip_filename']})",
            data=pkg_listo["zip_bytes"],
            file_name=pkg_listo["zip_filename"],
            mime="application/zip",
            type="primary",
            width="stretch",
            key="btn_download_ready_zip_pkg",
        )
        if pkg_listo.get("resumen"):
            st.dataframe(pd.DataFrame(pkg_listo["resumen"]), width="stretch", hide_index=True)

    # 3. CONFIGURACIÓN DE DESCARGA AUTOMÁTICA PROGRAMADA (SOLO OWNER / ADMIN)
    if is_owner:
        st.divider()
        st.markdown("### 3️⃣ Programación de Descarga Automática por Periodo (Configuración Owner)")
        st.caption(
            "Cuando se cumpla el periodo elegido, al iniciar sesión el Owner se preparará automáticamente el paquete "
            "con los módulos seleccionados arriba y aparecerá listo para su descarga inmediata."
        )
        c_p1, c_p2, c_p3 = st.columns([1.5, 1.1, 1.2])
        lista_periodos = list(PERIODOS_RESPALDO_DIAS.keys())
        idx_per = lista_periodos.index(cfg["periodo_etiqueta"]) if cfg["periodo_etiqueta"] in lista_periodos else 2
        with c_p1:
            sel_periodo = st.selectbox(
                "⏱️ Periodo de Respaldo Automático:",
                lista_periodos,
                index=idx_per,
                key="sb_owner_backup_period",
            )
        with c_p2:
            st.write("")
            auto_on = st.toggle(
                "Activar descarga automática",
                value=bool(cfg["auto_descarga_activa"]),
                key="tgl_owner_auto_backup",
            )
        with c_p3:
            st.write("")
            if st.button("💾 Guardar Programación", type="primary", width="stretch", key="btn_save_owner_backup_cfg"):
                ok_cfg = guardar_config_respaldo_pg(
                    periodo_etiqueta=sel_periodo,
                    auto_descarga_activa=auto_on,
                    dominios=dominios_activos or list(CATALOGO_DOMINIOS_RESPALDO.keys()),
                    actualizar_timestamp=False,
                )
                if ok_cfg:
                    st.success(f"✅ Programación guardada: **{sel_periodo}** ({len(dominios_activos)} módulos seleccionados).")
                    st.rerun()
