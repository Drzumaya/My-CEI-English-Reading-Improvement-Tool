# ==============================================================================
# asistencia_automatica_cei.py — PASE DE LISTA AUTOMÁTICO DE ALTA PRECISIÓN
# Career English Institute (CEI) • Agua Prieta, Sonora, México
# Fusión de Sesiones, Tolerancia de Break (10-20 min), Permanencia Real y RVOE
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
    """Asegura tablas de días inhábiles y columnas de telemetría de duración en bitácora."""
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
                cur.execute("""
                    ALTER TABLE IF EXISTS cei_bitacora_ingresos
                    ADD COLUMN IF NOT EXISTS ultimo_latido_local TEXT DEFAULT '',
                    ADD COLUMN IF NOT EXISTS duracion_efectiva_seg INTEGER DEFAULT 0;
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


def registrar_latido_permanencia_cei(usuario: str):
    """Actualiza el latido de actividad (heartbeat) de la sesión vigente para medir duración real."""
    usr_clean = str(usuario or "").strip()
    if not usr_clean:
        return
    session_flag = f"_ingreso_auditado_{usr_clean.lower()}"
    data_acc = st.session_state.get(f"{session_flag}_data") or {}
    folio_acc = str(data_acc.get("folio_acceso") or "").strip()
    if not folio_acc:
        return

    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    last_hb_ts = float(st.session_state.get("_last_att_heartbeat_ts") or 0.0)
    now_ts = ahora_son.timestamp()
    if (now_ts - last_hb_ts) < 45.0:
        return
    st.session_state["_last_att_heartbeat_ts"] = now_ts

    conn = _open_auto_att_pg()
    if not conn:
        return
    try:
        hora_act = ahora_son.strftime("%H:%M:%S")
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE cei_bitacora_ingresos
                    SET ultimo_latido_local = %s,
                        duracion_efectiva_seg = GREATEST(
                            COALESCE(duracion_efectiva_seg, 0),
                            EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - created_at))::INTEGER
                        )
                    WHERE folio_acceso = %s;
                """, (hora_act, folio_acc))
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _parsear_dias_inscripcion(dias_str: str) -> list[int]:
    if not dias_str:
        return []
    encontrados = set()
    for token in re.split(r"[,;/|]+", str(dias_str).lower()):
        tk = token.strip()
        if tk in MAPA_DIAS_ES:
            encontrados.add(MAPA_DIAS_ES[tk])
    return sorted(encontrados)


def _str_a_time(s_hora: str) -> time | None:
    s = str(s_hora or "").strip().upper()
    for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).time()
        except Exception:
            continue
    return None


def _parsear_rango_horario(horario_str: str) -> tuple[time, time]:
    m = re.findall(r"(\d{1,2}:\d{2}\s*(?:AM|PM|am|pm)?)", str(horario_str or ""))
    if len(m) >= 2:
        t_ini = _str_a_time(m[0])
        t_fin = _str_a_time(m[1])
        if t_ini and t_fin and t_fin > t_ini:
            return t_ini, t_fin
    return time(18, 0), time(19, 0)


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
def obtener_mapa_dias_inhabiles_sincronizado() -> dict[date, str]:
    """Lee y fusiona cei_dias_inhabiles + la tabla/registros de 🏖️ Vacaciones del Instituto."""
    ensure_dias_inhabiles_schema()
    mapa_inh: dict[date, str] = {}
    conn = _open_auto_att_pg()
    if not conn:
        return mapa_inh

    try:
        with conn.cursor() as cur:
            cur.execute("SELECT fecha, motivo FROM cei_dias_inhabiles;")
            for f_db, mot_db in cur.fetchall():
                if isinstance(f_db, date):
                    mapa_inh[f_db] = str(mot_db or "Día Inhábil Institucional")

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


