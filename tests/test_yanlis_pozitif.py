"""travel-guide.store taramasinda (3 Aralik 2026) gorulen uc yanlis pozitif; ag kullanmaz."""
import json

import pytest
from bs4 import BeautifulSoup

from seo_app import boru, cikarma, kategoriler, puanlama, tarama, wp_denetim, yonetici
from seo_app import kurallar as kr
from seo_app.wordpress import WordPressAdaptoru
from wp_sahte import SahteWP

SITE = "https://yeni.test/"
ESKI = "https://eski.wpcomstaging.test/"


# ---------------------------------------------------------------- Jetpack paylasim baglantilari
def _baglar(govde):
    soup = BeautifulSoup("<html><body>" + govde + "</body></html>", "html.parser")
    return {b["adres"] for b in cikarma.baglantilari_cikar(soup, SITE + "valiz/")}


def test_jetpack_paylasim_baglantisi_ic_baglanti_sayilmaz():
    govde = ('<a rel="nofollow noopener" class="jetpack-sharing-button__button share-x" '
             'href="https://yeni.test/valiz/?share=x&#038;nb=1">X</a>'
             '<a rel="nofollow" class="share-facebook sd-button" href="/valiz/?share=facebook&nb=1">Facebook</a>')
    assert _baglar(govde) == set()


def test_paylasim_olmayan_nofollow_baglanti_korunur():
    govde = ('<a rel="nofollow" href="/rapor/?share=1">Rapor payi</a>'
             '<a rel="nofollow" href="/sepet/?nb=1">Sepet</a>'
             '<a href="https://baska.test/?share=x&nb=1">Dis</a>')
    assert _baglar(govde) == {SITE + "rapor/?share=1", SITE + "sepet/?nb=1", "https://baska.test/?share=x&nb=1"}


# ---------------------------------------------------------------- baska alan adini listeleyen site haritasi
def _rapor():
    return [{"ad": SITE, "site_url": SITE, "derinlik": 0, "ic_baglantilar": [SITE + "valiz/"]},
            {"ad": SITE + "valiz/", "site_url": SITE + "valiz/", "derinlik": 1, "ic_baglantilar": []}]


def test_baska_alan_adindaki_harita_adresi_yetim_degil_ayri_bulgu():
    harita = [ESKI + "valiz/", SITE + "yetim/", "https://www.yeni.test/valiz/"]
    bulgular = {g["sorun"]: g["sayfalar"] for g in tarama.baglanti_bulgulari(_rapor(), harita)}
    assert bulgular["sitemap_farkli_alan"] == [ESKI + "valiz/"]
    assert ESKI + "valiz/" not in bulgular["yetim_sayfa"] and SITE + "yetim/" in bulgular["yetim_sayfa"]


def test_hic_sayfa_taranamadiysa_alan_adi_hukmu_verilmez():
    rapor = [{"ad": SITE, "hata": "bağlantı koptu"}]
    kodlar = {g["sorun"] for g in tarama.baglanti_bulgulari(rapor, [ESKI])}
    assert "sitemap_farkli_alan" not in kodlar


def test_yeni_bulgu_katalogda_tanimli():
    kod = "sitemap_farkli_alan"
    assert kod in kr.TARAMA_GENELI_KODLARI and kod in puanlama.TARAMA_CIDDIYETI
    assert kr.ACIKLAMA[kod] and kr.DUZELTME[kod]
    assert kategoriler.kategori(kod) == "elle"
    assert kr.puanlar([], tarama_kodlari=[kod])["sayfa"] < kr.puanlar([])["sayfa"]


def test_farkli_alan_bulgusu_site_geneli_dosyasina_yazilir(tmp_path, monkeypatch):
    def sahte_analiz(kaynak, *a, **k):
        return {"ad": kaynak["url"], "site_url": kaynak["url"], "sorunlar": [], "ic_baglantilar": []}

    monkeypatch.setattr(boru, "analiz_et", sahte_analiz)
    monkeypatch.setattr(boru.canli, "robots_bilgisi", lambda *a, **k: {})
    monkeypatch.setattr(boru.canli, "sitemap_bilgisi", lambda *a, **k: {"gecerli": True, "tohumlar": [ESKI + "valiz/"]})
    ayarlar = {"tarama_modu": "site", "en_fazla_sayfa": 5, "bekleme_sn": 0, "yalnizca_denetim": True}
    boru.topluca_analiz([{"url": SITE}], ayarlar, tmp_path, tmp_path, alt_yol="s")
    dosya, = tmp_path.glob("yeni.test/s/site_geneli.json")
    assert "sitemap_farkli_alan" in {g["sorun"] for g in json.loads(dosya.read_text(encoding="utf-8"))}


