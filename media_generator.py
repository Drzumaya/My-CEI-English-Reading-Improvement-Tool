import io
import json
import re
import urllib.parse
import urllib.request
from PIL import Image
import streamlit as st

@st.cache_data(ttl=86400, show_spinner=False)  # Caches photo in Streamlit RAM for 24h
def _fetch_real_topic_photo(keywords: str) -> bytes | None:
    """Obtiene, comprime y cachea una fotografía educativa real desde Wikipedia / Wikimedia Commons."""
    clean_kw = re.sub(r"[^a-zA-Z0-9 ]+", " ", str(keywords or "")).strip()
    words = [w for w in clean_kw.split() if len(w) > 2][:3]
    queries = []
    if words:
        queries.append(" ".join(words[:2]))
        queries.append(words[0])
    queries.append("education study books")

    headers = {
        "User-Agent": "CEI-Academic-Portal/1.0 (https://careerenglish.edu; contact@careerenglish.edu)"
    }

    def _compress_image(raw_bytes: bytes) -> bytes | None:
        """Reduce el peso de la imagen (~40-80 KB) para proteger el Egress."""
        try:
            img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
            img.thumbnail((800, 600))  # Tamaño ideal para pantalla sin exceso de peso
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=75, optimize=True)
            return buf.getvalue()
        except Exception:
            return None

    # 1. Wikipedia PageImages API (Endpoint correcto /w/api.php)
    for q in queries:
        try:
            q_enc = urllib.parse.quote(q)
            wp_url = (
                "https://wikipedia.org"
                f"&gsrsearch={q_enc}&gsrlimit=5&prop=pageimages&pithumbsize=800&format=json"
            )
            req = urllib.request.Request(wp_url, headers=headers)
            with urllib.request.urlopen(req, timeout=7) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            pages = list((data.get("query") or {}).get("pages", {}).values())
            for p in pages:
                thumb = (p.get("thumbnail") or {}).get("source")
                if thumb and any(thumb.lower().endswith(ext) for ext in (".jpg", ".jpeg", ".png")):
                    req_i = urllib.request.Request(thumb, headers=headers)
                    with urllib.request.urlopen(req_i, timeout=7) as ri:
                        img_data = ri.read()
                    if img_data and len(img_data) > 4000:
                        return _compress_image(img_data)
        except Exception:
            continue

    # 2. Respaldo en Wikimedia Commons (Endpoint correcto /w/api.php)
    for q in queries:
        try:
            q_enc = urllib.parse.quote(q)
            cm_url = (
                "https://wikimedia.org"
                f"&gsrsearch=filetype:bitmap+{q_enc}&gsrnamespace=6&gsrlimit=5"
                "&prop=imageinfo&iiprop=url&iiurlwidth=800&format=json"
            )
            req = urllib.request.Request(cm_url, headers=headers)
            with urllib.request.urlopen(req, timeout=7) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            pages = list((data.get("query") or {}).get("pages", {}).values())
            for p in pages:
                ii_list = p.get("imageinfo") or []
                ii = ii_list[0] if ii_list else {}
                t_url = ii.get("thumburl") or ii.get("url")
                if t_url and any(str(t_url).lower().endswith(ext) for ext in (".jpg", ".jpeg", ".png")):
                    req_i = urllib.request.Request(t_url, headers=headers)
                    with urllib.request.urlopen(req_i, timeout=7) as ri:
                        img_data = ri.read()
                    if img_data and len(img_data) > 4000:
                        return _compress_image(img_data)
        except Exception:
            continue

    return None


@st.cache_data(ttl=86400, show_spinner=False)
def _generar_metadata_y_foto_cacheada(
    _client_gm, 
    topico_activo: str, 
    escena_limpia: str, 
    folio_tag: str, 
    cefr_lvl: str, 
    idioma_materia: str = "en"
) -> tuple[bytes, dict | None]:
    """Genera y cachea por 24h la metadata educativa (Gemini) y la foto comprimida (Wikimedia/Pillow)."""
    kw_busqueda = topico_activo
    q_data = None

    # 1. Genera Frase Motivacional + Palabras Clave Visuales (se ejecuta 1 sola vez por lección)
    if _client_gm:
        try:
            lang_instruction = (
                "Respond with 'quote_en' in English and 'quote_es' in Spanish."
                if idioma_materia == "en"
                else "Respond with 'quote_es' in Spanish (for Mexican High School) and 'quote_en' as optional English translation."
            )
            prompt_q = (
                f"Topic: '{topico_activo}'. Scene: '{escena_limpia[:180]}'. Level: {cefr_lvl}.\n"
                f"{lang_instruction}\n"
                "Respond ONLY in valid JSON with keys:\n"
                '{"keywords": "2 simple English nouns for Wikimedia Commons photo search", '
                '"quote_en": "famous academic/motivational quote in English", '
                '"author": "real author", '
                '"quote_es": "Spanish quote or translation", '
                '"reflection": "one brief sentence connecting the quote to this academic topic"}'
            )
            r_q = _client_gm.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt_q,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.4)
            )
            raw_q = str(r_q.text or "").strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            parsed = json.loads(raw_q)
            if isinstance(parsed, dict):
                q_data = parsed
                if parsed.get("keywords"):
                    kw_busqueda = str(parsed["keywords"]).strip()
        except Exception:
            pass

    # 2. Fotografía Educativa Real desde Wikipedia / Wikimedia Commons (ya cacheada y comprimida)
    foto_real = _fetch_real_topic_photo(kw_busqueda)
    if foto_real:
        return foto_real, q_data

    # 3. Respaldo visual institucional en Pillow (adaptado a RVOE Bachillerato / CEI)
    w, h = 800, 420
    img = Image.new("RGB", (w, h), color=(18, 36, 66))
    draw = ImageDraw.Draw(img)
    draw.rectangle([14, 14, w - 14, h - 14], outline=(212, 175, 55), width=4)
    draw.rectangle([28, 28, w - 28, 92], fill=(30, 56, 98))
    font_std = ImageFont.load_default()
    banner_txt = f"BACHILLERATO EN LÍNEA CEI  |  {folio_tag}  |  NIVEL {cefr_lvl}"
    draw.text((46, 50), banner_txt, fill=(255, 223, 128), font=font_std)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return buf.getvalue(), q_data


def generar_imagen_garantizada(
    client_gm, 
    scene_prompt: str, 
    folio_tag: str, 
    cefr_lvl: str, 
    academic_gr: str,
    idioma_materia: str = "en"
) -> bytes:
    """Wrapper limpio que mantiene compatibilidad con tu app y actualiza st.session_state."""
    st.session_state["last_img_error"] = None
    escena_limpia = re.sub(r"[^a-zA-Z0-9 ,.-]+", " ", str(scene_prompt or "")).strip()
    escena_limpia = re.sub(r"\s+", " ", escena_limpia)
    topico_activo = str(st.session_state.get("current_topic") or escena_limpia[:60] or "education").strip()

    img_bytes, q_data = _generar_metadata_y_foto_cacheada(
        client_gm, topico_activo, escena_limpia, str(folio_tag), str(cefr_lvl), idioma_materia
    )
    if q_data:
        st.session_state["current_motivational_quote"] = q_data
    return img_bytes

