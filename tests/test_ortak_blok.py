"""Bircok sayfada aynen tekrarlanan bloklar (ortak yorum kutusu, paylasim dugmeleri) modele giden metne ve
oneri dogrulama sozlugune girmez; tarama olcutleri degismez."""
import pytest

from seo_app import boru, duzeltme, wp_plan, yonetici
from seo_app.cikarma import extract, ortak_bloklar
from seo_app.yazma import YerelDosyaAdaptoru
from test_wp_plan import SITE, SAYFA, SahteModel, _plan, wordpress  # noqa: F401  (fixture)
from conftest import sahte_canli

TEMEL = "https://ornek.test/"
YORUM = "Ornek degerlendirme: 4/5 – Tasima ve depolama icin kullanisli. (Sentetik test yorumu.)"
PAYLASIM = ('<div><ul><li><a href="#x">Şurada paylaşın: X (Yeni pencerede açılır) X</a></li>'
            '<li><a href="#f">Şurada paylaşın: Facebook (Yeni pencerede açılır) Facebook</a></li></ul></div>')
URUNLER = ("valiz", "cadir", "mat", "yastik", "adaptor")


def _urun(ad, ek=""):
    # blok temali WordPress gibi: <main>/<article> yok, ortak bloklar yazi iceriginde ve kardes gruplarda
    return (f'<!DOCTYPE html><html lang="tr"><head><title>{ad}</title></head><body><div><div class="entry-content">'
            f'<h2>Ürün bilgileri</h2><p>Bu sayfa yalnızca {ad} ürününü ve ölçülerini anlatan özgün bir metindir.</p>'
            f'{ek}<p>{YORUM}</p></div>{PAYLASIM}</div></body></html>')


def _kayitlar(adlar=URUNLER, sorunlar=()):
    return [{"ad": TEMEL + a + ".html", "site_url": TEMEL + a + ".html", "durum_kodu": 200,
             "icerik_bloklari": extract(_urun(a))["icerik_bloklari"],
             "sorunlar": [{"sorun": s, "katman": "sayfa"} for s in sorunlar]} for a in adlar]


def _model_metinleri(d):
    return " ".join([d["icerik_ozeti"], " ".join(d["icerik_parcalari"])]).lower()


def test_bes_sayfada_tekrarlanan_blok_ortaktir_dort_sayfada_degildir():
    assert not ortak_bloklar(_kayitlar(URUNLER[:4]))
    ortak = ortak_bloklar(_kayitlar())
    assert len(ortak) == 3          # yorum + iki paylasim satiri; urune ozgu paragraf ve kisa baslik degil


def test_ayni_adresin_tekrari_hatali_ve_atlanan_kayit_sayilmaz():
    kayitlar = _kayitlar(URUNLER[:4])
    kayitlar += [dict(kayitlar[0]), {**_kayitlar(["x"])[0], "hata": "HTTP 500"},
                 {**_kayitlar(["y"])[0], "atlandi": "robots"}, {"ad": TEMEL + "eski.html"}]
    assert not ortak_bloklar(kayitlar)


def test_ortak_bloklar_model_metninden_ve_sozlukten_cikar_olcutler_degismez():
    html = _urun("valiz")
    once, sonra = extract(html), extract(html, ortak_bloklar(_kayitlar()))
    assert "sentetik" in _model_metinleri(once) and "paylaşın" in _model_metinleri(once)
    assert "sentetik" not in _model_metinleri(sonra) and "paylaşın" not in _model_metinleri(sonra)
    assert "valiz ürününü" in sonra["icerik_ozeti"]
    assert "sente" in once["kelime_kokleri"] and "sente" not in sonra["kelime_kokleri"]
    for alan in ("icerik_kelime_sayisi", "icerik_ara_baslik_sayisi", "icerik_imzasi", "icerik_kok_sayilari",
                 "icerik_kokleri", "word_count", "text_sample", "icerik_bloklari"):
        assert sonra[alan] == once[alan], alan


def test_bos_kume_ciktiyi_degistirmez():
    assert extract(_urun("valiz"), frozenset()) == extract(_urun("valiz"))


def test_tum_icerigi_ortak_olan_sayfa_oldugu_gibi_kalir():
    html = f'<html><body><p>{YORUM}</p></body></html>'
    assert extract(html, frozenset(extract(html)["icerik_bloklari"])) == extract(html)


def test_tarama_kaydi_blok_imzalarini_tasir(monkeypatch, tmp_path):
    sahte_canli(monkeypatch, {"https://ornek.com": _urun("valiz")})
    kayit = boru.analiz_et({"url": "ornek.com"}, {"yalnizca_denetim": True}, str(tmp_path))
    assert kayit["icerik_bloklari"] == extract(_urun("valiz"))["icerik_bloklari"]


