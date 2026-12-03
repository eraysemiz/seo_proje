"""WordPress REST adaptoru: yazi/sayfa alanlarini sanal yollarla okur ve yazar.

Sanal yollar:
    wp/<scope>/<id>/kopru/<alan>         -> Seo Denetim Koprusu
    wp/<posts|pages>/<id>/title           -> title.raw
    wp/<posts|pages>/<id>/content.html    -> content.raw
    wp/<posts|pages>/<id>/meta/<anahtar>  -> meta[<anahtar>] (yalnizca REST'te gorunen anahtarlar)

Kimlik yalnizca Session.auth'ta tutulur; adreslere, hata iletilerine ve tanim()'a girmez.
"""
import json
import re
from base64 import b64encode
from pathlib import Path
from urllib.parse import quote, quote_plus, unquote, urlparse, urlsplit

import requests
from bs4 import BeautifulSoup

from .cikarma import ayni_site, url_anahtari
from .yazma import SiteAdaptoru, YolGuvenligiHatasi, ozet_hash, yedek_yaz

ZAMAN_ASIMI = 20
_YEREL_SONEKLER = (".localhost", ".test", ".local")
_YEREL_ADLAR = ("localhost", "127.0.0.1")
_YOL = re.compile(r"wp/(posts|pages)/([0-9]+)/(title|content\.html|meta/([A-Za-z0-9_\-]+))")
_KOPRU_YOLU = re.compile(r"wp/(?:(posts|pages)/([1-9][0-9]*)|(site)/0)/kopru/([a-z_]+)")
_REST_BAGI = re.compile(r"/wp/v2/(posts|pages)/(\d+)/?$")
_SEO_ANAHTARLARI = (
    ("_yoast_wpseo_title", "_yoast_wpseo_metadesc"),     # Yoast
    ("rank_math_title", "rank_math_description"),         # RankMath
    ("jetpack_seo_html_title", "advanced_seo_description"),  # Jetpack SEO Tools
)


class WordPressHatasi(OSError):
    """WordPress REST istegi basarisiz oldu ya da icerik beklenen gibi kaydedilmedi.

    belirsiz: aracin yazdigi bir deger sitede kalmis ya da sonradan kaydedilecek olabilir. kalan_degerler: o
    durumda sitede kalmis olabilecek, aracin yazdigi kanitlanan baytlar (gonderilen deger ve WordPress'in POST
    yanitlarinda bildirdigi degerler); son okuma basarisiz olsa da bilinir. Yalnizca okunmus deger baskasinin
    duzenlemesi olabilir: geri alma onu ezmesin diye hicbir zaman eklenmez."""

    def __init__(self, mesaj, durum=None, belirsiz=False, kalan_degerler=()):
        super().__init__(mesaj)
        self.durum = durum
        self.belirsiz = belirsiz
        self.kalan_degerler = frozenset(kalan_degerler)


class KayitFarkiHatasi(WordPressHatasi):
    """WordPress gonderilenden farkli bir deger kaydetti (kses, blok normalizasyonu)."""


# --- alan saglayicilari: yol turu -> (okuma, yazma govdesi, yazilabilirlik) -------------------------
# Yeni bir alan turu (ornegin ileride "kopru") yalnizca buraya bir kayit ekleyerek eklenir.
def _skaler(alan):
    def oku(nesne, _anahtar):
        deger = nesne.get(alan)
        if not isinstance(deger, dict) or not isinstance(deger.get("raw"), str):
            raise WordPressHatasi("context=edit yanıtında ham değer yok")
        return deger["raw"]
    return (oku, lambda _anahtar, deger: {alan: deger}, lambda _nesne, _anahtar: True)


def _meta_oku(nesne, anahtar):
    meta = nesne.get("meta") or {}
    if not isinstance(meta, dict):
        raise WordPressHatasi("WordPress meta yanıtı beklenen biçimde değil")
    deger = meta[anahtar]
    return "" if deger is None else str(deger)


