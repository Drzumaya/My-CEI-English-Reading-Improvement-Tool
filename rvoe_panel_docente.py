from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st

from control_escolar_rvoe import _open_rvoe_pg as _open_rvoe_conn
from rvoe_control_escolar import registrar_auditoria_rvoe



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
    st.caption("Validación de Cédula Profesional, Revisión de Evidencias, Defensa de Lecciones Situadas (40%) y Actas Oficiales (5.0–10.0).")

    conn = _open_rvoe_conn()
    if not conn:
        st.error("⚠️ Sin conexión activa con PostgreSQL.")
        return

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT u.id,
                   COALESCE(NULLIF(u.cedula_profesional, ''), tp.cedula_profesional, '')
            FROM users_padron u
            LEFT JOIN teacher_profiles tp ON LOWER(TRIM(tp.usuario_login)) = LOWER(TRIM(u.usuario))
            WHERE LOWER(TRIM(u.usuario)) = LOWER(TRIM(%s))
            LIMIT 1;
            """,
            (usuario_actual.strip(),),
        )
        doc_row = cur.fetchone()
    conn.close()

    doc_id = doc_row[0] if doc_row else None
    cedula_actual = str(doc_row[1] or "").strip() if doc_row else ""

    tab_ced, tab_rev, tab_situado, tab_actas = st.tabs([
        "🪪 1. Cédula Profesional",
        "📥 2. Evidencias (Video 10% + Entregable 30%)",
        "🌍 3. Lecciones Situadas y Defensa ZUMI (40%)",
        "📋 4. Asiento de Actas (5.0–10.0)",
    ])

    with tab_ced:
        st.info("El Acuerdo 450 de la SEP exige contar con **Cédula Profesional** registrada antes de asentar calificaciones oficiales.")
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
        st.divider()
        st.markdown("#### 📚 Asignación de Carga Académica por Periodo (Casillas Selectivas)")
        st.caption("Marca las asignaturas asignadas al docente en cada periodo. Esta selección alimenta directamente su **Planeador Semanal y Master Class**.")

        conn_asig = _open_rvoe_conn()
        if conn_asig:
            try:
                with conn_asig:
                    with conn_asig.cursor() as cur:
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS rvoe_docente_asignaciones (
                                id SERIAL PRIMARY KEY,
                                usuario_docente TEXT NOT NULL,
                                materia_id INTEGER NOT NULL,
                                clave_uac TEXT NOT NULL,
                                periodo_num INTEGER NOT NULL DEFAULT 1,
                                activa BOOLEAN DEFAULT TRUE,
                                asignado_por TEXT DEFAULT 'Sistema',
                                created_at TIMESTAMPTZ DEFAULT NOW(),
                                UNIQUE (usuario_docente, materia_id)
                            );
                            """
                        )
                        cur.execute(
                            """
                            SELECT id, clave_uac, nombre_materia, cuatrimestre, campo_disciplinar
                            FROM rvoe_materias
                            WHERE activa = TRUE
                            ORDER BY cuatrimestre ASC, clave_uac ASC;
                            """
                        )
                        todas_mats = cur.fetchall()

                        cur.execute(
                            """
                            SELECT materia_id
                            FROM rvoe_docente_asignaciones
                            WHERE LOWER(TRIM(usuario_docente)) = LOWER(TRIM(%s)) AND activa = TRUE;
                            """,
                            (usuario_actual.strip(),),
                        )
                        ids_asignados = {int(r[0]) for r in cur.fetchall()}

                if not todas_mats:
                    st.info("Control Escolar aún no ha cargado materias en `rvoe_materias`.")
                else:
                    periodos_disp = sorted({int(m[3]) for m in todas_mats})
                    seleccion_nueva_ids = set()

                    for per in periodos_disp:
                        mats_per = [m for m in todas_mats if int(m[3]) == per]
                        with st.expander(f"📘 Periodo {per}° — Seleccionar Materias ({sum(1 for m in mats_per if m[0] in ids_asignados)}/{len(mats_per)} asignadas)", expanded=(per == 1)):
                            cols_chk = st.columns(2)
                            for idx_m, m_item in enumerate(mats_per):
                                m_id_i, c_uac_i, n_mat_i, cuat_i, campo_i = m_item
                                marcado = cols_chk[idx_m % 2].checkbox(
                                    f"**{c_uac_i}** — {n_mat_i} *({campo_i})*",
                                    value=(m_id_i in ids_asignados),
                                    key=f"chk_asig_doc_{usuario_actual}_{m_id_i}",
                                )
                                if marcado:
                                    seleccion_nueva_ids.add((m_id_i, c_uac_i, cuat_i))

                    if st.button("💾 Guardar Carga de Materias Asignadas", type="primary", width="stretch", key=f"btn_save_asig_{usuario_actual}"):
                        conn_sv = _open_rvoe_conn()
                        if conn_sv:
                            try:
                                with conn_sv:
                                    with conn_sv.cursor() as cur:
                                        cur.execute(
                                            "DELETE FROM rvoe_docente_asignaciones WHERE LOWER(TRIM(usuario_docente)) = LOWER(TRIM(%s));",
                                            (usuario_actual.strip(),),
                                        )
                                        for m_id_s, c_uac_s, cuat_s in seleccion_nueva_ids:
                                            cur.execute(
                                                """
                                                INSERT INTO rvoe_docente_asignaciones (
                                                    usuario_docente, materia_id, clave_uac, periodo_num, activa, asignado_por
                                                )
                                                VALUES (%s, %s, %s, %s, TRUE, %s);
                                                """,
                                                (usuario_actual.strip(), m_id_s, c_uac_s, cuat_s, usuario_actual.strip()),
                                            )
                            finally:
                                conn_sv.close()
                        registrar_auditoria_rvoe(usuario_actual, rol_actual, "ASIGNACION_MATERIAS_DOCENTE", f"{usuario_actual} | {len(seleccion_nueva_ids)} materias asignadas")
                        st.success(f"✅ Carga académica actualizada: **{len(seleccion_nueva_ids)} asignaturas** vinculadas a tu perfil.")
                        st.rerun()
            finally:
                conn_asig.close()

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
                       TO_CHAR(e.fecha_entrega AT TIME ZONE 'America/Hermosillo', 'DD/MM/YYYY HH24:MI'),
                       COALESCE(e.video_minutos_vistos, 0.0), COALESCE(e.video_calif_10, 0.0),
                       COALESCE(e.ctx_calif_20, 0.0)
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
                (
                    e_id, al_nom, al_mat, c_uac, n_mat, cuat, tit_l, ev_url,
                    txt_res, palabras, cal_doc, retro_doc, f_ent, vid_min, vid_pts, ctx_pts
                ) = ent
                badge = f"Calif: {float(cal_doc):.1f}" if cal_doc is not None else "⏳ Pendiente"
                with st.expander(f"[{badge}] {al_mat} — {al_nom} | {c_uac} ({cuat}° Cuat.) — {tit_l} ({f_ent})"):
                    st.info(
                        f"🎬 **Video (10%):** `{float(vid_min):.1f} min` (**`{float(vid_pts):.2f}/1.00 pt`**)  •  "
                        f"🌍 **Contextualización (20%):** **`{float(ctx_pts):.2f}/2.00 pts`**"
                    )
                    if ev_url:
                        st.markdown(f"📎 **Archivo / Audio / PDF en la Nube:** [{ev_url}]({ev_url})")
                    if txt_res:
                        st.caption(f"✍️ Conteo oficial: **{palabras} palabras**")
                        st.text_area("Texto / Resumen entregado:", value=txt_res, height=110, disabled=True, key=f"txt_ev_{e_id}")

                    c1, c2 = st.columns([1, 2.5])
                    sugerida = min(10.0, round(float(cal_doc) if cal_doc is not None else (7.0 + float(vid_pts) + float(ctx_pts)), 1))
                    nota_in = c1.number_input("Calificación (5.0 a 10.0):", min_value=5.0, max_value=10.0, value=sugerida, step=0.5, key=f"nota_ev_{e_id}")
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

    with tab_situado:
        st.markdown("#### 🌍 Revisión de Lecciones Situadas por Folio y Defensa Guiada ZUMI (40% = 4.00 pts)")
        st.caption(
            "Consulta directamente las **2 lecciones generadas por cada estudiante** (`🏘️ Local/Comunitario` y `🌎 Nacional/Internacional`), "
            "sus intentos de examen formativo y sus minutos reales con cámara activa en **ZUMI** para evaluar su defensa oral/escrita."
        )

        conn_s = _open_rvoe_conn()
        lecs_situadas = []
        zumi_mins_map = {}
        if conn_s:
            try:
                with conn_s.cursor() as cur:
                    cur.execute("SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'rvoe_lecciones_contextualizadas');")
                    if bool(cur.fetchone()[0]):
                        cur.execute(
                            """
                            SELECT folio, usuario_estudiante, clave_uac, nombre_materia,
                                   COALESCE(ambito_situado, 'LOCAL_COMUNITARIO'),
                                   titulo_leccion, contenido_markdown, intentos_count, mejor_calificacion,
                                   TO_CHAR(updated_at AT TIME ZONE 'America/Hermosillo', 'DD/MM/YYYY HH24:MI')
                            FROM rvoe_lecciones_contextualizadas
                            ORDER BY usuario_estudiante ASC, clave_uac ASC, updated_at DESC
                            LIMIT 80;
                            """
                        )
                        lecs_situadas = cur.fetchall()

                    cur.execute("SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'rvoe_asistencia_zumi_minutos');")
                    if bool(cur.fetchone()[0]):
                        cur.execute(
                            """
                            SELECT LOWER(TRIM(usuario_estudiante)), COALESCE(SUM(minutos_camara_activa), 0.0)
                            FROM rvoe_asistencia_zumi_minutos
                            GROUP BY LOWER(TRIM(usuario_estudiante));
                            """
                        )
                        zumi_mins_map = {str(r[0]): float(r[1] or 0.0) for r in cur.fetchall()}
            except Exception:
                pass
            finally:
                conn_s.close()

        if not lecs_situadas:
            st.info("Aún no hay lecciones contextualizadas generadas por los estudiantes.")
        else:
            alumnos_unicos = sorted({str(x[1]).strip() for x in lecs_situadas if x[1]})
            sel_al_doc = st.selectbox("🎓 Seleccionar Estudiante para auditar sus lecciones y cámara ZUMI:", ["Todos"] + alumnos_unicos, key="doc_sel_al_ctx")

            for lc in lecs_situadas:
                f_lc, u_lc, c_lc, m_lc, amb_lc, tit_lc, md_lc, int_lc, cal_lc, fch_lc = lc
                if sel_al_doc != "Todos" and str(u_lc).strip() != sel_al_doc:
                    continue

                min_z_al = zumi_mins_map.get(str(u_lc).strip().lower(), 0.0)
                pct_z_al = min(100.0, (min_z_al / 180.0) * 100.0)
                etq_amb = "🏘️ Local/Comunitario" if amb_lc == "LOCAL_COMUNITARIO" else "🌎 Nacional/Internacional"

                with st.expander(f"[{etq_amb}] {u_lc} | {c_lc} — {tit_lc} | Folio: {f_lc} | Examen: {float(cal_lc or 0.0):.1f}/10"):
                    st.info(
                        f"🆔 **Folio:** `{f_lc}`  •  📘 **Materia:** {c_lc} — {m_lc}  •  "
                        f"🏆 **Nota Examen Lección:** **`{float(cal_lc or 0.0):.1f}/10.0`** (`{int_lc}` intentos)  •  "
                        f"📷 **Cámara ZUMI:** `{min_z_al:.0f} min` (**`{pct_z_al:.0f}%`**)"
                    )
                    with st.container(height=360, border=True):
                        st.markdown(md_lc)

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
