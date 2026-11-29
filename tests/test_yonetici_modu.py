"""Yonetici modu (Mod 1) ve uc kategorili siniflandirma testleri. Ag ve dil modeli kullanilmaz."""
import json
import os
from pathlib import Path

import pytest

from conftest import html_yap, sahte_canli
from seo_app import duzeltme as dz
from seo_app import html_konum as hk
from seo_app import kategoriler as kat
from seo_app import yazma
from seo_app import yonetici
from seo_app.kurallar import ACIKLAMA, cozum_yolu
from seo_app.wordpress import WordPressAdaptoru
from seo_app.yazma import YerelDosyaAdaptoru, YolGuvenligiHatasi, adaptor_olustur, ozet_hash
from seo_app.yz_oneri import dogrula_jsonld, dogrula_metin
from wp_sahte import SahteWP

TEMEL = "http://site.test/"
SAYFA = ('<!DOCTYPE html>\n<html>\n<head>\n<title>Çay Demleme Rehberi ve Öneriler | Örnek</title>\n'
         '<meta name="robots" content="noindex, follow">\n</head>\n<body>\n<main>\n<h1>Çay demleme</h1>\n'
         '<p>Demlik ısıtılır, çay 185 TL değerindeki pakettendir.</p>\n<h1>Servis</h1>\n</main>\n</body>\n</html>\n')


# ------------------------------------------------------------------ siniflandirma
def test_her_bulgu_turunun_tek_bir_kategorisi_var():
    tablo = kat.kategori_tablosu()
    assert set(ACIKLAMA) <= set(tablo)
    assert {v["kategori"] for v in tablo.values()} == {"kural", "yz", "elle"}
    assert kat.kategori("html_lang_yok") == "kural" and kat.kategori("charset_yok") == "kural"
    assert kat.kategori("kirik_ic_link") == "kural" and kat.kategori("gorsel_boyut_yok") == "kural"
    assert kat.kategori("title_yok") == "yz" and kat.kategori("icerik_az") == "yz"
    assert kat.kategori("https_yok") == "elle" and kat.kategori("gorsel_buyuk") == "elle"
    assert kat.kategori("bilinmeyen_kod") == "elle"


def test_yapisal_kararlar_yuksek_riskli_ve_etkisi_aciklanmis():
    for kod in ("canonical_yok", "canonical_capraz", "noindex", "meta_refresh", "hreflang_gecersiz",
                "hreflang_donus_yok", "icerik_tekrar", "robots_sayfayi_engelliyor"):
        assert kat.kategori(kod) == "yz" and kat.risk(kod) == "yuksek"
    for kod, (k, r) in kat.KATEGORI.items():
        if r == "yuksek":
            assert kat.ETKI.get(kod), kod


def test_siniflandirma_analiz_akisini_degistirmez():
    # modele hangi sorunlarin gidecegini belirleyen cozum_yolu ayni kalir
    assert cozum_yolu("title_yok") == "model"
    assert cozum_yolu("canonical_yok") == "kural"
    assert cozum_yolu("https_yok") == "elle"


def test_html_rapor_uc_kategoriyi_gosterir():
    from seo_app.rapor import html_rapor
    ozet = [{"sorun": k, "aciklama": "x", "duzeltme": "", "ciddiyet": "dusuk", "katman": "sayfa", "cozum_yolu": "elle",
             "sayfa_sayisi": 1, "ornek_sayfalar": []} for k in ("html_lang_yok", "title_yok", "https_yok", "noindex")]
    metin = html_rapor([], ozet)
    for ad in ("Kural çözer", "YZ önerir", "Elle düzeltilir", "yüksek risk"):
        assert ad in metin


# ------------------------------------------------------------------ adaptor ve yol guvenligi
def test_adaptor_okur_yazar_listeler(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "b.html").write_text("x", encoding="utf-8")
    a = YerelDosyaAdaptoru(tmp_path)
    assert a.listele() == ["a/b.html"]
    a.yaz("a/c.txt", "çay".encode("utf-8"))
    assert a.oku("a/c.txt").decode("utf-8") == "çay"
    assert a.var_mi("a/c.txt") and not a.var_mi("yok.txt")


@pytest.mark.parametrize("yol", ["../disari.txt", "a/../../disari.txt", "/etc/passwd", "C:/Windows/x.txt",
                                 "C:\\Windows\\x.txt", "..\\disari.txt", "", "a\x00b"])
def test_hedef_disina_yazma_engellenir(tmp_path, yol):
    kok = tmp_path / "site"
    kok.mkdir()
    a = YerelDosyaAdaptoru(kok)
    with pytest.raises(YolGuvenligiHatasi):
        a.yaz(yol, b"x")
    assert not (tmp_path / "disari.txt").exists()


