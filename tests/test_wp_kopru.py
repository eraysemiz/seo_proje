from types import SimpleNamespace

import pytest
import requests

from seo_app import duzeltme, wp_kopru
from seo_app.wordpress import WordPressAdaptoru, WordPressHatasi
from wp_sahte import SahteYanit


SITE = "https://site.test"
KUCUK_YOL = "wp/pages/12/kopru/canonical"
SITE_YOL = "wp/site/0/kopru/robots_txt"


class SahteKopru:
    def __init__(self, value=""):
        self.value = value
        self.revision = 0
        self.status = "publish"
        self.posts = []
        self.yetki = 200
        self.outcome = ""

    def get(self, url, **kwargs):
        assert "/wp-json/seo-denetim/v1/alan/" in url
        return SahteYanit(self.yetki, {
            "value": self.value, "revision": self.revision, "status": self.status, "writable": True,
        })

    def post(self, url, json, **kwargs):
        self.posts.append((url, json))
        assert not kwargs["allow_redirects"]
        if self.outcome == "raced":
            self.value = SITE + "/editor/"
            self.revision += 1
        if (json["expected"], json["revision"]) != (self.value, self.revision):
            return SahteYanit(409, {"message": "revision conflict"})
        self.value = json["value"]
        self.revision += 1
        if self.outcome == "timeout":
            raise requests.Timeout()
        if self.outcome == "changed":
            self.value = SITE + "/editor/"
            self.revision += 1
            raise requests.Timeout()
        return self.get(url)


def adaptor(oturum, yollar=()):
    return WordPressAdaptoru(SITE, "admin", "SAHTE-PAROLA", alanlar=yollar, oturum=oturum)


@pytest.mark.parametrize("yol,son", [(KUCUK_YOL, SITE + "/page/"), (SITE_YOL, "User-agent: *")])
def test_kopru_yedek_yaz_ve_geri_al(tmp_path, yol, son):
    sahte = SahteKopru()
    a = adaptor(sahte, [yol])
    assert a.alan_yazilabilir_mi(yol) and a.oku(yol) == b""
    yedek = tmp_path / "yedek"
    a.yedekle(yedek)
    assert a.yaz(yol, son.encode()) == son.encode()
    assert sahte.value == son and sahte.posts[0][1] == {"value": son, "expected": "", "revision": 0}

    from seo_app.yazma import ozet_hash

    sonuc = adaptor(sahte).geri_al(yedek, {yol: ozet_hash(son.encode())})
    assert sonuc["eslesiyor"] and sahte.value == "" and sahte.revision == 2


def test_kopru_olmayan_site_mevcut_akisi_korur():
    sahte = SahteKopru()
    sahte.yetki = 404
    assert not adaptor(sahte).alan_yazilabilir_mi(KUCUK_YOL)


@pytest.mark.parametrize("outcome", ["raced", "changed"])
def test_kopru_sonraki_editor_degisikligini_ezmez(outcome):
    sahte = SahteKopru()
    a = adaptor(sahte)
    a.oku(KUCUK_YOL)
    sahte.outcome = outcome
    with pytest.raises(WordPressHatasi):
        a.yaz(KUCUK_YOL, (SITE + "/page/").encode())
    assert len(sahte.posts) == 1 and sahte.value == SITE + "/editor/"


def test_kopru_zaman_asiminda_revizyona_sahiplik_atamaz():
    sahte = SahteKopru()
    sahte.outcome = "timeout"
    a = adaptor(sahte)
    with pytest.raises(WordPressHatasi, match="doğrulanamadı"):
        a.yaz(KUCUK_YOL, b"https://site.test/page/")
    assert len(sahte.posts) == 1 and not a.kopru_yazilan_revizyonlar


def test_geri_alma_ayni_deger_baska_revizyonda_ise_yazmaz(tmp_path):
    sahte = SahteKopru()
    a = adaptor(sahte, [KUCUK_YOL])
    a.yedekle(tmp_path / "yedek")
    a.yaz(KUCUK_YOL, b"https://site.test/page/")
    revizyonlar = a.kopru_yazilan_revizyonlar
    sahte.revision += 2
    yeniden = adaptor(sahte)
    yeniden.kopru_beklenen_revizyonlar = revizyonlar
    from seo_app.yazma import ozet_hash
    sonuc = yeniden.geri_al(tmp_path / "yedek", {KUCUK_YOL: ozet_hash(b"https://site.test/page/")})
    assert not sonuc["eslesiyor"] and "revizyonu" in sonuc["atlanan"][0]["neden"]
    assert len(sahte.posts) == 1


def _og(*gorseller):
    html = "<html><head><title>Çay</title></head><body>" + "".join(
        f'<img src="{g}">' for g in gorseller) + "</body></html>"
    sayfa = duzeltme.Sayfa("wp/pages/12/title", html, SITE + "/cay/", {"sorunlar": []})
    return wp_kopru.sayfa_degeri("og", sayfa, SITE + "/cay/")


def test_og_onerisi_sayfadaki_ilk_uygun_gorseli_icerir():
    assert _og("/logo.svg", "/wp-content/cay.png")["image"] == SITE + "/wp-content/cay.png"


def test_og_gorsel_adresi_koprunun_kabul_edecegi_bicimde():
    # icerik_url ASCII disi karakter, bosluk, tirnak ve parca iceren adresi, dolayisiyla tum OG degerini reddeder
    assert _og("/wp-content/çay's bardak.png#x")["image"] == SITE + "/wp-content/%C3%A7ay%27s%20bardak.png"


def test_og_gorseli_baska_siteden_alinmaz():
    assert "image" not in _og("https://secure.gravatar.com/avatar/1.png")


def test_og_gorseli_yoksa_diger_alanlar_onerilir():
    assert _og() == {"title": "Çay", "url": SITE + "/cay/", "type": "website"}


def _kopru_onerisi(alan, kayitli, istek):
    eklenen = []
    a = adaptor(SahteKopru(kayitli))
    p = SimpleNamespace(adaptor=a, metin=lambda yol: a.oku(yol).decode(),
                        ekle=lambda *args, **kw: eklenen.append(args) or {})
    assert wp_kopru.oneri(p, "wp/site/0/", alan, istek, SITE)
    return eklenen


@pytest.mark.parametrize("alan,kayitli,istek", [
    ("robots_txt", "User-agent: *\nDisallow: /a/\n", "User-agent: *\r\nDisallow: /a/"),
    ("redirects", '{"/a/":"/c/","/b/":"/c/"}', {"/b/": "/c/", "/a/": "/c/"}),
    ("defer", '["a","b"]', ["b", "a", "b"]),
    ("sitemap", '{"exclude_post_types":["page","post"],"include_users":false}',
     {"include_users": False, "exclude_post_types": ["post", "page"]}),
])
def test_koprunun_normallestirdigi_deger_yeniden_onerilmez(alan, kayitli, istek):
    assert _kopru_onerisi(alan, kayitli, istek) == []


@pytest.mark.parametrize("alan,kayitli,istek", [
    ("robots_txt", "User-agent: *\nDisallow: /a/\n", "User-agent: *\nDisallow: /b/"),
    ("robots_txt", "User-agent: *\n", ""),
    ("redirects", '{"/a/":"/c/"}', {"/a/": "/d/"}),
    ("defer", '["a"]', ""),
])
def test_koprude_gercekten_degisen_deger_onerilir(alan, kayitli, istek):
    assert len(_kopru_onerisi(alan, kayitli, istek)) == 1
