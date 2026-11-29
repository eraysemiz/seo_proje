import json
import os

import pytest

from masaustu import api, surecler
from masaustu.cekirdek import KullaniciHatasi
from test_masaustu_api import ADRES, _post, istemci, ortam


PAROLA = "sample-WP-secret-2026"
HEDEF = {"tur": "wordpress", "site": "https://wp.test/blog", "kullanici": "editor"}


def _wp_sonuclari(klasor, *, yarim=False, kismi=False):
    plan = {"hedef": {"adaptor": HEDEF}, "degisiklikler": [
        {"id": "D001", "risk": "dusuk", "durum": "uygulandi", "asama": "otomatik"}]}
    if yarim:
        plan["yarim_asama"] = "onayli"
    kayit = {"sonuc": str(klasor), "adaptor": HEDEF,
             "durum": "kismen_geri_alindi" if kismi else "uygulandi"}
    if kismi:
        plan["geri_alindi"] = {"atlanan": [{"yol": "wp/pages/1/title"}]}
    (klasor / "degisiklikler.json").write_text(json.dumps(plan), encoding="utf-8")
    (klasor.parent / "son_uygulama.json").write_text(json.dumps(kayit), encoding="utf-8")


def test_wp_tarama_kok_istemez_ve_parola_yalnizca_surec_ortaminda(ortam, monkeypatch):
    c, _, _ = ortam
    c.ayar["oto_uygula"] = True
    giden = []
    monkeypatch.setattr(c, "calistir", lambda *args, **kw: giden.append((args, kw)))
    k = istemci(c)
    r = _post(k, "/api/tara",
              {"mod": "yonetici", "hedef_turu": "wordpress", "wp_site": HEDEF["site"] + "/",
               "wp_kullanici": HEDEF["kullanici"], "wp_parola": PAROLA})
    assert r.status_code == 200
    argv, kw = giden[0][0][2], giden[0][1]
    assert argv[:7] == ["tara", "--wp-site", HEDEF["site"], "--wp-kullanici", "editor", "--url", HEDEF["site"]]
    assert "--kok" not in argv and "--oto-uygula" not in argv and PAROLA not in argv
    assert kw["ortam_ek"]["SEO_WP_PAROLA"] == PAROLA
    assert json.loads(kw["ortam_ek"]["SEO_WP_HEDEF"]) == [HEDEF["site"], "editor"]
    for yol in ("/api/baslangic", "/api/durum"):
        assert PAROLA not in k.get(yol, base_url=ADRES).get_data(as_text=True)


def test_wp_parola_ayarlara_yazilmaz(ortam):
    c, _, _ = ortam
    k = istemci(c)
    r = _post(k, "/api/ayarlar", {"wp_site": HEDEF["site"], "wp_kullanici": "editor",
                                   "hedef_turu": "wordpress", "wp_parola": PAROLA})
    assert r.status_code == 200 and r.json["ayar"]["wp_site"] == HEDEF["site"]
    assert r.json["ayar"]["hedef_turu"] == "wordpress"
    assert PAROLA not in r.get_data(as_text=True)
    assert PAROLA not in c.ayar_dosyasi.read_text(encoding="utf-8")