_ALAN_SAGLAYICILARI = {
    "title": _skaler("title"),
    "content.html": _skaler("content"),
    "meta": (_meta_oku,
             lambda anahtar, deger: {"meta": {anahtar: deger}},
             lambda nesne, anahtar: isinstance(nesne.get("meta"), dict) and anahtar in nesne["meta"]),
}


def _yol_coz(yol):
    """'wp/pages/12/meta/k' -> ('pages', 12, 'meta', 'k'); gecersizse YolGuvenligiHatasi."""
    if isinstance(yol, str) and (kopru := _KOPRU_YOLU.fullmatch(yol)):
        tur, kimlik, site, alan = kopru.groups()
        return tur or site, int(kimlik or 0), "kopru", alan
    m = _YOL.fullmatch(yol) if isinstance(yol, str) else None
    if not m:
        raise YolGuvenligiHatasi("Geçersiz WordPress yolu: " + repr(yol))
    tur, kimlik, parca, anahtar = m.group(1), int(m.group(2)), m.group(3), m.group(4)
    return tur, kimlik, ("meta" if anahtar else parca), anahtar


def _adres_denetle(site_url):
    if not isinstance(site_url, str):
        raise YolGuvenligiHatasi("Geçersiz site adresi")
    # Ayristirmadan once ve adresin tamaminda aranir: "https://kul:parola/1@site" adresinde "@" netloc'a
    # dusmez, adres tanim() ile diske yazilirdi. Adres hata iletilerine hic yansitilmaz.
    if any(k in site_url for k in "@?#"):
        raise YolGuvenligiHatasi("Site adresi kimlik bilgisi, sorgu ya da parça (@, ?, #) içeremez")
    try:
        p = urlparse(site_url.strip())
        host = (p.hostname or "").lower()
    except ValueError:
        raise YolGuvenligiHatasi("Geçersiz site adresi") from None
    if p.scheme not in ("http", "https") or not host:
        raise YolGuvenligiHatasi("Site adresi http(s) olmalı")
    if p.scheme == "http" and not (host in _YEREL_ADLAR or host.endswith(_YEREL_SONEKLER)):
        raise YolGuvenligiHatasi("Yerel olmayan siteler için https gerekir")
    return site_url.strip().rstrip("/")


def _hedef_gizle(hedef):
    """Yonlendirme hedefini kimlik bilgisiz yazar; cozulemezse 'bilinmiyor'."""
    try:
        p = urlsplit(str(hedef))
        if p.username is None and p.password is None and "@" not in p.netloc:
            return str(hedef)
        return p._replace(netloc=p.netloc.rsplit("@", 1)[-1]).geturl()
    except ValueError:
        return "bilinmiyor"


def _yanit_degeri(oku, yanit, anahtar):
    """POST yanitinda WordPress'in kaydettigini bildirdigi ham deger; yanit kullanilamiyorsa None."""
    try:
        return oku(yanit.json(), anahtar)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _hata_mesaji(yanit):
    try:
        govde = yanit.json()
        ileti = govde.get("message") if isinstance(govde, dict) else None
    except ValueError:
        ileti = None
    return "WordPress HTTP " + str(yanit.status_code) + (": " + str(ileti) if ileti else "")


