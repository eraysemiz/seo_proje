import pytest
import requests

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
