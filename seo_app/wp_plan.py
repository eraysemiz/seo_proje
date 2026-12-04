"""WordPress bulgularini acik onay bekleyen REST alan degisikliklerine esler."""
from collections import Counter, defaultdict
from contextlib import nullcontext
from functools import cache
import re
import time
from urllib.parse import unquote, urljoin, urlsplit

import requests

from . import duzeltme as dz
from . import wp_kopru
from .cikarma import gorsel_yolu, url_anahtari
from .yazma import ozet_hash


_ALAN_KODLARI = {
    "title": (*dz.TITLE_KODLARI, "title_tekrar"),
    "meta_description": (*dz.META_KODLARI, "meta_tekrar"),
    "h1": ("h1_tekrar",),
}
_ALT_KODLARI = ("img_alt_eksik", "alt_metni_anlamsiz", "alt_metni_tekrar")
_YAZILABILIR_KODLAR = {*wp_kopru.SAYFA_BULGULARI, *_ALT_KODLARI, *(kod for kodlar in _ALAN_KODLARI.values() for kod in kodlar)}
_TEKRAR_KODLARI = ("title_tekrar", "meta_tekrar", "h1_tekrar")
_SEO_BULGUSU = "wp_seo_alanlari_rest_kapali"
_SEO_SABLONU = re.compile(r"%%\w+%%|%\w+%")
_H1_ETKI = "SEO eklentisi yoksa sayfanın <title> etiketi de değişir. Menü ve gezinme yolu metinleri etkilenebilir."


def _elle(p, kod, url, katman=None):
    onceki = len(p.elle)
    dz._elle_ekle(p, kod, url, katman)
    if len(p.elle) != onceki:
        p.elle[-1]["duzeltme"] = ("WordPress: tema ya da SEO eklentisi ayarından düzeltin. "
                                 + p.elle[-1]["duzeltme"])


def _sayfa_esle(p, url, kayit):
    try:
        adres = urlsplit(url)
        if adres.username is not None or dz._goreli(url, p.temel_url) is None:
            raise dz.Atla("adres WordPress hedefinin dışında")
        yanit = p.oturum.get(url, timeout=10, headers={"Cache-Control": "no-cache"}, allow_redirects=False)
        if yanit.status_code != 200:
            raise dz.Atla(f"yayındaki sayfa alınamadı (HTTP {yanit.status_code})")
        esleme = p.adaptor.sayfa_bul(url, yanit.text)
        if esleme is None:
            raise dz.Atla("adres yayımlanmış bir WordPress yazısına ya da sayfasına eşlenemedi")
        tur, kimlik = esleme
        baglanti = p.adaptor.nesne(tur, kimlik).get("link")
        if not isinstance(baglanti, str) or dz._goreli(baglanti, p.temel_url) is None or \
                unquote(url_anahtari(baglanti)) != unquote(url_anahtari(url)):
            raise dz.Atla("adres WordPress nesnesinin yayımlanan adresine eşlenemedi")
    except (OSError, ValueError, TypeError, KeyError):
        raise dz.Atla("sayfanın HTML veya WordPress REST yanıtı okunamadı") from None
    kok = f"wp/{tur}/{kimlik}/"
    return kok, esleme, dz.Sayfa(kok + "title", yanit.text, url, kayit, p.ortak), baglanti


def _skaler_oneri(p, s, alan, kodlar, dosya):
    eski = p.metin(dosya)
    if alan == "h1" and [" ".join(eski.split())] != [" ".join(h.split()) for h in s.d.get("h1") or []]:
        for kod in kodlar:
            _elle(p, kod, s.url)
        return
    ek = "Diğer sayfalarla tekrarlanan değerden açıkça farklı bir metin üret." if any(
        kod in _TEKRAR_KODLARI for kod in kodlar) else ""
    deger, cevap, kaynak, dog, yer, deneme = dz._model_metni(p, s, alan, kodlar, dz.metin_gorevi(alan, ek))
    d = p.ekle(kodlar[0], dosya, [(0, len(eski), deger)], eski or "(yok)", deger, cevap["gerekce"], "model",
               url=s.url, kategori="yz", risk="yuksek" if alan == "h1" else None,
               etki=_H1_ETKI if alan == "h1" else None,
               duzenleme={"parca": 0, "onek": "", "sonek": "", "kacis": "duz", "alan": alan, "deger": deger,
                          "dogrulama": {"tur": "metin", "kaynak": kaynak, "dil": s.dil or p.dil}},
               kaynaklar=cevap["kaynaklar"], yer_tutucu=yer, dogrulama=dog, deneme=deneme)
    if alan != "h1" and (not eski.strip() or _SEO_SABLONU.search(eski)):
        d["zorunlu_onay"] = d["zorunlu_onay"] or "sayfa SEO şablonundan kopar; tek tek onaylanmalı"


def _gorsel_anahtari(url, oge):
    try:
        adres = urljoin(url, oge.nitelik("src"))
        if urlsplit(adres).scheme not in ("http", "https"):
            return None
        return gorsel_yolu(adres)
    except ValueError:
        return None


