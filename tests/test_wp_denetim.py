"""WordPress tarama denetimleri: iz tespiti, surum/eklenti bulgulari, etkin yoklamalar."""
import pytest

from seo_app import canli, kategoriler, kurallar
from seo_app.wp_denetim import wp_denetimi, wp_izleri

KOK = "https://a.test"

HTML_WP_YOAST = (
    '<html><head><meta name="generator" content="WordPress 6.4.2" />'
    '<!-- This site is optimized with the Yoast SEO plugin v21 -->'
    '<link rel="stylesheet" href="/wp-content/themes/x/style.css"></head><body></body></html>')
HTML_WP_RANKMATH = (
    '<html><head><!-- Search Engine Optimization by Rank Math - https://rankmath.com/ -->'
    '<link rel="https://api.w.org/" href="https://a.test/wp-json/"></head></html>')
HTML_WP_CIPLAK = '<html><head><link href="/wp-includes/css/x.css"></head></html>'
HTML_WP_IKI = HTML_WP_YOAST.replace("</head>", '<script class="rank-math-schema"></script></head>')


def _kodlar(sonuc):
    return {k for k, _, _ in sonuc}


def _sahte_al(harita):
    cagrilar = []

    def al(url, yonlendir):
        cagrilar.append((url, yonlendir))
        return harita.get(url, (404, url, ""))
    al.cagrilar = cagrilar
    return al


@pytest.fixture(autouse=True)
def _onbellek_temizle():
    canli.onbellek_temizle()
    yield
    canli.onbellek_temizle()


def test_izler_wp_yoast():
    assert wp_izleri(HTML_WP_YOAST) == {"wordpress": True, "surum": "6.4.2", "yoast": True, "rankmath": False}


def test_izler_rankmath_ve_wp_degil():
    assert wp_izleri(HTML_WP_RANKMATH) == {"wordpress": True, "surum": None, "yoast": False, "rankmath": True}
    assert wp_izleri("<html></html>") == {"wordpress": False, "surum": None, "yoast": False, "rankmath": False}


def test_wp_degilse_bulgu_yok():
    assert wp_denetimi("<html><head></head></html>", "https://a.test") == []


def test_surum_ve_eklenti_yok():
    html = '<html><head><meta name="generator" content="WordPress 6.4.2"></head></html>'
    assert _kodlar(wp_denetimi(html, KOK)) == {"wp_surum_gorunuyor", "wp_seo_eklentisi_yok"}


def test_ciplak_wp_yalniz_eklenti_yok():
    assert _kodlar(wp_denetimi(HTML_WP_CIPLAK, KOK)) == {"wp_seo_eklentisi_yok"}


def test_yoast_tek_basina_temiz():
    sonuc = wp_denetimi(HTML_WP_YOAST, KOK)
    assert _kodlar(sonuc) == {"wp_surum_gorunuyor"}
    assert "6.4.2" in sonuc[0][2]


def test_iki_eklenti_cakisiyor():
    assert "wp_seo_eklentisi_cakisiyor" in _kodlar(wp_denetimi(HTML_WP_IKI, KOK))


def test_etkin_kapaliyken_istek_yok():
    al = _sahte_al({})
    kodlar = _kodlar(wp_denetimi(HTML_WP_YOAST, KOK, etkin=False, al=al))
    assert al.cagrilar == []
    assert not kodlar & {"wp_kullanici_adi_gorunuyor", "wp_xmlrpc_acik"}


def test_author_yonlendirmesi():
    al = _sahte_al({KOK + "/?author=1": (301, KOK + "/author/admin/", "")})
    sonuc = wp_denetimi(HTML_WP_YOAST, KOK, etkin=True, al=al)
    bulgu = [s for s in sonuc if s[0] == "wp_kullanici_adi_gorunuyor"]
    assert bulgu and "admin" in bulgu[0][2]
    assert (KOK + "/?author=1", False) in al.cagrilar


def test_users_listesi():
    al = _sahte_al({KOK + "/wp-json/wp/v2/users": (200, KOK + "/wp-json/wp/v2/users", '[{"slug":"admin"}]')})
    assert "wp_kullanici_adi_gorunuyor" in _kodlar(wp_denetimi(HTML_WP_YOAST, KOK, etkin=True, al=al))


def test_users_401_bulgu_degil():
    al = _sahte_al({KOK + "/wp-json/wp/v2/users": (401, KOK + "/wp-json/wp/v2/users", "")})
    assert "wp_kullanici_adi_gorunuyor" not in _kodlar(wp_denetimi(HTML_WP_YOAST, KOK, etkin=True, al=al))


def test_users_bos_liste_bulgu_degil():
    al = _sahte_al({KOK + "/wp-json/wp/v2/users": (200, "", "[]")})
    assert "wp_kullanici_adi_gorunuyor" not in _kodlar(wp_denetimi(HTML_WP_YOAST, KOK, etkin=True, al=al))


def test_xmlrpc_405_ve_govde():
    al = _sahte_al({KOK + "/xmlrpc.php": (405, KOK + "/xmlrpc.php", "")})
    assert "wp_xmlrpc_acik" in _kodlar(wp_denetimi(HTML_WP_YOAST, KOK, etkin=True, al=al))
    canli.onbellek_temizle()
    al = _sahte_al({KOK + "/xmlrpc.php": (200, KOK + "/xmlrpc.php", "XML-RPC server accepts POST requests only.")})
    assert "wp_xmlrpc_acik" in _kodlar(wp_denetimi(HTML_WP_YOAST, KOK, etkin=True, al=al))


