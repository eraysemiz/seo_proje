import json
from pathlib import Path

import pytest

from seo_app import yazma
from seo_app.yazma import YolGuvenligiHatasi, ozet_hash
from seo_app.wordpress import WordPressAdaptoru, WordPressHatasi
from wp_sahte import SahteWP, SahteYanit

PAROLA = "gizli-uygulama-parolasi-123"
SITE = "http://site.test"
API = SITE + "/wp-json/wp/v2"


def _sahte(**ayar):
    return SahteWP(nesneler={
        ("pages", 12): {"title": "Hakkımızda", "content": "<p>Merhaba</p>", "status": "publish",
                        "link": SITE + "/hakkimizda/",
                        "meta": {"_yoast_wpseo_metadesc": "Eski açıklama", "_yoast_wpseo_title": "Eski SEO"}},
        ("posts", 7): {"title": "Yazı", "content": "<p>x</p>", "status": "draft",
                       "link": SITE + "/yazi/", "meta": {}},
    }, **ayar)


def _son_post(s):
    return [i for i in s.istekler if i[0] == "POST"][-1]


def _a(sahte=None, **kw):
    sahte = sahte or _sahte()
    return WordPressAdaptoru(SITE, "editor", PAROLA, oturum=sahte, **kw), sahte


def test_tanimda_parola_yok():
    a, _ = _a()
    t = json.dumps(a.tanim())
    assert "parola" not in t and PAROLA not in t
    assert a.tanim() == {"tur": "wordpress", "site": SITE, "kullanici": "editor"}


def test_oturum_auth_ve_url_parolasiz():
    a, s = _a()
    a.oku("wp/pages/12/title")
    assert s.auth == ("editor", PAROLA)
    assert all(PAROLA not in str(i) for i in s.istekler)


@pytest.mark.parametrize("durum", [302, 403])
def test_sunucunun_yansittigi_parola_hatada_yok(monkeypatch, durum):
    from base64 import b64encode

    a, s = _a()
    temel_kimlik = b64encode(("editor:" + PAROLA).encode()).decode("ascii")
    ileti = PAROLA + " Basic " + temel_kimlik

    def get(url, **_):
        return SahteYanit(durum, {"message": ileti}, url, {"Location": SITE + "/" + ileti})

    monkeypatch.setattr(s, "get", get)
    with pytest.raises(WordPressHatasi) as hata:
        a.oku("wp/pages/12/title")
    assert PAROLA not in str(hata.value) and temel_kimlik not in str(hata.value)


def test_http_yerel_disi_reddedilir():
    with pytest.raises(YolGuvenligiHatasi):
        WordPressAdaptoru("http://ornek.com", "u", "p")


def test_https_her_yerde_kabul_ve_sondaki_slash_atilir():
    a = WordPressAdaptoru("https://ornek.com/", "u", "p", oturum=SahteWP())
    assert a.tanim()["site"] == "https://ornek.com"


def test_gecersiz_adres_semasi():
    with pytest.raises(YolGuvenligiHatasi):
        WordPressAdaptoru("ftp://site.test", "u", "p")


def test_http_yerel_kabul():
    for ana in ("localhost", "127.0.0.1", "a.localhost", "site.test", "x.local"):
        WordPressAdaptoru("http://" + ana, "u", "p", oturum=SahteWP())
    WordPressAdaptoru("http://site.test", "u", "p", oturum=SahteWP())


def test_oku_title_raw():
    a, _ = _a()
    assert a.oku("wp/pages/12/title") == "Hakkımızda".encode()


def test_oku_icerik_ve_meta():
    a, _ = _a()
    assert a.oku("wp/pages/12/content.html") == b"<p>Merhaba</p>"
    assert a.oku("wp/pages/12/meta/_yoast_wpseo_metadesc") == "Eski açıklama".encode()


def test_oku_onbellekli():
    a, s = _a()
    a.oku("wp/pages/12/title")
    a.oku("wp/pages/12/content.html")
    assert len([i for i in s.istekler if i[0] == "GET"]) == 1


@pytest.mark.parametrize("yol", ["wp/../x", "/wp/pages/12/title", "wp/pages/x/title", "wp/pages/12/slug",
                                 "wp/media/12/title", "wp/pages/12/meta/", "wp/pages/12/meta/a/b", "",
                                 "wp/pages/12/title/ek"])
def test_gecersiz_yol(yol):
    a, _ = _a()
    with pytest.raises(YolGuvenligiHatasi):
        a.oku(yol)


def test_yaz_title_dogru_istek():
    a, s = _a()
    donen = a.yaz("wp/pages/12/title", "Yeni".encode())
    assert donen == b"Yeni"
    assert _son_post(s) == ("POST", API + "/pages/12", {"title": "Yeni"})
    assert a.oku("wp/pages/12/title") == b"Yeni"      # onbellek gecersizlendi


def test_yaz_once_taze_degeri_okur():
    a, s = _a()
    a.oku("wp/pages/12/content.html")                # nesne onbellekte; title'in kendisi okunmadi
    s.nesneler[("pages", 12)]["title"] = "Elle değişti"
    s.normalize = lambda alan, v: "BUDANDI" if v == "Yeni" else v
    with pytest.raises(WordPressHatasi):
        a.yaz("wp/pages/12/title", b"Yeni")
    # geri yazilan, onbellekteki degil, POST oncesi taze okunan degerdir
    assert _son_post(s)[2] == {"title": "Elle değişti"}
    assert s.nesneler[("pages", 12)]["title"] == "Elle değişti"


def test_yaz_icerik():
    a, s = _a()
    assert a.yaz("wp/pages/12/content.html", "<p>Yeni</p>".encode()) == b"<p>Yeni</p>"
    assert _son_post(s) == ("POST", API + "/pages/12", {"content": "<p>Yeni</p>"})


def test_yaz_meta():
    a, s = _a()
    a.yaz("wp/pages/12/meta/_yoast_wpseo_metadesc", "Yeni açıklama".encode())
    assert _son_post(s) == ("POST", API + "/pages/12", {"meta": {"_yoast_wpseo_metadesc": "Yeni açıklama"}})


def test_yaz_yazilamayan_meta_reddedilir():
    a, s = _a()
    with pytest.raises(WordPressHatasi):
        a.yaz("wp/pages/12/meta/olmayan", b"x")
    assert not [i for i in s.istekler if i[0] == "POST"]


def test_kayit_farki_geri_alinir():
    # yalnizca gonderilen yeni degeri budar; eski deger geri yazilirken bozulmaz
    s = _sahte(normalize=lambda alan, v: v[:3] if v != "Hakkımızda" else v)
    a, _ = _a(s)
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/title", "Yeni başlık".encode())
    assert "WordPress içeriği kaydederken değiştirdi; değişiklik geri alındı" in str(h.value)
    posts = [i for i in s.istekler if i[0] == "POST"]
    assert posts[-1][2] == {"title": "Hakkımızda"}
    assert s.nesneler[("pages", 12)]["title"] == "Hakkımızda"
    assert a.oku("wp/pages/12/title") == "Hakkımızda".encode()


def test_yetki_hatasi_wordpress_hatasi():
    s = _sahte(yetki=401)
    a, _ = _a(s)
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/title", b"Yeni")
    assert PAROLA not in str(h.value)
    assert "401" in str(h.value) and "Yetkisiz istek" in str(h.value)
    assert isinstance(h.value, OSError)