# ---------------------------------------------------------------- Jetpack SEO Tools
WP_HTML = '<html><head><link rel="https://api.w.org/" href="/wp-json/"></head><body></body></html>'


def _wp_kodlari(**k):
    return {kod for kod, _, _ in wp_denetim.wp_denetimi(WP_HTML, SITE, **k)}


def test_bilinen_seo_eklentisi_varsa_eklenti_yok_denmez():
    assert "wp_seo_eklentisi_yok" in _wp_kodlari()
    assert "wp_seo_eklentisi_yok" not in _wp_kodlari(seo_eklentisi="Jetpack SEO Tools")


JETPACK_META = {"jetpack_seo_html_title": "", "advanced_seo_description": ""}


@pytest.mark.parametrize("tur,meta,beklenen", [
    ("pages", JETPACK_META, "Jetpack SEO Tools"),
    ("posts", JETPACK_META, "Jetpack SEO Tools"),
    ("pages", {"footnotes": ""}, None),
])
def test_adaptor_jetpack_seo_araclarini_rest_alanlarindan_tanir(tur, meta, beklenen):
    sahte = SahteWP({(tur, 1): {"meta": meta}})
    adaptor = WordPressAdaptoru("https://yeni.test", "editor", "SAHTE", oturum=sahte)
    assert adaptor.seo_eklentisi() == beklenen
    assert all(metot == "GET" for metot, _, _ in sahte.istekler)


def test_yonetici_taramasi_seo_eklentisini_ayarlara_tasir(tmp_path, monkeypatch):
    monkeypatch.setenv("SEO_WP_PAROLA", "test-parolasi")
    monkeypatch.delenv("SEO_WP_HEDEF", raising=False)
    gorulen = {}

    class Dur(Exception):
        pass

    def sahte_tarama(hedefler, ayarlar, *a, **k):
        gorulen.update(ayarlar)
        raise Dur()

    monkeypatch.setattr(yonetici, "topluca_analiz", sahte_tarama)
    with pytest.raises(Dur):
        yonetici.tara_ve_planla([{"url": SITE}], None, SITE, {}, tmp_path, tmp_path,
                                wp={"site": "https://yeni.test", "kullanici": "editor"},
                                oturum=SahteWP({("pages", 1): {"meta": JETPACK_META}}))
    assert gorulen["wp_seo_eklentisi"] == "Jetpack SEO Tools"


def test_sayfa_analizi_ayardaki_seo_eklentisini_denetime_iletir(monkeypatch):
    gorulen = {}

    def sahte_denetim(html, site_koku, etkin=False, al=None, seo_eklentisi=None):
        gorulen["eklenti"] = seo_eklentisi
        return []

    monkeypatch.setattr(wp_denetim, "wp_denetimi", sahte_denetim)
    monkeypatch.setattr(boru.canli, "robots_bilgisi",
                        lambda *a, **k: {"var": False, "hata": None, "durum_kodu": 404, "sitemapler": []})
    monkeypatch.setattr(boru.canli, "sitemap_bilgisi", lambda *a, **k: {"var": False, "adresler": []})
    monkeypatch.setattr(boru.canli, "http_yonlendirme", lambda *a, **k: {})
    monkeypatch.setattr(boru.canli, "sertifika_bilgisi", lambda *a, **k: {"dogrulandi": True})
    monkeypatch.setattr(boru.canli, "sayfa_getir", lambda url, *a, **k: {
        "basarili": True, "url": url, "son_url": url, "durum_kodu": 200, "html": WP_HTML})
    boru.analiz_et({"url": SITE}, {"yalnizca_denetim": True, "uy_robots": False, "link_denetimi": False,
                                   "wp_seo_eklentisi": "Jetpack SEO Tools"}, None)
    assert gorulen["eklenti"] == "Jetpack SEO Tools"
