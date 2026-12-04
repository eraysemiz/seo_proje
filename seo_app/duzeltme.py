"""Yonetici modu: bulgulardan yapilandirilmis degisiklik plani, onizleme (diff) ve guvenli uygulama.

Her degisiklik bir sozluktur:
  id, kategori (kural|yz), risk (dusuk|yuksek), bulgu (sorun kodu), url, dosya, konum (satir/sutun),
  eski, yeni (okunur ozet), gerekce, kaynaklar (RAG), etki (yuksek riskte), uretici (kural|sezgisel|model),
  parcalar ([{bas, son, eski, yeni}] — dosya metnindeki tam konumlar), duzenleme (duzenlenebilir
  degerlerde yeniden kurma bilgisi), yer_tutucu, dogrulama ({gecti, neden}), durum.
Plan asamasinda siteye hicbir sey yazilmaz. Uygulama yalnizca onaylanan degisiklikleri, plan
sirasindaki dosya hash'i degismemisse ve degisiklik HTML/XML/JSON-LD gecerliligini bozmuyorsa yazar.
"""
import difflib
import html
import json
import re
import struct
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import requests

from . import guven as gv
from . import html_konum as hk
from . import kategoriler as kat
from .cikarma import (KULLANICI_ALANI, anlamsiz_alt_mi, extract, gorsel_yolu, imza_benzerligi, kelimeler, kokler,
                      ortak_bloklar, tr_lower, url_anahtari)
from .kurallar import TARAMA_GENELI_KODLARI as TARAMA_GENELI
from .kurallar import hreflang_gecerli_mi
from .yazma import YolGuvenligiHatasi, ozet_hash
from .yz_oneri import (ALAN_SINIRI, PARAGRAF_GOREVI, YZHatasi, dogrula_jsonld, dogrula_metin,
                       istege_bagli_yer_tutuculari_at, json_onar, jsonld_gorevi, metin_gorevi, teklif_normallestir,
                       uzunluk_kirp, yeniden_deneme_gorevi)

KULLANICI_AJANI = "SEO-Denetim-Yonetici/1.0"
# ayni sayfada uretim sirasi: once karakter kodlamasi/viewport (head basina eklenir), sonra digerleri
ONCELIK = ["charset_yok", "viewport_yok", "viewport_sorunlu", "html_lang_yok", "title", "meta", "h1"]


class Atla(Exception):
    """Bu bulgu icin otomatik oneri uretilemedi; neden raporlanir."""


# ------------------------------------------------------------------ adres <-> dosya
def _goreli(url, temel_url):
    p, t = urlsplit(url), urlsplit(temel_url)
    if p.scheme not in ("http", "https") or p.netloc.lower() != t.netloc.lower():
        return None
    taban = (t.path or "/").rstrip("/")
    yol = unquote(p.path or "/")
    if yol != taban and not yol.startswith(taban + "/"):
        return None
    return yol[len(taban):].lstrip("/")


def dosya_yolu(url, temel_url, dosyalar):
    """Adresin site kokundeki dosyasi (harf duyarli). Dosyaya karsilik gelmeyen adres icin None."""
    goreli = _goreli(url, temel_url)
    if goreli is None:
        return None
    adaylar = [goreli + "index.html"] if goreli == "" or goreli.endswith("/") else \
        [goreli, goreli + ".html", goreli + "/index.html"]
    return next((a for a in adaylar if a in dosyalar), None)


def dosyadan_url(dosya, temel_url):
    taban = temel_url.rstrip("/") + "/"
    if dosya == "index.html":
        return taban
    if dosya.endswith("/index.html"):
        return taban + dosya[:-len("index.html")]
    return taban + dosya