def test_var_mi():
    a, _ = _a()
    assert a.var_mi("wp/pages/99/title") is False
    assert a.var_mi("wp/pages/12/title") is True
    assert a.var_mi("wp/pages/12/meta/olmayan") is False


def test_meta_yazilabilirlik():
    a, _ = _a()
    assert a.alan_yazilabilir_mi("wp/pages/12/title") is True
    assert a.alan_yazilabilir_mi("wp/pages/12/content.html") is True
    assert a.alan_yazilabilir_mi("wp/pages/12/meta/_yoast_wpseo_metadesc") is True
    assert a.alan_yazilabilir_mi("wp/pages/12/meta/rank_math_title") is False


def test_seo_alanlari_yoast_ve_rankmath():
    s = _sahte()
    s.nesneler[("pages", 13)] = {"title": "R", "content": "", "status": "publish", "link": SITE + "/r/",
                                 "meta": {"rank_math_title": "t", "rank_math_description": "d"}}
    s.nesneler[("pages", 14)] = {"title": "Y", "content": "", "status": "publish", "link": SITE + "/y/",
                                 "meta": {}}
    a, _ = _a(s)
    assert a.seo_alanlari("pages", 12) == {"title": "meta/_yoast_wpseo_title",
                                            "meta_description": "meta/_yoast_wpseo_metadesc"}
    assert a.seo_alanlari("pages", 13) == {"title": "meta/rank_math_title",
                                            "meta_description": "meta/rank_math_description"}
    assert a.seo_alanlari("pages", 14) == {"title": None, "meta_description": None}


def test_seo_alanlari_jetpack_ve_yoast_onceligi():
    s = _sahte()
    jetpack = {"jetpack_seo_html_title": "", "advanced_seo_description": ""}
    s.nesneler[("pages", 15)] = {"title": "J", "content": "", "status": "publish", "link": SITE + "/j/",
                                 "meta": dict(jetpack)}
    s.nesneler[("pages", 16)] = {"title": "K", "content": "", "status": "publish", "link": SITE + "/k/",
                                 "meta": {**jetpack, "_yoast_wpseo_title": "", "_yoast_wpseo_metadesc": ""}}
    a, _ = _a(s)
    assert a.seo_alanlari("pages", 15) == {"title": "meta/jetpack_seo_html_title",
                                            "meta_description": "meta/advanced_seo_description"}
    assert a.seo_alanlari("pages", 16) == {"title": "meta/_yoast_wpseo_title",
                                            "meta_description": "meta/_yoast_wpseo_metadesc"}


def test_sayfa_bul_alternate_link():
    a, _ = _a()
    html = ('<html><head><link rel="alternate" type="application/json" '
            'href="http://site.test/wp-json/wp/v2/pages/12"></head></html>')
    assert a.sayfa_bul(SITE + "/baska-adres/", html) == ("pages", 12)


def test_sayfa_bul_slug_ve_link_eslesmesi():
    a, s = _a()
    assert a.sayfa_bul(SITE + "/hakkimizda/", "<html></html>") == ("pages", 12)
    assert a.sayfa_bul("http://www.site.test/hakkimizda", "<html></html>") == ("pages", 12)
    gets = [i for i in s.istekler if i[0] == "GET" and i[2] and "slug" in i[2]]
    assert gets[0][2] == {"slug": "hakkimizda", "context": "edit", "status": "publish"}
    # slug ayni ama link farkli (baska bir yol altinda) -> eslesmez
    assert a.sayfa_bul(SITE + "/baska/hakkimizda/", "<html></html>") is None


def test_sayfa_bul_taslak_none():
    a, _ = _a()
    html = '<link rel="alternate" type="application/json" href="http://site.test/wp-json/wp/v2/posts/7">'
    assert a.sayfa_bul(SITE + "/yazi/", html) is None
    assert a.sayfa_bul(SITE + "/yazi/", "<html></html>") is None


def test_sayfa_bul_bulunamayan_none():
    a, _ = _a()
    assert a.sayfa_bul(SITE + "/yok/", "<html></html>") is None


def test_icerik_yazabilir_mi_unfiltered_html():
    a, s = _a()
    assert a.icerik_yazabilir_mi() is True
    s.unfiltered_html = False
    a2, _ = _a(s)
    assert a2.icerik_yazabilir_mi() is False
    assert s.istekler[-1][2] == {"context": "edit"}


def test_listele_alanlar_ve_okunanlar():
    a, _ = _a(alanlar=("wp/pages/12/title",))
    assert a.listele() == ["wp/pages/12/title"]
    a.oku("wp/pages/12/content.html")
    assert a.listele() == ["wp/pages/12/content.html", "wp/pages/12/title"]


def test_alanlarda_gecersiz_yol_reddedilir():
    with pytest.raises(YolGuvenligiHatasi):
        WordPressAdaptoru(SITE, "u", "p", alanlar=("../x",), oturum=SahteWP())


def test_adaptor_olustur_wordpress():
    a = yazma.adaptor_olustur("wordpress", site_url=SITE, kullanici="u", parola="p", oturum=SahteWP())
    assert isinstance(a, WordPressAdaptoru)
    with pytest.raises(NotImplementedError) as h:
        yazma.adaptor_olustur("ftp")
    assert "wordpress" in str(h.value) and "yerel" in str(h.value)


# --- inceleme turu 1 ---------------------------------------------------------------------------
GERI_ALINAMADI = ("WordPress içeriği kaydederken değiştirdi ve değişiklik geri ALINAMADI; "
                  "alan şu an WordPress'in kaydettiği değerde")


def test_geri_yazma_500_ise_geri_alinamadi():
    s = _sahte(normalize=lambda alan, v: v[:3] if v != "Hakkımızda" else v)
    s.post_durumlari = [None, 500]            # ilk POST kaydolur (budanir), geri yazma 500
    a, _ = _a(s)
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/title", "Yeni başlık".encode())
    assert str(h.value) == GERI_ALINAMADI
    assert s.nesneler[("pages", 12)]["title"] == "Yen"


def test_geri_yazma_basarili_ama_eski_deger_de_bozulursa_geri_alinamadi():
    s = _sahte(normalize=lambda alan, v: v[:3])      # eski deger geri yazilirken de budanir
    a, _ = _a(s)
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/title", "Yeni başlık".encode())
    assert str(h.value) == GERI_ALINAMADI
    assert "geri alındı" not in str(h.value)


def test_ilk_geri_okuma_basarisizsa_okuma_bir_kez_daha_denenir():
    s = _sahte()
    s.get_durumlari = [None, 500]              # taze okuma tamam, POST sonrasi ilk geri okuma 500
    a, _ = _a(s)
    assert a.yaz("wp/pages/12/title", b"Yeni") == b"Yeni"
    assert [i[2] for i in s.istekler if i[0] == "POST"] == [{"title": "Yeni"}]


def test_ham_deger_yoksa_post_gonderilmez():
    s = _sahte()
    s.ham_yok = True
    a, _ = _a(s)
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/title", b"Yeni")
    assert "context=edit yanıtında ham değer yok" in str(h.value)
    assert not [i for i in s.istekler if i[0] == "POST"]
    with pytest.raises(WordPressHatasi):
        a.oku("wp/pages/12/content.html")


