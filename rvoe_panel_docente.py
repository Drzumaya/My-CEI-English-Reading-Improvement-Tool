from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st

try:
    from core.database import _open_legal_pg_conn as _open_rvoe_conn
except Exception:
    import psycopg2
    def _open_rvoe_conn():
        db_url = str(st.secrets.get("DATABASE_URL") or st.secrets.get("POSTGRES_URL") or "").strip()
        return psycopg2.connect(db_url)

try:
    from modules.rvoe_control_escolar import registrar_auditoria_rvoe
except Exception:
    def registrar_auditoria_rvoe(usuario: str, rol: str, accion: str, detalle: str = ""):
        pass


def convertir_porcentaje_cei_a_sep(porcentaje: float) -> float:
    p = float(porcentaje or 0.0)
    if p >= 95.0:
        return 10.0
    if p >= 85.0:
        return 9.0
    if p >= 75.0:
        return 8.0
    if p >= 65.0:
        return 7.0
    if p >= 60.0:
        return 6.0
    return 5.0


def render_rvoe_panel_docente(usuario_actual: str, rol_actual: str = "Docente", is_owner: bool = False):
    st.markdown("### 🎓 Panel Docente RVOE (SEC Sonora / SEP — Plan Cuatrimestral 2 Años)")
    st.caption("Validación de Cédula Profesional, Revisión de Evidencias Multimateria y Asiento de Actas Oficiales (Escala 5.0–10.0).")

    conn = _open_rvoe_conn()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, COALESCE(cedula_profesional, '')
            FROM users_padron
            WHERE LOWER(TRIM(usuario)) = LOWER(TRIM(%s))
            LIMIT 1;
            """,
            (usuario_actual.strip(),),
        )
        doc_row = cur.fetchone()
    conn.close()

    doc_id = doc_row[0] if doc_row else None
    cedula_actual = str(doc_row[1] or "").strip() if doc_row else ""

    tab_ced, tab_rev, tab_actas = st.tabs([
        "🪪 1. Cédula Profesional Docente",
        "📥 2. Bandeja de Revisión (Evidencias)",
        "📋 3. Asiento de Actas (5.0–10.0)",
    ])

    with tab_ced:
        st.info("El Acuerdo 450 de la SEP exige registrar la **Cédula Profesional** del asesor titular antes de asentar calificaciones oficiales.")
        with st.form("form_cedula_docente_rvoe"):
            ced_in = st.text_input("Número de Cédula Profesional (SEP):", value=cedula_actual, max_chars=20)
            if st.form_submit_button("💾 Validar y Guardar Cédula Profesional", type="primary"):
                if doc_id is None:
                    st.error("Usuario docente no localizado en `users_padron`.")
                else:
                    conn = _open_rvoe_conn()
                    with conn:
                        with conn.cursor() as cur:
                            cur.execute("UPDATE users_padron SET cedula_profesional = %s WHERE id = %s;", (ced_in.strip(), doc_id))
                    conn.close()
                    registrar_auditoria_rvoe(usuario_actual, rol_actual, "REGISTRO_CEDULA_DOCENTE", f"Cédula: {ced_in.strip()}")
                    st.success(f"✅ Cédula Profesional **{ced_in.strip()}** registrada y auditada correctamente.")

    with tab_rev:
        filtro_est = st.radio("Mostrar evidencias:", ["Pendientes de calificar", "Todas las entregas"], horizontal=True, key="rvoe_doc_filtro_ent")
        where_sql = "WHERE e.calificacion_docente IS NULL" if filtro_est == "Pendientes de calificar" else ""

        conn = _open_rvoe_conn()
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT e.id, u.usuario, COALESCE(u.matricula, ''), m.clave_uac, m.nombre_materia, m.cuatrimestre,
                       l.titulo, e.evidencia_url, e.texto_resumen, e.conteo_palabras,
                       e.calificacion_docente, COALESCE(e.retroalimentacion_docente, ''),
                       TO_CHAR(e.fecha_entrega AT TIME ZONE 'America/Hermosillo', 'DD/MM/YYYY HH24:MI')
                FROM rvoe_entregas_alumnos e
                JOIN users_padron u ON e.user_id = u.id
                JOIN rvoe_lecciones l ON e.leccion_id = l.id
                JOIN rvoe_materias m ON l.materia_id = m.id
                {where_sql}
                ORDER BY e.fecha_entrega DESC
                LIMIT 60;
                """
            )
            entregas = cur.fetchall()
        conn.close()

        if not entregas:
            st.success("🎉 No hay evidencias pendientes en este filtro.")
        else:
            for ent in entregas:
                (e_id, al_nom, al_mat, c_uac, n_mat, cuat, tit_l, ev_url, txt_res, palabras, cal_doc, retro_doc, f_ent) = ent
                badge = f"Calif: {float(cal_doc):.1f}" if cal_doc is not None else "⏳ Pendiente"
                with st.expander(f"[{badge}] {al_mat} — {al_nom} | {c_uac} ({cuat}° Cuat.) — {tit_l} ({f_ent})"):
                    if ev_url:
                        st.markdown(f"📎 **Archivo / Audio / PDF en la Nube:** [{ev_url}]({ev_url})")
                    if txt_res:
                        st.caption(f"✍️ Conteo oficial: **{palabras} palabras**")
                        st.text_area("Texto / Resumen entregado:", value=txt_res, height=110, disabled=True, key=f"txt_ev_{e_id}")

                    c1, c2 = st.columns([1, 2.5])
                    nota_in = c1.number_input("Calificación (5.0 a 10.0):", min_value=5.0, max_value=10.0, value=float(cal_doc) if cal_doc is not None else 8.0, step=0.5, key=f"nota_ev_{e_id}")
                    retro_in = c2.text_input("Retroalimentación académica escrita:", value=retro_doc, key=f"retro_ev_{e_id}")
                    if st.button("✅ Asentar Revisión de Evidencia", key=f"btn_cal_ev_{e_id}", type="primary"):
                        if not cedula_actual and not is_owner:
                            st.warning("⚠️ Registra primero tu **Cédula Profesional** en la pestaña 1.")
                        else:
                            conn = _open_rvoe_conn()
                            with conn:
                                with conn.cursor() as cur:
                                    cur.execute(
                                        """
                                        UPDATE rvoe_entregas_alumnos
                                        SET calificacion_docente = %s, retroalimentacion_docente = %s,
                                            calificado_por = %s, fecha_revision = NOW()
                                        WHERE id = %s;
                                        """,
                                        (float(nota_in), retro_in.strip(), doc_id, e_id),
                                    )
                            conn.close()
                            registrar_auditoria_rvoe(usuario_actual, rol_actual, "REVISION_EVIDENCIA_RVOE", f"Entrega #{e_id} | {al_mat} | {c_uac} = {nota_in:.1f}")
                            st.success(f"Calificación **{nota_in:.1f}** guardada para {al_nom}.")
                            st.rerun()

    with tab_actas:
        conn = _open_rvoe_conn()
        with conn.cursor() as cur:
            cur.execute("SELECT id, usuario, COALESCE(matricula, 'CEI-2026-' || LPAD(id::text, 4, '0')), COALESCE(cuatrimestre_actual, 1) FROM users_padron WHERE LOWER(COALESCE(rol,'estudiante')) IN ('estudiante','student','alumno') ORDER BY usuario;")
            lista_al = cur.fetchall()
            cur.execute("SELECT id, clave_uac, nombre_materia, cuatrimestre, campo_disciplinar FROM rvoe_materias WHERE activa = TRUE ORDER BY cuatrimestre, clave_uac;")
            lista_mat = cur.fetchall()
        conn.close()

        if not lista_al or not lista_mat:
            st.info("Asegúrate de tener alumnos registrados y materias cargadas desde **Control Escolar**.")
            return

        mapa_al = {f"{a[2]} — {a[1]} (Cuat. {a[3]}°)": a for a in lista_al}
        mapa_mat = {f"{m[3]}° Cuat. | {m[1]} — {m[2]}": m for m in lista_mat}

        c_a, c_m, c_c = st.columns([1.4, 1.6, 1.0])
        sel_al = c_a.selectbox("Alumno(a):", list(mapa_al.keys()), key="acta_sel_al")
        sel_mat = c_m.selectbox("Unidad de Aprendizaje (UAC):", list(mapa_mat.keys()), key="acta_sel_mat")
        ciclo_act = c_c.selectbox("Ciclo Cuatrimestral:", ["2026-2027/C1", "2026-2027/C2", "2026-2027/C3"], key="acta_sel_ciclo")

        al_id, al_nom, al_mat, _ = mapa_al[sel_al]
        mat_id, clave_uac, nom_mat, cuat_m, campo_m = mapa_mat[sel_mat]

        if "ingl" in nom_mat.lower() or "comunicaci" in campo_m.lower():
            if st.button("🔄 Importar Equivalencia Automática desde CEI English (5.0–10.0)", key="btn_sync_cei_sep"):
                conn = _open_rvoe_conn()
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT AVG(COALESCE(best_quiz_numeric, 0) * 0.35 + COALESCE(best_speaking_score, 0) * 0.25 + COALESCE(video_score_100, 0) * 0.25 + COALESCE(summary_score_100, 0) * 0.15)
                        FROM lessons_folios WHERE user_id = %s;
                        """,
                        (al_id,),
                    )
                    avg_row = cur.fetchone()
                conn.close()
                pct_cei = float(avg_row[0] or 0.0) if avg_row else 0.0
                eq_sep = convertir_porcentaje_cei_a_sep(pct_cei)
                st.session_state["acta_sugerida_cei"] = eq_sep
                st.info(f"Promedio formativo CEI English: **{pct_cei:.1f}%** → Equivalencia Oficial SEP: **{eq_sep:.1f}**")

        sug = float(st.session_state.get("acta_sugerida_cei", 8.0))
        with st.form("form_asentar_acta_rvoe"):
            p1, p2, ef = st.columns(3)
            v_p1 = p1.number_input("1er Parcial (30%):", 5.0, 10.0, sug, 0.5)
            v_p2 = p2.number_input("2do Parcial (30%):", 5.0, 10.0, sug, 0.5)
            v_ef = ef.number_input("Examen Final (40%):", 5.0, 10.0, sug, 0.5)
            prom_calc = round(v_p1 * 0.30 + v_p2 * 0.30 + v_ef * 0.40, 1)
            nota_sep = 5.0 if prom_calc < 6.0 else prom_calc
            est_sep = "Acreditada" if nota_sep >= 6.0 else "No Acreditada"
            st.markdown(f"**Calificación Final Calculada:** `{nota_sep:.1f}`  •  **Estatus Oficial:** **{est_sep}**")

            if st.form_submit_button("🏛️ Firmar y Asentar Acta Oficial en Kárdex", type="primary"):
                if not cedula_actual and not is_owner:
                    st.warning("⚠️ Registra primero tu **Cédula Profesional** en la pestaña 1.")
                else:
                    now_str = datetime.now(ZoneInfo("America/Hermosillo")).strftime("%Y%m%d%H%M")
                    folio_acta = f"ACTA-{clave_uac}-{al_mat}-{now_str}"
                    conn = _open_rvoe_conn()
                    with conn:
                        with conn.cursor() as cur:
                            cur.execute(
                                """
                                INSERT INTO rvoe_calificaciones_oficiales (
                                    user_id, materia_id, ciclo_cuatrimestral, parcial_1, parcial_2,
                                    examen_final, calificacion_final, estatus, folio_acta, asentada_por, fecha_asentamiento
                                )
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                                ON CONFLICT (user_id, materia_id, ciclo_cuatrimestral) DO UPDATE SET
                                    parcial_1 = EXCLUDED.parcial_1,
                                    parcial_2 = EXCLUDED.parcial_2,
                                    examen_final = EXCLUDED.examen_final,
                                    calificacion_final = EXCLUDED.calificacion_final,
                                    estatus = EXCLUDED.estatus,
                                    folio_acta = EXCLUDED.folio_acta,
                                    asentada_por = EXCLUDED.asentada_por,
                                    fecha_asentamiento = NOW();
                                """,
                                (al_id, mat_id, ciclo_act, v_p1, v_p2, v_ef, nota_sep, est_sep, folio_acta, doc_id),
                            )
                    conn.close()
                    registrar_auditoria_rvoe(usuario_actual, rol_actual, "ASIENTO_ACTA_OFICIAL", f"{folio_acta} | {clave_uac} = {nota_sep:.1f} ({est_sep})")
                    st.success(f"✅ Acta **{folio_acta}** asentada: **{nota_sep:.1f} ({est_sep})** — Disponible de inmediato en Kárdex PDF.")