# ------------------------------------------------------------------ gorsel boyutu
def gorsel_boyutu(veri, ad=""):
    """(genislik, yukseklik) ya da None. PNG, GIF, JPEG, WebP ve SVG desteklenir."""
    try:
        if veri[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", veri[16:24])
        if veri[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", veri[6:10])
        if veri[:2] == b"\xff\xd8":
            i = 2
            while i < len(veri) - 9:
                if veri[i] != 0xFF:
                    i += 1
                    continue
                isaret = veri[i + 1]
                if isaret in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    y, g = struct.unpack(">HH", veri[i + 5:i + 9])
                    return g, y
                i += 2 + struct.unpack(">H", veri[i + 2:i + 4])[0]
        if veri[:4] == b"RIFF" and veri[8:12] == b"WEBP":
            if veri[12:16] == b"VP8X":
                return 1 + int.from_bytes(veri[24:27], "little"), 1 + int.from_bytes(veri[27:30], "little")
            if veri[12:16] == b"VP8 ":
                g, y = struct.unpack("<HH", veri[26:30])
                return g & 0x3FFF, y & 0x3FFF
        if ad.lower().endswith(".svg") or veri.lstrip()[:4] in (b"<svg", b"<?xm"):
            bas = veri[:2000].decode("utf-8", "replace")
            g = re.search(r'<svg[^>]*\swidth="(\d+(?:\.\d+)?)(?:px)?"', bas)
            y = re.search(r'<svg[^>]*\sheight="(\d+(?:\.\d+)?)(?:px)?"', bas)
            if g and y:
                return round(float(g.group(1))), round(float(y.group(1)))
            vb = re.search(r'viewBox="[\d.\s-]+?\s([\d.]+)\s([\d.]+)"', bas)
            if vb:
                return round(float(vb.group(1))), round(float(vb.group(2)))
    except (struct.error, ValueError, IndexError):
        return None
    return None


# ------------------------------------------------------------------ plan baglami
class Sayfa:
    def __init__(self, dosya, metin, url, kayit, ortak=frozenset()):
        self.dosya, self.metin, self.url, self.kayit = dosya, metin, url, kayit or {}
        self.ogeler = hk.tara(metin)
        self.d = extract(metin, ortak)
        html_ogesi = hk.ilk(self.ogeler, "html")
        self.dil = ((html_ogesi.nitelik("lang") if html_ogesi else None) or "").strip()

    def head(self):
        return hk.ilk(self.ogeler, "head")

    def main(self):
        return hk.ilk(self.ogeler, "main")


class Plan:
    def __init__(self, adaptor, temel_url, dil="tr", yz=None, gunluk=None, oturum=None, esik=None):
        self.adaptor, self.temel_url, self.dil, self.yz = adaptor, temel_url.rstrip("/") + "/", dil, yz
        self.esik = gv.ESIK if esik is None else esik
        self.yaz = gunluk or (lambda m: None)
        self.dosyalar = set(adaptor.listele())
        self.metinler, self.sayfalar = {}, {}
        self.ortak = frozenset()        # bircok sayfada aynen tekrarlanan bloklar (cikarma.ortak_bloklar)
        self.degisiklikler, self.elle, self.atlanan, self.ek_bulgular = [], [], [], []
        self.kaynak_metinleri = {}
        self.kaynak_hatalari = {}       # kaynak anahtari -> bilgi tabani okunamadiysa nedeni
        self.tekrar_alanlari = defaultdict(set)     # url anahtari -> baska sayfayla tekrarlandigi icin guvenilmeyen alanlar
        self.oturum = oturum or requests.Session()
        self.oturum.headers["User-Agent"] = KULLANICI_AJANI
        self._durum_onbellek = {}
        self.gorulen = set()

    # --- dosyalar
    def metin(self, dosya):
        if dosya not in self.metinler:
            self.metinler[dosya] = self.adaptor.oku(dosya).decode("utf-8")
        return self.metinler[dosya]

    def sayfa(self, dosya, url=None, kayit=None):
        if dosya not in self.sayfalar:
            self.sayfalar[dosya] = Sayfa(dosya, self.metin(dosya), url or dosyadan_url(dosya, self.temel_url), kayit,
                                         self.ortak)
        return self.sayfalar[dosya]

    def url_dosya(self, url):
        return dosya_yolu(url, self.temel_url, self.dosyalar)

    def durum_kodu(self, url):
        if url not in self._durum_onbellek:
            try:
                r = self.oturum.get(url, timeout=10, allow_redirects=True)
                self._durum_onbellek[url] = (r.status_code, r.url)
            except requests.RequestException:
                self._durum_onbellek[url] = (None, url)
        return self._durum_onbellek[url]

    # --- degisiklik kaydi
    def ekle(self, bulgu, dosya, parcalar, eski, yeni, gerekce, uretici, url=None, kategori=None, risk=None,
             duzenleme=None, kaynaklar=(), yer_tutucu=False, dogrulama=None, etki=None, guven=None,
             guven_nedenleri=None, deneme=1):
        metin = self.metin(dosya)
        parcalar = sorted(parcalar, key=lambda p: p[0])
        satir, sutun = hk.satir_sutun(metin, parcalar[0][0])
        kategori = kategori or kat.kategori(bulgu)
        risk = risk or kat.risk(bulgu)
        d = {"id": "D%03d" % (len(self.degisiklikler) + 1), "kategori": kategori, "risk": risk, "bulgu": bulgu,
             "bulgu_aciklamasi": kat.aciklama(bulgu), "url": url or dosyadan_url(dosya, self.temel_url),
             "dosya": dosya, "konum": {"satir": satir, "sutun": sutun}, "eski": eski, "yeni": yeni,
             "gerekce": gerekce, "kaynaklar": list(kaynaklar), "uretici": uretici,
             "etki": etki if etki is not None else (kat.ETKI.get(bulgu, "") if risk == "yuksek" else ""),
             "onay_turu": "toplu" if kategori == "kural" else "tekil",
             "parcalar": [{"bas": b, "son": s, "eski": metin[b:s], "yeni": y} for b, s, y in parcalar],
             "duzenleme": duzenleme, "yer_tutucu": bool(yer_tutucu),
             "dogrulama": dogrulama or {"gecti": True, "neden": ""}, "deneme": deneme}
        d["durum"] = "oneriliyor" if d["dogrulama"]["gecti"] else "gecersiz"
        kaynak = ((duzenleme or {}).get("dogrulama") or {}).get("kaynak")
        if self.kaynak_hatalari.get(kaynak):
            d["kaynak_hatasi"] = self.kaynak_hatalari[kaynak]
        gv.degerlendir(d, self.kaynak_metinleri.get(kaynak), guven, guven_nedenleri)
        if gv.otomatik_mi(d, self.esik):
            d["onay_turu"] = "otomatik"
        self.degisiklikler.append(d)
        return d

    def atla(self, bulgu, url, neden, kategori=None):
        anahtar = (bulgu, url, neden)
        if anahtar not in self.gorulen:
            self.gorulen.add(anahtar)
            self.atlanan.append({"bulgu": bulgu, "bulgu_aciklamasi": kat.aciklama(bulgu), "url": url,
                                 "kategori": kategori or kat.kategori(bulgu), "neden": neden})


# ------------------------------------------------------------------ yardimcilar
def _kacis(metin, nitelik=False):
    return html.escape(metin, quote=nitelik)


def _head_basi(s):
    """Yeni meta etiketlerinin eklenecegi yer: <head> acilis etiketinin hemen sonu."""
    h = s.head()
    if h is None:
        raise Atla("sayfada <head> yok")
    return h.bas_son


def _head_sonu(s):
    h = s.head()
    if h is None or h.kap_bas is None:
        raise Atla("sayfada kapanan bir <head> yok")
    return h.kap_bas


def _main_sonu(s):
    m = s.main()
    if m is None or m.kap_bas is None:
        raise Atla("sayfada <main> bölümü yok")
    return m.kap_bas


def _girinti_once(metin, konum):
    """Satir sonuna ekleme yapilacaksa yeni satir ile baslat."""
    return "\n" if konum > 0 and metin[konum - 1] != "\n" else ""


def _bag_hedefi(s, href):
    return urljoin(s.url, html.unescape(href or ""))


def _kanoniklar(s):
    return hk.bul(s.ogeler, "link", lambda o: "canonical" in (o.nitelik("rel") or "").lower().split())


def _href_bicimi(eski_href, yeni_url):
    """Yeni adresi eski bagla ayni bicimde yazar (koke gore ya da tam adres)."""
    p = urlsplit(yeni_url)
    if eski_href.startswith(("http://", "https://")):
        return yeni_url
    return p.path + ("?" + p.query if p.query else "")


TEKRAR_ALANLARI = {"title_tekrar": "title", "meta_tekrar": "meta_description"}


def _model_belgesi(p, s):
    """Sayfa bilgisi olarak guvenilen belge: baska sayfayla tekrarlanip yenisi istenen title/aciklama modele
    gitmez, dogrulama kaynagina ve kelime sozlugune girmez. s.d degismez."""
    atilan = p.tekrar_alanlari.get(url_anahtari(s.url))
    if not atilan:
        return s.d
    d = {**s.d, **dict.fromkeys(atilan)}
    d["kelime_kokleri"] = s.d["govde_kokleri"] | kokler(" ".join([
        d.get("title") or "", d.get("meta_description") or "", " ".join(d.get("h1") or []), d.get("site_adi") or ""]))
    return d


def _sayfa_metni(d, sinir=1500):
    return " ".join(filter(None, [d.get("title"), d.get("meta_description"), " ".join(d.get("h1") or []),
                                  (d.get("icerik_ozeti") or d.get("text_sample") or "")[:sinir]]))


def _sayfa_verisi(s, d, ek=None):
    veri = {"site_adi": d.get("site_adi"), "adres": s.url, "title": d.get("title"),
            "meta_description": d.get("meta_description"), "h1": d.get("h1"), "h2": (d.get("h2") or [])[:8],
            "icerik_ozeti": (d.get("icerik_ozeti") or d.get("text_sample") or "")[:1200]}
    veri.update(ek or {})
    return veri


def _ilgili_sayfalar(p, s, n=3):
    """Ince icerigi genisletirken kullanilacak, sitede konusu en yakin sayfalarin ozetleri."""
    kendi = set(s.d.get("kelime_kokleri") or ())
    adaylar = []
    for dosya in sorted(p.dosyalar):
        if not dosya.endswith(".html") or dosya == s.dosya:
            continue
        try:
            diger = p.sayfa(dosya)
        except (UnicodeDecodeError, YolGuvenligiHatasi):
            continue
        ortak = len(kendi & set(diger.d.get("kelime_kokleri") or ()))
        if (diger.d.get("icerik_kelime_sayisi") or 0) >= 100:
            adaylar.append((ortak, dosya, diger))
    adaylar.sort(key=lambda x: (-x[0], x[1]))
    return [{"adres": d.url, "baslik": d.d.get("title"), "ozet": (d.d.get("icerik_ozeti") or "")[:700]}
            for _, _, d in adaylar[:n]]


# ------------------------------------------------------------------ Kural çözer
def kural_charset(p, s, b):
    if re.search(r"<meta[^>]+charset=", s.metin, re.I):
        raise Atla("sayfada zaten charset bildirimi var")
    konum = _head_basi(s)
    p.ekle("charset_yok", s.dosya, [(konum, konum, '\n<meta charset="utf-8">')], "(yok)", '<meta charset="utf-8">',
           "Karakter kodlaması bildirimi <head>'in başında olmalı; sunucu başlığı değişse de Türkçe karakterler "
           "doğru görünür.", "kural", url=s.url)


def kural_viewport(p, s, b):
    if b["sorun"] == "viewport_sorunlu":
        v = hk.ilk(s.ogeler, "meta", lambda o: (o.nitelik("name") or "").lower() == "viewport")
        if v is None:
            raise Atla("viewport etiketi bulunamadı")
        n = hk.nitelik_konumlari(v).get("content")
        if not n:
            raise Atla("viewport etiketinde content yok")
        yeni = "width=device-width, initial-scale=1"
        p.ekle("viewport_sorunlu", s.dosya, [(n[2], n[3], yeni)], n[4], yeni,
               "Yakınlaştırmayı engelleyen ya da sabit genişlik veren viewport ayarı standart değere çevrildi.",
               "kural", url=s.url)
        return
    if re.search(r'<meta[^>]+name=["\']viewport', s.metin, re.I):
        raise Atla("sayfada zaten viewport var")
    charset = hk.ilk(s.ogeler, "meta", lambda o: o.nitelik("charset") is not None)
    konum = charset.bas_son if charset is not None else _head_basi(s)     # charset bildirimi ilk kalir
    etiket = '<meta name="viewport" content="width=device-width, initial-scale=1">'
    p.ekle("viewport_yok", s.dosya, [(konum, konum, "\n" + etiket)], "(yok)", etiket,
           "Mobil cihazlarda sayfanın ekran genişliğine uyması için viewport gerekir.", "kural", url=s.url)


def kural_lang(p, s, b):
    h = hk.ilk(s.ogeler, "html")
    if h is None:
        raise Atla("sayfada <html> etiketi yok")
    if h.nitelik("lang"):
        raise Atla("lang zaten var")
    konum = hk.nitelik_ekleme_konumu(h)
    p.ekle("html_lang_yok", s.dosya, [(konum, konum, f' lang="{p.dil}"')], h.ham, h.ham[:-1] + f' lang="{p.dil}">',
           "Sayfanın dili arama motorlarına ve ekran okuyuculara bildirilir.", "kural", url=s.url)


def kural_h1(p, s, b):
    h1ler = [o for o in hk.bul(s.ogeler, "h1") if re.sub(r"<[^>]+>", "", hk.ic_metin(s.metin, o)).strip()]
    if len(h1ler) < 2:
        raise Atla("birden fazla metinli H1 bulunamadı")
    parcalar = [(a, z, "h2") for o in h1ler[1:] for a, z in hk.etiket_adi_konumlari(o)]
    eski = " | ".join(s.metin[o.bas:o.kap_son] for o in h1ler[1:])
    p.ekle("h1_birden_fazla", s.dosya, parcalar, eski, eski.replace("<h1", "<h2").replace("</h1", "</h2"),
           "İlk H1 korunur, sonraki ana başlıklar H2 yapılır; görünür metin değişmez.", "kural", url=s.url)


def _baglar_hedefe(p, s, hedef_url):
    return [o for o in hk.bul(s.ogeler, "a", lambda o: o.nitelik("href"))
            if url_anahtari(_bag_hedefi(s, o.nitelik("href"))) == url_anahtari(hedef_url)]


def kural_kirik_link(p, s, b):
    kiriklar = (s.kayit.get("baglanti_denetimi") or {}).get("kirik_ic") or []
    if not kiriklar:
        raise Atla("kırık bağlantı ayrıntısı yok")
    site_adresleri = {urlsplit(dosyadan_url(f, p.temel_url)).path.lower(): dosyadan_url(f, p.temel_url)
                      for f in p.dosyalar if f.endswith(".html")}
    for kirik in kiriklar:
        baglar = _baglar_hedefe(p, s, kirik)
        if not baglar:
            p.atla("kirik_ic_link", s.url, "kırık adrese giden bağlantı dosyada bulunamadı: " + kirik)
            continue
        dogru = site_adresleri.get(urlsplit(kirik).path.lower())
        for o in baglar:
            n = hk.nitelik_konumlari(o)["href"]
            if dogru and url_anahtari(dogru) != url_anahtari(kirik):
                yeni = _href_bicimi(n[4], dogru)
                p.ekle("kirik_ic_link", s.dosya, [(n[2], n[3], yeni)], n[4], yeni,
                       f"{n[4]} 404 veriyor; sitede yalnızca harf farkıyla eşleşen {urlsplit(dogru).path} sayfası var.",
                       "kural", url=s.url)
            elif o.kap_bas is not None:
                metin = re.sub(r"<[^>]+>", "", hk.ic_metin(s.metin, o)).strip()
                p.ekle("kirik_ic_link", s.dosya, [(o.bas, o.bas_son, ""), (o.kap_bas, o.kap_son, "")],
                       s.metin[o.bas:o.kap_son], metin,
                       f"{n[4]} 404 veriyor ve sitede karşılığı olan bir sayfa yok; bağlantı kaldırıldı, metin korundu.",
                       "kural", url=s.url)


def kural_link_yonlendirme(p, s, b):
    adresler = (s.kayit.get("baglanti_denetimi") or {}).get("yonlendirilen_ic") or []
    if not adresler:
        raise Atla("yönlendirilen bağlantı ayrıntısı yok")
    for adres in adresler:
        kod, son = p.durum_kodu(adres)
        if kod != 200 or url_anahtari(son) == url_anahtari(adres):
            p.atla("ic_link_yonlendirme", s.url, f"yönlendirmenin son adresi doğrulanamadı: {adres}")
            continue
        for o in _baglar_hedefe(p, s, adres):
            n = hk.nitelik_konumlari(o)["href"]
            yeni = _href_bicimi(n[4], son)
            p.ekle("ic_link_yonlendirme", s.dosya, [(n[2], n[3], yeni)], n[4], yeni,
                   f"{n[4]} yönlendirmeden geçerek {urlsplit(son).path} adresine gidiyor; bağlantı doğrudan son adrese verildi.",
                   "kural", url=s.url)


def _gorseller(s):
    return [o for o in hk.bul(s.ogeler, "img") if o.nitelik("src") and not o.nitelik("src").startswith("data:")]


def kural_gorsel_boyut(p, s, b):
    eklenen = 0
    for o in _gorseller(s):
        if o.nitelik("width") is not None and o.nitelik("height") is not None:
            continue
        dosya = p.url_dosya(urljoin(s.url, o.nitelik("src")))
        boyut = gorsel_boyutu(p.adaptor.oku(dosya), dosya) if dosya else None
        if not boyut:
            p.atla("gorsel_boyut_yok", s.url, "görsel boyutu okunamadı: " + o.nitelik("src"))
            continue
        ek = (f' width="{boyut[0]}"' if o.nitelik("width") is None else "") + \
             (f' height="{boyut[1]}"' if o.nitelik("height") is None else "")
        konum = hk.nitelik_ekleme_konumu(o)
        p.ekle("gorsel_boyut_yok", s.dosya, [(konum, konum, ek)], o.ham, o.ham[:konum - o.bas] + ek + o.ham[konum - o.bas:],
               f"Görselin gerçek boyutu ({boyut[0]}×{boyut[1]}) dosyasından okundu; tarayıcı yer ayırır, düzen kaymaz.",
               "kural", url=s.url)
        eklenen += 1
    if not eklenen:
        raise Atla("boyutu eklenecek görsel bulunamadı")


def kural_lazy(p, s, b):
    g = _gorseller(s)
    if b["sorun"] == "ilk_gorsel_lazy":
        if not g or (g[0].nitelik("loading") or "").lower() != "lazy":
            raise Atla("ilk görsel tembel yüklenmiyor")
        n = hk.nitelik_konumlari(g[0])["loading"]
        p.ekle("ilk_gorsel_lazy", s.dosya, [(n[0], n[1], "")], g[0].ham, g[0].ham.replace(s.metin[n[0]:n[1]], ""),
               "İlk ekrandaki ana görsel tembel yüklenirse LCP gecikir.", "kural", url=s.url)
        return
    for o in g[3:]:
        if o.nitelik("loading") is None:
            konum = hk.nitelik_ekleme_konumu(o)
            p.ekle("gorsel_lazy_yok", s.dosya, [(konum, konum, ' loading="lazy"')], o.ham,
                   o.ham[:konum - o.bas] + ' loading="lazy"' + o.ham[konum - o.bas:],
                   "İlk ekran dışındaki görsel kaydırılınca yüklenir.", "kural", url=s.url)


def _head_ekle(p, s, bulgu, etiketler, gerekce, uretici="kural", **k):
    konum = _head_sonu(s)
    eklenti = _girinti_once(s.metin, konum) + "\n".join(etiketler) + "\n"
    return p.ekle(bulgu, s.dosya, [(konum, konum, eklenti)], "(yok)", "\n".join(etiketler), gerekce, uretici,
                  url=s.url, **k)


def paylasim_gorselleri(s):
    """Paylasim gorseli olabilecek raster gorsellerin tam adresleri, sayfadaki sirayla."""
    return (urljoin(s.url, o.nitelik("src")) for o in _gorseller(s)
            if not o.nitelik("src").lower().endswith((".svg", ".ico", ".gif")))


def kural_og(p, s, b):
    if b["sorun"] == "twitter_card_yok":
        _head_ekle(p, s, "twitter_card_yok", ['<meta name="twitter:card" content="summary">'],
                   "Paylaşımlarda özet kartı gösterilir.")
        return
    etiketler = []
    if b["sorun"] == "og_etiketleri_yok":
        if s.d.get("title"):
            etiketler.append(f'<meta property="og:title" content="{_kacis(s.d["title"], True)}">')
        if s.d.get("meta_description"):
            etiketler.append(f'<meta property="og:description" content="{_kacis(s.d["meta_description"], True)}">')
        etiketler.append(f'<meta property="og:url" content="{_kacis(s.url, True)}">')
    gorsel = next(paylasim_gorselleri(s), None)
    if gorsel:
        etiketler.append(f'<meta property="og:image" content="{_kacis(gorsel, True)}">')
    elif b["sorun"] == "og_gorsel_yok":
        raise Atla("sayfada paylaşım görseli olabilecek bir raster görsel yok")
    _head_ekle(p, s, b["sorun"], etiketler, "Open Graph değerleri sayfanın mevcut title, meta ve görselinden türetildi.")


def kural_canonical_goreli(p, s, b):
    k = next(iter(_kanoniklar(s)), None)
    if k is None:
        raise Atla("canonical bulunamadı")
    n = hk.nitelik_konumlari(k)["href"]
    yeni = urljoin(s.url, n[4])
    p.ekle("canonical_goreli", s.dosya, [(n[2], n[3], yeni)], n[4], yeni, "Göreli canonical tam adrese çevrildi.",
           "kural", url=s.url)


def kural_ic_nofollow(p, s, b):
    for o in hk.bul(s.ogeler, "a", lambda o: "nofollow" in (o.nitelik("rel") or "").lower().split()):
        hedef = _bag_hedefi(s, o.nitelik("href"))
        if _goreli(hedef, p.temel_url) is None:
            continue
        n = hk.nitelik_konumlari(o)["rel"]
        kalan = " ".join(t for t in n[4].split() if t.lower() != "nofollow")
        parca = (n[2], n[3], kalan) if kalan else (n[0], n[1], "")
        p.ekle("ic_nofollow", s.dosya, [parca], s.metin[n[0]:n[1]], kalan or "(rel kaldırıldı)",
               "Site içi bağlantıda nofollow sayfalar arası değer aktarımını keser.", "kural", url=s.url)


def kural_defer(p, s, b):
    """<head> icinde async/defer olmadan yuklenen dis betiklere defer eklenir: indirme ayristirmayi
    durdurmaz, calisma sirasi korunur. Satir ici betikler bunlara bagliysa davranis degisebilir (dusuk guven)."""
    h = s.head()
    if h is None or h.kap_bas is None:
        raise Atla("sayfada kapanan bir <head> yok")
    betikler = [o for o in hk.bul(s.ogeler, "script", lambda o: o.nitelik("src"))
                if h.bas < o.bas < h.kap_bas and o.nitelik("async") is None and o.nitelik("defer") is None
                and (o.nitelik("type") or "text/javascript").strip().lower() in ("", "text/javascript", "application/javascript")]
    if not betikler:
        raise Atla("<head>'de engelleyen betik bulunamadı")
    for o in betikler:
        konum = hk.nitelik_ekleme_konumu(o)
        p.ekle("render_engelleyen_kaynak", s.dosya, [(konum, konum, " defer")], o.ham,
               o.ham[:konum - o.bas] + " defer" + o.ham[konum - o.bas:],
               "Betik HTML ayrıştırmasını durdurmadan indirilir ve sayfa ayrıştırıldıktan sonra sırasıyla çalışır.",
               "kural", url=s.url)


def kural_sitemap_yonlendirme(p, url, son_url):
    """Sitemap'te yonlendirilen adres: son adres zaten listeleniyorsa kayit cikarilir, degilse son adresle degistirilir."""
    if "sitemap.xml" not in p.dosyalar:
        raise Atla("sitede sitemap.xml yok")
    metin = p.metin("sitemap.xml")
    kayitlar = _sitemap_kayitlari(metin)
    kayit = next(((a, z, loc) for a, z, loc in kayitlar if url_anahtari(loc) == url_anahtari(url)), None)
    if kayit is None:
        raise Atla("adres sitemap.xml'de bulunamadı")
    if not p.url_dosya(son_url):
        raise Atla("yönlendirmenin son adresi sitede bir dosyaya karşılık gelmiyor")
    a, z, _ = kayit
    if any(url_anahtari(loc) == url_anahtari(son_url) for _, _, loc in kayitlar):
        sa, sz = _satir_araligi(metin, a, z)
        p.ekle("sitemap_yonlendirme", "sitemap.xml", [(sa, sz, "")], metin[sa:sz].rstrip("\n"), "(kayıt kaldırıldı)",
               f"{url} {son_url} adresine yönleniyor ve son adres sitemap'te zaten var; yinelenen kayıt kaldırıldı.",
               "kural", url=url)
        return
    loc = re.search(r"<loc>(.*?)</loc>", metin[a:z], re.S)
    la, lz = a + loc.start(1), a + loc.end(1)
    p.ekle("sitemap_yonlendirme", "sitemap.xml", [(la, lz, _kacis(son_url))], metin[la:lz], son_url,
           f"{url} {son_url} adresine yönleniyor; sitemap'te son adres listelendi.", "kural", url=url)


def kural_bos_baslik(p, s, b):
    for o in [x for x in s.ogeler if x.etiket in ("h2", "h3", "h4", "h5", "h6")]:
        if o.kap_bas is not None and not re.sub(r"<[^>]+>", "", hk.ic_metin(s.metin, o)).strip():
            p.ekle("bos_baslik", s.dosya, [(o.bas, o.kap_son, "")], s.metin[o.bas:o.kap_son], "(kaldırıldı)",
                   "Metni olmayan başlık etiketi belge yapısını bozar.", "kural", url=s.url)


# --- robots.txt ve sitemap.xml
def _satir_araligi(metin, bas, son):
    """[bas, son) araligini iceren satirlarin tamami (sondaki satir sonu dahil)."""
    a = metin.rfind("\n", 0, bas) + 1
    z = metin.find("\n", son)
    return a, (len(metin) if z == -1 else z + 1)


def kural_robots_sitemap(p, b, robots):
    metin = p.metin(robots)
    for m in re.finditer(r"(?im)^sitemap:\s*(\S+)\s*$", metin):
        adres = urljoin(p.temel_url, m.group(1))
        kod, _ = p.durum_kodu(adres)
        if kod is not None and kod < 400:
            continue
        a, z = _satir_araligi(metin, m.start(), m.end())
        p.ekle("sitemap_hatali_adres", robots, [(a, z, "")], metin[a:z].rstrip("\n"), "(satır kaldırıldı)",
               f"robots.txt'deki {m.group(1)} adresi {kod or 'erişilemez'} döndürüyor; diğer Sitemap satırları korunur.",
               "kural", url=urljoin(p.temel_url, "robots.txt"))


def kural_robots_bildir(p, b, robots):
    if "sitemap.xml" not in p.dosyalar:
        raise Atla("sitede sitemap.xml yok")
    metin = p.metin(robots)
    satir = "Sitemap: " + p.temel_url + "sitemap.xml"
    p.ekle("robots_sitemap_bildirilmemis", robots, [(len(metin), len(metin), _girinti_once(metin, len(metin)) + satir + "\n")],
           "(yok)", satir, "Sitemap'in yeri robots.txt'de bildirilir.", "kural", url=urljoin(p.temel_url, "robots.txt"))


def _sitemap_kayitlari(metin):
    return [(m.start(), m.end(), html.unescape(m.group(1).strip()))
            for m in re.finditer(r"<url>\s*<loc>(.*?)</loc>.*?</url>", metin, re.S)]


def kural_sitemap_ekle(p, url, kayit):
    if "sitemap.xml" not in p.dosyalar:
        raise Atla("sitede sitemap.xml yok")
    if urlsplit(url).query:
        raise Atla("parametreli adres sitemap'e eklenmez")
    dosya = p.url_dosya(url)
    if not dosya:
        raise Atla("adres sitede bir dosyaya karşılık gelmiyor (sunucu tarafında üretiliyor)")
    if (kayit.get("durum_kodu") or 200) >= 300 or kayit.get("hata_sayfasi"):
        raise Atla("sayfa başarılı (200) yanıt vermiyor")
    s = p.sayfa(dosya, url, kayit)
    if re.search(r'name=["\']robots["\'][^>]*noindex', s.metin, re.I):
        raise Atla("sayfa noindex; sitemap'e eklenmez")
    kanonik = next(iter(_kanoniklar(s)), None)
    if kanonik and url_anahtari(urljoin(url, kanonik.nitelik("href") or "")) != url_anahtari(url):
        raise Atla("sayfanın canonical'ı başka bir adresi gösteriyor")
    metin = p.metin("sitemap.xml")
    konum = metin.find("</urlset>")
    if konum == -1:
        raise Atla("sitemap.xml'de </urlset> bulunamadı")
    satir = f"  <url><loc>{_kacis(url)}</loc></url>"
    p.ekle("sayfa_sitemapte_yok", "sitemap.xml", [(konum, konum, satir + "\n")], "(yok)", satir,
           "Sayfa 200 dönüyor, noindex değil ve canonical'ı kendisini gösteriyor; sitemap'e eklendi.", "kural", url=url)


def kural_sitemap_cikar(p, url, kod):
    if "sitemap.xml" not in p.dosyalar:
        raise Atla("sitede sitemap.xml yok")
    metin = p.metin("sitemap.xml")
    for bas, son, loc in _sitemap_kayitlari(metin):
        if url_anahtari(loc) == url_anahtari(url):
            a, z = _satir_araligi(metin, bas, son)
            p.ekle("sitemap_olu_adres", "sitemap.xml", [(a, z, "")], metin[a:z].rstrip("\n"), "(kayıt kaldırıldı)",
                   f"Adres {kod} durum kodu döndürüyor; sitemap'te yalnızca erişilebilir sayfalar listelenmeli.",
                   "kural", url=url)
            return
    raise Atla("adres sitemap.xml'de bulunamadı")


# ------------------------------------------------------------------ YZ önerir: sezgisel (yapisal kararlar)
def yz_canonical(p, s, b, hedef=None, gerekce=None):
    kendi = dosyadan_url(s.dosya, p.temel_url)
    hedef = hedef or kendi
    kanoniklar = _kanoniklar(s)
    if not kanoniklar:
        etiket = f'<link rel="canonical" href="{_kacis(hedef, True)}">'
        _head_ekle(p, s, b["sorun"], [etiket], gerekce or "Sayfaya parametresiz, kendi adresini gösteren canonical eklendi.",
                   uretici="sezgisel", duzenleme=None)
        return
    if b["sorun"] == "canonical_coklu" and len(kanoniklar) > 1:
        parcalar = [(o.bas, o.bas_son, "") for o in kanoniklar[1:]]
        p.ekle(b["sorun"], s.dosya, parcalar, " | ".join(o.ham for o in kanoniklar[1:]), "(fazla canonical'lar kaldırıldı)",
               "İlk canonical korunur, diğerleri kaldırılır.", "sezgisel", url=s.url)
        return
    n = hk.nitelik_konumlari(kanoniklar[0]).get("href")
    if n is None:
        raise Atla("canonical etiketinde href yok")
    if url_anahtari(urljoin(s.url, n[4])) == url_anahtari(hedef):
        raise Atla("canonical zaten önerilen adresi gösteriyor")
    guven, nedenler = None, None
    if gerekce is None:
        eski_hedef = urljoin(s.url, n[4]) if n[4] else None
        kod, _ = p.durum_kodu(eski_hedef) if eski_hedef else (None, None)
        gerekce = (f"Canonical {n[4] or '(boş)'} adresini gösteriyor" +
                   (f" ve bu adres {kod} döndürüyor" if kod and kod >= 400 else "") +
                   "; sayfanın kendi özgün içeriği olduğu için canonical sayfanın kendi adresine çevrildi.")
        guven, nedenler = _kendine_canonical_guveni(p, s, eski_hedef, kod)
    p.ekle(b["sorun"], s.dosya, [(n[2], n[3], hedef)], n[4] or "(boş)", hedef, gerekce, "sezgisel", url=s.url,
           guven=guven, guven_nedenleri=nedenler)


def _kendine_canonical_guveni(p, s, eski_hedef, kod):
    """Canonical'i sayfanin kendisine cevirmek ne kadar guvenli? Eski hedef calismiyorsa ya da icerigi bu
    sayfadan acikca farkliysa sayfa asil sayfadir (yuksek guven); icerikler benzerse sayfa gercekten kopya
    olabilir ve canonical bilincli verilmistir (dusuk guven)."""
    if kod is None or kod >= 400 or not eski_hedef:
        return 0.92, []
    hedef_dosya = p.url_dosya(eski_hedef)
    if not hedef_dosya:
        return 0.7, ["canonical'ın gösterdiği sayfanın içeriği karşılaştırılamadı"]
    benzerlik = imza_benzerligi(s.d.get("icerik_imzasi") or [], p.sayfa(hedef_dosya).d.get("icerik_imzasi") or [])
    if benzerlik < 0.5:
        return 0.88, [f"canonical'ın gösterdiği sayfayla içerik benzerliği %{round(100 * benzerlik)}: bu sayfa asıl sayfa"]
    return 0.55, [f"canonical'ın gösterdiği sayfayla içerik benzerliği %{round(100 * benzerlik)}: sayfa kopya olabilir"]


def _robots_meta(s):
    return [o for o in hk.bul(s.ogeler, "meta", lambda o: (o.nitelik("name") or "").lower() in ("robots", "googlebot"))]


def yz_robots_meta(p, s, b):
    hedef_token = "noindex" if b["sorun"] == "noindex" else "nofollow"
    yenisi = "index" if hedef_token == "noindex" else "follow"
    for o in _robots_meta(s):
        n = hk.nitelik_konumlari(o).get("content")
        if not n:
            continue
        tokenler = [t.strip() for t in n[4].split(",") if t.strip()]
        if not any(t.lower() in (hedef_token, "none") for t in tokenler):
            continue
        yeni_t = []
        for t in tokenler:
            if t.lower() == hedef_token:
                yeni_t.append(yenisi)
            elif t.lower() == "none":
                yeni_t.append("nofollow" if hedef_token == "noindex" else "noindex")
            else:
                yeni_t.append(t)
        yeni = ", ".join(yeni_t)
        p.ekle(b["sorun"], s.dosya, [(n[2], n[3], yeni)], n[4], yeni,
               f"meta robots '{n[4]}' içeriyor; sayfa içerik olarak indekslenmesi beklenen bir sayfa "
               f"(sitemap'te ve site içinden bağlantılı). '{hedef_token}' yönergesi kaldırıldı.", "sezgisel", url=s.url)
        return
    raise Atla(hedef_token + " meta etiketinde değil (X-Robots-Tag sunucu başlığı olabilir; elle)")


def yz_meta_refresh(p, s, b):
    o = hk.ilk(s.ogeler, "meta", lambda o: (o.nitelik("http-equiv") or "").lower() == "refresh")
    if o is None:
        raise Atla("meta refresh HTML'de değil (Refresh sunucu başlığı olabilir; elle)")
    p.ekle("meta_refresh", s.dosya, [(o.bas, o.bas_son, "")], o.ham, "(kaldırıldı)",
           "Meta refresh kaldırılır; kalıcı taşıma gerekiyorsa sunucuda 301 tanımlanmalıdır.", "sezgisel", url=s.url)


def _hreflanglar(s):
    return hk.bul(s.ogeler, "link", lambda o: "alternate" in (o.nitelik("rel") or "").lower().split()
                  and o.nitelik("hreflang") is not None)


def yz_hreflang(p, s, b):
    kod = b["sorun"]
    linkler = _hreflanglar(s)
    kendi = dosyadan_url(s.dosya, p.temel_url)
    if kod == "hreflang_gecersiz":
        for o in linkler:
            deger = o.nitelik("hreflang")
            if hreflang_gecerli_mi(deger):
                continue
            parcalar = deger.split("-")
            yeni = (parcalar[0].lower() + "-GB") if len(parcalar) == 2 and parcalar[1].upper() == "UK" else parcalar[0].lower()
            if not hreflang_gecerli_mi(yeni):
                p.atla(kod, s.url, "geçerli bir karşılık önerilemedi: " + deger)
                continue
            n = hk.nitelik_konumlari(o)["hreflang"]
            p.ekle(kod, s.dosya, [(n[2], n[3], yeni)], deger, yeni,
                   f"'{deger}' geçerli bir ISO dil-bölge kodu değil; doğru yazım '{yeni}'.", "sezgisel", url=s.url)
        return
    dil = s.dil or p.dil
    if kod == "hreflang_kendine_referans_yok":
        etiket = f'<link rel="alternate" hreflang="{_kacis(dil, True)}" href="{_kacis(kendi, True)}">'
        _head_ekle(p, s, kod, [etiket], f"hreflang kümesine sayfanın kendisi ({dil}) eklendi.", uretici="sezgisel")
        return
    if kod == "hreflang_x_default_yok":
        varsayilan = next((o.nitelik("href") for o in linkler if (o.nitelik("hreflang") or "").lower().startswith(p.dil)), None)
        if dil.lower().startswith(p.dil):
            varsayilan = kendi
        varsayilan = urljoin(s.url, varsayilan) if varsayilan else p.temel_url
        etiket = f'<link rel="alternate" hreflang="x-default" href="{_kacis(varsayilan, True)}">'
        _head_ekle(p, s, kod, [etiket], f"Dili eşleşmeyen kullanıcılar için x-default olarak {varsayilan} gösterildi "
                                        f"(sitenin varsayılan dili: {p.dil}).", uretici="sezgisel")


def yz_hreflang_donus(p, kayit, kayitlar_url):
    """A sayfasi B'yi hreflang ile gosteriyor ama B A'yi gostermiyor: B'ye A icin donus baglantisi eklenir."""
    a_url = kayit.get("site_url") or kayit.get("ad")
    a_dosya = p.url_dosya(a_url)
    if not a_dosya:
        raise Atla("sayfa sitede bir dosyaya karşılık gelmiyor")
    a = p.sayfa(a_dosya, a_url, kayit)
    a_dil = a.dil or p.dil
    for h in kayit.get("hreflang_baglantilari") or []:
        b_url = urljoin(a_url, h.get("href") or "")
        if url_anahtari(b_url) == url_anahtari(a_url):
            continue
        b_dosya = p.url_dosya(b_url)
        if not b_dosya:
            continue
        b = p.sayfa(b_dosya, b_url, kayitlar_url.get(url_anahtari(b_url)))
        if any(url_anahtari(urljoin(b_url, o.nitelik("href") or "")) == url_anahtari(a_url) for o in _hreflanglar(b)):
            continue
        etiket = f'<link rel="alternate" hreflang="{_kacis(a_dil, True)}" href="{_kacis(dosyadan_url(a_dosya, p.temel_url), True)}">'
        _head_ekle(p, b, "hreflang_donus_yok", [etiket],
                   f"{a_url} bu sayfayı hreflang ile gösteriyor; karşılıklılık için bu sayfaya {a_dil} sürümüne dönüş "
                   "bağlantısı eklendi.", uretici="sezgisel")


def yz_baglanti_ekle(p, hedef_url, kaynak_dosya, bulgu, gerekce, onek):
    hedef_dosya = p.url_dosya(hedef_url)
    if not hedef_dosya:
        raise Atla("adres sitede bir dosyaya karşılık gelmiyor")
    h = p.sayfa(hedef_dosya, hedef_url)
    metin = (h.d.get("h1") or [None])[0] or (h.d.get("title") or "").split("|")[0].strip()
    if not metin:
        raise Atla("hedef sayfanın başlığı yok; bağlantı metni üretilemedi")
    k = p.sayfa(kaynak_dosya)
    if _baglar_hedefe(p, k, hedef_url):
        raise Atla("kaynak sayfa zaten bu sayfaya bağlantı veriyor")
    konum = _main_sonu(k)
    yol = urlsplit(dosyadan_url(hedef_dosya, p.temel_url)).path
    parca = f'<p>{onek} <a href="{_kacis(yol, True)}">{_kacis(metin)}</a></p>'
    p.ekle(bulgu, kaynak_dosya, [(konum, konum, parca + "\n")], "(yok)", parca, gerekce, "sezgisel", url=hedef_url,
           duzenleme={"parca": 0, "onek": f'<p>{onek} <a href="{_kacis(yol, True)}">', "sonek": "</a></p>\n",
                      "kacis": "html", "alan": "baglanti_metni", "deger": metin})


def _hub_dosyasi(p, url):
    """Yetim sayfa icin bag verecek sayfa: ust klasorun dizin sayfasi, yoksa ana sayfa."""
    goreli = _goreli(url, p.temel_url) or ""
    parcalar = goreli.rstrip("/").split("/")[:-1]
    while parcalar:
        aday = "/".join(parcalar) + "/index.html"
        if aday in p.dosyalar:
            return aday
        parcalar.pop()
    return "index.html" if "index.html" in p.dosyalar else None


def _robots_engeli(p, url):
    """Robots nedeniyle atlanan sayfa icin robots.txt'deki tam eslesen Disallow satiri."""
    if "robots.txt" not in p.dosyalar:
        raise Atla("sitede robots.txt yok")
    metin = p.metin("robots.txt")
    yol = urlsplit(url).path
    for m in re.finditer(r"(?im)^disallow:\s*(\S+)\s*$", metin):
        if m.group(1) == yol:
            a, z = _satir_araligi(metin, m.start(), m.end())
            p.ekle("robots_sayfayi_engelliyor", "robots.txt", [(a, z, "")], metin[a:z].rstrip("\n"), "(satır kaldırıldı)",
                   f"{yol} sitemap'te listelenip site içinden bağlantı alırken robots.txt ile taramaya kapatılmış; "
                   "çelişki Disallow satırı kaldırılarak giderildi.", "sezgisel", url=url)
            return
    raise Atla("sayfayı engelleyen kural tek bir sayfaya ait değil (genel desen); elle gözden geçirin")


# ------------------------------------------------------------------ YZ önerir: model
def _model_yok(p):
    if p.yz is None:
        raise Atla("dil modeli seçilmedi; YZ önerisi üretilmedi")


def _kaynak_kaydet(p, anahtar, *metinler):
    p.kaynak_metinleri[anahtar] = " ".join(m for m in metinler if m)
    return anahtar


def _model_metni(p, s, alan, kodlar, gorev, ek_veri=None, kaynak_ek=""):
    """Modelden metin onerisi alir ve dogrular. Dogrulamadan gecmeyen oneri ret nedeniyle birlikte bir kez
    daha sorulur. (deger, cevap, kaynak, dogrulama, yer_tutucu, deneme) dondurur."""
    _model_yok(p)
    d, istek = _model_belgesi(p, s), gorev
    for deneme in (1, 2):
        try:
            cevap = p.yz.iste(istek, d, kodlar, _sayfa_verisi(s, d, ek_veri), dil=s.dil or p.dil)
        except YZHatasi as e:
            raise Atla("model önerisi alınamadı: " + str(e))
        deger = cevap["deger"] if isinstance(cevap["deger"], str) else json.dumps(cevap["deger"], ensure_ascii=False)
        deger = deger.strip().strip('"').strip()
        # bilgi tabani (SEO yonergeleri) sayfa bilgisi degildir: dogrulama kaynagina girmez, yalnizca
        # Turkce karakter denetimine sozluk olur
        kaynak = _kaynak_kaydet(p, f"{s.dosya}#{alan}", _sayfa_metni(d, 4000), kaynak_ek)
        p.kaynak_hatalari[kaynak] = cevap.get("kaynak_hatasi", "")
        dil_metni = cevap["kaynak_metni"]
        gecti, neden, yer = dogrula_metin(alan, deger, p.kaynak_metinleri[kaynak], s.dil or p.dil, d, dil_metni)
        if gecti or deneme == 2:
            break
        p.yaz(f"   öneri doğrulamadan geçmedi ({neden}); model nedeniyle birlikte yeniden soruluyor")
        istek = yeniden_deneme_gorevi(gorev, deger, neden)
    dogrulama = {"gecti": gecti, "neden": neden}
    kisa = uzunluk_kirp(alan, deger) if not gecti and "_uzunluk_" in neden and alan in ALAN_SINIRI else None
    if kisa:
        g2, n2, y2 = dogrula_metin(alan, kisa, p.kaynak_metinleri[kaynak], s.dil or p.dil, d, dil_metni)
        if g2:
            p.yaz(f"   öneri uzunluk sınırına kırpıldı: {kisa!r}")
            deger, yer, dogrulama = kisa, y2, {"gecti": True, "neden": "", "kirpildi": True}
    return deger, cevap, kaynak, dogrulama, yer, deneme


def yz_title(p, s, kodlar, digerleri=()):
    ek = ("Başlık şu sayfaların başlıklarından açıkça farklı olmalı: " + "; ".join(digerleri)) if digerleri else ""
    deger, cevap, kaynak, dog, yer, deneme = _model_metni(p, s, "title", kodlar, metin_gorevi("title", ek))
    t = hk.ilk(s.ogeler, "title")
    if t is not None and t.kap_bas is not None and (s.head() is None or t.bas < s.head().kap_bas):
        parca, eski = (t.bas_son, t.kap_bas, _kacis(deger)), hk.ic_metin(s.metin, t)
        duz = {"parca": 0, "onek": "", "sonek": "", "kacis": "html"}
    else:
        konum = _head_basi(s)
        parca, eski = (konum, konum, "\n<title>" + _kacis(deger) + "</title>"), "(yok)"
        duz = {"parca": 0, "onek": "\n<title>", "sonek": "</title>", "kacis": "html"}
    duz.update({"alan": "title", "dogrulama": {"tur": "metin", "kaynak": kaynak, "dil": s.dil or p.dil}, "deger": deger})
    p.ekle(kodlar[0], s.dosya, [parca], eski, deger, cevap["gerekce"], "model", url=s.url, duzenleme=duz,
           kaynaklar=cevap["kaynaklar"], yer_tutucu=yer, dogrulama=dog,
           deneme=deneme)


def yz_meta(p, s, kodlar, digerleri=()):
    ek = ("Açıklama şu sayfaların açıklamalarından açıkça farklı olmalı: " + "; ".join(digerleri)) if digerleri else ""
    deger, cevap, kaynak, dog, yer, deneme = _model_metni(p, s, "meta_description", kodlar, metin_gorevi("meta_description", ek))
    m = hk.ilk(s.ogeler, "meta", lambda o: (o.nitelik("name") or "").lower() == "description")
    if m is not None and "content" in hk.nitelik_konumlari(m):
        n = hk.nitelik_konumlari(m)["content"]
        parca, eski = (n[2], n[3], _kacis(deger, True)), n[4]
        duz = {"parca": 0, "onek": "", "sonek": "", "kacis": "nitelik"}
    else:
        t = hk.ilk(s.ogeler, "title")
        konum = t.kap_son if t is not None and t.kap_son else _head_basi(s)
        parca, eski = (konum, konum, '\n<meta name="description" content="' + _kacis(deger, True) + '">'), "(yok)"
        duz = {"parca": 0, "onek": '\n<meta name="description" content="', "sonek": '">', "kacis": "nitelik"}
    duz.update({"alan": "meta_description", "dogrulama": {"tur": "metin", "kaynak": kaynak, "dil": s.dil or p.dil},
                "deger": deger})
    p.ekle(kodlar[0], s.dosya, [parca], eski, deger, cevap["gerekce"], "model", url=s.url, duzenleme=duz,
           kaynaklar=cevap["kaynaklar"], yer_tutucu=yer, dogrulama=dog,
           deneme=deneme)


def yz_h1(p, s, kodlar, digerleri=()):
    m = s.main()
    if "h1_yok" in kodlar and m is not None:
        # sayfa basligi baska bir etiketle (ornegin <p class="sayfa-basligi">) yazilmissa H1'e cevrilir
        aday = next((o for o in s.ogeler if o.bas > m.bas and o.ust is m and o.kap_bas is not None), None)
        if aday is not None and re.search(r"ba[sş]l[iı][kğg]|title|heading", aday.nitelik("class") or "", re.I):
            metin = re.sub(r"<[^>]+>", "", hk.ic_metin(s.metin, aday)).strip()
            if metin:
                parcalar = [(a, z, "h1") for a, z in hk.etiket_adi_konumlari(aday)]
                eski = s.metin[aday.bas:aday.kap_son]
                yeni = metne_uygula(eski, [(a - aday.bas, z - aday.bas, y) for a, z, y in parcalar])
                p.ekle("h1_yok", s.dosya, parcalar, eski, yeni,
                       f"Sayfanın görünen başlığı ('{metin}') <{aday.etiket}> ile yazılmış; "
                       "aynı metin H1 olarak işaretlendi, yeni metin üretilmedi.", "sezgisel", url=s.url)
                return
    ek = ("Başlık şu sayfanın H1'inden farklı olmalı ve bu sayfanın amacını (bilgi/ürün) yansıtmalı: " +
          "; ".join(digerleri)) if digerleri else ""
    deger, cevap, kaynak, dog, yer, deneme = _model_metni(p, s, "h1", kodlar, metin_gorevi("h1", ek))
    h1 = next((o for o in hk.bul(s.ogeler, "h1") if o.kap_bas is not None), None)
    if h1 is not None:
        parca, eski = (h1.bas_son, h1.kap_bas, _kacis(deger)), hk.ic_metin(s.metin, h1)
        duz = {"parca": 0, "onek": "", "sonek": "", "kacis": "html"}
    else:
        if m is None:
            raise Atla("sayfada <main> yok; H1'in yeri belirlenemedi")
        konum = m.bas_son
        parca, eski = (konum, konum, "\n<h1>" + _kacis(deger) + "</h1>"), "(yok)"
        duz = {"parca": 0, "onek": "\n<h1>", "sonek": "</h1>", "kacis": "html"}
    duz.update({"alan": "h1", "dogrulama": {"tur": "metin", "kaynak": kaynak, "dil": s.dil or p.dil}, "deger": deger})
    p.ekle(kodlar[0], s.dosya, [parca], eski, deger, cevap["gerekce"], "model", url=s.url, duzenleme=duz,
           kaynaklar=cevap["kaynaklar"], yer_tutucu=yer, dogrulama=dog,
           deneme=deneme)


def _ust_etiketler(o):
    while o.ust is not None:
        o = o.ust
        yield o


def _alt_anahtari(alt):
    return tr_lower(" ".join((alt or "").split()))


def _kendi_metni(s, o, gorseller):
    """Yalnizca bu gorseli saran en yakin ogenin metni (altyazi, urun karti...). Metne ulasmadan
    baska bir gorseli de saran oge gelirse gorselin kendine ait metni yoktur."""
    for u in _ust_etiketler(o):
        if u.etiket in ("html", "body"):
            break
        if u.kap_bas is None:
            continue
        if any(g is not o and u.bas_son <= g.bas < u.kap_bas for g in gorseller):
            break
        ic = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1\s*>|<!--.*?-->|<[^>]+>", " ", hk.ic_metin(s.metin, u))
        metin = " ".join(html.unescape(ic).split())
        if metin:
            return metin[:300]
    return ""


def _tekrar_hedefleri(p, s):
    """Farkli dosyalarda ayni alt metni kullanilan gorsellerden, grubun her uyesinin kendine ait ve
    digerlerinde (ve ortak alt metninde) gecmeyen bir sozcuk tasiyan metni olanlar: [(oge, metin)].
    Model gorseli goremedigi icin boyle bir metin yoksa ayirt edici alt metni ancak uydurulabilir."""
    gorseller = [o for o in _gorseller(s) if all(u.etiket != "noscript" for u in _ust_etiketler(o))]
    gruplar = {}
    for o in gorseller:
        alt = o.nitelik("alt")
        if (alt or "").strip() and not anlamsiz_alt_mi(alt, o.nitelik("src")) and \
                all(u.etiket not in ("header", "nav", "footer") for u in _ust_etiketler(o)):
            gruplar.setdefault(_alt_anahtari(alt), {}).setdefault(gorsel_yolu(urljoin(s.url, o.nitelik("src"))), o)
    tekrarlar = [(alt, list(g.values())) for alt, g in gruplar.items() if len(g) > 1]
    if not tekrarlar:
        raise Atla("ham içerikte tekrarlanan alt metni yok; tema ya da eklenti basıyor olabilir")
    hedefler, belirsiz = [], 0
    for alt, ogeler in tekrarlar:
        metinler = [_kendi_metni(s, o, gorseller) for o in ogeler]
        # slayt sayaci, fiyat gibi sayilar ve cok kisa parcalar gorseli anlatmaz
        sozcukler = [{w for w in kelimeler(m) if len(w) >= 3 and not any(c.isdigit() for c in w)} for m in metinler]
        if all(sozcukler[i] - set(kelimeler(alt)).union(*sozcukler[:i], *sozcukler[i + 1:])
               for i in range(len(ogeler))):
            hedefler += zip(ogeler, metinler)
        else:
            belirsiz += 1
    if belirsiz:
        p.atla("alt_metni_tekrar", s.url, f"{belirsiz} grupta görsellerin kendine ait ayırt edici metni (altyazı ya da "
               "yakın metin) yok; model görseli görmediği için öneri üretilmedi")
    return hedefler


def yz_alt(p, s, b):
    """Eksik alt metnini ekler (img_alt_eksik), dosya adi/genel sozcuk olan alt metnini
    (alt_metni_anlamsiz) ya da baska gorsellerde tekrarlanan alt metnini (alt_metni_tekrar) degistirir."""
    _model_yok(p)
    kod = b["sorun"]
    kendi = {}
    if kod == "alt_metni_tekrar":
        kendi = dict(_tekrar_hedefleri(p, s))
        eksikler = sorted(kendi, key=lambda o: o.bas)
    elif kod == "alt_metni_anlamsiz":
        eksikler = [o for o in _gorseller(s) if anlamsiz_alt_mi(o.nitelik("alt"), o.nitelik("src"))]
        if not eksikler:
            raise Atla("anlamsız alt metinli görsel bulunamadı")
    else:
        eksikler = [o for o in _gorseller(s) if o.nitelik("alt") is None]
        if not eksikler:
            raise Atla("alt metni eksik görsel bulunamadı")
    kullanilan = {_alt_anahtari(o.nitelik("alt")) for o in _gorseller(s)}
    for o in eksikler:
        oncesi = re.sub(r"<[^>]+>", " ", s.metin[max(0, o.bas - 600):o.bas])
        sonrasi = re.sub(r"<[^>]+>", " ", s.metin[o.bas_son:o.bas_son + 400])
        baglam = " ".join((oncesi.split()[-40:] + ["[GÖRSEL]"] + sonrasi.split()[:30]))
        ek = {"gorsel_dosya_adi": Path(urlsplit(o.nitelik("src")).path).name, "gorsel_cevresindeki_metin": baglam}
        if kod != "img_alt_eksik":
            ek["mevcut_alt"] = o.nitelik("alt")
        talimat = "Yalnızca dosya adından ve görselin çevresindeki metinden anlaşılanı yaz."
        if kod == "alt_metni_anlamsiz":
            talimat += " Mevcut alt metni (dosya adı ya da genel sözcük) tekrar etme."
        elif kod == "alt_metni_tekrar":
            ek["gorselin_kendi_metni"] = baglam = kendi[o]
            del ek["gorsel_cevresindeki_metin"]       # komsu gorsellerin metni karismasin
            talimat = ("Mevcut alt metni başka görsellerde de kullanılmış. Bu görseli diğerlerinden ayıran bilgiyi "
                       "yalnızca gorselin_kendi_metni alanından al; renk, açı ya da görünüm tahmin etme.")
        try:
            deger, cevap, kaynak, dog, yer, deneme = _model_metni(
                p, s, "img_alt", [kod],
                metin_gorevi("img_alt", talimat),
                ek_veri=ek, kaynak_ek=baglam + " " + ek["gorsel_dosya_adi"].replace("-", " "))
        except Atla as e:
            p.atla(kod, s.url, str(e))
            continue
        if kod == "alt_metni_tekrar":
            if _alt_anahtari(deger) in kullanilan:
                p.atla(kod, s.url, "model ayırt edici bir alt metni üretemedi (sayfadaki başka bir alt metniyle aynı)")
                continue
            kullanilan.add(_alt_anahtari(deger))
        # ayni dosyada birden fazla gorselin dogrulama kaynagi birbirini ezmesin
        eski_kaynak, kaynak = kaynak, f"{kaynak}@{o.bas}"
        p.kaynak_metinleri[kaynak] = p.kaynak_metinleri.pop(eski_kaynak)
        p.kaynak_hatalari[kaynak] = p.kaynak_hatalari.pop(eski_kaynak, "")
        n = hk.nitelik_konumlari(o).get("alt") if kod != "img_alt_eksik" else None
        if n:
            # mevcut alt degeri tirnak icinde degistirilir; nitelik ve diger nitelikler yerinde kalir.
            # tirnaksiz yazilmis deger (alt=resim) tirnaga alinir
            tirnak = "" if s.metin[n[2] - 1:n[2]] in ('"', "'") else '"'
            parca = (n[2], n[3], tirnak + _kacis(deger, True) + tirnak)
            duz = {"parca": 0, "onek": tirnak, "sonek": tirnak, "kacis": "nitelik", "alan": "img_alt",
                   "dogrulama": {"tur": "metin", "kaynak": kaynak, "dil": s.dil or p.dil}, "deger": deger}
            eski = n[4]
        else:
            konum = hk.nitelik_ekleme_konumu(o)
            parca = (konum, konum, f' alt="{_kacis(deger, True)}"')
            duz = {"parca": 0, "onek": ' alt="', "sonek": '"', "kacis": "nitelik", "alan": "img_alt",
                   "dogrulama": {"tur": "metin", "kaynak": kaynak, "dil": s.dil or p.dil}, "deger": deger}
            eski = o.ham
        degisiyor = kod == "alt_metni_tekrar"
        d = p.ekle(kod, s.dosya, [parca], eski, deger,
                   cevap["gerekce"], "model", url=s.url, duzenleme=duz, kaynaklar=cevap["kaynaklar"], yer_tutucu=yer,
                   dogrulama=dog, deneme=deneme, risk="yuksek" if degisiyor else None,
                   etki="Anlamlı bir alt metni değiştirilir. Model görseli görmez; görsele bakarak onaylayın."
                   if degisiyor else None)
        if degisiyor:
            d["zorunlu_onay"] = d.get("zorunlu_onay") or "mevcut alt metni değişiyor; görsele bakılarak onaylanmalı"
            d["onay_turu"] = "tekil"


def paragraf_html(deger):
    return "".join("<p>" + _kacis(" ".join(par.split())) + "</p>\n" for par in re.split(r"\n\s*\n", deger.strip()) if par.strip())


def yz_paragraf(p, s, b):
    konum = _main_sonu(s)
    ilgili = _ilgili_sayfalar(p, s)
    ek = {"DIGER_SAYFALARDAN": ilgili}
    deger, cevap, kaynak, dog, yer, deneme = _model_metni(
        p, s, "paragraf", [b["sorun"]], PARAGRAF_GOREVI, ek_veri=ek,
        kaynak_ek=" ".join(x["ozet"] + " " + (x["baslik"] or "") for x in ilgili))
    duz = {"parca": 0, "onek": "", "sonek": "", "kacis": "paragraf", "alan": "paragraf",
           "dogrulama": {"tur": "metin", "kaynak": kaynak, "dil": s.dil or p.dil}, "deger": deger}
    p.ekle(b["sorun"], s.dosya, [(konum, konum, paragraf_html(deger))], "(yok)", deger, cevap["gerekce"], "model",
           url=s.url, duzenleme=duz, kaynaklar=cevap["kaynaklar"], yer_tutucu=yer, dogrulama=dog,
           deneme=deneme)


def _jsonld_bloklari(s):
    sonuc = []
    for o in hk.bul(s.ogeler, "script", lambda o: "ld+json" in (o.nitelik("type") or "").lower()):
        icerik = hk.ic_metin(s.metin, o)
        try:
            veri = json.loads(icerik)
        except json.JSONDecodeError:
            veri = None
        sonuc.append((o, icerik, veri))
    return sonuc


def kural_jsonld_onar(p, s, hedef):
    """Okunamayan JSON-LD blogunun sozdizimini (fazla virgul, yorum, akilli tirnak) deterministik onarir.
    Onarim gecerli bir schema.org nesnesi verirse kural degisikligi eklenir ve True doner."""
    o, icerik, _ = hedef
    nesne = json_onar(icerik)
    if not isinstance(nesne, (dict, list)) or "schema.org" not in json.dumps(nesne):
        return False
    deger = json.dumps(nesne, ensure_ascii=False, indent=2)
    p.ekle("yapisal_veri_gecersiz", s.dosya, [(o.bas_son, o.kap_bas, "\n" + deger + "\n")], icerik.strip(), deger,
           "JSON-LD bloğundaki sözdizimi hataları (fazla virgül, yorum) onarıldı; değerler değişmedi.", "kural",
           url=s.url, kategori="kural", risk="dusuk")
    return True


def _jsonld_hazirla(deger, tur):
    """Model cevabini nesneye cevirir; fiyat/para birimi yazimini standartlastirir ve isteğe bagli alanlardaki
    yer tutuculari cikarir. (nesne ya da ham deger, notlar)."""
    if isinstance(deger, str):
        try:
            deger = json.loads(deger)
        except json.JSONDecodeError:
            deger = json_onar(deger) or deger
    notlar = []
    if isinstance(deger, (dict, list)):
        notlar += teklif_normallestir(deger)
        notlar += ["yer tutuculu isteğe bağlı alan çıkarıldı: " + a for a in istege_bagli_yer_tutuculari_at(deger, tur)]
    return deger, notlar


def yz_jsonld(p, s, b):
    kod = b["sorun"]
    bloklar = _jsonld_bloklari(s)
    hedef, mevcut, tur = None, None, None
    if kod == "yapisal_veri_gecersiz":
        hedef = next((x for x in bloklar if x[2] is None), None)
        if hedef is None:
            raise Atla("geçersiz JSON-LD bloğu bulunamadı")
        if kural_jsonld_onar(p, s, hedef):
            return
        mevcut = hedef[1]
        m = re.search(r'"@type"\s*:\s*"([A-Za-z]+)"', mevcut)
        tur = m.group(1) if m else "WebPage"
    elif kod == "yapisal_veri_eksik_alan":
        from .cikarma import SCHEMA_ZORUNLU, URUN_EN_AZ_BIRI
        for x in bloklar:
            if isinstance(x[2], dict):
                t = str(x[2].get("@type"))
                eksik = [a for a in SCHEMA_ZORUNLU.get(t, ()) if not x[2].get(a)]
                if eksik or (t == "Product" and not any(x[2].get(a) for a in URUN_EN_AZ_BIRI)):
                    hedef, mevcut, tur = x, x[1], t
                    break
        if hedef is None:
            raise Atla("eksik alanlı JSON-LD bloğu bulunamadı")
    elif kod == "schema_kurum_turu_yok":
        tur = "Organization"
    else:
        tur = "WebPage"
    _model_yok(p)
    ek = {"MEVCUT_BLOK": mevcut} if mevcut else {}
    logo = next((urljoin(s.url, o.nitelik("src")) for o in _gorseller(s) if "logo" in (o.nitelik("src") or "").lower()), None)
    if logo:
        ek["logo_adresi"] = logo
    turler = ["Organization", "OnlineStore", "Store", "LocalBusiness", "Corporation"] if tur == "Organization" else [tur]
    gorev = istek = jsonld_gorevi(tur, mevcut)
    d = _model_belgesi(p, s)
    for deneme in (1, 2):
        try:
            cevap = p.yz.iste(istek, d, [kod], _sayfa_verisi(s, d, ek), dil=s.dil or p.dil)
        except YZHatasi as e:
            raise Atla("model önerisi alınamadı: " + str(e))
        kaynak = _kaynak_kaydet(p, f"{s.dosya}#jsonld", _sayfa_metni(d, 4000), mevcut or "", logo or "")
        p.kaynak_hatalari[kaynak] = cevap.get("kaynak_hatasi", "")
        ham, notlar = _jsonld_hazirla(cevap["deger"], tur)
        gecti, neden, yer, nesne = dogrula_jsonld(ham, turler, p.kaynak_metinleri[kaynak],
                                                 p.temel_url.rstrip("/"), s.dil or p.dil)
        if gecti or deneme == 2:
            break
        p.yaz(f"   JSON-LD önerisi doğrulamadan geçmedi ({neden}); model nedeniyle birlikte yeniden soruluyor")
        istek = yeniden_deneme_gorevi(gorev, ham, neden)
    if notlar:
        cevap["gerekce"] = (cevap["gerekce"] + " Standartlaştırma: " + "; ".join(notlar) + ".").strip()
    deger = json.dumps(nesne if nesne is not None else ham, ensure_ascii=False, indent=2)
    dogrulama = {"tur": "jsonld", "kaynak": kaynak, "turler": turler, "dil": s.dil or p.dil}
    if hedef is not None:
        o = hedef[0]
        parca, eski = (o.bas_son, o.kap_bas, "\n" + deger + "\n"), mevcut.strip()
        duz = {"parca": 0, "onek": "\n", "sonek": "\n", "kacis": "json", "alan": "jsonld", "dogrulama": dogrulama,
               "deger": deger}
    else:
        konum = _head_sonu(s)
        onek = '<script type="application/ld+json">\n'
        parca, eski = (konum, konum, onek + deger + "\n</script>\n"), "(yok)"
        duz = {"parca": 0, "onek": onek, "sonek": "\n</script>\n", "kacis": "json", "alan": "jsonld",
               "dogrulama": dogrulama, "deger": deger}
    p.ekle(kod, s.dosya, [parca], eski, deger, cevap["gerekce"], "model", url=s.url, duzenleme=duz,
           kaynaklar=cevap["kaynaklar"], yer_tutucu=yer, dogrulama={"gecti": gecti, "neden": neden}, deneme=deneme)


# --- SEO kural listesine gore eklenen duzelticiler
def kural_noopener(p, s, b):
    """target=_blank olan dis baglantilara rel="noopener" eklenir (mevcut rel degerine eklenir)."""
    for o in hk.bul(s.ogeler, "a", lambda o: (o.nitelik("target") or "").strip().lower() == "_blank"):
        hedef = _bag_hedefi(s, o.nitelik("href"))
        rel = (o.nitelik("rel") or "").lower().split()
        if not hedef.startswith(("http://", "https://")) or _goreli(hedef, p.temel_url) is not None or \
                {"noopener", "noreferrer"} & set(rel):
            continue
        if _isaretsiz_kullanici_baglantisi(p, s, o):
            continue                      # kural_kullanici_baglantisi ayni rel'e noopener'i da ekler
        _rel_ekle(p, s, o, ("noopener",), "blank_noopener_yok",
                  "Yeni sekmede açılan sayfa window.opener ile bu sayfaya erişemez (tabnabbing önlemi).")


def _rel_ekle(p, s, o, degerler, kod, gerekce):
    """Baglantinin rel niteligine degerleri ekler (mevcut rel korunur; nitelik yoksa eklenir)."""
    n = hk.nitelik_konumlari(o).get("rel")
    ek = " ".join(degerler)
    if n:
        yeni_rel = (n[4] + " " + ek).strip()
        parca, yeni = (n[2], n[3], yeni_rel), o.ham.replace(n[4], yeni_rel, 1) if n[4] else o.ham
    else:
        konum = hk.nitelik_ekleme_konumu(o)
        parca, yeni = (konum, konum, f' rel="{ek}"'), o.ham[:konum - o.bas] + f' rel="{ek}"' + o.ham[konum - o.bas:]
    p.ekle(kod, s.dosya, [parca], o.ham, yeni, gerekce, "kural", url=s.url)


def _kullanici_alaninda(o):
    """Oge (ya da bir atasi) sinif/kimligiyle yorum, forum gibi kullanici icerigi bolumunde mi."""
    t = o
    while t is not None:
        ipucu = (t.nitelik("class") or "") + " " + (t.nitelik("id") or "")
        if ipucu.strip() and KULLANICI_ALANI.search(ipucu):
            return True
        t = t.ust
    return False


def _isaretsiz_kullanici_baglantisi(p, s, o):
    hedef = _bag_hedefi(s, o.nitelik("href"))
    rel = set((o.nitelik("rel") or "").lower().split())
    return (hedef.startswith(("http://", "https://")) and _goreli(hedef, p.temel_url) is None and
            not {"nofollow", "ugc", "sponsored"} & rel and _kullanici_alaninda(o))


def kural_kullanici_baglantisi(p, s, b):
    """Yorum/forum gibi kullanici bolumlerindeki isaretsiz dis baglantilara rel="ugc nofollow" eklenir
    (SEO Baslangic Rehberi: kullanicilarin ekledigi baglantilar). Yeni sekmede aciliyorsa noopener da."""
    eklenen = 0
    for o in hk.bul(s.ogeler, "a", lambda o: o.nitelik("href")):
        if not _isaretsiz_kullanici_baglantisi(p, s, o):
            continue
        rel = set((o.nitelik("rel") or "").lower().split())
        ek = ["ugc", "nofollow"] + (["noopener"] if (o.nitelik("target") or "").strip().lower() == "_blank"
                                    and not {"noopener", "noreferrer"} & rel else [])
        _rel_ekle(p, s, o, ek, "kullanici_baglantisi_isaretsiz",
                  "Kullanıcıların eklediği bağlantı işaretlendi; site bu kaynaklarla ilişkilendirilmez.")
        eklenen += 1
    if not eklenen:
        raise Atla("kullanıcı bölümünde işaretsiz dış bağlantı bulunamadı")


SOSYAL_HOSTLAR = ("facebook.com", "instagram.com", "x.com", "twitter.com", "linkedin.com", "youtube.com",
                  "tiktok.com", "pinterest.com", "threads.net")
_KURUM_TURU = re.compile(r'"@type"\s*:\s*(\[[^\]]*\]|"[^"]*")')


def _kurum_ekleme_konumu(s):
    """Kurulus turlu JSON-LD nesnesinin "@type" ciftinden hemen sonraki konum ve eklenecek metnin bicimi.
    Alan bu noktaya eklenir; diger alanlar ve bicim degismez. (konum, virgul_once) ya da Atla."""
    from .kurallar import KURUM_SCHEMA_TURLERI
    for o, icerik, veri in _jsonld_bloklari(s):
        if veri is None:
            continue
        bas = o.bas_son
        for m in _KURUM_TURU.finditer(s.metin, bas, o.kap_bas):
            turler = set(re.findall(r'"([^"]+)"', m.group(1)))
            if turler & KURUM_SCHEMA_TURLERI:
                virgul = re.match(r"\s*,", s.metin[m.end():o.kap_bas])
                return (m.end() + virgul.end(), False) if virgul else (m.end(), True)
    raise Atla("kuruluş türlü JSON-LD nesnesi bulunamadı")


def _kurum_alani_ekle(p, s, kod, alan, deger, gerekce):
    konum, virgul_once = _kurum_ekleme_konumu(s)
    cift = json.dumps(alan) + ": " + json.dumps(deger, ensure_ascii=False)
    metin = (", " + cift) if virgul_once else (" " + cift + ",")
    p.ekle(kod, s.dosya, [(konum, konum, metin)], "(yok)", cift, gerekce, "kural", url=s.url)


def kural_kurum_logo(p, s, b):
    logo = next((urljoin(s.url, o.nitelik("src")) for o in _gorseller(s) if "logo" in (o.nitelik("src") or "").lower()), None)
    if not logo:
        raise Atla("sayfada adı 'logo' içeren bir görsel yok; logo adresi elle eklenmeli")
    _kurum_alani_ekle(p, s, "schema_kurum_logo_yok", "logo", logo,
                      "Logo adresi sayfadaki logo görselinden alındı; arama sonucundaki bilgi panelinde kullanılır.")


def kural_sosyal_profil(p, s, b):
    profiller = []
    for o in hk.bul(s.ogeler, "a", lambda o: o.nitelik("href")):
        adres = _bag_hedefi(s, o.nitelik("href"))
        host = (urlsplit(adres).hostname or "").lower().removeprefix("www.")
        if any(host == h or host.endswith("." + h) for h in SOSYAL_HOSTLAR) and urlsplit(adres).path.strip("/"):
            if adres not in profiller:
                profiller.append(adres)
    if not profiller:
        raise Atla("sayfada sosyal medya profiline bağlantı yok; sameAs elle eklenmeli")
    _kurum_alani_ekle(p, s, "schema_sosyal_profil_yok", "sameAs", profiller[:8],
                      "Profiller sayfanın kendi verdiği sosyal medya bağlantılarından alındı.")


def _sayfa_adi(sayfa):
    h1 = [h for h in sayfa.d.get("h1") or [] if h.strip()]
    ad = h1[0] if h1 else (sayfa.d.get("title") or "")
    return re.split(r"\s+[|–—-]\s+", ad)[0].strip() if not h1 else ad.strip()


def kural_breadcrumb(p, s, b):
    """Adres yolundan (Ana sayfa > ust dizin sayfalari > sayfa) BreadcrumbList; adlar ust sayfalarin
    H1'inden (yoksa title'in ilk parcasindan). Bir ust dizinin sayfasi yoksa uretilmez."""
    yol = [x for x in urlsplit(s.url).path.split("/") if x]
    if len(yol) < 2:
        raise Atla("sayfa ana dizinde; içerik haritası gerekmez")
    ogeler = [("Ana sayfa" if (s.dil or p.dil).lower().startswith("tr") else "Home", p.temel_url)]
    for i in range(1, len(yol)):
        adres = p.temel_url + "/".join(yol[:i]) + "/"
        dosya = p.url_dosya(adres)
        if not dosya:
            raise Atla(f"üst dizin sayfası ({adres}) sitede yok")
        ad = _sayfa_adi(p.sayfa(dosya, adres))
        if not ad:
            raise Atla(f"üst dizin sayfasının ({adres}) başlığı yok")
        ogeler.append((ad, adres))
    ad = _sayfa_adi(s)
    if not ad:
        raise Atla("sayfanın H1'i ya da title'ı yok")
    ogeler.append((ad, s.url))
    veri = {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i, "name": a, "item": u}
                                for i, (a, u) in enumerate(ogeler, 1)]}
    deger = json.dumps(veri, ensure_ascii=False, indent=2).replace("</", "<\\/")
    konum = _head_sonu(s)
    p.ekle("breadcrumb_yok", s.dosya, [(konum, konum, '<script type="application/ld+json">\n' + deger + "\n</script>\n")],
           "(yok)", deger, "İçerik haritası sayfanın adres yolundan ve üst sayfaların başlıklarından üretildi.",
           "kural", url=s.url)


