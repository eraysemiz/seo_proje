"""WordPress hedef secimi ve kimlik aktarimi, ag kullanmadan."""
import json

import pytest

from seo_app import yonetici
from seo_app.yazma import YerelDosyaAdaptoru
from wp_sahte import SahteWP


SITE = "https://site.test/wordpress"
WP = {"site": SITE, "kullanici": "editor"}
BASLIK = "wp/pages/12/title"


def test_wp_parolasi_yalnizca_ortamdan_okunur(monkeypatch):
    monkeypatch.delenv("SEO_WP_PAROLA", raising=False)
    with pytest.raises(yonetici.YoneticiHatasi, match="SEO_WP_PAROLA"):
        yonetici.hedef_dogrula(None, SITE, wp={**WP, "parola": "kullanilmamali"}, oturum=SahteWP())


def test_wp_hedefi_adaptor_alanlar_ve_parolasiz_tanim(monkeypatch):
    monkeypatch.setenv("SEO_WP_PAROLA", "test-parolasi")
    monkeypatch.setenv("SEO_WP_HEDEF", json.dumps([SITE, "editor"]))
    oturum = SahteWP()
    adaptor, temel = yonetici.hedef_dogrula("yok", "https://site.test/yayin", wp={**WP, "site": SITE + "/"},
                                          alanlar=[BASLIK], oturum=oturum)
    assert adaptor.tanim() == {"tur": "wordpress", **WP}
    assert adaptor.listele() == [BASLIK]
    assert temel == "https://site.test/yayin/"
    assert oturum.auth == ("editor", "test-parolasi")


@pytest.mark.parametrize("temel", ["https://baska.test", "https://editor:izinsiz@site.test", "https://[site.test"])
def test_wp_gecersiz_veya_farkli_hedefe_kimlik_vermez(monkeypatch, temel):
    monkeypatch.setenv("SEO_WP_PAROLA", "test-parolasi")
    monkeypatch.delenv("SEO_WP_HEDEF", raising=False)
    oturum = SahteWP()
    with pytest.raises(yonetici.YoneticiHatasi) as hata:
        yonetici.hedef_dogrula(None, temel, wp=WP, oturum=oturum)
    assert oturum.auth is None and "izinsiz" not in str(hata.value)


@pytest.mark.parametrize("bag", ['["https://site.test/baska", "editor"]', '["https://site.test/wordpress", "baskasi"]',
                                "bozuk JSON"])
def test_uygulama_parolasi_baska_hedefe_verilmez(monkeypatch, bag):
    monkeypatch.setenv("SEO_WP_PAROLA", "test-parolasi")
    monkeypatch.setenv("SEO_WP_HEDEF", bag)
    oturum = SahteWP()
    with pytest.raises(yonetici.YoneticiHatasi, match="hedef"):
        yonetici.adaptor_kur({"tur": "wordpress", **WP}, SITE, None, oturum=oturum)
    assert oturum.auth is None and oturum.istekler == []


def test_adaptor_kur_yerel_hedefi_korur(tmp_path):
    kok = tmp_path / "site"
    kok.mkdir()
    adaptor, temel = yonetici.adaptor_kur({"tur": "yerel", "kok": str(kok)}, "http://site.test", tmp_path / "sonuc")
    assert isinstance(adaptor, YerelDosyaAdaptoru) and adaptor.kok == kok
    assert temel == "http://site.test/"


def test_wordpress_icin_baglanmis_is_yerel_hedefe_uygulanmaz(monkeypatch, tmp_path):
    kok = tmp_path / "site"
    kok.mkdir()
    monkeypatch.setenv("SEO_WP_HEDEF", json.dumps([SITE, "editor"]))
    monkeypatch.setenv("SEO_WP_PAROLA", "test-parolasi")

    with pytest.raises(yonetici.YoneticiHatasi, match="WordPress hedefi"):
        yonetici.adaptor_kur({"tur": "yerel", "kok": str(kok)}, "http://site.test", tmp_path / "sonuc")


@pytest.mark.parametrize(
    "tur,kayit,beklenen",
    [
        ("wordpress", None, "dogrulanmadi"),
        ("wordpress", {"hata": "bağlantı koptu"}, "dogrulanmadi"),
        ("wordpress", {"atlandi": "robots.txt"}, "dogrulanmadi"),
        ("wordpress", {"durum_kodu": 503}, "dogrulanmadi"),
        ("wordpress", {"hata_sayfasi": True}, "dogrulanmadi"),
        ("wordpress", {"durum_kodu": 503, "sorunlar": [{"sorun": "title_kisa"}]}, "basarisiz"),
        ("wordpress", {"durum_kodu": 200}, "cozuldu_onayli"),
        ("yerel", None, "cozuldu_onayli"),
    ],
)
def test_wp_onayli_degisiklik_gecerli_yeniden_taramayla_dogrulanir(tmp_path, tur, kayit, beklenen):
    url = SITE + "/hakkimizda/"
    bulgu = "title_kisa"
    plan = {"hedef": {"adaptor": {"tur": tur}},
            "asamalar": [{"ad": "onayli", "tarama": "sonra"}],
            "degisiklikler": [{"id": "D001", "bulgu": bulgu, "url": url, "durum": "uygulandi",
                               "asama": "onayli", "dosya": BASLIK, "eski": "Eski", "yeni": "Yeni"}]}
    yonetici._json_yaz(tmp_path / "rapor.json", [{"ad": url, "sorunlar": [{"sorun": bulgu}]}])
    sonra = tmp_path / "sonra"
    sonra.mkdir()
    yonetici._json_yaz(sonra / "rapor.json", [] if kayit is None else [{"ad": url, **kayit}])
    sonuc, = yonetici.bulgu_durumlari(tmp_path, plan)["bulgular"]
    assert sonuc["durum"] == beklenen


def test_tarama_yanlis_parolada_baslamadan_durur(monkeypatch, tmp_path):
    monkeypatch.setenv("SEO_WP_PAROLA", "yanlis-parola")
    monkeypatch.delenv("SEO_WP_HEDEF", raising=False)
    taramalar = []
    monkeypatch.setattr(yonetici, "topluca_analiz", lambda *a, **k: taramalar.append(a) or [])
    with pytest.raises(yonetici.YoneticiHatasi, match="uygulama parolası"):
        yonetici.tara_ve_planla([{"url": SITE + "/"}], None, SITE, {}, tmp_path, tmp_path, wp=WP,
                                oturum=SahteWP(yetki=401))
    assert taramalar == []
