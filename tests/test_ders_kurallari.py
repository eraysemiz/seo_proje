"""Ders notlarindan eklenen alti denetim ve Jetpack gorsel CDN adresli alt metni eslesmesi."""
import pytest
from conftest import html_yap

from seo_app import boru, duzeltme, kategoriler, wp_plan
from seo_app.cikarma import extract
from seo_app.kurallar import ACIKLAMA, ALAN_SORUN, DUZELTME, SORUN_TANIMI
from seo_app.yazma import YerelDosyaAdaptoru
from test_wp_plan import SAYFA, _plan, wordpress  # noqa: F401  (fixture)

URL = "https://ornek.test/hakkimizda/"
TEMEL = "https://ornek.test/"
YENI = ("gizli_dis_baglanti", "alt_metni_tekrar", "gorsel_adi_kamera", "url_alt_cizgi", "doctype_yok",
        "title_tek_kelime")


def bulgular(govde="", url=URL, doctype="<!DOCTYPE html>", **kw):
    html = doctype + html_yap(govde=govde, **kw)
    temel, ek, _ = boru._sayfa_denetimi(html, extract(html), url, None)
    return {b["sorun"]: b for b in temel + ek}


def test_kusursuz_sayfada_yeni_bulgu_yok():
    assert not set(bulgular()) & set(YENI)


@pytest.mark.parametrize("kod", YENI)
def test_katalog_tanimi_ve_kategori(kod):
    assert kod in ACIKLAMA and kod in DUZELTME and kod in SORUN_TANIMI
    assert kategoriler.kategori(kod) == ("yz" if kod in ("title_tek_kelime", "alt_metni_tekrar") else "elle")


# --- gizli dis baglanti ---

@pytest.mark.parametrize("govde", [
    '<div style="display:none"><a href="https://kotu.example/bahis">bahis</a></div>',
    '<a style="color:red; visibility : hidden !important" href="https://kotu.example/">x</a>',
    '<div hidden><p><a href="https://kotu.example/">x</a></p></div>',
])
def test_gizli_dis_baglanti_bulunur(govde):
    b = bulgular(govde)["gizli_dis_baglanti"]
    assert "kotu.example" in b["ayrinti"]


@pytest.mark.parametrize("govde", [
    '<a href="https://kotu.example/">gorunur</a>',
    '<div style="display:none"><a href="/ic-sayfa/">ic</a></div>',
    '<div style="display:none"><a href="https://ornek.test/x">ic</a></div>',
    '<div style="display:none"><a rel="nofollow" href="https://kotu.example/">x</a></div>',
    '<div style="display:none"><a href="https://www.facebook.com/okul">fb</a></div>',
    '<nav><ul style="display:none"><li><a href="https://obs.example.edu/">obs</a></li></ul></nav>',
    '<div aria-hidden="true"><a href="https://kotu.example/">slayt kopyasi</a></div>',
    '<div hidden="until-found"><a href="https://kotu.example/">x</a></div>',
    '<div style="max-height:0"><a href="https://kotu.example/">x</a></div>',
])
def test_gizli_dis_baglanti_yanlis_alarm_vermez(govde):
    assert "gizli_dis_baglanti" not in bulgular(govde)


# --- tekrarlanan alt metni ---

def test_farkli_gorsellerde_ayni_alt_bulunur():
    b = bulgular('<img src="/a/canta-2.jpg" alt="Seyahat çantası"><img src="/a/canta-3.jpg" alt="seyahat  Çantası">')
    assert "2 görsel" in b["alt_metni_tekrar"]["ayrinti"]


