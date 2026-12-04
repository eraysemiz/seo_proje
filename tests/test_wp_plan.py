from types import SimpleNamespace

import pytest

from seo_app import duzeltme, wp_plan
from seo_app.wordpress import WordPressAdaptoru
from wp_sahte import SahteWP, SahteYanit


SITE = "https://site.test"
SAYFA = SITE + "/hakkimizda/"
TITLE_META = "_yoast_wpseo_title"
ACIKLAMA_META = "_yoast_wpseo_metadesc"


class SahteSayfalar:
    def __init__(self, sayfalar):
        self.sayfalar = sayfalar
        self.headers = {}
        self.istekler = []

    def get(self, url, **secenekler):
        self.istekler.append((url, secenekler))
        return SahteYanit(200, None, url, metin=self.sayfalar[url])


class SahteModel:
    model = "yerel-sahte"

    def iste(self, gorev, belge, kodlar, veri, **secenekler):
        deger = ("Çaylıbahçe çay bahçelerinde siyah çay üretimi, hasat ve demleme hakkında bilgi veriyor. "
                 "Çay bahçelerini, hasat dönemini ve siyah çay demleme yöntemlerini inceleyin.")
        if any("title" in kod or kod.startswith("h1") for kod in kodlar):
            deger = "Çaylıbahçe Çay Bahçelerinde Siyah Çay Üretimi"
        if kodlar == ["img_alt_eksik"]:
            deger = "Çaylıbahçe siyah çay bahçesi"
        return {"deger": deger, "gerekce": "Sayfa içeriğine dayanır.",
                "kaynak_metni": "Açıklama sayfanın konusunu kendi cümleleriyle özetlemelidir.", "kaynaklar": []}


@pytest.fixture
def wordpress():
    icerik = "<p>Çaylıbahçe siyah çay bahçesi</p><img src='/wp-content/cay.jpg'>"
    kayit = {"title": "Çaylıbahçe", "content": icerik, "link": SAYFA,
             "meta": {TITLE_META: "%%title%% %%sitename%%", ACIKLAMA_META: "Çay bahçesi"}}
    sahte = SahteWP({("pages", 12): kayit})
    html = ('<html lang="tr"><head><title>Çaylıbahçe</title>'
            f'<link rel="alternate" type="application/json" href="{SITE}/wp-json/wp/v2/pages/12">'
            '</head><body><main><h1>Çaylıbahçe</h1><p>Çaylıbahçe çay bahçelerinde siyah çay üretimi, hasat dönemi ve demleme yöntemleri.</p>'
            '<img src="/wp-content/cay-300x200.jpg?size=300"><img src="/wp-content/logo.jpg">'
            '</main></body></html>')
    public = SahteSayfalar({SAYFA: html})
    adaptor = WordPressAdaptoru(SITE, "admin", "SAHTE-PAROLA", oturum=sahte)
    return SimpleNamespace(sahte=sahte, kayit=kayit, public=public, adaptor=adaptor)


def _plan(wp, *kodlar, tarama=None, url=SAYFA):
    kayit = {"ad": url, "site_url": url, "sorunlar": [{"sorun": kod, "katman": "sayfa"} for kod in kodlar]}
    return wp_plan.plan_uret([kayit], tarama or [], wp.adaptor, SITE, yz=SahteModel(), oturum=wp.public, esik=0)


