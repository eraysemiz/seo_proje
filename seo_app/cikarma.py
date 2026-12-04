"""HTML'den SEO denetimi icin gerekli verilerin cikarilmasi."""
import copy
import hashlib
import json
import os
import re
import zlib
from collections import Counter
from urllib.parse import parse_qs, unquote, urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup

ALT_LIMIT = 12          # bir sayfada modelden en fazla kac gorsel icin alt metin istenir
IMZA_BOYUTU = 64        # icerik benzerligi icin saklanan en kucuk parmak izi sayisi (bottom-k MinHash)
ORTAK_BLOK_SAYFA = 5    # bir blok en az bu kadar sayfada aynen geciyorsa ortak sablon metni sayilir
ORTAK_BLOK_KARAKTER = 30  # daha kisa bloklar (ara baslik, tek sozcuk) imzalanmaz
_BLOK_ETIKETLERI = ["p", "li", "h2", "h3", "h4", "dt", "dd", "figcaption", "blockquote", "td", "th"]
# Jetpack paylasim, begeni ve gorsel gosterici kutulari: sayfanin metni degil, modele verilmez
_EKLENTI_KUTULARI = (".sharedaddy, .wp-block-jetpack-sharing-buttons, .wp-block-jetpack-like, #likes-other-gravatars, "
                     ".jp-carousel-overlay, .jp-carousel-info-extra, .jp-carousel-comments-wrapper")
SERP_GENISLIK = 580     # arama sonucunda kesilmeden gorunen yaklasik baslik genisligi (px, Arial 20 px)