@pytest.mark.parametrize("link", ["https://site.test/hakk%c4%b1m%c4%b1zda/", "https://site.test/hakk%C4%B1m%C4%B1zda/",
                                  "https://site.test/hakkımızda/"])
def test_sayfa_bul_turkce_slug(link):
    s = _sahte()
    s.nesneler[("pages", 20)] = {"title": "T", "content": "", "status": "publish", "link": link, "meta": {}}
    a = WordPressAdaptoru("https://site.test", "u", "p", oturum=s)
    for taranan in ("https://site.test/hakkımızda/", "https://site.test/hakk%C4%B1m%C4%B1zda/",
                    "https://site.test/hakk%c4%b1m%c4%b1zda"):
        assert a.sayfa_bul(taranan, "<html></html>") == ("pages", 20)


def test_json_olmayan_200_govdesi_wordpress_hatasi():
    s = _sahte()
    s.html_govde = True
    a, _ = _a(s)
    with pytest.raises(WordPressHatasi):
        a.oku("wp/pages/12/title")


def test_post_yonlendirmesi_hata_ve_hedef_adi():
    s = _sahte()
    a, _ = _a(s)
    a.oku("wp/pages/12/title")
    s.yonlendir = "https://site.test/giris/"
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/title", b"Yeni")
    assert "https://site.test/giris/" in str(h.value) and "302" in str(h.value)
    assert "yazma yapılmadı" not in str(h.value) and "istek tamamlanmadı" in str(h.value)
    assert s.post_secenekleri and all(x is False for x in s.post_secenekleri)
    assert s.nesneler[("pages", 12)]["title"] == "Hakkımızda"


def test_adreste_kimlik_bilgisi_once_denetlenir_ve_yansitilmaz():
    for adres in ("ftp://kullanici:SIR123@site.test", "https://kullanici:SIR123@site.test",
                  "http://kullanici:SIR123@ornek.com"):
        with pytest.raises(YolGuvenligiHatasi) as h:
            WordPressAdaptoru(adres, "u", "p")
        assert "SIR123" not in str(h.value) and "kullanici" not in str(h.value)


@pytest.mark.parametrize("yol", ["wp/pages/12/title\n", "wp/pages/12/meta/abc\n", "wp/pages/12/content.html\n"])
def test_yolda_sondaki_satir_sonu_reddedilir(yol):
    a, _ = _a()
    with pytest.raises(YolGuvenligiHatasi):
        a.oku(yol)


@pytest.mark.parametrize("yol", ["wp/pages/12/meta/..", "wp/pages/12/meta/.", "wp/pages/12/meta/a:b",
                                 "wp/pages/12/meta/a b", "wp/pages/12/meta/a?b", "wp/pages/12/meta/a*"])
def test_meta_anahtari_yalniz_guvenli_karakter(yol):
    a, _ = _a()
    with pytest.raises(YolGuvenligiHatasi):
        a.oku(yol)
    a.oku("wp/pages/12/meta/_yoast_wpseo_metadesc")


def test_sayfa_bul_yabanci_hostlu_alternate_yok_sayilir():
    a, s = _a()
    html = '<link rel="alternate" type="application/json" href="https://baska.example/wp-json/wp/v2/pages/12">'
    assert a.sayfa_bul(SITE + "/yok/", html) is None
    assert not [i for i in s.istekler if "baska.example" in i[1]]
    # yabanci baglanti atlanir, slug yedegi yine calisir
    assert a.sayfa_bul(SITE + "/hakkimizda/", html) == ("pages", 12)
    # gorece adres kabul edilir
    gorece = '<link rel="alternate" type="application/json" href="/wp-json/wp/v2/pages/12">'
    assert a.sayfa_bul(SITE + "/baska/", gorece) == ("pages", 12)


def test_yazda_meta_anahtari_post_sonrasi_kaybolursa_wordpress_hatasi():
    a, s = _a()
    meta = s.nesneler[("pages", 12)]["meta"]
    s.sonra_post = lambda: meta.pop("_yoast_wpseo_metadesc")
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/meta/_yoast_wpseo_metadesc", b"x")
    assert h.value.belirsiz is True and "doğrulanamadı" in str(h.value)
    assert [i[2] for i in s.istekler if i[0] == "POST"] == [{"meta": {"_yoast_wpseo_metadesc": "x"}}]


# --- inceleme turu 2 ---------------------------------------------------------------------------
@pytest.mark.parametrize("hata", ["zaman_asimi", 500, "yonlendir", "uyari"])
def test_ilk_post_kayittan_sonra_hata_verse_de_deger_yeni_ise_basarili(hata):
    s = _sahte()
    s.kaydet_sonra_hata = [hata]
    a, _ = _a(s)
    assert a.yaz("wp/pages/12/title", "Yeni".encode()) == b"Yeni"
    assert s.nesneler[("pages", 12)]["title"] == "Yeni"
    assert len([i for i in s.istekler if i[0] == "POST"]) == 1      # geri yazma yok


def test_ilk_post_500_hicbir_sey_kaydedilmediyse_ozgun_hata():
    s = _sahte()
    s.post_durumlari = [500]
    a, _ = _a(s)
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/title", b"Yeni")
    assert h.value.durum == 500 and "Sunucu hatası" in str(h.value)
    assert len([i for i in s.istekler if i[0] == "POST"]) == 1


def test_ilk_post_zaman_asimi_kaydedilmediyse_ozgun_hata():
    s = _sahte()

    def patla(*a, **k):
        raise __import__("requests").Timeout("x")
    s.post = patla
    a, _ = _a(s)
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/title", b"Yeni")
    assert "ulaşılamadı" in str(h.value)


def test_ilk_post_hata_ve_baska_deger_kaydedildiyse_geri_yazilir():
    s = _sahte(normalize=lambda alan, v: v[:3] if v != "Hakkımızda" else v)
    s.kaydet_sonra_hata = [500]
    a, _ = _a(s)
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/title", "Yeni başlık".encode())
    assert "geri alındı" in str(h.value) and h.value.__cause__ is not None
    assert s.nesneler[("pages", 12)]["title"] == "Hakkımızda"


def test_ilk_post_4xx_hemen_basarisiz_geri_okuma_yok():
    s = _sahte()
    s.post_durumlari = [403]
    a, _ = _a(s)
    gets_once = len([i for i in s.istekler if i[0] == "GET"])
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/title", b"Yeni")
    assert h.value.durum == 403
    assert len([i for i in s.istekler if i[0] == "GET"]) == gets_once + 1   # yalniz POST oncesi taze okuma


def test_notice_ile_basliyan_post_govdesi_json_zorunlu_degil_ama_get_zorunlu():
    s = _sahte()
    s.kaydet_sonra_hata = ["uyari"]
    a, _ = _a(s)
    a.yaz("wp/pages/12/title", b"Yeni")        # hata atmaz