def yz_robots_yonerge(p, b, robots):
    """Taninmayan robots.txt yonergesini en yakin taninan adla duzeltir (Dissallow -> Disallow)."""
    from .canli import ROBOTS_ALANLARI, robots_yonerge_hatalari
    metin = p.metin(robots)
    satirlar = metin.splitlines(keepends=True)
    bas = [0]
    for x in satirlar:
        bas.append(bas[-1] + len(x))
    uretildi = False
    for h in robots_yonerge_hatalari(metin):
        if not h["alan"]:
            p.atla("robots_bilinmeyen_yonerge", urljoin(p.temel_url, "robots.txt"),
                   f"{h['satir']}. satırda iki nokta yok: {h['metin']}")
            continue
        yakin = difflib.get_close_matches(h["alan"], ROBOTS_ALANLARI, n=1, cutoff=0.75)
        if not yakin:
            p.atla("robots_bilinmeyen_yonerge", urljoin(p.temel_url, "robots.txt"),
                   f"{h['satir']}. satırdaki '{h['alan']}' tanınan bir yönergeye benzemiyor")
            continue
        satir = satirlar[h["satir"] - 1]
        m = re.match(r"\s*([^:#]+?)\s*:", satir)
        dogru = "-".join(x.capitalize() for x in yakin[0].split("-"))
        # satirin tamami degisir: duzeltilen satir bir Disallow ise "taramayi kapatan" olarak onaya duser
        eski = satir.rstrip("\r\n")
        yeni = eski[:m.start(1)] + dogru + eski[m.end(1):]
        a = bas[h["satir"] - 1]
        p.ekle("robots_bilinmeyen_yonerge", robots, [(a, a + len(eski), yeni)], eski, yeni,
               f"'{m.group(1)}' robots.txt'de tanınmıyor ve yok sayılıyor; en yakın yönerge '{dogru}'.", "sezgisel",
               url=urljoin(p.temel_url, "robots.txt"))
        uretildi = True
    if not uretildi:
        raise Atla("düzeltilebilecek yönerge bulunamadı")