def test_sembolik_baglanti_uzerinden_yazma_engellenir(tmp_path):
    kok, disari = tmp_path / "site", tmp_path / "disari"
    kok.mkdir()
    disari.mkdir()
    try:
        os.symlink(disari, kok / "kisayol", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("bu sistemde sembolik bağlantı oluşturulamıyor")
    a = YerelDosyaAdaptoru(kok)
    with pytest.raises(YolGuvenligiHatasi):
        a.yaz("kisayol/x.txt", b"x")
    assert not (disari / "x.txt").exists()
    assert "kisayol/x.txt" not in a.listele()


def test_yedek_kok_icinde_olamaz_ve_geri_alma_hashle_dogrulanir(tmp_path):
    kok = tmp_path / "site"
    kok.mkdir()
    (kok / "index.html").write_text("ilk", encoding="utf-8")
    a = YerelDosyaAdaptoru(kok)
    with pytest.raises(YolGuvenligiHatasi):
        a.yedekle(kok / "yedek")
    once = a.hashler()
    a.yedekle(tmp_path / "yedek")
    a.yaz("index.html", b"degisti")
    a.yaz("yeni.html", b"eklendi")
    sonuc = a.geri_al(tmp_path / "yedek")
    assert sonuc["eslesiyor"] and sonuc["silinen"] == ["yeni.html"]
    assert a.hashler() == once


def test_desteklenmeyen_adaptor_turu():
    with pytest.raises(NotImplementedError):
        adaptor_olustur("ftp", sunucu="x")


def test_hedef_dogrula_araci_ve_gecersiz_hedefleri_reddeder(tmp_path):
    with pytest.raises(yonetici.YoneticiHatasi):
        yonetici.hedef_dogrula(str(yonetici.PROJE_KOK), TEMEL)             # aracin kendi klasoru
    with pytest.raises(yonetici.YoneticiHatasi):
        yonetici.hedef_dogrula(str(yonetici.PROJE_KOK / "seo_app"), TEMEL)
    with pytest.raises(yonetici.YoneticiHatasi):
        yonetici.hedef_dogrula(str(tmp_path / "yok"), TEMEL)
    with pytest.raises(yonetici.YoneticiHatasi):
        yonetici.hedef_dogrula(str(tmp_path), "ftp://x")
    sonuc = tmp_path / "sonuclar"
    (sonuc / "site").mkdir(parents=True)
    with pytest.raises(yonetici.YoneticiHatasi):
        yonetici.hedef_dogrula(str(sonuc / "site"), TEMEL, sonuc)
    with pytest.raises(yonetici.YoneticiHatasi):
        yonetici.hedef_dogrula(str(tmp_path), TEMEL, sonuc)            # kok sonuc klasorunu kapsiyor
    (tmp_path / "site2").mkdir()
    adaptor, temel = yonetici.hedef_dogrula(str(tmp_path / "site2"), "http://site.test", sonuc)
    assert temel == "http://site.test/"
    with pytest.raises(yonetici.YoneticiHatasi):
        yonetici.adresleri_denetle([{"url": "http://baska.test/"}], temel)


# ------------------------------------------------------------------ konumlar
def test_konum_tarayici_ve_ardisik_degisiklik_eslemesi():
    m = "0123456789abcdefghij"
    dolu = []
    for parcalar in ([(10, 10, "X")], [(10, 10, "Y")], [(12, 14, "ZZZ")], [(5, 10, "-")]):
        esli = []
        for a, b, y in parcalar:
            ea = dz._esle(a, dolu, False)
            esli.append((ea, ea if a == b else dz._esle(b, dolu, True), y))
        m = dz.metne_uygula(m, esli)
        dolu += [(a, b, len(y) - (b - a)) for a, b, y in parcalar]
    assert m == "01234-XYabZZZefghij"
    ogeler = hk.tara(SAYFA)
    h1 = hk.bul(ogeler, "h1")
    assert [SAYFA[o.bas:o.kap_son] for o in h1] == ["<h1>Çay demleme</h1>", "<h1>Servis</h1>"]
    assert hk.yapi_hatalari(SAYFA) == 0 and hk.yapi_hatalari(SAYFA.replace("</main>", "")) == 1


# ------------------------------------------------------------------ YZ onerisi dogrulamasi
KAYNAK = "Çay demleme rehberi. Demlik ısıtılır, çay paketi 185 TL. Çaylıbahçe Of ilçesinde."


def test_uydurma_sayi_ve_niteleme_reddedilir():
    assert dogrula_metin("title", "Çay Demleme Rehberi: 185 TL Paket | Örnek", KAYNAK)[0]
    gecti, neden, _ = dogrula_metin("title", "Çay Demleme Rehberi: 99 TL Paket | Örnek", KAYNAK)
    assert not gecti and neden.startswith("kaynakta_olmayan_sayi")
    gecti, neden, _ = dogrula_metin("meta_description", "Türkiye'nin en iyi çay demleme rehberi; demlik ısıtma ve "
                                                        "çay paketi hakkında bilgiler burada.", KAYNAK)
    assert not gecti and "dogrulanamayan_niteleme" in neden


def test_dil_ve_turkce_karakter_denetimi():
    gecti, neden, _ = dogrula_metin("title", "Cay Demleme Rehberi ve Demlik Bilgisi", KAYNAK)
    assert not gecti and neden.startswith("turkce_karakter_eksik")
    gecti, neden, _ = dogrula_metin("title", "The best guide for tea and your kettle", KAYNAK)
    assert not gecti
    gecti, neden, _ = dogrula_metin("title", "Ã‡ay Demleme Rehberi ve Demlik Bilgisi", KAYNAK)
    assert not gecti and neden == "bozuk_karakter_kodlamasi"
    assert not dogrula_metin("title", "Çay", KAYNAK)[0]                   # uzunluk
    assert not dogrula_metin("title", "<b>Çay Demleme Rehberi</b> ve Demlik", KAYNAK)[0]


def test_yer_tutucu_isaretlenir():
    gecti, _, yer = dogrula_metin("meta_description", "Çay demleme rehberi; demlik ısıtma adımları ve paket bilgisi. "
                                                      "Adres: [doğrulanmalı: açık adres]", KAYNAK)
    assert gecti and yer


def test_jsonld_dogrulamasi():
    iyi = {"@context": "https://schema.org", "@type": "Product", "name": "Çay paketi",
           "offers": {"@type": "Offer", "price": "185", "priceCurrency": "TRY"}}
    assert dogrula_jsonld(iyi, ["Product"], KAYNAK, "http://site.test")[0]
    assert not dogrula_jsonld("{bozuk", ["Product"], KAYNAK, "http://site.test")[0]
    assert not dogrula_jsonld({**iyi, "offers": None}, ["Product"], KAYNAK, "http://site.test")[0]
    uydurma = {**iyi, "offers": {"@type": "Offer", "price": "240", "priceCurrency": "TRY"}}
    assert dogrula_jsonld(uydurma, ["Product"], KAYNAK, "http://site.test")[1].startswith("kaynakta_olmayan_sayi")
    assert not dogrula_jsonld({**iyi, "url": "https://baska-site.example/x"}, ["Product"], KAYNAK, "http://site.test")[0]
    # fiyat sayfadakiyle ayni olsa da schema.org bicimi zorunlu: "1.250" / "TL" yerine 1250 / TRY
    kaynak = KAYNAK + " Demlik seti 1.250 TL."
    yanlis = {**iyi, "offers": {"@type": "Offer", "price": "1.250", "priceCurrency": "TRY"}}
    assert dogrula_jsonld(yanlis, ["Product"], kaynak, "http://site.test")[1].startswith("fiyat_bicimi")
    yanlis = {**iyi, "offers": {"@type": "Offer", "price": "1250", "priceCurrency": "TL"}}
    assert dogrula_jsonld(yanlis, ["Product"], kaynak, "http://site.test")[1].startswith("para_birimi_bicimi")
    dogru = {**iyi, "offers": {"@type": "Offer", "price": "1250.00", "priceCurrency": "TRY"}}
    assert dogrula_jsonld(dogru, ["Product"], kaynak, "http://site.test")[0]
    kurum = {"@context": "https://schema.org", "@type": "Organization", "name": "Çaylıbahçe",
             "address": "[doğrulanmalı: posta adresi]"}
    gecti, _, yer, _ = dogrula_jsonld(kurum, ["Organization"], KAYNAK, "http://site.test")
    assert gecti and yer


# ------------------------------------------------------------------ plan ve uygulama
def _site(tmp_path, metin=SAYFA):
    kok = tmp_path / "site"
    kok.mkdir()
    (kok / "index.html").write_text(metin, encoding="utf-8")
    return YerelDosyaAdaptoru(kok)


def _kayitlar(*kodlar):
    return [{"ad": TEMEL, "site_url": TEMEL, "durum_kodu": 200,
             "sorunlar": [{"sorun": k, "katman": "site" if k == "https_yok" else "sayfa"} for k in kodlar]}]


ELLE = 1.01   # esik 1'in ustunde: hicbir degisiklik otomatik onayli gelmez (elle onay akisini sinamak icin)


def _plan(a, yz=None, kodlar=("html_lang_yok", "viewport_yok", "h1_birden_fazla", "noindex", "https_yok"), esik=ELLE):
    return dz.plan_uret(_kayitlar(*kodlar), [], a, TEMEL, yz=yz, esik=esik)


def _bul(plan, bulgu):
    return next(d for d in plan["degisiklikler"] if d["bulgu"] == bulgu)


def test_plan_siteye_yazmaz_ve_kategorilere_ayirir(tmp_path):
    a = _site(tmp_path)
    once = a.hashler()
    plan = _plan(a)
    assert a.hashler() == once
    kodlar = {d["bulgu"]: (d["kategori"], d["risk"]) for d in plan["degisiklikler"]}
    assert kodlar["charset_yok"] == ("kural", "dusuk")          # yonetici modunun dosya duzeyi denetimi
    assert kodlar["html_lang_yok"][0] == "kural" and kodlar["h1_birden_fazla"][0] == "kural"
    assert kodlar["noindex"] == ("yz", "yuksek") and _bul(plan, "noindex")["etki"]
    assert [e["bulgu"] for e in plan["elle"]] == ["https_yok"]
    d = _bul(plan, "html_lang_yok")
    for alan in ("dosya", "konum", "eski", "yeni", "gerekce", "bulgu", "kategori", "risk", "parcalar"):
        assert alan in d
    assert "Kural çözer" in dz.onizleme_diff(plan, lambda f: a.oku(f).decode("utf-8"))


def test_yalnizca_onaylananlar_uygulanir_ve_yuksek_risk_ayri_onay_ister(tmp_path):
    a = _site(tmp_path)
    plan = _plan(a)
    noindex = _bul(plan, "noindex")["id"]
    sonuc = dz.uygula(plan, {"kural_hepsi": True, "kararlar": {noindex: {"karar": "onay"}}}, a,
                      tmp_path / "yedek", tmp_path / "gunluk.jsonl")
    metin = a.oku("index.html").decode("utf-8")
    assert '<html lang="tr">' in metin and '<meta charset="utf-8">' in metin and "<h2>Servis</h2>" in metin
    assert "noindex" in metin                                    # risk onayi verilmedi
    assert _bul(plan, "noindex")["durum"] == "onay_bekliyor"
    assert sonuc["uygulanan"] == 4 and hk.yapi_hatalari(metin) == 0
    satirlar = [json.loads(s) for s in (tmp_path / "gunluk.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {s["durum"] for s in satirlar} == {"uygulandi", "onay_bekliyor"}


def test_onaysiz_hicbir_sey_yazilmaz(tmp_path):
    a = _site(tmp_path)
    once = a.hashler()
    plan = _plan(a)
    sonuc = dz.uygula(plan, {}, a, tmp_path / "yedek", tmp_path / "g.jsonl")
    assert sonuc["uygulanan"] == 0 and a.hashler() == once and not (tmp_path / "yedek").exists()


def test_yz_onerisi_toplu_onayla_uygulanmaz(tmp_path):
    a = _site(tmp_path)
    plan = _plan(a)
    dz.uygula(plan, {"kural_hepsi": True}, a, tmp_path / "yedek", tmp_path / "g.jsonl")
    assert _bul(plan, "noindex")["durum"] == "onay_bekliyor"


def test_risk_onayiyla_yuksek_riskli_degisiklik_uygulanir(tmp_path):
    a = _site(tmp_path)
    plan = _plan(a)
    noindex = _bul(plan, "noindex")["id"]
    dz.uygula(plan, {"kararlar": {noindex: {"karar": "onay", "risk_onay": True}}}, a, tmp_path / "y", tmp_path / "g")
    assert 'content="index, follow"' in a.oku("index.html").decode("utf-8")


def test_plandan_sonra_degisen_dosyaya_yazilmaz(tmp_path):
    a = _site(tmp_path)
    plan = _plan(a)
    a.yaz("index.html", SAYFA.replace("Servis", "Sunum").encode("utf-8"))
    dz.uygula(plan, {"kural_hepsi": True}, a, tmp_path / "y", tmp_path / "g")
    assert all(d["durum"] != "uygulandi" for d in plan["degisiklikler"])
    assert "plandan sonra değişmiş" in _bul(plan, "html_lang_yok")["durum_nedeni"]


def test_belgeyi_bozan_degisiklik_uygulanmaz(tmp_path):
    a = _site(tmp_path)
    plan = _plan(a)
    d = _bul(plan, "html_lang_yok")
    metin = a.oku("index.html").decode("utf-8")
    bas = metin.index("</main>")
    d["parcalar"] = [{"bas": bas, "son": bas + len("</main>"), "eski": "</main>", "yeni": ""}]
    dz.uygula(plan, {"kararlar": {d["id"]: {"karar": "onay"}}}, a, tmp_path / "y", tmp_path / "g")
    assert d["durum"] == "basarisiz" and "HTML yapısı" in d["durum_nedeni"]
    assert "</main>" in a.oku("index.html").decode("utf-8")


class SahteYZ:
    """YZIstemcisi yerine: sirayla verilen cevaplari dondurur, son cevap tekrarlanir (model ve ag yok).
    Gelen gorevler (yeniden deneme isteği dahil) kaydedilir."""
    model = "sahte-model"

    def __init__(self, *cevaplar):
        self.cevaplar = list(cevaplar)
        self.gorevler = []

    def iste(self, gorev, d, kodlar, sayfa_verisi, dil="tr"):
        self.gorevler.append(gorev)
        deger = self.cevaplar.pop(0) if len(self.cevaplar) > 1 else self.cevaplar[0]
        return {"deger": deger, "gerekce": "sahte gerekçe", "kaynaklar": [{"id": "t01"}],
                "kaynak_metni": "Başlık 30-60 karakter olmalı."}


def test_model_onerisi_uydurma_icerirse_uygulanamaz(tmp_path):
    a = _site(tmp_path, SAYFA.replace("<title>Çay Demleme Rehberi ve Öneriler | Örnek</title>\n", ""))
    plan = _plan(a, SahteYZ("Çay Demleme Rehberi: 2024'ün 7 Sırrı | Örnek"), kodlar=("title_yok",))
    d = _bul(plan, "title_yok")
    assert d["durum"] == "gecersiz" and d["dogrulama"]["neden"].startswith("kaynakta_olmayan_sayi")
    dz.uygula(plan, {"kararlar": {d["id"]: {"karar": "onay"}}}, a, tmp_path / "y", tmp_path / "g")
    assert "<title>" not in a.oku("index.html").decode("utf-8")


def test_yer_tutuculu_oneri_duzenlenmeden_uygulanamaz(tmp_path):
    a = _site(tmp_path)
    oneri = "Çay demleme: demlik ısıtılır, çay 185 TL değerindeki pakettendir. [doğrulanmalı: teslimat süresi]"
    plan = _plan(a, SahteYZ(oneri), kodlar=("meta_description_yok",))
    d = _bul(plan, "meta_description_yok")
    assert d["yer_tutucu"] and d["durum"] == "oneriliyor" and d["kategori"] == "yz"
    plan2 = json.loads(json.dumps(plan))
    dz.uygula(plan, {"kararlar": {d["id"]: {"karar": "onay"}}}, a, tmp_path / "y1", tmp_path / "g")
    assert _bul(plan, "meta_description_yok")["durum"] == "basarisiz"
    assert 'name="description"' not in a.oku("index.html").decode("utf-8")
    # kullanici yer tutucuyu sayfadaki bilgiyle doldurursa deger yeniden dogrulanir ve uygulanir
    duz = "Çay demleme: demlik ısıtılır, çay 185 TL değerindeki pakettendir ve servis edilir."
    dz.uygula(plan2, {"kararlar": {d["id"]: {"karar": "onay", "deger": duz}}}, a, tmp_path / "y2", tmp_path / "g")
    assert _bul(plan2, "meta_description_yok")["durum"] == "uygulandi"
    assert f'content="{duz}"' in a.oku("index.html").decode("utf-8")


def test_duzenlenen_deger_dogrulamadan_gecmezse_uygulanmaz(tmp_path):
    a = _site(tmp_path, SAYFA.replace("<title>Çay Demleme Rehberi ve Öneriler | Örnek</title>\n", ""))
    plan = _plan(a, SahteYZ("Çay Demleme, Demlik ve Servis Adımları"), kodlar=("title_yok",))
    d = _bul(plan, "title_yok")
    assert d["durum"] == "oneriliyor"
    dz.uygula(plan, {"kararlar": {d["id"]: {"karar": "onay", "deger": "Kısa"}}}, a, tmp_path / "y", tmp_path / "g")
    assert d["durum"] == "basarisiz" and "doğrulamadan geçmedi" in d["durum_nedeni"]


def test_tam_akis_geri_alma_hash_eslesir(tmp_path):
    a = _site(tmp_path)
    once = a.hashler()
    plan = _plan(a)
    klasor = tmp_path / "sonuclar" / "site.test" / "sonuc_1"
    klasor.mkdir(parents=True)
    plan["tarama"] = {"hedefler": [{"url": TEMEL}], "ayarlar": {}, "ogretme_klasoru": "", "zaman": "sonuc_1"}
    for bos in ("rapor.json",):
        (klasor / bos).write_text("[]", encoding="utf-8")
    (klasor / "degisiklikler.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    rapor = yonetici.uygula_ve_dogrula(klasor, {"kural_hepsi": True}, tmp_path / "sonuclar", tekrar_tara=False)
    assert a.hashler() != once and rapor["durumlar"]["kural"]["uygulandi"]
    diff = (klasor / "uygulanan.diff").read_text(encoding="utf-8")
    assert diff.startswith("# ===== Aşama: Onaylı") and "\n--- a/index.html" in diff
    assert (klasor / "yonetici_raporu.html").exists()
    with pytest.raises(yonetici.YoneticiHatasi):
        yonetici.uygula_ve_dogrula(klasor, {"kural_hepsi": True}, tmp_path / "sonuclar", tekrar_tara=False)
    sonuc = yonetici.geri_al(klasor.parent)
    assert sonuc["eslesiyor"] and a.hashler() == once
    with pytest.raises(yonetici.YoneticiHatasi):
        yonetici.geri_al(klasor.parent)                         # ayni uygulama iki kez geri alinmaz


# ------------------------------------------------------------------ gercek bayt, erken plan kaydi, kismi geri alma
def test_yerel_geri_al_son_yazilan_yok_sayilir(tmp_path):
    a = _site(tmp_path)
    once = a.hashler()
    a.yedekle(tmp_path / "yedek")
    a.yaz("index.html", b"degisti")
    a.yaz("yeni.html", b"eklendi")
    sonuc = a.geri_al(tmp_path / "yedek", {"index.html": "0" * 64})
    assert sonuc == {"eslesiyor": True, "dosya_sayisi": 1, "geri_yazilan": 1, "silinen": ["yeni.html"]}
    assert a.hashler() == once


def test_uygula_gercek_bayti_kaydeder(tmp_path):
    class FarkliKaydeden(YerelDosyaAdaptoru):
        def yaz(self, yol, veri):
            gercek = veri + b"<!-- kaydedildi -->\n"
            super().yaz(yol, gercek)
            return gercek

    a = FarkliKaydeden(_site(tmp_path).kok)
    plan = _plan(a)
    d = _bul(plan, "html_lang_yok")
    ozet = dz.uygula(plan, {"kararlar": {d["id"]: {"karar": "onay"}}}, a, tmp_path / "y", tmp_path / "g")
    gercek = ozet_hash(a.oku("index.html"))
    assert d["durum"] == "uygulandi" and a.oku("index.html").endswith(b"kaydedildi -->\n")
    assert plan["dosya_guncel"]["index.html"] == gercek == ozet["dosyalar"]["index.html"]["sonra"]
    assert "+<!-- kaydedildi -->" in ozet["dosyalar"]["index.html"]["diff"]
    satirlar = [json.loads(x) for x in (tmp_path / "g").read_text(encoding="utf-8").splitlines()]
    assert [x["sonra"] for x in satirlar if x["durum"] == "uygulandi"] == [gercek]


WP_SITE = "http://site.test"
WP_PAROLA = "gizli-parola-987"
BASLIK, YAZI = "wp/pages/12/title", "wp/posts/7/title"
WP_ONAY = {"kararlar": {"D001": {"karar": "onay"}, "D002": {"karar": "onay"}}}


def _wp_degisiklik(kimlik, dosya, eski, yeni, bulgu):
    return {"id": kimlik, "kategori": "yz", "risk": "dusuk", "bulgu": bulgu, "bulgu_aciklamasi": bulgu,
            "url": TEMEL, "dosya": dosya, "konum": "", "eski": eski, "yeni": yeni, "gerekce": "", "kaynaklar": [],
            "uretici": "kural", "etki": "", "yer_tutucu": False, "dogrulama": {"gecti": True, "neden": ""},
            "durum": "oneriliyor", "parcalar": [{"bas": 0, "son": len(eski), "eski": eski, "yeni": yeni}]}


@pytest.fixture
def wp(tmp_path, monkeypatch):
    """Iki alanli WordPress plani; gercek hedef secimi sahte REST oturumuyla calisir."""
    sahte = SahteWP(nesneler={
        ("pages", 12): {"title": "Hakkımızda", "content": "<p>x</p>", "link": WP_SITE + "/hakkimizda/"},
        ("posts", 7): {"title": "Yazı", "content": "<p>y</p>", "link": WP_SITE + "/yazi/"}})

    def adaptor():
        return WordPressAdaptoru(WP_SITE, "editor", WP_PAROLA, alanlar=(BASLIK, YAZI), oturum=sahte)
    monkeypatch.setenv("SEO_WP_PAROLA", WP_PAROLA)
    monkeypatch.delenv("SEO_WP_HEDEF", raising=False)

    def yeni_adaptor(tur, **ayar):
        return adaptor_olustur(tur, **{**ayar, "oturum": sahte})

    monkeypatch.setattr(yonetici, "adaptor_olustur", yeni_adaptor)
    ilk = adaptor()
    plan = {"hedef": {"adaptor": ilk.tanim(), "temel_url": TEMEL}, "dosya_hashleri": ilk.hashler(),
            "degisiklikler": [_wp_degisiklik("D001", BASLIK, "Hakkımızda", "Biz Kimiz?", "title_kisa"),
                              _wp_degisiklik("D002", YAZI, "Yazı", "Yeni Yazı", "h1_yok")],
            "elle": [], "atlanan": [], "kaynak_metinleri": {}, "esik": ELLE, "model": None,
            "tarama": {"hedefler": [{"url": TEMEL}], "ayarlar": {}, "ogretme_klasoru": "", "zaman": "sonuc_1"}}
    klasor = tmp_path / "sonuclar" / "site.test" / "sonuc_1"
    klasor.mkdir(parents=True)
    (klasor / "rapor.json").write_text(json.dumps(_kayitlar("title_kisa", "h1_yok")), encoding="utf-8")
    (klasor / "degisiklikler.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    return {"sahte": sahte, "adaptor": adaptor, "plan": plan, "klasor": klasor, "sonuc": tmp_path / "sonuclar"}


def _oku_json(klasor, ad):
    return json.loads((klasor / ad).read_text(encoding="utf-8"))


def _durumlar(plan):
    return {d["id"]: d["durum"] for d in plan["degisiklikler"]}


def _post_sayisi(s):
    return sum(1 for i in s.istekler if i[0] == "POST")


def test_wp_yedek_alani_kayipsa_yazmadan_anlasilir_hata_verir(wp):
    k, s = wp["klasor"], wp["sahte"]
    del s.nesneler[("posts", 7)]
    with pytest.raises(yonetici.YoneticiHatasi, match="yedeği.*bulunamadı"):
        yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)
    assert _post_sayisi(s) == 0 and not (k / "yedek" / "manifest.json").exists()


def test_wp_uygula_yanlis_parolada_hicbir_kaydi_degistirmez(wp):
    k, s = wp["klasor"], wp["sahte"]
    plan = (k / "degisiklikler.json").read_bytes()
    s.yetki = 401
    with pytest.raises(yonetici.YoneticiHatasi, match="uygulama parolası"):
        yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)
    assert (k / "degisiklikler.json").read_bytes() == plan and not (k / "yedek").exists()
    assert not (k.parent / "son_uygulama.json").exists() and _post_sayisi(s) == 0


def test_wp_geri_al_yanlis_parolada_kaydi_korur_ve_yeniden_denenir(wp):
    k, s = wp["klasor"], wp["sahte"]
    yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)
    isaret = (k.parent / "son_uygulama.json").read_bytes()
    s.yetki = 401
    with pytest.raises(yonetici.YoneticiHatasi, match="uygulama parolası"):
        yonetici.geri_al(k.parent)
    assert (k.parent / "son_uygulama.json").read_bytes() == isaret
    s.yetki = 200
    assert yonetici.geri_al(k.parent)["eslesiyor"]


def test_uygula_wordpress_alanina_iki_asamada_yazar(wp, tmp_path):
    plan, s = wp["plan"], wp["sahte"]
    n = s.nesneler[("pages", 12)]
    dz.uygula(plan, {"kararlar": {"D001": {"karar": "onay"}}}, wp["adaptor"](), tmp_path / "y", tmp_path / "g")
    assert n["title"] == "Biz Kimiz?" and plan["dosya_guncel"] == {BASLIK: ozet_hash("Biz Kimiz?".encode())}
    assert (tmp_path / "y" / "dosyalar" / BASLIK).read_bytes() == "Hakkımızda".encode()
    # ikinci asama ayni alani ozgun metinden (yedekten) yeniden kurar
    ek = _wp_degisiklik("D003", BASLIK, "", "!", "title_uzun")
    ek["parcalar"] = [{"bas": 10, "son": 10, "eski": "", "yeni": "!"}]
    plan["degisiklikler"].append(ek)
    ozet = dz.uygula(plan, {"kararlar": {"D003": {"karar": "onay"}, "D002": {"karar": "onay"}}}, wp["adaptor"](),
                     tmp_path / "y", tmp_path / "g")
    assert not [d for d in plan["degisiklikler"] if "değişmiş" in (d.get("durum_nedeni") or "")]
    assert set(_durumlar(plan).values()) == {"uygulandi"} and ozet["yeni_uygulanan"] == 2
    assert n["title"] == "Biz Kimiz?!" and s.nesneler[("posts", 7)]["title"] == "Yeni Yazı"
    assert plan["dosya_guncel"] == wp["adaptor"]().hashler()


def test_uygula_wordpress_yedek_hatasindan_sonra_yeniden_denenebilir(wp, tmp_path):
    s = wp["sahte"]
    s.get_durumlari = [None, 500]
    with pytest.raises(OSError):
        dz.uygula(json.loads(json.dumps(wp["plan"])), WP_ONAY, wp["adaptor"](), tmp_path / "y", tmp_path / "g")
    assert _post_sayisi(s) == 0
    dz.uygula(wp["plan"], WP_ONAY, wp["adaptor"](), tmp_path / "y", tmp_path / "g")
    assert set(_durumlar(wp["plan"]).values()) == {"uygulandi"}


def test_wp_tam_geri_alma(wp):
    k = wp["klasor"]
    yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)
    assert yonetici.geri_al(k.parent)["eslesiyor"]
    plan, isaret = _oku_json(k, "degisiklikler.json"), _oku_json(k.parent, "son_uygulama.json")
    assert set(_durumlar(plan).values()) == {"geri_alindi"} and plan["dosya_guncel"] == {}
    assert "atlanan" not in plan["geri_alindi"] and isaret["durum"] == "geri_alindi"
    assert "Site yedekten uygulama öncesi haline döndü" in (k / "yonetici_raporu.html").read_text(encoding="utf-8")
    assert "DELETE" not in {i[0] for i in wp["sahte"].istekler}
    for p in k.parent.rglob("*"):
        assert not p.is_file() or WP_PAROLA.encode() not in p.read_bytes(), p


def test_kismi_geri_alma_dogru_raporlanir_ve_yeniden_denenebilir(wp):
    k, s = wp["klasor"], wp["sahte"]
    yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)
    s.nesneler[("pages", 12)]["title"] = "Elle yazıldı"
    gunluk = []
    sonuc = yonetici.geri_al(k.parent, gunluk=gunluk.append)
    neden = sonuc["atlanan"][0]["neden"]
    assert [x["yol"] for x in sonuc["atlanan"]] == [BASLIK] and "aracın son yazdığı değer değil" in neden
    assert s.nesneler[("pages", 12)]["title"] == "Elle yazıldı" and s.nesneler[("posts", 7)]["title"] == "Yazı"

    plan = _oku_json(k, "degisiklikler.json")
    d1, d2 = plan["degisiklikler"]
    assert d1["durum"] == "uygulandi" and d1["asama"] == "onayli" and d1["durum_nedeni"] == neden
    assert d2["durum"] == "geri_alindi" and "asama" not in d2 and "site" not in d2["durum_nedeni"]
    assert plan["dosya_guncel"] == {BASLIK: ozet_hash("Biz Kimiz?".encode())}
    assert plan["geri_alindi"]["atlanan"] == sonuc["atlanan"] and plan["geri_alindi"]["eslesiyor"] is False
    assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "kismen_geri_alindi"
    assert _oku_json(k, "uygulama.json")["uygulanan"] == 1

    ileti = "\n".join(gunluk)
    assert "Geri alma kısmen" in ileti and neden in ileti and "Geri alma tamam" not in ileti and "UYUMSUZ" not in ileti
    html = (k / "yonetici_raporu.html").read_text(encoding="utf-8")
    assert "kısmen geri alındı" in html and BASLIK in html and neden in html
    assert "uygulama öncesi haline döndü" not in html and "durumlar başlangıç haline döndü" not in html
    bulgular = {b["sorun"]: b for b in _oku_json(k, "bulgu_durumlari.json")["bulgular"]}
    assert bulgular["title_kisa"]["durum"] == "dogrulanmadi" and neden in bulgular["title_kisa"]["neden"]
    assert bulgular["h1_yok"]["durum"] == "onay_bekliyor"
    with pytest.raises(yonetici.YoneticiHatasi, match="kısmen geri alındı"):
        yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)

    s.nesneler[("pages", 12)]["title"] = "Biz Kimiz?"             # aracin degeri yeniden yerinde
    assert yonetici.geri_al(k.parent)["eslesiyor"] and s.nesneler[("pages", 12)]["title"] == "Hakkımızda"
    plan = _oku_json(k, "degisiklikler.json")
    assert set(_durumlar(plan).values()) == {"geri_alindi"} and plan["dosya_guncel"] == {}
    assert "atlanan" not in plan["geri_alindi"] and [a["ad"] for a in plan["asamalar"]] == ["onayli", "geri_alma"]
    assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "geri_alindi"
    with pytest.raises(yonetici.YoneticiHatasi, match="zaten geri alındı"):
        yonetici.geri_al(k.parent)