@pytest.mark.parametrize("govde", [
    # ayni dosyanin boyut, sorgu ve Jetpack CDN yazimlari tek gorseldir
    '<img src="https://ornek.test/u/c.jpg" alt="Çanta içi"><img src="https://ornek.test/u/c-300x200.jpg" alt="Çanta içi">'
    '<img src="https://i0.wp.com/ornek.test/u/c.jpg?resize=600%2C400&ssl=1" alt="Çanta içi">',
    '<img src="/u/a.jpg" alt=""><img src="/u/b.jpg" alt="">',
    '<header><img src="/u/logo-acik.png" alt="Okul logosu"><img src="/u/logo-koyu.png" alt="Okul logosu"></header>',
    '<img src="/u/a.jpg" alt="resim"><img src="/u/b.jpg" alt="resim">',   # alt_metni_anlamsiz kapsar
])
def test_tekrarlanan_alt_yanlis_alarm_vermez(govde):
    assert "alt_metni_tekrar" not in bulgular(govde)


# --- kamera dosya adi ---

@pytest.mark.parametrize("ad", ["IMG_3481.jpg", "DSC0001.JPG", "DSCN1234-300x200.jpg", "IMG-20240101-WA0007.jpg",
                                "PXL_20240101_123456789.jpg", "WhatsApp-Image-2024-01-01-at-10.00.00.jpeg",
                                "Screenshot_2024-01-01-10-00-00.png", "Ekran-goruntusu-2024-01-01.png"])
def test_kamera_dosya_adi_bulunur(ad):
    b = bulgular(f'<img src="/u/{ad}" alt="Kampüs bahçesi"><img src="/u/{ad}" alt="Kampüs bahçesi">')
    assert b["gorsel_adi_kamera"]["ayrinti"].startswith("1 dosya")


@pytest.mark.parametrize("ad", ["kampus-bahcesi.jpg", "img-1.jpg", "tw-17-1.jpg", "image-galeri.jpg",
                                "dsc-bolumu-2024.jpg", "pic12345-urun.jpg", "screenshot-ozelligi.png"])
def test_aciklayici_dosya_adi_isaretlenmez(ad):
    assert "gorsel_adi_kamera" not in bulgular(f'<img src="/u/{ad}" alt="Kampüs bahçesi">')


# --- adreste alt cizgi ---

def test_adreste_alt_cizgi():
    assert "url_alt_cizgi" in bulgular(url="https://ornek.test/ders_programi/")


@pytest.mark.parametrize("url", ["https://ornek.test/ders-programi/?utm_source=a_b",
                                 "https://ornek.test/wp-content/uploads/a_b.pdf", "https://ornek.test/"])
def test_alt_cizgi_yanlis_alarm_vermez(url):
    assert "url_alt_cizgi" not in bulgular(url=url)


# --- DOCTYPE ---

def test_doctype_yok():
    assert "doctype_yok" in bulgular(doctype="")
    assert "doctype_yok" in bulgular(doctype="<!-- <!DOCTYPE html> -->")


@pytest.mark.filterwarnings("ignore:It looks like you're using an HTML parser")
@pytest.mark.parametrize("on", ["<!doctype html>", "\n\n <!-- onbellek -->\n<!DOCTYPE HTML PUBLIC \"-//W3C//DTD HTML 4.01//EN\">",
                                '<?xml version="1.0"?>\n<!DOCTYPE html>'])
def test_doctype_varsa_bulgu_yok(on):
    assert "doctype_yok" not in bulgular(doctype=on)


# --- tek kelimelik baslik ---

@pytest.mark.parametrize("baslik", ["Hakkımızda", "İletişim |", "Elektrik-Elektronik"])
def test_tek_kelimelik_baslik(baslik):
    assert "title_tek_kelime" in bulgular(title=baslik)


@pytest.mark.parametrize("baslik", ["Hakkımızda | Düzce", "关于我们的大学", None])
def test_tek_kelime_sayilmayan_baslik(baslik):
    assert "title_tek_kelime" not in bulgular(title=baslik)


def test_tek_kelimelik_baslik_title_onerisine_baglanir():
    assert "title_tek_kelime" in ALAN_SORUN["title"] and "title_tek_kelime" in duzeltme.TITLE_KODLARI
    kisa, tek = (SORUN_TANIMI[k][1] for k in ("title_kisa", "title_tek_kelime"))
    assert kisa == tek                       # ayni sorun iki kez cezalanmaz


