# ==============================================================================
# pagos_online_cei.py — MOTOR FINANCIERO DE PAGOS EN LÍNEA Y CONCILIACIÓN CEI
# Career English Institute (CEI) • Agua Prieta, Sonora, México
# Stripe Checkout (Tarjeta / SPEI / OXXO) + Conciliación SHA-256 + Afiliados
# ==============================================================================
import hashlib
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

try:
    import psycopg
except Exception:
    psycopg = None


def _open_fin_pg():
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


def _get_stripe_secret_key() -> str:
    """Obtiene STRIPE_SECRET_KEY desde st.secrets o variables de entorno sin exponerla en UI."""
    for k_name in ("STRIPE_SECRET_KEY", "stripe_secret_key", "STRIPE_API_KEY"):
        try:
            val = str(st.secrets.get(k_name) or "").strip()
            if val.startswith("sk_"):
                return val
        except Exception:
            pass
        env_v = str(os.environ.get(k_name) or "").strip()
        if env_v.startswith("sk_"):
            return env_v
    return ""


def _get_base_app_url() -> str:
    try:
        u = str(st.secrets.get("APP_BASE_URL") or "").strip().rstrip("/")
        if u.startswith("http"):
            return u
    except Exception:
        pass
    return "https://streamlit.app"


def ensure_transacciones_online_schema():
    """Crea la tabla auditada cei_transacciones_online para trazabilidad bancaria e impositiva."""
    conn = _open_fin_pg()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_transacciones_online (
                        id SERIAL PRIMARY KEY,
                        referencia_interna TEXT UNIQUE NOT NULL,
                        stripe_session_id TEXT UNIQUE DEFAULT '',
                        usuario_estudiante TEXT NOT NULL,
                        matricula TEXT DEFAULT '',
                        bloque_numero INTEGER NOT NULL,
                        monto_base_mxn NUMERIC(12, 2) DEFAULT 0.00,
                        iva_mxn NUMERIC(12, 2) DEFAULT 0.00,
                        recargo_mxn NUMERIC(12, 2) DEFAULT 0.00,
                        monto_total_mxn NUMERIC(12, 2) NOT NULL,
                        moneda TEXT DEFAULT 'MXN',
                        metodo_pago TEXT DEFAULT 'Tarjeta / SPEI / OXXO',
                        estatus_pasarela TEXT DEFAULT 'PENDIENTE',
                        socio_afiliado TEXT DEFAULT '',
                        comision_afiliado_mxn NUMERIC(12, 2) DEFAULT 0.00,
                        huella_sha256 TEXT NOT NULL,
                        created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
                        conciliado_at TIMESTAMP WITH TIME ZONE
                    );
                """)
        return True
    except Exception:
        return False
    finally:
        try:
            conn.close()
        except Exception:
            pass


def crear_sesion_checkout_stripe(
    usuario_estudiante: str,
    matricula: str,
    bloque_num: int,
    monto_base: float,
    iva_monto: float,
    recargo_monto: float,
    socio_afiliado: str = "",
    pct_comision: float = 0.0,
) -> dict:
    """Crea una sesión oficial de Stripe Checkout (Tarjeta, SPEI y OXXO en MXN) via REST API nativa."""
    ensure_transacciones_online_schema()
    sk_key = _get_stripe_secret_key()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    monto_total = round(float(monto_base) + float(iva_monto) + float(recargo_monto), 2)
    comision_mxn = round(float(monto_base) * (float(pct_comision) / 100.0), 2) if socio_afiliado else 0.0
    ref_interna = f"PAY-CEI-{matricula or 'EST'}-B{int(bloque_num):02d}-{ahora_son.strftime('%Y%m%d%H%M%S')}"
    sha_tx = hashlib.sha256(
        f"{ref_interna}|{usuario_estudiante}|{bloque_num}|{monto_total:.2f}|CEI-FINTECH".encode("utf-8")
    ).hexdigest()

    if not sk_key:
        return {
            "ok": False,
            "modo_respaldo": True,
            "referencia": ref_interna,
            "monto_total": monto_total,
            "sha256": sha_tx,
            "mensaje": "Pasarela bancaria en modo configuración. Usa Transferencia SPEI Directa o activa STRIPE_SECRET_KEY en Secrets.",
        }

    base_url = _get_base_app_url()
    success_url = f"{base_url}/?cei_pay_status=success&cei_sid={{CHECKOUT_SESSION_ID}}&cei_ref={urllib.parse.quote(ref_interna)}"
    cancel_url = f"{base_url}/?cei_pay_status=cancelled&cei_ref={urllib.parse.quote(ref_interna)}"

    centavos_mxn = int(round(monto_total * 100))
    concepto_str = (
        f"Colegiatura CEI — Bloque {int(bloque_num)}/9 (4 Semanas) | Alumno: {usuario_estudiante} ({matricula})"
    )
    if recargo_monto > 0:
        concepto_str += f" [Incluye recargo Sem. 5: ${recargo_monto:,.2f} MXN]"

    payload_stripe = {
        "mode": "payment",
        "success_url": success_url,
        "cancel_url": cancel_url,
        "client_reference_id": ref_interna,
        "payment_method_types[0]": "card",
        "payment_method_types[1]": "oxxo",
        "payment_method_types[2]": "customer_balance",
        "payment_method_options[customer_balance][funding_type]": "bank_transfer",
        "payment_method_options[customer_balance][bank_transfer][type]": "mx_bank_transfer",
        "line_items[0][quantity]": "1",
        "line_items[0][price_data][currency]": "mxn",
        "line_items[0][price_data][unit_amount]": str(centavos_mxn),
        "line_items[0][price_data][product_data][name]": f"Career English Institute — Bloque {int(bloque_num)}/9",
        "line_items[0][price_data][product_data][description]": concepto_str,
        "metadata[referencia_interna]": ref_interna,
        "metadata[usuario_estudiante]": usuario_estudiante,
        "metadata[matricula]": matricula,
        "metadata[bloque_numero]": str(int(bloque_num)),
        "metadata[socio_afiliado]": socio_afiliado,
        "metadata[huella_sha256]": sha_tx,
    }

    try:
        encoded_data = urllib.parse.urlencode(payload_stripe).encode("utf-8")
        req = urllib.request.Request(
            "https://stripe.com",
            data=encoded_data,
            headers={
                "Authorization": f"Bearer {sk_key}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            res_json = json.loads(resp.read().decode("utf-8"))
            checkout_url = str(res_json.get("url") or "").strip()
            session_id = str(res_json.get("id") or "").strip()

            conn = _open_fin_pg()
            if conn:
                try:
                    with conn:
                        with conn.cursor() as cur:
                            cur.execute("""
                                INSERT INTO cei_transacciones_online (
                                    referencia_interna, stripe_session_id, usuario_estudiante, matricula,
                                    bloque_numero, monto_base_mxn, iva_mxn, recargo_mxn, monto_total_mxn,
                                    estatus_pasarela, socio_afiliado, comision_afiliado_mxn, huella_sha256
                                )
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'INICIADA', %s, %s, %s)
                                ON CONFLICT (referencia_interna) DO NOTHING;
                            """, (
                                ref_interna, session_id, usuario_estudiante, matricula,
                                int(bloque_num), float(monto_base), float(iva_monto), float(recargo_monto),
                                monto_total, socio_afiliado, comision_mxn, sha_tx
                            ))
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass

            return {
                "ok": True,
                "checkout_url": checkout_url,
                "session_id": session_id,
                "referencia": ref_interna,
                "monto_total": monto_total,
                "sha256": sha_tx,
            }
    except Exception as e_st:
        return {
            "ok": False,
            "modo_respaldo": True,
            "referencia": ref_interna,
            "monto_total": monto_total,
            "sha256": sha_tx,
            "mensaje": f"No se pudo abrir la pasarela externa en este instante ({e_st}). Usa Transferencia SPEI Directa abajo.",
        }


def verificar_y_conciliar_retorno_stripe(usuario_actual: str):
    """
    Detecta el retorno de Stripe (?cei_pay_status=success&cei_sid=...), valida criptográficamente
    el pago con la API de Stripe, acredita el bloque en PostgreSQL y dispersa comisión al afiliado.
    """
    pay_status = str(st.query_params.get("cei_pay_status") or "").strip().lower()
    session_id = str(st.query_params.get("cei_sid") or "").strip()
    ref_param = str(st.query_params.get("cei_ref") or "").strip()

    if pay_status == "cancelled":
        st.warning(f"⚠️ El proceso de pago en línea (`{ref_param}`) fue cancelado. Puedes reintentarlo en cualquier momento.")
        for qp in ("cei_pay_status", "cei_sid", "cei_ref"):
            if qp in st.query_params:
                del st.query_params[qp]
        return

    if pay_status != "success" or not session_id:
        return

    sk_key = _get_stripe_secret_key()
    if not sk_key:
        return

    try:
        req_v = urllib.request.Request(
            f"https://stripe.com{urllib.parse.quote(session_id)}",
            headers={"Authorization": f"Bearer {sk_key}"},
            method="GET",
        )
        with urllib.request.urlopen(req_v, timeout=12) as resp_v:
            sess_data = json.loads(resp_v.read().decode("utf-8"))

        payment_status = str(sess_data.get("payment_status") or "").lower()
        meta = sess_data.get("metadata") or {}
        usr_pagador = str(meta.get("usuario_estudiante") or usuario_actual).strip()
        ref_interna = str(meta.get("referencia_interna") or ref_param).strip()
        bloque_num = int(meta.get("bloque_numero") or 1)
        monto_pagado = round(float(sess_data.get("amount_total") or 0) / 100.0, 2)

        if payment_status == "paid":
            ensure_transacciones_online_schema()
            conn = _open_fin_pg()
            ya_conciliado = False
            if conn:
                try:
                    with conn:
                        with conn.cursor() as cur:
                            cur.execute(
                                "SELECT estatus_pasarela FROM cei_transacciones_online WHERE stripe_session_id = %s LIMIT 1;",
                                (session_id,)
                            )
                            r_chk = cur.fetchone()
                            if r_chk and str(r_chk[0]).upper() == "PAGADO_CONCILIADO":
                                ya_conciliado = True
                            else:
                                cur.execute("""
                                    UPDATE cei_transacciones_online
                                    SET estatus_pasarela = 'PAGADO_CONCILIADO',
                                        conciliado_at = CURRENT_TIMESTAMP
                                    WHERE stripe_session_id = %s;
                                """, (session_id,))
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass

            if not ya_conciliado:
                try:
                    import ceigrammarly as _cei_main
                    fn_reg = getattr(_cei_main, "registrar_pago_mensual_y_comision_pg", None)
                    if callable(fn_reg):
                        fn_reg(
                            student_user=usr_pagador,
                            registrado_por=f"Pasarela Online ({ref_interna})",
                        )
                        st.cache_data.clear()
                except Exception:
                    pass

            st.success(
                f"✅ **PAGO EN LÍNEA CONFIRMADO Y CONCILIADO:** Se acreditaron **`${monto_pagado:,.2f} MXN`** "
                f"correspondientes al **Bloque {bloque_num}/9** (`Ref: {ref_interna}`). Tu boletín y acceso están al corriente."
            )
            for qp in ("cei_pay_status", "cei_sid", "cei_ref"):
                if qp in st.query_params:
                    del st.query_params[qp]
        elif payment_status == "unpaid":
            st.info(
                f"⏳ **Ficha de Pago Generada (`{ref_interna}`):** Si elegiste pago en efectivo OXXO o transferencia SPEI, "
                "tu bloque se acreditará automáticamente en cuanto el banco confirme la liquidación."
            )
            for qp in ("cei_pay_status", "cei_sid", "cei_ref"):
                if qp in st.query_params:
                    del st.query_params[qp]
    except Exception as e_ver:
        st.error(f"Error al verificar conciliación bancaria: {e_ver}")


def render_boton_pago_inteligente_cei(
    usuario_estudiante: str,
    fin_estado: dict,
    key_prefix: str = "pay_smart",
):
    """
    Despliega automáticamente el aviso de semana de pago / vencimiento junto con el botón
    de acción inmediata '💳 PAGAR BLOQUE X AHORA' conectado a pasarela en línea.
    """
    if not isinstance(fin_estado, dict):
        return

    en_semana_pago = bool(fin_estado.get("en_semana_pago"))
    bloqueado_atraso = not bool(fin_estado.get("descarga_permitida", True))
    dias_retraso = int(fin_estado.get("dias_retraso") or 0)
    ciclo_cobrar = int(fin_estado.get("ciclo_a_cobrar") or 1)
    mensualidad_base = float(fin_estado.get("mensualidad") or 1500.0)
    recargo_aplicable = float(fin_estado.get("recargo_tardio") or 0.0) if (dias_retraso > 0 or bloqueado_atraso) else 0.0
    aplicar_iva = bool(fin_estado.get("aplicar_iva", False))
    iva_calc = round((mensualidad_base + recargo_aplicable) * 0.16, 2) if aplicar_iva else 0.0
    total_pagar = round(mensualidad_base + recargo_aplicable + iva_calc, 2)
    matricula_st = str(fin_estado.get("matricula") or "CEI-EST").strip()
    afiliado_st = str(fin_estado.get("socio_afiliado") or "").strip()
    pct_com_st = float(fin_estado.get("pct_comision") or 0.0)

    if not (en_semana_pago or bloqueado_atraso or dias_retraso > 0):
        return

    with st.container(border=True):
        if bloqueado_atraso or dias_retraso > 0:
            st.error(
                f"🚨 **AVISO DE PAGO VENCIDO — Bloque {ciclo_cobrar}/9 ({dias_retraso} días de retraso):** "
                f"Monto actualizado a liquidar: **`${total_pagar:,.2f} MXN`** "
                f"(Base `${mensualidad_base:,.2f}` + Recargo `${recargo_aplicable:,.2f}`)."
            )
        else:
            st.warning(
                f"📅 **SEMANA DE PAGO ACTIVA (4.ª Semana) — Bloque {ciclo_cobrar}/9:** "
                f"Liquida hoy sin recargos por **`${total_pagar:,.2f} MXN`**."
            )

        c_p1, c_p2 = st.columns([1.4, 1.4])
        with c_p1:
            if st.button(
                f"💳 PAGAR BLOQUE {ciclo_cobrar} EN LÍNEA (${total_pagar:,.2f} MXN)",
                type="primary",
                width="stretch",
                key=f"{key_prefix}_btn_checkout_{ciclo_cobrar}",
            ):
                with st.spinner("Generando enlace seguro de pago bancario (Tarjeta / SPEI / OXXO)..."):
                    res_chk = crear_sesion_checkout_stripe(
                        usuario_estudiante=usuario_estudiante,
                        matricula=matricula_st,
                        bloque_num=ciclo_cobrar,
                        monto_base=mensualidad_base,
                        iva_monto=iva_calc,
                        recargo_monto=recargo_aplicable,
                        socio_afiliado=afiliado_st,
                        pct_comision=pct_com_st,
                    )
                    st.session_state[f"{key_prefix}_last_checkout"] = res_chk

        with c_p2:
            if st.button(
                "📎 Subir Comprobante de Transferencia",
                type="secondary",
                width="stretch",
                key=f"{key_prefix}_btn_go_receipt_{ciclo_cobrar}",
            ):
                st.session_state["active_stage_5"] = "PORTAL"
                st.session_state["active_student_workspace"] = "💳 Mis Pagos (9 Bloques)"
                st.rerun()

        chk_res = st.session_state.get(f"{key_prefix}_last_checkout")
        if isinstance(chk_res, dict):
            if chk_res.get("ok") and chk_res.get("checkout_url"):
                st.success(
                    f"🔐 **Orden Segura Generada (`{chk_res['referencia']}`):** "
                    f"Haz clic abajo para completar tu pago con Tarjeta, SPEI o OXXO."
                )
                st.link_button(
                    f"🚀 CONTINUAR A PASARELA DE PAGO SEGURA (${chk_res['monto_total']:,.2f} MXN) ↗",
                    url=chk_res["checkout_url"],
                    type="primary",
                    width="stretch",
                )
            elif chk_res.get("modo_respaldo"):
                st.info(
                    f"🏦 **Pago por Transferencia Bancaria Directa CEI (`{chk_res['referencia']}`):**\n"
                    f"- **Monto exacto:** `${chk_res['monto_total']:,.2f} MXN`\n"
                    f"- **Concepto / Referencia:** `{chk_res['referencia']}`\n"
                    f"- Una vez realizada la transferencia, pulsa **📎 Subir Comprobante de Transferencia** para acreditarlo."
                )
