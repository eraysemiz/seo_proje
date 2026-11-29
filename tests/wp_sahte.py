"""WordPress REST sahte sunucusu: requests.Session benzeri, ag kullanmaz.

Testler `from wp_sahte import SahteWP` ile alir (tests/ klasoru sys.path'tedir).
`nesneler[(tur, id)]` duz sozluktur: {"title": str, "content": str, "meta": {...}, "status": "publish",
"link": url}. Sonradan elle duzenleme benzetmek icin dogrudan degistirilebilir.
`istekler`: (metot, url, params|json) kayitlari. `normalize(alan, deger)`: kayit sirasinda degeri
bozan (kses/blok normalizasyonu benzeri) kanca; alan "title", "content" ya da "meta/<anahtar>".
"""
import json as _json
import re

import requests
from urllib.parse import parse_qs, unquote, urlparse

_NESNE = re.compile(r"/wp-json/wp/v2/(posts|pages)/(\d+)$")
_LISTE = re.compile(r"/wp-json/wp/v2/(posts|pages)$")


class SahteYanit:
    def __init__(self, durum, govde, url="", basliklar=None, metin=None):
        self.status_code = durum
        self.text = metin if metin is not None else _json.dumps(govde, ensure_ascii=False)
        self.url = url
        self.headers = basliklar or {"Content-Type": "application/json"}

    def json(self):
        return _json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise OSError("HTTP " + str(self.status_code))