def test_wp_plan_public_okuma_ve_acik_onay(wordpress, tmp_path):
    plan = _plan(wordpress, "meta_description_kisa")
    assert plan["oto_uygula"] is False and len(plan["degisiklikler"]) == 1
    d = plan["degisiklikler"][0]
    assert d["onay_turu"] == "tekil" and d["dogrulama"]["gecti"]
    assert d["parcalar"][0]["eski"] == "Çay bahçesi"
    assert d["dosya"] == "wp/pages/12/meta/" + ACIKLAMA_META
    assert wordpress.public.istekler == [(SAYFA, {"timeout": 10, "headers": {"Cache-Control": "no-cache"},
                                                 "allow_redirects": False})]
    assert all("/wp-json/" in url for _, url, _ in wordpress.sahte.istekler)
    assert "SAHTE-PAROLA" not in repr(plan)

    def uygula(kararlar):
        adaptor = WordPressAdaptoru(SITE, "admin", "SAHTE-PAROLA", alanlar=plan["dosya_hashleri"],
                                    oturum=wordpress.sahte)
        return duzeltme.uygula(plan, kararlar, adaptor, tmp_path / "yedek", tmp_path / "gunluk.jsonl")

    assert uygula({})["uygulanan"] == 0
    assert not any(metot == "POST" for metot, _, _ in wordpress.sahte.istekler)
    assert uygula({"kararlar": {d["id"]: {"karar": "onay"}}})["uygulanan"] == 1
    assert ("POST", SITE + "/wp-json/wp/v2/pages/12", {"meta": {ACIKLAMA_META: d["yeni"]}}) in wordpress.sahte.istekler


def test_wp_seo_sablonu_toplu_onaydan_haric(wordpress):
    plan = _plan(wordpress, "title_kisa")
    d, = plan["degisiklikler"]
    assert d["zorunlu_onay"] and not duzeltme.toplu_onaylanabilir_mi(d)


def test_wp_seo_alani_yoksa_elle_ve_site_bulgusu(wordpress):
    wordpress.kayit["meta"] = {}
    plan = _plan(wordpress, "title_kisa", "meta_description_kisa", "canonical_yok", "h1_yok")
    assert {e["bulgu"] for e in plan["elle"]} == {"title_kisa", "meta_description_kisa", "canonical_yok", "h1_yok"}
    assert all(e["duzeltme"].startswith("WordPress:") for e in plan["elle"])
    assert [e["sorun"] for e in plan["ek_bulgular"]] == ["wp_seo_alanlari_rest_kapali"]
    assert not plan["degisiklikler"]


def test_wp_bos_jetpack_alani_kopru_yerine_kullanilir_ve_tek_tek_onaylanir(wordpress):
    wordpress.kayit["meta"] = {"jetpack_seo_html_title": "", "advanced_seo_description": ""}
    plan = _plan(wordpress, "meta_description_kisa")
    d, = plan["degisiklikler"]
    assert d["dosya"] == "wp/pages/12/meta/advanced_seo_description"
    assert d["zorunlu_onay"] and not duzeltme.toplu_onaylanabilir_mi(d)
    assert not any("/seo-denetim/" in url for _, url, _ in wordpress.sahte.istekler)


def test_wp_h1_yuksek_risk_toplu_onaydan_haric(wordpress):
    plan = _plan(wordpress, tarama=[{"sorun": "h1_tekrar", "sayfalar": [SITE + "/diger/", SAYFA]}])
    d, = plan["degisiklikler"]
    assert d["dosya"] == "wp/pages/12/title" and d["risk"] == "yuksek"
    assert d["etki"] and not duzeltme.toplu_onaylanabilir_mi(d)


def test_wp_alt_yalnizca_eslesen_ham_icerige_yazilir(wordpress):
    plan = _plan(wordpress, "img_alt_eksik")
    d, = plan["degisiklikler"]
    assert d["dosya"] == "wp/pages/12/content.html" and d["dogrulama"]["gecti"]
    p, = d["parcalar"]
    assert p["yeni"].startswith(' alt="') and p["bas"] == wordpress.kayit["content"].rindex(">")
    assert any("tema ya da eklenti" in a["neden"] for a in plan["atlanan"])


def test_wp_alt_icerik_yetkisi_yoksa_atlanir(wordpress):
    wordpress.sahte.unfiltered_html = False
    plan = _plan(wordpress, "img_alt_eksik")
    assert not plan["degisiklikler"] and "unfiltered_html" in plan["atlanan"][0]["neden"]