def yz_robots_kaynak(p, s, b):
    """Sayfanin robots.txt'ce engellenen CSS/JS dosyalari icin 'User-agent: *' grubuna Allow satiri eklenir."""
    from urllib.robotparser import RobotFileParser
    if "robots.txt" not in p.dosyalar:
        raise Atla("sitede robots.txt yok")
    metin = p.metin("robots.txt")
    ua = re.search(r"(?im)^\s*user-agent\s*:\s*\*\s*$\n?", metin)
    if not ua:
        raise Atla("robots.txt'de 'User-agent: *' grubu yok")
    rp = RobotFileParser()
    rp.parse(metin.splitlines())
    yollar = []
    kaynaklar = hk.bul(s.ogeler, "link", lambda o: "stylesheet" in (o.nitelik("rel") or "").lower()) + \
        hk.bul(s.ogeler, "script", lambda o: o.nitelik("src"))
    for o in kaynaklar:
        adres = _bag_hedefi(s, o.nitelik("src") or o.nitelik("href"))
        if _goreli(adres, p.temel_url) is None or rp.can_fetch("*", adres):
            continue
        yol = urlsplit(adres).path
        if ("robots_kaynak", yol) not in p.gorulen and yol not in yollar:
            yollar.append(yol)
    if not yollar:
        raise Atla("engellenen CSS/JS dosyası bulunamadı ya da başka bir sayfanın önerisinde")
    p.gorulen.update(("robots_kaynak", y) for y in yollar)
    sonu = "\r\n" if "\r\n" in metin else "\n"         # dosyanin kendi satir sonu korunur
    ek = "".join(f"Allow: {y}{sonu}" for y in yollar)
    p.ekle("robots_kaynak_engelliyor", "robots.txt", [(ua.end(), ua.end(), ek)], "(yok)", ek.strip(),
           "Sayfanın görüntülenmesi için gereken dosyalar arama motorlarınca indirilebilsin; yalnızca bu dosyalara "
           "izin verilir, diğer kurallar değişmez.", "sezgisel", url=urljoin(p.temel_url, "robots.txt"))


