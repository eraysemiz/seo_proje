"""llm_fixes akisi: model cagrisi sahte bir fonksiyonla degistirilerek ag olmadan sinanir.
Senaryo, 20 Ekim'deki gercek testi yeniden uretir: ilk denemede title iki kez uzun gelir,
ikinci denemede model zaten kabul edilmis alanlari da tekrar gonderir."""
import json

from conftest import html_yap, sahte_canli, sahte_model

from seo_app import boru, llm
from seo_app.cikarma import extract
from seo_app.kurallar import rule_checks

UZUN_TITLE = "Duzce Universitesi | Bilgisayar Muhendisligi Bolumu Ders Programi Sayfasi"   # >60


def _cevap(fixes):
    return {"icerik": json.dumps({"fixes": fixes}), "dusunme": "", "bitis": "stop", "sure": 1.0,
            "ilk_token_sn": 0.1, "parca": 10, "uretim_hizi": 30.0}


def _sayfa():
    govde = "<p>Duzce Universitesi Bilgisayar Muhendisligi Bolumu</p>"
    html = html_yap(title="Kisa", meta="Kisa aciklama", h1="",
                    govde=govde + "".join(f'<img src="g{i}.png">' for i in range(1, 10)))
    d = extract(html)
    return d, rule_checks(d)


def _ilk_cevap_fixleri():
    fx = [{"alan": "title", "hedef": "", "yeni_deger": UZUN_TITLE, "gerekce": ""},
          {"alan": "meta_description", "hedef": "",
           "yeni_deger": "Duzce Universitesi Bilgisayar Muhendisligi bolumu ders programi ve akademik kadro bilgileri.",
           "gerekce": ""},
          {"alan": "h1", "hedef": "", "yeni_deger": "Bilgisayar Muhendisligi", "gerekce": ""}]
    fx += [{"alan": "img_alt", "hedef": f"g{i}", "yeni_deger": "Bolum gorseli", "gerekce": ""} for i in range(1, 9)]
    return fx


def test_yeniden_denemedeki_tekrarlar_ret_sayilmaz(monkeypatch):
    d, sorunlar = _sayfa()
    ilk = _ilk_cevap_fixleri()                       # 11 oneri: title (uzun) + 10 gecerli
    ikinci = [dict(f) for f in ilk]                  # model ayni 11 oneriyi tekrar gonderir
    cevaplar = iter([_cevap(ilk), _cevap(ikinci)])
    monkeypatch.setattr(llm, "_cagri", lambda *a, **k: next(cevaplar))
    sonuc = llm.llm_fixes(d, sorunlar, "sahte-model", "test", "http://x", 3000, 60, False, retry=1)
    nedenler = [r["neden"] for r in sonuc["reddedilen"]]
    assert nedenler == ["title_uzunluk_" + str(len(UZUN_TITLE))] * 2   # gercek ret: 2
    assert len(sonuc["yok_sayilan"]) == 10                              # tekrar: ret sayilmaz
    assert len(sonuc["fixes"]) == 10
    assert sonuc["denemeler"][1]["yok_sayilan"] == 10


def test_ayni_cevaptaki_cift_oneri_hala_ret_sayilir(monkeypatch):
    d, sorunlar = _sayfa()
    h1 = {"alan": "h1", "hedef": "", "yeni_deger": "Bilgisayar Muhendisligi", "gerekce": ""}
    monkeypatch.setattr(llm, "_cagri", lambda *a, **k: _cevap([h1, dict(h1)]))
    sonuc = llm.llm_fixes(d, sorunlar, "sahte-model", "test", "http://x", 3000, 60, False, retry=0)
    assert [r["neden"] for r in sonuc["reddedilen"]] == ["ayni_alan_tekrar"]
    assert sonuc["yok_sayilan"] == []


def test_modele_yalnizca_model_sinifi_sorunlar_gider(monkeypatch, tmp_path):
    """A1: canonical, lang, icerik_az gibi sorunlar modelin istemine girmez."""
    sahte_canli(monkeypatch, {"https://ornek.edu.tr":
                              "<html><head><title>Kisa</title></head><body><p>az metin</p></body></html>"})
    gonderilen = sahte_model(monkeypatch)
    kayit = boru.analiz_et({"url": "ornek.edu.tr"}, {"model": "sahte"}, str(tmp_path))
    tum = {i["sorun"] for i in kayit["sorunlar"]}
    assert {"canonical_yok", "html_lang_yok", "icerik_az"} <= tum          # sorunlar tespit ediliyor
    assert set(gonderilen["kodlar"]) == {"title_kisa", "title_tek_kelime", "meta_description_yok", "h1_yok"}


# ---- Gorev 5: uydurma retlerinin girdiye gore etiketlenmesi ve girdi sozlugu
NAVLI = ("<html lang=\"tr\"><head><title>Hafiz Mustafa Tatlici Dukkani Siparis Sayfasi</title>"
         "<meta name=\"description\" content=\"Kisa\"></head><body>"
         "<nav><h2>Baklava Lokum Cesitleri</h2></nav>"
         "<h1>Hafiz Mustafa</h1><p>Hafiz Mustafa tatlici dukkani siparis ve magaza bilgileri sunar.</p></body></html>")