def test_wp_tek_kelimelik_ve_kisa_baslik_tek_oneri(wordpress):
    d, = _plan(wordpress, "title_kisa", "title_tek_kelime")["degisiklikler"]
    assert d["dosya"].startswith("wp/pages/12/")


# --- Jetpack gorsel CDN adresi ile ham icerik eslesmesi ---

HAM = "https://ornek.test/wp-content/uploads/cay.jpg"


def _photon(wp, ham_icerik, canli_govde):
    from test_wp_plan import SITE
    ham, cdn = SITE + "/wp-content/uploads/cay.jpg", \
        "https://i0.wp.com/" + SITE.split("://")[1] + "/wp-content/uploads/cay.jpg?ssl=1"
    wp.kayit["content"] = ham_icerik.replace("HAM", ham)
    html = wp.public.sayfalar[SAYFA]
    bas, son = html.index("<img"), html.index("</main>")
    wp.public.sayfalar[SAYFA] = html[:bas] + canli_govde.replace("CDN", cdn) + html[son:]
    return _plan(wp, "img_alt_eksik")


def test_wp_alt_cdn_adresi_ham_icerikle_eslesir(wordpress):
    plan = _photon(wordpress, "<p>Çaylıbahçe siyah çay bahçesi</p><img src='HAM'>", "<img src='CDN'>")
    d, = plan["degisiklikler"]
    assert d["parcalar"][0]["yeni"].startswith(' alt="')


def test_wp_alt_ayni_gorselin_yalniz_eksik_kopyasina_yazilir(wordpress):
    plan = _photon(wordpress, "<p>Çaylıbahçe siyah çay bahçesi</p><img src='HAM' alt=''><img src='HAM'>",
                   "<img src='CDN' alt=''><img src='CDN'>")
    d, = plan["degisiklikler"]
    assert d["parcalar"][0]["bas"] == wordpress.kayit["content"].rindex(">")


@pytest.mark.parametrize("ham,canli", [
    ("<img src='HAM'><img src='HAM'>", "<img src='CDN'><img src='CDN'>"),
    ("<img src='HAM' alt=''><img src='HAM'>", "<img src='CDN'><img src='CDN'>"),   # biri temadan olabilir
])
def test_wp_alt_belirsiz_eslesmede_yazilmaz(wordpress, ham, canli):
    plan = _photon(wordpress, "<p>Çaylıbahçe siyah çay bahçesi</p>" + ham, canli)
    assert not plan["degisiklikler"] and "belirlenemedi" in plan["atlanan"][0]["neden"]


# --- tekrarlanan alt metni: yalniz her gorselin kendine ait ayirt edici metni varsa oneri ---

class AltModel:
    model = "sahte"

    def __init__(self, cevaplar):
        self.cevaplar, self.istekler = list(cevaplar), []

    def iste(self, gorev, belge, kodlar, veri, **secenekler):
        self.istekler.append((gorev, veri))
        deger = self.cevaplar.pop(0)
        return {"deger": deger, "gerekce": "Görselin kendi metni.", "kaynak_metni": "", "kaynaklar": []}


def _kart(dosya, metin, alt="Seyahat çantası ürün görseli"):
    return f'<figure><img src="/u/{dosya}.jpg" alt="{alt}"><figcaption>{metin}</figcaption></figure>'


AYIRT = _kart("c2", "Çantanın sırt askıları") + _kart("c3", "Çantanın laptop bölmesi")
CEVAPLAR = ["Seyahat çantası sırt askıları", "Seyahat çantası laptop bölmesi"]


def _dosya_plani(tmp_path, govde, cevaplar):
    kok = tmp_path / "site"
    kok.mkdir()
    (kok / "index.html").write_text("<!DOCTYPE html>" + html_yap(govde=govde), encoding="utf-8")
    kayit = [{"ad": TEMEL, "site_url": TEMEL, "durum_kodu": 200,
              "sorunlar": [{"sorun": "alt_metni_tekrar", "katman": "sayfa"}]}]
    model = AltModel(cevaplar)
    plan = duzeltme.plan_uret(kayit, [], YerelDosyaAdaptoru(kok), TEMEL, yz=model, esik=0)
    return plan, model, [d for d in plan["degisiklikler"] if d["bulgu"] == "alt_metni_tekrar"]


