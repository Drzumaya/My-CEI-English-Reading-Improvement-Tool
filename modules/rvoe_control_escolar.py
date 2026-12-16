import csv
import io
import os
from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

try:
    from core.database import _open_legal_pg_conn as _open_rvoe_conn
except Exception:
    import psycopg2
    def _open_rvoe_conn():
        db_url = str(st.secrets.get("DATABASE_URL") or st.secrets.get("POSTGRES_URL") or "").strip()
        return psycopg2.connect(db_url)


def registrar_auditoria_rvoe(usuario: str, rol: str, accion: str, detalle: str = ""):
    try:
        conn = _open_rvoe_conn()
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO rvoe_logs_auditoria (usuario_nombre, rol, accion, detalle)
                    VALUES (%s, %s, %s, %s);
                    """,
                    (str(usuario or "Sistema"), str(rol or "Admin"), str(accion), str(detalle)),
                )
        conn.close()
    except Exception:
        pass


def _generar_kardex_pdf_bytes(alumno: dict, califs: list[dict], ciclo_emision: str) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=letter,
        leftMargin=0.55 * inch, rightMargin=0.55 * inch,
        topMargin=0.5 * inch, bottomMargin=0.5 * inch,
    )
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("KTitle", parent=styles["Heading1"], fontSize=13, textColor=colors.HexColor("#0F2240"), alignment=1, spaceAfter=2)
    sub_st = ParagraphStyle("KSub", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#334155"), alignment=1, spaceAfter=10)
    cell_st = ParagraphStyle("KCell", parent=styles["Normal"], fontSize=8.5, leading=10.5)
    foot_st = ParagraphStyle("KFoot", parent=styles["Normal"], fontSize=8, textColor=colors.HexColor("#475569"), alignment=1)

    now_sonora = datetime.now(ZoneInfo("America/Hermosillo")).strftime("%d/%m/%Y %H:%M hrs")
    story = [
        Paragraph("CAREER ENGLISH INSTITUTE — BACHILLERATO GENERAL EN LÍNEA", title_st),
        Paragraph("HISTORIAL ACADÉMICO OFICIAL (KÁRDEX) • PLAN CUATRIMESTRAL 2 AÑOS (6 CUATRIMESTRES) • ACUERDO 450 SEP", sub_st),
    ]

    info_data = [
        [Paragraph(f"<b>Alumno(a):</b> {alumno.get('usuario', '')}", cell_st), Paragraph(f"<b>Matrícula:</b> {alumno.get('matricula', '')}", cell_st)],
        [Paragraph(f"<b>CURP:</b> {alumno.get('curp') or 'PENDIENTE DE VALIDACIÓN'}", cell_st), Paragraph(f"<b>Cuatrimestre Actual:</b> {alumno.get('cuatrimestre', 1)}° de 6 (2 Años)", cell_st)],
        [Paragraph(f"<b>Ciclo de Emisión:</b> {ciclo_emision}", cell_st), Paragraph(f"<b>Fecha Emisión (Sonora):</b> {now_sonora}", cell_st)],
    ]
    t_info = Table(info_data, colWidths=[4.1 * inch, 3.2 * inch])
    t_info.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#0F2240")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([t_info, Spacer(1, 10)])

    headers = ["Clave UAC", "Unidad de Aprendizaje Curricular", "Cuat.", "Ciclo", "Calif. (5-10)", "Estatus"]
    rows_tbl = [headers]
    notas_num = []
    for c in califs:
        cf = float(c.get("calificacion_final") or 5.0)
        if str(c.get("estatus")) in ("Acreditada", "No Acreditada"):
            notas_num.append(cf)
        rows_tbl.append([
            str(c.get("clave_uac") or ""),
            Paragraph(str(c.get("nombre_materia") or ""), cell_st),
            f"{c.get('cuatrimestre', 1)}°",
            str(c.get("ciclo_cuatrimestral") or ""),
            f"{cf:.1f}",
            str(c.get("estatus") or "Cursando"),
        ])

    if len(rows_tbl) == 1:
        rows_tbl.append(["—", "Sin asignaturas asentadas en acta oficial aún", "—", "—", "—", "—"])

    prom_gral = (sum(notas_num) / len(notas_num)) if notas_num else 0.0
    t_grades = Table(rows_tbl, colWidths=[0.9 * inch, 2.95 * inch, 0.55 * inch, 1.05 * inch, 0.85 * inch, 1.0 * inch], repeatRows=1)
    t_grades.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F2240")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ALIGN", (2, 1), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94A3B8")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F5F9")]),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([t_grades, Spacer(1, 10)])

    story.append(Paragraph(f"<b>PROMEDIO GENERAL ACUMULADO: {prom_gral:.2f}</b>  |  Escala Oficial SEP: 5.0 a 10.0 (Mínima Aprobatoria: 6.0)", cell_st))
    story.extend([Spacer(1, 28), Paragraph("_____________________________________________<br/><b>Dirección de Control Escolar y Servicios Académicos</b><br/>Career English Institute • Agua Prieta, Sonora, México", foot_st)])

    doc.build(story)
    return buf.getvalue()


def render_rvoe_control_escolar(usuario_actual: str, rol_actual: str = "Administrador", is_owner: bool = False):
    st.markdown("### 🏛️ Control Escolar RVOE (SEC Sonora / SEP — Plan Cuatrimestral 2 Años)")
    st.caption("Gestión de Expedientes Digitales (CURP, Acta, Certificado), Carga Masiva Cuatrimestral CSV y Emisión de Kárdex Oficial.")

    tab_exp, tab_csv, tab_kardex = st.tabs([
        "📂 1. Expediente Digital Alumno",
        "📥 2. Importador Masivo CSV (6 Cuatrimestres)",
        "📜 3. Emisión de Kárdex Oficial PDF",
    ])

    conn = _open_rvoe_conn()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, usuario, COALESCE(matricula, 'CEI-2026-' || LPAD(id::text, 4, '0')),
                   COALESCE(curp, ''), COALESCE(cuatrimestre_actual, 1)
            FROM users_padron
            WHERE LOWER(COALESCE(rol, 'estudiante')) IN ('estudiante', 'student', 'alumno')
            ORDER BY usuario ASC;
            """
        )
        alumnos = cur.fetchall()
    conn.close()

    with tab_exp:
        if not alumnos:
            st.info("Aún no hay alumnos registrados en `users_padron`.")
        else:
            mapa_al = {f"{a[2]} — {a[1]} (Cuat. {a[4]}°)": a for a in alumnos}
            sel_al_lbl = st.selectbox("Selecciona Alumno(a) a validar:", list(mapa_al.keys()), key="rvoe_exp_sel_al")
            al_id, al_nom, al_mat, al_curp_db, al_cuat_db = mapa_al[sel_al_lbl]

            conn = _open_rvoe_conn()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT curp, acta_nacimiento_url, acta_estatus,
                           certificado_secundaria_url, certificado_estatus,
                           curp_doc_url, curp_estatus, observaciones_control_escolar
                    FROM rvoe_expedientes WHERE user_id = %s LIMIT 1;
                    """,
                    (al_id,),
                )
                exp = cur.fetchone() or (al_curp_db, "", "Pendiente", "", "Pendiente", "", "Pendiente", "")
            conn.close()

            with st.form("form_rvoe_expediente"):
                c1, c2 = st.columns([2, 1])
                curp_in = c1.text_input("CURP Oficial (18 caracteres):", value=exp[0] or al_curp_db, max_chars=18).upper()
                cuat_in = c2.selectbox("Cuatrimestre Vigente (Plan 2 Años):", [1, 2, 3, 4, 5, 6], index=max(0, min(5, int(al_cuat_db) - 1)))

                estatus_opts = ["Pendiente", "Validado", "Rechazado"]
                d1, d2 = st.columns([2.5, 1])
                acta_url = d1.text_input("Enlace Acta de Nacimiento (Supabase Storage / Drive):", value=exp[1] or "")
                acta_st = d2.selectbox("Estatus Acta:", estatus_opts, index=estatus_opts.index(exp[2]) if exp[2] in estatus_opts else 0)

                e1, e2 = st.columns([2.5, 1])
                cert_url = e1.text_input("Enlace Certificado de Secundaria:", value=exp[3] or "")
                cert_st = e2.selectbox("Estatus Certificado:", estatus_opts, index=estatus_opts.index(exp[4]) if exp[4] in estatus_opts else 0)

                f1, f2 = st.columns([2.5, 1])
                curp_url = f1.text_input("Enlace Constancia CURP Renapo:", value=exp[5] or "")
                curp_st = f2.selectbox("Estatus CURP:", estatus_opts, index=estatus_opts.index(exp[6]) if exp[6] in estatus_opts else 0)

                obs_in = st.text_area("Observaciones de Control Escolar:", value=exp[7] or "", height=70)
                if st.form_submit_button("💾 Guardar y Auditar Expediente", type="primary"):
                    conn = _open_rvoe_conn()
                    with conn:
                        with conn.cursor() as cur:
                            cur.execute("UPDATE users_padron SET curp = %s, cuatrimestre_actual = %s WHERE id = %s;", (curp_in.strip(), int(cuat_in), al_id))
                            cur.execute(
                                """
                                INSERT INTO rvoe_expedientes (
                                    user_id, curp, acta_nacimiento_url, acta_estatus,
                                    certificado_secundaria_url, certificado_estatus,
                                    curp_doc_url, curp_estatus, observaciones_control_escolar, updated_at
                                )
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                                ON CONFLICT (user_id) DO UPDATE SET
                                    curp = EXCLUDED.curp,
                                    acta_nacimiento_url = EXCLUDED.acta_nacimiento_url,
                                    acta_estatus = EXCLUDED.acta_estatus,
                                    certificado_secundaria_url = EXCLUDED.certificado_secundaria_url,
                                    certificado_estatus = EXCLUDED.certificado_estatus,
                                    curp_doc_url = EXCLUDED.curp_doc_url,
                                    curp_estatus = EXCLUDED.curp_estatus,
                                    observaciones_control_escolar = EXCLUDED.observaciones_control_escolar,
                                    updated_at = NOW();
                                """,
                                (al_id, curp_in.strip(), acta_url.strip(), acta_st, cert_url.strip(), cert_st, curp_url.strip(), curp_st, obs_in.strip()),
                            )
                    conn.close()
                    registrar_auditoria_rvoe(usuario_actual, rol_actual, "VALIDACION_EXPEDIENTE", f"Alumno {al_mat} ({al_nom}) | Cuat. {cuat_in}")
                    st.success(f"✅ Expediente de **{al_nom}** ({al_mat}) guardado y registrado en bitácora SEP.")

    with tab_csv:
        st.markdown("Descarga la plantilla oficial para que tus docentes llenen asignaturas y progresiones de los **6 cuatrimestres (2 años)**:")
        sample_csv = (
            "clave_uac,nombre_materia,cuatrimestre,campo_disciplinar,tipo_entregable,creditos,numero_progresion,titulo_leccion,contenido_lectura,video_url,simulador_url\n"
            "MAT-101,Pensamiento Matemático I,1,Matemáticas,PDF_PROCEDIMIENTO,8,1,Progresión 1: Razones y Proporciones,Lectura base de razones y porcentajes aplicados.,https://youtube.com"
            "ING-101,Lengua Extranjera Inglés I,1,Comunicación/Inglés,AUDIO_RESUMEN,8,1,Progresión 1: Present Simple & Daily Routines,Reading text on daily routines in academic settings.,https://youtube.com"
            "CIE-201,La Materia y sus Interacciones,2,Ciencias,PDF_PROCEDIMIENTO,8,1,Progresión 1: Estados de Agregación,Introducción a la estructura atómica y estados de la materia.,https://youtube.com"
        )
        st.download_button("⬇️ Descargar Plantilla CSV RVOE (6 Cuatrimestres)", data=sample_csv.encode("utf-8-sig"), file_name="plantilla_rvoe_cuatrimestral_cei.csv", mime="text/csv")

        up_csv = st.file_uploader("Sube tu archivo CSV de Materias y Progresiones:", type=["csv"], key="rvoe_up_csv")
        if up_csv is not None and st.button("🚀 Importar Materias y Lecciones a Supabase", type="primary"):
            reader = csv.DictReader(io.StringIO(up_csv.getvalue().decode("utf-8-sig")))
            importadas = 0
            conn = _open_rvoe_conn()
            with conn:
                with conn.cursor() as cur:
                    for row in reader:
                        clave = str(row.get("clave_uac") or "").strip().upper()
                        nom_mat = str(row.get("nombre_materia") or "").strip()
                        if not clave or not nom_mat:
                            continue
                        cuat = max(1, min(6, int(row.get("cuatrimestre") or 1)))
                        campo = str(row.get("campo_disciplinar") or "Humanidades").strip()
                        tipo_ent = str(row.get("tipo_entregable") or "AUDIO_RESUMEN").strip().upper()
                        cred = int(row.get("creditos") or 8)
                        cur.execute(
                            """
                            INSERT INTO rvoe_materias (clave_uac, nombre_materia, cuatrimestre, campo_disciplinar, tipo_entregable, creditos)
                            VALUES (%s, %s, %s, %s, %s, %s)
                            ON CONFLICT (clave_uac) DO UPDATE SET
                                nombre_materia = EXCLUDED.nombre_materia,
                                cuatrimestre = EXCLUDED.cuatrimestre,
                                campo_disciplinar = EXCLUDED.campo_disciplinar,
                                tipo_entregable = EXCLUDED.tipo_entregable,
                                creditos = EXCLUDED.creditos
                            RETURNING id;
                            """,
                            (clave, nom_mat, cuat, campo, tipo_ent, cred),
                        )
                        mat_id = cur.fetchone()[0]
                        num_p = int(row.get("numero_progresion") or 1)
                        tit_l = str(row.get("titulo_leccion") or f"Progresión {num_p}").strip()
                        lect = str(row.get("contenido_lectura") or "").strip()
                        vid = str(row.get("video_url") or "").strip()
                        sim = str(row.get("simulador_url") or "").strip()
                        cur.execute(
                            """
                            INSERT INTO rvoe_lecciones (materia_id, numero_progresion, titulo, contenido_lectura, video_url, simulador_url)
                            VALUES (%s, %s, %s, %s, %s, %s)
                            ON CONFLICT (materia_id, numero_progresion) DO UPDATE SET
                                titulo = EXCLUDED.titulo,
                                contenido_lectura = EXCLUDED.contenido_lectura,
                                video_url = EXCLUDED.video_url,
                                simulador_url = EXCLUDED.simulador_url;
                            """,
                            (mat_id, num_p, tit_l, lect, vid, sim),
                        )
                        importadas += 1
            conn.close()
            registrar_auditoria_rvoe(usuario_actual, rol_actual, "IMPORTACION_CSV_RVOE", f"{importadas} progresiones importadas")
            st.success(f"✅ Se importaron/actualizaron **{importadas}** progresiones en Supabase.")

    with tab_kardex:
        if not alumnos:
            st.info("No hay alumnos registrados para emitir Kárdex.")
        else:
            mapa_kx = {f"{a[2]} — {a[1]} (Cuat. {a[4]}°)": a for a in alumnos}
            sel_kx = st.selectbox("Selecciona Alumno(a) para Kárdex Oficial:", list(mapa_kx.keys()), key="rvoe_kx_sel")
            ciclo_kx = st.selectbox("Ciclo Cuatrimestral de Emisión:", ["2026-2027/C1", "2026-2027/C2", "2026-2027/C3"], key="rvoe_kx_ciclo")
            k_id, k_nom, k_mat, k_curp, k_cuat = mapa_kx[sel_kx]

            conn = _open_rvoe_conn()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT m.clave_uac, m.nombre_materia, m.cuatrimestre,
                           c.ciclo_cuatrimestral, c.calificacion_final, c.estatus
                    FROM rvoe_calificaciones_oficiales c
                    JOIN rvoe_materias m ON c.materia_id = m.id
                    WHERE c.user_id = %s
                    ORDER BY m.cuatrimestre ASC, m.clave_uac ASC;
                    """,
                    (k_id,),
                )
                califs_rows = [
                    {
                        "clave_uac": r[0], "nombre_materia": r[1], "cuatrimestre": r[2],
                        "ciclo_cuatrimestral": r[3], "calificacion_final": r[4], "estatus": r[5],
                    }
                    for r in cur.fetchall()
                ]
            conn.close()

            pdf_kx = _generar_kardex_pdf_bytes(
                {"usuario": k_nom, "matricula": k_mat, "curp": k_curp, "cuatrimestre": k_cuat},
                califs_rows,
                ciclo_kx,
            )
            st.download_button(
                f"📜 Descargar Kárdex Oficial PDF — {k_nom}",
                data=pdf_kx,
                file_name=f"KARDEX_RVOE_{k_mat}.pdf",
                mime="application/pdf",
                type="primary",
                on_click=lambda: registrar_auditoria_rvoe(usuario_actual, rol_actual, "EMISION_KARDEX_PDF", f"Kárdex emitido para {k_mat}"),
            )