class SahteWP:
    def __init__(self, nesneler=None, normalize=None, yetki=200, unfiltered_html=True):
        # Kancalar: post_durumlari / get_durumlari, art arda gelen POST / nesne-GET isteklerine zorla
        # verilecek durum kodlari kuyrugudur (None = normal yanit); yonlendir: POST'a verilecek Location;
        # html_govde: nesne GET'i JSON yerine HTML doner; ham_yok: title/content'ten "raw" anahtarini siler.
        self.post_durumlari = []
        self.get_durumlari = []
        self.yonlendir = None
        self.html_govde = False
        self.ham_yok = False
        # duz_baglanti: "Duz" kalici baglanti; /wp-json/ HTML doner, REST yalnizca ?rest_route= ile calisir.
        self.duz_baglanti = False
        # kaydet_sonra_hata: her POST'ta bastan bir oge tuketilir; kayit YAPILDIKTAN sonra istemciye
        # hata gorunur: "zaman_asimi" | 500 gibi durum kodu | "yonlendir" | "uyari" (JSON oncesi PHP uyarisi).
        self.kaydet_sonra_hata = []
        self.sonra_post = None            # tek seferlik cagri: POST kaydedildikten sonra calisir
        self.post_secenekleri = []        # her POST'un allow_redirects degeri
        self.nesneler = dict(nesneler or {})
        self.istekler = []
        self.normalize = normalize
        self.yetki = yetki
        self.unfiltered_html = unfiltered_html
        self.auth = None

    def _rest_yolu(self, url):
        """Istegin /wp-json/... bicimindeki REST yolu; bu kalici baglanti ayarinda REST'e gitmiyorsa None."""
        p = urlparse(url)
        rota = parse_qs(p.query).get("rest_route")
        if rota:
            return "/wp-json" + rota[0]
        return None if self.duz_baglanti else p.path

    def _hata(self, url):
        if self.yetki == 200:
            return None
        return SahteYanit(self.yetki, {"code": "rest_forbidden", "message": "Yetkisiz istek"}, url)

    def _govde(self, kimlik, n):
        g = self._govde_tam(kimlik, n)
        if self.ham_yok:
            g["title"].pop("raw")
            g["content"].pop("raw")
        return g

    @staticmethod
    def _govde_tam(kimlik, n):
        return {"id": kimlik, "status": n.get("status", "publish"), "link": n.get("link", ""),
                "title": {"raw": n.get("title", ""), "rendered": n.get("title", "")},
                "content": {"raw": n.get("content", ""), "rendered": n.get("content", ""),
                            "protected": False},
                "meta": dict(n.get("meta", {}))}

    def get(self, url, params=None, timeout=None, allow_redirects=True, headers=None):
        self.istekler.append(("GET", url, params))
        yol = self._rest_yolu(url)
        if yol is None:
            return SahteYanit(200, None, url, {"Content-Type": "text/html"}, metin="<html>Ana sayfa</html>")
        hata = self._hata(url)
        if hata:
            return hata
        if yol.endswith("/wp-json/wp/v2/users/me"):
            return SahteYanit(200, {"id": 1, "capabilities": {"unfiltered_html": self.unfiltered_html}}, url)
        m = _NESNE.search(yol)
        if m:
            anahtar = (m.group(1), int(m.group(2)))
            if self.get_durumlari:
                zorla = self.get_durumlari.pop(0)
                if zorla:
                    return SahteYanit(zorla, {"code": "x", "message": "Sunucu hatası"}, url)
            if anahtar not in self.nesneler:
                return SahteYanit(404, {"code": "rest_post_invalid_id", "message": "Geçersiz yazı kimliği."}, url)
            if self.html_govde:
                return SahteYanit(200, None, url, {"Content-Type": "text/html"}, metin="<html>Giriş yapın</html>")
            return SahteYanit(200, self._govde(anahtar[1], self.nesneler[anahtar]), url)
        m = _LISTE.search(yol)
        if m:
            p = params or {}
            sonuc = []
            for (tur, kimlik), n in self.nesneler.items():
                if tur != m.group(1):
                    continue
                if p.get("slug") and unquote(n.get("link", "").rstrip("/").rsplit("/", 1)[-1]) != p["slug"]:
                    continue
                if p.get("status") and n.get("status", "publish") != p["status"]:
                    continue
                sonuc.append(self._govde(kimlik, n))
            return SahteYanit(200, sonuc, url)
        return SahteYanit(404, {"code": "rest_no_route", "message": "Rota yok"}, url)

    def post(self, url, json=None, timeout=None, allow_redirects=True):
        self.istekler.append(("POST", url, json))
        self.post_secenekleri.append(allow_redirects)
        hata = self._hata(url)
        if hata:
            return hata
        if self.yonlendir:
            return SahteYanit(302, None, url, {"Location": self.yonlendir}, metin="")
        if self.post_durumlari:
            zorla = self.post_durumlari.pop(0)
            if zorla:
                return SahteYanit(zorla, {"code": "x", "message": "Sunucu hatası"}, url)
        m = _NESNE.search(self._rest_yolu(url) or "")
        anahtar = (m.group(1), int(m.group(2))) if m else None
        if anahtar not in self.nesneler:
            return SahteYanit(404, {"code": "rest_post_invalid_id", "message": "Geçersiz yazı kimliği."}, url)
        n = self.nesneler[anahtar]
        for alan, deger in (json or {}).items():
            if alan == "meta":
                for k, v in deger.items():
                    n.setdefault("meta", {})[k] = self._norm("meta/" + k, v)
            elif alan in ("title", "content"):
                n[alan] = self._norm(alan, deger)
        if self.sonra_post:
            kanca, self.sonra_post = self.sonra_post, None
            kanca()
        if self.kaydet_sonra_hata:
            hata = self.kaydet_sonra_hata.pop(0)
            if hata == "zaman_asimi":
                raise requests.Timeout("zaman asimi")
            if hata == "yonlendir":
                return SahteYanit(302, None, url, {"Location": "https://kul:SIR123@site.test/giris/"}, metin="")
            if hata == "uyari":
                return SahteYanit(200, None, url, metin="<b>Notice</b>: x\n" + _json.dumps({"id": anahtar[1]}))
            if hata:
                return SahteYanit(hata, {"code": "x", "message": "Sunucu hatası"}, url)
        return SahteYanit(200, self._govde(anahtar[1], n), url)

    def _norm(self, alan, deger):
        return self.normalize(alan, deger) if self.normalize else deger