@pytest.mark.parametrize("hata", [RuntimeError("tarama çöktü"), KeyboardInterrupt()])
def test_yeniden_tarama_coker_de_plan_diskte_ve_geri_alma_calisir(wp, monkeypatch, hata):
    k = wp["klasor"]

    def patla(*a, **kw):
        raise hata
    monkeypatch.setattr(yonetici, "topluca_analiz", patla)
    with pytest.raises(type(hata)):
        yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"])
    plan = _oku_json(k, "degisiklikler.json")
    assert set(_durumlar(plan).values()) == {"uygulandi"}
    assert plan["dosya_guncel"] == wp["adaptor"]().hashler()
    # asama yazildi ama olculmedi: yeniden calistirma baslangic taramasini bu asamanin olcumu saymasin
    assert [(a["ad"], a["tarama"]) for a in plan["asamalar"]] == [("onayli", None)]
    assert _oku_json(k.parent, "son_uygulama.json")["asamalar"] == ["onayli"]
    with pytest.raises(yonetici.YoneticiHatasi, match="zaten uygulandı"):
        yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)
    sonuc = yonetici.geri_al(k.parent)
    assert sonuc["eslesiyor"] and sonuc["geri_yazilan"] == 2 and not sonuc["atlanan"]
    assert set(_durumlar(_oku_json(k, "degisiklikler.json")).values()) == {"geri_alindi"}


