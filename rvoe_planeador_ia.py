import io
import json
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
    from control_escolar_rvoe import _open_rvoe_pg
except Exception:
    import psycopg
    def _open_rvoe_pg():
        db_url = str(st.secrets.get("DATABASE_URL") or st.secrets.get("POSTGRES_URL") or "").strip()
        return psycopg.connect(db_url, connect_timeout=10, prepare_threshold=None) if db_url else None

try:
    from modules.rvoe_control_escolar import registrar_auditoria_rvoe
except Exception:
    def registrar_auditoria_rvoe(usuario: str, rol: str, accion: str, detalle: str = ""):
        pass

def _llamar_ia_mccems(prompt_txt: str) -> str:
    api_key = str(st.secrets.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("Falta GEMINI_API_KEY en Secrets.")
    from google import genai
    client = genai.Client(api_key=api_key)
    resp = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt_txt,
    )
    return str(getattr(resp, "text", "") or "").strip()

def _generar_pdf_planeacion_mensual(plan: dict, materia: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=letter,
        leftMargin=0.55 * inch, rightMargin=0.55 * inch,
        topMargin=0.5 * inch, bottomMargin=0.5 * inch,
    )
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("PTitle", parent=styles["Heading1"], fontSize=12.5, textColor=colors.HexColor("#0F2240"), alignment=1, spaceAfter=2)
    sub_st = ParagraphStyle("PSub", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#334155"), alignment=1, spaceAfter=8)
    cell_st = ParagraphStyle("PCell", parent=styles["Normal"], fontSize=8.5, leading=11)
    hdr_st = ParagraphStyle("PHdr", parent=styles["Heading3"], fontSize=9.5, textColor=colors.HexColor("#0F2240"), spaceBefore=6, spaceAfter=3)

    now_son = datetime.now(ZoneInfo("America/Hermosillo")).strftime("%d/%m/%Y %H:%M hrs")
    story = [
        Paragraph("CAREER ENGLISH INSTITUTE — BACHILLERATO GENERAL EN LÍNEA", title_st),
        Paragraph("PLANEACIÓN DIDÁCTICA MENSUAL (MCCEMS / ACUERDO 450 SEP — PLAN CUATRIMESTRAL 2 AÑOS)", sub_st),
    ]

    meta_rows = [
        [Paragraph(f"<b>UAC / Materia:</b> {materia.get('clave_uac','')} — {materia.get('nombre_materia','')}", cell_st), Paragraph(f"<b>Cuatrimestre / Mes:</b> {materia.get('cuatrimestre',1)}° Cuat. • Mes {plan.get('mes_numero',1)} de 4", cell_st)],
        [Paragraph(f"<b>Campo Disciplinar:</b> {materia.get('campo_disciplinar','')}", cell_st), Paragraph(f"<b>Ciclo Cuatrimestral:</b> {plan.get('ciclo_cuatrimestral','2026-2027/C1')}", cell_st)],
        [Paragraph(f"<b>Horas MD / EI:</b> {materia.get('horas_md',16)}h Docente / {materia.get('horas_ei',48)}h Indep.", cell_st), Paragraph(f"<b>Créditos UAC:</b> {materia.get('creditos',8)} cr.", cell_st)],
        [Paragraph(f"<b>Docente Titular:</b> {plan.get('docente_autor','')}", cell_st), Paragraph(f"<b>Cédula Profesional:</b> {plan.get('cedula_docente') or 'En trámite'} | {now_son}", cell_st)],
    ]
    t_meta = Table(meta_rows, colWidths=[3.85 * inch, 3.45 * inch])
    t_meta.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#0F2240")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([t_meta, Spacer(1, 8)])

    secciones = [
        ("1. Progresiones de Aprendizaje DGB (4 Semanas del Mes)", plan.get("progresiones_mes", "")),
        ("2. Metas de Aprendizaje y Transversalidad MCCEMS", f"{plan.get('metas_aprendizaje','')}\nTransversalidad: {plan.get('transversalidad','')}"),
        ("3. Estrategia de Mediación Docente (Horas MD — ZUMI y Retroalimentación)", plan.get("estrategia_md", "")),
        ("4. Estrategia de Estudio Independiente (Horas EI — Plataforma IA, PhET y Entregables)", plan.get("estrategia_ei", "")),
        ("5. Instrumentos de Evaluación Formativa y Sumativa (Escala 5.0–10.0)", plan.get("instrumentos_evaluacion", "")),
        ("6. Referencias Bibliográficas y Recursos Digitales (APA 7)", plan.get("bibliografia_apa7", "")),
    ]
    for tit_s, body_s in secciones:
        story.append(Paragraph(tit_s, hdr_st))
        story.append(Paragraph(str(body_s or "").replace("\n", "<br/>"), cell_st))

    story.extend([
        Spacer(1, 24),
        Paragraph(
            f"_____________________________________________<br/><b>{plan.get('docente_autor','')}</b><br/>"
            f"Docente Titular • Cédula Profesional: {plan.get('cedula_docente') or 'En trámite'}<br/>Career English Institute • Agua Prieta, Sonora",
            ParagraphStyle("PFoot", parent=styles["Normal"], fontSize=8, alignment=1, textColor=colors.HexColor("#475569")),
        ),
    ])
    doc.build(story)
    return buf.getvalue()

CATALOGO_PROGRESIONES_DGB = {
    "MAT-101": [
        "Progresión 1: Toma de decisiones mediante conteo, razones, proporciones y porcentajes en contextos reales.",
        "Progresión 2: Magnitudes variables, constantes y modelado aritmético de fenómenos cotidianos.",
        "Progresión 3: Variación proporcional directa e inversa aplicada a finanzas personales y comercio.",
        "Progresión 4: Sucesiones, patrones numéricos y pensamiento variacional básico.",
        "Progresión 5: Lenguaje algebraico y traducción de problemas reales a expresiones simbólicas.",
        "Progresión 6: Operaciones con polinomios y simplificación algebraica con sentido.",
        "Progresión 7: Ecuaciones lineales de una variable y resolución de problemas aplicados.",
        "Progresión 8: Sistemas de ecuaciones lineales 2x2: métodos gráficos y algebraicos.",
        "Progresión 9: Desigualdades lineales e interpretación de intervalos de solución.",
        "Progresión 10: Introducción al plano cartesiano, pendiente y ecuación de la recta.",
        "Progresión 11: Interpretación de gráficas lineales en economía, física y estadística.",
        "Progresión 12: Medidas de tendencia central (media, mediana, moda) en conjuntos de datos.",
        "Progresión 13: Medidas de dispersión (rango, varianza y desviación estándar).",
        "Progresión 14: Probabilidad clásica, eventos simples y compuestos en la toma de decisiones.",
        "Progresión 15: Tablas de frecuencia, histogramas y análisis crítico de información estadística.",
        "Progresión 16: Proyecto integrador de modelado matemático y análisis de datos comunitarios.",
    ],
    "CIE-101": [
        "Progresión 1: La materia: propiedades físicas y químicas, y su relación con la energía cinética.",
        "Progresión 2: Estados de agregación de la materia y cambios de fase por temperatura y presión.",
        "Progresión 3: Sustancias puras (elementos y compuestos) frente a mezclas homogéneas y heterogéneas.",
        "Progresión 4: Métodos físicos de separación de mezclas aplicados a la industria y el ambiente.",
        "Progresión 5: Estructura atómica: partículas subatómicas, número atómico e isótopos.",
        "Progresión 6: Organización de la Tabla Periódica y propiedades periódicas de los elementos.",
        "Progresión 7: Enlaces químicos (iónico, covalente y metálico) y propiedades de los materiales.",
        "Progresión 8: Nomenclatura química básica de compuestos inorgánicos de uso cotidiano.",
        "Progresión 9: Reacciones químicas, ecuaciones balanceadas y Ley de Conservación de la Materia.",
        "Progresión 10: Tipos de reacciones químicas (síntesis, descomposición, sustitución y combustión).",
        "Progresión 11: Estequiometría básica: concepto de mol y masa molar.",
        "Progresión 12: Energía en las reacciones químicas: procesos exotérmicos y endotérmicos.",
        "Progresión 13: Velocidad de reacción y factores que la modifican (temperatura, catalizadores).",
        "Progresión 14: Ácidos, bases, escala de pH y neutralización en sistemas biológicos e industriales.",
        "Progresión 15: Impacto ambiental de materiales sintéticos, polímeros y química verde.",
        "Progresión 16: Proyecto experimental de laboratorio virtual sobre transformación de la materia.",
    ],
    "HUM-101": [
        "Progresión 1: Cuestionamiento filosófico: ¿por qué es importante examinar nuestras creencias y decisiones?",
        "Progresión 2: Origen y sentido de las humanidades: razón, mito, logos y pensamiento crítico.",
        "Progresión 3: El cuidado de sí mismo y el autoconocimiento frente a los condicionamientos sociales.",
        "Progresión 4: Ética, moral y libertad: responsabilidad individual en la vida cotidiana.",
        "Progresión 5: Argumentación racional: estructura de premisas, conclusiones y validez lógica.",
        "Progresión 6: Detección de falacias argumentativas y sesgos cognitivos en medios digitales.",
        "Progresión 7: Dignidad humana, derechos fundamentales y justicia social.",
        "Progresión 8: Alteridad y empatía: convivencia democrática e interculturalidad.",
        "Progresión 9: Poder, autoridad y legitimidad en las instituciones sociales.",
        "Progresión 10: Trabajo, alienación y realización humana en la sociedad contemporánea.",
        "Progresión 11: Ciencia, tecnología y dilemas bioéticos / inteligencia artificial.",
        "Progresión 12: Relación ser humano–naturaleza: ética ambiental y sustentabilidad.",
        "Progresión 13: Estética, arte y sensibilidad como formas de comprensión de la realidad.",
        "Progresión 14: Construcción de proyecto de vida y ciudadanía activa.",
        "Progresión 15: Diálogo deliberativo y resolución pacífica de conflictos comunitarios.",
        "Progresión 16: Ensayo argumentativo integrador sobre un dilema ético actual.",
    ],
    "ING-101": [
        "Progression 1: Verb To Be, Personal Pronouns, and Formal Workplace Introductions.",
        "Progression 2: Possessive Adjectives, Articles (a/an/the), and Office/Academic Vocabulary.",
        "Progression 3: Present Simple (Affirmative/Negative) for Daily & Professional Routines.",
        "Progression 4: Present Simple Questions (Wh- words) and Scheduling Meetings.",
        "Progression 5: Adverbs of Frequency and Time Expressions in Workplace Communication.",
        "Progression 6: There is / There are and Prepositions of Place for Facilities & Logistics.",
        "Progression 7: Countable and Uncountable Nouns (some, any, much, many) in Inventory & Budgets.",
        "Progression 8: Modal Verb Can / Can't for Skills, Abilities, and Permissions.",
        "Progression 9: Present Continuous for Ongoing Actions and Project Status Updates.",
        "Progression 10: Contrast between Present Simple and Present Continuous in Business Contexts.",
        "Progression 11: Imperatives and Polite Requests (Could you / Would you) in Customer Service.",
        "Progression 12: Object Pronouns and Functional Dialogues on the Phone / Video Calls.",
        "Progression 13: Comparatives and Superlatives for Product & Service Evaluation.",
        "Progression 14: Past Simple of Verb To Be (was/were) and Past Time Markers.",
        "Progression 15: Past Simple Regular and Irregular Verbs for Reporting Past Events.",
        "Progression 16: Integrated Bilingual Presentation: Professional Profile & Workplace Simulation.",
    ],
}

def _obtener_progresiones_oficiales_dgb(clave_uac: str, campo_disciplinar: str, mes_num: int) -> list[str]:
    """Devuelve exactamente las 4 progresiones oficiales SEP/DGB del mes seleccionado (1 a 4)."""
    c_clean = str(clave_uac or "").strip().upper()
    lista_16 = CATALOGO_PROGRESIONES_DGB.get(c_clean)

    if not lista_16:
        campo_low = str(campo_disciplinar or "").lower()
        if "matem" in campo_low:
            lista_16 = CATALOGO_PROGRESIONES_DGB["MAT-101"]
        elif "ciencia" in campo_low or "quím" in campo_low or "fís" in campo_low:
            lista_16 = CATALOGO_PROGRESIONES_DGB["CIE-101"]
        elif "ingl" in campo_low or "laboral" in campo_low:
            lista_16 = CATALOGO_PROGRESIONES_DGB["ING-101"]
        else:
            lista_16 = CATALOGO_PROGRESIONES_DGB["HUM-101"]

    idx_ini = max(0, (int(mes_num) - 1) * 4)
    return lista_16[idx_ini : idx_ini + 4]



def render_planeador_mensual_y_semanal_rvoe(
    usuario_actual: str,
    nombre_docente: str = "",
    cedula_docente: str = "",
    rol_actual: str = "Docente",
    es_docente: bool = True,
):
    st.markdown("### 📅 Planeación Didáctica Mensual MCCEMS y Generador IA de Lecciones Semanales")
    st.caption("Alineado al Acuerdo 450 SEC/SEP (Plan Cuatrimestral 2 Años = 6 Cuatrimestres • 16 Semanas por Cuatrimestre).")

    conn = _open_rvoe_pg()
    if not conn:
        st.warning("⚠️ Sin conexión activa con PostgreSQL.")
        return

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, clave_uac, nombre_materia, cuatrimestre, campo_disciplinar,
                       tipo_entregable, creditos, COALESCE(horas_md, 16), COALESCE(horas_ei, 48)
                FROM rvoe_materias
                WHERE activa = TRUE
                ORDER BY cuatrimestre ASC, clave_uac ASC;
                """
            )
            materias = cur.fetchall()
    finally:
        conn.close()

    if not materias:
        st.info("ℹ️ Control Escolar aún no ha dado de alta asignaturas en `rvoe_materias`. Impórtalas vía CSV en **Control Escolar RVOE**.")
        return

    mapa_mat = {f"{m[3]}° Cuat. | {m[1]} — {m[2]} ({m[4]})": m for m in materias}
    sel_m_lbl = st.selectbox("📘 Selecciona Unidad de Aprendizaje Curricular (Materia):", list(mapa_mat.keys()), key=f"plan_sel_mat_{es_docente}")
    mat_id, clave_uac, nom_mat, cuat_m, campo_m, tipo_ent, cred_m, h_md, h_ei = mapa_mat[sel_m_lbl]
    mat_dict = {
        "id": mat_id, "clave_uac": clave_uac, "nombre_materia": nom_mat, "cuatrimestre": cuat_m,
        "campo_disciplinar": campo_m, "tipo_entregable": tipo_ent, "creditos": cred_m,
        "horas_md": h_md, "horas_ei": h_ei,
    }

    if es_docente:
        tab_mensual, tab_semanal = st.tabs([
            "🗓️ 1. Planeación Didáctica Mensual Docente (PDF SEC/SEP)",
            "✨ 2. Generador IA de Lección Semanal por Materia (Semanas 1–16)",
        ])
    else:
        tab_mensual = None
        tab_semanal = st.container()

    if tab_mensual is not None:
        with tab_mensual:
        with tab_mensual:
            c1, c2 = st.columns(2)
            mes_num = c1.selectbox(
                "Mes del Cuatrimestre (1 a 4):",
                [1, 2, 3, 4],
                format_func=lambda x: f"Mes {x} (Semanas {(x-1)*4+1} a {x*4})",
                key="plan_mes_num",
            )
            ciclo_c = c2.selectbox("Ciclo Cuatrimestral:", ["2026-2027/C1", "2026-2027/C2", "2026-2027/C3"], key="plan_ciclo_c")

            progs_mes_sep = _obtener_progresiones_oficiales_dgb(clave_uac, campo_m, mes_num)
            progs_seleccionadas = st.multiselect(
                f"📚 Progresiones Oficiales DGB / SEP del Mes {mes_num} (Desplegadas automáticamente):",
                options=progs_mes_sep,
                default=progs_mes_sep,
                key=f"plan_ms_progs_{mat_id}_{mes_num}",
            )
            enfasis_doc = st.text_input(
                "✏️ Énfasis contextual o proyecto local del docente (Opcional):",
                placeholder="Ej: Aplicar ejercicios a comercios de Agua Prieta o prácticas bilingües de atención ejecutiva",
                key=f"plan_enf_doc_{mat_id}_{mes_num}",
            )
            tema_eje_mes = "\n".join(progs_seleccionadas)
            if enfasis_doc.strip():
                tema_eje_mes += f"\nÉnfasis contextual docente: {enfasis_doc.strip()}"

            if st.button("🤖 Redactar Planeación Didáctica Mensual MCCEMS con IA", type="secondary", key="btn_ia_plan_mensual"):
                with st.spinner("Generando Planeación Didáctica oficial MCCEMS (Acuerdo 450 SEP)..."):
                    prompt_p = (
                        f"Actúa como experto curricular de la DGB / SEP México (MCCEMS y Acuerdo 450 modalidad en línea). "
                        f"Genera una Planeación Didáctica Mensual (Mes {mes_num} de 4, Semanas {(mes_num-1)*4+1} a {mes_num*4}) para la asignatura "
                        f"'{clave_uac} - {nom_mat}' ({cuat_m}° Cuatrimestre, Campo: {campo_m}, {h_md}h Mediación Docente y {h_ei}h Estudio Independiente). "
                        f"Progresiones Oficiales DGB seleccionadas:\n{tema_eje_mes}\n"
                        f"Responde ÚNICAMENTE en JSON válido con las claves exactas: "
                        f"progresiones_mes, metas_aprendizaje, transversalidad, estrategia_md, estrategia_ei, instrumentos_evaluacion, bibliografia_apa7."
                    )
                    try:
                        raw_j = _llamar_ia_mccems(prompt_p)
                        raw_j = raw_j.replace("```json", "").replace("```", "").strip()
                        draft_ok = json.loads(raw_j)
                        if not str(draft_ok.get("progresiones_mes") or "").strip():
                            draft_ok["progresiones_mes"] = tema_eje_mes
                        st.session_state["draft_plan_mccems"] = draft_ok
                    except Exception as e_ai:
                        st.error(f"Error al generar con IA: {e_ai}")

            conn = _open_rvoe_pg()
            plan_db = {}
            if conn:
                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            SELECT progresiones_mes, metas_aprendizaje, transversalidad, estrategia_md,
                                   estrategia_ei, instrumentos_evaluacion, bibliografia_apa7, docente_autor, cedula_docente
                            FROM rvoe_planeaciones_mensuales
                            WHERE materia_id = %s AND mes_numero = %s AND ciclo_cuatrimestral = %s
                            LIMIT 1;
                            """,
                            (mat_id, mes_num, ciclo_c),
                        )
                        r_p = cur.fetchone()
                        if r_p:
                            plan_db = dict(zip([
                                "progresiones_mes", "metas_aprendizaje", "transversalidad", "estrategia_md",
                                "estrategia_ei", "instrumentos_evaluacion", "bibliografia_apa7", "docente_autor", "cedula_docente"
                            ], r_p))
                finally:
                    conn.close()

            src_p = st.session_state.get("draft_plan_mccems") or plan_db
            progs_default_sep = "\n".join(_obtener_progresiones_oficiales_dgb(clave_uac, campo_m, mes_sel))
            val_prog_inicial = str(src_p.get("progresiones_mes") or "").strip() or progs_default_sep
            val_eval_inicial = str(src_p.get("instrumentos_evaluacion") or "").strip() or (
                "Rúbrica Oficial CEI/SEP (10.0 pts): Visualización de Video (10%), Contextualización Situada (20%), "
                "Entregable de Progresión y Simulador PhET (30%), y Defensa Guiada por Docente en ZUMI con cámara ≥80% "
                "sobre 2 Lecciones Situadas [Local/Comunitaria + Nacional/Internacional] (40%)."
            )

            with st.form("form_guardar_planeacion_mccems"):
                f_prog = st.text_area("1. Progresiones Oficiales DGB / SEP (4 Semanas):", value=val_prog_inicial, height=115)
                f_meta = st.text_area("2. Metas de Aprendizaje DGB:", value=str(src_p.get("metas_aprendizaje") or ""), height=75)
                f_tran = st.text_input("3. Transversalidad (Conexión con Comunicación/Inglés/Otras áreas):", value=str(src_p.get("transversalidad") or ""))
                f_md = st.text_area("4. Estrategia Mediación Docente (Horas MD — ZUMI con cámara activa y Retroalimentación):", value=str(src_p.get("estrategia_md") or ""), height=75)
                f_ei = st.text_area("5. Estrategia Estudio Independiente (Horas EI — Plataforma, PhET, Entregables):", value=str(src_p.get("estrategia_ei") or ""), height=75)
                f_eval = st.text_area("6. Instrumentos de Evaluación (Rúbricas y Defensa Guiada por Docente):", value=val_eval_inicial, height=80)
                f_apa = st.text_area("7. Bibliografía Oficial (Formato APA 7):", value=str(src_p.get("bibliografia_apa7") or ""), height=65)

                if st.form_submit_button("💾 Guardar Planeación Mensual y Generar PDF SEC/SEP", type="primary"):
                    doc_nom_f = nombre_docente or usuario_actual
                    conn = _open_rvoe_pg()
                    if conn:
                        try:
                            with conn:
                                with conn.cursor() as cur:
                                    cur.execute(
                                        """
                                        INSERT INTO rvoe_planeaciones_mensuales (
                                            materia_id, mes_numero, ciclo_cuatrimestral, progresiones_mes,
                                            metas_aprendizaje, transversalidad, estrategia_md, estrategia_ei,
                                            instrumentos_evaluacion, bibliografia_apa7, docente_autor, cedula_docente, updated_at
                                        )
                                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                                        ON CONFLICT (materia_id, mes_numero, ciclo_cuatrimestral) DO UPDATE SET
                                            progresiones_mes = EXCLUDED.progresiones_mes,
                                            metas_aprendizaje = EXCLUDED.metas_aprendizaje,
                                            transversalidad = EXCLUDED.transversalidad,
                                            estrategia_md = EXCLUDED.estrategia_md,
                                            estrategia_ei = EXCLUDED.estrategia_ei,
                                            instrumentos_evaluacion = EXCLUDED.instrumentos_evaluacion,
                                            bibliografia_apa7 = EXCLUDED.bibliografia_apa7,
                                            docente_autor = EXCLUDED.docente_autor,
                                            cedula_docente = EXCLUDED.cedula_docente,
                                            updated_at = NOW();
                                        """,
                                        (mat_id, mes_num, ciclo_c, f_prog, f_meta, f_tran, f_md, f_ei, f_eval, f_apa, doc_nom_f, cedula_docente),
                                    )
                        finally:
                            conn.close()
                    st.session_state["draft_plan_mccems"] = None
                    registrar_auditoria_rvoe(usuario_actual, rol_actual, "PLANEACION_MENSUAL_MCCEMS", f"{clave_uac} Mes {mes_num} ({ciclo_c})")
                    st.success("✅ Planeación Didáctica Mensual guardada y lista para descarga oficial.")

            if plan_db:
                plan_db["mes_numero"] = mes_num
                plan_db["ciclo_cuatrimestral"] = ciclo_c
                pdf_p = _generar_pdf_planeacion_mensual(plan_db, mat_dict)
                st.download_button(
                    f"📥 Descargar Planeación Didáctica Oficial PDF ({clave_uac} — Mes {mes_num})",
                    data=pdf_p,
                    file_name=f"PLANEACION_MCCEMS_{clave_uac}_MES{mes_num}.pdf",
                    mime="application/pdf",
                    type="primary",
                )

    with tab_semanal:
        st.markdown("#### ✨ Generador IA de Lección Semanal (Estudio Independiente — Anclado a Progresión DGB)")
        cs1, cs2 = st.columns([1, 2.2])
        sem_num = cs1.selectbox("Semana del Cuatrimestre:", list(range(1, 17)), format_func=lambda s: f"Semana {s} (Mes {(s-1)//4 + 1})", key=f"sem_num_{es_docente}")
        contexto_al = cs2.text_input(
            "Progresión DGB / Contexto de Interés del Estudiante:",
            placeholder="Ej: Aplicación de porcentajes e interés compuesto en finanzas personales / PhET",
            key=f"ctx_sem_{es_docente}",
        )

        if st.button("✨ Generar Lección Semanal Adaptativa con IA", type="primary", key=f"btn_gen_sem_{es_docente}"):
            mes_corresp = (sem_num - 1) // 4 + 1
            guia_disc = (
                "Incluye: 1) Situación problema real, 2) Explicación teórica clara, 3) Dos ejemplos resueltos paso a paso, "
                "4) Sugerencia de práctica en simulador PhET y 5) Guía para el entregable PDF de procedimientos."
                if tipo_ent == "PDF_PROCEDIMIENTO"
                else "Incluye: 1) Lectura académica/laboral contextualizada (si es Inglés, redacta en inglés nivel B1/B2 con vocabulario clave), "
                     "2) Preguntas de comprensión crítica y 3) Consigna para grabación de audio y resumen analítico."
            )
            prompt_sem = (
                f"Eres diseñador instruccional de Career English Institute (Bachillerato en Línea RVOE SEC/SEP — MCCEMS). "
                f"Crea la Lección de Estudio Independiente para '{clave_uac} - {nom_mat}' ({cuat_m}° Cuatrimestre, Semana {sem_num} de 16, Mes {mes_corresp}). "
                f"Progresión/Contexto: {contexto_al or f'Progresión oficial de la semana {sem_num}'}. {guia_disc}"
            )
            with st.spinner(f"Construyendo lección semanal de {nom_mat} (Semana {sem_num})..."):
                try:
                    texto_lec = _llamar_ia_mccems(prompt_sem)
                    st.session_state[f"lec_sem_gen_{es_docente}"] = {
                        "sem": sem_num,
                        "mes": mes_corresp,
                        "titulo": f"Semana {sem_num}: {contexto_al.strip() or nom_mat}",
                        "texto": texto_lec,
                    }
                except Exception as e_sem:
                    st.error(f"Error al generar lección semanal: {e_sem}")

        lec_gen = st.session_state.get(f"lec_sem_gen_{es_docente}")
        if lec_gen:
            with st.container(border=True):
                st.markdown(f"##### 📖 {lec_gen['titulo']}")
                st.markdown(lec_gen["texto"])
                if es_docente:
                    sim_opt = st.text_input("Enlace opcional a Simulador PhET / Recurso:", key="sem_sim_url_in")
                    if st.button("📌 Publicar Lección Semanal en el Campus del Alumno", type="primary", key="btn_pub_sem_lec"):
                        conn = _open_rvoe_pg()
                        if conn:
                            try:
                                with conn:
                                    with conn.cursor() as cur:
                                        cur.execute(
                                            """
                                            INSERT INTO rvoe_lecciones (
                                                materia_id, numero_progresion, mes_numero, semana_numero,
                                                titulo, contenido_lectura, simulador_url, generada_por
                                            )
                                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                                            ON CONFLICT (materia_id, numero_progresion) DO UPDATE SET
                                                mes_numero = EXCLUDED.mes_numero,
                                                semana_numero = EXCLUDED.semana_numero,
                                                titulo = EXCLUDED.titulo,
                                                contenido_lectura = EXCLUDED.contenido_lectura,
                                                simulador_url = EXCLUDED.simulador_url,
                                                generada_por = EXCLUDED.generada_por;
                                            """,
                                            (mat_id, lec_gen["sem"], lec_gen["mes"], lec_gen["sem"], lec_gen["titulo"], lec_gen["texto"], sim_opt.strip(), usuario_actual),
                                        )
                            finally:
                                conn.close()
                        registrar_auditoria_rvoe(usuario_actual, rol_actual, "PUBLICACION_LECCION_SEMANAL", f"{clave_uac} Semana {lec_gen['sem']}")
                        st.success(f"✅ Lección de **Semana {lec_gen['sem']}** publicada para los alumnos de **{clave_uac}**.")
