import sys

import pytest

import yonet
from seo_app import yonetici
from seo_app.wordpress import WordPressHatasi


def test_tara_hedef_turu_zorunlu(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["yonet.py", "tara", "--url", "https://site.test/"])
    assert yonet.main() == 2
    assert "--kok ya da --wp-site" in capsys.readouterr().out


def test_wp_argumanlari_tara_ve_planlaya_gider(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", [
        "yonet.py", "tara", "--url", "https://site.test/", "--wp-site", "https://site.test",
        "--wp-kullanici", "editor",
    ])
    cagrilar = []

    def tara(hedefler, kok, url, *args, **kwargs):
        cagrilar.append((hedefler, kok, url, kwargs["wp"]))
        return tmp_path, {}

    monkeypatch.setattr(yonetici, "tara_ve_planla", tara)
    monkeypatch.setattr(yonet, "_ozet_yaz", lambda plan: None)
    assert yonet.main() == 0
    assert cagrilar == [([{"url": "https://site.test/"}], None, "https://site.test/",
                        {"site": "https://site.test", "kullanici": "editor"})]


def test_wp_parola_komut_satirinda_kabul_edilmez(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [
        "yonet.py", "tara", "--url", "https://site.test/", "--wp-site", "https://site.test",
        "--wp-kullanici", "editor", "--wp-parola", "gecersiz-arguman",
    ])
    with pytest.raises(SystemExit) as hata:
        yonet.main()
    assert hata.value.code == 2 and "--wp-parola" in capsys.readouterr().err


def test_yonetici_tekrar_taramasi_onbelleksiz(monkeypatch, tmp_path):
    ayarlar = {"model": None}
    plan = {"tarama": {"hedefler": [{"url": "https://site.test/"}], "ayarlar": ayarlar,
                        "ogretme_klasoru": str(tmp_path), "zaman": "ilk"}}
    giden = []
    monkeypatch.setattr(yonetici, "topluca_analiz", lambda hedefler, a, *args, **kw: giden.append(a))

    yonetici._tekrar_tara(plan, "sonra", tmp_path, None, None)

    assert giden == [{"model": None, "onbelleksiz": True}]
    assert ayarlar == {"model": None}


def test_wordpress_cli_otomatik_yazmayi_reddeder(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [
        "yonet.py", "tara", "--url", "https://site.test/", "--wp-site", "https://site.test",
        "--wp-kullanici", "editor", "--oto-uygula",
    ])

    assert yonet.main() == 2
    assert "kullanıcı onayı" in capsys.readouterr().out


def test_wordpress_hatasi_hata_dokumu_yerine_mesaj_olur(monkeypatch, capsys, tmp_path):
    def uygula(*args, **kwargs):
        raise WordPressHatasi("WordPress HTTP 503")

    monkeypatch.setattr(sys, "argv", ["yonet.py", "uygula", str(tmp_path)])
    monkeypatch.setattr(yonetici, "uygula_ve_dogrula", uygula)
    assert yonet.main() == 2
    assert "HATA: WordPress HTTP 503" in capsys.readouterr().out