# ------------------------------------------------------------------ plan uretimi
SAYFA_URETICI = {
    "charset_yok": kural_charset, "viewport_yok": kural_viewport, "viewport_sorunlu": kural_viewport,
    "html_lang_yok": kural_lang, "h1_birden_fazla": kural_h1, "kirik_ic_link": kural_kirik_link,
    "ic_link_yonlendirme": kural_link_yonlendirme, "gorsel_boyut_yok": kural_gorsel_boyut,
    "gorsel_lazy_yok": kural_lazy, "ilk_gorsel_lazy": kural_lazy, "og_etiketleri_yok": kural_og,
    "og_gorsel_yok": kural_og, "twitter_card_yok": kural_og, "canonical_goreli": kural_canonical_goreli,
    "ic_nofollow": kural_ic_nofollow, "bos_baslik": kural_bos_baslik, "render_engelleyen_kaynak": kural_defer,
    "canonical_yok": yz_canonical, "canonical_capraz": yz_canonical, "canonical_bos": yz_canonical,
    "canonical_coklu": yz_canonical, "noindex": yz_robots_meta, "sayfa_nofollow": yz_robots_meta,
    "meta_refresh": yz_meta_refresh, "hreflang_gecersiz": yz_hreflang, "hreflang_x_default_yok": yz_hreflang,
    "hreflang_kendine_referans_yok": yz_hreflang, "img_alt_eksik": yz_alt, "icerik_az": yz_paragraf,
    "yapisal_veri_gecersiz": yz_jsonld, "yapisal_veri_eksik_alan": yz_jsonld, "yapisal_veri_yok": yz_jsonld,
    "schema_kurum_turu_yok": yz_jsonld,
    "canonical_kirik": yz_canonical, "blank_noopener_yok": kural_noopener,
    "schema_kurum_logo_yok": kural_kurum_logo, "schema_sosyal_profil_yok": kural_sosyal_profil,
    "breadcrumb_yok": kural_breadcrumb, "robots_kaynak_engelliyor": yz_robots_kaynak,
    "alt_metni_anlamsiz": yz_alt, "alt_metni_tekrar": yz_alt, "kullanici_baglantisi_isaretsiz": kural_kullanici_baglantisi,
}
TITLE_KODLARI = ("title_yok", "title_kisa", "title_uzun", "title_genis", "title_tek_kelime", "title_h1_uyumsuz", "title_icerikle_uyumsuz")
META_KODLARI = ("meta_description_yok", "meta_description_kisa", "meta_description_uzun")
H1_KODLARI = ("h1_yok",)
ATLAMA_NEDENI = {
    "noindex_sitemapte": "noindex önerisine bağlı: noindex kaldırılırsa çelişki de ortadan kalkar",
    "noindex_canonical_catismasi": "önce noindex ve canonical kararlarından birini verin; ilgili önerilere bakın",
    "js_yonlendirme": "yönlendirme bir betiğin içinde; betiği otomatik değiştirmek güvenli değil",
    "h1_bos": "metinsiz H1 çoğunlukla logo içerir; elle gözden geçirin",
}


