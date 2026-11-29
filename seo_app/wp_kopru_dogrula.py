"""Uygulanan köprü ayarlarını kimlik bilgisi kullanmadan yayındaki yanıtta doğrular."""
import json
import re
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from .cikarma import canonical_etiketleri, extract


def _meta(soup, nitelik, ad):
    return [o.get("content", "") for o in soup.find_all("meta")
            if o.get(nitelik, "").lower() == ad.lower()]


def _json_belgeleri(data):
    if isinstance(data, list):
        for item in data:
            yield from _json_belgeleri(item)
    elif isinstance(data, dict):
        yield data
        yield from _json_belgeleri(data.get("@graph"))


def _json_ld_var(soup, hedef):
    belgeler = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            belgeler.extend(_json_belgeleri(json.loads(script.get_text())))
        except ValueError:
            continue
    aranan = [d for d in _json_belgeleri(hedef) if d.keys() - {"@context", "@graph"}]
    return bool(aranan) and all(any(all(g.get(k) == v for k, v in d.items() if k not in ("@context", "@graph"))
                                   for g in belgeler) for d in aranan)


def sayfa_dogrula(yanit, alan, beklenen):
    if yanit is None or yanit.status_code != 200:
        return False
    soup = BeautifulSoup(yanit.content, "lxml")
    if alan == "canonical":
        tags = canonical_etiketleri(soup)
        baglar = requests.utils.parse_header_links(yanit.headers.get("Link", ""))
        return (len(tags) == 1 and tags[0].find_parent("head") is not None
                and tags[0].get("href") == beklenen
                and all(urljoin(yanit.url, b.get("url", "")) == beklenen
                        for b in baglar if "canonical" in b.get("rel", "").lower().split()))
    if alan in ("seo_title", "seo_description"):
        return extract(yanit.text).get({"seo_title": "title", "seo_description": "meta_description"}[alan]) == beklenen
    if alan == "viewport":
        return _meta(soup, "name", alan) == [beklenen]
    if alan == "charset":
        return [o["charset"].lower() for o in soup.find_all("meta", charset=True)] == [beklenen.lower()]
    if alan == "robots_meta":
        ayir = lambda deger: {re.sub(r"\s+", "", p.lower()) for p in deger.split(",") if p.strip()}
        istenen = ayir(beklenen)
        gorulen = [ayir(d) for d in _meta(soup, "name", "robots")]
        ziti = {"index": "noindex", "noindex": "index", "follow": "nofollow", "nofollow": "follow"}
        return len(gorulen) == 1 and istenen <= gorulen[0] and not any(ziti.get(p) in gorulen[0] for p in istenen)
    deger = json.loads(beklenen)
    if alan == "og":
        return all(_meta(soup, "property", k if k.startswith("og:") else "og:" + k) == [v]
                   for k, v in deger.items())
    if alan == "json_ld":
        return _json_ld_var(soup, deger)
    if alan == "theme_image_alt":
        return all(any(o.get("alt") == alt for o in soup.find_all("img", attrs={"data-seo-denetim-attachment": kimlik}))
                   for kimlik, alt in deger.items())
    return False


def _site_dogrula(alan, beklenen, getir, temel, adresler):
    if alan == "robots_txt":
        yanit = getir(urljoin(temel, "/robots.txt"))
        if yanit is None or yanit.status_code != 200 or "html" in yanit.headers.get("Content-Type", "").lower():
            return False
        satirlar = {s.strip() for s in yanit.text.splitlines()}
        return all(s.strip() in satirlar for s in beklenen.splitlines() if s.strip() and not s.lstrip().startswith("#"))
    deger = json.loads(beklenen)
    if alan == "redirects":
        for kaynak, hedef in deger.items():
            kaynak = urljoin(temel, kaynak)
            yanit = getir(kaynak)
            if (yanit is None or yanit.status_code != 301
                    or urljoin(kaynak, yanit.headers.get("Location", "")) != urljoin(temel, hedef)):
                return False
        return True
    if alan == "sitemap":
        yanit = getir(urljoin(temel, "wp-sitemap.xml"))
        if yanit is None or yanit.status_code != 200:
            return False
        xml = BeautifulSoup(yanit.content, "xml")
        if not xml.sitemapindex:
            return False
        acik = [o.get_text() for o in xml.find_all("loc")]
        onekler = [f"wp-sitemap-{tur}-{d}-" for tur, anahtar in
                    (("posts", "exclude_post_types"), ("taxonomies", "exclude_taxonomies"))
                    for d in deger.get(anahtar, [])]
        if "include_users" in deger:
            if bool(any("wp-sitemap-users-" in u for u in acik)) != deger["include_users"]:
                return False
        return not any(o in u for o in onekler for u in acik)
    if alan == "defer":
        kalan = set(deger)
        for adres in adresler[:10]:
            yanit = getir(adres)
            if yanit is None or yanit.status_code != 200:
                continue
            soup = BeautifulSoup(yanit.content, "lxml")
            for ad in deger:
                tag = soup.find("script", id=ad + "-js")
                if tag:
                    if not tag.has_attr("defer"):
                        return False
                    kalan.discard(ad)
        return not kalan
    return False


def dogrula(plan, kayitlar):
    degisiklikler = [d for d in plan.get("degisiklikler", []) if "/kopru/" in d["dosya"] and d["durum"] == "uygulandi"]
    if not degisiklikler:
        return []
    temel = plan["hedef"]["temel_url"]
    p = urlsplit(temel)
    adresler = list(dict.fromkeys(k.get("site_url") or k.get("ad") for k in kayitlar
                                if not k.get("hata") and not k.get("atlandi")))
    with requests.Session() as oturum:
        oturum.trust_env = False
        onbellek = {}

        def getir(url):
            q = urlsplit(url)
            if q.scheme != p.scheme or q.netloc.lower() != p.netloc.lower() or q.username is not None:
                return None
            if url not in onbellek:
                try:
                    onbellek[url] = oturum.get(url, timeout=8, allow_redirects=False,
                                              headers={"Cache-Control": "no-cache", "Pragma": "no-cache"})
                except requests.RequestException:
                    onbellek[url] = None
            return onbellek[url]

        sonuc = []
        for d in degisiklikler:
            alan = d["dosya"].rsplit("/", 1)[-1]
            beklenen = d.get("kopru_kayitli_deger", d["yeni"])
            gecti = None
            if beklenen:
                try:
                    if d["dosya"].startswith("wp/site/0/"):
                        gecti = _site_dogrula(alan, beklenen, getir, temel, adresler)
                    else:
                        gecti = sayfa_dogrula(getir(d["url"]), alan, beklenen)
                except (ValueError, TypeError, KeyError):
                    gecti = False
            sonuc.append({"id": d["id"], "alan": alan, "dogrulandi": gecti,
                          "neden": "Yayımlanan çıktı doğrulandı." if gecti is True else
                          "Köprü değeri temizlendi. Çıktıyı WordPress'in mevcut bileşenleri belirliyor."
                          if gecti is None else "Yayımlanan çıktı beklenen değerle eşleşmedi veya alınamadı."})
    return sonuc