META = "Hafiz Mustafa tatlici dukkani baklava ve lokum cesitleri, siparis ve magaza bilgileri sunar."


def _meta_cevabi(*a, **k):
    return _cevap([{"alan": "meta_description", "hedef": "", "yeni_deger": META, "gerekce": ""}])


def test_girdi_kokleri_h2_ve_gorsel_baglamini_icerir():
    veri = {"title": "", "meta_description": "", "h1": [], "h2": ["Baklava Çeşitleri"], "h3": [], "site_adi": "",
            "metin_ozeti": "", "alt_metni_eksik_gorseller": [{"id": "g1", "dosya_adi": "lokum.jpg", "baglam": ""}]}
    assert {"bakla", "lokum"} <= llm.girdi_kokleri(veri)


def test_girdi_sozlugu_navdaki_h2_kelimesini_kabul_eder(monkeypatch):
    d = extract(NAVLI)
    sorunlar = [{"sorun": "meta_description_kisa"}]
    monkeypatch.setattr(llm, "_cagri", _meta_cevabi)
    icerik = llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, False, retry=0)
    ret = icerik["reddedilen"][0]
    assert ret["neden"].startswith("sayfada_olmayan_ifade")
    assert set(ret["girdide_olan_kokler"]) == {"bakla", "lokum", "cesit"}
    girdi = llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, False, retry=0, sadakat_sozlugu="girdi")
    assert girdi["reddedilen"] == [] and girdi["fixes"][0]["alan"] == "meta_description"


def test_kok_ayrisamayan_ret_etiketlenmez(monkeypatch):
    d, sorunlar = _sayfa()
    monkeypatch.setattr(llm, "_cagri", lambda *a, **k: _cevap([{"alan": "title", "hedef": "",
                                                                  "yeni_deger": UZUN_TITLE, "gerekce": ""}]))
    s = llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, False, retry=0)
    assert s["reddedilen"][0]["neden"].startswith("title_uzunluk_")
    assert "girdide_olan_kokler" not in s["reddedilen"][0]


# ---- Gorev 6: sayisal yeniden deneme geri bildirimi
def test_ret_aciklamasi_uzunluk_ve_kok():
    assert llm.UZUNLUK_SINIRLARI["title"] == (30, 60)
    assert llm.ret_aciklamasi("title", "x" * 61, "title_uzunluk_61") == \
        "61 karakter; title 30-60 karakter olmalı: en az 1 karakter kısalt."
    assert llm.ret_aciklamasi("meta_description", "x" * 50, "meta_uzunluk_50") == \
        "50 karakter; meta_description 70-160 karakter olmalı: en az 20 karakter uzat."
    assert llm.ret_aciklamasi("h1", "a", "sayfada_olmayan_ifade: bakla, lokum") == \
        ("Sayfa verisinde geçmeyen kelimeler kullanıldı (bakla*, lokum*); "
         "yalnızca sayfa verisindeki kavramları kullan.")
    assert llm.ret_aciklamasi("h1", "a", "bos_kalip: x") == "bos_kalip: x"


def _iki_deneme_payloadlari(monkeypatch, **ayar):
    d, sorunlar = _sayfa()
    cevaplar = iter([_cevap(_ilk_cevap_fixleri()), _cevap([])])
    payloadlar = []
    monkeypatch.setattr(llm, "_cagri", lambda u, p, *a, **k: (payloadlar.append(p), next(cevaplar))[1])
    llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, False, retry=1, **ayar)
    return json.loads(payloadlar[1]["messages"][1]["content"])


def test_sayisal_geri_bildirim_onceki_degeri_gonderir(monkeypatch):
    geri = _iki_deneme_payloadlari(monkeypatch, geri_bildirim="sayisal")
    assert "reddedilme_nedenleri" not in geri
    r = geri["reddedilen_oneriler"][0]
    assert r["alan"] == "title" and r["onceki_deger"] == UZUN_TITLE
    assert r["sorun"] == f"{len(UZUN_TITLE)} karakter; title 30-60 karakter olmalı: en az {len(UZUN_TITLE) - 60} karakter kısalt."


def test_kod_geri_bildirimi_degismedi(monkeypatch):
    geri = _iki_deneme_payloadlari(monkeypatch)
    assert geri["reddedilme_nedenleri"] == ["title_uzunluk_" + str(len(UZUN_TITLE))]
    assert "reddedilen_oneriler" not in geri