def _alt_eksik_mi(oge, kod):
    if kod == "alt_metni_anlamsiz":
        return dz.anlamsiz_alt_mi(oge.nitelik("alt"), oge.nitelik("src"))
    return oge.nitelik("alt") is None


def _alt_onerileri(p, s, kod, dosya, icerik_yazabilir_mi):
    if not icerik_yazabilir_mi():
        raise dz.Atla("kullanıcının unfiltered_html yetkisi yok; içerik yazılmaz")
    ham = dz.Sayfa(dosya, p.metin(dosya), s.url, s.kayit)
    ham.d, ham.dil = s.d, s.dil
    if kod == "alt_metni_tekrar":
        # tekrar ve gorselin kendi metni dogrudan yazilacak ham icerikte aranir
        dz.yz_alt(p, ham, {"sorun": kod})
        return
    ham_gorseller = defaultdict(list)
    for oge in dz._gorseller(ham):
        anahtar = _gorsel_anahtari(s.url, oge)
        if anahtar is not None:
            ham_gorseller[anahtar].append(oge)
    secilen = set()
    yayindaki_eksik = [oge for oge in dz._gorseller(s) if _alt_eksik_mi(oge, kod)]
    eksik_sayisi = Counter(_gorsel_anahtari(s.url, oge) for oge in yayindaki_eksik)
    for oge in yayindaki_eksik:
        anahtar = _gorsel_anahtari(s.url, oge)
        adaylar = ham_gorseller.get(anahtar, ())
        if not adaylar:
            p.atla(kod, s.url, "görsel tema ya da eklenti tarafından basılıyor; ham içerikte yok")
            continue
        if len(adaylar) > 1 and eksik_sayisi[anahtar] == 1:
            # ayni dosya icerikte birkac kez: yayinda da icerikte de yalnizca biri eksikse hedef bellidir
            eksikler = [a for a in adaylar if _alt_eksik_mi(a, kod)]
            adaylar = eksikler if len(eksikler) == 1 else adaylar
        if len(adaylar) != 1:
            p.atla(kod, s.url, "görselin ham içerikteki karşılığı kesin olarak belirlenemedi")
            continue
        aday = adaylar[0]
        if aday.bas in secilen:
            continue
        secilen.add(aday.bas)
        if not _alt_eksik_mi(aday, kod):
            p.atla(kod, s.url, "ham içerikteki alt metni sağlam; tema ya da eklenti çıktısını denetleyin")
            continue
        ham.ogeler = [aday]
        dz.yz_alt(p, ham, {"sorun": kod})
    if not secilen and not any(a["bulgu"] == kod and a["url"] == s.url for a in p.atlanan):
        p.atla(kod, s.url, "taranan alt metni sorunu yayındaki HTML'de doğrulanamadı")


def _sayfa_onerileri(p, s, kok, esleme, kodlar, icerik_yazabilir_mi, acik_istek):
    kopru_alani = {"title": "seo_title", "meta_description": "seo_description"}
    for alan, alan_kodlari in _ALAN_KODLARI.items():
        ilgili = [kod for kod in kodlar if kod in alan_kodlari]
        if not ilgili or kopru_alani.get(alan) in acik_istek:
            continue
        try:
            if alan == "h1":
                parca = "title"
            else:
                parca = p.adaptor.seo_alanlari(*esleme)[alan]
                if not parca or not p.adaptor.alan_yazilabilir_mi(kok + parca):
                    parca = "kopru/" + kopru_alani[alan]
                    if not p.adaptor.alan_yazilabilir_mi(kok + parca):
                        if not p.ek_bulgular:
                            p.ek_bulgular.append({"sorun": _SEO_BULGUSU, "url": p.temel_url})
                        for kod in ilgili:
                            _elle(p, kod, s.url)
                        continue
            _skaler_oneri(p, s, alan, ilgili, kok + parca)
        except dz.Atla as exc:
            for kod in ilgili:
                p.atla(kod, s.url, str(exc))
        except (OSError, ValueError, TypeError, KeyError):
            for kod in ilgili:
                p.atla(kod, s.url, "WordPress alanı okunamadı")
    for kod in _ALT_KODLARI:
        if kod not in kodlar:
            continue
        try:
            _alt_onerileri(p, s, kod, kok + "content.html", icerik_yazabilir_mi)
        except dz.Atla as exc:
            p.atla(kod, s.url, str(exc))
        except (OSError, ValueError, TypeError, KeyError):
            p.atla(kod, s.url, "WordPress içeriği ya da yazma yetkisi okunamadı")


def _bulgular(p, tarama_bulgulari):
    tekrarlar = defaultdict(list)
    for b in tarama_bulgulari or []:
        kod = b["sorun"]
        sayfalar = b.get("sayfalar") or [b.get("url") or p.temel_url]
        if kod in _TEKRAR_KODLARI:
            for url in sayfalar[1:]:
                tekrarlar[url_anahtari(url)].append(kod)
        else:
            for url in sayfalar:
                _elle(p, kod, url, "tarama")
    return tekrarlar