class YorumdanKopyalayanModel:
    model = "sahte"

    def __init__(self):
        self.veriler = []

    def iste(self, gorev, belge, kodlar, veri, **secenekler):
        self.veriler.append(veri)
        deger = "Sentetik test yorumu ile değerlendirildi; taşıma ve depolama için gayet kullanışlı bulundu."
        return {"deger": deger, "gerekce": "x", "kaynak_metni": "", "kaynaklar": []}


def test_dosya_planinda_ortak_yorum_modele_gitmez_ve_kopyasi_reddedilir(tmp_path):
    kok = tmp_path / "site"
    kok.mkdir()
    for a in URUNLER:
        (kok / (a + ".html")).write_text(_urun(a), encoding="utf-8")
    model = YorumdanKopyalayanModel()
    plan = duzeltme.plan_uret(_kayitlar(sorunlar=["meta_description_yok"]), [], YerelDosyaAdaptoru(kok), TEMEL,
                              yz=model, esik=0)
    assert model.veriler and not any("Sentetik" in v["icerik_ozeti"] for v in model.veriler)
    metalar = [d for d in plan["degisiklikler"] if d["bulgu"] == "meta_description_yok"]
    assert len(metalar) == 5 and not any(d["dogrulama"]["gecti"] for d in metalar)


def test_wp_planinda_ortak_blok_yayindaki_sayfadan_ayiklanir(wordpress):
    ortak = "Sentetik test yorumu: tasima ve depolama icin kullanisli bir ornektir."
    wordpress.public.sayfalar[SAYFA] = wordpress.public.sayfalar[SAYFA].replace("</main>", f"<p>{ortak}</p></main>")
    imza = extract(wordpress.public.sayfalar[SAYFA])["icerik_bloklari"]
    kayitlar = [{"ad": SAYFA, "site_url": SAYFA, "icerik_bloklari": imza,
                 "sorunlar": [{"sorun": "meta_description_kisa", "katman": "sayfa"}]}]
    kayitlar += [{"ad": f"{SITE}/u{i}/", "site_url": f"{SITE}/u{i}/", "icerik_bloklari": imza, "sorunlar": []}
                 for i in range(4)]

    class Kaydeden(SahteModel):
        veriler = []

        def iste(self, gorev, belge, kodlar, veri, **secenekler):
            self.veriler.append(veri)
            return super().iste(gorev, belge, kodlar, veri, **secenekler)

    wp_plan.plan_uret(kayitlar, [], wordpress.adaptor, SITE, yz=Kaydeden(), oturum=wordpress.public, esik=0)
    assert Kaydeden.veriler and not any("Sentetik" in v["icerik_ozeti"] for v in Kaydeden.veriler)


def test_eklenti_kutulari_tek_sayfada_da_model_metnine_girmez():
    kutular = ('<div class="wp-block-jetpack-like"><div class="sharedaddy sd-like"><span class="loading">Yükleniyor…</span>'
               '</div></div><div id="likes-other-gravatars"><div class="likes-text"><span>%d</span></div></div>'
               '<div class="jp-carousel-comments-wrapper"><label>Yorum Yapın...</label></div>'
               '<ul class="wp-block-jetpack-sharing-buttons"><li>Şurada paylaşın: Mastodon</li></ul>')
    d = extract(_urun("valiz", kutular))
    metin = _model_metinleri(d)
    assert not any(x in metin for x in ("yükleniyor", "%d", "yorum yapın", "mastodon"))
    assert "yükl" not in " ".join(d["kelime_kokleri"]) and "valiz ürününü" in metin
    assert d["icerik_kelime_sayisi"] > len(d["icerik_ozeti"].split())      # denetim olcutleri kutulari sayar


def test_yonetici_taramasi_blok_imzalarini_planlayiciya_tasir(monkeypatch, tmp_path):
    kok = tmp_path / "site"
    kok.mkdir()
    for a in URUNLER:
        (kok / (a + ".html")).write_text(_urun(a), encoding="utf-8")
    sahte_canli(monkeypatch, {TEMEL + a + ".html": _urun(a) for a in URUNLER})
    model = YorumdanKopyalayanModel()
    monkeypatch.setattr(yonetici, "yz_istemcisi", lambda *a, **k: model)
    yonetici.tara_ve_planla([{"url": TEMEL + a + ".html"} for a in URUNLER], str(kok), TEMEL,
                            {**boru.VARSAYILAN_AYARLAR, "bekleme_sn": 0}, tmp_path / "ogretme",
                            tmp_path / "sonuclar", zaman="z1")
    assert model.veriler and not any("Sentetik" in v["icerik_ozeti"] for v in model.veriler)