@pytest.mark.parametrize("bozuk", [False, True])
def test_geri_al_plan_okunamazsa_wordpress_alanlarina_yazmaz(wp, bozuk):
    k, s = wp["klasor"], wp["sahte"]
    yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)
    once = _post_sayisi(s)
    if bozuk:                                       # bozuk plan, geri almadan sonra bugunku gibi hata verir
        (k / "degisiklikler.json").write_text("{bozuk", encoding="utf-8")
        with pytest.raises(ValueError):
            yonetici.geri_al(k.parent)
    else:
        (k / "degisiklikler.json").unlink()
        assert len(yonetici.geri_al(k.parent)["atlanan"]) == 2
    assert _post_sayisi(s) == once
    assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "kismen_geri_alindi"


# ------------------------------------------------------------------ kesintiye dayanikli yazma (R10-R13)
H_ILK, H_YENI = ozet_hash("Hakkımızda".encode()), ozet_hash("Biz Kimiz?".encode())


def _uygula_kesilir(wp, onay=WP_ONAY):
    with pytest.raises(KeyboardInterrupt):
        yonetici.uygula_ve_dogrula(wp["klasor"], onay, wp["sonuc"], tekrar_tara=False)


def _kes(*a, **kw):
    raise KeyboardInterrupt


def _basliklar(wp):
    return [wp["sahte"].nesneler[k]["title"] for k in (("pages", 12), ("posts", 7))]


def _tam_geri_al(wp):
    k = wp["klasor"]
    sonuc = yonetici.geri_al(k.parent)
    plan = _oku_json(k, "degisiklikler.json")
    assert sonuc["eslesiyor"] and not sonuc["atlanan"] and _basliklar(wp) == ["Hakkımızda", "Yazı"]
    assert plan["dosya_guncel"] == {} and "dosya_yaziliyor" not in plan and "yarim_asama" not in plan
    assert "uygulandi" not in _durumlar(plan).values()
    assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "geri_alindi"
    return plan


def test_kesinti_post_kaydedildikten_sonra(wp):
    k, s = wp["klasor"], wp["sahte"]

    def kes():
        # POST aninda niyet ve isaret diskte
        assert _oku_json(k, "degisiklikler.json")["dosya_yaziliyor"] == {BASLIK: [H_YENI]}
        assert _oku_json(k.parent, "son_uygulama.json")["sonuc"] == str(k)
        raise KeyboardInterrupt
    s.sonra_post = kes
    _uygula_kesilir(wp)
    assert _basliklar(wp) == ["Biz Kimiz?", "Yazı"]
    _tam_geri_al(wp)


def test_kesinti_iki_alan_arasinda_ve_yarim_asama_yeniden_calistirilmaz(wp, monkeypatch):
    k, asil = wp["klasor"], dz._ozgun_icerik
    with monkeypatch.context() as m:
        m.setattr(dz, "_ozgun_icerik",
                  lambda plan, a, dosya, yedek: _kes() if dosya == YAZI else asil(plan, a, dosya, yedek))
        _uygula_kesilir(wp)
    plan = _oku_json(k, "degisiklikler.json")
    assert plan["dosya_guncel"] == {BASLIK: H_YENI} and "dosya_yaziliyor" not in plan
    assert _durumlar(plan) == {"D001": "uygulandi", "D002": "oneriliyor"} and not plan.get("asamalar")
    onaylar = (k / "onaylar.json").read_bytes()
    once = _post_sayisi(wp["sahte"])
    with pytest.raises(yonetici.YoneticiHatasi, match="yarıda kaldı"):
        yonetici.uygula_ve_dogrula(k, {}, wp["sonuc"], tekrar_tara=False)
    assert (k / "onaylar.json").read_bytes() == onaylar and _post_sayisi(wp["sahte"]) == once
    assert _durumlar(_tam_geri_al(wp)) == {"D001": "geri_alindi", "D002": "oneriliyor"}


@pytest.mark.parametrize("ad", ["son_uygulama.json", "degisiklikler.json"])
@pytest.mark.parametrize("once_kes", [False, True])
def test_ilk_plan_ve_isaret_kayitlari_arasinda_kesinti_cikmaza_sokmaz(wp, monkeypatch, ad, once_kes):
    k, asil = wp["klasor"], yonetici._json_yaz

    def kaydet(yol, veri):
        if yol.name == ad and once_kes:
            raise KeyboardInterrupt
        asil(yol, veri)
        if yol.name == ad:
            raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(yonetici, "_json_yaz", kaydet)
        _uygula_kesilir(wp)
    assert _post_sayisi(wp["sahte"]) == 0
    # yeniden calistirma engelleniyorsa geri alma mumkun olmali
    assert not _oku_json(k, "degisiklikler.json").get("yarim_asama") or (k.parent / "son_uygulama.json").exists()
    if (k.parent / "son_uygulama.json").exists():
        _tam_geri_al(wp)
    else:
        yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)
        assert _basliklar(wp) == ["Biz Kimiz?", "Yeni Yazı"]


@pytest.mark.parametrize("kaydoldu", [False, True])
def test_kesinti_ikinci_asamada(wp, kaydoldu):
    k, s = wp["klasor"], wp["sahte"]
    plan = wp["plan"]
    yonetici.asama_uygula(k, plan, {"kararlar": {"D001": {"karar": "onay"}}}, "onayli", wp["sonuc"], tekrar_tara=False)
    ek = _wp_degisiklik("D003", BASLIK, "", "!", "title_uzun")
    ek["parcalar"] = [{"bas": 10, "son": 10, "eski": "", "yeni": "!"}]
    plan["degisiklikler"].append(ek)
    if kaydoldu:
        s.sonra_post = _kes
    else:
        s.post, asil = _kes, s.post
    with pytest.raises(KeyboardInterrupt):
        yonetici.asama_uygula(k, plan, {"kararlar": {"D003": {"karar": "onay"}}}, "onayli", wp["sonuc"],
                              tekrar_tara=False)
    if not kaydoldu:
        s.post = asil
    diskte = _oku_json(k, "degisiklikler.json")
    assert diskte["dosya_guncel"] == {BASLIK: H_YENI}
    assert diskte["dosya_yaziliyor"] == {BASLIK: [ozet_hash("Biz Kimiz?!".encode())]}
    assert _basliklar(wp)[0] == ("Biz Kimiz?!" if kaydoldu else "Biz Kimiz?")
    _tam_geri_al(wp)


def test_kesintiden_sonra_baskasinin_duzenlemesi_ezilmez(wp):
    s = wp["sahte"]
    s.sonra_post = _kes
    _uygula_kesilir(wp)
    s.nesneler[("pages", 12)]["title"] = "Elle"
    once = _post_sayisi(s)
    assert [x["yol"] for x in yonetici.geri_al(wp["klasor"].parent)["atlanan"]] == [BASLIK]
    assert _basliklar(wp)[0] == "Elle" and _post_sayisi(s) == once


