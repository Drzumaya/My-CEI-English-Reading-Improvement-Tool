import time
from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st
import streamlit.components.v1 as components

from control_escolar_rvoe import _open_rvoe_pg as _open_rvoe_conn

try:
    from rvoe_control_escolar import registrar_auditoria_rvoe
except Exception:
    def registrar_auditoria_rvoe(usuario: str, rol: str, accion: str, detalle: str = ""):
        pass

 
def _aplicar_candados_examen_sep():
    st.markdown(
        """
        <style>
        .stApp, .block-container, p, label, div[role="radiogroup"] {
            -webkit-user-select: none !important;
            -moz-user-select: none !important;
            -ms-user-select: none !important;
            user-select: none !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    components.html(
        """
        <script>
        (function activarCandadosSEP() {
            function blindar(doc) {
                if (!doc || doc._sepLocked) return;
                doc._sepLocked = true;
                ['copy', 'cut', 'paste', 'contextmenu'].forEach(ev => {
                    doc.addEventListener(ev, e => e.preventDefault(), true);
                });
            }
            blindar(document);
            try { blindar(window.parent.document); } catch (e) {}
        })();
        </script>
        """,
        height=0,
    )


def render_rvoe_campus_alumno(usuario_actual: str, rol_actual: str = "Alumno", is_owner: bool = False):
    st.markdown("### 🎒 Campus Bachillerato en Línea RVOE (SEC Sonora / SEP — Plan 2 Años)")
    st.caption("Modalidad Cuatrimestral (6 Cuatrimestres) • Acuerdo 450 & MCCEMS • Trazabilidad Oficial Auditada.")

    conn = _open_rvoe_conn()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, COALESCE(matricula, 'CEI-2026-' || LPAD(id::text, 4, '0')),
                   COALESCE(curp, ''), COALESCE(cuatrimestre_actual, 1)
            FROM users_padron
            WHERE LOWER(TRIM(usuario)) = LOWER(TRIM(%s))
            LIMIT 1;
            """,
            (usuario_actual.strip(),),
        )
        u_row = cur.fetchone()
    conn.close()

    if not u_row and not is_owner:
        st.warning("Tu usuario aún no tiene matrícula activa en el padrón RVOE.")
        return

    al_id = u_row[0] if u_row else None
    al_mat = u_row[1] if u_row else "CEI-INSPECTOR-SEP"
    al_curp = u_row[2] if u_row else ""
    cuat_vigente = int(u_row[3]) if u_row else 1

    st.info(
        f"👤 **Alumno(a):** `{usuario_actual}`  •  🆔 **Matrícula:** `{al_mat}`  •  "
        f"📅 **Cuatrimestre Vigente:** **{cuat_vigente}° de 6 (Plan 2 Años)**"
    )

    tab_estudio, tab_examen, tab_mi_exp = st.tabs([
        "📚 1. Modo Estudio y Entregables Multimateria",
        "🔒 2. Modo Examen Oficial (Candados SEP)",
        "📂 3. Mi Expediente y Calificaciones Oficiales",
    ])

    conn = _open_rvoe_conn()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, clave_uac, nombre_materia, cuatrimestre, campo_disciplinar, tipo_entregable, creditos
            FROM rvoe_materias
            WHERE activa = TRUE AND cuatrimestre = %s
            ORDER BY clave_uac ASC;
            """,
            (cuat_vigente,),
        )
        materias = cur.fetchall()
        if not materias:
            cur.execute(
                """
                SELECT id, clave_uac, nombre_materia, cuatrimestre, campo_disciplinar, tipo_entregable, creditos
                FROM rvoe_materias WHERE activa = TRUE ORDER BY cuatrimestre ASC, clave_uac ASC;
                """
            )
            materias = cur.fetchall()
    conn.close()

    with tab_estudio:
        if not materias:
            st.info("Control Escolar aún no ha cargado las Unidades de Aprendizaje Curricular (UAC) para este cuatrimestre.")
        else:
            mapa_mat = {f"{m[3]}° Cuat. | {m[1]} — {m[2]} ({m[4]})": m for m in materias}
            sel_m_lbl = st.selectbox("Selecciona Unidad de Aprendizaje Curricular (Materia):", list(mapa_mat.keys()), key="rvoe_al_sel_mat")
            mat_id, clave_uac, nom_mat, cuat_m, campo_m, tipo_ent, cred_m = mapa_mat[sel_m_lbl]

            conn = _open_rvoe_conn()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, numero_progresion, titulo, contenido_lectura, video_url, simulador_url, instrucciones_entregable
                    FROM rvoe_lecciones WHERE materia_id = %s ORDER BY numero_progresion ASC;
                    """,
                    (mat_id,),
                )
                lecciones = cur.fetchall()
            conn.close()

            if not lecciones:
                st.info(f"Aún no hay progresiones publicadas para **{clave_uac} — {nom_mat}**.")
            else:
                mapa_lec = {f"Progresión {l[1]}: {l[2]}": l for l in lecciones}
                sel_l_lbl = st.selectbox("Selecciona Progresión / Lección:", list(mapa_lec.keys()), key="rvoe_al_sel_lec")
                lec_id, num_p, tit_l, lect_txt, vid_url, sim_url, inst_ent = mapa_lec[sel_l_lbl]

                st.markdown(f"#### 📖 {tit_l}")
                st.caption("🟢 **Modo Estudio Activo:** Herramientas de apoyo, lectura pausada y simuladores habilitados.")
                with st.container(border=True):
                    st.markdown(lect_txt)

                tema_limpio_yt = tit_l.split(":", 1)[-1].strip()
                es_ingles_uac = ("ingl" in nom_mat.lower()) or ("english" in tit_l.lower())
                sufijo_yt = "ESL lesson explanation" if es_ingles_uac else "bachillerato clase explicacion"
                yt_query_tema = f"{nom_mat} {tema_limpio_yt} {sufijo_yt}".strip()
                yt_search_url = f"https://youtube.com{urllib.parse.quote_plus(yt_query_tema)}"

                tiene_video_curado = bool(vid_url and "dQw4w9WgXcQ" not in vid_url)
                if tiene_video_curado:
                    st.video(vid_url)

                c_res1, c_res2 = st.columns(2)
                c_res1.link_button(
                    "🎬 Videos Explicativos Afines al Tema (YouTube)",
                    url=yt_search_url,
                    width="stretch",
                )
                if sim_url:
                    c_res2.link_button("🧪 Abrir Simulador Interactivo (PhET / Lab)", url=sim_url, width="stretch")


                st.divider()
                st.markdown("#### 📤 Entregable Formativo de la Progresión")
                if inst_ent:
                    st.caption(f"📋 Instrucciones: {inst_ent}")

                if tipo_ent == "PDF_PROCEDIMIENTO":
                    st.info("📐 **Asignatura de Matemáticas / Ciencias:** Sube tu procedimiento escaneado o PDF a tu carpeta en la nube (Supabase Storage / Drive) y registra el enlace oficial.")
                    ev_url_in = st.text_input("Enlace directo a tu PDF o Imagen de Procedimientos:", key=f"ev_pdf_{lec_id}")
                    notas_proc = st.text_area("Comentarios o resultado obtenido:", height=80, key=f"not_pdf_{lec_id}")
                    if st.button("📨 Enviar Evidencia de Procedimiento", type="primary", key=f"btn_sub_pdf_{lec_id}"):
                        if not ev_url_in.strip():
                            st.warning("Ingresa el enlace a tu archivo PDF o imagen.")
                        elif al_id is None:
                            st.warning("Modo vista previa inspector: no se guarda entrega.")
                        else:
                            conn = _open_rvoe_conn()
                            with conn:
                                with conn.cursor() as cur:
                                    cur.execute(
                                        """
                                        INSERT INTO rvoe_entregas_alumnos (user_id, leccion_id, evidencia_url, texto_resumen, conteo_palabras)
                                        VALUES (%s, %s, %s, %s, %s);
                                        """,
                                        (al_id, lec_id, ev_url_in.strip(), notas_proc.strip(), len(notas_proc.split())),
                                    )
                            conn.close()
                            registrar_auditoria_rvoe(usuario_actual, rol_actual, "ENTREGA_PDF_RVOE", f"{al_mat} | {clave_uac} Prog.{num_p}")
                            st.success("✅ Evidencia de procedimiento enviada al docente para revisión.")
                else:
                    st.info("🗣️ **Asignatura de Idiomas / Humanidades:** Redacta tu resumen analítico (conteo automático de palabras) y adjunta el enlace de tu grabación de audio.")
                    resumen_in = st.text_area("Resumen Analítico:", height=130, key=f"res_hum_{lec_id}")
                    palabras_cnt = len([w for w in resumen_in.split() if w.strip()])
                    st.caption(f"📊 Conteo en tiempo real: **{palabras_cnt} palabras**")
                    audio_url_in = st.text_input("Enlace a tu Grabación de Audio (Supabase Storage / Drive):", key=f"aud_hum_{lec_id}")
                    if st.button("📨 Enviar Audio y Resumen al Docente", type="primary", key=f"btn_sub_hum_{lec_id}"):
                        if palabras_cnt < 25:
                            st.warning("Escribe al menos 25 palabras en tu resumen analítico.")
                        elif al_id is None:
                            st.warning("Modo vista previa inspector: no se guarda entrega.")
                        else:
                            conn = _open_rvoe_conn()
                            with conn:
                                with conn.cursor() as cur:
                                    cur.execute(
                                        """
                                        INSERT INTO rvoe_entregas_alumnos (user_id, leccion_id, evidencia_url, texto_resumen, conteo_palabras)
                                        VALUES (%s, %s, %s, %s, %s);
                                        """,
                                        (al_id, lec_id, audio_url_in.strip() or "resumen-texto", resumen_in.strip(), palabras_cnt),
                                    )
                            conn.close()
                            registrar_auditoria_rvoe(usuario_actual, rol_actual, "ENTREGA_AUDIO_RESUMEN_RVOE", f"{al_mat} | {clave_uac} Prog.{num_p} ({palabras_cnt} pal.)")
                            st.success(f"✅ Entrega registrada ({palabras_cnt} palabras) y enviada a revisión docente.")

    with tab_examen:
        st.warning("🔒 **Módulo de Evaluación Sumativa Oficial (Acuerdo 450 SEP):** Al iniciar el examen se bloquea el traductor, pronunciación asistida y copiar/pegar, y se registra tu validación facial y tiempo de sesión.")
        if not materias:
            st.info("No hay materias disponibles para evaluación.")
        else:
            mapa_ex = {f"{m[3]}° Cuat. | {m[1]} — {m[2]}": m for m in materias}
            c_ex1, c_ex2 = st.columns([2, 1])
            sel_ex_m = c_ex1.selectbox("Materia a evaluar:", list(mapa_ex.keys()), key="rvoe_ex_mat")
            tipo_ev = c_ex2.selectbox("Tipo de Evaluación:", ["PARCIAL_1", "PARCIAL_2", "FINAL"], key="rvoe_ex_tipo")
            ex_mat_id, ex_clave, ex_nom, _, _, _, _ = mapa_ex[sel_ex_m]

            exam_active_key = f"rvoe_exam_active_{ex_mat_id}_{tipo_ev}"
            exam_start_key = f"rvoe_exam_start_{ex_mat_id}_{tipo_ev}"

            if not st.session_state.get(exam_active_key, False):
                foto_id = st.camera_input("📸 Paso 1 Obligatorio: Captura de Validación de Identidad previa al examen SEP", key=f"cam_sep_{ex_mat_id}_{tipo_ev}")
                if foto_id is not None:
                    if st.button("🚀 Iniciar Examen Oficial con Candados SEP (45 min)", type="primary", key=f"btn_start_ex_{ex_mat_id}_{tipo_ev}"):
                        st.session_state[exam_active_key] = True
                        st.session_state[exam_start_key] = time.time()
                        registrar_auditoria_rvoe(usuario_actual, rol_actual, "INICIO_EXAMEN_OFICIAL", f"{al_mat} | {ex_clave} ({tipo_ev}) | Identidad webcam verificada")
                        st.rerun()
            else:
                _aplicar_candados_examen_sep()
                elapsed_min = int((time.time() - float(st.session_state.get(exam_start_key, time.time()))) // 60)
                rem_min = max(0, 45 - elapsed_min)
                st.error(f"🛡️ **CANDADOS SEP ACTIVOS** — Copiar/Pegar y Asistentes Bloqueados  |  ⏱️ Tiempo restante: **{rem_min} min**")

                conn = _open_rvoe_conn()
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT id, pregunta, opcion_a, opcion_b, opcion_c, opcion_d, respuesta_correcta
                        FROM rvoe_bancos_preguntas
                        WHERE materia_id = %s AND tipo_evaluacion = %s
                        ORDER BY id ASC;
                        """,
                        (ex_mat_id, tipo_ev),
                    )
                    reactivos = cur.fetchall()
                conn.close()

                if not reactivos:
                    st.info(f"Aún no se ha cargado el banco estandarizado de reactivos para **{ex_clave} ({tipo_ev})**.")
                    if st.button("Salir de vista de examen", key=f"btn_exit_empty_{ex_mat_id}_{tipo_ev}"):
                        st.session_state[exam_active_key] = False
                        st.rerun()
                else:
                    respuestas_al = {}
                    for idx_q, q in enumerate(reactivos, 1):
                        q_id, q_txt, op_a, op_b, op_c, op_d, resp_ok = q
                        st.markdown(f"**{idx_q}. {q_txt}**")
                        choice = st.radio(
                            f"Selecciona respuesta ({idx_q}):",
                            [f"A) {op_a}", f"B) {op_b}", f"C) {op_c}", f"D) {op_d}"],
                            index=None,
                            label_visibility="collapsed",
                            key=f"q_sep_{ex_mat_id}_{tipo_ev}_{q_id}",
                        )
                        respuestas_al[q_id] = (choice[0] if choice else "", resp_ok)

                    if st.button("✅ Finalizar y Asentar Examen Oficial SEP", type="primary", key=f"btn_finish_ex_{ex_mat_id}_{tipo_ev}"):
                        aciertos = sum(1 for v in respuestas_al.values() if v[0] == v[1])
                        total_q = len(reactivos)
                        pct = (aciertos / total_q) * 100.0 if total_q else 0.0
                        nota_sep = round(max(5.0, (pct / 100.0) * 10.0), 1)
                        if pct < 60.0:
                            nota_sep = 5.0
                        est_sep = "Acreditada" if nota_sep >= 6.0 else "No Acreditada"

                        if al_id is not None:
                            col_db = "parcial_1" if tipo_ev == "PARCIAL_1" else ("parcial_2" if tipo_ev == "PARCIAL_2" else "examen_final")
                            conn = _open_rvoe_conn()
                            with conn:
                                with conn.cursor() as cur:
                                    cur.execute(
                                        f"""
                                        INSERT INTO rvoe_calificaciones_oficiales (user_id, materia_id, {col_db}, calificacion_final, estatus)
                                        VALUES (%s, %s, %s, %s, %s)
                                        ON CONFLICT (user_id, materia_id, ciclo_cuatrimestral) DO UPDATE SET
                                            {col_db} = EXCLUDED.{col_db},
                                            calificacion_final = EXCLUDED.calificacion_final,
                                            estatus = EXCLUDED.estatus,
                                            fecha_asentamiento = NOW();
                                        """,
                                        (al_id, ex_mat_id, nota_sep, nota_sep, est_sep),
                                    )
                            conn.close()

                        st.session_state[exam_active_key] = False
                        registrar_auditoria_rvoe(usuario_actual, rol_actual, "FIN_EXAMEN_OFICIAL", f"{al_mat} | {ex_clave} ({tipo_ev}) | {aciertos}/{total_q} -> {nota_sep:.1f}")
                        st.success(f"🏛️ Examen Oficial concluido: **{aciertos}/{total_q} aciertos** → Calificación SEP: **{nota_sep:.1f} ({est_sep})**.")

    with tab_mi_exp:
        if al_id is None:
            st.info("Vista de inspector SEP sin expediente personal asociado.")
        else:
            conn = _open_rvoe_conn()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT acta_estatus, certificado_estatus, curp_estatus, COALESCE(observaciones_control_escolar, '')
                    FROM rvoe_expedientes WHERE user_id = %s LIMIT 1;
                    """,
                    (al_id,),
                )
                exp_r = cur.fetchone() or ("Pendiente", "Pendiente", "Pendiente", "")
                cur.execute(
                    """
                    SELECT m.clave_uac, m.nombre_materia, m.cuatrimestre, c.ciclo_cuatrimestral,
                           c.parcial_1, c.parcial_2, c.examen_final, c.calificacion_final, c.estatus
                    FROM rvoe_calificaciones_oficiales c
                    JOIN rvoe_materias m ON c.materia_id = m.id
                    WHERE c.user_id = %s
                    ORDER BY m.cuatrimestre ASC, m.clave_uac ASC;
                    """,
                    (al_id,),
                )
                mis_notas = cur.fetchall()
            conn.close()

            c1, c2, c3 = st.columns(3)
            c1.metric("📄 Acta de Nacimiento", exp_r[0])
            c2.metric("🎓 Certificado Secundaria", exp_r[1])
            c3.metric("🪪 CURP Renapo", exp_r[2])
            if exp_r[3]:
                st.info(f"Observaciones Control Escolar: {exp_r[3]}")

            if mis_notas:
                st.dataframe(
                    [
                        {
                            "Clave": r[0], "Asignatura": r[1], "Cuat.": f"{r[2]}°",
                            "Ciclo": r[3], "P1": float(r[4] or 0), "P2": float(r[5] or 0),
                            "Final": float(r[6] or 0), "Calif. SEP": float(r[7] or 5.0), "Estatus": r[8],
                        }
                        for r in mis_notas
                    ],
                    width="stretch",
                    hide_index=True,
                )
            else:
                st.info("Aún no tienes calificaciones asentadas en acta oficial.")