def test_ana_sayfa_www_ve_wwwsiz_alternate_link():
    s = _sahte()
    s.nesneler[("pages", 2)] = {"title": "Ana", "content": "", "status": "publish", "link": "https://ornek.com/",
                                "meta": {}}
    a = WordPressAdaptoru("https://www.ornek.com", "u", "p", oturum=s)
    link = '<link rel="alternate" type="application/json" href="https://ornek.com/wp-json/wp/v2/pages/2">'
    assert a.sayfa_bul("https://ornek.com/", link) == ("pages", 2)
    b = WordPressAdaptoru("https://ornek.com", "u", "p", oturum=s)
    link2 = '<link rel="alternate" type="application/json" href="https://www.ornek.com/wp-json/wp/v2/pages/2">'
    assert b.sayfa_bul("https://www.ornek.com/", link2) == ("pages", 2)
    yabanci = '<link rel="alternate" type="application/json" href="https://baska.example/wp-json/wp/v2/pages/2">'
    assert b.sayfa_bul("https://ornek.com/", yabanci) is None


@pytest.mark.parametrize("adres", ["user:SIR123@example.com", "https:/user:SIR123@example.com",
                                   "ftp://user:SIR123@example.com", "http://user:SIR123@example.com",
                                   "http://user@ornek.com"])
def test_adres_hatalari_adresi_hic_yansitmaz(adres):
    with pytest.raises(YolGuvenligiHatasi) as h:
        WordPressAdaptoru(adres, "u", "p")
    assert "SIR123" not in str(h.value) and "user" not in str(h.value) and "example.com" not in str(h.value)


def test_yonlendirme_hedefindeki_kimlik_bilgisi_gizlenir():
    s = _sahte()
    s.kaydet_sonra_hata = ["yonlendir"]
    s.normalize = lambda alan, v: v[:3]        # kayit bozuk: ozgun yonlendirme hatasi degil revert yolu
    a, _ = _a(s)
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/title", "Yeni başlık".encode())
    ileti = str(h.value) + str(h.value.__cause__)
    assert "SIR123" not in ileti
    assert "site.test/giris" in str(h.value.__cause__)


def test_son_okuma_basarisizsa_deger_dogrulanamadi_denir():
    s = _sahte(normalize=lambda alan, v: v[:3] if v != "Hakkımızda" else v)
    s.get_durumlari = [None, None, 500, 500]   # taze, ilk geri okuma tamam; revert sonrasi iki okuma da 500
    s.post_durumlari = [None, 500]             # revert POST'u da basarisiz
    a, _ = _a(s)
    with pytest.raises(WordPressHatasi) as h:
        a.yaz("wp/pages/12/title", "Yeni başlık".encode())
    assert "geri ALINAMADI" in str(h.value) and "doğrulanamadı" in str(h.value)
    assert "kaydettiği değerde" not in str(h.value)


def test_bozuk_alternate_baglantisi_atlanir():
    a, _ = _a()
    html = ('<link rel="alternate" type="application/json" href="http://[x/wp-json/wp/v2/pages/12">')
    assert a.sayfa_bul(SITE + "/hakkimizda/", html) == ("pages", 12)      # slug yedegine duser


# --- Gorev 3: yedek, geri alma, kayip guncelleme korumasi --------------------------------------
T12 = "wp/pages/12/title"
I12 = "wp/pages/12/content.html"
M12 = "wp/pages/12/meta/_yoast_wpseo_metadesc"
T7 = "wp/posts/7/title"
DEGISMIS = "alan okunduktan sonra WordPress'te değişmiş; üzerine yazılmadı"
ARACIN_DEGIL = "alanın şu anki değeri aracın son yazdığı değer değil; üzerine yazılmadı"


def _postlar(s):
    return [i for i in s.istekler if i[0] == "POST"]


def _yedekli(tmp_path, *alanlar, sahte=None):
    """Yedegi alinmis (a, sahte, yedek klasoru)."""
    a, s = _a(sahte, alanlar=alanlar)
    s.nesneler[("posts", 7)]["status"] = "publish"     # taslaga yazilmaz (R14)
    a.yedekle(tmp_path / "yedek")
    return a, s, tmp_path / "yedek"


def _yaz_kaydet(a, yol, veri):
    a.oku(yol)
    return {yol: ozet_hash(a.yaz(yol, veri))}


def test_yedek_duzeni(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12, I12, M12)
    assert (yedek / "dosyalar" / "wp" / "pages" / "12" / "title").read_bytes() == "Hakkımızda".encode()
    bilgi = json.loads((yedek / "manifest.json").read_text(encoding="utf-8"))
    assert bilgi["adaptor"] == a.tanim() and bilgi["zaman"]
    assert bilgi["dosyalar"] == {y: ozet_hash(a.oku(y)) for y in (T12, I12, M12)}
    assert PAROLA not in (yedek / "manifest.json").read_text(encoding="utf-8")
    assert not _postlar(s)
    with pytest.raises(FileExistsError):
        a.yedekle(yedek)


def test_yedek_onbellekteki_degil_canli_degeri_alir(tmp_path):
    a, s = _a(alanlar=(T12,))
    a.oku(T12)
    s.nesneler[("pages", 12)]["title"] = "Canlı"
    assert a.yedekle(tmp_path / "y") == {T12: ozet_hash("Canlı".encode())}
    # yedek okumasi cagiranin karari sayilmaz: eski okumaya gore uretilen yazma yine engellenir
    with pytest.raises(WordPressHatasi, match=DEGISMIS):
        a.yaz(T12, b"Yeni")
    assert not _postlar(s)


def test_yedek_yarida_kalirsa_klasor_olusmaz_ve_ikinci_deneme_basarili(tmp_path):
    s = _sahte()
    s.get_durumlari = [None, 500]                     # iki ayri nesne: ikincisinin okumasi basarisiz
    a, _ = _a(s, alanlar=(T12, T7))
    with pytest.raises(WordPressHatasi):
        a.yedekle(tmp_path / "yedek")
    assert not (tmp_path / "yedek").exists()
    assert set(a.yedekle(tmp_path / "yedek")) == {T12, T7}
    assert (tmp_path / "yedek" / "manifest.json").exists()


def test_yedek_diske_yazilirken_yarida_kalirsa_sonraki_deneme_basarili(tmp_path, monkeypatch):
    a, _ = _a(alanlar=(T12, I12))
    asil = Path.write_bytes

    def patla(p, veri):
        if p.name == "title":
            raise OSError("disk dolu")
        return asil(p, veri)
    with monkeypatch.context() as m:
        m.setattr(Path, "write_bytes", patla)
        with pytest.raises(OSError, match="disk dolu"):
            a.yedekle(tmp_path / "yedek")
    assert not (tmp_path / "yedek" / "manifest.json").exists()
    assert len(a.yedekle(tmp_path / "yedek")) == 2


def test_yedekte_bulunmayan_alan_sessizce_atlanmaz(tmp_path):
    a, _ = _a(alanlar=(T12, "wp/pages/99/title"))
    with pytest.raises(FileNotFoundError):
        a.yedekle(tmp_path / "yedek")
    assert not (tmp_path / "yedek").exists()


