"""Duzeltmeler kullanici onayi ister: otomatik uygulama varsayilan olarak kapali, onayli asamada guven esigi
onay yerine gecmez; ayni sorunun onerileri topluca onaylanabilir ama her zaman onay isteyenler, yer
tutuculular ve yuksek riskliler toplu onaya girmez; toplu onaylanan model onerileri kalibrasyona girmez.
Ag ve dil modeli kullanilmaz."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from seo_app import duzeltme as dz
from seo_app import geri_bildirim, kalibrasyon, yonetici
from seo_app.boru import VARSAYILAN_AYARLAR
from seo_app.yazma import YerelDosyaAdaptoru

TEMEL = "http://site.test/"
SAYFA = ('<!DOCTYPE html>\n<html>\n<head>\n<title>Çay Demleme Rehberi ve Öneriler | Örnek</title>\n'
         '<meta name="robots" content="noindex, follow">\n</head>\n<body>\n<main>\n<h1>Çay demleme</h1>\n'
         '<p>Demlik ısıtılır.</p>\n<h1>Servis</h1>\n</main>\n</body>\n</html>\n')
KODLAR = ("html_lang_yok", "viewport_yok", "h1_birden_fazla", "noindex")


def _kayit(kodlar=KODLAR):
    return {"ad": TEMEL, "site_url": TEMEL, "durum_kodu": 200, "once_puanlar": {"sayfa": 60, "site": 50},
            "sonra_puanlar": {"sayfa": 60, "site": 50},
            "sorunlar": [{"sorun": k, "katman": "sayfa"} for k in kodlar]}


@pytest.fixture
def ortam(tmp_path):
    kok = tmp_path / "site"
    kok.mkdir()
    (kok / "index.html").write_text(SAYFA, encoding="utf-8")
    a = YerelDosyaAdaptoru(kok)
    plan = dz.plan_uret([_kayit()], [], a, TEMEL)
    klasor = tmp_path / "sonuclar" / "site.test" / "sonuc_1"
    klasor.mkdir(parents=True)
    plan["tarama"] = {"hedefler": [{"url": TEMEL}], "ayarlar": {}, "ogretme_klasoru": "", "zaman": "sonuc_1"}
    (klasor / "rapor.json").write_text(json.dumps([_kayit()]), encoding="utf-8")
    (klasor / "degisiklikler.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    return {"a": a, "plan": plan, "klasor": klasor, "sonuc": tmp_path / "sonuclar", "kok": kok}


def _bul(plan, bulgu):
    return next(d for d in plan["degisiklikler"] if d["bulgu"] == bulgu)


def _plani_oku(klasor):
    return json.loads((klasor / "degisiklikler.json").read_text(encoding="utf-8"))


def _sahte_tarama(hedefler, ayarlar, ogretme, sonuc_kok, alt_yol="", **_):
    klasor = Path(sonuc_kok) / "site.test" / alt_yol
    klasor.mkdir(parents=True, exist_ok=True)
    (klasor / "rapor.json").write_text(json.dumps([_kayit()]), encoding="utf-8")
    return [_kayit()]


# ------------------------------------------------------------------ otomatik uygulama varsayilan kapali

def test_otomatik_uygulama_varsayilan_kapali():
    assert VARSAYILAN_AYARLAR["oto_uygula"] is False


def test_tara_ve_planla_varsayilan_olarak_siteye_yazmaz(ortam, monkeypatch, tmp_path):
    cagrilar = []
    monkeypatch.setattr(yonetici, "topluca_analiz", _sahte_tarama)
    monkeypatch.setattr(yonetici, "asama_uygula", lambda *a, **k: cagrilar.append(a[3]))
    ilk = ortam["a"].hashler()
    klasor, plan = yonetici.tara_ve_planla([{"url": TEMEL}], str(ortam["kok"]), TEMEL, dict(VARSAYILAN_AYARLAR),
                                           tmp_path / "ogretme", tmp_path / "sonuclar2", zaman="z1")
    assert cagrilar == [] and ortam["a"].hashler() == ilk
    assert plan["oto_uygula"] is False
    # esigi gecmek onay yerine gecmez: plan "otomatik" isareti tasimaz
    assert not any(d.get("onay_turu") == "otomatik" for d in plan["degisiklikler"])
    assert yonetici.plan_ozeti(plan)["sayilar"]["otomatik"] == 0


def test_tara_ve_planla_oto_uygula_acikken_otomatik_asamayi_calistirir(ortam, monkeypatch, tmp_path):
    cagrilar = []
    monkeypatch.setattr(yonetici, "topluca_analiz", _sahte_tarama)
    monkeypatch.setattr(yonetici, "asama_uygula", lambda *a, **k: cagrilar.append(a[3]))
    _, plan = yonetici.tara_ve_planla([{"url": TEMEL}], str(ortam["kok"]), TEMEL,
                                      {**VARSAYILAN_AYARLAR, "oto_uygula": True}, tmp_path / "ogretme",
                                      tmp_path / "sonuclar2", zaman="z1")
    assert cagrilar == ["otomatik"] and plan["oto_uygula"] is True


def test_onay_kaydi_olmadan_onayli_asama_hicbir_sey_yazmaz(ortam):
    ilk = ortam["a"].hashler()
    yonetici.uygula_ve_dogrula(ortam["klasor"], {}, ortam["sonuc"], tekrar_tara=False)
    plan = _plani_oku(ortam["klasor"])
    assert ortam["a"].hashler() == ilk
    assert not any(d["durum"] == "uygulandi" for d in plan["degisiklikler"])


# ------------------------------------------------------------------ sorun gruplari ve toplu onay

def test_sorun_gruplari_riskli_onerileri_tek_tek_ayirir(ortam):
    gruplar = {g["bulgu"]: g for g in yonetici.sorun_gruplari(ortam["plan"])}
    lang = _bul(ortam["plan"], "html_lang_yok")
    assert gruplar["html_lang_yok"]["toplu"] == [lang["id"]] and not gruplar["html_lang_yok"]["tek_tek"]
    noindex = _bul(ortam["plan"], "noindex")
    assert noindex["risk"] == "yuksek" and gruplar["noindex"]["tek_tek"] == [noindex["id"]]


def test_toplu_onay_uygulanir_ve_kaynagi_toplu(ortam):
    lang = _bul(ortam["plan"], "html_lang_yok")["id"]
    yonetici.uygula_ve_dogrula(ortam["klasor"], {"kararlar": {lang: {"karar": "onay", "toplu": True}}},
                               ortam["sonuc"], tekrar_tara=False)
    plan = _plani_oku(ortam["klasor"])
    d = _bul(plan, "html_lang_yok")
    assert d["durum"] == "uygulandi" and d["onay_kaynagi"] == "toplu"
    assert '<html lang="tr">' in ortam["a"].oku("index.html").decode("utf-8")
    # onaylanmayanlar yazilmaz
    assert _bul(plan, "viewport_yok")["durum"] == "onay_bekliyor"


@pytest.mark.parametrize("bozma", ["zorunlu", "yer_tutucu", "yuksek"])
def test_toplu_onay_riskli_oneriyi_kapsamaz(ortam, bozma):
    d = _bul(ortam["plan"], "html_lang_yok")
    if bozma == "zorunlu":
        d["zorunlu_onay"] = "indekslemeyi ya da taramayı kapatan bir yönerge ekleniyor"
    elif bozma == "yer_tutucu":
        d["yer_tutucu"] = True
    else:
        d["risk"] = "yuksek"
    (ortam["klasor"] / "degisiklikler.json").write_text(json.dumps(ortam["plan"], ensure_ascii=False), encoding="utf-8")
    yonetici.uygula_ve_dogrula(ortam["klasor"], {"kararlar": {d["id"]: {"karar": "onay", "toplu": True,
                                                                         "risk_onay": True}}},
                               ortam["sonuc"], tekrar_tara=False)
    d = _bul(_plani_oku(ortam["klasor"]), "html_lang_yok")
    assert d["durum"] == "onay_bekliyor" and "tek tek" in d["durum_nedeni"]


def test_kural_hepsi_riskli_kurallari_kapsamaz():
    d = {"kategori": "kural", "risk": "yuksek", "zorunlu_onay": "", "yer_tutucu": False}
    assert dz.onay_kaynagi(d, {}, kural_hepsi=True) is None
    d["risk"] = "dusuk"
    assert dz.onay_kaynagi(d, {}, kural_hepsi=True) == "toplu"
    assert dz.onay_kaynagi(d, {"karar": "onay"}) == "kullanıcı"


# ------------------------------------------------------------------ ogrenme dongusu

def test_toplu_onaylanan_model_onerisi_kalibrasyona_ve_ornege_girmez():
    plan = {"tarama": {"zaman": "p1"}, "hedef": {"temel_url": TEMEL}, "degisiklikler": [
        {"id": "D1", "uretici": "model", "bulgu": "title_uzun", "url": TEMEL, "yeni": "Çay rehberi",
         "duzenleme": {"alan": "title", "deger": "Çay rehberi"}},
        {"id": "D2", "uretici": "model", "bulgu": "title_uzun", "url": TEMEL + "b", "yeni": "Demlik",
         "duzenleme": {"alan": "title", "deger": "Demlik"}}]}
    kararlar = {"kararlar": {"D1": {"karar": "onay", "toplu": True}, "D2": {"karar": "onay"}}}
    k = {g["degisiklik"]: g["karar"] for g in geri_bildirim.kayitlar(plan, kararlar)}
    assert k == {"D1": "toplu", "D2": "onay"}
    ozet = kalibrasyon.hesapla(geri_bildirimler=geri_bildirim.kayitlar(plan, kararlar))
    assert ozet["title"]["n"] == 1


# ------------------------------------------------------------------ komut satiri

def _onayla(klasor, **ek):
    import yonet
    a = SimpleNamespace(klasor=str(klasor), kural_hepsi=False, esik=None, onay=None, ret=None, riski_kabul=None,
                        duzenle=None, sorun=None, toplu_onay=None)
    a.__dict__.update(ek)
    yonet.komut_onayla(a)
    return json.loads((klasor / "onaylar.json").read_text(encoding="utf-8"))


def test_cli_sorun_kodu_ile_toplu_onay(ortam, capsys):
    lang = _bul(ortam["plan"], "html_lang_yok")["id"]
    noindex = _bul(ortam["plan"], "noindex")["id"]
    k = _onayla(ortam["klasor"], sorun=["html_lang_yok", "noindex"])
    assert k["kararlar"][lang] == {"karar": "onay", "toplu": True}
    assert noindex not in k["kararlar"]                     # yuksek risk: tek tek onaylanmali
    assert noindex in capsys.readouterr().out


def test_cli_tek_tek_onay_toplu_isaretini_kaldirir_ve_toplu_onay_onu_ezmez(ortam):
    lang = _bul(ortam["plan"], "html_lang_yok")["id"]
    _onayla(ortam["klasor"], sorun=["html_lang_yok"])
    k = _onayla(ortam["klasor"], onay=[lang])
    assert k["kararlar"][lang] == {"karar": "onay"}
    k = _onayla(ortam["klasor"], toplu_onay=[lang])
    assert k["kararlar"][lang] == {"karar": "onay"}


def test_cli_bilinmeyen_sorun_kodu_hata_verir(ortam):
    with pytest.raises(yonetici.YoneticiHatasi):
        _onayla(ortam["klasor"], sorun=["boyle_bir_sorun_yok"])


# ------------------------------------------------------------------ masaustu yardimcilari

def test_masaustu_toplu_secim_toplu_onay_argumani_olur(ortam):
    from masaustu import plan as pl
    plan = ortam["plan"]
    lang, vp = _bul(plan, "html_lang_yok")["id"], _bul(plan, "viewport_yok")["id"]
    onceki = {"kural_hepsi": False, "kararlar": {}}
    arg, _ = pl.onay_argumanlari(plan, onceki, {lang: {"karar": "onay", "toplu": True}, vp: {"karar": "onay"}}, False)
    assert arg[arg.index("--toplu-onay") + 1] == lang and arg[arg.index("--onay") + 1] == vp


def test_masaustu_onaylanan_sayisi_esigi_onay_saymaz(ortam):
    from masaustu import plan as pl
    plan = ortam["plan"]
    assert any(d.get("onay_turu") == "otomatik" for d in plan["degisiklikler"])
    assert pl.onaylanan_sayisi(plan, {"kural_hepsi": False, "kararlar": {}}) == 0
    noindex = _bul(plan, "noindex")["id"]
    k = {"kural_hepsi": False, "kararlar": {noindex: {"karar": "onay", "toplu": True, "risk_onay": True}}}
    assert pl.onaylanan_sayisi(plan, k) == 0               # yuksek risk toplu onayla gecmez


def test_masaustu_oto_uygula_ayari_varsayilan_kapali():
    from masaustu import ayarlar as ay
    assert ay.VARSAYILAN["oto_uygula"] is False


@pytest.mark.parametrize("acik", [False, True])
def test_masaustu_tarama_oto_uygula_ayarini_gecirir(tmp_path, acik):
    from masaustu.cekirdek import Cekirdek
    ayar = tmp_path / "ayar.json"
    ayar.write_text(json.dumps({"lm_url": "http://127.0.0.1:9/v1", "oto_uygula": acik}), encoding="utf-8")
    c = Cekirdek(ayar)
    try:
        cagri = {}
        c.calistir = lambda ad, betik, argumanlar, **k: cagri.update(argumanlar=argumanlar)
        c.tara("yonetici", [TEMEL], str(tmp_path), False, "", "", "60", "6", False)
        assert ("--oto-uygula" in cagri["argumanlar"]) is acik
    finally:
        c.kapat()