def test_wp_tekrar_girilen_parola_plan_hedefine_bagli(ortam, monkeypatch):
    c, _, klasor = ortam
    _wp_sonuclari(klasor)
    giden = []
    monkeypatch.setattr(c, "calistir", lambda *args, **kw: giden.append((args, kw)))
    k = istemci(c)
    istek = {"klasor": str(klasor)}
    for yol in ("/api/uygula", "/api/geri-al"):
        assert _post(k, yol, istek).json["baslik"] == "Parola gerekli"
        r = _post(k, yol, {**istek, "wp": {**HEDEF, "kullanici": "baskasi", "parola": PAROLA}})
        assert r.status_code == 400 and PAROLA not in r.get_data(as_text=True)
    assert _post(k, "/api/uygula", {**istek, "wp": {"tur": "yerel"}}).json["baslik"] == "Hedef değişti"
    assert _post(k, "/api/geri-al", {**istek, "sonuc": "sonuc_artik_gecerli_degil"}).json["baslik"] == "Son uygulama değişti"
    assert not giden
    assert _post(k, "/api/uygula", {**istek, "wp": {**HEDEF, "parola": PAROLA}}).status_code == 200
    assert _post(k, "/api/geri-al", istek).status_code == 200
    assert all(kw["ortam_ek"]["SEO_WP_PAROLA"] == PAROLA for _, kw in giden)
    assert all(PAROLA not in args[2] for args, _ in giden)
    isaret_yolu = klasor.parent / "son_uygulama.json"
    isaret = json.loads(isaret_yolu.read_text(encoding="utf-8"))
    isaret["adaptor"]["site"] = "https://baska.test"
    isaret_yolu.write_text(json.dumps(isaret), encoding="utf-8")
    assert _post(k, "/api/geri-al", istek).json["baslik"] == "Parola gerekli"
    assert len(giden) == 2


def test_yarim_plana_uygula_sunulmaz(ortam):
    c, _, klasor = ortam
    _wp_sonuclari(klasor, yarim=True)
    assert api.plan_verisi(klasor)["kilitli"]
    with pytest.raises(KullaniciHatasi, match="yarıda"):
        c.uygula(klasor)


def test_kismi_geri_alma_ayri_gosterilir_ve_tekrar_denenir(ortam):
    c, _, klasor = ortam
    _wp_sonuclari(klasor, kismi=True)
    k = istemci(c)
    sonuc = k.get("/api/sonuclar", base_url=ADRES).json["liste"][0]
    assert sonuc["durum"] == "kısmen geri alındı"
    bilgi = k.get("/api/geri-al/bilgi", query_string={"klasor": str(klasor)}, base_url=ADRES).json
    assert bilgi["kismi"] and bilgi["alinabilir"] and bilgi["wp"]["parola_gerekli"]


def test_surec_ortamindaki_parola_ust_ortama_ve_gunluge_sizmaz(ortam, monkeypatch):
    c, proje, _ = ortam
    monkeypatch.setenv("SEO_WP_PAROLA", "ambient")
    monkeypatch.setenv("SEO_WP_HEDEF", "ambient")
    assert "SEO_WP_PAROLA" not in surecler.ortam() and "SEO_WP_HEDEF" not in surecler.ortam()
    (proje / "yonet.py").write_text("import os\nprint(os.environ['SEO_WP_PAROLA'])\n", encoding="utf-8")
    s = c.calistir("Deneme", "yonet", ortam_ek={"SEO_WP_PAROLA": PAROLA})
    assert s.bekle(10) == 0
    cikti = json.dumps([c.son_is, c.gunluk], ensure_ascii=False)
    assert "[gizlendi]" in cikti and PAROLA not in cikti
    assert os.environ["SEO_WP_PAROLA"] == "ambient"


@pytest.mark.parametrize("adres", [
    "https://editor:sample-WP-secret-2026@wp.test/blog",
    "https://wp.test:yanlis/blog",
    "https://wp.test/blog?parametre=deger",
])
def test_wp_gecersiz_ayar_adresi_yanit_ve_dosyaya_yazilmaz(ortam, adres):
    c, _, _ = ortam
    k = istemci(c)
    once = c.ayar_dosyasi.read_bytes()
    r = _post(k, "/api/ayarlar", {"wp_site": adres, "hedef_turu": "wordpress"})
    assert r.status_code == 400 and "WordPress site adresi" in r.json["hata"]
    assert adres not in r.get_data(as_text=True) and PAROLA not in r.get_data(as_text=True)
    assert c.ayar_dosyasi.read_bytes() == once and not c.ayar["wp_site"]
