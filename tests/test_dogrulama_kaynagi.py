"""Model onerisi yalnizca sayfanin kendi bilgisine dayanarak dogrulanir: bilgi tabani (SEO yonergeleri) metni
ve baska sayfalarla tekrarlanan eski title/aciklama sayfa bilgisi sayilmaz."""
from seo_app import duzeltme, wp_plan
from seo_app.cikarma import extract
from seo_app.yazma import YerelDosyaAdaptoru
from test_wp_plan import SITE, SAYFA, wordpress  # noqa: F401  (fixture)

TEMEL = "https://ornek.test/"
ILK, IKINCI = TEMEL + "valizler.html", TEMEL + "indirim.html"
ESKI_TITLE = "Seyahat çantaları ve valiz modelleri"
ESKI_META = ("Seyahat çantaları ve valizleri için farklı boyutlarda, günlük gezilere uygun örnek seçenekleri "
             "inceleyin.")
KOPYA_META = ("Seyahat çantaları ve valizleri için farklı boyutlarda, günlük gezilere uygun örnek seçenekleri "
              "hemen inceleyin.")
KOPYA_TITLE = "Seyahat Çantaları ve Valiz Modelleri İndirimde"
BILGI_TABANI = ("Ayrıntılı rehber, deneyimli yazarlar ve karşılaştırma tablosu okura yardımcı olur. "
                "Açıklama için 70 ile 160 karakter hedeflenir. Taşıma kelimesi örnektir.")


def _html(title=ESKI_TITLE, meta=ESKI_META):
    return (f'<!DOCTYPE html><html lang="tr"><head><title>{title}</title><meta name="description" content="{meta}">'
            '</head><body><main><h1>İndirimli ürünler</h1><p>Bu sayfadaki fiyatlar yalnızca deneme amaçlıdır. '
            'Kabin boy valiz ve yastık indirimde listelenir.</p></main></body></html>')


class Model:
    model = "sahte"

    def __init__(self, title="İndirimli Kabin Boy Valiz ve Yastık", meta=""):
        self.title, self.meta, self.veriler, self.belgeler = title, meta, [], []

    def iste(self, gorev, belge, kodlar, veri, **secenekler):
        self.veriler.append(veri)
        self.belgeler.append(belge)
        deger = self.title if any(k.startswith("title") for k in kodlar) else self.meta
        return {"deger": deger, "gerekce": "x", "kaynak_metni": BILGI_TABANI, "kaynaklar": []}


def _dosya_plani(tmp_path, model, sorunlar=(), tekrar=()):
    kok = tmp_path / "site"
    kok.mkdir()
    (kok / "valizler.html").write_text(_html().replace("İndirimli ürünler", "Valizler"), encoding="utf-8")
    (kok / "indirim.html").write_text(_html(), encoding="utf-8")
    kayitlar = [{"ad": u, "site_url": u, "durum_kodu": 200,
                 "sorunlar": [{"sorun": s, "katman": "sayfa"} for s in (sorunlar if u == IKINCI else ())]}
                for u in (ILK, IKINCI)]
    bulgular = [{"sorun": kod, "sayfalar": [ILK, IKINCI]} for kod in tekrar]
    plan = duzeltme.plan_uret(kayitlar, bulgular, YerelDosyaAdaptoru(kok), TEMEL, yz=model, esik=0)
    return plan, {d["bulgu"]: d for d in plan["degisiklikler"]}


def test_bilgi_tabani_kelimeleri_sayfa_bilgisi_sayilmaz(tmp_path):
    model = Model(meta="İndirimli kabin boy valiz için ayrıntılı rehber, deneyimli yazarlar ve karşılaştırma "
                       "tablosu bu sayfada.")
    plan, d = _dosya_plani(tmp_path, model, ["meta_description_kisa"])
    assert d["meta_description_kisa"]["dogrulama"]["neden"].startswith("sayfada_olmayan_ifade")
    assert not any("deneyimli" in m for m in plan["kaynak_metinleri"].values())


