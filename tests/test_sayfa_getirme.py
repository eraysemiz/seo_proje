"""Sayfa icerigi getirme (sayfa / sayfa+bilgi kosullari), ret nedenine gore yeniden getirme ve
rastgele parca kontrol kosulu. Gomme modeli yerine test_rag'deki belirlenimci kelime torbasi kullanilir."""
import json

import pytest
from conftest import html_yap
from test_rag import GOMME, URL, _sayfa, klasor  # noqa: F401  (klasor fikstur olarak kullanilir)

import deney
from seo_app import boru, llm, ogretme
from seo_app.cikarma import extract

KONULAR = ["Kayıt takvimi güz döneminde eylül ayında başlar ve belgeler öğrenci işlerine teslim edilir.",
           "Yemekhane hafta içi öğle saatlerinde açıktır ve menü her ay duyurulur.",
           "Burs başvuruları için gelir belgesi ve transkript gereklidir, sonuçlar ilan edilir.",
           "Kütüphane sınav haftasında gece yarısına kadar açık kalır ve ödünç süresi uzar."]


def _uzun_sayfa():
    govde = "".join("<p>" + (k + " ") * 6 + "</p>" for k in KONULAR)
    html = ('<html><head><title>Öğrenci Rehberi | Örnek Üniversite</title></head><body>'
            '<nav><a href="/">Menü Bağlantısı</a></nav><main><h1>Öğrenci Rehberi</h1>' + govde +
            "</main></body></html>")
    return extract(html)


def _cevap(fixes):
    return {"icerik": json.dumps({"fixes": fixes}), "dusunme": "", "bitis": "stop", "sure": 0.1,
            "ilk_token_sn": 0.05, "parca": 5, "uretim_hizi": 50.0}


# ------------------------------------------------------------------ parcalama
def test_ana_icerik_ozetin_otesine_gecen_parcalara_bolunur():
    d = _uzun_sayfa()
    parcalar = d["icerik_parcalari"]
    assert len(parcalar) > 3
    assert all(len(p.split()) <= 60 for p in parcalar)
    assert not any("Menü" in p for p in parcalar)                 # gezinme bolumu yok
    # ozet 1200 karakterde kesilir; sondaki konu yalnizca parcalarda bulunur
    assert "Kütüphane" not in d["icerik_ozeti"] and any("Kütüphane" in p for p in parcalar)


# ------------------------------------------------------------------ getirme
def test_sayfa_getirme_ozette_olmayan_ilgili_bolumu_getirir(klasor):  # noqa: F811
    d = _uzun_sayfa()
    for model in (GOMME, None):                                     # gomme modeliyle ve BM25 ile
        bolumler, bilgi = ogretme.sayfa_getir(d, "kütüphane sınav haftası ödünç süresi", URL, model, k=2)
        assert bolumler and any("Kütüphane" in b for b in bolumler)
        assert all(b not in d["icerik_ozeti"] for b in bolumler)    # model ozeti zaten goruyor
        assert sum(map(len, bolumler)) <= ogretme.SAYFA_BUTCESI
        assert bilgi["yontem"] == ("hibrit" if model else "bm25") and bilgi["aday_sayisi"] >= len(bolumler)


def test_kisa_sayfada_getirilecek_bolum_yoksa_bos_doner(klasor):  # noqa: F811
    d = extract("<html><head><title>Kısa</title></head><body><main><p>Kısa bir sayfa.</p></main></body></html>")
    assert ogretme.sayfa_getir(d, "herhangi", URL, GOMME)[0] == []


