"""Site basina cok sayfali deney seti: her sitenin anasayfasi ve esit aralikli secilmis ic sayfalari.

Tek anasayfayla olcum, kosullar arasi farki gorecek guce ulasmiyor (SORUNLAR_VE_COZUMLER.md, 16 Kasim 2026).
Kullanim: py sayfa_seti.py --siteler test_setleri/dogrulama_seti.txt --sayfa 3 --cikti test_setleri/dogrulama_cok_sayfa.txt
robots.txt'nin izin vermedigi ya da alinamayan (durum >= 400) anasayfanin sitesi atlanir.
"""
import argparse
import sys
import time
from pathlib import Path

KOK = Path(__file__).resolve().parent
sys.path.insert(0, str(KOK))

from rag_degerlendir import ic_sayfalar  # noqa: E402
from seo_app import canli  # noqa: E402


def _izinli_mi(url):
    return not canli.sayfa_engelli_mi(canli.robots_bilgisi(canli.kok(url)), url, canli.AJAN_BELIRTECI)


def site_sayfalari(adres, adet, bekleme=1.0):
    """Anasayfa + en fazla adet-1 ic sayfa. Anasayfa alinamazsa (neden, []) doner."""
    url = canli.normalize(adres)
    if not _izinli_mi(url):
        return "robots.txt izin vermiyor", []
    g = canli.sayfa_getir(url)
    time.sleep(bekleme)
    if not g.get("basarili") or (g.get("durum_kodu") or 0) >= 400:
        return "alınamadı: " + str(g.get("hata") or g.get("durum_kodu")), []
    son = g.get("son_url") or url
    ic = [x for x in ic_sayfalar(g["html"], son, max(adet - 1, 0)) if _izinli_mi(x)]
    return "", [son] + ic


def main(argv=None):
    ap = argparse.ArgumentParser(description="Site başına çok sayfalı deney seti üretir")
    ap.add_argument("--siteler", required=True, help="her satırında bir site adresi bulunan dosya (# yorum)")
    ap.add_argument("--sayfa", type=int, default=3, help="site başına en fazla sayfa (anasayfa dahil)")
    ap.add_argument("--cikti", required=True, help="yazılacak adres listesi")
    ap.add_argument("--bekleme", type=float, default=1.0, help="istekler arası bekleme (sn)")
    args = ap.parse_args(argv)
    satirlar = ["# " + str(Path(args.siteler).name) + " sitelerinden site başına en fazla " + str(args.sayfa) +
                " sayfa (sayfa_seti.py, " + time.strftime("%Y-%m-%d") + ")"]
    for satir in Path(args.siteler).read_text(encoding="utf-8").splitlines():
        satir = satir.strip()
        if not satir or satir.startswith("#"):
            continue
        neden, sayfalar = site_sayfalari(satir, args.sayfa, args.bekleme)
        if neden:
            print("atlandı:", satir, "-", neden)
            continue
        satirlar.extend(sayfalar)
    Path(args.cikti).write_text("\n".join(satirlar) + "\n", encoding="utf-8")
    print(len(satirlar) - 1, "adres yazıldı:", args.cikti)


if __name__ == "__main__":
    main()