def test_kesinti_aninda_wp_degeri_degistirdiyse_alan_ezilmez_ve_bildirilir(wp):
    """Bilinen sinir: surec, WordPress'in degistirerek kaydettigi degeri goremeden olurse o deger baskasinin
    duzenlemesinden ayirt edilemez. Geri alma alani ezmez, tamam da demez."""
    k, s = wp["klasor"], wp["sahte"]
    s.normalize = lambda alan, v: "Biz" if v == "Biz Kimiz?" else v
    s.sonra_post = _kes
    _uygula_kesilir(wp)
    for _ in range(2):
        sonuc = yonetici.geri_al(k.parent)
        assert [x["yol"] for x in sonuc["atlanan"]] == [BASLIK] and not sonuc["eslesiyor"]
        assert "yarıda kalmış ya da sonucu belirsiz" in sonuc["atlanan"][0]["neden"]
        assert _basliklar(wp)[0] == "Biz" and _oku_json(k, "degisiklikler.json")["dosya_yaziliyor"] == {BASLIK: [H_YENI]}
        assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "kismen_geri_alindi"
    bulgular = {b["sorun"]: b for b in _oku_json(k, "bulgu_durumlari.json")["bulgular"]}
    assert bulgular["title_kisa"]["durum"] == "basarisiz" and "geri alınamadı" in bulgular["title_kisa"]["neden"]


def test_tek_yazma_basarisiz_geri_yazmayla_kaldiysa_geri_alinabilir(wp):
    k, s = wp["klasor"], wp["sahte"]
    s.normalize = lambda alan, v: "Biz" if v == "Biz Kimiz?" else v
    s.post_durumlari = [None, 500]
    yonetici.uygula_ve_dogrula(k, {"kararlar": {"D001": {"karar": "onay"}}}, wp["sonuc"], tekrar_tara=False)
    plan = _oku_json(k, "degisiklikler.json")
    assert plan["degisiklikler"][0]["durum"] == "basarisiz" and _basliklar(wp)[0] == "Biz"
    assert plan["dosya_yaziliyor"] == {BASLIK: [H_YENI, ozet_hash(b"Biz")]} and plan["dosya_guncel"] == {}
    assert plan["asamalar"][0]["tarama"] is None           # site degismis olabilir: baslangic olcumu gecerli degil
    assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "uygulandi"
    _tam_geri_al(wp)


def test_gec_kaydedilen_post_geri_alinabilir(wp):
    k, s = wp["klasor"], wp["sahte"]
    s.post_durumlari = [500]
    yonetici.uygula_ve_dogrula(k, {"kararlar": {"D001": {"karar": "onay"}}}, wp["sonuc"], tekrar_tara=False)
    assert _oku_json(k, "degisiklikler.json")["dosya_yaziliyor"] == {BASLIK: [H_YENI]}
    s.nesneler[("pages", 12)]["title"] = "Biz Kimiz?"       # istek sunucuda sonradan islendi
    _tam_geri_al(wp)


def test_kesin_hata_yeni_niyeti_siler_eskisini_korur(wp, tmp_path):
    plan, s = wp["plan"], wp["sahte"]
    plan["dosya_yaziliyor"] = {BASLIK: ["a" * 64]}
    s.post_durumlari = [403]
    dz.uygula(plan, {"kararlar": {"D001": {"karar": "onay"}}}, wp["adaptor"](), tmp_path / "y", tmp_path / "g")
    assert plan["dosya_yaziliyor"] == {BASLIK: ["a" * 64]} and plan["dosya_guncel"] == {}


def test_ara_kayit_her_yazmadan_once_ve_sonuctan_sonra_cagrilir(wp, tmp_path):
    plan, s, olaylar = wp["plan"], wp["sahte"], []
    s.post_durumlari = [None, 403]

    def ara_kayit(yazilacak):
        olaylar.append((yazilacak, _post_sayisi(s), sorted(plan.get("dosya_yaziliyor") or {}),
                        sorted(plan["dosya_guncel"]), _durumlar(plan)["D002"]))
    dz.uygula(plan, WP_ONAY, wp["adaptor"](), tmp_path / "y", tmp_path / "g", ara_kayit=ara_kayit)
    assert olaylar == [(True, 0, [BASLIK], [], "oneriliyor"), (False, 1, [], [BASLIK], "oneriliyor"),
                       (True, 1, [YAZI], [BASLIK], "oneriliyor"), (False, 2, [], [BASLIK], "basarisiz")]


@pytest.mark.parametrize("onceki", [None, b'{"sonuc":  "baska",\n "durum": "uygulandi"}'])
def test_hicbir_sey_yazilmadiysa_onceki_isaret_geri_konur(tmp_path, monkeypatch, onceki):
    a = _site(tmp_path)
    plan = _plan(a)
    klasor = tmp_path / "sonuclar" / "site.test" / "sonuc_1"
    klasor.mkdir(parents=True)
    (klasor / "rapor.json").write_text("[]", encoding="utf-8")
    isaret = klasor.parent / "son_uygulama.json"
    if onceki is not None:
        isaret.write_bytes(onceki)
    goruldu = []

    def yazamaz(self, yol, veri):
        goruldu.append(json.loads(isaret.read_text(encoding="utf-8"))["sonuc"])
        raise OSError("disk dolu")
    monkeypatch.setattr(YerelDosyaAdaptoru, "yaz", yazamaz)
    yonetici.asama_uygula(klasor, plan, {"kural_hepsi": True}, "onayli", tmp_path / "sonuclar", tekrar_tara=False)
    assert goruldu == [str(klasor)]
    assert (isaret.read_bytes() if isaret.exists() else None) == onceki
    diskte = _oku_json(klasor, "degisiklikler.json")
    assert "dosya_yaziliyor" not in diskte and "yarim_asama" not in diskte


def test_json_yaz_atomik(tmp_path, monkeypatch):
    yol, veri = tmp_path / "x.json", {"a": "çığ", "b": [1, {"c": "satır\nsonu"}]}
    yonetici._json_yaz(yol, veri)
    beklenen = tmp_path / "beklenen.json"
    beklenen.write_text(json.dumps(veri, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    eski = yol.read_bytes()
    assert eski == beklenen.read_bytes()
    beklenen.unlink()

    def patla(*a):
        raise OSError("yarıda kaldı")
    for ad in ("replace", "fsync"):
        with monkeypatch.context() as m:
            m.setattr(yonetici.os, ad, patla)
            with pytest.raises(OSError, match="yarıda kaldı"):
                yonetici._json_yaz(yol, {"a": 2})
        assert yol.read_bytes() == eski and [p.name for p in tmp_path.iterdir()] == ["x.json"]


def test_json_yaz_baska_surec_dosyayi_acik_tutarsa_yeniden_dener(tmp_path, monkeypatch):
    yol, asil, deneme = tmp_path / "x.json", os.replace, []
    yol.write_text("{}", encoding="utf-8")

    def mesgul(a, b):
        deneme.append(1)
        if len(deneme) < 3:
            raise PermissionError("dosya kullanımda")
        return asil(a, b)
    monkeypatch.setattr(yonetici.os, "replace", mesgul)
    monkeypatch.setattr(yonetici.time, "sleep", lambda s: None)
    yonetici._json_yaz(yol, {"a": 1})
    assert len(deneme) == 3 and json.loads(yol.read_text(encoding="utf-8")) == {"a": 1}


def test_disarida_degisen_alan_geri_almayi_engellemez_ve_dogru_raporlanir(wp):
    k, s = wp["klasor"], wp["sahte"]
    yonetici.uygula_ve_dogrula(k, {"kararlar": {"D001": {"karar": "onay"}}}, wp["sonuc"], tekrar_tara=False)
    s.nesneler[("posts", 7)]["title"] = "Elle"
    gunluk = []
    sonuc = yonetici.geri_al(k.parent, gunluk=gunluk.append)
    assert sonuc["eslesiyor"] and sonuc["disarida_degisen"] == [YAZI] and _basliklar(wp) == ["Hakkımızda", "Elle"]
    plan = _oku_json(k, "degisiklikler.json")
    assert plan["geri_alindi"]["disarida_degisen"] == [YAZI] and plan["asamalar"][-1]["tarama"] is None
    assert plan["degisiklikler"][0]["durum"] == "geri_alindi" and "site" not in plan["degisiklikler"][0]["durum_nedeni"]
    assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "geri_alindi"
    ileti, html = "\n".join(gunluk), (k / "yonetici_raporu.html").read_text(encoding="utf-8")
    assert YAZI in ileti and "tüm dosyaların" not in ileti and "UYUMSUZ" not in ileti
    assert YAZI in html and "uygulama öncesi haline döndü" not in html and "tüm dosyaların hash" not in html


def test_kismi_geri_almadan_sonra_geri_yazilan_alani_duzenlemek_yeniden_denemeyi_engellemez(wp):
    k, s = wp["klasor"], wp["sahte"]
    yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)
    s.nesneler[("pages", 12)]["title"] = "Gecici"
    assert yonetici.geri_al(k.parent)["atlanan"]
    s.nesneler[("pages", 12)]["title"] = "Biz Kimiz?"
    s.nesneler[("posts", 7)]["title"] = "Sonradan elle"
    sonuc = yonetici.geri_al(k.parent)
    assert sonuc["eslesiyor"] and sonuc["disarida_degisen"] == [YAZI]
    assert _basliklar(wp) == ["Hakkımızda", "Sonradan elle"]
    assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "geri_alindi"


def test_dosya_guncel_yoksa_hicbir_alan_yazilmadi_sayilmaz(wp):
    k, s = wp["klasor"], wp["sahte"]
    yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)
    plan = _oku_json(k, "degisiklikler.json")
    del plan["dosya_guncel"]
    (k / "degisiklikler.json").write_text(json.dumps(plan), encoding="utf-8")
    for _ in range(2):                                     # ilk deneme bos kayit birakip ikinciyi yaniltmasin
        assert len(yonetici.geri_al(k.parent)["atlanan"]) == 2
    assert _basliklar(wp) == ["Biz Kimiz?", "Yeni Yazı"]


@pytest.mark.parametrize("kismi", [False, True])
def test_geri_alma_taramasi_coker_de_diskteki_durumlar_tutarli(wp, monkeypatch, kismi):
    k, s = wp["klasor"], wp["sahte"]
    yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)
    if kismi:
        s.nesneler[("pages", 12)]["title"] = "Elle"
    monkeypatch.setattr(yonetici, "topluca_analiz", _kes)
    with pytest.raises(KeyboardInterrupt):
        yonetici.geri_al(k.parent, tekrar_tara=True)
    plan, isaret = _oku_json(k, "degisiklikler.json"), _oku_json(k.parent, "son_uygulama.json")
    assert _durumlar(plan) == {"D001": "uygulandi" if kismi else "geri_alindi", "D002": "geri_alindi"}
    assert isaret["durum"] == ("kismen_geri_alindi" if kismi else "geri_alindi")
    assert plan["geri_alindi"]["zaman"] == isaret["geri_alma_zamani"]
    assert plan["asamalar"][-1]["ad"] == "geri_alma" and plan["asamalar"][-1]["tarama"] == (None if kismi else "")
    assert set(plan["dosya_guncel"]) == ({BASLIK} if kismi else set())


def test_geri_alma_plan_ile_isaret_arasinda_kesilirse_yeniden_deneme_tamamlar(wp, monkeypatch):
    k, asil = wp["klasor"], yonetici._json_yaz
    yonetici.uygula_ve_dogrula(k, WP_ONAY, wp["sonuc"], tekrar_tara=False)
    with monkeypatch.context() as m:
        m.setattr(yonetici, "_json_yaz",
                  lambda yol, veri: _kes() if yol.name == "son_uygulama.json" else asil(yol, veri))
        with pytest.raises(KeyboardInterrupt):
            yonetici.geri_al(k.parent)
    assert set(_durumlar(_oku_json(k, "degisiklikler.json")).values()) == {"geri_alindi"}   # plan isaretten once
    assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "uygulandi"
    assert [a["ad"] for a in _tam_geri_al(wp)["asamalar"]] == ["onayli", "geri_alma"]


