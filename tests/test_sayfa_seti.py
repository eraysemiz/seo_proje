"""Gorev 4: site basina cok sayfali deney seti (ag yok; canli getirme taklit edilir)."""
import rag_degerlendir
import sayfa_seti
from seo_app import canli

MENU = "".join(f'<a href="/b{i}">Bölüm sayfası {i}</a>' for i in range(9))


def test_ic_sayfalar_esit_aralikli_ve_tekil():
    s = rag_degerlendir.ic_sayfalar(MENU, "https://ornek.edu.tr/", 3)
    assert s == ["https://ornek.edu.tr/b1", "https://ornek.edu.tr/b4", "https://ornek.edu.tr/b7"]
    assert rag_degerlendir.ic_sayfa_sec(MENU, "https://ornek.edu.tr/") == "https://ornek.edu.tr/b4"
    assert rag_degerlendir.ic_sayfalar(MENU, "https://ornek.edu.tr/", 20)[-1] == "https://ornek.edu.tr/b8"
    assert rag_degerlendir.ic_sayfa_sec("<p>bağlantı yok</p>", "https://ornek.edu.tr/") is None


def test_sayfa_seti_anasayfa_ve_ic_sayfalari_yazar(monkeypatch, tmp_path, capsys):
    def sayfa_getir(url, *a, **k):
        if "s1" in url:
            return {"basarili": True, "url": url, "son_url": url, "durum_kodu": 404, "html": ""}
        return {"basarili": True, "url": url, "son_url": url, "durum_kodu": 200, "html": MENU}
    monkeypatch.setattr(canli, "robots_bilgisi", lambda *a, **k: {"_parser": None})
    monkeypatch.setattr(canli, "sayfa_getir", sayfa_getir)
    (tmp_path / "siteler.txt").write_text("# yorum\ns0.edu.tr\ns1.edu.tr\n", encoding="utf-8")
    sayfa_seti.main(["--siteler", str(tmp_path / "siteler.txt"), "--sayfa", "3",
                     "--cikti", str(tmp_path / "cikti.txt"), "--bekleme", "0"])
    satirlar = [x for x in (tmp_path / "cikti.txt").read_text(encoding="utf-8").splitlines()
                if x and not x.startswith("#")]
    assert satirlar == ["https://s0.edu.tr", "https://s0.edu.tr/b2", "https://s0.edu.tr/b6"]
    assert "s1.edu.tr" in capsys.readouterr().out          # atlanan site yazdirilir