def plan_uret(kayitlar, tarama_bulgulari, adaptor, temel_url, dil="tr", yz=None, gunluk=None, oturum=None, esik=None):
    """Bulgulardan degisiklik plani. Siteye yazmaz. Plan sozlugu dondurur. Her degisiklige guven puani
    yazilir; esigi (varsayilan guven.ESIK) gecenler onay_turu="otomatik" isaretlenir. Bu yalnizca otomatik
    uygulama acikken (ayarlar: oto_uygula, varsayilan kapali) onaysiz yazilir; kapaliyken yonetici.tara_ve_planla
    isareti kaldirir ve her degisiklik onay bekler."""
    p = Plan(adaptor, temel_url, dil, yz, gunluk, oturum, esik)
    p.ortak = ortak_bloklar(kayitlar)
    yaz = p.yaz
    kayitlar_url = {}
    for k in kayitlar:
        if not (k.get("hata") or k.get("atlandi")):
            kayitlar_url.setdefault(url_anahtari(k.get("site_url") or k.get("ad")), k)
    _tekrarlari_isaretle(p, kayitlar_url, tarama_bulgulari)
    # her dosya bir kez, adresi dosyasina yonlendirmesiz gelen kayitla islenir
    islenen, sayfa_kayitlari = set(), []
    for k in kayitlar:
        if k.get("hata"):
            continue
        url = k.get("site_url") or k.get("ad")
        if k.get("atlandi"):
            if "robots" in (k.get("atlandi") or ""):
                p.ek_bulgular.append({"sorun": "robots_sayfayi_engelliyor", "url": k["ad"]})
                try:
                    _robots_engeli(p, k["ad"])
                except Atla as e:
                    p.atla("robots_sayfayi_engelliyor", k["ad"], str(e))
            continue
        dosya = p.url_dosya(url)
        yonlendirme = url_anahtari(k.get("ad")) != url_anahtari(url)
        if dosya is None or dosya in islenen or yonlendirme or urlsplit(k.get("ad") or "").query:
            # dosyaya karsilik gelmeyen ya da ayni dosyanin baska adresi: yalnizca elle/site bulgulari raporlanir
            sayfa_kayitlari.append((k, None))
            continue
        islenen.add(dosya)
        sayfa_kayitlari.append((k, dosya))

    for k, dosya in sayfa_kayitlari:
        url = k.get("site_url") or k.get("ad")
        sorunlar = [b for b in k.get("sorunlar") or [] if b["sorun"] not in TARAMA_GENELI]
        if dosya is None:
            for b in sorunlar:
                if kat.kategori(b["sorun"]) == "elle":
                    _elle_ekle(p, b["sorun"], k.get("ad"))
                elif b.get("katman") == "sayfa":
                    p.atla(b["sorun"], k.get("ad"), "adres sitede ayrı bir dosyaya karşılık gelmiyor "
                                                    "(yönlendirme, parametreli adres ya da sunucu tarafında üretilen sayfa)")
            continue
        try:
            s = p.sayfa(dosya, url, k)
        except UnicodeDecodeError:
            p.atla("dosya", url, "dosya UTF-8 olarak okunamadı")
            continue
        yaz("Öneriler hazırlanıyor: " + url)
        kodlar = [b["sorun"] for b in sorunlar]
        # dosya duzeyindeki ek denetim: charset bildirimi (canli taramada da bulunduysa tekrar eklenmez)
        if not re.search(r"<meta[^>]+charset=", s.metin, re.I) and "charset_yok" not in kodlar:
            p.ek_bulgular.append({"sorun": "charset_yok", "url": url})
            sorunlar.insert(0, {"sorun": "charset_yok", "katman": "sayfa"})
        if "canonical_kirik" in kodlar and "canonical_capraz" in kodlar:
            sorunlar = [b for b in sorunlar if b["sorun"] != "canonical_capraz"]
            p.atla("canonical_capraz", url, "kırık canonical önerisiyle birlikte düzelir (canonical_kirik)")
        sira = {kod: i for i, kod in enumerate(ONCELIK)}
        sorunlar.sort(key=lambda b: sira.get(b["sorun"], len(ONCELIK)))
        model_alanlari = {"title": [c for c in kodlar if c in TITLE_KODLARI],
                          "meta": [c for c in kodlar if c in META_KODLARI],
                          "h1": [c for c in kodlar if c in H1_KODLARI]}
        for b in sorunlar:
            kod = b["sorun"]
            kategori = kat.kategori(kod)
            if kategori == "elle":
                _elle_ekle(p, kod, url, b.get("katman"))
                continue
            if kod in TITLE_KODLARI + META_KODLARI + H1_KODLARI:
                continue                              # alan basina tek oneri asagida uretilir
            if b.get("katman") == "site" and kod in ("sitemap_hatali_adres", "robots_sitemap_bildirilmemis",
                                                     "robots_bilinmeyen_yonerge"):
                if ("site", kod) in p.gorulen:
                    continue
                p.gorulen.add(("site", kod))
                try:
                    if "robots.txt" not in p.dosyalar:
                        raise Atla("sitede robots.txt yok")
                    {"sitemap_hatali_adres": kural_robots_sitemap, "robots_sitemap_bildirilmemis": kural_robots_bildir,
                     "robots_bilinmeyen_yonerge": yz_robots_yonerge}[kod](p, b, "robots.txt")
                except Atla as e:
                    p.atla(kod, url, str(e))
                continue
            if kod == "sayfa_sitemapte_yok":
                try:
                    kural_sitemap_ekle(p, url, k)
                except Atla as e:
                    p.atla(kod, url, str(e))
                continue
            uretici = SAYFA_URETICI.get(kod)
            if uretici is None:
                p.atla(kod, url, ATLAMA_NEDENI.get(kod, "bu bulgu türü için otomatik öneri üreticisi yok"))
                continue
            try:
                uretici(p, s, b)
            except Atla as e:
                p.atla(kod, url, str(e))
            except YolGuvenligiHatasi as e:
                p.atla(kod, url, "yol güvenliği: " + str(e))
        for alan, fonk in (("title", yz_title), ("meta", yz_meta), ("h1", yz_h1)):
            if model_alanlari[alan]:
                try:
                    fonk(p, s, model_alanlari[alan])
                except Atla as e:
                    for kod in model_alanlari[alan]:
                        p.atla(kod, url, str(e))

    _tarama_geneli(p, kayitlar, kayitlar_url, tarama_bulgulari)
    return {
        "hedef": {"adaptor": adaptor.tanim(), "temel_url": p.temel_url, "dil": dil},
        "zaman": time.strftime("%Y-%m-%d %H:%M:%S"),
        "esik": p.esik,
        "model": getattr(yz, "model", None),
        "dosya_hashleri": {d: ozet_hash(adaptor.oku(d)) for d in sorted({x["dosya"] for x in p.degisiklikler})},
        "degisiklikler": p.degisiklikler, "elle": p.elle, "atlanan": p.atlanan, "ek_bulgular": p.ek_bulgular,
        "kaynak_metinleri": p.kaynak_metinleri,
    }


