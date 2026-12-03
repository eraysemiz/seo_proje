"""WordPress'e ozgu salt okunur tarama denetimleri.

Sayfa HTML'inden WordPress/SEO eklentisi izleri okunur; yonetici modunda (etkin=True) ek olarak
kullanici adi sizintisi ve xmlrpc.php yoklanir. Etkin yoklamalar yalnizca GET atar, hicbir sey
degistirmez. Sonuclar site basina onbelleklenir; boylece sayfa basina yeniden yoklanmaz.
"""
import json
import re

import requests

from . import canli

_GENERATOR = re.compile(r'<meta[^>]+name=["\']generator["\'][^>]*content=["\']WordPress\s*([^"\']*)["\']'
                        r'|<meta[^>]+content=["\']WordPress\s*([^"\']*)["\'][^>]*name=["\']generator["\']', re.I)
_SURUM = re.compile(r"\d[\w.\-]*")
_AUTHOR = re.compile(r"/author/([^/?#]+)", re.I)
_YANIT_SINIRI = 200_000
_ZAMAN_ASIMI = 8


def wp_izleri(html):
    """HTML'deki WordPress, surum ve SEO eklentisi izlerini dondurur."""
    html = html or ""
    surum, wp = None, False
    m = _GENERATOR.search(html)
    if m:
        wp = True
        s = _SURUM.match((m.group(1) or m.group(2) or "").strip())
        surum = s.group(0) if s else None
    if "/wp-content/" in html or "/wp-includes/" in html or 'rel="https://api.w.org/"' in html \
            or "rel='https://api.w.org/'" in html:
        wp = True
    yoast = "<!-- This site is optimized with the Yoast SEO" in html or "yoast-schema-graph" in html
    rankmath = "<!-- Search Engine Optimization by Rank Math" in html or "rank-math-schema" in html
    return {"wordpress": wp, "surum": surum, "yoast": yoast, "rankmath": rankmath}


def _varsayilan_al(url, yonlendir):
    """canli._al uzerine ince sarmalayici: (durum_kodu, son_url, metin). Ag hatasinda (0, url, "")."""
    try:
        yanit, _ = canli._al(url, _ZAMAN_ASIMI, yonlendir=yonlendir)
    except (requests.RequestException, OSError):
        return 0, url, ""
    son = yanit.url
    if not yonlendir and 300 <= yanit.status_code < 400:
        son = yanit.headers.get("Location") or ""
    return yanit.status_code, son, (yanit.text or "")[:_YANIT_SINIRI]


def _kullanici_adi(site_koku, al):
    """Kullanici adini ifsa eden yoklama bulgusu (ayrinti) ya da None."""
    durum, hedef, _ = al(site_koku + "/?author=1", False)
    if 300 <= durum < 400:
        m = _AUTHOR.search(hedef or "")
        if m:
            return "/?author=1 yönlendirmesi kullanıcı adını gösteriyor: " + m.group(1)
    durum, _, metin = al(site_koku + "/wp-json/wp/v2/users", True)
    if durum == 200:
        try:
            liste = json.loads(metin)
        except ValueError:
            return None
        if isinstance(liste, list) and liste:
            adlar = [str(k.get("slug") or k.get("name")) for k in liste if isinstance(k, dict)
                     and (k.get("slug") or k.get("name"))]
            return "/wp-json/wp/v2/users kullanıcıları listeliyor: " + ", ".join(adlar[:3])
    return None


def _xmlrpc_acik(site_koku, al):
    durum, _, metin = al(site_koku + "/xmlrpc.php", True)
    return durum == 405 or "XML-RPC server accepts POST requests only" in (metin or "")


def wp_denetimi(html, site_koku, etkin=False, al=None, seo_eklentisi=None):
    """[(kod, ciddiyet, ayrinti)] dondurur. WordPress degilse bos liste. etkin=False iken ag istegi yapilmaz.
    seo_eklentisi: HTML'de izi olmayan ama baska yoldan (REST alanlari) kesin taninan SEO eklentisi."""
    izler = wp_izleri(html)
    if not izler["wordpress"]:
        return []
    bulgular = []
    if izler["surum"]:
        bulgular.append(("wp_surum_gorunuyor", "dusuk", "WordPress " + izler["surum"]))
    if izler["yoast"] and izler["rankmath"]:
        bulgular.append(("wp_seo_eklentisi_cakisiyor", "orta", "Yoast SEO ve Rank Math izleri birlikte var"))
    elif not izler["yoast"] and not izler["rankmath"] and not seo_eklentisi:
        bulgular.append(("wp_seo_eklentisi_yok", "dusuk", "Yoast SEO ya da Rank Math izi bulunamadı"))
    if etkin:
        # yalnizca etkin yoklamalar site basina onbelleklenir; pasif bulgular her sayfanin kendi HTML'inden gelir
        anahtar = ("wp", site_koku, True)
        if anahtar not in canli._onbellek:
            al = al or _varsayilan_al
            yoklama = []
            ayrinti = _kullanici_adi(site_koku, al)
            if ayrinti:
                yoklama.append(("wp_kullanici_adi_gorunuyor", "orta", ayrinti))
            if _xmlrpc_acik(site_koku, al):
                yoklama.append(("wp_xmlrpc_acik", "orta", "/xmlrpc.php yanıt veriyor"))
            canli._onbellek[anahtar] = yoklama
        bulgular += canli._onbellek[anahtar]
    return bulgular