def url_anahtari(u):
    """Karsilastirma icin adres: sema, 'www.' oneki ve sondaki '/' farklari yok sayilir."""
    p = urlparse(urldefrag(u or "")[0])
    host = (p.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    return host + (p.path.rstrip("/") or "") + ("?" + p.query if p.query else "")


def ayni_site(host_a, host_b):
    """www. oneki disinda ayni host mu (alt alan adlari ayri site sayilir)."""
    yalin = lambda h: (h or "").lower()[4:] if (h or "").lower().startswith("www.") else (h or "").lower()
    return yalin(host_a) == yalin(host_b)


def sayfa_basligi(soup):
    """Sayfanin <title> etiketi; satir ici <svg> icindeki <title> (simge aciklamasi) sayilmaz."""
    for t in soup.find_all("title"):
        if t.find_parent("svg") is None:
            return t
    return None


def meta_aciklama_etiketi(soup):
    """name="description" etiketini buyuk/kucuk harf farkini yok sayarak bulur."""
    return soup.find("meta", attrs={"name": re.compile(r"^\s*description\s*$", re.I)})


# Arial 20 px karakter genislikleri (yaklasik); Google masaustu sonuclarinda baslik bu yazi tipiyle
# yaklasik 580-600 px'te kesilir. Karakter sayisi "WWW" ile "iii" arasindaki farki goremez.
_DAR = set("ijlı.,;:!|'İI")
_ORTA_DAR = set("frt-()[]/ ")
_GENIS = set("mwMW%@")


def baslik_piksel(metin):
    toplam = 0.0
    for c in metin or "":
        if c in _DAR:
            toplam += 4.5
        elif c in _ORTA_DAR:
            toplam += 6.0
        elif c in _GENIS:
            toplam += 16.5
        elif c.isupper():
            toplam += 13.0
        else:
            toplam += 10.5
    return round(toplam)


def icerik_imzasi(metin):
    """5 kelimelik parcalarin (shingle) CRC32 ozetlerinden en kucuk IMZA_BOYUTU tanesi.
    Iki sayfanin imzasi karsilastirilarak icerik benzerligi (Jaccard) tahmin edilir."""
    k = kelimeler(metin)
    if len(k) < 5:
        return []
    ozetler = {zlib.crc32(" ".join(k[i:i + 5]).encode("utf-8")) for i in range(len(k) - 4)}
    return sorted(ozetler)[:IMZA_BOYUTU]


def imza_benzerligi(a, b):
    """Bottom-k MinHash ile Jaccard tahmini (0-1). Imzalardan biri bossa 0."""
    if not a or not b:
        return 0.0
    birlesim = sorted(set(a) | set(b))[:IMZA_BOYUTU]
    ortak = set(a) & set(b)
    return sum(1 for h in birlesim if h in ortak) / len(birlesim)


def tr_lower(x):
    return x.replace("İ", "i").replace("I", "ı").lower()


def kokler(metin):
    """Metindeki 5+ harfli kelimelerin ilk 5 harfi (Turkce ek farklarini yumusatir)."""
    return {w[:5] for w in re.findall(r"[a-zçğıöşüâîû0-9]+", tr_lower(metin)) if len(w) >= 5}


def kelimeler(metin):
    """Metni Turkce kucuk harfe cevirip kelimelere ayirir."""
    return re.findall(r"[a-zçğıöşüâîû0-9]+", tr_lower(metin))


# her sayfada bulunabilecek genel SEO/kurum sozcukleri (sadakat denetiminde sayilmaz)
GENEL_KOKLER = {"resmi", "sites", "anasa", "sayfa", "hizme", "bilgi", "haber", "duyur", "kurum", "hakkı"}


def gorseller(soup):
    """Sayfadaki gorseller, belge sirasiyla (noscript/script icindeki yedekler haric).
    Cikarma ve uygulama ayni listeyi kullanir; boylece gorsel sira numaralari eslesir."""
    return [i for i in soup.find_all("img") if i.find_parent(["noscript", "script"]) is None]


# alt metninin gorevini gormeyen degerler: dosya adi, kamera dosya adi kalibi ya da tek bir genel sozcuk
_GENEL_ALT = {"resim", "görsel", "gorsel", "foto", "fotoğraf", "fotograf", "image", "img", "picture", "photo",
              "pic", "görüntü", "goruntu", "banner", "untitled", "adsız", "adsiz"}
_DOSYA_ALT = re.compile(r"(\.(jpe?g|png|gif|webp|avif|svg|bmp)$)|(^(img|dsc|dscn|image|photo|foto|pic|screenshot)[\s_-]*\d+$)", re.I)


def anlamsiz_alt_mi(alt, src=""):
    """Alt metni dolu ama gorseli anlatmiyor mu (dosya adi ya da genel sozcuk). Bos alt="" dekoratif
    gorsel icin bilincli tercihtir, anlamsiz sayilmaz."""
    a = " ".join((alt or "").split())
    if not a:
        return False
    return tr_lower(a) in _GENEL_ALT or bool(_DOSYA_ALT.search(a)) or (bool(src) and a == dosya_adi(src))


def gercek_src(img):
    """Tembel yuklemede (lazy-load) src yer tutucudur; asil adres data-src'dedir."""
    return img.get("data-src") or img.get("data-lazy-src") or img.get("src", "")


def _baglam(img):
    """Gorselin etrafindaki metinsel ipuclari (model gorseli goremez)."""
    parca = []
    if img.get("srcset") and not img.get("data-src"):
        parca.append("srcset: " + dosya_adi(img["srcset"].split(",")[0].split()[0]))
    for k in ("title", "aria-label"):
        if img.get(k): parca.append(f"{k}: {img[k][:60]}")
    a = img.find_parent("a")
    if a:
        t = a.get_text(" ", strip=True)
        if t: parca.append("baglanti metni: " + t[:60])
        if a.get("href"): parca.append("baglanti: " + a["href"][:80])
    fig = img.find_parent("figure")
    if fig and fig.find("figcaption"):
        parca.append("aciklama: " + fig.find("figcaption").get_text(" ", strip=True)[:80])
    return "; ".join(parca)[:220]


# title icinde site adini sayfa adindan ayiran yaygin isaretler ("Sayfa | Site", "Site - Sayfa")
BASLIK_AYRACI = re.compile(r"\s+[|\-–—:·]\s+")


def site_adi_bul(soup, title, govde=""):
    """Sitenin adini sayfanin kendi verisinden bulur: og:site_name, application-name ya da
    title'in ayracla ayrilmis ilk/son parcasi. Bulunamazsa None (uydurulmaz)."""
    for ad in ("og:site_name", "application-name"):
        m = soup.find("meta", attrs={"property": ad}) or soup.find("meta", attrs={"name": ad})
        if m and m.get("content", "").strip():
            return m["content"].strip()[:80]
    # "Anasayfa", "Home" gibi genel sayfa adlari site adi olamaz. Kalan adaylardan sayfa metninde
    # (logo, alt bilgi, telif satiri) daha sik gecen secilir; esitlikte son parca, cunku marka
    # genellikle sonda yazilir ("Erkek Giyim Modelleri | AVVA")
    parcalar = [p.strip() for p in BASLIK_AYRACI.split(title or "") if p.strip()]
    if len(parcalar) >= 2:
        adaylar = [p for p in (parcalar[-1], parcalar[0]) if tr_lower(p) not in GENEL_SAYFA_ADLARI]
        if adaylar:
            return max(adaylar, key=lambda p: govde.count(tr_lower(p)))[:80]
    return None


GENEL_SAYFA_ADLARI = {"anasayfa", "ana sayfa", "home", "homepage", "hoş geldiniz", "hos geldiniz", "giriş", "index"}


def _baglanti_listelerini_ayikla(kok):
    """Metni neredeyse tamamen baglantilardan olusan listeleri (menu, kisayol, alt bilgi) cikarir.
    Yalnizca modele ve getirme sorgusuna giden ozet icin kullanilir; sadakat kokleri etkilenmez."""
    for liste in kok.find_all(["ul", "ol"]):
        metin = liste.get_text(" ", strip=True)
        bag = " ".join(a.get_text(" ", strip=True) for a in liste.find_all("a"))
        if metin and len(bag) >= 0.7 * len(metin):
            liste.decompose()


def dosya_adi(src):
    return os.path.basename(unquote(src.split("?")[0]))[:60]


PARCA_KELIME = 60        # sayfa getirme parcasinin kelime uzunlugu
PARCA_KAYMA = 45         # ardisik parcalar arasindaki kayma (15 kelime ortusme: cumle bolunse de baglam kalir)
PARCA_EN_FAZLA = 80      # cok uzun sayfalarda parca sayisi siniri (gomme istegi kucuk kalsin)


def icerik_parcalari(metin, kelime=PARCA_KELIME, kayma=PARCA_KAYMA, en_fazla=PARCA_EN_FAZLA):
    """Ana icerik metnini ortusen kelime pencerelerine boler (sayfa icerigi getirme icin)."""
    w = metin.split()
    if not w:
        return []
    son = max(len(w) - kelime, 0)
    baslar = list(range(0, son + 1, kayma))
    if baslar[-1] != son:
        baslar.append(son)
    return [" ".join(w[i:i + kelime]) for i in baslar][:en_fazla]


def _blok_imzasi(etiket):
    metin = " ".join(tr_lower(etiket.get_text(" ", strip=True)).split())
    return hashlib.sha1(metin.encode("utf-8")).hexdigest()[:16] if len(metin) >= ORTAK_BLOK_KARAKTER else None


def ortak_bloklar(kayitlar):
    """Tarama kayitlarinda en az ORTAK_BLOK_SAYFA farkli adreste gecen blok imzalari (yorum kutusu,
    paylasim dugmeleri, sabit uyari gibi). Modele ve oneri dogrulamasina sayfa bilgisi diye verilmez."""
    sayac, gorulen = Counter(), set()
    for k in kayitlar:
        adres = k.get("site_url") or k.get("ad")
        if k.get("hata") or k.get("atlandi") or not adres or url_anahtari(adres) in gorulen:
            continue
        gorulen.add(url_anahtari(adres))
        sayac.update(set(k.get("icerik_bloklari") or ()))
    return frozenset(imza for imza, n in sayac.items() if n >= ORTAK_BLOK_SAYFA)


def _model_kopyasi(icerik, ortak):
    """(kopya, metni): eklenti kutulari ve ortak bloklari cikarilmis icerik bolgesi. Cikarilacak bir sey
    yoksa ya da geriye metin kalmiyorsa None."""
    if not ortak and icerik.select_one(_EKLENTI_KUTULARI) is None:
        return None
    kopya = copy.copy(icerik)
    silinecek = kopya.select(_EKLENTI_KUTULARI)
    if ortak:
        silinecek += [e for e in kopya.find_all(_BLOK_ETIKETLERI) if _blok_imzasi(e) in ortak]
    for e in silinecek:
        e.extract()
    metin = re.sub(r"\s+", " ", kopya.get_text(" ", strip=True))
    return (kopya, metin) if silinecek and metin else None


def extract(html: str, ortak=frozenset()) -> dict:
    """ortak: ortak_bloklar() imzalari. Yalnizca modele giden metni ve dogrulama sozlugunu daraltir;
    denetim olcutleri (kelime sayisi, benzerlik, yogunluk) sayfanin tamamindan hesaplanir."""
    soup = BeautifulSoup(html, "lxml")
    meta = meta_aciklama_etiketi(soup)
    baslik_etiketi = sayfa_basligi(soup)
    body = soup.body or soup
    imgs = gorseller(soup)                 # noscript silinmeden once, apply_fixes ile ayni sira
    for t in body(["script", "style", "noscript"]):
        t.decompose()
    text = re.sub(r"\s+", " ", body.get_text(" ", strip=True))
    h1_metinleri = [h.get_text(strip=True) for h in soup.find_all("h1")]
    baslik = baslik_etiketi.get_text(strip=True) if baslik_etiketi else None
    # alt niteligi hic olmayan gorsel eksiktir; alt="" ise dekoratif gorsel icin bilincli
    # ve gecerli bir tercihtir (WCAG), eksik sayilmaz
    eksik = [(n, i) for n, i in enumerate(imgs) if i.get("alt") is None]
    anlamsiz = [(n, i) for n, i in enumerate(imgs) if anlamsiz_alt_mi(i.get("alt"), gercek_src(i))]
    sonuc = {
        "lang": (soup.html.get("lang") if soup.html else None),
        "title": baslik,
        "site_adi": site_adi_bul(soup, baslik, tr_lower(text)),
        "meta_description": meta.get("content", "").strip() if meta else None,
        "canonical": bool(canonical_etiketleri(soup)),
        "h1": [t for t in h1_metinleri if t],          # yalnizca metni olan H1'ler sayilir
        "h1_bos_sayisi": sum(1 for t in h1_metinleri if not t),
        "h2": [h.get_text(strip=True) for h in soup.find_all("h2")][:5],
        "h3": [t for t in (h.get_text(strip=True) for h in soup.find_all("h3")) if t][:5],
        "img_total": len(imgs),
        "img_no_alt": [{"sira": n, "src": gercek_src(i)} for n, i in eksik],
        "img_bos_alt": sum(1 for i in imgs if i.get("alt") is not None and not i["alt"].strip()),
        # alt metni dosya adi ya da genel sozcuk olan gorseller (model eksik alt gibi yeniden yazar)
        "img_anlamsiz_alt": [{"sira": n, "src": gercek_src(i), "alt": i.get("alt")} for n, i in anlamsiz],
        "img_baglam": {n: _baglam(i) for n, i in eksik + anlamsiz},
        "word_count": len(text.split()),
        "text_sample": text[:800],
    }
    # Sadakat denetiminin dayandigi kelime kokleri yalnizca icerik bolgesinden alinir:
    # menu ve alt bilgi baglantilari ("Basari Siralamalari" gibi) modelin uydurdugu bir
    # iddiayi "sayfada geciyor" gibi gostermesin. Yukaridaki alanlar hesaplandiktan sonra
    # gezinme bolumleri cikarilir.
    icerik = body.find("main") or body.find("article")
    if icerik is None:
        for t in body.find_all(["nav", "header", "footer", "aside"]):
            t.decompose()
        icerik = body
    icerik_metni = re.sub(r"\s+", " ", icerik.get_text(" ", strip=True))
    # ince icerik olcutu menu/alt bilgi disindaki metindir; sayfalar arasi benzerlik de buradan
    sonuc["icerik_kelime_sayisi"] = len(icerik_metni.split())
    # uzun metnin ara basliklarla bolumlenip bolumlenmedigi (ana icerik bolgesindeki H2/H3 sayisi)
    sonuc["icerik_ara_baslik_sayisi"] = len(icerik.find_all(["h2", "h3"]))
    sonuc["icerik_imzasi"] = icerik_imzasi(icerik_metni)
    sonuc["icerik_bloklari"] = sorted({i for i in map(_blok_imzasi, icerik.find_all(_BLOK_ETIKETLERI)) if i})
    kopya = _model_kopyasi(icerik, ortak)
    model_icerik, model_metni = kopya or (icerik, icerik_metni)
    # sayfa getirme (ogretme.sayfa_getir): model yalnizca kesilmis ozeti gorur, sadakat denetimi ise
    # ana icerigin tamamina bakar; ozette olmayan ilgili bolumler bu parcalardan getirilir
    sonuc["icerik_parcalari"] = icerik_parcalari(model_metni)
    # icerik_ozeti: modele ve bilgi getirme sorgusuna giden ozet (menu/alt bilgi ve baglanti
    # listeleri ayiklanmis icerik bolgesi); bos kalirsa daha genis metne donulur
    sonuc["icerik_kokleri"] = kokler(icerik_metni)          # odak terim denetimi icin (title haric)
    # anahtar kelime yogunlugu: ana icerikteki 5+ harfli kelimelerin kok sikliklari (en sik 40)
    sayac = Counter(w[:5] for w in kelimeler(icerik_metni) if len(w) >= 5)
    sonuc["icerik_kok_sayilari"] = dict(sayac.most_common(40))
    sonuc["govde_kokleri"] = kokler(model_metni)           # title/aciklama guvenilmez sayilirsa sozluk bundan kurulur
    sonuc["kelime_kokleri"] = kokler(" ".join([
        model_metni, sonuc["title"] or "", sonuc["meta_description"] or "", " ".join(sonuc["h1"]),
        sonuc["site_adi"] or ""]))
    sonuc["sayfa_kelimeleri"] = set(kelimeler(" ".join([
        sonuc["title"] or "", sonuc["meta_description"] or "", " ".join(sonuc["h1"]), sonuc["site_adi"] or ""])))
    # kokler hesaplandiktan sonra baglanti listeleri ayiklanir; ozet sayfanin asil metnine odaklanir
    _baglanti_listelerini_ayikla(model_icerik)
    ozet = re.sub(r"\s+", " ", model_icerik.get_text(" ", strip=True))
    # model kopyasi kullanildiysa kisa ozette sayfanin tamamina donulmez (cikarilan metin geri gelirdi)
    genis = model_metni if kopya or len(model_metni) >= 200 else text
    sonuc["icerik_ozeti"] = (ozet if len(ozet) >= 200 else genis)[:1200]
    return sonuc


# Google'in zengin sonuc icin istedigi zorunlu alanlar (ozet; tam liste Search Central belgelerinde).
# Product icin bu alanlardan en az biri gerekir: offers, review, aggregateRating.
SCHEMA_ZORUNLU = {
    "Article": ("headline",), "NewsArticle": ("headline",), "BlogPosting": ("headline",),
    "Product": ("name",), "Event": ("name", "startDate", "location"),
    "Organization": ("name",), "LocalBusiness": ("name", "address"),
    "BreadcrumbList": ("itemListElement",), "FAQPage": ("mainEntity",),
    "Recipe": ("name", "image"), "JobPosting": ("title", "datePosted", "description", "hiringOrganization"),
    "Course": ("name", "description"), "VideoObject": ("name", "thumbnailUrl", "uploadDate"),
    "Review": ("itemReviewed", "author"),
}
URUN_EN_AZ_BIRI = ("offers", "review", "aggregateRating")
# Google'in onerdigi (zorunlu olmayan) alanlar; ozet liste. Kurulus logosu (schema_kurum_logo_yok) ve
# makale tarihleri (tarih_bilgisi_yok) kendi denetimleriyle ele alindigi icin burada yoktur.
SCHEMA_ONERILEN = {
    "Article": ("image", "author"), "NewsArticle": ("image", "author"), "BlogPosting": ("image", "author"),
    "Product": ("image", "description", "brand"), "LocalBusiness": ("telephone", "url", "image"),
    "Event": ("endDate", "image", "description"), "Recipe": ("author", "description", "recipeIngredient"),
    "VideoObject": ("description",), "Course": ("provider",), "JobPosting": ("validThrough", "employmentType"),
}
MAKALE_TURLERI = ("Article", "NewsArticle", "BlogPosting")


def _turler(nesne):
    t = nesne.get("@type")
    return [str(x) for x in (t if isinstance(t, list) else [t])]


URUN_TURLERI = {"Product", "ProductGroup", "ProductModel", "IndividualProduct", "SomeProducts", "Vehicle", "Car"}
BOZUK_URUN = re.compile(r'"(?:https?://schema\.org/)?Product(?:Group)?"')
SATIN_ALMA = re.compile(r"\b(?:sepete ekle|sat[ıi]n al|hemen al|add to (?:cart|basket|bag)|buy now)\b", re.I)
FIYAT = re.compile(r"[₺$€£]\s?\d|\d[\d.,]*\s?(?:[₺€£]|(?:TL|TRY|USD|EUR)\b)")
SAYFA_CEVRESI = ["nav", "header", "footer", "aside"]


def _urun_turu_mu(tur):
    return re.split(r"[/:]", str(tur).rstrip("/"))[-1] in URUN_TURLERI


def _urun_nesnesi_var(veri):
    """JSON-LD'nin herhangi bir derinliginde urun turunde nesne (ornegin ItemPage.mainEntity)."""
    if isinstance(veri, list):
        return any(_urun_nesnesi_var(x) for x in veri)
    if not isinstance(veri, dict):
        return False
    return bool(veri.get("@type")) and any(map(_urun_turu_mu, _turler(veri))) or _urun_nesnesi_var(list(veri.values()))


def _tek_urun_sayfasi(soup):
    """Sayfa tek bir urunu satiyor mu: og:type=product, WooCommerce urun sayfasi ya da sayfa govdesinde
    tam bir satin alma dugmesi ve bir fiyat. Birden fazla dugme liste sayfasi sayilir."""
    og = soup.find("meta", attrs={"property": "og:type"})
    if og and (og.get("content") or "").strip().lower().startswith("product"):
        return True
    govde = soup.body
    if not govde:
        return False
    if "single-product" in (govde.get("class") or []):
        return True

    def satin_alma(t):
        if t.name not in ("a", "button", "input"):
            return False
        if t.name == "input" and (t.get("type") or "").lower() not in ("submit", "button"):
            return False
        if "single_add_to_cart_button" in (t.get("class") or []) or t.get("name") == "add-to-cart":
            return True
        metin = " ".join((t.get("value", "") if t.name == "input" else t.get_text(" ")).split())
        return len(metin) <= 40 and bool(SATIN_ALMA.search(metin))

    dugmeler = [t for t in govde.find_all(satin_alma) if not t.find_parent(SAYFA_CEVRESI)]
    if len(dugmeler) != 1:
        return False
    metin = " ".join(s for s in govde.find_all(string=True)
                     if s.parent.name not in ("script", "style", "template") and not s.find_parent(SAYFA_CEVRESI))
    return bool(FIYAT.search(metin))


def _onerilen_eksikleri(nesne):
    return [t + ": " + a for t in _turler(nesne) for a in SCHEMA_ONERILEN.get(t, ())
            if nesne.get(a) in (None, "", [], {})]


def _schema_nesneleri(veri):
    """JSON-LD'deki ust duzey nesneler; @graph dizisindekiler de acilir (Yoast, Rank Math)."""
    if isinstance(veri, list):
        for x in veri:
            yield from _schema_nesneleri(x)
    elif isinstance(veri, dict):
        if veri.get("@type"):
            yield veri
        yield from _schema_nesneleri(veri.get("@graph") or [])


def _schema_eksikleri(nesne):
    turler = nesne["@type"] if isinstance(nesne["@type"], list) else [nesne["@type"]]
    eksik = []
    for t in turler:
        for alan in SCHEMA_ZORUNLU.get(str(t), ()):
            if nesne.get(alan) in (None, "", [], {}):
                eksik.append(str(t) + ": " + alan)
        if str(t) == "Product" and not any(nesne.get(a) for a in URUN_EN_AZ_BIRI):
            eksik.append("Product: offers/review/aggregateRating")
    return eksik


def canonical_etiketleri(soup):
    """rel degeri buyuk/kucuk harf farkiyla da yazilmis olabilir ("Canonical")."""
    return [l for l in soup.find_all("link", rel=True)
            if "canonical" in [r.lower() for r in (l.get("rel") or [])]]


def meta_refresh_coz(icerik):
    """'5; url=/yeni' -> (5.0, '/yeni'). Hedef yoksa (yalnizca yenileme) hedef None."""
    m = re.match(r"""\s*(\d+(?:\.\d+)?)?\s*[;,]?\s*(?:url\s*=\s*)?['"]?([^'"]*)['"]?\s*$""", icerik or "", re.I)
    if not m:
        return None, None
    sure = float(m.group(1)) if m.group(1) else 0.0
    return sure, (m.group(2).strip() or None)


# yalnizca kisa satir ici betiklerdeki location atamasi yonlendirme sayilir; uzun betiklerde bu
# ifadeler genellikle tiklama gibi bir olaya baglidir
JS_YONLENDIRME = re.compile(r"""(?:window|document|top|self)\.location(?:\.href)?\s*=\s*['"]|"""
                            r"""location\.(?:replace|assign)\s*\(\s*['"]|location\.href\s*=\s*['"]""")
GENEL_BAGLANTI_METINLERI = {
    "tıklayın", "tıklayınız", "buraya tıklayın", "buraya tıklayınız", "tıkla", "buraya", "burada", "devamı",
    "devamını oku", "devamını okuyun", "daha fazla", "detaylar", "detay", "ayrıntılar", "incele", "link",
    "click here", "here", "read more", "more", "learn more", "details", "this"}
ESKI_GORSEL = ("jpg", "jpeg", "png", "gif", "bmp", "tif", "tiff")


def gorsel_yolu(adres):
    """Gorsel dosyasinin (alan adi, yol) kimligi: sorgu ve WordPress boyut eki (-300x200) atilir,
    Jetpack gorsel CDN yazimi (i0.wp.com/<alan>/<yol>) asil alana cevrilir."""
    p = urlparse(adres)
    alan, yol = p.netloc.lower(), unquote(p.path)
    if re.fullmatch(r"i[0-3]\.wp\.com", alan):
        alan, _, kalan = yol.lstrip("/").partition("/")
        alan, yol = alan.lower(), "/" + kalan
    return alan, re.sub(r"-\d+x\d+(?=\.[^./]+$)", "", yol)


# gizli menulerde olagan olan sosyal ag adresleri gizli baglanti sayilmaz
_SOSYAL_ALANLAR = ("facebook.com", "fb.com", "twitter.com", "x.com", "instagram.com", "youtube.com", "youtu.be",
                   "linkedin.com", "whatsapp.com", "wa.me", "t.me", "telegram.me", "pinterest.com", "tiktok.com",
                   "threads.net", "bsky.app")


def _satir_ici_gizli_mi(a):
    """Baglanti ya da bir atasi HTML'de acikca gizlenmis mi (satir ici stil ya da hidden niteligi).
    Gezinme menuleri haric. Sinifla/CSS dosyasiyla gizleme buradan gorulemez; aria-hidden gorunumu
    degil yalnizca ekran okuyucuyu etkiledigi icin sayilmaz."""
    gizli = False
    for t in [a, *a.parents]:
        if t.name == "nav" or (t.get("role") or "") == "navigation":
            return False
        gizli = gizli or (t.has_attr("hidden") and t.get("hidden") != "until-found") or bool(
            re.search(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)", t.get("style") or "", re.I))
    return gizli


def doctype_var_mi(html):
    """Belge <!DOCTYPE> ile mi basliyor (once yalnizca bosluk, yorum ya da XML bildirimi olabilir)."""
    html = html.lstrip("\ufeff")
    atlanacak, i = re.compile(r"\s+|<!--.*?-->|<\?[^>]*>", re.S), 0
    while m := atlanacak.match(html, i):
        i = m.end()
    return html[i:i + 9].lower() == "<!doctype"


def _jetpack_paylasim_mi(a, sorgu):
    """Jetpack paylas dugmesi (?share=x&nb=1): icerik baglantisi degil, yeni pencerede paylasim eylemidir."""
    q = parse_qs(sorgu)
    return "share" in q and ("nb" in q or "jetpack-sharing-button__button" in (a.get("class") or []))


def baglantilari_cikar(soup, taban):
    """Sayfadaki <a href> baglantilari: mutlak adres, metin, nofollow, yeni sekme (target=_blank) ve
    noopener/noreferrer bilgisi, ic/dis bilgisi.
    <base href> varsa goreli adresler ona gore cozulur."""
    base = soup.find("base", href=True)
    if base:
        taban = urljoin(taban, base["href"].strip())
    host = urlparse(taban).hostname
    sonuc = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith("#") or re.match(r"^(javascript|mailto|tel|data|sms|ftp):", href, re.I):
            continue
        adres = urldefrag(urljoin(taban, href))[0]
        p = urlparse(adres)
        if p.scheme not in ("http", "https") or not p.hostname:
            continue
        if ayni_site(p.hostname, host) and _jetpack_paylasim_mi(a, p.query):
            continue
        metin = a.get_text(" ", strip=True) or " ".join(
            i.get("alt", "").strip() for i in a.find_all("img") if i.get("alt")) or \
            (a.get("aria-label") or a.get("title") or "").strip()
        rel = [r.lower() for r in (a.get("rel") or [])]
        ic = ayni_site(p.hostname, host)
        sosyal = any(p.hostname == s or p.hostname.endswith("." + s) for s in _SOSYAL_ALANLAR)
        sonuc.append({"adres": adres, "metin": re.sub(r"\s+", " ", metin)[:120],
                      "gizli_dis": not ic and not sosyal and not {"nofollow", "ugc", "sponsored"} & set(rel)
                      and _satir_ici_gizli_mi(a),
                      "nofollow": "nofollow" in rel, "ic": ic,
                      "yeni_sekme": (a.get("target") or "").strip().lower() == "_blank",
                      "noopener": bool({"noopener", "noreferrer"} & set(rel))})
    return sonuc


def _gorsel_ayrintilari(soup, taban):
    sonuc = []
    for n, i in enumerate(gorseller(soup)):
        src = (gercek_src(i) or "").strip()
        veri_uri = src.startswith("data:")
        dosya = urlparse(src).path.rsplit("/", 1)[-1] if src and not veri_uri else ""
        uzanti = dosya.rsplit(".", 1)[-1].lower() if "." in dosya else ""
        resim = i.find_parent("picture")
        modern_kaynak = bool(resim and resim.find("source", attrs={"type": re.compile(r"webp|avif", re.I)}))
        sonuc.append({
            "sira": n,
            "src": urljoin(taban, src) if (taban and src and not veri_uri) else src,
            "veri_uri": veri_uri,
            "lazy": (i.get("loading") or "").lower() == "lazy" or bool(i.get("data-src") or i.get("data-lazy-src")),
            "boyut_var": bool(i.get("width") and i.get("height")),
            "uzanti": uzanti,
            "eski_format": uzanti in ESKI_GORSEL and not modern_kaynak,
            "alt": i.get("alt"),
            "cercevede": i.find_parent(["header", "nav", "footer"]) is not None,
        })
    return sonuc


def _srcset_adresleri(deger):
    return [p.strip().split()[0] for p in (deger or "").split(",") if p.strip()]


# kullanicilarin icerik ekledigi bolumlerin sinif/kimlik ipuclari (yorum, forum, degerlendirme)
KULLANICI_ALANI = re.compile(r"comment|yorum|forum|review|degerlendirme|değerlendirme|ugc|guestbook|ziyaretci", re.I)
VIDEO_ADRESI = re.compile(r"youtube(-nocookie)?\.com/embed|youtu\.be/|player\.vimeo\.com|dailymotion\.com/embed|"
                          r"wistia\.(com|net)|/embed/video|\.mp4($|\?)", re.I)


def kullanici_alani_mi(etiket):
    """Etiket (ya da bir atasi) sinifi/kimligiyle kullanici icerigi bolumu mu (yorum, forum...)."""
    for t in [etiket] + list(etiket.parents):
        if getattr(t, "attrs", None) is None:
            continue
        ipucu = " ".join(t.get("class") or []) + " " + (t.get("id") or "")
        if ipucu.strip() and KULLANICI_ALANI.search(ipucu):
            return True
    return False


def _dis_adres_mi(href, taban):
    h = (href or "").strip()
    if not h.lower().startswith(("http://", "https://", "//")):
        return False
    host = urlparse(urljoin(taban or "https://x.invalid/", h)).hostname or ""
    return not ayni_site(host, urlparse(taban).hostname or "") if taban else True


def yapisal_veri(html, sayfa_url=None, link_basligi=None):
    """Yapisal veri, indekslenebilirlik, mobil uyum, paylasim etiketleri, baglanti ve gorsel bilgisi.
    Tamami sayfanin HTML'inden gorulebilir. sayfa_url verilirse goreli adresler cozulur ve
    baglantilar ic/dis olarak ayrilir. link_basligi: HTTP Link basligindan cozulmus liste
    ([{"url", "rel", "hreflang"}]); canonical ve hreflang basliktan da bildirilebilir."""
    soup = BeautifulSoup(html, "lxml")
    taban = sayfa_url or ""
    jsonld, jsonld_hata, turler, eksikler, onerilen = 0, 0, [], [], []
    kurumlar, makaleler = [], []
    urun_semasi = any(_urun_turu_mu(x) for ozellik in ("itemtype", "typeof")
                      for t in soup.find_all(attrs={ozellik: True}) for x in str(t.get(ozellik)).split())
    for s in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        jsonld += 1
        try:
            veri = json.loads(s.string or s.get_text() or "")
        except (json.JSONDecodeError, TypeError):
            jsonld_hata += 1
            # bozuk Product blogu zaten "gecersiz" olarak raporlanir; "yok" diye ikinci kez sayilmaz
            urun_semasi = urun_semasi or bool(BOZUK_URUN.search(s.string or s.get_text() or ""))
            continue
        urun_semasi = urun_semasi or _urun_nesnesi_var(veri)
        if isinstance(veri, dict) and not veri.get("@context"):
            eksikler.append("@context")
        for nesne in _schema_nesneleri(veri):
            t = nesne["@type"]
            turler += t if isinstance(t, list) else [t]
            eksikler += _schema_eksikleri(nesne)
            onerilen += _onerilen_eksikleri(nesne)
            kurumlar.append({"turler": _turler(nesne), "logo": bool(nesne.get("logo")),
                             "sameAs": bool(nesne.get("sameAs"))})
            if set(_turler(nesne)) & set(MAKALE_TURLERI):
                makaleler.append({"datePublished": str(nesne.get("datePublished") or "") or None,
                                  "dateModified": str(nesne.get("dateModified") or "") or None})
    vp = soup.find("meta", attrs={"name": re.compile(r"^viewport$", re.I)})
    og = [m.get("property") for m in soup.find_all("meta", attrs={"property": re.compile(r"^og:", re.I)})]
    tw = [m.get("name") for m in soup.find_all("meta", attrs={"name": re.compile(r"^twitter:", re.I)})]
    # robots ve googlebot meta etiketlerinin tamami (birden fazla olabilir; Google hepsini birlestirir)
    robots_etiketleri = [(m["name"].strip().lower(), (m.get("content") or "").strip())
                         for m in soup.find_all("meta", attrs={"name": re.compile(r"^\s*(robots|googlebot)\s*$", re.I)})]
    yonergeler = {d.strip().lower() for _, c in robots_etiketleri for d in c.split(",") if d.strip()}
    refresh = soup.find("meta", attrs={"http-equiv": re.compile(r"^\s*refresh\s*$", re.I)})
    refresh_sure, refresh_hedef = meta_refresh_coz(refresh.get("content")) if refresh else (None, None)
    canonicallar = [{"href": (l.get("href") or "").strip(), "head": l.find_parent("head") is not None,
                     "kaynak": "html"} for l in canonical_etiketleri(soup)]
    hreflanglar = [{"kod": (l.get("hreflang") or "").strip(), "href": urljoin(taban, (l.get("href") or "").strip())}
                   for l in soup.find_all("link", attrs={"hreflang": True})]
    for b in link_basligi or []:
        rel = (b.get("rel") or "").lower().split()
        if "canonical" in rel:
            canonicallar.append({"href": b.get("url", ""), "head": True, "kaynak": "http"})
        if "alternate" in rel and b.get("hreflang"):
            hreflanglar.append({"kod": b["hreflang"], "href": urljoin(taban, b.get("url", ""))})
    # karisik icerik: sayfanin yukledigi kaynaklardan http:// ile gelenler (baglantilar sayilmaz);
    # srcset ve satir ici stil/stil blogu icindeki url(...) adresleri de kaynaktir
    stiller = " ".join([t.get("style", "") for t in soup.find_all(style=True)] +
                       [t.get_text() for t in soup.find_all("style")])
    kaynak_adresleri = ([t.get("src") for t in soup.find_all(["img", "script", "iframe", "source", "video", "audio", "embed"])] +
                        [l.get("href") for l in soup.find_all("link", rel=lambda v: v and "stylesheet" in v)] +
                        [a for t in soup.find_all(["img", "source"], srcset=True) for a in _srcset_adresleri(t["srcset"])] +
                        re.findall(r"""url\(\s*['"]?(http://[^'")\s]+)""", stiller))
    satir_ici = [s.get_text() for s in soup.find_all("script") if not s.get("src") and
                 not (s.get("type") or "").lower().endswith(("json", "template"))]
    js_yonlendirme = any(len(b) < 500 and JS_YONLENDIRME.search(b) for b in satir_ici)
    basliklar = soup.find_all(re.compile(r"^h[1-6]$"))
    # icerigi JavaScript ile olusan sayfa iskeleti: govdede neredeyse hic metin yok ama uygulama kok
    # ogesi ya da cok sayida betik var (React/Vue/Angular). Bu bir tahmindir; kesin sonuc icin render gerekir
    govde_metni = ""
    if soup.body:
        kopya = BeautifulSoup(str(soup.body), "lxml")
        for t in kopya(["script", "style", "noscript", "template"]):
            t.decompose()
        govde_metni = kopya.get_text(" ", strip=True)
    uygulama_koku = bool(soup.find(id=re.compile(r"^(root|app|__next|__nuxt|svelte)$")) or soup.find(attrs={"ng-app": True}))
    js_iskelet = bool(soup.body) and len(govde_metni.split()) < 50 and \
        (uygulama_koku or len(soup.find_all("script", src=True)) >= 5)
    # <head> icinde async/defer olmadan yuklenen dis betikler HTML ayristirmasini durdurur (render'i engeller)
    engelleyen = [s["src"] for s in (soup.head.find_all("script", src=True) if soup.head else [])
                  if not (s.has_attr("async") or s.has_attr("defer")) and
                  (s.get("type") or "text/javascript").strip().lower() in ("", "text/javascript", "application/javascript")]
    # onbellek denetimi icin sayfanin yukledigi stil ve betik dosyalari (mutlak adres)
    statik = [urljoin(taban, x.strip()) for x in
              [l.get("href") for l in soup.find_all("link", rel=lambda v: v and "stylesheet" in v)] +
              [t.get("src") for t in soup.find_all("script", src=True)] if x and x.strip() and taban]
    # erisilebilirlik (HTML'den gorulebilen): etiketsiz form alani, adsiz dugme, olmayan id'ye aria baglantisi
    kimlikler = {t.get("id") for t in soup.find_all(id=True)}
    etiketli = {l.get("for") for l in soup.find_all("label", attrs={"for": True})}
    etiketsiz = []
    for t in soup.find_all(["input", "select", "textarea"]):
        tur = (t.get("type") or "text").lower()
        if t.name == "input" and tur in ("hidden", "submit", "button", "image", "reset"):
            continue
        adli = (t.get("id") and t.get("id") in etiketli) or t.find_parent("label") is not None or \
            any((t.get(a) or "").strip() for a in ("aria-label", "aria-labelledby", "title"))
        if not adli:
            etiketsiz.append(t.get("name") or t.get("id") or t.name)
    adsiz_dugme = [b for b in soup.find_all("button") if not b.get_text(strip=True) and
                   not any((b.get(a) or "").strip() for a in ("aria-label", "aria-labelledby", "title")) and
                   not any((i.get("alt") or "").strip() for i in b.find_all("img"))]
    kirik_aria = sorted({i for t in soup.find_all(attrs={"aria-labelledby": True}) for i in t["aria-labelledby"].split()
                         if i not in kimlikler} |
                        {i for t in soup.find_all(attrs={"aria-describedby": True}) for i in t["aria-describedby"].split()
                         if i not in kimlikler})
    # kullanicilarin icerik ekledigi bolumlerdeki (yorum, forum, degerlendirme) isaretsiz dis baglantilar
    ugc_ici = [a for a in soup.find_all("a", href=True) if kullanici_alani_mi(a)]
    isaretsiz_ugc = [a["href"] for a in ugc_ici if _dis_adres_mi(a["href"], taban) and
                     not {"nofollow", "ugc", "sponsored"} & set((" ".join(a.get("rel") or [])).lower().split())]
    # basligi (title / aria-label) olmayan gomulu video oynaticilari
    videolar = [t for t in soup.find_all(["iframe", "video"])
                if t.name == "video" or VIDEO_ADRESI.search(t.get("src") or t.get("data-src") or "")]
    basliksiz_video = [t.get("src") or t.get("data-src") or t.name for t in videolar
                       if not any((t.get(a) or "").strip() for a in ("title", "aria-label", "aria-labelledby"))]
    charset_meta = bool(soup.find("meta", charset=True) or soup.find(
        "meta", attrs={"http-equiv": re.compile(r"^\s*content-type\s*$", re.I), "content": re.compile(r"charset=", re.I)}))
    return {
        "baslik_seviyeleri": [int(h.name[1]) for h in basliklar],
        "bos_baslik_sayisi": sum(1 for h in basliklar if h.name != "h1" and not h.get_text(strip=True)),
        "http_kaynak_sayisi": sum(1 for a in kaynak_adresleri if a and a.strip().lower().startswith("http://")),
        "urun_semasi_eksik": not urun_semasi and _tek_urun_sayfasi(soup),
        "jsonld_sayisi": jsonld,
        "jsonld_hatali": jsonld_hata,
        "schema_turleri": sorted(set(str(t) for t in turler))[:10],
        "schema_eksikleri": sorted(set(eksikler))[:10],
        "schema_onerilen_eksikleri": sorted(set(onerilen))[:10],
        "schema_nesneleri": kurumlar[:20],
        "makale_tarihleri": makaleler[:5],
        "statik_kaynaklar": list(dict.fromkeys(statik))[:40],
        "etiketsiz_form_alanlari": etiketsiz[:20],
        "adsiz_dugme_sayisi": len(adsiz_dugme),
        "kirik_aria_referanslari": kirik_aria[:20],
        "mikroveri": bool(soup.find(attrs={"itemscope": True})),
        "viewport": vp.get("content") if vp else None,
        "og_etiketleri": sorted(set(x for x in og if x)),
        "twitter_etiketleri": sorted(set(x for x in tw if x)),
        "hreflang": [h["kod"] for h in hreflanglar][:10],
        "hreflang_baglantilari": hreflanglar[:50],
        "favicon": bool(soup.find("link", attrs={"rel": re.compile(r"icon", re.I)})),
        # tum robots/googlebot iceriklerinin birlesimi (rapor ve geriye uyumluluk icin)
        "robots_meta": ", ".join(c for _, c in robots_etiketleri) or None,
        "robots_etiketleri": robots_etiketleri,
        "robots_yonergeleri": sorted(yonergeler),
        "meta_refresh": ({"sure": refresh_sure, "hedef": urljoin(taban, refresh_hedef)}
                         if refresh and refresh_hedef else None),
        "js_yonlendirme": js_yonlendirme,
        "js_iskelet": js_iskelet,
        "engelleyen_betikler": engelleyen[:20],
        "isaretsiz_kullanici_baglantilari": isaretsiz_ugc[:20],
        "basliksiz_videolar": basliksiz_video[:10],
        "charset_meta": charset_meta,
        "canonicallar": canonicallar,
        "baglantilar": baglantilari_cikar(soup, taban) if taban else [],
        "gorseller": _gorsel_ayrintilari(soup, taban),
        "doctype": doctype_var_mi(html),
        "dis_kaynak_sayisi": (len(soup.find_all("img")) +
                              len(soup.find_all("script", src=True)) +
                              len(soup.find_all("link", rel=lambda v: v and "stylesheet" in v)) +
                              len(soup.find_all("iframe"))),
    }
