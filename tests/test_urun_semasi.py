"""urun_semasi_yok: tek urun sayfasinda baska yapisal veri olup Product olmamasi ayri bulgudur."""
import json

import pytest

from seo_app import kategoriler, kurallar
from seo_app.cikarma import yapisal_veri

KOD = "urun_semasi_yok"
KIRINTI = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [1]}
DUGME = '<button type="button">Demo sepete ekle</button>'
FIYAT = "<p>Fiyat: 2.999 TL</p>"


def _kodlar(govde, jsonld=(KIRINTI,), bas="", govde_sinifi="", ham_jsonld=""):
    bloklar = "".join('<script type="application/ld+json">' + json.dumps(v) + "</script>" for v in jsonld)
    html = ("<html><head><title>x</title>" + bas + bloklar + ham_jsonld + '</head><body class="' + govde_sinifi +
            '"><main>' + govde + "</main></body></html>")
    yv = yapisal_veri(html, "https://ornek.test/urun/")
    return [s["sorun"] for s in kurallar.ek_html_denetimi(yv, "https://ornek.test/urun/")]


@pytest.mark.parametrize("dugme", [
    DUGME,
    "<button>Satın Al</button>",
    "<button>SEPETE EKLE</button>",
    '<a href="/sepet">Add to cart</a>',
    '<input type="submit" value="Buy now">',
    '<button class="single_add_to_cart_button" name="add-to-cart">Ekle</button>',
])
def test_tek_satin_alma_dugmesi_ve_fiyat_bulgu_uretir(dugme):
    assert KOD in _kodlar(FIYAT + dugme)


@pytest.mark.parametrize("fiyat", ["₺2.999", "2999,90 ₺", "$19.99", "€ 25", "149 TL"])
def test_para_bicimleri_taninir(fiyat):
    assert KOD in _kodlar("<p>" + fiyat + "</p>" + DUGME)


def test_og_type_product_ve_woocommerce_govde_sinifi_yeterlidir():
    assert KOD in _kodlar("<p>x</p>", bas='<meta property="og:type" content="product">')
    assert KOD in _kodlar(FIYAT + DUGME + DUGME, govde_sinifi="page single-product")


@pytest.mark.parametrize("govde", [
    FIYAT + DUGME + DUGME,                                     # liste sayfasi
    "<article><p>Bu valizi 2.999 TL'ye gordum.</p></article>",  # fiyat gecen yazi
    DUGME,                                                     # fiyat yok
    FIYAT + "<button>Sepeti temizle</button>",
    FIYAT + "<nav><a href='/s'>Satın al</a></nav>",             # gezinme icindeki baglanti
    FIYAT + "<p><a href='/yazi'>Valiz satın alırken nelere dikkat edilmeli</a></p>",
])
def test_urun_sayfasi_olmayanlar_bulgu_uretmez(govde):
    assert KOD not in _kodlar(govde)


@pytest.mark.parametrize("veri", [
    {"@context": "https://schema.org", "@type": "Product", "name": "x"},
    {"@context": "https://schema.org", "@type": "https://schema.org/Product", "name": "x"},
    {"@context": "https://schema.org", "@type": "ProductGroup", "name": "x"},
    {"@context": "https://schema.org", "@type": "ItemPage", "mainEntity": {"@type": "Product", "name": "x"}},
    {"@context": "https://schema.org", "@graph": [{"@type": "T%02d" % i} for i in range(12)] + [{"@type": "Product"}]},
])
def test_product_semasi_varsa_bulgu_yok(veri):
    assert KOD not in _kodlar(FIYAT + DUGME, jsonld=(KIRINTI, veri))


@pytest.mark.parametrize("isaretleme", [
    '<div itemscope itemtype="https://schema.org/Product"></div>',
    '<div vocab="https://schema.org/" typeof="Product"></div>',
])
def test_mikroveri_ya_da_rdfa_product_varsa_bulgu_yok(isaretleme):
    assert KOD not in _kodlar(FIYAT + DUGME + isaretleme)


def test_hic_yapisal_veri_yoksa_yalniz_genel_bulgu():
    kodlar = _kodlar(FIYAT + DUGME, jsonld=())
    assert "yapisal_veri_yok" in kodlar and KOD not in kodlar


def test_bozuk_blok_product_ise_yalniz_gecersiz_bulgusu():
    kodlar = _kodlar(FIYAT + DUGME, ham_jsonld='<script type="application/ld+json">{"@type": "Product",}</script>')
    assert "yapisal_veri_gecersiz" in kodlar and KOD not in kodlar


def test_ilgisiz_bozuk_blok_urun_bulgusunu_gizlemez():
    kodlar = _kodlar(FIYAT + DUGME, ham_jsonld='<script type="application/ld+json">{"@type": "FAQPage",}</script>')
    assert "yapisal_veri_gecersiz" in kodlar and KOD in kodlar


def test_katalog_kaydi_var_ve_elle_duzeltilir():
    assert KOD in kurallar.ACIKLAMA and KOD in kurallar.DUZELTME
    assert kategoriler.kategori(KOD) == "elle"