@pytest.mark.parametrize("eski", ["yok", "bos", "yarim"])
def test_eszamanli_yedek_tamamlanmis_klasoru_degistirmez(tmp_path, monkeypatch, eski):
    hedef = tmp_path / "yedek"
    tanim = {"tur": "yerel"}
    if eski != "yok":
        hedef.mkdir()
    if eski == "bos":
        rmdir = Path.rmdir

        def yaristir_bos(yol):
            monkeypatch.setattr(Path, "rmdir", rmdir)
            yazma.yedek_yaz(hedef, [("sayfa", b"kazanan")], tanim)
            rmdir(yol)

        monkeypatch.setattr(Path, "rmdir", yaristir_bos)
    if eski == "yarim":
        (hedef / "yarim").write_bytes(b"eski")
        asil = yazma.yerine_koy

        def yaristir(kaynak, varis):
            if kaynak == hedef:
                monkeypatch.setattr(yazma, "yerine_koy", asil)
                yazma.yedek_yaz(hedef, [("sayfa", b"kazanan")], tanim)
            asil(kaynak, varis)

        monkeypatch.setattr(yazma, "yerine_koy", yaristir)

    def veriler():
        if eski == "yok":
            yazma.yedek_yaz(hedef, [("sayfa", b"kazanan")], tanim)
        yield "sayfa", b"kaybeden"

    with pytest.raises(FileExistsError):
        yazma.yedek_yaz(hedef, veriler(), tanim)
    assert (hedef / "dosyalar" / "sayfa").read_bytes() == b"kazanan"
    manifest = json.loads((hedef / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["dosyalar"] == {"sayfa": ozet_hash(b"kazanan")}
    if eski == "yarim":
        assert [p.read_bytes() for p in tmp_path.glob("*/yarim")] == [b"eski"]


def test_geri_al_bozuk_meta_diger_alanlari_durdurmaz(tmp_path, monkeypatch):
    a, s, yedek = _yedekli(tmp_path, M12, T7)
    son = {**_yaz_kaydet(a, M12, b"Yeni"), **_yaz_kaydet(a, T7, b"Yeni")}
    asil = s.get

    def get(url, **kw):
        yanit = asil(url, **kw)
        if url.endswith("/pages/12"):
            govde = yanit.json()
            govde["meta"] = ["bozuk"]
            return SahteYanit(200, govde, url)
        return yanit

    monkeypatch.setattr(s, "get", get)
    sonuc = a.geri_al(yedek, son)
    assert [x["yol"] for x in sonuc["atlanan"]] == [M12]
    assert not sonuc["eslesiyor"] and sonuc["geri_yazilan"] == 1
    assert s.nesneler[("posts", 7)]["title"] == "Yazı"


def test_geri_al_alanlari_geri_yazar(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12, I12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    sonuc = a.geri_al(yedek, son)
    assert sonuc == {"eslesiyor": True, "dosya_sayisi": 2, "geri_yazilan": 1, "silinen": [], "atlanan": [],
                     "disarida_degisen": []}
    assert s.nesneler[("pages", 12)]["title"] == "Hakkımızda"
    assert [p[2] for p in _postlar(s)] == [{"title": "Yeni"}, {"title": "Hakkımızda"}]   # degismeyen alana POST yok
    assert "DELETE" not in {i[0] for i in s.istekler}


@pytest.mark.parametrize("deger", ["", "a\r\nb\nc\rd", "İıŞşĞğÜüÖöÇç — ☕", "  bosluk \n"])
@pytest.mark.parametrize("yol,alan", [(I12, "content"), (T12, "title"), (M12, None)])
def test_yedek_ve_geri_alma_bayt_bayt(tmp_path, deger, yol, alan):
    s = _sahte()
    n = s.nesneler[("pages", 12)]
    kap, anahtar = (n, alan) if alan else (n["meta"], "_yoast_wpseo_metadesc")
    kap[anahtar] = deger
    a, _, yedek = _yedekli(tmp_path, yol, sahte=s)
    assert (yedek / "dosyalar" / yol).read_bytes() == deger.encode("utf-8")
    sonuc = a.geri_al(yedek, _yaz_kaydet(a, yol, b"x\r\ny"))
    assert sonuc["eslesiyor"] and sonuc["geri_yazilan"] == 1 and kap[anahtar] == deger


def test_geri_al_sonraki_duzenlemeyi_ezmez(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12, I12)
    son = {**_yaz_kaydet(a, T12, b"Yeni"), **_yaz_kaydet(a, I12, b"<p>Yeni</p>")}
    s.nesneler[("pages", 12)]["title"] = "Elle yazıldı"
    once = len(_postlar(s))
    sonuc = a.geri_al(yedek, son)
    # neden, yaz korumasinin degil geri_al kararinin nedeni: karar onbellekten degil canli degerden verilir
    assert sonuc["atlanan"] == [{"yol": T12, "neden": ARACIN_DEGIL}]
    assert sonuc["eslesiyor"] is False and sonuc["geri_yazilan"] == 1
    assert s.nesneler[("pages", 12)]["title"] == "Elle yazıldı"
    assert s.nesneler[("pages", 12)]["content"] == "<p>Merhaba</p>"
    assert [p[2] for p in _postlar(s)[once:]] == [{"content": "<p>Merhaba</p>"}]


def test_geri_al_elle_yedek_degerine_donmus_alani_atlanan_saymaz(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    s.nesneler[("pages", 12)]["title"] = "Hakkımızda"
    once = len(_postlar(s))
    sonuc = a.geri_al(yedek, son)
    assert sonuc["eslesiyor"] and sonuc["geri_yazilan"] == 0 and len(_postlar(s)) == once


@pytest.mark.parametrize("son", [None, {T12: "0" * 64}, {T12: ["0" * 64]}, {T12: []}])
def test_geri_al_aracin_son_degeri_bilinmiyorsa_atlar(tmp_path, son):
    a, s, yedek = _yedekli(tmp_path, T12)
    _yaz_kaydet(a, T12, b"Yeni")
    once = len(_postlar(s))
    sonuc = a.geri_al(yedek, son)
    assert sonuc["atlanan"] == [{"yol": T12, "neden": ARACIN_DEGIL}] and not sonuc["eslesiyor"]
    assert len(_postlar(s)) == once and s.nesneler[("pages", 12)]["title"] == "Yeni"


def test_geri_al_karar_ile_post_arasindaki_duzenlemeyi_ezmez(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    asil, sayac = s.get, []

    def get(*args, **kw):
        sayac.append(1)
        if len(sayac) == 2:                           # 1: geri_al'in karar okumasi, 2: yaz'in taze okumasi
            s.nesneler[("pages", 12)]["title"] = "Araya girdi"
        return asil(*args, **kw)
    s.get = get
    once = len(_postlar(s))
    sonuc = a.geri_al(yedek, son)
    assert sonuc["atlanan"] == [{"yol": T12, "neden": DEGISMIS}] and len(_postlar(s)) == once
    assert s.nesneler[("pages", 12)]["title"] == "Araya girdi"


@pytest.mark.parametrize("ariza,beklenen", [("okuma_500", "500"), ("silinmis", "bulunamadı"),
                                            ("yazma_403", "403"), ("nesne_degil", "beklenen biçimde değil")])
def test_geri_al_tek_alan_hatasinda_digerleri_surer(tmp_path, ariza, beklenen):
    a, s, yedek = _yedekli(tmp_path, T12, T7)
    son = {**_yaz_kaydet(a, T12, b"Yeni"), **_yaz_kaydet(a, T7, b"Yeni")}
    if ariza == "okuma_500":
        s.get_durumlari = [500]
    elif ariza == "silinmis":
        del s.nesneler[("pages", 12)]
    elif ariza == "yazma_403":
        s.post_durumlari = [403]
    else:
        asil = s.get
        s.get = lambda url, **kw: SahteYanit(200, [], url) if url.endswith("/pages/12") else asil(url, **kw)
    sonuc = a.geri_al(yedek, son)
    assert [x["yol"] for x in sonuc["atlanan"]] == [T12] and not sonuc["eslesiyor"]
    neden = sonuc["atlanan"][0]["neden"]
    assert beklenen in neden and "UYUMSUZ" not in neden
    assert sonuc["geri_yazilan"] == 1 and s.nesneler[("posts", 7)]["title"] == "Yazı"


def test_geri_al_kayit_farki_uyumsuz(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12, I12)
    son = {**_yaz_kaydet(a, T12, b"Yeni"), **_yaz_kaydet(a, I12, b"<p>Yeni</p>")}
    s.normalize = lambda alan, v: "BUDANDI" if v == "Hakkımızda" else v
    sonuc = a.geri_al(yedek, son)
    assert [x["yol"] for x in sonuc["atlanan"]] == [T12] and "UYUMSUZ" in sonuc["atlanan"][0]["neden"]
    assert s.nesneler[("pages", 12)]["title"] == "Yeni"              # aracin degeri yerinde: yeniden denenebilir
    assert s.nesneler[("pages", 12)]["content"] == "<p>Merhaba</p>" and not sonuc["eslesiyor"]
    s.normalize = None
    assert a.geri_al(yedek, son)["eslesiyor"]


def test_geri_al_dogrulanamayan_yazma_uyumsuz_sayilmaz(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    s.get_durumlari = [None, None, 500, 500]          # karar, yaz'in taze okumasi; POST sonrasi iki okuma da 500
    sonuc = a.geri_al(yedek, son)
    assert "doğrulanamadı" in sonuc["atlanan"][0]["neden"] and "UYUMSUZ" not in sonuc["atlanan"][0]["neden"]


def test_geri_al_sonunda_degisen_alan_eslesiyor_sayilmaz(tmp_path):
    # bir alan geri yazilirken (ornegin bir eklenti) baska alani da degistirir: son dogrulama yakalar
    a, s, yedek = _yedekli(tmp_path, T12, T7)
    son = {**_yaz_kaydet(a, T12, b"Yeni"), **_yaz_kaydet(a, T7, b"Yeni")}

    def normalize(alan, v):
        if v == "Yazı":
            s.nesneler[("pages", 12)]["title"] = "Yan etki"
        return v
    s.normalize = normalize
    sonuc = a.geri_al(yedek, son)
    assert sonuc["eslesiyor"] is False and [x["yol"] for x in sonuc["atlanan"]] == [T12]
    assert "UYUMSUZ" not in sonuc["atlanan"][0]["neden"]


def _manifest_degistir(yedek, degistir):
    yol = yedek / "manifest.json"
    bilgi = json.loads(yol.read_text(encoding="utf-8"))
    degistir(bilgi)
    yol.write_text(json.dumps(bilgi), encoding="utf-8")


@pytest.mark.parametrize("alan,deger", [("site", "https://baska.example"), ("kullanici", "baskasi"), ("tur", "yerel")])
def test_baska_siteye_ait_yedek_reddedilir(tmp_path, alan, deger):
    a, s, yedek = _yedekli(tmp_path, T12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    _manifest_degistir(yedek, lambda b: b["adaptor"].update({alan: deger}))
    once = len(s.istekler)
    with pytest.raises(YolGuvenligiHatasi):
        a.geri_al(yedek, son)
    assert len(s.istekler) == once


@pytest.mark.parametrize("bozukluk", ["icerik", "eksik"])
def test_bozuk_yedekte_hicbir_alan_yazilmaz(tmp_path, bozukluk):
    a, s, yedek = _yedekli(tmp_path, T12, T7)          # bozuk olan sirada sonraki alan: once hepsi denetlenir
    son = {**_yaz_kaydet(a, T12, b"Yeni"), **_yaz_kaydet(a, T7, b"Yeni")}
    dosya = yedek / "dosyalar" / T7
    if bozukluk == "icerik":
        dosya.write_bytes(b"kurcalandi")
    else:
        dosya.unlink()
    once = len(s.istekler)
    with pytest.raises(ValueError, match="Yedekteki dosya"):
        a.geri_al(yedek, son)
    assert len(s.istekler) == once


def test_yedekteki_yol_dosya_acilmadan_denetlenir(tmp_path, monkeypatch):
    a, s, yedek = _yedekli(tmp_path, T12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    (tmp_path / "disarida").write_bytes(b"gizli")
    _manifest_degistir(yedek, lambda b: b["dosyalar"].update({"../../disarida": ozet_hash(b"gizli")}))
    once, acilan = len(s.istekler), []
    asil = Path.read_bytes
    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", lambda p: acilan.append(p) or asil(p))
        with pytest.raises(YolGuvenligiHatasi):
            a.geri_al(yedek, son)
    assert not acilan and len(s.istekler) == once


def test_yaz_okunduktan_sonra_degisen_alana_post_gondermez():
    a, s = _a()
    a.oku(T12)
    s.nesneler[("pages", 12)]["title"] = "Elle değişti"
    for _ in range(2):                                               # taze okuma korumayi kaldirmaz
        with pytest.raises(WordPressHatasi) as h:
            a.yaz(T12, b"Yeni")
        assert str(h.value) == DEGISMIS
    a.var_mi(T12)                                                    # varlik sorgusu da karar okumasi sayilmaz
    with pytest.raises(WordPressHatasi, match=DEGISMIS):
        a.yaz(T12, b"Yeni")
    assert not _postlar(s)
    assert a.oku(T12) == "Elle değişti".encode()                     # yeniden okuyup karar veren yazabilir
    assert a.yaz(T12, b"Yeni") == b"Yeni"


def test_yaz_baska_alanin_degismesi_engellemez():
    a, s = _a()
    a.oku(T12)
    s.nesneler[("pages", 12)]["content"] = "<p>Elle</p>"
    s.nesneler[("pages", 12)]["meta"]["_yoast_wpseo_title"] = "Elle"
    assert a.yaz(T12, b"Yeni") == b"Yeni"


def test_yaz_aracin_son_yazdigindan_sonra_degisen_alana_yazmaz():
    a, s = _a()
    a.yaz(T12, b"Bir")                                               # okunmadan yazilan deger de izlenir
    assert a.yaz(T12, b"Iki") == b"Iki"
    s.nesneler[("pages", 12)]["title"] = "Elle"
    once = len(_postlar(s))
    with pytest.raises(WordPressHatasi, match=DEGISMIS):
        a.yaz(T12, b"Uc")
    assert len(_postlar(s)) == once


def test_yaz_baska_alanin_taze_okumasi_korumayi_gizlemez():
    a, s = _a()
    a.oku(T12)
    s.nesneler[("pages", 12)]["title"] = "Elle"
    a.yaz(I12, b"<p>Yeni</p>")                                       # nesne onbellegi yenilendi
    once = len(_postlar(s))
    with pytest.raises(WordPressHatasi, match=DEGISMIS):
        a.yaz(T12, b"Yeni")
    assert len(_postlar(s)) == once


@pytest.mark.parametrize("adres", ["https://user:SIR/123@example.com", "https://example.com/@SIR",
                                   "https://example.com/?a=SIR", "https://example.com/#SIR",
                                   "https://example.com?", "https://example.com#",
                                   "https://user:SIR?@example.com", "https://user:SIR#@example.com"])
def test_adreste_at_soru_diyez_reddedilir_ve_yansitilmaz(adres):
    with pytest.raises(YolGuvenligiHatasi) as h:
        WordPressAdaptoru(adres, "u", "p", oturum=SahteWP())
    ileti = str(h.value)
    assert "SIR" not in ileti and "example" not in ileti and "user" not in ileti


# --- Gorev 3, ikinci kararlar (R10, R12, R14) ---------------------------------------------------
def _yaz_hatasi(a, yol=T12, veri=b"Yeni"):
    with pytest.raises(WordPressHatasi) as h:
        a.yaz(yol, veri)
    return h.value


def test_basarisiz_geri_yazmada_kalan_deger_bildirilir():
    s = _sahte(normalize=lambda alan, v: "BUDANDI" if v == "Yeni" else v)
    s.post_durumlari = [None, 500]
    e = _yaz_hatasi(_a(s)[0])
    assert e.belirsiz is True and e.kalan_degerler == {b"Yeni", b"BUDANDI"} and "BUDANDI" not in str(e)


def test_geri_yazilan_eski_deger_de_bozulursa_kalan_degerlerdedir():
    e = _yaz_hatasi(_a(_sahte(normalize=lambda alan, v: v[:3]))[0])
    assert e.belirsiz is True and e.kalan_degerler == {b"Yeni", b"Yen", b"Hak"}


def test_baskasinin_duzenlemesi_kalan_deger_sayilmaz():
    # POST budanarak kaydedilir, geri okumadan once baskasi duzenler, geri yazma 500: okunan deger aracin degil
    s = _sahte(normalize=lambda alan, v: "BUDANDI" if v == "Yeni" else v)
    s.post_durumlari = [None, 500]
    asil = s.get

    def get(*args, **kw):
        if s.nesneler[("pages", 12)]["title"] == "BUDANDI":
            s.nesneler[("pages", 12)]["title"] = "Baskasi"
        return asil(*args, **kw)
    s.get = get
    e = _yaz_hatasi(_a(s)[0])
    assert e.belirsiz is True and e.kalan_degerler == {b"Yeni", b"BUDANDI"} and "Baskasi" not in str(e)


@pytest.mark.parametrize("ariza", ["403", "onaylanmis_geri_yazma", "koruma"])
def test_kesin_sonuclar_belirsiz_degil(ariza):
    s = _sahte()
    a, _ = _a(s)
    if ariza == "403":
        s.post_durumlari = [403]
    elif ariza == "onaylanmis_geri_yazma":
        s.normalize = lambda alan, v: "BUDANDI" if v == "Yeni" else v
    else:
        a.oku(T12)
        s.nesneler[("pages", 12)]["title"] = "Elle"
    e = _yaz_hatasi(a)
    assert e.belirsiz is False and e.kalan_degerler == frozenset()


def test_sonucu_bilinmeyen_post_eski_deger_okunsa_da_belirsiz():
    s = _sahte()
    s.post_durumlari = [500]                           # istek sunucuda gec kaydedilebilir
    e = _yaz_hatasi(_a(s)[0])
    assert e.durum == 500 and e.belirsiz is True and e.kalan_degerler == {b"Yeni"}


def test_geri_al_son_yazilan_listesinden_herhangi_biri_yeter(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    assert a.geri_al(yedek, {T12: ["0" * 64, son[T12]]})["eslesiyor"]
    assert s.nesneler[("pages", 12)]["title"] == "Hakkımızda"


@pytest.mark.parametrize("silindi", [False, True])
def test_geri_al_aracin_yazmadigi_alani_disarida_sayar(tmp_path, silindi):
    a, s, yedek = _yedekli(tmp_path, T12, T7)
    son = _yaz_kaydet(a, T12, b"Yeni")
    if silindi:
        del s.nesneler[("posts", 7)]
    else:
        s.nesneler[("posts", 7)]["title"] = "Elle"
    once = len(_postlar(s))
    sonuc = a.geri_al(yedek, son)
    assert sonuc["eslesiyor"] and sonuc["atlanan"] == [] and sonuc["disarida_degisen"] == [T7]
    assert [p[1] for p in _postlar(s)[once:]] == [API + "/pages/12"]


def test_geri_al_kendi_yazmasindan_kalan_degeri_bildirir(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    s.normalize = lambda alan, v: "BUDANDI"            # yedek degeri de, geri donulen deger de bozulur
    sonuc = a.geri_al(yedek, son)
    assert "UYUMSUZ" in sonuc["atlanan"][0]["neden"]
    assert set(sonuc["kalan_hashler"][T12]) == {ozet_hash("Hakkımızda".encode()), ozet_hash(b"BUDANDI")}
    s.normalize = None
    assert a.geri_al(yedek, {T12: [son[T12], *sonuc["kalan_hashler"][T12]]})["eslesiyor"]


@pytest.mark.parametrize("durum", ["draft", "private", "trash", "future"])
def test_yaz_yayimda_olmayana_post_gondermez(durum):
    a, s = _a()
    a.oku(T12)
    s.nesneler[("pages", 12)]["status"] = durum
    e = _yaz_hatasi(a)
    assert "yayımda değil" in str(e) and e.belirsiz is False and not _postlar(s)


def test_geri_al_sonradan_yayimdan_kalkan_yaziyi_geri_yazar(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    s.nesneler[("pages", 12)]["status"] = "draft"
    assert a.geri_al(yedek, son)["eslesiyor"]
    assert s.nesneler[("pages", 12)]["title"] == "Hakkımızda" and s.nesneler[("pages", 12)]["status"] == "draft"
    with pytest.raises(WordPressHatasi, match="yayımda değil"):
        a.yaz(T12, b"Yeni")


def test_geri_al_yayim_disi_yazida_da_duzenlemeyi_ezmez(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    s.nesneler[("pages", 12)].update(status="draft", title="Elle")
    assert a.geri_al(yedek, son)["atlanan"] == [{"yol": T12, "neden": ARACIN_DEGIL}]
    assert s.nesneler[("pages", 12)]["title"] == "Elle"


# --- Gorev 3 duzeltme turu 1 (I1, I3, M1, M2, M4, M5) --------------------------------------------
H12 = ("pages", 12)


def _okumadan_once(s, sira, islem):
    """Kancadan sonraki sira. nesne GET'inden hemen once islem() calisir (baskasinin duzenlemesi)."""
    asil, sayac = s.get, []

    def get(*args, **kw):
        sayac.append(1)
        if len(sayac) == sira:
            islem()
        return asil(*args, **kw)
    s.get = get


def _elle(s):
    return lambda: s.nesneler[H12].update(title="Elle")


# geri almada okumalar: 1 karar, 2 yaz'in taze okumasi, 3 POST sonrasi geri okuma
@pytest.mark.parametrize("ariza", ["kullanilir_yanit", "zaman_asimi", "uyari"])
def test_geri_al_post_sonrasi_baskasinin_duzenlemesini_ezmez(tmp_path, ariza):
    a, s, yedek = _yedekli(tmp_path, T12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    s.kaydet_sonra_hata = [] if ariza == "kullanilir_yanit" else [ariza]
    _okumadan_once(s, 3, _elle(s))
    once = len(_postlar(s))
    sonuc = a.geri_al(yedek, son)
    neden = sonuc["atlanan"][0]["neden"]
    assert len(_postlar(s)) == once + 1 and s.nesneler[H12]["title"] == "Elle" and not sonuc["eslesiyor"]
    assert "belirsiz" in neden and "geri alındı" not in neden and "UYUMSUZ" not in neden
    assert "kaydederken değiştirdi" not in neden


def test_geri_al_dogrulanamayan_yazmada_korlemesine_post_gondermez(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    s.get_durumlari = [None, None, 500, 500]
    s.sonra_post = _elle(s)                            # baskasi POST'tan hemen sonra duzenler, okunamaz
    once = len(_postlar(s))
    neden = a.geri_al(yedek, son)["atlanan"][0]["neden"]
    assert len(_postlar(s)) == once + 1 and s.nesneler[H12]["title"] == "Elle"
    assert "doğrulanamadı" in neden and "belirsiz" in neden and "geri alındı" not in neden


def test_geri_al_kanitli_degeri_geri_cevirir(tmp_path):
    a, s, yedek = _yedekli(tmp_path, T12)
    son = _yaz_kaydet(a, T12, b"Yeni")
    s.normalize = lambda alan, v: "BUDANDI" if v == "Hakkımızda" else v
    assert "UYUMSUZ" in a.geri_al(yedek, son)["atlanan"][0]["neden"] and s.nesneler[H12]["title"] == "Yeni"


# ileri yazmada okumalar: 1 taze okuma, 2 POST sonrasi geri okuma
@pytest.mark.parametrize("budanir", [False, True])
def test_yaz_yanit_kullanilir_okunan_deger_baskaysa_post_gondermez(budanir):
    s = _sahte(normalize=lambda alan, v: "BUDANDI" if budanir and v == "Yeni" else v)
    _okumadan_once(s, 2, _elle(s))
    e = _yaz_hatasi(_a(s)[0])
    assert len(_postlar(s)) == 1 and s.nesneler[H12]["title"] == "Elle" and e.belirsiz is True
    assert "belirsiz" in str(e) and "kaydederken değiştirdi" not in str(e) and "geri al" not in str(e)


def test_yaz_yanit_kullanilir_eski_deger_okunursa_belirsiz():
    s = _sahte()
    _okumadan_once(s, 2, lambda: s.nesneler[H12].update(title="Hakkımızda"))
    e = _yaz_hatasi(_a(s)[0])
    assert len(_postlar(s)) == 1 and e.belirsiz is True and "geri al" not in str(e)


def test_yaz_yanittaki_deger_okunursa_geri_yazar():
    s = _sahte(normalize=lambda alan, v: "BUDANDI" if v == "Yeni" else v)
    e = _yaz_hatasi(_a(s)[0])
    assert [p[2]["title"] for p in _postlar(s)] == ["Yeni", "Hakkımızda"] and e.belirsiz is False
    assert "geri alındı" in str(e) and s.nesneler[H12]["title"] == "Hakkımızda"


@pytest.mark.parametrize("ariza", ["zaman_asimi", 500, "yonlendir", "uyari"])
def test_yaz_yanit_kullanilamazsa_farkli_deger_geri_yazilir(ariza):
    s = _sahte(normalize=lambda alan, v: "BUDANDI" if v == "Yeni" else v)
    s.kaydet_sonra_hata = [ariza]
    e = _yaz_hatasi(_a(s)[0])
    assert "geri alındı" in str(e) and e.belirsiz is False and s.nesneler[H12]["title"] == "Hakkımızda"


def test_yaz_yanit_okunamaz_deger_hala_eskiyse_post_gondermez_ve_belirsiz():
    s = _sahte()
    s.kaydet_sonra_hata = ["uyari"]
    _okumadan_once(s, 2, lambda: s.nesneler[H12].update(title="Hakkımızda"))
    e = _yaz_hatasi(_a(s)[0])
    assert len(_postlar(s)) == 1 and e.belirsiz is True and "geri al" not in str(e)


@pytest.mark.parametrize("ariza", [None, 500])
def test_yaz_geri_okuma_iki_kez_basarisizsa_post_gondermez(ariza):
    s = _sahte()
    s.get_durumlari = [None, 500, 500]
    s.kaydet_sonra_hata = [ariza]
    e = _yaz_hatasi(_a(s)[0])
    assert len(_postlar(s)) == 1 and s.nesneler[H12]["title"] == "Yeni"
    assert e.belirsiz is True and "doğrulanamadı" in str(e) and "geri al" not in str(e)


def test_yaz_geri_yazma_sonrasi_baska_deger_okunursa_geri_alindi_denmez():
    s = _sahte(normalize=lambda alan, v: "BUDANDI" if v == "Yeni" else v)
    _okumadan_once(s, 3, _elle(s))                     # geri yazmadan sonra, dogrulamadan once
    e = _yaz_hatasi(_a(s)[0])
    assert len(_postlar(s)) == 2 and s.nesneler[H12]["title"] == "Elle" and e.belirsiz is True
    assert "geri alındı" not in str(e) and "kaydettiği değerde" not in str(e)


def test_baglan_varsayilan_rest_kokunu_korur():
    a, s = _a()
    a.baglan()
    a.oku("wp/pages/12/title")
    assert [i[1] for i in s.istekler] == [API + "/users/me", API + "/pages/12"]


def test_baglan_duz_kalici_baglantida_okur_yazar_ve_tanimi_degistirmez():
    s = _sahte()
    s.duz_baglanti = True
    a, _ = _a(s)
    once = a.tanim()
    a.baglan()
    assert a.oku("wp/pages/12/title") == "Hakkımızda".encode()
    assert a.yaz("wp/pages/12/title", b"Yeni") == b"Yeni"
    assert _son_post(s)[1] == SITE + "/?rest_route=/wp/v2/pages/12"
    assert a.tanim() == once
    assert a._kopru_url("pages", 12, "canonical") == \
        SITE + "/?rest_route=/seo-denetim/v1/alan/pages/12/canonical"


def test_baglan_giris_hatasinda_diger_rest_kokunu_denemez():
    a, s = _a(_sahte(yetki=401))
    with pytest.raises(WordPressHatasi, match="uygulama parolası") as h:
        a.baglan()
    assert h.value.durum == 401 and len(s.istekler) == 1


def test_baglan_rest_bulunamazsa_acik_hata_verir(monkeypatch):
    a, s = _a()
    monkeypatch.setattr(s, "get", lambda url, **_: SahteYanit(200, None, url, metin="<html></html>"))
    with pytest.raises(WordPressHatasi, match="REST API"):
        a.baglan()


def test_baglan_wp_json_sunucuda_404_ise_rest_route_kullanir(monkeypatch):
    a, s = _a()
    asil = s.get

    def get(url, **kw):
        if "/wp-json/" in url:
            return SahteYanit(404, None, url, metin="<html>Not Found</html>")
        return asil(url, **kw)

    monkeypatch.setattr(s, "get", get)
    a.baglan()
    assert a.oku("wp/pages/12/title") == "Hakkımızda".encode()