def _consolidar_sesiones_ventanaclase(
    ingresos_dia: list[dict],
    fecha_base: date,
    t_ini_clase: time,
    t_fin_clase: time,
    tolerancia_break_min: int = 20,
) -> dict | None:
    """
    Algoritmo de Session Coalescing (Fusión de Sesiones con Tolerancia de Break):
    - Filtra todos los ingresos que intersectan la ventana curricular [t_ini - 30m, t_fin + 10m].
    - Si el alumno cerró y volvió a abrir la app durante su break de ~10 min entre dos horas
      (brecha <= tolerancia_break_min), fusiona los tramos en una sola sesión continua.
    - Si hubo fragmentos aislados separados por más de 20 min, selecciona exclusivamente la sesión
      con mayor duración efectiva que agote el horario establecido.
    """
    dt_ini_clase = datetime.combine(fecha_base, t_ini_clase)
    dt_fin_clase = datetime.combine(fecha_base, t_fin_clase)
    duracion_contractual_seg = max(60, int((dt_fin_clase - dt_ini_clase).total_seconds()))

    dt_ventana_ini = dt_ini_clase - timedelta(minutes=30)
    dt_ventana_fin = dt_fin_clase + timedelta(minutes=10)

    tramos = []
    for item in ingresos_dia:
        t_start = item["t_ini"]
        dt_s = datetime.combine(fecha_base, t_start)

        t_hb = item.get("t_hb")
        dur_db = int(item.get("dur_seg") or 0)
        if t_hb and t_hb >= t_start:
            dt_e = datetime.combine(fecha_base, t_hb)
        elif dur_db > 0:
            dt_e = dt_s + timedelta(seconds=dur_db)
        else:
            # Si fue un único acceso sin latido posterior, estimar permanencia hasta fin de clase (máx 50 min por bloque)
            dt_e = min(dt_fin_clase, dt_s + timedelta(minutes=50))

        if dt_e < dt_s:
            dt_e = dt_s

        # Verificar intersección con ventana curricular
        if dt_e < dt_ventana_ini or dt_s > dt_ventana_fin:
            continue

        # Acotar la permanencia efectiva dentro del horario oficial de clase
        dt_eff_ini = max(dt_s, dt_ini_clase)
        dt_eff_fin = min(dt_e, dt_fin_clase)
        eff_sec = max(0, int((dt_eff_fin - dt_eff_ini).total_seconds()))
        if eff_sec == 0 and dt_ventana_ini <= dt_s <= dt_fin_clase:
            eff_sec = 60

        tramos.append({
            "dt_s": dt_s,
            "dt_e": dt_e,
            "hora_ingreso_str": item["hora_str"],
            "eff_sec": eff_sec,
            "accesos": 1,
        })

    if not tramos:
        return None

    tramos.sort(key=lambda x: x["dt_s"])

    # Fusionar tramos separados por un break <= tolerancia_break_min (ej. break de 10 min entre 2 horas)
    clusters = [dict(tramos[0])]
    for nxt in tramos[1:]:
        prev = clusters[-1]
        gap_seg = (nxt["dt_s"] - prev["dt_e"]).total_seconds()
        if gap_seg <= (tolerancia_break_min * 60):
            prev["dt_e"] = max(prev["dt_e"], nxt["dt_e"])
            prev["accesos"] += 1
            dt_eff_i = max(prev["dt_s"], dt_ini_clase)
            dt_eff_f = min(prev["dt_e"], dt_fin_clase)
            prev["eff_sec"] = max(prev["eff_sec"], int((dt_eff_f - dt_eff_i).total_seconds()))
        else:
            clusters.append(dict(nxt))

    # Seleccionar la sesión consolidada de MAYOR duración efectiva que agote el horario
    mejor_sesion = max(clusters, key=lambda c: (c["eff_sec"], -c["dt_s"].timestamp()))
    dur_min = round(mejor_sesion["eff_sec"] / 60.0, 1)
    pct_cobertura = min(100.0, round((mejor_sesion["eff_sec"] / float(duracion_contractual_seg)) * 100.0, 1))

    return {
        "hora_ingreso_str": mejor_sesion["hora_ingreso_str"],
        "dt_inicio_real": mejor_sesion["dt_s"],
        "duracion_min": dur_min,
        "cobertura_pct": pct_cobertura,
        "reconexiones_break": max(0, mejor_sesion["accesos"] - 1),
        "agotamiento_completo": pct_cobertura >= 80.0,
    }