# ---- Gorev 7: coklu aday
def test_uc_aday_ilk_gecerli_title_secilir(monkeypatch):
    d = extract(html_yap(title="Kisa"))
    sorunlar = [i for i in rule_checks(d) if i["sorun"] == "title_kisa"]
    uzun = {"alan": "title", "hedef": "", "yeni_deger": UZUN_TITLE, "gerekce": ""}
    iyi = {"alan": "title", "hedef": "", "yeni_deger": "Bilgisayar Muhendisligi Bolumu Ders Programi", "gerekce": ""}
    cevaplar = iter([_cevap([uzun]), _cevap([iyi]), _cevap([dict(iyi)])])
    sicakliklar = []
    monkeypatch.setattr(llm, "_cagri", lambda u, p, *a, **k: (sicakliklar.append(p["temperature"]), next(cevaplar))[1])
    s = llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, False, retry=0, aday_sayisi=3)
    assert [f["yeni_deger"] for f in s["fixes"] if f["alan"] == "title"] == [iyi["yeni_deger"]]
    assert len(s["reddedilen"]) == 1 and len(s["yok_sayilan"]) == 1
    assert sicakliklar == [0, 0.7, 0.7] and [x["aday"] for x in s["denemeler"]] == [1, 2, 3]


def test_tek_aday_davranisi_ayni(monkeypatch):
    d = extract(html_yap(title="Kisa"))
    sorunlar = [i for i in rule_checks(d) if i["sorun"] == "title_kisa"]
    cagri = []
    monkeypatch.setattr(llm, "_cagri", lambda u, p, *a, **k: (cagri.append(p["temperature"]), _cevap([]))[1])
    s = llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, False, retry=1)
    assert cagri == [0, 0] and [x["aday"] for x in s["denemeler"]] == [1, 1]


# ---- Gorev 8: alan ve uzunluk kisitli sema
def test_sema_yalnizca_sorunlu_alanlar_ve_uzunluk():
    s = llm.sema_olustur(["title"])
    oge = s["properties"]["fixes"]["items"]["anyOf"]
    assert len(oge) == 1 and oge[0]["properties"]["alan"] == {"const": "title"}
    assert set(oge[0]["required"]) >= {"alan", "hedef", "yeni_deger", "gerekce"}


def test_sema_payloadi_strict_boolean_ve_sorunlu_alanlar(monkeypatch):
    d = extract(html_yap(title="Kisa"))
    sorunlar = [i for i in rule_checks(d) if i["sorun"] == "title_kisa"]
    payloadlar = []
    monkeypatch.setattr(llm, "_cagri", lambda u, p, *a, **k: (payloadlar.append(p), _cevap([]))[1])
    llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, True, retry=0)
    js = payloadlar[0]["response_format"]["json_schema"]
    assert js["strict"] is True
    assert [o["properties"]["alan"]["const"] for o in js["schema"]["properties"]["fixes"]["items"]["anyOf"]] == ["title"]


# ---- Son gozden gecirme duzeltmeleri
def test_sema_uzunlugu_kesmez():
    """LM Studio maxLength'i metni kelime ortasindan keserek uyguluyor; uzunluk dogrulayicida kalir."""
    oge = llm.sema_olustur(["title"])["properties"]["fixes"]["items"]["anyOf"][0]
    assert "maxLength" not in oge["properties"]["yeni_deger"] and "minLength" not in oge["properties"]["yeni_deger"]
    assert oge["properties"]["alan"] == {"const": "title"}


def test_sonraki_adayda_hash_edilemeyen_alan_cokertmez(monkeypatch):
    d = extract(html_yap(title="Kisa"))
    sorunlar = [i for i in rule_checks(d) if i["sorun"] == "title_kisa"]
    bozuk = {"alan": ["title"], "hedef": {"x": 1}, "yeni_deger": "Bilgisayar Muhendisligi Bolumu Ders Programi"}
    cevaplar = iter([_cevap([]), _cevap([bozuk]), _cevap([])])
    monkeypatch.setattr(llm, "_cagri", lambda *a, **k: next(cevaplar))
    s = llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, False, retry=0, aday_sayisi=3)
    assert [r["neden"] for r in s["reddedilen"]] == ["gecersiz_alan"]


def test_sayisal_geri_bildirim_gorsel_hedefini_ve_yalniz_eksik_alanlari_verir(monkeypatch):
    d, sorunlar = _sayfa()
    ilk = [{"alan": "title", "hedef": "", "yeni_deger": UZUN_TITLE, "gerekce": ""},       # aday 1: title uzun
           {"alan": "img_alt", "hedef": "g1", "yeni_deger": "ab", "gerekce": ""}]          # g1: alt cok kisa
    iyi_title = {"alan": "title", "hedef": "", "yeni_deger": "Bilgisayar Muhendisligi Bolumu Ders Programi",
                 "gerekce": ""}
    cevaplar = iter([_cevap(ilk), _cevap([iyi_title]), _cevap([])])
    payloadlar = []
    monkeypatch.setattr(llm, "_cagri", lambda u, p, *a, **k: (payloadlar.append(p), next(cevaplar))[1])
    llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, False, retry=1, aday_sayisi=2,
                  geri_bildirim="sayisal")
    geri = json.loads(payloadlar[2]["messages"][1]["content"])
    assert "title" not in geri["eksik_alanlar"] and "img_alt" in geri["eksik_alanlar"]
    alanlar = [(r["alan"], r.get("hedef")) for r in geri["reddedilen_oneriler"]]
    assert ("title", "") not in alanlar and ("img_alt", "g1") in alanlar      # title baska adayla kapandi