def test_wp_adres_rest_nesnesiyle_eslesmiyorsa_yazma_onerilmez(wordpress):
    wordpress.kayit["link"] = SITE + "/baska/"
    plan = _plan(wordpress, "meta_description_kisa")
    assert not plan["degisiklikler"] and "eşlenemedi" in plan["atlanan"][0]["neden"]


def test_wp_temasal_bulgu_icin_html_ve_rest_istegi_yok(wordpress):
    plan = _plan(wordpress, "h1_yok")
    assert plan["elle"][0]["duzeltme"].startswith("WordPress:")
    assert wordpress.public.istekler == wordpress.sahte.istekler == []


def test_wp_rest_oturumu_acik_html_icin_kullanilmaz(wordpress):
    with pytest.raises(ValueError, match="ayrı"):
        wp_plan.plan_uret([], [], wordpress.adaptor, SITE, oturum=wordpress.sahte)
    assert wordpress.sahte.istekler == []


def test_wp_baska_siteye_html_istegi_gonderilmez(wordpress):
    plan = _plan(wordpress, "meta_description_kisa", url="https://baska.test/hakkimizda/")
    assert not plan["degisiklikler"] and "hedefinin dışında" in plan["atlanan"][0]["neden"]
    assert wordpress.public.istekler == wordpress.sahte.istekler == []


def test_wp_alt_duzenleme_kaynaklari_gorsel_basina_ayri(wordpress):
    wordpress.kayit["content"] += "<img src='/wp-content/bahce.jpg'>"
    wordpress.public.sayfalar[SAYFA] = wordpress.public.sayfalar[SAYFA].replace(
        "</main>", '<img src="/wp-content/bahce-640x480.jpg"></main>')
    plan = _plan(wordpress, "img_alt_eksik")
    kaynaklar = [d["duzenleme"]["dogrulama"]["kaynak"] for d in plan["degisiklikler"]]
    assert len(kaynaklar) == 2 and len(set(kaynaklar)) == 2
    assert all(kaynak in plan["kaynak_metinleri"] for kaynak in kaynaklar)