def test_xmlrpc_404_bulgu_degil():
    al = _sahte_al({})
    assert "wp_xmlrpc_acik" not in _kodlar(wp_denetimi(HTML_WP_YOAST, KOK, etkin=True, al=al))


def test_yoklama_onbelleklenir_pasif_bulgular_sayfaya_ozgu():
    al = _sahte_al({KOK + "/xmlrpc.php": (405, "", "")})
    ilk = wp_denetimi(HTML_WP_YOAST, KOK, etkin=True, al=al)
    n = len(al.cagrilar)
    ikinci = wp_denetimi(HTML_WP_CIPLAK, KOK, etkin=True, al=al)
    assert n > 0 and len(al.cagrilar) == n          # yoklamalar bir kez
    assert "wp_xmlrpc_acik" in _kodlar(ikinci)      # yoklama sonucu paylasilir
    assert "wp_surum_gorunuyor" in _kodlar(ilk) and "wp_seo_eklentisi_yok" not in _kodlar(ilk)
    assert "wp_seo_eklentisi_yok" in _kodlar(ikinci) and "wp_surum_gorunuyor" not in _kodlar(ikinci)


def test_sitemap_adaylari_wp(monkeypatch):
    def al(adres, zaman_asimi, stream=False, yonlendir=True, olcum=None):
        raise OSError("ag yok")
    monkeypatch.setattr(canli, "_al", al)
    bilgi = canli.sitemap_bilgisi(KOK, {"sitemapler": []}, 1, wp=True)
    assert bilgi["adaylar"] == [KOK + "/sitemap.xml", KOK + "/sitemap_index.xml", KOK + "/wp-sitemap.xml"]
    canli.onbellek_temizle()
    assert canli.sitemap_bilgisi(KOK, {"sitemapler": []}, 1)["adaylar"] == [KOK + "/sitemap.xml"]


def test_sitemap_wp_hepsi_404_tum_adaylar_denenir(monkeypatch):
    class Y:
        def __init__(self, kod):
            self.status_code = kod

    acilan = []

    def al(adres, zaman_asimi, stream=False, yonlendir=True, olcum=None):
        acilan.append(adres)
        return Y(404), None
    monkeypatch.setattr(canli, "_al", al)
    bilgi = canli.sitemap_bilgisi(KOK, {"sitemapler": []}, 1, wp=True)
    assert acilan == bilgi["adaylar"] and bilgi["var"] is False


def test_kodlarin_aciklamasi_var():
    for kod in ("wp_surum_gorunuyor", "wp_seo_eklentisi_yok", "wp_seo_eklentisi_cakisiyor",
                "wp_kullanici_adi_gorunuyor", "wp_xmlrpc_acik"):
        assert kod in kurallar.ACIKLAMA and kod in kurallar.DUZELTME
        assert kod in kurallar.SORUN_TANIMI and kurallar.SORUN_TANIMI[kod][3] == "site"
        assert kategoriler.kategori(kod) == "elle"


def test_puan_gruplari():
    g = {k: kurallar.SORUN_TANIMI[k][1] for k in ("wp_surum_gorunuyor", "wp_seo_eklentisi_yok",
         "wp_seo_eklentisi_cakisiyor", "wp_kullanici_adi_gorunuyor", "wp_xmlrpc_acik")}
    assert g["wp_seo_eklentisi_yok"] == g["wp_seo_eklentisi_cakisiyor"]
    assert len({g["wp_surum_gorunuyor"], g["wp_seo_eklentisi_yok"], g["wp_kullanici_adi_gorunuyor"],
                g["wp_xmlrpc_acik"]}) == 4


def test_canli_denetim_wp_bulgusu_site_katmaninda(monkeypatch):
    monkeypatch.setattr(canli, "robots_bilgisi", lambda *a, **k: {
        "var": True, "tum_siteyi_engelliyor": False, "sitemapler": [], "_parser": None,
        "hata": None, "durum_kodu": 200})
    monkeypatch.setattr(canli, "sitemap_bilgisi", lambda *a, **k: {
        "var": False, "gecerli": False, "hata": None, "adresler": set(), "tohumlar": []})
    monkeypatch.setattr(canli, "http_yonlendirme", lambda *a, **k: {"yonlendiriyor": None})
    monkeypatch.setattr(canli, "sayfa_engelli_mi", lambda *a, **k: False)
    getirme = {"basarili": True, "url": "http://a.test/", "son_url": "http://a.test/", "durum_kodu": 200,
               "html": HTML_WP_YOAST}
    sorunlar, _ = canli.canli_denetim(getirme, wp_yoklama=False)
    bulgu = [s for s in sorunlar if s["sorun"] == "wp_surum_gorunuyor"]
    assert bulgu and bulgu[0]["katman"] == "site"


def test_sitemap_wp_ilk_gecerli_yedek_durur(monkeypatch):
    xml = (b'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
           b'<url><loc>https://a.test/x</loc></url></urlset>')

    class Y:
        def __init__(self, kod, ham=b""):
            self.status_code, self.content = kod, ham
    acilan = []

    def al(adres, zaman_asimi, stream=False, yonlendir=True, olcum=None):
        acilan.append(adres)
        return (Y(200, xml) if adres.endswith("sitemap_index.xml") else Y(404)), None
    monkeypatch.setattr(canli, "_al", al)
    bilgi = canli.sitemap_bilgisi(KOK, {"sitemapler": []}, 1, wp=True)
    assert acilan == [KOK + "/sitemap.xml", KOK + "/sitemap_index.xml"]
    assert bilgi["var"] and bilgi["gecerli"] and bilgi["hatali_adresler"] == [] and bilgi["hata"] is None