class WordPressAdaptoru(SiteAdaptoru):
    tur = "wordpress"

    def __init__(self, site_url, kullanici, parola, alanlar=(), oturum=None):
        self.site_url = _adres_denetle(site_url)
        self.kullanici = kullanici
        self._alanlar = {self._yol_denetle(y) for y in alanlar}
        self.oturum = oturum if oturum is not None else requests.Session()
        self.oturum.auth = (kullanici, parola)
        self._rest_koku = self.site_url + "/wp-json"
        self._okunanlar = set()
        self._onbellek = {}
        # yol -> cagiranin son okudugu ya da aracin son yazdigi deger. HTTP onbelleginden ayridir: onbellek
        # baska bir alan icin tazelense de karar hangi degere gore verildiyse o kalir (bkz. yaz).
        self._bilinen = {}
        self.kopru_okunan_revizyonlar = {}
        self.kopru_yazilan_revizyonlar = {}
        self.kopru_beklenen_revizyonlar = None

    # --- genel -------------------------------------------------------------------------------
    def tanim(self):
        return {"tur": "wordpress", "site": self.site_url, "kullanici": self.kullanici}

    @staticmethod
    def _yol_denetle(yol):
        _yol_coz(yol)
        return yol

    def _kimligi_gizle(self, metin):
        kullanici, parola = self.oturum.auth
        temel = b64encode(f"{kullanici}:{parola}".encode("latin-1", errors="replace")).decode("ascii")
        for gizli in (temel, quote(parola, safe=""), quote_plus(parola), parola):
            if gizli:
                metin = metin.replace(gizli, "[gizlendi]")
        return metin

    def _istek(self, metot, url, json_gerekli=True, **kw):
        try:
            if metot == "GET":
                yanit = self.oturum.get(url, timeout=ZAMAN_ASIMI, **kw)
            else:
                yanit = self.oturum.post(url, timeout=ZAMAN_ASIMI, allow_redirects=False, **kw)
        except requests.RequestException as e:
            raise WordPressHatasi("WordPress'e ulaşılamadı (" + type(e).__name__ + ")") from None
        if 300 <= yanit.status_code < 400:
            hedef = (getattr(yanit, "headers", None) or {}).get("Location", "bilinmiyor")
            raise WordPressHatasi("WordPress isteği yönlendirdi (HTTP " + str(yanit.status_code) +
                                  ") → " + self._kimligi_gizle(_hedef_gizle(hedef)) +
                                  "; istek tamamlanmadı", yanit.status_code)
        if yanit.status_code >= 400:
            raise WordPressHatasi(self._kimligi_gizle(_hata_mesaji(yanit)), yanit.status_code)
        if json_gerekli:
            try:
                yanit.json()
            except ValueError:
                raise WordPressHatasi("WordPress yanıtı JSON değil (giriş sayfası ya da yanlış adres olabilir)",
                                      yanit.status_code) from None
        return yanit

    def _url(self, tur, kimlik=None):
        return self._rest_koku + "/wp/v2/" + tur + ("/" + str(kimlik) if kimlik is not None else "")

    def _ben(self):
        return self._istek("GET", self._url("users/me"), params={"context": "edit"})

    def baglan(self):
        """REST kokunu bulur ve kimligi dogrular; yazmaz. "Duz" kalici baglantida REST /wp-json/ altinda
        degil ?rest_route= ile sunulur. Kok yalnizca bu GET ile secilir: hicbir POST diger kokte denenmez."""
        for kok in (self.site_url + "/wp-json", self.site_url + "/?rest_route="):
            self._rest_koku = kok
            try:
                ben = self._ben().json()
            except WordPressHatasi as e:
                if e.durum in (401, 403):
                    raise WordPressHatasi(
                        "WordPress girişi doğrulanamadı (HTTP " + str(e.durum) + "). Kullanıcı adını ve uygulama "
                        "parolasını denetleyin. Bilgiler doğruysa sunucu ya da bir güvenlik eklentisi girişi "
                        "engelliyor olabilir. HTTP kullanan yerel sitede WP_ENVIRONMENT_TYPE değeri local olmalı.",
                        e.durum) from None
                if e.durum not in (200, 404):             # ag hatasi, yonlendirme, 5xx: kok yanlis denemez
                    raise
                continue
            if isinstance(ben, dict) and type(ben.get("id")) is int:
                return
        raise WordPressHatasi("WordPress REST API bulunamadı. Site adresini denetleyin; REST API bir eklenti ya da "
                              "sunucu ayarıyla kapatılmış olabilir.")

    # --- nesne -------------------------------------------------------------------------------
    def nesne(self, tur, kimlik):
        """Yazi/sayfa nesnesi (context=edit), onbellekli."""
        anahtar = (tur, int(kimlik))
        if anahtar not in self._onbellek:
            yanit = self._istek("GET", self._url(tur, kimlik), params={"context": "edit"})
            veri = yanit.json()
            if not isinstance(veri, dict):
                raise WordPressHatasi("WordPress yanıtı beklenen biçimde değil", yanit.status_code)
            self._onbellek[anahtar] = veri
        return self._onbellek[anahtar]

    def _taze_nesne(self, tur, kimlik):
        self._onbellek.pop((tur, int(kimlik)), None)
        return self.nesne(tur, kimlik)

    def _tazele(self, yollar):
        """Yollarin nesnelerini onbellekten atar: sonraki okuma canli degeri getirir."""
        for yol in yollar:
            self._onbellek.pop(_yol_coz(yol)[:2], None)

    def _kopru_url(self, tur, kimlik, alan):
        return f"{self._rest_koku}/seo-denetim/v1/alan/{tur}/{kimlik}/{alan}"

    def _kopru_oku(self, adres):
        durum = self._istek("GET", adres, headers={"Cache-Control": "no-cache"}).json()
        if (not isinstance(durum, dict) or not isinstance(durum.get("value"), str)
                or type(durum.get("revision")) is not int or durum["revision"] < 0
                or type(durum.get("writable")) is not bool
                or not isinstance(durum.get("status"), str)):
            raise WordPressHatasi("WordPress köprüsünün yanıtı beklenen biçimde değil.")
        return durum

    def _kopru_yaz(self, yol, adres, yeni, geri_alma):
        once = self._kopru_oku(adres)
        eski = once["value"]
        if self._bilinen.get(yol, eski) != eski:
            raise WordPressHatasi("Alan okunduktan sonra WordPress'te değişmiş.")
        if self.kopru_beklenen_revizyonlar is not None:
            beklenen = self.kopru_beklenen_revizyonlar.get(yol)
            if beklenen != once["revision"]:
                raise WordPressHatasi("Köprü alanının revizyonu değişmiş veya kaydı eksik; üzerine yazılmadı.")
        if (not once["writable"] and not (geri_alma and not yeni)) or (
                not geri_alma and once["status"] != "publish"):
            raise WordPressHatasi("WordPress köprü alanı yazılabilir değil.")
        if yeni == eski:
            return eski.encode("utf-8")
        try:
            yanit = self._istek("POST", adres, json={"value": yeni, "expected": eski, "revision": once["revision"]})
        except WordPressHatasi as e:
            if e.durum is not None and 400 <= e.durum < 500:
                raise
            yanit = None
        try:
            sonra = self._kopru_oku(adres)
        except WordPressHatasi as e:
            raise WordPressHatasi("Köprü yazmasının sonucu doğrulanamadı.", belirsiz=True,
                                  kalan_degerler=(yeni.encode("utf-8"),)) from e
        gercek = sonra["value"]
        kaydedilen = yanit.json() if yanit is not None else None
        kabul = (isinstance(kaydedilen, dict) and kaydedilen.get("revision") == sonra["revision"]
                 and kaydedilen.get("value") == gercek)
        if kabul and sonra["revision"] == once["revision"] + 1:
            self._bilinen[yol] = gercek
            self.kopru_yazilan_revizyonlar[yol] = sonra["revision"]
            return gercek.encode("utf-8")
        if kabul and gercek == eski and sonra["revision"] == once["revision"]:
            return eski.encode("utf-8")
        raise WordPressHatasi("Köprü yazmasının sonucu doğrulanamadı. Başka yazma isteği gönderilmedi.",
                              belirsiz=True, kalan_degerler=(yeni.encode("utf-8"),))

    # --- SiteAdaptoru ------------------------------------------------------------------------
    def _deger_oku(self, yol):
        """Alanin degeri; oku'dan farki, cagiranin karar okumasi sayilmamasidir (bkz. _bilinen)."""
        tur, kimlik, parca, anahtar = _yol_coz(yol)
        try:
            if parca == "kopru":
                kopru = self._kopru_oku(self._kopru_url(tur, kimlik, anahtar))
                self.kopru_okunan_revizyonlar[yol] = kopru["revision"]
                self._okunanlar.add(yol)
                return kopru["value"]
            nesne = self.nesne(tur, kimlik)
        except WordPressHatasi as e:
            if e.durum == 404:
                raise FileNotFoundError(yol) from None
            raise
        oku, _govde, _yazilabilir = _ALAN_SAGLAYICILARI[parca]
        try:
            deger = oku(nesne, anahtar)
        except KeyError:
            raise FileNotFoundError(yol) from None
        self._okunanlar.add(yol)
        return deger

    def oku(self, yol):
        deger = self._deger_oku(yol)
        veri = deger.encode("utf-8")
        self._bilinen[yol] = deger
        return veri

    def yaz(self, yol, veri):
        return self._yaz(yol, veri)

    def _yaz(self, yol, veri, geri_alma=False):
        """yaz'in kendisi. geri_alma=True yalnizca geri_al icindir: sonradan yayimdan kalkan yazida da aracin
        kendi degeri geri alinabilir; POST'tan sonra okunan deger yalnizca aracin yazdigi kanitliysa geri
        cevrilir. Diger denetimlerin hepsi aynen gecerlidir."""
        tur, kimlik, parca, anahtar = _yol_coz(yol)
        yeni = veri.decode("utf-8")
        if parca == "kopru":
            adres = self._kopru_url(tur, kimlik, anahtar)
            return self._kopru_yaz(yol, adres, yeni, geri_alma)
        oku, govde, yazilabilir = _ALAN_SAGLAYICILARI[parca]
        eski_nesne = self._taze_nesne(tur, kimlik)        # POST'tan hemen once taze deger
        if not geri_alma and eski_nesne.get("status") != "publish":
            raise WordPressHatasi("Yazı ya da sayfa yayımda değil; yazılmadı: " + yol)
        if not yazilabilir(eski_nesne, anahtar):
            raise WordPressHatasi("Alan REST üzerinden yazılabilir değil: " + yol)
        try:
            eski = oku(eski_nesne, anahtar)
        except KeyError:
            raise WordPressHatasi("Alan REST yanıtında bulunamadı: " + yol) from None
        if self._bilinen.get(yol, eski) != eski:
            raise WordPressHatasi("alan okunduktan sonra WordPress'te değişmiş; üzerine yazılmadı")
        # POST sunucuda kaydedilip bize hata gibi gorunebilir (zaman asimi, 5xx, yonlendirme, JSON
        # oncesi PHP uyarisi): karar her zaman alanin geri okunmasiyla verilir.
        ilk_hata, yanit_degeri, bizim = None, None, {yeni}     # bizim: aracin yazdigi kanitlanan degerler
        try:
            yanit = self._istek("POST", self._url(tur, kimlik), json=govde(anahtar, yeni), json_gerekli=False)
            yanit_degeri = _yanit_degeri(oku, yanit, anahtar)
        except WordPressHatasi as e:
            if e.durum is not None and 400 <= e.durum < 500:
                self._onbellek.pop((tur, kimlik), None)
                raise
            ilk_hata = e
        self._onbellek.pop((tur, kimlik), None)
        self._okunanlar.add(yol)
        if yanit_degeri is not None:
            bizim.add(yanit_degeri)

        def belirsiz(hata):
            hata.belirsiz, hata.kalan_degerler = True, frozenset(d.encode("utf-8") for d in bizim)
            return hata

        gercek = self._geri_oku(oku, tur, kimlik, anahtar)
        if gercek == yeni:
            self._bilinen[yol] = gercek
            return gercek.encode("utf-8")
        if gercek is None:                                 # gorulmeyen deger baskasinin olabilir: POST yok
            raise belirsiz(WordPressHatasi("yazma isteğinden sonra alanın değeri doğrulanamadı; yazmanın sonucu "
                                           "belirsiz, alana başka istek gönderilmedi")) from ilk_hata
        if yanit_degeri is None and gercek == eski:        # simdilik kaydedilmemis; istek gec islenebilir
            raise belirsiz(ilk_hata or WordPressHatasi("WordPress'in yazma yanıtı okunamadı ve alan eski "
                                                       "değerinde; yazmanın sonucu belirsiz"))
        if gercek not in bizim and (geri_alma or yanit_degeri is not None):
            raise belirsiz(WordPressHatasi(
                "yazma isteğinden sonra alanda aracın yazdığı doğrulanamayan bir değer okundu (başka bir "
                "düzenleme olabilir); üzerine yazılmadı, yazmanın sonucu belirsiz")) from ilk_hata
        # Kayit farki (yanit kullanilamadiysa tasarim 8 geregi oyle sayilir): eski degeri geri yaz, dogrula.
        try:
            yanit = self._istek("POST", self._url(tur, kimlik), json=govde(anahtar, eski), json_gerekli=False)
            yanit_degeri = _yanit_degeri(oku, yanit, anahtar)
            if yanit_degeri is not None:
                bizim.add(yanit_degeri)
        except WordPressHatasi:
            pass
        finally:
            self._onbellek.pop((tur, kimlik), None)
        son_deger = self._geri_oku(oku, tur, kimlik, anahtar)
        if son_deger == eski:
            self._bilinen[yol] = eski
            raise KayitFarkiHatasi("WordPress içeriği kaydederken değiştirdi; değişiklik geri alındı") from ilk_hata
        simdi = ("alanın şu anki değeri doğrulanamadı" if son_deger is None else
                 "alan şu an WordPress'in kaydettiği değerde" if son_deger in bizim else
                 "alanın şu anki değeri aracın yazdığı bir değer değil (başka bir düzenleme olabilir)")
        raise belirsiz(KayitFarkiHatasi("WordPress içeriği kaydederken değiştirdi ve değişiklik geri ALINAMADI; "
                                        + simdi)) from ilk_hata

    def _geri_oku(self, oku, tur, kimlik, anahtar):
        """Alanin simdiki degeri; okunamazsa bir kez daha denenir, yine okunamazsa None."""
        for _ in range(2):
            try:
                return oku(self._taze_nesne(tur, kimlik), anahtar)
            except (WordPressHatasi, KeyError, TypeError, AttributeError):
                self._onbellek.pop((tur, kimlik), None)
        return None

    def var_mi(self, yol):
        try:
            self._deger_oku(yol)
            return True
        except FileNotFoundError:
            return False

    def listele(self):
        return sorted(self._alanlar | self._okunanlar)

    def yedekle(self, hedef_klasor):
        """Alanlarin canli degerlerini hedef/dosyalar/<yol> olarak yazar; {yol: sha256} dondurur.

        Once tum alanlar okunur, klasor sonra olusturulur; okunamayan alan atlanmaz, hata verir (yoksa
        yedegi olmayan alana yazilabilirdi). Yarida kalan yedek sonraki denemeyi engellemez (bkz. yedek_yaz)."""
        yollar = self.listele()
        self._tazele(yollar)
        veriler = {yol: self._deger_oku(yol).encode("utf-8") for yol in yollar}
        return yedek_yaz(hedef_klasor, veriler.items(), self.tanim())

    def _yedek_oku(self, yedek_klasor):
        """Yedegin tamamini denetler (hedef, yollar, dosyalar, hash'ler); {yol: bayt} dondurur."""
        yedek = Path(yedek_klasor)
        bilgi = json.loads((yedek / "manifest.json").read_text(encoding="utf-8"))
        if not isinstance(bilgi, dict) or bilgi.get("adaptor") != self.tanim():
            raise YolGuvenligiHatasi("Yedek başka bir siteye ya da kullanıcıya ait")
        manifest = bilgi.get("dosyalar")
        if not isinstance(manifest, dict):
            raise ValueError("Yedek manifesti bozuk")
        for yol in manifest:                                  # hicbir dosya acilmadan once
            self._yol_denetle(yol)
        veriler = {}
        for yol, beklenen in manifest.items():
            dosya = yedek / "dosyalar" / yol
            if not dosya.is_file():
                raise ValueError("Yedekteki dosya eksik: " + yol)
            veriler[yol] = dosya.read_bytes()
            if ozet_hash(veriler[yol]) != beklenen:
                raise ValueError("Yedekteki dosya bozulmuş: " + yol)
        return veriler

    def geri_al(self, yedek_klasor, son_yazilan=None, geri_yazildi=None):
        """Yalnizca su anki degeri aracin yazdigi bir deger (son_yazilan[yol]) olan alanlari yedekteki
        degere dondurur; sonradan duzenlenmis ya da durumu bilinmeyen alana dokunmaz, hicbir sey silmez.
        Bir alandaki hata digerlerini durdurmaz: alan nedeniyle "atlanan" listesine girer. son_yazilan'da
        olmayan alana arac hic yazmamistir: sonuca katilmaz, farkliysa "disarida_degisen"de bildirilir.
        Yazildigi kayitli ama yedekte olmayan alan geri yazilamaz: "atlanan"a girer.
        son_yazilan None ise neyin yazildigi bilinmez: degismis her alan atlanir."""
        veriler = self._yedek_oku(yedek_klasor)               # ilk yazmadan once yedegin tamami denetlenir
        yazilanlar = {yol: [h] if isinstance(h, str) else list(h or ()) for yol, h in (son_yazilan or {}).items()}
        hedefler = {yol: veri for yol, veri in veriler.items() if son_yazilan is None or yol in yazilanlar}
        disarida, kalan, geri_yazilan = [], {}, 0
        atlanan = {yol: "alan yedekte yok; geri yazılamadı" for yol in yazilanlar if yol not in veriler}
        for yol, veri in hedefler.items():
            try:
                self._tazele([yol])
                simdiki = self.oku(yol)                       # yaz'in korumasi bu okumaya gore calisir
                if simdiki == veri:
                    continue
                if ozet_hash(simdiki) not in yazilanlar.get(yol, ()):
                    atlanan[yol] = "alanın şu anki değeri aracın son yazdığı değer değil; üzerine yazılmadı"
                    continue
                self._yaz(yol, veri, geri_alma=True)
            except (OSError, ValueError) as e:
                atlanan[yol] = self._atlama_nedeni(e)
                if getattr(e, "kalan_degerler", None):        # yeniden deneme bunlari aracin degeri saysin
                    kalan[yol] = sorted(map(ozet_hash, e.kalan_degerler))
                continue
            geri_yazilan += 1
            if geri_yazildi:                                  # try disinda: hatasi alanin hatasi sayilmasin
                geri_yazildi(yol)
        # son dogrulama: bir alani geri yazmak (ornegin eklenti kancasiyla) baska alani degistirmis olabilir
        self._tazele(veriler)
        for yol, veri in veriler.items():
            if yol in atlanan:
                continue
            try:
                simdiki, neden = self._deger_oku(yol).encode("utf-8"), None
                if simdiki != veri:
                    neden = "geri alma sonundaki denetimde alanın değeri yedekle aynı değil"
                    if ozet_hash(simdiki) in yazilanlar.get(yol, ()):     # aracin degeri geri gelmis
                        kalan[yol] = [ozet_hash(simdiki)]
            except (OSError, ValueError) as e:
                neden = "geri alma sonunda alan doğrulanamadı: " + self._atlama_nedeni(e)
                if yol in yazilanlar:
                    kalan[yol] = yazilanlar[yol]
            if neden and yol in hedefler:
                atlanan[yol] = neden
            elif neden:
                disarida.append(yol)
        sonuc = {"eslesiyor": not atlanan, "dosya_sayisi": len(veriler), "geri_yazilan": geri_yazilan,
                 "silinen": [], "atlanan": [{"yol": y, "neden": n} for y, n in sorted(atlanan.items())],
                 "disarida_degisen": sorted(disarida)}
        if kalan:
            sonuc["kalan_hashler"] = kalan
        return sonuc

    @staticmethod
    def _atlama_nedeni(hata):
        if isinstance(hata, KayitFarkiHatasi):
            return "UYUMSUZ: " + str(hata)
        if isinstance(hata, FileNotFoundError):
            return "alan WordPress'te bulunamadı (silinmiş ya da REST'ten kaldırılmış olabilir)"
        return str(hata)

    # --- yetenekler --------------------------------------------------------------------------
    def alan_yazilabilir_mi(self, yol):
        tur, kimlik, parca, anahtar = _yol_coz(yol)
        if parca == "kopru":
            try:
                return self._kopru_oku(self._kopru_url(tur, kimlik, anahtar))["writable"]
            except WordPressHatasi as e:
                if e.durum in (401, 403, 404):
                    return False
                raise
        return bool(_ALAN_SAGLAYICILARI[parca][2](self.nesne(tur, kimlik), anahtar))

    def icerik_yazabilir_mi(self):
        return bool((self._ben().json().get("capabilities") or {}).get("unfiltered_html"))

    def seo_eklentisi(self):
        """HTML'de izi olmayan Jetpack SEO Tools: iki meta alanini REST'e yalnizca modul etkinken kaydeder.
        Taninamazsa None; okuma hatasi taramayi durdurmaz, bulgu eskisi gibi raporlanir."""
        for tur in ("pages", "posts"):
            try:
                liste = self._istek("GET", self._url(tur), params={"context": "edit", "per_page": 1}).json()
            except WordPressHatasi:
                continue
            for nesne in liste if isinstance(liste, list) else []:
                meta = nesne.get("meta") if isinstance(nesne, dict) else None
                if isinstance(meta, dict) and {"jetpack_seo_html_title", "advanced_seo_description"} <= meta.keys():
                    return "Jetpack SEO Tools"
        return None

    def seo_alanlari(self, tur, kimlik):
        meta = self.nesne(tur, kimlik).get("meta") or {}
        sonuc = {"title": None, "meta_description": None}
        for baslik, aciklama in _SEO_ANAHTARLARI:
            if sonuc["title"] is None and baslik in meta:
                sonuc["title"] = "meta/" + baslik
            if sonuc["meta_description"] is None and aciklama in meta:
                sonuc["meta_description"] = "meta/" + aciklama
        return sonuc

    # --- sayfa eslemesi ----------------------------------------------------------------------
    def _yayimda(self, tur, kimlik):
        try:
            nesne = self.nesne(tur, kimlik)
        except WordPressHatasi as e:
            if e.durum == 404:
                return False
            raise
        return nesne.get("status") == "publish"

    def sayfa_bul(self, url, html):
        """Taranan sayfayi WP nesnesine esler: (tur, id) ya da None (bulunamadi / yayimda degil)."""
        for etiket in BeautifulSoup(html or "", "html.parser").find_all("link"):
            rel = etiket.get("rel") or []
            rel = rel.split() if isinstance(rel, str) else rel
            if "alternate" in [r.lower() for r in rel] and \
                    (etiket.get("type") or "").lower() == "application/json":
                href = etiket.get("href") or ""
                try:
                    host = (urlparse(href).hostname or "").lower()
                except ValueError:
                    continue                              # bozuk adresli baglanti atlanir
                if host and not ayni_site(host, urlparse(self.site_url).hostname):
                    continue                              # baska siteyi gosteren baglanti guvenilmez
                m = _REST_BAGI.search(href)
                if m:
                    tur, kimlik = m.group(1), int(m.group(2))
                    return (tur, kimlik) if self._yayimda(tur, kimlik) else None
        slug = unquote(urlparse(url or "").path.rstrip("/").rsplit("/", 1)[-1])
        if not slug:
            return None
        hedef = unquote(url_anahtari(url))
        for tur in ("pages", "posts"):
            yanit = self._istek("GET", self._url(tur),
                                params={"slug": slug, "context": "edit", "status": "publish"})
            for n in yanit.json():
                if unquote(url_anahtari(n.get("link"))) == hedef and n.get("status") == "publish":
                    self._onbellek[(tur, int(n["id"]))] = n
                    return tur, int(n["id"])
        return None
