"""Köprü ayarlarını mevcut WordPress onay planına dönüştürür."""
import json
from urllib.parse import urldefrag, urljoin, urlsplit

from requests.utils import requote_uri

from .cikarma import ayni_site, yapisal_veri
from .duzeltme import paylasim_gorselleri

SAYFA_ALANLARI = {
    "canonical": "Sayfanın canonical adresi",
    "og": "Open Graph etiketleri",
    "json_ld": "Sayfanın JSON-LD verisi",
    "robots_meta": "Sayfanın robots meta yönergeleri",
    "seo_title": "SEO başlığı",
    "seo_description": "SEO açıklaması",
    "viewport": "Temanın viewport değeri",
    "charset": "Temanın karakter kodlaması",
    "theme_image_alt": "Tema görselinin alternatif metni",
}
SITE_ALANLARI = {
    "robots_txt": "robots.txt ek yönergeleri",
    "redirects": "Kalıcı site içi yönlendirmeler",
    "sitemap": "WordPress site haritası filtreleri",
    "defer": "Geciktirilecek WordPress betikleri",
}
YAPISAL = {"og", "json_ld", "theme_image_alt", "redirects", "sitemap", "defer"}
SAYFA_BULGULARI = {
    "canonical_yok": "canonical",
    "og_etiketleri_yok": "og",
    "yapisal_veri_yok": "json_ld",
    "viewport_yok": "viewport",
    "charset_yok": "charset",
}
SITE_BULGUSU = "robots_sitemap_bildirilmemis"


def _metin(alan, deger):
    if isinstance(deger, (dict, list)) and alan in YAPISAL:
        deger = json.dumps(deger, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if not isinstance(deger, str) or len(deger.encode("utf-8")) > 65536 or "\0" in deger:
        raise ValueError("WordPress köprü alanının değeri geçersiz.")
    return deger


def _acik_alanlar(ayar, izinli):
    if not isinstance(ayar, dict) or ayar.keys() - izinli.keys():
        raise ValueError("WordPress köprü dosyasında tanınmayan alan var.")
    return {alan: _metin(alan, deger) for alan, deger in ayar.items()}


def degerleri_dogrula(istek):
    if not isinstance(istek, dict) or istek.keys() - {"site", "sayfalar"}:
        raise ValueError("WordPress köprü dosyasında yalnızca site ve sayfalar anahtarları kullanılabilir.")
    sayfalar = istek.get("sayfalar", {})
    if not isinstance(sayfalar, dict):
        raise ValueError("WordPress köprü dosyasında sayfalar bir nesne olmalı.")
    for url in sayfalar:
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.fragment:
            raise ValueError("WordPress köprü dosyasında sayfa adresi geçersiz.")
    return {"site": _acik_alanlar(istek.get("site", {}), SITE_ALANLARI),
            "sayfalar": {url: _acik_alanlar(ayar, SAYFA_ALANLARI) for url, ayar in sayfalar.items()}}


def _karsilastirma(alan, deger):
    """Degeri koprunun kayit sirasindaki normallestirmesinden etkilenmeyen bicime cevirir (yalnizca karsilastirma)."""
    if alan == "robots_txt":
        return deger.replace("\r\n", "\n").replace("\r", "\n").strip()
    if deger and alan in ("redirects", "sitemap", "defer"):
        def sirala(v):
            if isinstance(v, dict):
                return {k: sirala(o) for k, o in v.items()}
            return sorted(set(v)) if isinstance(v, list) else v
        try:
            return json.dumps(sirala(json.loads(deger)), sort_keys=True)
        except (ValueError, TypeError):
            pass                                          # gecersiz degeri kopru reddeder
    return deger


def oneri(p, kok, alan, deger, url, bulgu=None):
    yol = kok + "kopru/" + alan
    try:
        if not p.adaptor.alan_yazilabilir_mi(yol):
            return False
        eski = p.metin(yol)
    except OSError:
        return False
    deger = _metin(alan, deger)
    if bulgu and eski:
        return False  # mevcut köprü ayarını yalnızca açık bir kullanıcı isteğiyle değiştir
    if _karsilastirma(alan, eski) == _karsilastirma(alan, deger):
        return True
    ad = (SAYFA_ALANLARI | SITE_ALANLARI)[alan]
    d = p.ekle(bulgu or f"wp_kopru_{alan}", yol, [(0, len(eski), deger)], eski, deger,
               ad + " WordPress köprüsü üzerinden düzenlenecek.", "kural", url=url,
               kategori="yz", risk="yuksek", etki="Değişiklik WordPress'in yayımladığı SEO çıktısını etkiler.")
    d["zorunlu_onay"] = "WordPress köprü değişikliği tek tek onaylanmalı."
    if not bulgu:
        d["bulgu_aciklamasi"] = ad
    return True


def _og_gorseli(s):
    """Koprunun kabul edecegi bicimde, ayni sitedeki ilk paylasim gorseli. Kopru tek gecersiz adreste butun
    Open Graph degerini reddettigi icin adres kodlanir, uymayan gorsel atlanir."""
    for gorsel in paylasim_gorselleri(s):
        try:
            adres = requote_uri(urldefrag(gorsel)[0]).replace("'", "%27")
            p = urlsplit(adres)
            if (p.scheme in ("http", "https") and "@" not in p.netloc and adres.isascii() and len(adres) <= 2048
                    and ayni_site(p.hostname, urlsplit(s.url).hostname)):
                return adres
        except ValueError:
            continue
    return None


def sayfa_degeri(alan, s, permalink):
    if alan == "viewport":
        return "width=device-width, initial-scale=1"
    if alan == "charset":
        return "UTF-8"
    veri = yapisal_veri(s.metin, s.url)
    if alan == "canonical" and not veri.get("canonicallar"):
        kodlar = {b["sorun"] for b in s.kayit.get("sorunlar", [])}
        if not kodlar & {"noindex", "x_robots_noindex"} and not (
                {"noindex", "none"} & set(veri.get("robots_yonergeleri", []))):
            return permalink
    elif alan == "og":
        return {k: v for k, v in {"title": s.d.get("title"), "description": s.d.get("meta_description"),
                                  "url": permalink, "type": "website", "image": _og_gorseli(s)}.items() if v}
    elif alan == "json_ld" and s.d.get("title"):
        return {"@context": "https://schema.org", "@type": "WebPage", "url": permalink, "name": s.d["title"]}
    return None


def site_onerileri(p, kayitlar, istek):
    for alan, deger in istek.items():
        if not oneri(p, "wp/site/0/", alan, deger, p.temel_url):
            p.atla(f"wp_kopru_{alan}", p.temel_url, "WordPress köprü alanı kullanılamıyor.")
    if "robots_txt" in istek:
        return False
    for kayit in kayitlar:
        if not any(b["sorun"] == SITE_BULGUSU for b in kayit.get("sorunlar") or []):
            continue
        sitemap = (kayit.get("site_bilgi") or {}).get("sitemap") or {}
        adres = next(iter(sitemap.get("acilan") or []), None) if sitemap.get("gecerli") else None
        if adres and urlsplit(urljoin(p.temel_url, adres)).netloc == urlsplit(p.temel_url).netloc:
            return oneri(p, "wp/site/0/", "robots_txt", f"Sitemap: {adres}",
                         kayit.get("site_url") or kayit.get("ad") or p.temel_url, SITE_BULGUSU)
    return False