def _atlama(plan):
    return " ".join(a["neden"] for a in plan["atlanan"] if a["bulgu"] == "alt_metni_tekrar")


def test_kendi_metni_olan_tekrarlara_ayri_oneri_ve_tek_tek_onay(tmp_path):
    plan, model, ds = _dosya_plani(tmp_path, AYIRT, CEVAPLAR)
    assert [d["yeni"] for d in ds] == CEVAPLAR
    assert all(d["zorunlu_onay"] and d["onay_turu"] == "tekil" and not duzeltme.toplu_onaylanabilir_mi(d) for d in ds)
    assert [v["gorselin_kendi_metni"] for _, v in model.istekler] == ["Çantanın sırt askıları",
                                                                     "Çantanın laptop bölmesi"]
    assert len({d["duzenleme"]["dogrulama"]["kaynak"] for d in ds}) == 2
    assert all(d["parcalar"][0]["eski"] == "Seyahat çantası ürün görseli" for d in ds)


@pytest.mark.parametrize("govde", [
    '<img src="/u/c2.jpg" alt="Çanta görseli"><img src="/u/c3.jpg" alt="Çanta görseli">',        # kendi metni yok
    _kart("c2", "Büyütmek için tıklayın") + _kart("c3", "Büyütmek için tıklayın"),                # ayni metin
    _kart("c2", "Seyahat çantası") + _kart("c3", "Seyahat çantası ürün"),                          # alt'i tekrarliyor
    _kart("c2", "Çantanın sırt askıları") + '<img src="/u/c3.jpg" alt="Seyahat çantası ürün görseli">',
    _kart("c2", "1 / 3") + _kart("c3", "2 / 3"),                                                  # slayt sayaci
    _kart("c2", "1.299 TL") + _kart("c3", "899 TL"),                                              # yalniz fiyat
    _kart("c2", "<script>var askili = 1;</script>") + _kart("c3", "<style>.bolmeli{}</style>"),   # kod metin degil
])
def test_ayirt_edici_metin_yoksa_oneri_uretilmez(tmp_path, govde):
    plan, model, ds = _dosya_plani(tmp_path, govde, [])
    assert not ds and not model.istekler and "ayırt edici" in _atlama(plan)


@pytest.mark.parametrize("cevaplar", [
    ["Seyahat çantası ürün görseli", "Seyahat çantası laptop bölmesi"],       # eskisini tekrarliyor
    ["Seyahat çantası sırt askıları", "Seyahat çantası sırt askıları"],       # digerini tekrarliyor
])
def test_model_yine_ayni_metni_yazarsa_oneri_atlanir(tmp_path, cevaplar):
    plan, _, ds = _dosya_plani(tmp_path, AYIRT, cevaplar)
    assert len(ds) == 1 and "ayırt edici" in _atlama(plan)


def test_wp_tekrarlanan_alt_ham_icerige_yazilir(wordpress):
    from test_wp_plan import SITE
    wordpress.kayit["content"] = AYIRT
    wordpress.public.sayfalar[SAYFA] = wordpress.public.sayfalar[SAYFA].replace("</main>", AYIRT + "</main>")
    kayit = {"ad": SAYFA, "site_url": SAYFA, "sorunlar": [{"sorun": "alt_metni_tekrar", "katman": "sayfa"}]}
    plan = wp_plan.plan_uret([kayit], [], wordpress.adaptor, SITE, yz=AltModel(CEVAPLAR), oturum=wordpress.public,
                             esik=0)
    assert [d["dosya"] for d in plan["degisiklikler"]] == ["wp/pages/12/content.html"] * 2


def test_wp_tekrar_ham_icerikte_yoksa_atlanir(wordpress):
    plan = _plan(wordpress, "alt_metni_tekrar")
    assert not plan["degisiklikler"] and "ham içerik" in _atlama(plan)