# ------------------------------------------------------------------ duzeltme turu 1
BASLIK_ONAY, YAZI_ONAY = ({"kararlar": {i: {"karar": "onay"}}} for i in ("D001", "D002"))


def _asama(wp, onay=BASLIK_ONAY, asama="onayli", klasor=None):
    """Yeni surec gibi: plan diskten okunur, adaptor her asamada yeniden kurulur."""
    k = klasor or wp["klasor"]
    return yonetici.asama_uygula(k, _oku_json(k, "degisiklikler.json"), onay, asama, wp["sonuc"], tekrar_tara=False)


def test_yedege_giren_baska_duzenleme_geri_almayla_geri_gelmez(wp, monkeypatch):
    # duzenleme yedege girer, ilk isaretten once surec olur, duzenleme geri alinir, yeniden calistirilir
    k, s = wp["klasor"], wp["sahte"]
    s.nesneler[("pages", 12)]["title"] = "Gecici duzenleme"
    with monkeypatch.context() as m:
        m.setattr(dz, "_ozgun_icerik", _kes)
        _uygula_kesilir(wp)
    assert not (k.parent / "son_uygulama.json").exists()
    s.nesneler[("pages", 12)]["title"] = "Hakkımızda"
    _asama(wp, WP_ONAY)
    plan = _oku_json(k, "degisiklikler.json")
    assert _durumlar(plan) == {"D001": "basarisiz", "D002": "uygulandi"} and BASLIK not in plan["dosya_guncel"]
    assert "yedek" in plan["degisiklikler"][0]["durum_nedeni"] and _basliklar(wp) == ["Hakkımızda", "Yeni Yazı"]
    sonuc = yonetici.geri_al(k.parent)
    assert _basliklar(wp) == ["Hakkımızda", "Yazı"] and sonuc["disarida_degisen"] == [BASLIK]


def test_yazilmayan_alan_bayat_yedekle_ezilmez(wp):
    k, s = wp["klasor"], wp["sahte"]
    s.nesneler[("pages", 12)]["title"] = "Gecici duzenleme"
    _asama(wp, YAZI_ONAY)
    s.nesneler[("pages", 12)]["title"] = "Hakkımızda"
    plan = _oku_json(k, "degisiklikler.json")
    plan["degisiklikler"][0]["parcalar"][0]["eski"] = "uyusmaz"          # degisiklik denetimden gecmez
    yonetici._json_yaz(k / "degisiklikler.json", plan)
    _asama(wp, BASLIK_ONAY)
    assert [i[1] for i in s.istekler if i[0] == "POST"] == [WP_SITE + "/wp-json/wp/v2/posts/7"]
    sonuc = yonetici.geri_al(k.parent)
    assert _basliklar(wp) == ["Hakkımızda", "Yazı"] and sonuc["disarida_degisen"] == [BASLIK]


def test_yedek_manifestinde_olmayan_alana_yazilmaz(wp, tmp_path):
    wp["adaptor"]().yedekle(tmp_path / "y")
    yol = tmp_path / "y" / "manifest.json"
    bilgi = json.loads(yol.read_text(encoding="utf-8"))
    del bilgi["dosyalar"][BASLIK]
    yol.write_text(json.dumps(bilgi), encoding="utf-8")
    dz.uygula(wp["plan"], BASLIK_ONAY, wp["adaptor"](), tmp_path / "y", tmp_path / "g")
    assert wp["plan"]["degisiklikler"][0]["durum"] == "basarisiz" and _post_sayisi(wp["sahte"]) == 0


def test_baska_hedefin_yedegiyle_siteye_yazilmaz(wp):
    k = wp["klasor"]
    wp["adaptor"]().yedekle(k / "yedek")
    yol = k / "yedek" / "manifest.json"
    bilgi = json.loads(yol.read_text(encoding="utf-8"))
    bilgi["adaptor"]["site"] = "https://other.test"
    yol.write_text(json.dumps(bilgi), encoding="utf-8")
    with pytest.raises(yazma.YolGuvenligiHatasi, match="Yedek başka bir hedef"):
        _asama(wp)
    assert _post_sayisi(wp["sahte"]) == 0


def test_yazilmayan_alan_disarida_degisen_sayilir(wp):
    k, s = wp["klasor"], wp["sahte"]
    plan = _oku_json(k, "degisiklikler.json")
    plan["degisiklikler"][0]["parcalar"][0]["eski"] = "uyusmaz"          # degisiklik denetimden gecmez
    yonetici._json_yaz(k / "degisiklikler.json", plan)
    _asama(wp, WP_ONAY)
    assert _oku_json(k, "degisiklikler.json")["dosya_guncel"][BASLIK] == H_ILK     # kayit bicimi ayni kalir
    s.nesneler[("pages", 12)]["title"] = "Elle"
    sonuc = yonetici.geri_al(k.parent)
    assert sonuc["atlanan"] == [] and sonuc["disarida_degisen"] == [BASLIK] and sonuc["eslesiyor"]
    assert _basliklar(wp) == ["Elle", "Yazı"]
    assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "geri_alindi"


def test_son_yazilanlar_ozgun_hashi_atlar_bekleyen_niyeti_korur():
    plan = {"dosya_hashleri": {"a": "h1", "b": "h2"}, "dosya_guncel": {"a": "h1", "b": "h3", "c": "h1"},
            "dosya_yaziliyor": {"a": ["n"]}}
    assert yonetici._son_yazilanlar(plan) == {"a": ["n"], "b": ["h3"], "c": ["h1"]}


# GET sirasi sabitlenmez: okuma hatalari kacinci POST istenirse ondan sonra baslar
def _posttan_sonra_okunamaz(s, kacinci):
    asil, sayac = s.post, []

    def post(*args, **kw):
        sayac.append(1)
        yanit = asil(*args, **kw)
        if len(sayac) == kacinci:
            s.get_durumlari = [500, 500]
        return yanit
    s.post = post


@pytest.mark.parametrize("kacinci", [1, 2])                # 1: geri okuma, 2: basarisiz geri yazma sonrasi son okuma
def test_ileri_yazmada_kanitli_deger_son_okuma_basarisizsa_da_geri_alinir(wp, kacinci):
    k, s = wp["klasor"], wp["sahte"]
    s.normalize = lambda alan, v: "Biz" if v == "Biz Kimiz?" else v
    s.post_durumlari = [None, 500] if kacinci == 2 else []
    _posttan_sonra_okunamaz(s, kacinci)
    _asama(wp)
    assert _basliklar(wp)[0] == "Biz" and _post_sayisi(s) == kacinci
    assert set(_oku_json(k, "degisiklikler.json")["dosya_yaziliyor"][BASLIK]) == {H_YENI, ozet_hash(b"Biz")}
    s.post_durumlari = []
    _tam_geri_al(wp)


@pytest.mark.parametrize("kacinci", [1, 2])
def test_geri_almada_kanitli_deger_son_okuma_basarisizsa_da_yeniden_denenir(wp, kacinci):
    k, s = wp["klasor"], wp["sahte"]
    _asama(wp)
    once = _post_sayisi(s)
    s.normalize = lambda alan, v: "Hak" if v == "Hakkımızda" else v
    s.post_durumlari = [None, 500] if kacinci == 2 else []
    _posttan_sonra_okunamaz(s, kacinci)
    assert [x["yol"] for x in yonetici.geri_al(k.parent)["atlanan"]] == [BASLIK]
    assert _basliklar(wp)[0] == "Hak" and _post_sayisi(s) == once + kacinci
    assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "kismen_geri_alindi"
    s.normalize, s.post_durumlari = None, []
    _tam_geri_al(wp)


def test_geri_almada_okunan_kanitsiz_deger_aracin_sayilmaz(wp):
    k, s = wp["klasor"], wp["sahte"]
    _asama(wp)
    s.kaydet_sonra_hata = ["zaman_asimi"]
    s.sonra_post = lambda: s.nesneler[("pages", 12)].update(title="Elle")
    for _ in range(2):
        assert [x["yol"] for x in yonetici.geri_al(k.parent)["atlanan"]] == [BASLIK]
        assert _basliklar(wp)[0] == "Elle"
        assert ozet_hash(b"Elle") not in (k / "degisiklikler.json").read_text(encoding="utf-8")


@pytest.mark.parametrize("yazilir", [False, True])
def test_sonraki_asama_onceki_belirsiz_niyeti_silmez(wp, yazilir):
    k, s = wp["klasor"], wp["sahte"]
    s.post_durumlari = [500]                               # istek sunucuda sonradan islenecek
    _asama(wp)
    plan = _oku_json(k, "degisiklikler.json")
    assert plan["dosya_yaziliyor"] == {BASLIK: [H_YENI]}
    ek = _wp_degisiklik("D003", BASLIK, "Hakkımızda", "Baska", "title_uzun")
    if not yazilir:
        ek["parcalar"][0]["eski"] = "uyusmaz"              # denetimden gecmez: hicbir sey yazilmaz
    plan["degisiklikler"].append(ek)
    yonetici._json_yaz(k / "degisiklikler.json", plan)
    once = _post_sayisi(s)
    _asama(wp, {"kararlar": {"D003": {"karar": "onay"}}})
    plan = _oku_json(k, "degisiklikler.json")
    assert _post_sayisi(s) == once + yazilir and plan["dosya_yaziliyor"] == {BASLIK: [H_YENI]}
    assert plan["dosya_guncel"] == {BASLIK: ozet_hash(b"Baska") if yazilir else H_ILK}
    assert plan["asamalar"][-1]["tarama"] is None
    s.nesneler[("pages", 12)]["title"] = "Biz Kimiz?"      # ilk asamanin istegi simdi islendi
    _tam_geri_al(wp)


def _ikinci_calisma(wp):
    """Ilk calisma sitede yasarken ayni sitenin ikinci calismasi: (klasor, ilk calismanin isaret baytlari)."""
    _asama(wp)
    k2 = wp["klasor"].parent / "sonuc_2"
    k2.mkdir()
    plan = {**_oku_json(wp["klasor"], "degisiklikler.json"), "dosya_hashleri": wp["adaptor"]().hashler(),
            "degisiklikler": [_wp_degisiklik("D001", BASLIK, "Biz Kimiz?", "Ikinci", "title_kisa")]}
    for ad in ("dosya_guncel", "asamalar"):
        plan.pop(ad)
    yonetici._json_yaz(k2 / "degisiklikler.json", plan)
    (k2 / "rapor.json").write_bytes((wp["klasor"] / "rapor.json").read_bytes())
    return k2, (k2.parent / "son_uygulama.json").read_bytes()


def _post_oncesi_kes(wp, monkeypatch, klasor, onay=None):
    """yaz'in POST'tan onceki GET'inde kesilir; plan ve isaret diskte, POST gitmemistir."""
    once = _post_sayisi(wp["sahte"])
    with monkeypatch.context() as m:
        m.setattr(WordPressAdaptoru, "_taze_nesne", _kes)
        with pytest.raises(KeyboardInterrupt):
            _asama(wp, onay or BASLIK_ONAY, klasor=klasor)
    assert _post_sayisi(wp["sahte"]) == once and _oku_json(klasor, "degisiklikler.json")["yarim_asama"]