def plan_uret(kayitlar, tarama_bulgulari, adaptor, temel_url, dil="tr", yz=None, gunluk=None, oturum=None,
              esik=None, kopru_degerleri=None):
    """Siteye yazmadan uyumlu bir plan uretir. oturum yalnizca herkese acik HTML icindir."""
    if oturum is not None and (oturum is adaptor.oturum or getattr(oturum, "auth", None)
                              or any(a.lower() == "authorization" for a in oturum.headers)):
        raise ValueError("WordPress planlayıcısı için ayrı, kimlik bilgisi olmayan HTML oturumu gerekli.")
    with requests.Session() if oturum is None else nullcontext(oturum) as public:
        if oturum is None:
            public.trust_env = False  # .netrc kimlik bilgilerini herkese açık HTML'e gönderme
        p = dz.Plan(adaptor, temel_url, dil, yz, gunluk, public, esik)
        p.ortak = dz.ortak_bloklar(kayitlar)
        kopru = wp_kopru.degerleri_dogrula(kopru_degerleri or {})
        site_onerildi = wp_kopru.site_onerileri(p, kayitlar, kopru["site"])
        tekrarlar = _bulgular(p, tarama_bulgulari)
        for anahtar, kodlar in tekrarlar.items():       # model cagrilarindan once: bu degerler sayfa bilgisi degil
            p.tekrar_alanlari[anahtar].update(dz.TEKRAR_ALANLARI[kod] for kod in kodlar if kod in dz.TEKRAR_ALANLARI)
        acik_sayfalar = {url_anahtari(u): alanlar for u, alanlar in kopru["sayfalar"].items()}
        icerik_yazabilir_mi = cache(adaptor.icerik_yazabilir_mi)
        islenen = set()
        for k in kayitlar:
            url = k.get("site_url") or k.get("ad") or p.temel_url
            if k.get("hata") or k.get("atlandi"):
                continue
            anahtar = url_anahtari(url)
            kodlar = list(tekrarlar.get(anahtar, ()))
            for b in k.get("sorunlar") or []:
                kod = b["sorun"]
                if kod in dz.TARAMA_GENELI or (site_onerildi and kod == wp_kopru.SITE_BULGUSU):
                    continue
                if kod in _YAZILABILIR_KODLAR:
                    kodlar.append(kod)
                else:
                    _elle(p, kod, url, b.get("katman"))
            acik_istek = acik_sayfalar.pop(anahtar, {})
            if not (kodlar or acik_istek):
                continue
            kodlar = list(dict.fromkeys(kodlar))
            try:
                kok, esleme, sayfa, permalink = _sayfa_esle(p, url, k)
            except dz.Atla as exc:
                for kod in kodlar + [f"wp_kopru_{alan}" for alan in acik_istek]:
                    p.atla(kod, url, str(exc))
                continue
            if esleme in islenen:
                continue
            islenen.add(esleme)
            p.yaz("WordPress önerileri hazırlanıyor: " + url)
            for alan, deger in acik_istek.items():
                if not wp_kopru.oneri(p, kok, alan, deger, url):
                    p.atla(f"wp_kopru_{alan}", url, "WordPress köprü alanı kullanılamıyor.")
            for kod in kodlar:
                alan = wp_kopru.SAYFA_BULGULARI.get(kod)
                if alan is None or alan in acik_istek:
                    continue
                deger = wp_kopru.sayfa_degeri(alan, sayfa, permalink)
                if deger is None or not wp_kopru.oneri(p, kok, alan, deger, url, kod):
                    _elle(p, kod, url)
            _sayfa_onerileri(p, sayfa, kok, esleme, kodlar, icerik_yazabilir_mi, acik_istek)
        for url in kopru["sayfalar"]:
            for alan in acik_sayfalar.get(url_anahtari(url), {}):
                p.atla(f"wp_kopru_{alan}", url, "Sayfa tarama sonucunda yok.")
    for d in p.degisiklikler:
        d["onay_turu"] = "tekil"
    return {"hedef": {"adaptor": adaptor.tanim(), "temel_url": p.temel_url, "dil": dil},
            "zaman": time.strftime("%Y-%m-%d %H:%M:%S"), "esik": p.esik, "model": getattr(yz, "model", None),
            "dosya_hashleri": {yol: ozet_hash(p.metinler[yol].encode("utf-8"))
                              for yol in sorted({d["dosya"] for d in p.degisiklikler})},
            "kopru_plan_revizyonlari": {d["dosya"]: adaptor.kopru_okunan_revizyonlar[d["dosya"]]
                                         for d in p.degisiklikler if "/kopru/" in d["dosya"]},
            "degisiklikler": p.degisiklikler, "elle": p.elle, "atlanan": p.atlanan,
            "ek_bulgular": p.ek_bulgular, "kaynak_metinleri": p.kaynak_metinleri, "oto_uygula": False}