def test_bilgi_tabanindaki_sayi_oneriye_tasinamaz(tmp_path):
    model = Model(meta="İndirimli ürünler sayfasında kabin boy valiz ve yastık için 70 deneme fiyatı listelenir.")
    _, d = _dosya_plani(tmp_path, model, ["meta_description_kisa"])
    assert d["meta_description_kisa"]["dogrulama"]["neden"].startswith("kaynakta_olmayan_sayi")


def test_turkce_karakter_denetimi_bilgi_tabanini_kullanmayi_surdurur(tmp_path):
    model = Model(meta="İndirimli ürünler sayfasında kabin boy valiz ve yastık tasima fiyatları deneme amaçlı "
                       "listelenir.")
    _, d = _dosya_plani(tmp_path, model, ["meta_description_kisa"])
    assert d["meta_description_kisa"]["dogrulama"]["neden"].startswith("turkce_karakter_eksik")


def test_tekrarlanan_title_ve_aciklama_modele_gitmez_ve_kopyasi_reddedilir(tmp_path):
    model = Model(title=KOPYA_TITLE, meta=KOPYA_META)
    plan, d = _dosya_plani(tmp_path, model, tekrar=["title_tekrar", "meta_tekrar"])
    assert model.veriler and all(v["title"] is None and v["meta_description"] is None for v in model.veriler)
    assert all(b["title"] is None and b["meta_description"] is None for b in model.belgeler)  # bilgi getirme sorgusu
    for kod in ("title_tekrar", "meta_tekrar"):
        assert d[kod]["dogrulama"]["neden"].startswith("sayfada_olmayan_ifade"), kod
    assert d["title_tekrar"]["eski"] == ESKI_TITLE                       # degistirilecek deger yine bilinir
    assert not any("boyutlarda" in m for m in plan["kaynak_metinleri"].values())


def test_tekrar_isareti_sayfanin_diger_uretimlerinden_once_konur(tmp_path):
    # kisa title sayfa dongusunde, meta tekrari ise sonradan tarama genelinde islenir
    model = Model(title="İndirimli Kabin Boy Valiz ve Yastık", meta=KOPYA_META)
    _dosya_plani(tmp_path, model, ["title_kisa"], tekrar=["meta_tekrar"])
    assert len(model.veriler) >= 2
    assert all(v["meta_description"] is None and v["title"] == ESKI_TITLE for v in model.veriler)


def test_yalnizca_kisa_olan_eski_deger_sayfa_bilgisi_olarak_kalir(tmp_path):
    model = Model(meta=KOPYA_META)
    _, d = _dosya_plani(tmp_path, model, ["meta_description_kisa"])
    assert model.veriler[0]["title"] == ESKI_TITLE and model.veriler[0]["meta_description"] == ESKI_META
    assert d["meta_description_kisa"]["dogrulama"]["gecti"]


def test_govde_kokleri_baslik_ve_aciklamayi_icermez():
    d = extract(_html())
    assert "boyut" not in d["govde_kokleri"] and "boyut" in d["kelime_kokleri"]
    assert "kabin" in d["govde_kokleri"]


def test_wp_planinda_tekrarlanan_deger_sayfa_bilgisi_sayilmaz(wordpress):
    wordpress.public.sayfalar[SAYFA] = wordpress.public.sayfalar[SAYFA].replace(
        "<title>Çaylıbahçe</title>", f'<title>{ESKI_TITLE}</title><meta name="description" content="{ESKI_META}">')
    kayit = {"ad": SAYFA, "site_url": SAYFA, "sorunlar": []}
    bulgular = [{"sorun": k, "sayfalar": [SITE + "/ilk/", SAYFA]} for k in ("title_tekrar", "meta_tekrar")]
    model = Model(title=KOPYA_TITLE, meta=KOPYA_META)
    plan = wp_plan.plan_uret([kayit], bulgular, wordpress.adaptor, SITE, yz=model, oturum=wordpress.public, esik=0)
    assert model.veriler and all(v["title"] is None and v["meta_description"] is None for v in model.veriler)
    assert len(plan["degisiklikler"]) == 2
    assert not any(d["dogrulama"]["gecti"] for d in plan["degisiklikler"])