def calcular_asistencia_automatica_estudiante(
    usuario_estudiante: str,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
) -> dict:
    """Calcula la asistencia curricular consolidando breaks de 10 min y excluyendo vacaciones/inhábiles."""
    ensure_dias_inhabiles_schema()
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

            dias_raw = dias_raw or "Lunes, Miércoles, Viernes"
            horario_raw = horario_raw or "06:00 PM a 07:00 PM"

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

            cur.execute("""
                SELECT fecha_local, hora_local, ultimo_latido_local, duracion_efectiva_seg, canal_acceso
                FROM cei_bitacora_ingresos
                WHERE LOWER(TRIM(usuario)) = LOWER(TRIM(%s))
                  AND fecha_local BETWEEN %s AND %s
                ORDER BY fecha_local ASC, hora_local ASC;
            """, (usr_clean, d_start, d_end))
            ingresos_por_fecha: dict[date, list[dict]] = {}
            for f_ing, h_ing, h_hb, dur_s, can_ing in cur.fetchall():
                t_parsed = _str_a_time(h_ing) or time(12, 0)
                t_hb_parsed = _str_a_time(h_hb) if h_hb else None
                ingresos_por_fecha.setdefault(f_ing, []).append({
                    "t_ini": t_parsed,
                    "hora_str": str(h_ing),
                    "t_hb": t_hb_parsed,
                    "dur_seg": int(dur_s or 0),
                    "canal": str(can_ing or "Plataforma CEI"),
                })

        limite_puntual = (datetime.combine(hoy_dt, t_ini_clase) + timedelta(minutes=15)).time()
        dt_ventana_ini_t = (datetime.combine(hoy_dt, t_ini_clase) - timedelta(minutes=30)).time()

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
                        "Hora de Ingreso": ingresos_dia[0]["hora_str"] if ingresos_dia else "—",
                        "Duración Efectiva": "—",
                        "Estatus Curricular": f"No computa ({motivo_inh})",
                    })
                if ingresos_dia:
                    practicas_inhabiles_total += len(ingresos_dia)
                    for item_i in ingresos_dia:
                        detalle_inhabiles_usr.append({
                            "Fecha": str(cur_day),
                            "Día": NOMBRE_DIA_ES[cur_day.weekday()],
                            "Motivo Inhábil / Vacaciones": motivo_inh,
                            "Hora de Práctica": item_i["hora_str"],
                            "Canal": item_i["canal"],
                        })
            else:
                if es_dia_de_clase:
                    sesion_consolidada = _consolidar_sesiones_ventanaclase(
                        ingresos_dia=ingresos_dia,
                        fecha_base=cur_day,
                        t_ini_clase=t_ini_clase,
                        t_fin_clase=t_fin_clase,
                        tolerancia_break_min=20,
                    )
                    fuera_ventana = sum(
                        1 for it in ingresos_dia
                        if it["t_ini"] < dt_ventana_ini_t or it["t_ini"] > t_fin_clase
                    )
                    practicas_24_7_total += fuera_ventana

                    clase_en_curso_o_futura = (cur_day == hoy_dt and hora_actual_dt <= t_fin_clase and not sesion_consolidada)
                    if not clase_en_curso_o_futura:
                        habiles_prog += 1
                        if sesion_consolidada:
                            asistidas += 1
                            t_primer = sesion_consolidada["dt_inicio_real"].time()
                            if t_primer <= limite_puntual:
                                puntuales += 1
                                est_str = "✅ Presente (Puntual)"
                            else:
                                retardos += 1
                                est_str = "⏰ Presente (Retardo)"
                            nota_break = (
                                f" (Incluye {sesion_consolidada['reconexiones_break']} reconexión break)"
                                if sesion_consolidada["reconexiones_break"] > 0
                                else ""
                            )
                            filas_sesiones.append({
                                "Fecha": str(cur_day),
                                "Día": NOMBRE_DIA_ES[cur_day.weekday()],
                                "Horario Establecido": horario_raw,
                                "Tipo de Periodo": "📘 Día Hábil de Clase",
                                "Hora de Ingreso": sesion_consolidada["hora_ingreso_str"],
                                "Duración Efectiva": f"{sesion_consolidada['duracion_min']} min ({sesion_consolidada['cobertura_pct']}%){nota_break}",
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
                                "Duración Efectiva": "0 min (0%)",
                                "Estatus Curricular": "❌ Falta",
                            })
                else:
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
    """Renderiza en el Boletín Oficial las sesiones asistidas consolidadas, duración efectiva y prácticas en inhábiles."""
    datos = calcular_asistencia_automatica_estudiante(usuario_estudiante)
    if not datos.get("ok"):
        st.info("ℹ️ Aún no se ha configurado un horario de clase para este usuario.")
        return

    if mostrar_titulo:
        st.markdown("#### 📅 Registro Automático de Asistencia Curricular y Práctica 24/7")

    st.caption(
        f"**Horario Inscrito:** `{datos['dias_clase_str']}` • `{datos['horario_clase_str']}`  |  "
        "Consolida automáticamente reconexiones de receso (*break* ≤ 20 min), selecciona la sesión de mayor permanencia y sincroniza **🏖️ Vacaciones del Instituto**."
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
