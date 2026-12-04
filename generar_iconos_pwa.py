import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import streamlit.components.v1 as components


def _cargar_fuente_cinta(tamano: int):
    for ruta_f in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/SFNS.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if Path(ruta_f).exists():
            try:
                return ImageFont.truetype(ruta_f, tamano)
            except Exception:
                pass
    return ImageFont.load_default()


def _asegurar_static_serving_toml():
    """Garantiza que .streamlit/config.toml habilite enableStaticServing = true (Content-Type: image/png)."""
    cfg_dir = Path(".streamlit")
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_file = cfg_dir / "config.toml"
    if not cfg_file.exists():
        cfg_file.write_text("[server]\nenableStaticServing = true\nheadless = true\n", encoding="utf-8")
    else:
        contenido = cfg_file.read_text(encoding="utf-8")
        if "enableStaticServing" not in contenido:
            cfg_file.write_text(contenido + "\n[server]\nenableStaticServing = true\n", encoding="utf-8")


def generar_iconos_pwa_cei(
    ruta_origen: str = "static/LOGO CEI APP.png",
    carpeta_salida: str = "static",
    medidas: tuple[int, ...] = (192, 512),
    fondo_rgba: tuple[int, int, int, int] = (11, 37, 69, 255),
    zumi_base_url: str = "https://streamlit.app",
) -> list[Path]:
    """
    Genera los íconos oficiales PWA/APK para App Principal, Docentes, Socios Afiliados
    y ZUMI Videollamadas CEI, además de las capturas y manifest.json completo para PWABuilder.
    """
    _asegurar_static_serving_toml()
    base_clean = str(zumi_base_url or "https://streamlit.app").strip().rstrip("/")

    origen = Path(ruta_origen)
    if not origen.exists() and Path("LOGO CEI APP.png").exists():
        origen = Path("LOGO CEI APP.png")

    salida_dir = Path(carpeta_salida)
    salida_dir.mkdir(parents=True, exist_ok=True)

    img_original = Image.open(origen).convert("RGBA") if origen.exists() else None
    archivos_generados: list[Path] = []

    perfiles = [
        ("android-launchericon-{lado}-{lado}.png", "", ""),
        ("icon-docentes-{lado}.png", "CEI DOCENTES", "#1d4ed8"),
        ("icon-socios-{lado}.png", "CEI SOCIOS", "#047857"),
        ("icon-zumi-{lado}.png", "ZUMI CEI", "#0284c7"),
    ]

    for plantilla_nombre, etiqueta, color_cinta in perfiles:
        for lado in medidas:
            lienzo = Image.new("RGBA", (lado, lado), fondo_rgba)
            draw = ImageDraw.Draw(lienzo)

            if img_original is not None:
                copia = img_original.copy()
                if not etiqueta:
                    copia.thumbnail((lado, lado), Image.Resampling.LANCZOS)
                    offset_x = (lado - copia.width) // 2
                    offset_y = (lado - copia.height) // 2
                    lienzo.paste(copia, (offset_x, offset_y), copia)
                else:
                    max_logo = int(lado * 0.70)
                    copia.thumbnail((max_logo, max_logo), Image.Resampling.LANCZOS)
                    offset_x = (lado - copia.width) // 2
                    offset_y = int(lado * 0.05)
                    lienzo.paste(copia, (offset_x, offset_y), copia)
            else:
                # Emblema vectorial ZUMI / CEI si no existe imagen externa en el repositorio
                cx, cy = lado // 2, int(lado * 0.42)
                cw, ch = int(lado * 0.44), int(lado * 0.28)
                draw.rounded_rectangle(
                    [cx - cw // 2, cy - ch // 2, cx + cw // 2, cy + ch // 2],
                    radius=max(8, int(lado * 0.05)),
                    fill=(255, 255, 255, 255),
                )
                draw.polygon(
                    [
                        (cx + cw // 2 + int(lado * 0.02), cy - int(ch * 0.22)),
                        (cx + cw // 2 + int(lado * 0.14), cy - int(ch * 0.42)),
                        (cx + cw // 2 + int(lado * 0.14), cy + int(ch * 0.42)),
                        (cx + cw // 2 + int(lado * 0.02), cy + int(ch * 0.22)),
                    ],
                    fill=(56, 189, 248, 255),
                )

            if etiqueta:
                pad_x = int(lado * 0.07)
                y1 = int(lado * 0.78)
                y2 = int(lado * 0.94)
                radio = max(8, int(lado * 0.04))
                draw.rounded_rectangle([(pad_x, y1), (lado - pad_x, y2)], radius=radio, fill=color_cinta)

                font = _cargar_fuente_cinta(max(14, int(lado * 0.074)))
                bbox = draw.textbbox((0, 0), etiqueta, font=font)
                tw = bbox[2] - bbox[0]
                th = bbox[3] - bbox[1]
                tx = (lado - tw) / 2
                ty = y1 + ((y2 - y1) - th) / 2 - bbox[1]
                draw.text((tx, ty), etiqueta, fill="#ffffff", font=font)

            destino = salida_dir / plantilla_nombre.format(lado=lado)
            lienzo.save(destino, format="PNG", optimize=True)
            archivos_generados.append(destino)

    # Ícono maskable 512x512 con margen de seguridad (safe-zone) para Android Adaptive Icons
    mask_path = salida_dir / "icon-zumi-maskable-512.png"
    lienzo_m = Image.new("RGBA", (512, 512), fondo_rgba)
    if img_original is not None:
        copia_m = img_original.copy()
        copia_m.thumbnail((310, 310), Image.Resampling.LANCZOS)
        lienzo_m.paste(copia_m, ((512 - copia_m.width) // 2, (512 - copia_m.height) // 2), copia_m)
    else:
        dr_m = ImageDraw.Draw(lienzo_m)
        dr_m.rounded_rectangle([110, 110, 402, 402], radius=64, fill=(2, 132, 199, 255))
    lienzo_m.save(mask_path, format="PNG", optimize=True)
    archivos_generados.append(mask_path)

    # Capturas de pantalla requeridas por PWABuilder (Desktop wide + Mobile narrow)
    for scr_name, w_s, h_s in (
        ("zumi-screenshot-wide.png", 1280, 720),
        ("zumi-screenshot-mobile.png", 720, 1280),
    ):
        scr_dest = salida_dir / scr_name
        im_scr = Image.new("RGB", (w_s, h_s), (11, 23, 42))
        dr_scr = ImageDraw.Draw(im_scr)
        dr_scr.rectangle([0, 0, w_s, 96], fill=(29, 78, 216))
        dr_scr.rectangle([40, 130, w_s - 40, h_s - 110], outline=(56, 189, 248), width=4)
        f_scr = _cargar_fuente_cinta(34)
        dr_scr.text((56, 28), "ZUMI — Videollamadas Oficiales CEI", fill="#ffffff", font=f_scr)
        im_scr.save(scr_dest, format="PNG", optimize=True)
        archivos_generados.append(scr_dest)

    # Manifiesto Web completo W3C / PWABuilder en static/manifest.json
    manifest_zumi = {
        "id": "/?source=pwa",
        "name": "ZUMI — Videollamadas Oficiales CEI",
        "short_name": "ZUMI CEI",
        "description": "Plataforma oficial de aulas virtuales HD en tiempo real de Career English Institute (CEI) — Agua Prieta, Sonora.",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "display_override": ["window-controls-overlay", "standalone", "minimal-ui"],
        "orientation": "any",
        "background_color": "#0b2545",
        "theme_color": "#1d4ed8",
        "lang": "es-MX",
        "dir": "ltr",
        "categories": ["education", "communication", "productivity"],
        "icons": [
            {
                "src": f"{base_clean}/app/static/icon-zumi-192.png",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": f"{base_clean}/app/static/icon-zumi-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": f"{base_clean}/app/static/icon-zumi-maskable-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
        "screenshots": [
            {
                "src": f"{base_clean}/app/static/zumi-screenshot-wide.png",
                "sizes": "1280x720",
                "type": "image/png",
                "form_factor": "wide",
                "label": "Aula Virtual HD ZUMI — Escritorio",
            },
            {
                "src": f"{base_clean}/app/static/zumi-screenshot-mobile.png",
                "sizes": "720x1280",
                "type": "image/png",
                "form_factor": "narrow",
                "label": "Aula Virtual HD ZUMI — Móvil",
            },
        ],
    }

    manifest_dest = salida_dir / "manifest.json"
    manifest_dest.write_text(json.dumps(manifest_zumi, ensure_ascii=False, indent=2), encoding="utf-8")
    archivos_generados.append(manifest_dest)

    return archivos_generados


def inyectar_manifest_pwa_zumi(zumi_base_url: str = ""):
    """Genera los archivos estáticos si faltan e inyecta <link rel='manifest'> usando st.iframe y st.secrets."""
    try:
        import streamlit as st
        sec_url = str(st.secrets.get("ZUMI_APP_URL") or "").strip().rstrip("/")
    except Exception:
        st = None
        sec_url = ""

    base_clean = (
        str(zumi_base_url or "").strip().rstrip("/")
        or sec_url
        or "https://streamlit.app"
    )
    if not Path("static/manifest.json").exists() or not Path("static/icon-zumi-512.png").exists():
        try:
            generar_iconos_pwa_cei(zumi_base_url=base_clean)
        except Exception:
            pass

    manifest_href = f"{base_clean}/app/static/manifest.json"
    icon_192_href = f"{base_clean}/app/static/icon-zumi-192.png"
    html_manifest_inject = f"""
        <script>
        (function() {{
          try {{
            const doc = window.parent.document;
            let lm = doc.querySelector('link[rel="manifest"]');
            if (!lm) {{
              lm = doc.createElement('link');
              lm.rel = 'manifest';
              doc.head.appendChild(lm);
            }}
            lm.href = '{manifest_href}';

            let li = doc.querySelector('link[rel="apple-touch-icon"]');
            if (!li) {{
              li = doc.createElement('link');
              li.rel = 'apple-touch-icon';
              doc.head.appendChild(li);
            }}
            li.href = '{icon_192_href}';
          }} catch (e) {{}}
        }})();
        </script>
    """
    if st is not None and hasattr(st, "iframe"):
        st.iframe(html_manifest_inject, height=0)
    else:
        components.html(html_manifest_inject, height=0)


if __name__ == "__main__":
    generar_iconos_pwa_cei()