def test_sayfa_kosulu_bilgi_tabani_eklemez_sayfa_bolumu_verir(klasor):  # noqa: F811
    d = _uzun_sayfa()
    sorunlar = [{"sorun": "meta_description_yok"}]
    metin, bilgi = ogretme.ogretme_metni("sayfa", d, sorunlar, klasor, 3, URL, GOMME, bilgi_k=4)
    assert metin == "" and bilgi["sayfa_bolumleri"] and not bilgi["kimlikler"]
    metin, bilgi = ogretme.ogretme_metni("sayfa+bilgi", d, sorunlar, klasor, 3, URL, GOMME, bilgi_k=4)
    assert "SEO BILGI TABANI" in metin and bilgi["kimlikler"] and bilgi["sayfa_bolumleri"]
    _, bilgi = ogretme.ogretme_metni("ornek+bilgi", d, sorunlar, klasor, 3, URL, GOMME, bilgi_k=4)
    assert "sayfa_bolumleri" not in bilgi                           # mevcut kosullar degismez


def test_rastgele_kosulu_ayni_sayida_belirlenimci_parca_verir(klasor):  # noqa: F811
    sorunlar = [{"sorun": "title_kisa"}]
    m1, b1 = ogretme.ogretme_metni("rastgele", _sayfa(), sorunlar, klasor, 3, URL, GOMME, bilgi_k=4)
    m2, b2 = ogretme.ogretme_metni("rastgele", _sayfa(), sorunlar, klasor, 3, URL, GOMME, bilgi_k=4)
    _, b3 = ogretme.ogretme_metni("rastgele", _sayfa(title="Başka sayfa"), sorunlar, klasor, 3, URL, GOMME,
                                  bilgi_k=4)
    assert m1 == m2 and b1["yontem"] == "rastgele" and "SEO BILGI TABANI" in m1
    assert 1 <= len(b1["kimlikler"]) <= 4 and all("[" + i + "]" in m1 for i in b1["kimlikler"])
    assert b1["kimlikler"] != b3["kimlikler"]                         # sayfaya bagli, sabit degil
    assert len(m1.split("SEO BILGI TABANI", 1)[1]) <= ogretme.BAGLAM_SINIRI + 400


# ------------------------------------------------------------------ modele giden istem
def test_sayfa_bolumleri_kullanici_verisine_ve_sistem_notuna_girer(monkeypatch):
    giden = []
    monkeypatch.setattr(llm, "_cagri", lambda url, payload, *a, **k: giden.append(payload) or _cevap([]))
    d = _uzun_sayfa()
    llm.llm_fixes(d, [{"sorun": "h1_yok"}], "m", "x", URL, 100, 10, False, retry=0,
                  sayfa_bolumleri=["Kütüphane sınav haftasında açıktır."])
    veri = json.loads(giden[0]["messages"][1]["content"])
    assert veri["ilgili_sayfa_bolumleri"] == ["Kütüphane sınav haftasında açıktır."]
    assert llm.SAYFA_NOTU in giden[0]["messages"][0]["content"]
    giden.clear()
    llm.llm_fixes(d, [{"sorun": "h1_yok"}], "m", "x", URL, 100, 10, False, retry=0)
    assert "ilgili_sayfa_bolumleri" not in json.loads(giden[0]["messages"][1]["content"])
    assert giden[0]["messages"][0]["content"] == llm.SYSTEM               # eski kosullarin istemi ayni


def test_yeniden_denemede_ret_nedenine_gore_ek_bolum_getirilir(monkeypatch):
    d = _uzun_sayfa()
    uydurma = {"alan": "h1", "hedef": "", "yeni_deger": "Kampüs Spor Salonu Rezervasyonu", "gerekce": ""}
    gecerli = {"alan": "h1", "hedef": "", "yeni_deger": "Öğrenci Rehberi ve Kayıt Takvimi", "gerekce": ""}
    cevaplar, giden, cagri = iter([_cevap([uydurma]), _cevap([gecerli])]), [], []
    monkeypatch.setattr(llm, "_cagri", lambda url, payload, *a, **k: giden.append(payload) or next(cevaplar))

    def tekrar_getir(reddedilen, eksik):
        cagri.append(([r["neden"] for r in reddedilen], eksik))
        return ["Yemekhane hafta içi öğle saatlerinde açıktır."]

    sonuc = llm.llm_fixes(d, [{"sorun": "h1_yok"}], "m", "x", URL, 100, 10, False, retry=1,
                          tekrar_getir=tekrar_getir)
    assert cagri and cagri[0][1] == ["h1"] and cagri[0][0][0].startswith("sayfada_olmayan_ifade")
    ikinci = json.loads(giden[1]["messages"][1]["content"])
    assert ikinci["ek_sayfa_bolumleri"] == ["Yemekhane hafta içi öğle saatlerinde açıktır."]
    assert sonuc["fixes"][0]["yeni_deger"] == "Öğrenci Rehberi ve Kayıt Takvimi"
    assert sonuc["denemeler"][1]["ek_sayfa_bolumu"] == 1 and sonuc["ek_sayfa_bolumu"] == 1