def _plan_kaydinda(wp, monkeypatch, klasor, isaret, hata):
    """Isaret yazildiktan sonra planin kaydi basarisiz olur."""
    asil = yonetici._json_yaz

    def kaydet(yol, veri):
        if yol.name == "degisiklikler.json":
            assert (klasor.parent / "son_uygulama.json").read_bytes() != isaret
            raise hata
        asil(yol, veri)
    with monkeypatch.context() as m:
        m.setattr(yonetici, "_json_yaz", kaydet)
        with pytest.raises(type(hata)):
            _asama(wp, klasor=klasor)


def _asama_kaydindan_sonra_kes(wp, monkeypatch, klasor):
    """Asama kaydi diske yazildiktan sonra, isaret kesinlesmeden ya da geri konmadan kesilir."""
    asil = yonetici._json_yaz

    def kaydet(yol, veri):
        asil(yol, veri)
        if yol.name == "degisiklikler.json" and veri.get("asamalar"):
            raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(yonetici, "_json_yaz", kaydet)
        with pytest.raises(KeyboardInterrupt):
            _asama(wp, klasor=klasor)


def _ilk_calisma_geri_alinabilir(wp, isaret):
    assert (wp["klasor"].parent / "son_uygulama.json").read_bytes() == isaret
    assert _basliklar(wp)[0] == "Biz Kimiz?"
    _tam_geri_al(wp)


@pytest.mark.parametrize("durum", ["post_oncesi", "plan_kaydi", "403"])
def test_hicbir_sey_yazmadan_kesilen_calisma_onceki_isareti_kaybettirmez(wp, monkeypatch, durum):
    k2, isaret = _ikinci_calisma(wp)
    if durum == "post_oncesi":
        _post_oncesi_kes(wp, monkeypatch, k2)
    elif durum == "plan_kaydi":
        _plan_kaydinda(wp, monkeypatch, k2, isaret, KeyboardInterrupt())
    else:
        wp["sahte"].post_durumlari = [403]
        _asama_kaydindan_sonra_kes(wp, monkeypatch, k2)
    gunluk = []
    sonuc = yonetici.geri_al(k2.parent, gunluk=gunluk.append)
    assert sonuc["geri_yazilan"] == 0 and not sonuc["atlanan"]
    assert "önceki uygulamanın kaydı" in "\n".join(gunluk)
    assert _oku_json(k2, "degisiklikler.json")["geri_alindi"]["eslesiyor"]
    _ilk_calisma_geri_alinabilir(wp, isaret)


@pytest.mark.parametrize("sonra", ["403", "kesinti", "yazildi"])
def test_plan_kaydi_kesilip_yeniden_calistirinca_onceki_isaret_korunur(wp, monkeypatch, sonra):
    k2, isaret = _ikinci_calisma(wp)
    for _ in range(2):
        _plan_kaydinda(wp, monkeypatch, k2, isaret, KeyboardInterrupt())
    if sonra == "kesinti":
        _post_oncesi_kes(wp, monkeypatch, k2)
        yonetici.geri_al(k2.parent)
    elif sonra == "403":
        wp["sahte"].post_durumlari = [403]
        _asama(wp, klasor=k2)
    else:                                                  # yazan calismada onceki isaret artik tasinmaz
        _asama(wp, klasor=k2)
        bilgi = _oku_json(k2.parent, "son_uygulama.json")
        assert bilgi["sonuc"] == str(k2) and "onceki_isaret" not in bilgi
        yonetici.geri_al(k2.parent)
        bilgi = _oku_json(k2.parent, "son_uygulama.json")
        assert _basliklar(wp)[0] == "Biz Kimiz?"
        assert bilgi["durum"] == "geri_alindi" and bilgi["sonuc"] == str(k2)
        return
    _ilk_calisma_geri_alinabilir(wp, isaret)


def test_yazmadan_onceki_hata_onceki_isareti_geri_koyar(wp, monkeypatch):
    k2, isaret = _ikinci_calisma(wp)
    _plan_kaydinda(wp, monkeypatch, k2, isaret, OSError("disk dolu"))
    assert not _oku_json(k2, "degisiklikler.json").get("yarim_asama")
    _ilk_calisma_geri_alinabilir(wp, isaret)


def test_yazma_baslamis_olabilecekse_hata_isareti_geri_koymaz(wp, monkeypatch):
    k2, _ = _ikinci_calisma(wp)

    def yaz(self, yol, veri):
        self._yaz(yol, veri)
        raise RuntimeError("beklenmeyen hata")
    with monkeypatch.context() as m:
        m.setattr(WordPressAdaptoru, "yaz", yaz)
        with pytest.raises(RuntimeError):
            _asama(wp, klasor=k2)
    assert _basliklar(wp)[0] == "Ikinci" and _oku_json(k2.parent, "son_uygulama.json")["sonuc"] == str(k2)
    assert yonetici.geri_al(k2.parent)["geri_yazilan"] == 1 and _basliklar(wp)[0] == "Biz Kimiz?"
    bilgi = _oku_json(k2.parent, "son_uygulama.json")      # yazmis calisma: onceki isaret geri konmaz
    assert bilgi["durum"] == "geri_alindi" and bilgi["sonuc"] == str(k2) and "onceki_isaret" not in bilgi


def test_kismi_geri_almada_onceki_isaret_cozulene_kadar_korunur(wp, monkeypatch):
    k2, isaret = _ikinci_calisma(wp)
    _post_oncesi_kes(wp, monkeypatch, k2)
    wp["sahte"].nesneler[("pages", 12)]["title"] = "Elle"
    assert yonetici.geri_al(k2.parent)["atlanan"]
    assert _oku_json(k2.parent, "son_uygulama.json")["durum"] == "kismen_geri_alindi"
    wp["sahte"].nesneler[("pages", 12)]["title"] = "Biz Kimiz?"
    yonetici.geri_al(k2.parent)
    _ilk_calisma_geri_alinabilir(wp, isaret)


def test_yazmis_calismanin_bos_asamasi_kendi_isaretini_kaybettirmez(wp, monkeypatch):
    # ilk asama yazdi ve plana kaydedildi, isaret kesinlesmeden kesildi; sonraki asama 403 alir: baska
    # calismanin isareti geri konup sitedeki yazma sahipsiz birakilmaz
    k2, _ = _ikinci_calisma(wp)
    _asama_kaydindan_sonra_kes(wp, monkeypatch, k2)
    plan = _oku_json(k2, "degisiklikler.json")
    assert _basliklar(wp)[0] == "Ikinci" and "yarim_asama" not in plan
    plan["degisiklikler"].append(_wp_degisiklik("D002", YAZI, "Yazı", "Yeni Yazı", "h1_yok"))
    yonetici._json_yaz(k2 / "degisiklikler.json", plan)
    wp["sahte"].post_durumlari = [403]
    _asama(wp, YAZI_ONAY, klasor=k2)
    assert _oku_json(k2.parent, "son_uygulama.json")["sonuc"] == str(k2)
    assert yonetici.geri_al(k2.parent)["geri_yazilan"] == 1 and _basliklar(wp) == ["Biz Kimiz?", "Yazı"]


def test_ayni_calismanin_eski_isareti_geri_almadan_sonra_geri_konmaz(wp, monkeypatch):
    k = wp["klasor"]
    _asama(wp)                                             # bu calismanin ilk asamasi yazdi
    _post_oncesi_kes(wp, monkeypatch, k, YAZI_ONAY)
    wp["sahte"].nesneler[("pages", 12)]["title"] = "Hakkımızda"      # elle eski haline donduruldu
    assert yonetici.geri_al(k.parent)["geri_yazilan"] == 0
    assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "geri_alindi"


def test_geri_al_komutu_geri_alinan_calismayi_ozetler(wp, monkeypatch):
    import argparse
    import yonet
    k2, isaret = _ikinci_calisma(wp)
    _post_oncesi_kes(wp, monkeypatch, k2)
    (wp["klasor"] / "yonetici_raporu.json").write_text(json.dumps({"calisma": 1}), encoding="utf-8")
    ozetlenen = []
    monkeypatch.setattr(yonet, "_asama_ozeti_yaz", ozetlenen.append)
    assert yonet.komut_geri_al(argparse.Namespace(klasor=str(k2), tekrar_tara=False)) == 0
    assert (k2.parent / "son_uygulama.json").read_bytes() == isaret
    assert len(ozetlenen) == 1 and "calisma" not in ozetlenen[0]


@pytest.fixture(params=["yerel", "wordpress"])
def yedeklenen(request, wp, tmp_path):
    return _site(tmp_path) if request.param == "yerel" else wp["adaptor"]()


@pytest.mark.parametrize("an", ["dosya", "manifest_sonrasi"])
def test_yedek_alinirken_kesilirse_yeniden_calistirma_engellenmez(yedeklenen, tmp_path, monkeypatch, an):
    hedef = tmp_path / "calisma" / "yedek"
    with monkeypatch.context() as m:
        m.setattr("shutil.rmtree", lambda *a, **kw: None)         # surec oldurulurse temizlik de calismaz
        m.setattr(*((Path, "write_bytes") if an == "dosya" else (yazma, "yerine_koy")), _kes)
        with pytest.raises(KeyboardInterrupt):
            yedeklenen.yedekle(hedef)
    assert not hedef.exists()
    kalan = list(hedef.parent.iterdir())
    manifestler = [p.read_bytes() for p in hedef.parent.glob("*/manifest.json")]
    assert len(kalan) == 1 and len(manifestler) == (an == "manifest_sonrasi")
    manifest = yedeklenen.yedekle(hedef)
    assert manifest == yedeklenen.hashler() and (hedef / "manifest.json").exists() and kalan[0].exists()
    for p, veri in zip(kalan[0].glob("manifest.json"), manifestler):      # manifesti olan klasore dokunulmaz
        assert p.read_bytes() == veri


def test_manifestsiz_yedek_klasoru_silinmeden_kenara_alinir(yedeklenen, tmp_path):
    hedef = tmp_path / "calisma" / "yedek"
    (hedef / "dosyalar").mkdir(parents=True)
    (hedef / "dosyalar" / "yarim").write_bytes(b"eski")
    assert yedeklenen.yedekle(hedef) == yedeklenen.hashler()
    assert not (hedef / "dosyalar" / "yarim").exists()
    assert [p.read_bytes() for p in hedef.parent.glob("*/dosyalar/yarim")] == [b"eski"]


def test_manifesti_olan_yedek_klasorune_dokunulmaz(yedeklenen, tmp_path):
    hedef = tmp_path / "calisma" / "yedek"
    yedeklenen.yedekle(hedef)
    once = {p: p.read_bytes() for p in hedef.parent.rglob("*") if p.is_file()}
    with pytest.raises(FileExistsError):
        yedeklenen.yedekle(hedef)
    assert {p: p.read_bytes() for p in hedef.parent.rglob("*") if p.is_file()} == once


