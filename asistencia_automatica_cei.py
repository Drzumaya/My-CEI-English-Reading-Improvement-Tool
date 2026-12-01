# ==============================================================================
# asistencia_automatica_cei.py — PASE DE LISTA AUTOMÁTICO POR HORARIO DE INSCRIPCIÓN
# Career English Institute (CEI) • Agua Prieta, Sonora, México
# Cómputo de Días Hábiles, Exclusión de Inhábiles, Prácticas 24/7 y Boletín RVOE
# ==============================================================================
import re
import sys
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

try:
    import psycopg
except Exception:
    psycopg = None


MAPA_DIAS_ES = {
    "lunes": 0,
    "martes": 1,
    "miercoles": 2,
    "miércoles": 2,
    "jueves": 3,
    "viernes": 4,
    "sabado": 5,
    "sábado": 5,
    "domingo": 6,
}

NOMBRE_DIA_ES = {
    0: "Lunes",
    1: "Martes",
    2: "Miércoles",
    3: "Jueves",
    4: "Viernes",
    5: "Sábado",
    6: "Domingo",
}


def _open_auto_att_pg():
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


def ensure_dias_inhabiles_schema():
    """Crea la tabla cei_dias_inhabiles y precarga feriados oficiales de México 2026."""
    conn = _open_auto_att_pg()
    if not conn:
        return False
    feriados_base = [
        ("2026-01-01", "Año Nuevo (Feriado Oficial)"),
        ("2026-02-02", "Conmemoración Constitución Mexicana"),
        ("2026-03-16", "Natalicio de Benito Juárez"),
        ("2026-05-01", "Día del Trabajo"),
        ("2026-05-15", "Día del Maestro"),
        ("2026-09-16", "Independencia de México"),
        ("2026-11-16", "Conmemoración Revolución Mexicana"),
        ("2026-12-25", "Navidad (Receso Institucional)"),
    ]
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_dias_inhabiles (
                        id SERIAL PRIMARY KEY,
                        fecha DATE UNIQUE NOT NULL,
                        motivo TEXT NOT NULL,
                        registrado_por TEXT DEFAULT 'Sistema Institucional',
                        created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                    );
                """)
                for f_iso, mot in feriados_base:
                    cur.execute("""
                        INSERT INTO cei_dias_inhabiles (fecha, motivo, registrado_por)
                        VALUES (%s, %s, 'Calendario Oficial SEP/CEI')
                        ON CONFLICT (fecha) DO NOTHING;
                    """, (f_iso, mot))
        return True
    except Exception:
        return False
    finally:
        try:
            conn.close()
        except Exception:
            pass


def registrar_periodo_inhabil_pg(fecha_inicio: date, fecha_fin: date, motivo: str, usuario: str) -> int:
    """Registra uno o varios días (un periodo completo) como inhábiles en el calendario escolar."""
    ensure_dias_inhabiles_schema()
    conn = _open_auto_att_pg()
    if not conn:
        return 0
    insertados = 0
    try:
        cur_d = fecha_inicio
        with conn:
            with conn.cursor() as cur:
                while cur_d <= fecha_fin:
                    cur.execute("""
                        INSERT INTO cei_dias_inhabiles (fecha, motivo, registrado_por)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (fecha) DO UPDATE SET
                            motivo = EXCLUDED.motivo,
                            registrado_por = EXCLUDED.registrado_por;
                    """, (cur_d, motivo.strip() or "Periodo Inhábil Institucional", usuario))
                    insertados += 1
                    cur_d += timedelta(days=1)
        return insertados
    except Exception:
        return 0
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _parsear_dias_inscripcion(dias_str: str) -> list[int]:
    """Convierte 'Lunes, Miércoles, Viernes' en lista ordenada de índices weekday [0, 2, 4]."""
    if not dias_str:
        return []
    encontrados = set()
    for token in re.split(r"[,;/|]+", str(dias_str).lower()):
        tk = token.strip()
        if tk in MAPA_DIAS_ES:
            encontrados.add(MAPA_DIAS_ES[tk])
    return sorted(encontrados)


def _parsear_rango_horario(horario_str: str) -> tuple[time, time]:
    """Convierte '06:00 PM a 07:00 PM' en (time(18, 0), time(19, 0))."""
    m = re.findall(r"(\d{1,2}:\d{2}\s*(?:AM|PM|am|pm)?)", str(horario_str or ""))
    if len(m) >= 2:
        t_ini = _str_a_time(m[0])
        t_fin = _str_a_time(m[1])
        if t_ini and t_fin and t_fin > t_ini:
            return t_ini, t_fin
    return time(18, 0), time(19, 0)


def _str_a_time(s_hora: str) -> time | None:
    s = str(s_hora or "").strip().upper()
    for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).time()
        except Exception:
            continue
    return None
def obtener_mapa_dias_inhabiles_sincronizado() -> dict[date, str]:
    """Lee y fusiona cei_dias_inhabiles + la tabla/registros de 🏖️ Vacaciones del Instituto."""
    ensure_dias_inhabiles_schema()
    mapa_inh: dict[date, str] = {}
    conn = _open_auto_att_pg()
    if not conn:
        return mapa_inh

    try:
        with conn.cursor() as cur:
            # 1. Leer cei_dias_inhabiles
            cur.execute("SELECT fecha, motivo FROM cei_dias_inhabiles;")
            for f_db, mot_db in cur.fetchall():
                if isinstance(f_db, date):
                    mapa_inh[f_db] = str(mot_db or "Día Inhábil Institucional")

            # 2. Sincronizar con cualquier tabla de vacaciones existente en el sistema
            cur.execute("""
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND (table_name ILIKE '%vacacion%' OR table_name ILIKE '%inhabil%' OR table_name ILIKE '%holiday%');
            """)
            tablas_vac = [r[0] for r in cur.fetchall() if r[0] != "cei_dias_inhabiles"]

            for tbl_v in tablas_vac:
                cur.execute(f'SELECT * FROM "{tbl_v}";')
                cols_v = [d.name.lower() for d in (cur.description or [])]
                for row_v in cur.fetchall():
                    rd = dict(zip(cols_v, row_v))
                    mot_v = str(
                        rd.get("motivo")
                        or rd.get("descripcion")
                        or rd.get("nombre")
                        or rd.get("concepto")
                        or "🏖️ Vacaciones del Instituto"
                    ).strip()
                    if not mot_v.startswith("🏖️"):
                        mot_v = f"🏖️ Vacaciones del Instituto: {mot_v}"

                    f_ini_raw = rd.get("fecha_inicio") or rd.get("inicio") or rd.get("desde") or rd.get("fecha")
                    f_fin_raw = rd.get("fecha_fin") or rd.get("fin") or rd.get("hasta") or f_ini_raw

                    d_ini = _a_date(f_ini_raw)
                    d_fin = _a_date(f_fin_raw) or d_ini
                    if d_ini and d_fin and d_fin >= d_ini:
                        cur_d = d_ini
                        while cur_d <= d_fin:
                            mapa_inh[cur_d] = mot_v
                            cur_d += timedelta(days=1)
        return mapa_inh
    except Exception:
        return mapa_inh
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _a_date(val) -> date | None:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            continue
    return None


def calcular_asistencia_automatica_estudiante(
    usuario_estudiante: str,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
) -> dict:
    """
    Calcula automáticamente el historial de asistencia curricular del estudiante
    cruzando sus días y horas de inscripción contra sus ingresos reales y vacaciones/inhábiles.
    """
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    hoy_dt = ahora_son.date()
    hora_actual_dt = ahora_son.time()

    usr_clean = str(usuario_estudiante or "").strip()
    resultado = {
        "ok": False,
        "usuario": usr_clean,
        "nombre_completo": usr_clean,
        "matricula": "S/M",
        "dias_clase_str": "Sin asignar",
        "horario_clase_str": "Sin asignar",
        "sesiones_habiles_programadas": 0,
        "sesiones_asistidas": 0,
        "sesiones_puntuales": 0,
        "sesiones_retardo": 0,
        "sesiones_falta": 0,
        "porcentaje_asistencia": 100.0,
        "sesiones_inhabiles_en_periodo": 0,
        "practicas_en_inhabiles": 0,
        "practicas_autonomas_24_7": 0,
        "tabla_sesiones": [],
        "detalle_practicas_inhabiles": [],
    }

    conn = _open_auto_att_pg()
    if not conn or not usr_clean:
        return resultado

    mapa_inhabiles = obtener_mapa_dias_inhabiles_sincronizado()

    try:
        with conn.cursor() as cur:
            # 1. Leer perfil, fecha de inicio, días y horario contratados en inscripción
            cur.execute(
                "SELECT * FROM users_padron WHERE LOWER(TRIM(usuario)) = LOWER(TRIM(%s)) LIMIT 1;",
                (usr_clean,)
            )
            cols_u = [d.name.lower() for d in (cur.description or [])]
            row_u = cur.fetchone()
            if not row_u:
                return resultado

            rd_u = dict(zip(cols_u, row_u))
            resultado["nombre_completo"] = str(rd_u.get("nombre_completo") or usr_clean).strip()
            resultado["matricula"] = str(rd_u.get("matricula") or "S/M").strip()

            dias_raw = str(rd_u.get("dias_clase") or "").strip()
            horario_raw = str(rd_u.get("horario_clase") or "").strip()

            # Respaldo desde inscripciones_web_cei si en users_padron estuviera vacío
            if not dias_raw or not horario_raw:
                cur.execute("""
                    SELECT dias_clase, horario_clase
                    FROM inscripciones_web_cei
                    WHERE LOWER(TRIM(usuario)) = LOWER(TRIM(%s))
                    LIMIT 1;
                """, (usr_clean,))
                r_ins = cur.fetchone()
                if r_ins:
                    dias_raw = dias_raw or str(r_ins[0] or "").strip()
                    horario_raw = horario_raw or str(r_ins[1] or "").strip()

            if not dias_raw:
                dias_raw = "Lunes, Miércoles, Viernes"
            if not horario_raw:
                horario_raw = "06:00 PM a 07:00 PM"

            resultado["dias_clase_str"] = dias_raw
            resultado["horario_clase_str"] = horario_raw

            dias_semana_idx = _parsear_dias_inscripcion(dias_raw) or [0, 2, 4]
            t_ini_clase, t_fin_clase = _parsear_rango_horario(horario_raw)

            f_inicio_curso = (
                _a_date(rd_u.get("fecha_inicio_curso"))
                or _a_date(rd_u.get("fecha_inscripcion"))
                or (hoy_dt - timedelta(days=28))
            )
            d_start = fecha_desde or f_inicio_curso
            d_end = fecha_hasta or hoy_dt
            if d_start > d_end:
                d_start = d_end

            # 2. Leer todos los ingresos registrados del estudiante en cei_bitacora_ingresos
            cur.execute("""
                SELECT fecha_local, hora_local, canal_acceso
                FROM cei_bitacora_ingresos
                WHERE LOWER(TRIM(usuario)) = LOWER(TRIM(%s))
                  AND fecha_local BETWEEN %s AND %s
                ORDER BY fecha_local ASC, hora_local ASC;
            """, (usr_clean, d_start, d_end))
            ingresos_por_fecha: dict[date, list[tuple[time, str, str]]] = {}
            for f_ing, h_ing, can_ing in cur.fetchall():
                t_parsed = _str_a_time(h_ing) or time(12, 0)
                ingresos_por_fecha.setdefault(f_ing, []).append((t_parsed, str(h_ing), str(can_ing or "Plataforma CEI")))

        # 3. Evaluar día por día desde d_start hasta d_end
        ventana_anticipada = (datetime.combine(hoy_dt, t_ini_clase) - timedelta(minutes=30)).time()
        limite_puntual = (datetime.combine(hoy_dt, t_ini_clase) + timedelta(minutes=15)).time()

        filas_sesiones = []
        detalle_inhabiles_usr = []
        habiles_prog = 0
        asistidas = 0
        puntuales = 0
        retardos = 0
        faltas = 0
        inhabiles_count = 0
        practicas_inhabiles_total = 0
        practicas_24_7_total = 0

        cur_day = d_start
        while cur_day <= d_end:
            ingresos_dia = ingresos_por_fecha.get(cur_day, [])
            es_dia_inhabil = cur_day in mapa_inhabiles
            es_dia_de_clase = cur_day.weekday() in dias_semana_idx

            if es_dia_inhabil:
                motivo_inh = mapa_inhabiles[cur_day]
                if es_dia_de_clase:
                    inhabiles_count += 1
                    filas_sesiones.append({
                        "Fecha": str(cur_day),
                        "Día": NOMBRE_DIA_ES[cur_day.weekday()],
                        "Horario Establecido": horario_raw,
                        "Tipo de Periodo": "🏖️ Inhábil / Vacaciones",
                        "Hora de Ingreso": ingresos_dia[0][1] if ingresos_dia else "—",
                        "Estatus Curricular": f"No computa ({motivo_inh})",
                    })
                if ingresos_dia:
                    practicas_inhabiles_total += len(ingresos_dia)
                    for _, h_s, can_s in ingresos_dia:
                        detalle_inhabiles_usr.append({
                            "Fecha": str(cur_day),
                            "Día": NOMBRE_DIA_ES[cur_day.weekday()],
                            "Motivo Inhábil / Vacaciones": motivo_inh,
                            "Hora de Práctica": h_s,
                            "Canal": can_s,
                        })
            else:
                if es_dia_de_clase:
                    # Buscar ingreso dentro de la ventana de clase [t_ini - 30m, t_fin]
                    ingresos_en_ventana = [
                        (t_obj, h_s)
                        for (t_obj, h_s, _) in ingresos_dia
                        if ventana_anticipada <= t_obj <= t_fin_clase
                    ]
                    # Contar ingresos fuera de horario como estudio autónomo 24/7
                    practicas_24_7_total += max(0, len(ingresos_dia) - len(ingresos_en_ventana))

                    # Si es hoy y aún no termina la clase y no ha entrado, aún no se marca falta
                    clase_en_curso_o_futura = (cur_day == hoy_dt and hora_actual_dt <= t_fin_clase and not ingresos_en_ventana)
                    if not clase_en_curso_o_futura:
                        habiles_prog += 1
                        if ingresos_en_ventana:
                            t_primer, h_primer_str = ingresos_en_ventana[0]
                            asistidas += 1
                            if t_primer <= limite_puntual:
                                puntuales += 1
                                est_str = "✅ Presente (Puntual)"
                            else:
                                retardos += 1
                                est_str = "⏰ Presente (Retardo)"
                            filas_sesiones.append({
                                "Fecha": str(cur_day),
                                "Día": NOMBRE_DIA_ES[cur_day.weekday()],
                                "Horario Establecido": horario_raw,
                                "Tipo de Periodo": "📘 Día Hábil de Clase",
                                "Hora de Ingreso": h_primer_str,
                                "Estatus Curricular": est_str,
                            })
                        else:
                            faltas += 1
                            filas_sesiones.append({
                                "Fecha": str(cur_day),
                                "Día": NOMBRE_DIA_ES[cur_day.weekday()],
                                "Horario Establecido": horario_raw,
                                "Tipo de Periodo": "📘 Día Hábil de Clase",
                                "Hora de Ingreso": "Sin registro",
                                "Estatus Curricular": "❌ Falta",
                            })
                else:
                    # Día hábil sin clase asignada: todo ingreso cuenta como práctica autónoma 24/7
                    practicas_24_7_total += len(ingresos_dia)

            cur_day += timedelta(days=1)

        pct_asist = round((asistidas / habiles_prog) * 100.0, 1) if habiles_prog > 0 else 100.0

        resultado.update({
            "ok": True,
            "sesiones_habiles_programadas": habiles_prog,
            "sesiones_asistidas": asistidas,
            "sesiones_puntuales": puntuales,
            "sesiones_retardo": retardos,
            "sesiones_falta": faltas,
            "porcentaje_asistencia": pct_asist,
            "sesiones_inhabiles_en_periodo": inhabiles_count,
            "practicas_en_inhabiles": practicas_inhabiles_total,
            "practicas_autonomas_24_7": practicas_24_7_total,
            "tabla_sesiones": list(reversed(filas_sesiones)),
            "detalle_practicas_inhabiles": list(reversed(detalle_inhabiles_usr)),
        })
        return resultado
    except Exception:
        return resultado
    finally:
        try:
            conn.close()
        except Exception:
            pass


def render_boletin_asistencia_automatica_cei(usuario_estudiante: str, mostrar_titulo: bool = True):
    """Renderiza en el Boletín Oficial las sesiones asistidas, horas de ingreso, vacaciones e ingresos en inhábiles."""
    datos = calcular_asistencia_automatica_estudiante(usuario_estudiante)
    if not datos.get("ok"):
        st.info("ℹ️ Aún no se ha configurado un horario de clase para este usuario.")
        return

    if mostrar_titulo:
        st.markdown("#### 📅 Registro Automático de Asistencia Curricular y Práctica 24/7")

    st.caption(
        f"**Horario Inscrito:** `{datos['dias_clase_str']}` • `{datos['horario_clase_str']}`  |  "
        "Sincronizado automáticamente con **🏖️ Vacaciones del Instituto** y calendario oficial."
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric(
        "✅ Asistencia Hábil",
        f"{datos['sesiones_asistidas']} / {datos['sesiones_habiles_programadas']}",
        f"{datos['porcentaje_asistencia']}% (Mín. 80%)",
    )
    c2.metric(
        "⏱️ Puntualidad / Retardos",
        f"{datos['sesiones_puntuales']} puntuales",
        f"{datos['sesiones_retardo']} retardos • {datos['sesiones_falta']} faltas",
    )
    c3.metric(
        "🏖️ Periodos Inhábiles",
        f"{datos['sesiones_inhabiles_en_periodo']} sesiones",
        "Excluidas del cómputo",
    )
    c4.metric(
        "🚀 Prácticas en Inhábiles",
        f"{datos['practicas_en_inhabiles']} accesos",
        f"+{datos['practicas_autonomas_24_7']} prácticas 24/7",
    )

    if datos["tabla_sesiones"]:
        df_ses = pd.DataFrame(datos["tabla_sesiones"])
        st.dataframe(df_ses, width="stretch", hide_index=True)
        csv_as = df_ses.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 Descargar Registro Oficial de Asistencia Automática (CSV)",
            data=csv_as,
            file_name=f"Asistencia_Automatica_{datos['matricula']}_{usuario_estudiante}.csv",
            mime="text/csv",
            key=f"btn_dl_auto_att_{usuario_estudiante}",
        )
    else:
        st.info("ℹ️ Aún no hay sesiones curriculares transcurridas desde la fecha de inicio de curso.")

    if datos["detalle_practicas_inhabiles"]:
        with st.expander(
            f"🏖️ Ver detalle de prácticas realizadas en periodos inhábiles / vacaciones ({datos['practicas_en_inhabiles']} ingresos)",
            expanded=False,
        ):
            st.dataframe(pd.DataFrame(datos["detalle_practicas_inhabiles"]), width="stretch", hide_index=True)