# sitenin kokunde yazilabilir yonlendirme dosyasi: (dosya, satir bicimi). Sunucu tarafi yapilandirma
# (nginx, IIS, barindirma paneli) arac tarafindan yazilamaz; o durumda canonical onerilir.
YONLENDIRME_DOSYALARI = ((".htaccess", "Redirect 301 {kaynak} {hedef}"), ("_redirects", "{kaynak} {hedef} 301"))


def _yonlendirme_dosyasi(p):
    return next(((d, b) for d, b in YONLENDIRME_DOSYALARI if d in p.dosyalar), None)


def yz_yonlendirme(p, kod, kopya_url, asil_url, ilk_url):
    """Kopya adresi asil adrese 301 ile yonlendiren satiri sitenin yonlendirme dosyasina ekler."""
    dosya, bicim = _yonlendirme_dosyasi(p)
    kaynak, hedef = urlsplit(kopya_url).path or "/", urlsplit(asil_url).path or "/"
    if kaynak == hedef:
        raise Atla("kopya ve asıl adres aynı yolu gösteriyor")
    metin = p.metin(dosya)
    if re.search(r"(^|\s)" + re.escape(kaynak) + r"(\s|$)", metin):
        raise Atla(f"{dosya} içinde {kaynak} için zaten bir kural var")
    satir = bicim.format(kaynak=kaynak, hedef=hedef)
    sl = "\r\n" if "\r\n" in metin else "\n"                 # dosyanin kendi satir sonu korunur
    once = sl if metin and not metin.endswith(("\n", "\r")) else ""
    p.ekle(kod, dosya, [(len(metin), len(metin), once + satir + sl)], "(yok)", satir,
           f"Sayfa metni {ilk_url} ile aynı; kopya adres asıl adrese 301 ile yönlendirilir (Google SEO Başlangıç "
           "Rehberi: önce yönlendirme, yapılamıyorsa canonical). Kopya sayfa dizinden düşer; sayfayı "
           "özgünleştirmeyi planlıyorsanız reddedin.", "sezgisel", url=kopya_url,
           etki="Kopya adres 301 ile asıl adrese yönlendirilir; kopya sayfa dizinden düşer, ziyaretçiler asıl sayfaya gider.")


def _elle_ekle(p, kod, url, katman=None):
    for e in p.elle:
        if e["bulgu"] == kod:
            if url not in e["sayfalar"]:
                e["sayfalar"].append(url)
            return
    p.elle.append({"bulgu": kod, "bulgu_aciklamasi": kat.aciklama(kod), "katman": katman,
                   "duzeltme": kat.duzeltme_metni(kod), "sayfalar": [url]})


def _grup_dosyalari(p, sayfalar, kayitlar_url):
    """Tarama geneli bir grubun [(dosya, url)] listesi; ayni dosyanin farkli adresleri tek sayilir."""
    dosyalar = []
    for a in sayfalar:
        k = kayitlar_url.get(url_anahtari(a))
        url = (k or {}).get("site_url") or a
        dosya = p.url_dosya(url)
        if dosya and dosya not in [d for d, _ in dosyalar] and not urlsplit(a).query and \
                url_anahtari(url) == url_anahtari(a):
            dosyalar.append((dosya, url))
    return dosyalar


def _tekrarlari_isaretle(p, kayitlar_url, bulgular):
    """Yenisi istenecek tekrarli title/aciklamalari hicbir model cagrisindan once isaretler
    (grubun ilk sayfasi degerini korur)."""
    for g in bulgular or []:
        alan = TEKRAR_ALANLARI.get(g["sorun"])
        if alan:
            for _, url in _grup_dosyalari(p, g.get("sayfalar") or [], kayitlar_url)[1:]:
                p.tekrar_alanlari[url_anahtari(url)].add(alan)


def _tarama_geneli(p, kayitlar, kayitlar_url, bulgular):
    """Sayfalar arasi bulgular: tekrarlar, yetim/derin sayfalar, hreflang donusu."""
    for g in bulgular or []:
        kod = g["sorun"]
        sayfalar = g.get("sayfalar") or []
        if kod in ("title_tekrar", "meta_tekrar", "h1_tekrar", "icerik_tekrar", "icerik_benzer"):
            # grubun ilk sayfasi (tarama sirasiyla) korunur; ayni dosyanin farkli adresleri tek sayilir
            dosyalar = _grup_dosyalari(p, sayfalar, kayitlar_url)
            if len(dosyalar) < 2:
                for a in sayfalar:
                    p.atla(kod, a, "tekrar eden adresler aynı dosyaya ait (yönlendirme ya da parametre); "
                                   "canonical/yönlendirme önerilerine bakın")
                continue
            ilk_dosya, ilk_url = dosyalar[0]
            ilk_sayfa = p.sayfa(ilk_dosya, ilk_url)
            for dosya, url in dosyalar[1:]:
                s = p.sayfa(dosya, url, kayitlar_url.get(url_anahtari(url)))
                try:
                    if kod == "title_tekrar":
                        yz_title(p, s, ["title_tekrar"], [ilk_sayfa.d.get("title") or ""])
                    elif kod == "meta_tekrar":
                        yz_meta(p, s, ["meta_tekrar"], [ilk_sayfa.d.get("meta_description") or ""])
                    elif kod == "h1_tekrar":
                        yz_h1(p, s, ["h1_tekrar"], [" / ".join(ilk_sayfa.d.get("h1") or [])])
                    elif kod == "icerik_tekrar" and _yonlendirme_dosyasi(p):
                        # SEO Baslangic Rehberi: once tercih edilmeyen adresi asil adrese yonlendirmek;
                        # sitede yonlendirme dosyasi varsa 301 onerilir
                        yz_yonlendirme(p, kod, url, dosyadan_url(ilk_dosya, p.temel_url), ilk_url)
                    else:
                        yz_canonical(p, s, {"sorun": kod}, hedef=dosyadan_url(ilk_dosya, p.temel_url),
                                     gerekce=f"Sayfa metni {ilk_url} ile {'aynı' if kod == 'icerik_tekrar' else 'büyük ölçüde aynı'}; "
                                             "kopya sayfa canonical ile asıl sayfaya bağlandı. Sunucuda 301 yönlendirme "
                                             "kurabiliyorsanız onu tercih edin (Google SEO Başlangıç Rehberi); sayfayı "
                                             "özgünleştirmeyi planlıyorsanız reddedin.")
                except Atla as e:
                    p.atla(kod, url, str(e))
        elif kod in ("yetim_sayfa", "derin_sayfa"):
            for a in sayfalar:
                try:
                    if kod == "yetim_sayfa":
                        hub = _hub_dosyasi(p, a)
                        if not hub:
                            raise Atla("bağlantı verecek bir dizin sayfası bulunamadı")
                        yz_baglanti_ekle(p, a, hub, kod, "Sayfa sitemap'te olduğu halde hiçbir sayfadan bağlantı "
                                                          f"almıyor; üst dizin sayfasından ({hub}) bağlantı verildi.",
                                         "İlgili yazı:")
                    else:
                        if "index.html" not in p.dosyalar:
                            raise Atla("ana sayfa dosyası yok")
                        yz_baglanti_ekle(p, a, "index.html", kod, "Sayfa ana sayfadan 3'ten fazla tıklama uzakta; "
                                                                  "ana sayfadan doğrudan bağlantı verildi.",
                                         "Öne çıkan:")
                except Atla as e:
                    p.atla(kod, a, str(e))
        elif kod == "sitemap_olu_adres":
            for a in sayfalar:
                k = kayitlar_url.get(url_anahtari(a)) or next((x for x in kayitlar if x.get("ad") == a), {})
                try:
                    kural_sitemap_cikar(p, a, k.get("durum_kodu") or "erişilemiyor")
                except Atla as e:
                    p.atla(kod, a, str(e))
        elif kod == "hreflang_donus_yok":
            for a in sayfalar:
                k = kayitlar_url.get(url_anahtari(a))
                try:
                    if not k:
                        raise Atla("sayfanın tarama kaydı yok")
                    yz_hreflang_donus(p, k, kayitlar_url)
                except Atla as e:
                    p.atla(kod, a, str(e))
        elif kod == "sitemap_yonlendirme":
            son_adresler = {url_anahtari(k.get("ad")): k.get("site_url") for k in kayitlar if k.get("site_url")}
            for a in sayfalar:
                try:
                    son = son_adresler.get(url_anahtari(a))
                    if not son:
                        raise Atla("yönlendirmenin son adresi bilinmiyor")
                    kural_sitemap_yonlendirme(p, a, son)
                except Atla as e:
                    p.atla(kod, a, str(e))


# ------------------------------------------------------------------ onizleme
def metne_uygula(metin, parcalar):
    """Parcalari (bas, son, yeni) sondan basa uygular; konumlar ozgun metne goredir."""
    for bas, son, yeni in sorted(parcalar, key=lambda x: (-x[0], -x[1])):
        metin = metin[:bas] + yeni + metin[son:]
    return metin


def _parcalar(d):
    return [(x["bas"], x["son"], x["yeni"]) for x in d["parcalar"]]


def degisiklik_diff(d, metin, baglam=2):
    yeni = metne_uygula(metin, _parcalar(d))
    return "".join(difflib.unified_diff(metin.splitlines(keepends=True), yeni.splitlines(keepends=True),
                                        fromfile="a/" + d["dosya"], tofile="b/" + d["dosya"], n=baglam))


def onizleme_diff(plan, oku):
    """Kategoriye gore gruplu onizleme. oku(dosya) -> metin."""
    satirlar = []
    for kategori in ("kural", "yz"):
        grup = [d for d in plan["degisiklikler"] if d["kategori"] == kategori]
        satirlar.append("#" * 78 + f"\n# {kat.KATEGORI_ADI[kategori]} — {len(grup)} değişiklik\n" + "#" * 78 + "\n")
        for d in grup:
            uyari = " · YÜKSEK RİSK" if d["risk"] == "yuksek" else ""
            durum = "" if d["durum"] == "oneriliyor" else f" · UYGULANAMAZ ({d['dogrulama']['neden']})"
            yer = " · YER TUTUCU: değer doldurulmadan uygulanamaz" if d["yer_tutucu"] else ""
            onay = " · OTOMATİK" if d.get("onay_turu") == "otomatik" else " · ONAY GEREKİR" if d["durum"] == "oneriliyor" else ""
            satirlar.append(f"\n# {d['id']} [{kat.KATEGORI_ADI[d['kategori']]}{uyari}{durum}{yer} · güven "
                            f"{d.get('guven', 0):.2f}{onay}] {d['bulgu']} — {d['url']}\n# Gerekçe: {d['gerekce']}\n")
            for neden in ([d["zorunlu_onay"]] if d.get("zorunlu_onay") else []) + (d.get("guven_nedenleri") or []):
                satirlar.append(f"# Güven notu: {neden}\n")
            if d.get("etki"):
                satirlar.append(f"# Olası etki: {d['etki']}\n")
            if d.get("kaynaklar"):
                satirlar.append("# Kaynaklar: " + ", ".join(k["id"] for k in d["kaynaklar"]) + "\n")
            satirlar.append(degisiklik_diff(d, oku(d["dosya"])))
    return "".join(satirlar)


# ------------------------------------------------------------------ uygulama
def _deger_kacis(deger, kacis):
    if kacis == "html":
        return _kacis(deger)
    if kacis == "nitelik":
        return _kacis(deger, True)
    if kacis == "paragraf":
        return paragraf_html(deger)
    return deger


def duzenle(d, deger, plan):
    """Kullanicinin duzenledigi degeri dogrular ve parcayi yeniden kurar. (gecerli, neden)."""
    duz = d.get("duzenleme")
    if not duz:
        return False, "bu değişiklik düzenlenemez"
    dog = duz.get("dogrulama") or {}
    kaynak = plan.get("kaynak_metinleri", {}).get(dog.get("kaynak"), "")
    if duz["alan"] == "jsonld":
        gecti, neden, yer, nesne = dogrula_jsonld(deger, dog.get("turler"), kaynak,
                                                 plan["hedef"]["temel_url"].rstrip("/"), dog.get("dil", "tr"))
        if gecti:
            deger = json.dumps(nesne, ensure_ascii=False, indent=2)
    elif duz["alan"] == "baglanti_metni":
        gecti, neden, yer = dogrula_metin("baglanti_metni", deger, deger, dog.get("dil", "tr"))
    else:
        gecti, neden, yer = dogrula_metin(duz["alan"], deger, kaynak + " " + deger if dog.get("serbest") else kaynak,
                                          dog.get("dil", "tr"))
    if not gecti:
        return False, neden
    d["parcalar"][duz["parca"]]["yeni"] = duz["onek"] + _deger_kacis(deger, duz["kacis"]) + duz["sonek"]
    d["yeni"], d["yer_tutucu"], d["duzenlendi"] = deger, yer, True
    return True, ""


def _jsonld_sayilari(metin):
    gecerli = gecersiz = 0
    for icerik in re.findall(r"<script[^>]+ld\+json[^>]*>(.*?)</script>", metin, re.S | re.I):
        try:
            json.loads(icerik)
            gecerli += 1
        except json.JSONDecodeError:
            gecersiz += 1
    return gecerli, gecersiz


def gecerlilik_bozuluyor_mu(dosya, once, sonra):
    """Degisiklik belgeyi bozuyorsa neden, bozmuyorsa '' dondurur."""
    if dosya.endswith(".xml"):
        try:
            ET.fromstring(sonra.encode("utf-8"))
        except ET.ParseError as e:
            return "XML geçersiz hale geliyor: " + str(e)
        return ""
    if dosya.endswith((".html", ".htm")):
        if hk.yapi_hatalari(sonra) > hk.yapi_hatalari(once):
            return "HTML yapısı bozuluyor (kapanmamış ya da eşleşmeyen etiket)"
        g1, h1 = _jsonld_sayilari(once)
        g2, h2 = _jsonld_sayilari(sonra)
        if h2 > h1 or g2 < g1:
            return "JSON-LD bloğu geçersiz hale geliyor ya da geçerli bir blok kayboluyor"
    return ""


def onay_esigi(plan, kararlar=None):
    """Gecerli otomatik onay esigi: onaylarda verildiyse o, yoksa planin esigi."""
    e = (kararlar or {}).get("esik")
    return float(e) if e is not None else float(plan.get("esik", gv.ESIK))


ASAMALAR = ("otomatik", "onayli")


def toplu_onaylanabilir_mi(d):
    """Toplu onay (sorun grubu ya da 'kural duzeltmelerinin tumu') bu degisikligi kapsar mi? Her zaman onay
    isteyenler (zorunlu_onay), yer tutuculular ve yuksek riskliler yalnizca tek tek onaylanir."""
    return not (d.get("zorunlu_onay") or d.get("yer_tutucu") or d.get("risk") == "yuksek")


def onay_kaynagi(d, karar, kural_hepsi=False, oto=False):
    """Degisikligin onayi nereden geliyor: "kullanıcı" (tek tek), "toplu", "otomatik" ya da None (onay yok).
    karar: onaylar.json'daki {"karar", "toplu", ...} kaydi."""
    if karar.get("karar") == "onay":
        if not karar.get("toplu"):
            return "kullanıcı"
        return "toplu" if toplu_onaylanabilir_mi(d) else None
    if oto:
        return "otomatik"
    if kural_hepsi and d["kategori"] == "kural" and toplu_onaylanabilir_mi(d):
        return "toplu"
    return None