@pytest.mark.parametrize("ariza", ["kayip", "farkli"])     # aygit adi (dosya olusmaz), harf farki cakismasi
def test_dogrulanamayan_yedek_yayimlanmaz(yedeklenen, tmp_path, monkeypatch, ariza):
    hedef = tmp_path / "calisma" / "yedek"
    asil = Path.write_bytes
    with monkeypatch.context() as m:
        m.setattr(Path, "write_bytes", lambda p, veri: len(veri) if ariza == "kayip" else asil(p, b"baska"))
        with pytest.raises(OSError, match="Yedek doğrulanamadı"):
            yedeklenen.yedekle(hedef)
    assert not hedef.exists() and list(hedef.parent.iterdir()) == []
    assert yedeklenen.yedekle(hedef) == yedeklenen.hashler()


def test_dogrulanamayan_yedekte_siteye_yazilmaz(wp, monkeypatch):
    s, asil = wp["sahte"], Path.write_bytes
    monkeypatch.setattr(Path, "write_bytes",               # ikinci alan birincinin dosyasinin uzerine yazilir
                        lambda p, veri: asil(p, b"cakisan") if p.name == "title" else asil(p, veri))
    with pytest.raises(OSError, match="Yedek doğrulanamadı"):
        _asama(wp)
    assert _post_sayisi(s) == 0 and not (wp["klasor"].parent / "son_uygulama.json").exists()
    assert not (wp["klasor"] / "yedek").exists()


def test_yedek_gecici_klasoru_yedekten_uzun_adli_degil_ve_kalana_dokunmaz(yedeklenen, tmp_path, monkeypatch):
    hedef, adlar, asil = tmp_path / "calisma" / "yedek", [], yazma.yerine_koy
    (hedef.parent / "~aaaa").mkdir(parents=True)
    sira = iter(["aaaa", "bbbb"])
    monkeypatch.setattr(yazma.uuid, "uuid4", lambda: type("U", (), {"hex": next(sira)})())
    monkeypatch.setattr(yazma, "yerine_koy", lambda a, b: (adlar.append(a.name), asil(a, b)))
    yedeklenen.yedekle(hedef)
    assert adlar == ["~bbbb"] and len(adlar[0]) <= len("yedek") and (hedef.parent / "~aaaa").is_dir()


def test_geri_alinan_alan_hemen_kaydedilir_ve_sonraki_duzenleme_engellemez(wp, monkeypatch):
    k, s = wp["klasor"], wp["sahte"]
    _asama(wp, WP_ONAY)
    asil = WordPressAdaptoru._yaz
    with monkeypatch.context() as m:
        m.setattr(WordPressAdaptoru, "_yaz",
                  lambda self, yol, veri, **kw: _kes() if yol == YAZI else asil(self, yol, veri, **kw))
        with pytest.raises(KeyboardInterrupt):
            yonetici.geri_al(k.parent)
    assert _basliklar(wp) == ["Hakkımızda", "Yeni Yazı"]
    assert set(_oku_json(k, "degisiklikler.json")["dosya_guncel"]) == {YAZI}
    with pytest.raises(yonetici.YoneticiHatasi, match="yarıda kaldı"):     # yarim geri almanin ustune uygulanmaz
        _asama(wp, WP_ONAY)
    s.nesneler[("pages", 12)]["title"] = "Sonradan elle"
    sonuc = yonetici.geri_al(k.parent)
    assert sonuc["atlanan"] == [] and sonuc["disarida_degisen"] == [BASLIK]
    assert _basliklar(wp) == ["Sonradan elle", "Yazı"]
    plan = _oku_json(k, "degisiklikler.json")
    assert "yarim_asama" not in plan and set(_durumlar(plan).values()) == {"geri_alindi"}
    assert plan["degisiklikler"][0]["durum_nedeni"] == "geri alma sırasında bu alana dokunulmadı"
    rapor = (k / "yonetici_raporu.html").read_text(encoding="utf-8")
    assert "Aracın yazdığı alanlar yedekteki değerine döndü" not in rapor


def test_yarida_kesilen_geri_almada_geri_yazilan_calisma_onceki_isareti_geri_koymaz(wp, monkeypatch):
    k2, _ = _ikinci_calisma(wp)
    _asama_kaydindan_sonra_kes(wp, monkeypatch, k2)        # yazdi, isaret kesinlesmedi
    with monkeypatch.context() as m:
        m.setattr(yonetici, "_plana_geri_almayi_isle", _kes)
        with pytest.raises(KeyboardInterrupt):
            yonetici.geri_al(k2.parent)
    assert _basliklar(wp)[0] == "Biz Kimiz?"
    yonetici.geri_al(k2.parent)
    bilgi = _oku_json(k2.parent, "son_uygulama.json")
    assert bilgi["durum"] == "geri_alindi" and bilgi["sonuc"] == str(k2)


def test_geri_alma_sirasindaki_kayit_hatasi_diger_alanlari_durdurmaz(wp, monkeypatch):
    k, asil, hatalar = wp["klasor"], yonetici._json_yaz, []
    _asama(wp, WP_ONAY)

    def kaydet(yol, veri):
        if len(hatalar) < 2:
            hatalar.append(yol.name)
            raise OSError("dosya kullanımda")
        asil(yol, veri)
    with monkeypatch.context() as m:
        m.setattr(yonetici, "_json_yaz", kaydet)
        sonuc = yonetici.geri_al(k.parent)
    assert len(hatalar) == 2 and sonuc["eslesiyor"] and _basliklar(wp) == ["Hakkımızda", "Yazı"]


@pytest.mark.parametrize("aracin_degeri_geri_geldi", [True, False])
def test_geri_alma_sonu_okunamazsa_sonraki_deneme_degeri_kontrol_eder(wp, aracin_degeri_geri_geldi):
    k, s = wp["klasor"], wp["sahte"]
    _asama(wp)
    s.get_durumlari = [None, None, None, 500]              # karar, taze okuma, geri okuma; son denetim 500
    sonuc = yonetici.geri_al(k.parent)
    assert sonuc["geri_yazilan"] == 1 and "doğrulanamadı" in sonuc["atlanan"][0]["neden"]
    assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "kismen_geri_alindi"

    s.nesneler[("pages", 12)]["title"] = "Biz Kimiz?" if aracin_degeri_geri_geldi else "Sonradan elle"
    sonuc = yonetici.geri_al(k.parent)
    if aracin_degeri_geri_geldi:
        assert sonuc["eslesiyor"] and sonuc["geri_yazilan"] == 1
        assert _basliklar(wp)[0] == "Hakkımızda"
    else:
        assert not sonuc["eslesiyor"] and sonuc["atlanan"][0]["yol"] == BASLIK
        assert _basliklar(wp)[0] == "Sonradan elle"


def test_geri_alma_sonunda_aracin_degeri_okunursa_hash_korunur(wp):
    # ikinci alan geri yazilirken (ornegin eklenti) ilk alana aracin degeri geri gelir: sonraki deneme tanir
    k, s = wp["klasor"], wp["sahte"]
    _asama(wp, WP_ONAY)

    def normalize(alan, deger):
        if deger == "Yazı":
            s.nesneler[("pages", 12)]["title"] = "Biz Kimiz?"
        return deger
    s.normalize = normalize
    assert [x["yol"] for x in yonetici.geri_al(k.parent)["atlanan"]] == [BASLIK]
    s.normalize = None
    _tam_geri_al(wp)


def test_yedekte_olmayan_kayitli_yazma_atlanan_olur_ve_hashi_kalir(wp):
    k = wp["klasor"]
    _asama(wp, WP_ONAY)
    yol = k / "yedek" / "manifest.json"
    bilgi = json.loads(yol.read_text(encoding="utf-8"))
    del bilgi["dosyalar"][BASLIK]
    yol.write_text(json.dumps(bilgi), encoding="utf-8")
    for _ in range(2):
        sonuc = yonetici.geri_al(k.parent)
        assert [x["yol"] for x in sonuc["atlanan"]] == [BASLIK] and not sonuc["eslesiyor"]
        assert "yedekte yok" in sonuc["atlanan"][0]["neden"] and _basliklar(wp) == ["Biz Kimiz?", "Yazı"]
        assert _oku_json(k, "degisiklikler.json")["dosya_guncel"] == {BASLIK: H_YENI}
        assert _oku_json(k.parent, "son_uygulama.json")["durum"] == "kismen_geri_alindi"


def test_yayimlanamayan_ama_manifesti_yazilmis_gecici_yedek_silinmez(yedeklenen, tmp_path, monkeypatch):
    hedef = tmp_path / "calisma" / "yedek"

    def patla(*a):
        raise PermissionError("klasör kullanımda")
    with monkeypatch.context() as m:
        m.setattr(yazma, "yerine_koy", patla)
        with pytest.raises(PermissionError):
            yedeklenen.yedekle(hedef)
    assert not hedef.exists() and len(list(hedef.parent.glob("~*/manifest.json"))) == 1
    assert yedeklenen.yedekle(hedef) == yedeklenen.hashler()


# ------------------------------------------------------------------ Mod 2: yazma yok
def test_standart_mod_siteye_hic_yazmaz(monkeypatch, tmp_path):
    from seo_app import boru, yazma

    def yasak(*a, **k):
        raise AssertionError("standart modda yazma katmanı çağrıldı")
    for ad in ("yaz", "yedekle", "geri_al", "__init__"):
        monkeypatch.setattr(yazma.YerelDosyaAdaptoru, ad, yasak)
    sahte_canli(monkeypatch, {"https://ornek.test/": html_yap()})
    rapor = boru.topluca_analiz([{"url": "https://ornek.test/"}], {"yalnizca_denetim": True}, "ogretme", tmp_path,
                                gunluk=lambda m: None)
    assert rapor and not rapor[0].get("hata")


def test_yonetici_uclari_standart_modda_kapali():
    from seo_app import web
    istemci = web.uygulama.test_client()
    web.DURUM.update({"calisiyor": False, "mod": "standart", "yonetici": None})
    for yol in ("/api/yonetici/uygula", "/api/yonetici/geri-al"):
        r = istemci.post(yol, json={"kararlar": {"kural_hepsi": True}})
        assert r.status_code == 409 and "Yönetici modu etkin değil" in r.get_json()["hata"]
    assert istemci.get("/api/yonetici/plan").status_code == 409


def test_yonetici_taramasi_gecersiz_hedefle_baslamaz(monkeypatch):
    from seo_app import web
    monkeypatch.setattr(web, "_tarama_isi", lambda *a, **k: None)
    web.DURUM["calisiyor"] = False
    istemci = web.uygulama.test_client()
    r = istemci.post("/api/tara", json={"adresler": "http://127.0.0.1:8080/", "yalnizca_denetim": True,
                                        "mod": "yonetici", "kok": str(yonetici.PROJE_KOK), "temel_url": "http://127.0.0.1:8080/"})
    assert r.status_code == 400
    r = istemci.post("/api/tara", json={"adresler": "http://baska.test/", "yalnizca_denetim": True, "mod": "yonetici",
                                        "kok": "test_sitesi/site", "temel_url": "http://127.0.0.1:8080/"})
    assert r.status_code == 400 and "temel adresin altındaki" in r.get_json()["hata"]
    r = istemci.post("/api/tara", json={"adresler": "http://127.0.0.1:8080/", "yalnizca_denetim": True, "mod": "kotu"})
    assert r.status_code == 400


def test_kategori_ucu():
    from seo_app import web
    d = web.uygulama.test_client().get("/api/kategoriler").get_json()
    assert d["adlar"]["yz"] == "YZ önerir" and d["kodlar"]["noindex"]["risk"] == "yuksek"