def test_tekrar_getirici_verilen_bolumleri_tekrarlamaz(klasor):  # noqa: F811
    d = _uzun_sayfa()
    ilk, _ = ogretme.sayfa_getir(d, "kütüphane", URL, GOMME, k=1)
    getir = ogretme.tekrar_getirici(d, URL, GOMME, verilen=ilk)
    red = [{"neden": "sayfada_olmayan_ifade: kütüp", "oneri": {"alan": "h1", "yeni_deger": "Kütüphane Saatleri"}}]
    ek = getir(red, ["h1"])
    assert ek and not set(ek) & set(ilk)
    assert not set(getir(red, ["h1"])) & set(ek)                       # ikinci cagri da yeni bolum verir


# ------------------------------------------------------------------ akis ve deney
def test_boru_sayfa_kosulunda_bolumleri_ve_tekrar_getiriciyi_iletir(monkeypatch, tmp_path):
    from conftest import sahte_canli
    from seo_app import canli
    html = html_yap(title="Kısa", h1="", govde="".join("<p>" + (k + " ") * 6 + "</p>" for k in KONULAR))
    sahte_canli(monkeypatch, {canli.normalize("https://ornek.edu.tr/"): html})
    alinan = {}

    def sahte_llm(d, issues, *a, **k):
        alinan.update(k)
        return {"fixes": [], "reddedilen": [], "yok_sayilan": [], "json_gecerli": True, "gecersiz_kaynak": 0,
                "sure_sn": 0.1, "bitis_nedeni": "stop", "dusunme_karakter": 0, "cevap_karakter": 2,
                "denemeler": [], "ham": "", "dusunme_basi": ""}

    monkeypatch.setattr(boru, "llm_fixes", sahte_llm)
    ayar = {"model": "m", "kosul": "sayfa", "embed_model": None, "link_denetimi": False}
    kayit = boru.analiz_et({"url": "https://ornek.edu.tr/"}, ayar, tmp_path)
    assert alinan["sayfa_bolumleri"] and callable(alinan["tekrar_getir"])
    assert kayit["sayfa_getirme"]["secilen"] == len(alinan["sayfa_bolumleri"])
    alinan.clear()
    boru.analiz_et({"url": "https://ornek.edu.tr/"}, {**ayar, "kosul": "sifir"}, tmp_path)
    assert not alinan.get("sayfa_bolumleri") and alinan.get("tekrar_getir") is None


@pytest.mark.parametrize("kosul", ["rastgele", "sayfa", "sayfa+bilgi"])
def test_yeni_kosullar_deneyde_gecerli(kosul):
    assert kosul in ogretme.KOSULLAR and kosul in deney.KOSULLAR


def test_kosul_farklari_istenen_referansa_gore_hesaplanir():
    kayit = lambda o: {"cozum_orani": o, "toplam_cozum_orani": o}   # noqa: E731
    olcum = {("m", "sifir", 1): {"a": kayit(0.5), "b": kayit(0.5)},
             ("m", "sayfa", 1): {"a": kayit(1.0), "b": kayit(1.0)}}
    farklar = deney.kosul_farklari(olcum, referans="sifir")
    assert farklar and all(f["referans"] == "sifir" and f["kosul"] == "sayfa" and f["fark"] == 0.5 for f in farklar)