def kararlari_coz(plan, kararlar, asama="onayli"):
    """Her degisiklik icin bu asamada uygulanacak mi? Durum ve neden yazar. (onaylanan, geri_cekilen) dondurur.

    asama "otomatik": kullanici kararlari okunmaz; yalnizca guven esigini gecenler (guven.otomatik_mi).
    asama "onayli": yalnizca kullanicinin tek tek ya da toplu onayladiklari (guven esigi onay yerine gecmez;
    toplu onay toplu_onaylanabilir_mi olmayanlari kapsamaz). Onceki asamada
    uygulanmis bir degisiklik reddedilirse geri cekilir; degeri duzenlendiyse yeni degerle yeniden uygulanir."""
    kararlar = kararlar or {}
    esik = onay_esigi(plan, kararlar)
    if asama == "otomatik":
        kararlar = {}
    tek = kararlar.get("kararlar") or {}
    onaylanan, geri_cekilen = [], []
    for d in plan["degisiklikler"]:
        k = tek.get(d["id"]) or {}
        if d["durum"] == "uygulandi":
            if k.get("karar") == "ret":
                geri_cekilen.append(d)
            elif k.get("deger") is not None and k.get("deger") != d.get("yeni"):
                gecti, neden = duzenle(d, k["deger"], plan)
                if gecti:
                    onaylanan.append(d)
                else:
                    d["durum_nedeni"] = "düzenlenen değer doğrulamadan geçmedi, önceki değer yerinde kaldı: " + neden
            continue
        if d["durum"] == "gecersiz":
            d["durum_nedeni"] = "doğrulamadan geçmedi: " + d["dogrulama"]["neden"]
            continue
        if k.get("karar") == "ret":
            d["durum"], d["durum_nedeni"] = "reddedildi", "kullanıcı reddetti"
            continue
        # otomatik asamada yalnizca esigi gecenler; onayli asamada esik onay yerine gecmez, her degisiklik
        # kullanicinin tek tek ya da toplu onayini ister
        oto = asama == "otomatik" and "guven" in d and gv.otomatik_mi(d, esik)
        d["onay_kaynagi"] = onay_kaynagi(d, k, kararlar.get("kural_hepsi"), oto)
        if not d["onay_kaynagi"]:
            d["durum"] = "onay_bekliyor"
            d["durum_nedeni"] = ("toplu onay bu öneriyi kapsamaz, tek tek onaylanmalı: "
                                 + (d.get("zorunlu_onay") or ("yer tutucu var" if d.get("yer_tutucu") else "yüksek risk"))
                                 if k.get("karar") == "onay" else
                                 (d.get("zorunlu_onay") or
                                  (f"güven {d['guven']:.2f} eşiğin ({esik:.2f}) altında"
                                   if asama == "otomatik" and "guven" in d else "") or
                                  "kullanıcı onayı bekliyor") + "; onay verilmedi, uygulanmadı")
            continue
        if d["risk"] == "yuksek" and not k.get("risk_onay") and not oto:
            d["durum"], d["durum_nedeni"] = "onay_bekliyor", "yüksek riskli öneri için ayrıca risk onayı verilmedi"
            continue
        if k.get("deger") is not None and k.get("deger") != d.get("yeni"):
            gecti, neden = duzenle(d, k["deger"], plan)
            if not gecti:
                d["durum"], d["durum_nedeni"] = "basarisiz", "düzenlenen değer doğrulamadan geçmedi: " + neden
                continue
        elif d.get("uretici") == "model" and d.get("duzenleme"):
            # model ciktisi uygulama aninda guncel dogrulama kurallarindan yeniden gecer
            gecti, neden = duzenle(d, d["duzenleme"].get("deger", d.get("yeni")), plan)
            d.pop("duzenlendi", None)
            if not gecti:
                d["durum"], d["durum_nedeni"] = "basarisiz", "doğrulamadan geçmedi: " + neden
                continue
        if d.get("yer_tutucu"):
            d["durum"], d["durum_nedeni"] = "basarisiz", "[doğrulanmalı: …] yer tutucusu doldurulmadan uygulanamaz"
            continue
        onaylanan.append(d)
    return onaylanan, geri_cekilen


def _ozgun_icerik(plan, adaptor, dosya, yedek_klasoru):
    """Dosyanin plan anindaki icerigi ve simdiki icerigi: (ozgun, simdiki) bayt; hata nedeni ya da ''.
    Onceki bir asamada yazilan dosyanin ozgun hali yedekten okunur (konumlar ozgun metne goredir).
    Ilk yazmada da yedegin planla eslesmesi gerekir: yedege plandan sonraki bir duzenleme girdiyse geri
    alma, aracin hic yazmadigi o degeri siteye koyardi."""
    simdiki = adaptor.oku(dosya)
    guncel, plan_hash = plan.get("dosya_guncel") or {}, plan["dosya_hashleri"].get(dosya)
    if ozet_hash(simdiki) != guncel.get(dosya, plan_hash):
        return None, simdiki, ("dosya önceki uygulamadan sonra elle değişmiş" if dosya in guncel else
                               "dosya plandan sonra değişmiş") + "; öneriler eski içeriğe göre"
    yedek = Path(yedek_klasoru) / "dosyalar" / dosya
    if not yedek.is_file():
        return None, simdiki, "dosya yedekte yok; yedeği olmayan dosyaya yazılmaz"
    ozgun = yedek.read_bytes()
    if ozet_hash(ozgun) != plan_hash:
        return None, simdiki, "yedekteki özgün dosya planla eşleşmiyor"
    return ozgun, simdiki, ""


def _niyet_yaz(plan, dosya, hashler):
    """plan["dosya_yaziliyor"][dosya]: sonucu kesinlesmemis yazmalardan sitede kalmis olabilecek hash'ler.
    Liste bosalinca kayit, kayit kalmayinca anahtar silinir (geri alma icin "yok" = "belirsizlik yok")."""
    niyetler = plan.setdefault("dosya_yaziliyor", {})
    niyetler[dosya] = list(dict.fromkeys(hashler))
    if not hashler:
        del niyetler[dosya]
    if not niyetler:
        del plan["dosya_yaziliyor"]


def uygula(plan, kararlar, adaptor, yedek_klasoru, gunluk_yolu, asama="onayli", ara_kayit=None):
    """Bu asamada onaylanan degisiklikleri uygular; ozet dondurur.

    Ilk yazmadan once sitenin tam yedegi alinir; sonraki asamalar ayni yedegi kullanir, boylece geri alma
    tum asamalari kapsar. Her dosya ozgun icerikten yeniden kurulur: onceki asamalarda uygulananlar
    (geri cekilenler haric) ve bu asamada onaylananlar birlikte, her biri belge gecerliligi denetlenerek.

    Surec her an sonlandirilabilir: her yazmadan once yazilacak hash plan["dosya_yaziliyor"]a eklenir ve
    sonuc kesinlesince silinir. ara_kayit(yazilacak) verilirse plani diske kaydetmek icin cagrilir: her
    yazmadan hemen once True, her dosyanin sonucu plana islendikten sonra False ile. Verdigi hata yazmayi
    durdurur."""
    ara_kayit = ara_kayit or (lambda yazilacak: None)
    hedef = plan["hedef"]["adaptor"]
    if adaptor.tanim() != hedef:
        raise YolGuvenligiHatasi("Plan başka bir hedef için üretilmiş: " + json.dumps(hedef, ensure_ascii=False))
    if asama not in ASAMALAR:
        raise ValueError("Bilinmeyen uygulama aşaması: " + str(asama))
    onaylanan, geri_cekilen = kararlari_coz(plan, kararlar, asama)
    gunluk = Path(gunluk_yolu)
    gunluk.parent.mkdir(parents=True, exist_ok=True)

    def kaydet(d, durum, neden="", **ek):
        d["durum"], d["durum_nedeni"] = durum, neden
        with gunluk.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"zaman": time.strftime("%Y-%m-%d %H:%M:%S"), "asama": asama, "id": d["id"],
                                "dosya": d["dosya"], "kategori": d["kategori"], "bulgu": d["bulgu"], "durum": durum,
                                "neden": neden, **ek}, ensure_ascii=False) + "\n")

    for d in plan["degisiklikler"]:
        if d not in onaylanan and d not in geri_cekilen and d["durum"] != "uygulandi":
            kaydet(d, d["durum"], d.get("durum_nedeni", ""))
    bos = {"yedek": None, "uygulanan": sum(1 for d in plan["degisiklikler"] if d["durum"] == "uygulandi"),
           "yeni_uygulanan": 0, "geri_cekilen": 0, "dosyalar": {}}
    if not onaylanan and not geri_cekilen:
        return bos
    yedek = Path(yedek_klasoru)
    if (yedek / "manifest.json").exists():         # onceki asamanin yedegi: sitenin uygulama oncesi hali
        bilgi = json.loads((yedek / "manifest.json").read_text(encoding="utf-8"))
        if bilgi.get("adaptor") != hedef:
            raise YolGuvenligiHatasi("Yedek başka bir hedef için oluşturulmuş.")
        manifest = bilgi["dosyalar"]
    else:
        manifest = adaptor.yedekle(yedek)          # yazmadan once tam yedek
    guncel = plan.setdefault("dosya_guncel", {})
    sirala = lambda ds: sorted(ds, key=lambda d: int(d["id"][1:]))
    dosyalar, yeni_uygulanan, cekilen = {}, 0, 0
    for dosya in sorted({d["dosya"] for d in onaylanan + geri_cekilen}):
        yeniler = sirala(d for d in onaylanan if d["dosya"] == dosya)
        cekilecek = [d for d in geri_cekilen if d["dosya"] == dosya]
        # onceki asamalarda uygulanip yerinde kalanlar; degeri duzenlenen yeniden (yeniler icinde) kurulur
        kalanlar = sirala(d for d in plan["degisiklikler"] if d["dosya"] == dosya and d["durum"] == "uygulandi"
                          and d not in cekilecek and d not in yeniler)
        try:
            ozgun_b, ham, hata = _ozgun_icerik(plan, adaptor, dosya, yedek)
            if not hata and manifest.get(dosya) != plan["dosya_hashleri"].get(dosya):
                hata = "yedek kaydı (manifest) planla eşleşmiyor"     # geri alma bu dosyayi geri yazamazdi
        except (OSError, YolGuvenligiHatasi) as e:
            ozgun_b, ham, hata = None, b"", "dosya okunamadı: " + str(e)
        if hata:
            for d in yeniler:
                if d["durum"] == "uygulandi":       # duzenlenen deger yazilamadi; onceki deger yerinde
                    d["durum_nedeni"] = hata
                else:
                    kaydet(d, "basarisiz", hata)
            for d in cekilecek:
                d["durum_nedeni"] = "geri çekilemedi: " + hata
            ara_kayit(False)
            continue
        ozgun = metin = ozgun_b.decode("utf-8")
        dolu = []                                     # uygulanmis parcalar: (bas, son, uzunluk farki), ozgun konumlarla
        for d in kalanlar + yeniler:
            parcalar = _parcalar(d)
            neden = ""
            if any(ozgun[a:b] != x["eski"] for (a, b, _), x in zip(parcalar, d["parcalar"])):
                neden = "değiştirilecek metin dosyada beklenen konumda değil"
            elif _cakisiyor(parcalar, [(a, b) for a, b, _ in dolu]):
                neden = "aynı bölgeyi değiştiren başka bir onaylı öneriyle çakışıyor"
            else:
                # parca konumlari ozgun metne goredir; daha once uygulanan parcalarin kaydirmasi eslenir
                esli = []
                for a, b, y in parcalar:
                    ea = _esle(a, dolu, bitis=False)
                    esli.append((ea, ea if a == b else _esle(b, dolu, bitis=True), y))   # ekleme: bas = son
                aday = metne_uygula(metin, esli)
                neden = gecerlilik_bozuluyor_mu(dosya, metin, aday)
            if neden:
                kaydet(d, "basarisiz", ("önceki aşamada uygulanmıştı, yeniden kurulamadı: " if d in kalanlar else "")
                       + neden)
                continue
            metin = aday
            dolu += [(a, b, len(y) - (b - a)) for a, b, y in parcalar]
            d["_uygulanacak"] = True
        uygulananlar = [d for d in yeniler if d.pop("_uygulanacak", False)]
        for d in kalanlar:
            d.pop("_uygulanacak", None)
        yeni = gercek = metin.encode("utf-8")
        if yeni != ham:
            onceki_niyet = (plan.get("dosya_yaziliyor") or {}).get(dosya) or []
            niyet = [*onceki_niyet, ozet_hash(yeni)]
            _niyet_yaz(plan, dosya, niyet)
            ara_kayit(True)
            try:
                yazilan = adaptor.yaz(dosya, yeni)
            except (OSError, YolGuvenligiHatasi) as e:
                if not getattr(e, "belirsiz", False):
                    _niyet_yaz(plan, dosya, onceki_niyet)      # bu yazmanin sitede kalmadigi kesin
                else:
                    _niyet_yaz(plan, dosya, [*niyet, *sorted(map(ozet_hash, getattr(e, "kalan_degerler", ())))])
                for d in uygulananlar:
                    kaydet(d, "basarisiz", "dosyaya yazılamadı: " + str(e))
                ara_kayit(False)
                continue
            # adaptor gercekte kaydedilen baytlari dondurduyse sonraki asama ve geri alma onlari esas alir
            gercek = yazilan if isinstance(yazilan, bytes) else yeni
            dosyalar[dosya] = {"once": ozet_hash(ham), "sonra": ozet_hash(gercek),
                               "diff": "".join(difflib.unified_diff(ham.decode("utf-8").splitlines(keepends=True),
                                                                    gercek.decode("utf-8").splitlines(keepends=True),
                                                                    fromfile="a/" + dosya, tofile="b/" + dosya, n=2))}
            _niyet_yaz(plan, dosya, onceki_niyet)      # onceki belirsiz yazmalar hala islenebilir
        guncel[dosya] = ozet_hash(gercek)
        for d in uygulananlar:
            d["asama"] = asama
            if "/kopru/" in dosya:
                d["kopru_kayitli_deger"] = gercek.decode("utf-8")
            kaydet(d, "uygulandi", "", once=ozet_hash(ham), sonra=ozet_hash(gercek))
        for d in cekilecek:
            d["geri_cekildi"] = asama
            d.pop("asama", None)
            kaydet(d, "reddedildi", "otomatik uygulanmıştı; kullanıcı reddetti, değişiklik geri çekildi",
                   once=ozet_hash(ham), sonra=ozet_hash(gercek))
        yeni_uygulanan += len(uygulananlar)
        cekilen += len(cekilecek)
        ara_kayit(False)
    return {"yedek": str(yedek), "yedek_dosya_sayisi": len(manifest),
            "uygulanan": sum(1 for d in plan["degisiklikler"] if d["durum"] == "uygulandi"),
            "yeni_uygulanan": yeni_uygulanan, "geri_cekilen": cekilen, "dosyalar": dosyalar}


def _esle(konum, dolu, bitis):
    """Ozgun metindeki konumun, uygulanmis parcalardan sonraki karsiligi. Ayni noktaya yapilan
    eklemeler: baslangic konumu onceki eklemenin arkasina, bitis konumu onune dusurulur."""
    kayma = 0
    for a, b, fark in dolu:
        if b < konum or (b == konum and (a < b or not bitis)):
            kayma += fark
    return konum + kayma


def _cakisiyor(parcalar, dolu):
    """Yeni parcalar daha once uygulanan bir aralikla kesisiyor mu? Ayni noktaya ekleme kesisme sayilmaz."""
    for a, b, _ in parcalar:
        for x, y in dolu:
            if a == b or x == y:                      # bos aralik (ekleme): yalnizca bir degisimin icine dusuyorsa
                if (a == b and x < a < y) or (x == y and a < x < b):
                    return True
                continue
            if a < y and x < b:
                return True
    return False