def test_wordpress_tara_onayla_uygula_yeniden_tara_ve_geri_al(wordpress, tmp_path, monkeypatch):
    from seo_app import yonetici

    parola = "SAHTE-UYGULAMA-PAROLASI"
    monkeypatch.setenv("SEO_WP_PAROLA", parola)
    monkeypatch.delenv("SEO_WP_HEDEF", raising=False)
    monkeypatch.setattr(yonetici, "yz_istemcisi", lambda *a: SahteModel())
    plan_uret = wp_plan.plan_uret
    monkeypatch.setattr(wp_plan, "plan_uret", lambda *a, **kw: plan_uret(*a, oturum=wordpress.public, **kw))
    eski = wordpress.kayit["meta"][ACIKLAMA_META]
    del wordpress.kayit["meta"][TITLE_META]
    taramalar = []
    sonuc_kok = tmp_path / "sonuclar"

    def tara(hedefler, ayarlar, ogretme, kok, alt_yol, **kw):
        meta = wordpress.kayit["meta"][ACIKLAMA_META]
        taramalar.append((ayarlar.get("onbelleksiz", False), meta, ayarlar["wp_etkin_yoklama"]))
        sorunlar = [{"sorun": "title_kisa"}]
        if meta == eski:
            sorunlar.append({"sorun": "meta_description_kisa"})
        kayitlar = [{"ad": SAYFA, "site_url": SAYFA, "sorunlar": sorunlar}]
        klasor = yonetici._site_klasoru(hedefler, kok) / alt_yol
        klasor.mkdir(parents=True)
        yonetici._json_yaz(klasor / "rapor.json", kayitlar)
        return kayitlar

    monkeypatch.setattr(yonetici, "topluca_analiz", tara)
    klasor, plan = yonetici.tara_ve_planla(
        [{"url": SAYFA}], None, SITE + "/", {"oto_uygula": True, "wp_etkin_yoklama": True},
        tmp_path / "ogretme", sonuc_kok, wp={"site": SITE, "kullanici": "admin"}, oturum=wordpress.sahte,
    )
    degisiklik, = plan["degisiklikler"]
    assert not plan["oto_uygula"] and "/wp/pages/" in "/" + degisiklik["dosya"]
    assert not any(istek[0] == "POST" for istek in wordpress.sahte.istekler)
    with pytest.raises(yonetici.YoneticiHatasi, match="kullanıcı onayı"):
        yonetici.asama_uygula(klasor, plan, {}, "otomatik", sonuc_kok, oturum=wordpress.sahte)

    karar = {"kararlar": {degisiklik["id"]: {"karar": "onay"}}}
    rapor = yonetici.uygula_ve_dogrula(klasor, karar, sonuc_kok, oturum=wordpress.sahte)
    assert rapor["giderilen_bulgu_sayisi"] == 1
    assert "önbelleği" in rapor["notlar"][0]
    assert any("REST üzerinden düzenlenemiyor" in not_metni and "yönetim panelindeki SEO eklentisinden"
               in not_metni for not_metni in rapor["notlar"])
    assert wordpress.kayit["meta"][ACIKLAMA_META] == degisiklik["yeni"]

    geri = yonetici.geri_al(klasor.parent, tekrar_tara=True, oturum=wordpress.sahte)
    assert geri["eslesiyor"] and wordpress.kayit["meta"][ACIKLAMA_META] == eski
    assert taramalar == [(False, eski, False), (True, degisiklik["yeni"], False), (True, eski, False)]
    assert sum(istek[0] == "POST" for istek in wordpress.sahte.istekler) == 2
    assert all(parola.encode() not in dosya.read_bytes() for dosya in sonuc_kok.rglob("*") if dosya.is_file())


def test_wp_kopru_eksik_canonical_icin_tekil_onay_ister(wordpress, monkeypatch):
    get = wordpress.sahte.get

    def get_kopru(url, **kw):
        if url.endswith("/seo-denetim/v1/alan/pages/12/canonical"):
            return SahteYanit(200, {"value": "", "revision": 0, "status": "publish", "writable": True})
        return get(url, **kw)

    monkeypatch.setattr(wordpress.sahte, "get", get_kopru)
    plan = _plan(wordpress, "canonical_yok")
    d, = plan["degisiklikler"]
    assert d["dosya"] == "wp/pages/12/kopru/canonical"
    assert d["yeni"] == SAYFA and not duzeltme.toplu_onaylanabilir_mi(d)
    assert all(metot == "GET" for metot, _, _ in wordpress.sahte.istekler)


def test_wp_kopru_yoksa_canonical_elle_kalir(wordpress):
    plan = _plan(wordpress, "canonical_yok")
    assert not plan["degisiklikler"] and plan["elle"][0]["bulgu"] == "canonical_yok"


def test_wp_kopru_saglanan_yonlendirmeyi_onaya_sunar(wordpress, monkeypatch):
    get = wordpress.sahte.get

    def get_kopru(url, **kw):
        if url.endswith("/seo-denetim/v1/alan/site/0/redirects"):
            return SahteYanit(200, {"value": "", "revision": 0, "status": "publish", "writable": True})
        return get(url, **kw)

    monkeypatch.setattr(wordpress.sahte, "get", get_kopru)
    plan = wp_plan.plan_uret([], [], wordpress.adaptor, SITE, oturum=wordpress.public,
                             kopru_degerleri={"site": {"redirects": {"/eski/": "/yeni/"}}})
    d, = plan["degisiklikler"]
    assert d["dosya"] == "wp/site/0/kopru/redirects" and d["risk"] == "yuksek"
    assert not duzeltme.toplu_onaylanabilir_mi(d)
