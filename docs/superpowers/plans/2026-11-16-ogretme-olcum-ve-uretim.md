# Ölçüm ve Üretim İyileştirmeleri Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Amaç:** 16 Kasım analizinde bulunan beş açık sorunu (görsel sınırı tavanı, ölçüm gücü, olası doğrulayıcı yanlış alarmı, zayıf yeniden deneme geri bildirimi, kullanılmayan şema) gidermek. Her düzeltmeyi ayrı bir "varyant" olarak eşleştirilmiş deneyle ölçülebilir kılmak.

**Mimari:** Önce ölçüm düzeltilir (Görev 1–4): çözüm oranı metin/görsel diye ayrılır, sorun düzeyinde McNemar testi eklenir, deneye varyant boyutu ve çok sayfalı set gelir. Sonra üretim tarafındaki dört iyileştirme `VARSAYILAN_AYARLAR` anahtarlarıyla açılıp kapanır (Görev 5–8). Varsayılanlar bugünkü davranışı korur. Görev 9 deneyi çalıştırır ve hangi varyantın varsayılan olacağına veriyle karar verir.

**Teknoloji:** Python 3.13/3.15, pytest, BeautifulSoup, LM Studio (OpenAI uyumlu API). Yeni bağımlılık yok.

**Kaynak:** `SORUNLAR_VE_COZUMLER.md` → "Dil modeli ve RAG" bölümündeki 16 Kasım 2026 kayıtları. Analiz betiği: `C:\Users\Eray\AppData\Local\Temp\claude\ab7dd3659a1657e2\9182ddaa-b5db-44b1-b077-d79911b5ab5b\scratchpad\ret_analiz.py`.

## Genel Kısıtlar

- Yeni dış bağımlılık eklenmez (handover §10: `.exe` her yeni kütüphanede yeniden derlenmeli).
- Kod Python 3.13 ile uyumlu kalır. Tanımlayıcılar mevcut düzende ASCII Türkçe (`cozum_orani`, `sayfa_kelimeleri`).
- Varsayılan davranış değişmez: yeni ayarların varsayılanları bugünkü sonucu üretir (`sadakat_sozlugu="icerik"`, `geri_bildirim="kod"`, `aday_sayisi=1`, `json_schema=False`). Varsayılanı değiştirmek yalnızca Görev 9'un kararıyla yapılır.
- `test_setleri/tutulan_set.txt` hiçbir görevde kullanılmaz (handover §11 madde 3).
- Her görevden sonra `py -m pytest -q` yeşil olmalı. Başlangıç: 349 geçti, 1 atlandı.
- Kod değişikliğinden sonra `graphify update .` çalıştırılır (CLAUDE.md).
- Commit yalnızca kullanıcı isteyince yapılır (CLAUDE.md). "Commit" adımları kullanıcıya sorularak yapılır.
- Çözülen her sorun `SORUNLAR_VE_COZUMLER.md`'deki ilgili kaydın "Durum" satırına işlenir.
- Başlamadan önce: `rag-sayfa-getirme` dalındaki commitlenmemiş değişiklikler için kullanıcıdan karar alınır (commit / ayrı dal). Bu plan yeni `olcum-uretim` dalında yürür.

## İnceleme Odağı

- **12'den fazla hedefli sayfada görsel oranı:** sınıra takılan sayfa görsel oranından çıkarılmaz. Bayrakla işaretlenir, metin oranı etkilenmez (Görev 1 testi).
- **Eski 3 parçalı klasör adları (`model__kosul__r1`):** `birlesik_ozet` eski deneyleri `varyant="temel"` olarak okumaya devam eder (Görev 3 testi).
- **Yeniden denemede aday sayısı > 1:** yalnızca ilk deneme çoklu aday üretir. Sonraki adaylardaki aynı alan önerileri ret değil `yok_sayilan` sayılır (Görev 7 testi).
- **Ret nedeni kökleri ayrıştırılamıyorsa** (ör. `bos_kalip: ...`): `girdide_olan_kokler` alanı eklenmez, hata çıkmaz (Görev 5 testi).
- **LM Studio şemanın `maxLength` kısıtını uygulamıyorsa:** doğrulayıcı yine reddeder, davranış bozulmaz. Destek Görev 8'de elle sınanır.

---

### Görev 1: Metin ve görsel çözüm oranını ayırmak

**Dosyalar:**
- Değiştir: `seo_app/boru.py:388-394` (oranların hesaplandığı yer), `seo_app/boru.py:418-421` (`csv_uret` sütunları)
- Değiştir: `deney.py:42-47` (`KARSILASTIRMA_SUTUNLARI`), `deney.py:85-108` (`kombinasyon_ozeti`)
- Test: `tests/test_ogrenme_olcum.py`

**Arayüzler:**
- Üretir (sayfa kaydı alanları): `metin_cozum_orani: float|None`, `gorsel_cozum_orani: float|None`, `gorsel_siniri_asildi: bool`
- Üretir (karşılaştırma sütunları): `ort_metin_cozum_orani`, `ort_gorsel_cozum_orani`, `gorsel_siniri_asan_sayfa`

- [ ] **Adım 1: Başarısız testleri yaz**

```python
def test_metin_ve_gorsel_cozum_orani_ayri(monkeypatch, tmp_path):
    # 14 alt'sız görselli sayfa, sahte model title + 12 alt verir
    kayit = boru.analiz_et({"url": "ornek.edu.tr"}, {"model": "sahte"}, str(tmp_path))
    assert kayit["gorsel_siniri_asildi"] is True
    assert kayit["metin_cozum_orani"] == 1.0          # yalnızca title_kisa vardı, çözüldü
    assert kayit["gorsel_cozum_orani"] == 0.0         # img_alt_eksik kaldı (14 > ALT_LIMIT)

def test_kombinasyon_ozeti_metin_gorsel_ortalamasi():
    kayitlar = [{"metin_cozum_orani": 1.0, "gorsel_cozum_orani": 0.0, "gorsel_siniri_asildi": True, "model": "m"},
                {"metin_cozum_orani": 0.5, "gorsel_cozum_orani": None, "gorsel_siniri_asildi": False, "model": "m"}]
    s = deney.kombinasyon_ozeti("m", "sifir", 1, kayitlar, "x")
    assert s["ort_metin_cozum_orani"] == 0.75
    assert s["ort_gorsel_cozum_orani"] == 0.0
    assert s["gorsel_siniri_asan_sayfa"] == 1
```

Sahte canlı sayfa ve sahte model için `conftest.sahte_canli` ve `conftest.sahte_model` kullanılır.

- [ ] **Adım 2: Testlerin başarısız olduğunu gör**

Çalıştır: `py -m pytest tests/test_ogrenme_olcum.py -k "metin_ve_gorsel or metin_gorsel" -v`
Beklenen: `KeyError: 'gorsel_siniri_asildi'` ile FAIL.

- [ ] **Adım 3: Uygula**

`boru.py`'de görsel kodları `ALAN_SORUN["img_alt"]`'tır. Metin kodları: `modelle` içinde kalan diğer kodlar. İkisi de mevcut `oran` lambdasıyla hesaplanır. `yalnizca_denetim` modunda ikisi de `None` olur.

`gorsel_siniri_asildi = len(d["img_no_alt"]) + len(d.get("img_anlamsiz_alt") or []) > ALT_LIMIT`. `ALT_LIMIT` `cikarma`'dan alınır.

`kombinasyon_ozeti`'ye üç alan eklenir: `_ortalama` ile iki oran, `sum(bool)` ile sınırı aşan sayfa sayısı.

- [ ] **Adım 4: Testlerin geçtiğini gör**

Çalıştır: `py -m pytest -q`
Beklenen: tümü geçer.

- [ ] **Adım 5: Günlük ve commit**

`SORUNLAR_VE_COZUMLER.md` → "Görsel sınırı ... tavan" kaydına şu not eklenir: "Ölçüm ayrıldı (Görev 1); sınırın kendisi değişmedi". Kayıt açık kalır. Kullanıcı isterse: `git commit -m "Çözüm oranını metin ve görsel diye ayır"`.

---

### Görev 2: Sorun düzeyinde McNemar testi

**Dosyalar:**
- Değiştir: `seo_app/istatistik.py` (yeni fonksiyon)
- Değiştir: `deney.py` (yeni `sorun_farklari`, `SORUN_FARK_SUTUNLARI`; `deney_calistir` ve `birlesik_ozet` `sorun_farklari.csv` yazar; `--birlestir` çıktısı yazdırır)
- Test: `tests/test_ogrenme_olcum.py`

**Arayüzler:**
- Üretir: `istatistik.mcnemar(yalniz_a: int, yalniz_b: int) -> float`. Kesin iki yönlü binom p değeri. İkisi de 0 ise 1.0.
- Üretir: `deney.sorun_farklari(sayfa_olcumleri: dict, referans: str) -> list[dict]`. Satır alanları: `model, retry, kosul, referans, kapsam ("metin"|"tum"), sorun, yalniz_kosul, yalniz_referans, p, anlamli`. `varyant` sütununu Görev 3 ekler.
- Tüketir: Görev 1'deki görsel/metin ayrımı (`ALAN_SORUN["img_alt"]`).

- [ ] **Adım 1: Başarısız testleri yaz**

```python
def test_mcnemar_kesin_binom():
    assert istatistik.mcnemar(0, 0) == 1.0
    assert abs(istatistik.mcnemar(0, 6) - 0.03125) < 1e-9      # 2 * 0.5**6
    assert abs(istatistik.mcnemar(8, 2) - 0.109375) < 1e-6

def test_sorun_farklari_eslestirilmis_sorun_sayar():
    ref = {"s1": {"modelle_cozulebilir": ["title_kisa", "h1_yok"], "kalan_sorunlar": ["title_kisa"]}}
    kos = {"s1": {"modelle_cozulebilir": ["title_kisa", "h1_yok"], "kalan_sorunlar": []}}
    olc = {("m", "sifir", 1): ref, ("m", "bilgi", 1): kos}
    satir = [x for x in deney.sorun_farklari(olc, referans="sifir") if x["kapsam"] == "metin"][0]
    assert (satir["sorun"], satir["yalniz_kosul"], satir["yalniz_referans"]) == (2, 1, 0)
```

- [ ] **Adım 2: Testlerin başarısız olduğunu gör**

Çalıştır: `py -m pytest tests/test_ogrenme_olcum.py -k "mcnemar or sorun_farklari" -v`
Beklenen: `AttributeError` ile FAIL.

- [ ] **Adım 3: Uygula**

`mcnemar`: `n = a + b`, `p = min(1, 2 * sum(comb(n, i) for i in range(min(a, b) + 1)) / 2**n)`.

`sorun_farklari`: ortak sayfalarda, sayfanın `modelle_cozulebilir` listesindeki her kod için "çözüldü mü" (`kod not in kalan_sorunlar`) iki koşulda karşılaştırılır. Yalnızca birinde çözülen sayılır.

Referans eşleştirme kuralı `kosul_farklari` ile aynıdır (Görev 3 varyant kuralını ikisine birlikte ekler). `anlamli = "evet" if p < 0.05 else "hayir"`.

- [ ] **Adım 4: Testlerin geçtiğini gör**

Çalıştır: `py -m pytest -q`
Beklenen: tümü geçer.

- [ ] **Adım 5: Eski deneylerde sına (LM Studio gerekmez)**

Çalıştır: `py deney.py --birlestir sonuc_2026-10-28_16-40-20 --referans sifir`
Beklenen: `sonuclar/_deneyler/sonuc_2026-10-28_16-40-20/sorun_farklari.csv` oluşur. `ornek` satırında `yalniz_referans > yalniz_kosul` görünür. Sonuç `SORUNLAR_VE_COZUMLER.md`'deki "Deney ölçümü ... güçte değil" kaydına yazılır.

- [ ] **Adım 6: Commit (kullanıcı isterse)**

`git commit -m "Sorun düzeyinde McNemar karşılaştırması"`

---

### Görev 3: Deneye varyant boyutu

**Dosyalar:**
- Değiştir: `deney.py` (`VARYANTLAR`, `--varyantlar`, `deney_calistir`, `kosul_farklari`, `sorun_farklari`, `birlesik_ozet`, `kombinasyon_ozeti`, sütun listeleri)
- Değiştir: `seo_app/boru.py:34-60` (`VARSAYILAN_AYARLAR`'a üç anahtar), `seo_app/boru.py:336-339` (`llm_fixes` çağrısına aktarım)
- Test: `tests/test_deney.py`, `tests/test_ogrenme_olcum.py`

**Arayüzler:**
- Üretir:

```python
VARYANTLAR = {
    "temel": {},
    "girdi_sozlugu": {"sadakat_sozlugu": "girdi"},
    "sayisal_geri": {"geri_bildirim": "sayisal"},
    "aday3": {"aday_sayisi": 3},
    "sema": {"json_schema": True},
}
```

- Üretir: `VARSAYILAN_AYARLAR` içinde `"sadakat_sozlugu": "icerik"`, `"geri_bildirim": "kod"`, `"aday_sayisi": 1`.
- Üretir: `boru.analiz_et`, `llm_fixes`'e `sadakat_sozlugu=a["sadakat_sozlugu"], geri_bildirim=a["geri_bildirim"], aday_sayisi=a["aday_sayisi"]` anahtar argümanlarını geçirir. Bu parametreler Görev 5–7'de `llm_fixes`'e eklenir; bu görevde `llm_fixes` imzasına varsayılanlı olarak eklenip yok sayılır.
- Kombinasyon anahtarı `(model, kosul, retry, varyant)` olur.
  - Klasör adı: `temel` için bugünkü ad, diğerleri için `<model>__<kosul>__r<retry>__<varyant>`.
  - 3'lü anahtar ya da 3 parçalı klasör adı `varyant="temel"` sayılır.
- Referans kuralı (`kosul_farklari`, `sorun_farklari`):
  - `varyant == "temel"` ise referans `(model, referans_kosul, retry, "temel")`.
  - Diğer varyantlarda referans `(model, kosul, retry, "temel")`.
  - Çıktı satırlarına `varyant` sütunu eklenir. `FARK_SUTUNLARI` ve `KARSILASTIRMA_SUTUNLARI`'na `varyant` eklenir.

- [ ] **Adım 1: Başarısız testleri yaz**

```python
def test_varyant_klasoru_ve_temele_gore_fark(monkeypatch, tmp_path, sayfalar):
    # test_iki_model_iki_retry... kurulumunun aynısı
    deney.main(["--adresler", sayfalar, "--modeller", "m", "--kosullar", "sifir",
                "--retry", "1", "--varyantlar", "temel,aday3", "--bekleme", "0"])
    deney_kl = next((tmp_path / "sonuclar" / "s0.edu.tr").iterdir())
    alt = sorted(p.name for p in deney_kl.iterdir() if p.is_dir())
    assert alt == ["m__sifir__r1", "m__sifir__r1__aday3"]
    # sahte llm_fixes aldığı aday_sayisi'ni kayda yazar: varyant ayarı gerçekten aktarılmış olmalı

def test_eski_uc_parcali_klasor_temel_sayilir(tmp_path):
    # sonuc_1/m__sifir__r1/rapor.json ve sonuc_1/m__sifir__r1__aday3/rapor.json yaz
    hedef, satirlar, farklar = deney.birlesik_ozet(tmp_path, "sonuc_1", referans="sifir")
    assert {s["varyant"] for s in satirlar} == {"temel", "aday3"}
    assert [f["referans"] for f in farklar if f["varyant"] == "aday3"][0] == "sifir"

def test_gecersiz_varyant_reddedilir(...):
    # --varyantlar temel,uydurma -> SystemExit(2), "geçersiz varyant: uydurma"
```

Sahte `llm_fixes` (`_sahte_llm_fixes`), `aday_sayisi` anahtar argümanını kayda `{"aday": aday_sayisi}` olarak yazacak biçimde genişletilir.

- [ ] **Adım 2: Testlerin başarısız olduğunu gör**

Çalıştır: `py -m pytest tests/test_deney.py tests/test_ogrenme_olcum.py -v`
Beklenen: yeni testler FAIL, eski testler geçer.

- [ ] **Adım 3: Uygula**

- `deney_calistir(..., varyantlar=("temel",))`: `itertools.product(modeller, kosullar, retryler, varyantlar)`, `ayarlar = {**temel_ayarlar, **VARYANTLAR[varyant], "model": ..., "kosul": ..., "retry": ...}`.
- `--devam` aynı klasör adıyla çalışır. Böylece ikinci bir komut (`--devam ZAMAN --kosullar ornek+bilgi --varyantlar temel`) aynı deneye kombinasyon ekleyebilir.

- [ ] **Adım 4: Testlerin geçtiğini gör**

Çalıştır: `py -m pytest -q`
Beklenen: tümü geçer. Eski `test_iki_model_iki_retry_tek_komutla_kosul_sabit` değişmeden geçer.

- [ ] **Adım 5: Commit (kullanıcı isterse)**

`git commit -m "Deneye varyant boyutu"`

---

### Görev 4: Site başına çok sayfalı deney seti

**Dosyalar:**
- Değiştir: `rag_degerlendir.py:80-92` (`ic_sayfa_sec`'i genelle)
- Oluştur: `sayfa_seti.py` (CLI)
- Test: `tests/test_rag.py` (iç sayfa seçimi), yeni `tests/test_sayfa_seti.py`

**Arayüzler:**
- Üretir: `rag_degerlendir.ic_sayfalar(html: str, taban: str, adet: int) -> list[str]`. Aday listesinden eşit aralıklı `adet` adres döner; aday azsa hepsini döner.
  - `ic_sayfa_sec(html, taban)` şuna dönüşür: `(ic_sayfalar(html, taban, 1) or [None])[0]`.
  - Bugünkü "ortadaki aday" davranışı korunur: `adet=1` için indeks `len//2`.
- Üretir: `sayfa_seti.py --siteler <dosya> --sayfa N --cikti <dosya> [--bekleme 1.0]`.
  - Her site için anasayfayı alır. robots.txt izin vermiyorsa ya da durum ≥ 400 ise siteyi atlar ve yazdırır.
  - Anasayfa + `N-1` iç sayfayı satır satır yazar. Yorum satırları `#` ile başlar ve kaynağı belirtir.
  - Getirme için `canli.robots_bilgisi`, `canli.sayfa_engelli_mi`, `canli.sayfa_getir` kullanılır (`rag_degerlendir.veri_ekle` ile aynı düzen).

- [ ] **Adım 1: Başarısız testleri yaz**

```python
def test_ic_sayfalar_esit_aralikli_ve_tekil():
    html = "".join(f'<a href="/b{i}">Bölüm sayfası {i}</a>' for i in range(9))
    s = rag_degerlendir.ic_sayfalar(html, "https://ornek.edu.tr/", 3)
    assert len(s) == 3 and len(set(s)) == 3
    assert rag_degerlendir.ic_sayfa_sec(html, "https://ornek.edu.tr/") == "https://ornek.edu.tr/b4"

def test_sayfa_seti_anasayfa_ve_ic_sayfalari_yazar(monkeypatch, tmp_path):
    # sahte_canli ile iki site; biri 404
    sayfa_seti.main(["--siteler", "siteler.txt", "--sayfa", "3", "--cikti", "cikti.txt", "--bekleme", "0"])
    satirlar = [x for x in (tmp_path / "cikti.txt").read_text(encoding="utf-8").splitlines() if not x.startswith("#")]
    assert satirlar[0] == "https://s0.edu.tr" and len(satirlar) == 3
```

- [ ] **Adım 2: Testlerin başarısız olduğunu gör**

Çalıştır: `py -m pytest tests/test_rag.py tests/test_sayfa_seti.py -v`
Beklenen: FAIL.

- [ ] **Adım 3: Uygula**

- [ ] **Adım 4: Testlerin geçtiğini gör**

Çalıştır: `py -m pytest -q`
Beklenen: tümü geçer. `tests/test_rag.py`'deki mevcut `ic_sayfa_sec` testleri değişmeden geçer.

- [ ] **Adım 5: Seti üret (ağ gerekir, LM Studio gerekmez)**

Çalıştır: `py sayfa_seti.py --siteler test_setleri/dogrulama_seti.txt --sayfa 3 --cikti test_setleri/dogrulama_cok_sayfa.txt`
Beklenen: yaklaşık 100 adres. `tutulan_set.txt`'teki hiçbir site çıktıda yok. Kontrol: `grep -c` ile kesişim 0.

- [ ] **Adım 6: Commit (kullanıcı isterse)**

`git commit -m "Çok sayfalı deney seti üreticisi"`

---

### Görev 5: Uydurma retlerini sınıflandırmak ve doğrulayıcı sözlüğünü hizalama seçeneği

**Dosyalar:**
- Değiştir: `seo_app/llm.py:148-186` (`dogrula`), `seo_app/llm.py:234-335` (`llm_fixes`)
- Değiştir: `deney.py` (`kombinasyon_ozeti`'ye yeni sütun)
- Test: `tests/test_llm.py`, `tests/test_llm_akisi.py`

**Arayüzler:**
- Üretir: `llm.girdi_kokleri(veri: dict) -> set[str]`. Modele giden verinin kökleri:
  - `title`, `meta_description`, `h1`, `h2`, `h3`, `site_adi`, `metin_ozeti`,
  - her görselin `dosya_adi`, `baglam`, `mevcut_alt` alanları,
  - `ilgili_sayfa_bolumleri`.
  - `tespit_edilen_sorunlar` dahil edilmez.
- Üretir: `dogrula(f, d, sorun_kodlari, kabul_edilen, gorsel_id, ek_kokler=frozenset())`. `sayfada_olmayan_ifade` denetiminde `ek_kokler`'deki kökler bilinen sayılır.
- Üretir: `llm_fixes(..., sadakat_sozlugu="icerik", ...)`. `"girdi"` ise `ek_kokler=girdi_kokleri(veri)`, aksi halde boş küme.
- Üretir: her `sayfada_olmayan_ifade` retine (her varyantta) `"girdide_olan_kokler": list[str]`. Bu, ret nedenindeki ": " sonrası köklerden `girdi_kokleri(veri)` içinde olanlardır.
- Üretir: karşılaştırma sütunu `girdi_kaynakli_uydurma_orani`. Tüm kökleri girdide olan `sayfada_olmayan_ifade` retlerinin, tüm `sayfada_olmayan_ifade` retlerine oranı; ret yoksa `""`.

- [ ] **Adım 1: Başarısız testleri yaz**

```python
def test_girdi_kokleri_h2_ve_gorsel_baglamini_icerir():
    veri = {"title": "", "meta_description": "", "h1": [], "h2": ["Baklava Çeşitleri"], "h3": [],
            "site_adi": "", "metin_ozeti": "", "alt_metni_eksik_gorseller": [{"id": "g1", "dosya_adi": "lokum.jpg", "baglam": ""}]}
    assert {"bakla", "lokum"} <= llm.girdi_kokleri(veri)

def test_girdi_sozlugu_h2deki_kelimeyi_kabul_eder(monkeypatch):
    # sayfa: ana içerikte "baklava" yok, h2 nav içinde "Baklava Çeşitleri"; model meta önerisinde "baklava lokum" kullanır
    icerik = llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, False, retry=0)
    assert icerik["reddedilen"][0]["neden"].startswith("sayfada_olmayan_ifade")
    assert set(icerik["reddedilen"][0]["girdide_olan_kokler"]) == {"bakla", "lokum"}
    girdi = llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, False, retry=0, sadakat_sozlugu="girdi")
    assert girdi["reddedilen"] == [] and girdi["fixes"][0]["alan"] == "meta_description"

def test_kok_ayrisamayan_ret_etiketlenmez(monkeypatch):
    # bos_kalip reti: "girdide_olan_kokler" anahtarı yok
```

- [ ] **Adım 2: Testlerin başarısız olduğunu gör**

Çalıştır: `py -m pytest tests/test_llm.py tests/test_llm_akisi.py -v`
Beklenen: yeni testler FAIL.

- [ ] **Adım 3: Uygula**

- [ ] **Adım 4: Testlerin geçtiğini gör**

Çalıştır: `py -m pytest -q`
Beklenen: tümü geçer. Mevcut `test_dogrula_sayfada_olmayan_ifade` değişmeden geçer.

- [ ] **Adım 5: Commit (kullanıcı isterse)**

`git commit -m "Uydurma retlerini girdiye göre etiketle; girdi sözlüğü seçeneği"`

---

### Görev 6: Sayısal yeniden deneme geri bildirimi

**Dosyalar:**
- Değiştir: `seo_app/llm.py` (sınır sabiti, `dogrula` bunu kullanır, yeni `ret_aciklamasi`, `llm_fixes` geri bildirim mesajı)
- Test: `tests/test_llm.py`, `tests/test_llm_akisi.py`

**Arayüzler:**
- Üretir: `UZUNLUK_SINIRLARI = {"title": (30, 60), "meta_description": (70, 160), "h1": (5, 70), "img_alt": (3, 125)}`. `dogrula` sabit sayılar yerine bunu kullanır; davranış aynı kalır.
- Üretir: `ret_aciklamasi(alan: str, deger: str, neden: str) -> str`.
- Üretir: `llm_fixes(..., geri_bildirim="kod", ...)`. `"sayisal"` ise yeniden deneme mesajında `reddedilme_nedenleri` yerine `reddedilen_oneriler: [{"alan", "onceki_deger", "sorun": ret_aciklamasi(...)}]` gider. `"kod"` ise mesaj bugünküyle bayt bayt aynıdır.

- [ ] **Adım 1: Başarısız testleri yaz**

```python
def test_ret_aciklamasi_uzunluk_ve_kok():
    assert llm.ret_aciklamasi("title", "x" * 61, "title_uzunluk_61") == \
        "61 karakter; title 30-60 karakter olmalı: en az 1 karakter kısalt."
    assert llm.ret_aciklamasi("meta_description", "x" * 50, "meta_uzunluk_50") == \
        "50 karakter; meta_description 70-160 karakter olmalı: en az 20 karakter uzat."
    assert llm.ret_aciklamasi("h1", "a", "sayfada_olmayan_ifade: bakla, lokum") == \
        "Sayfa verisinde geçmeyen kelimeler kullanıldı (bakla*, lokum*); yalnızca sayfa verisindeki kavramları kullan."
    assert llm.ret_aciklamasi("h1", "a", "bos_kalip: x") == "bos_kalip: x"

def test_sayisal_geri_bildirim_onceki_degeri_gonderir(monkeypatch):
    # _cagri payload'larını yakala; ilk cevapta title 61 karakter
    llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, False, retry=1, geri_bildirim="sayisal")
    geri = json.loads(payloadlar[1]["messages"][1]["content"])
    assert geri["reddedilen_oneriler"][0]["onceki_deger"] == UZUN_61
    assert "en az 1 karakter kısalt" in geri["reddedilen_oneriler"][0]["sorun"]
    assert "reddedilme_nedenleri" not in geri

def test_kod_geri_bildirimi_degismedi(monkeypatch):
    # varsayılanla ikinci mesajda "reddedilme_nedenleri" var, "reddedilen_oneriler" yok
```

- [ ] **Adım 2: Testlerin başarısız olduğunu gör**

Çalıştır: `py -m pytest tests/test_llm.py tests/test_llm_akisi.py -v`
Beklenen: FAIL.

- [ ] **Adım 3: Uygula**

`ret_aciklamasi` uzunluk nedenlerini `(title|meta|h1|alt)_uzunluk_(\d+)` deseniyle tanır. Alan adı eşlemesi: `meta → meta_description`, `alt → img_alt`.

- [ ] **Adım 4: Testlerin geçtiğini gör**

Çalıştır: `py -m pytest -q`
Beklenen: tümü geçer.

- [ ] **Adım 5: Commit (kullanıcı isterse)**

`git commit -m "Sayısal yeniden deneme geri bildirimi seçeneği"`

---

### Görev 7: Çoklu aday üretip doğrulayıcıyla seçmek

**Dosyalar:**
- Değiştir: `seo_app/llm.py:268-310` (deneme döngüsü)
- Test: `tests/test_llm_akisi.py`

**Arayüzler:**
- Üretir: `llm_fixes(..., aday_sayisi=1, aday_sicakligi=0.7, ...)`.
  - Yalnızca ilk denemede `aday_sayisi` kez `_cagri` yapılır. Birinci aday `temperature=0`, diğerleri `aday_sicakligi` ile üretilir.
  - Adayların önerileri sırayla doğrulanır. İlk geçerli öneri alanı kapatır.
  - Sonraki adaylarda kapanmış alana gelen öneri `yok_sayilan`'a eklenir.
  - Her çağrı `denemeler`'e `"aday": j` (1'den başlar) ile ayrı satır olarak yazılır.
  - Yeniden deneme (deneme ≥ 2) tek çağrıdır ve `temperature=0` ile yapılır.
  - `aday_sayisi=1` iken davranış bugünküyle aynıdır.

- [ ] **Adım 1: Başarısız testleri yaz**

```python
def test_uc_aday_ilk_gecerli_title_secilir(monkeypatch):
    uzun = {"alan": "title", "hedef": "", "yeni_deger": UZUN_TITLE, "gerekce": ""}
    iyi = {"alan": "title", "hedef": "", "yeni_deger": "Bilgisayar Muhendisligi Bolumu | Duzce", "gerekce": ""}
    cevaplar = iter([_cevap([uzun]), _cevap([iyi]), _cevap([dict(iyi)])])
    sicakliklar = []
    monkeypatch.setattr(llm, "_cagri", lambda u, p, *a, **k: (sicakliklar.append(p["temperature"]), next(cevaplar))[1])
    s = llm.llm_fixes(d, sorunlar, "m", "t", "http://x", 3000, 60, False, retry=0, aday_sayisi=3)
    assert [f["yeni_deger"] for f in s["fixes"] if f["alan"] == "title"] == [iyi["yeni_deger"]]
    assert len(s["reddedilen"]) == 1 and len(s["yok_sayilan"]) == 1
    assert sicakliklar == [0, 0.7, 0.7] and [x["aday"] for x in s["denemeler"]] == [1, 2, 3]
```

`d` ve `sorunlar`, yalnızca `title_kisa` sorunu olan bir sayfadan gelir (`html_yap`).

- [ ] **Adım 2: Testin başarısız olduğunu gör**

Çalıştır: `py -m pytest tests/test_llm_akisi.py -k uc_aday -v`
Beklenen: FAIL.

- [ ] **Adım 3: Uygula**

- [ ] **Adım 4: Testlerin geçtiğini gör**

Çalıştır: `py -m pytest -q`
Beklenen: tümü geçer. `test_yeniden_denemedeki_tekrarlar_ret_sayilmaz` değişmeden geçer.

- [ ] **Adım 5: Commit (kullanıcı isterse)**

`git commit -m "Çoklu aday üretimi seçeneği"`

---

### Görev 8: Alan ve uzunluk kısıtlı JSON şeması

**Dosyalar:**
- Değiştir: `seo_app/llm.py:16-28` (`SCHEMA` yerine fonksiyon), `seo_app/llm.py:271-274` (payload)
- Test: `tests/test_llm.py`, `tests/test_llm_akisi.py`

**Arayüzler:**
- Tüketir: Görev 6'daki `UZUNLUK_SINIRLARI`.
- Üretir: `sema_olustur(alanlar: list[str]) -> dict`.
  - `fixes.items` her alan için bir nesne içeren `anyOf` olur: `alan` → `{"const": a}`, `yeni_deger` → `{"type": "string", "minLength": lo, "maxLength": hi}`.
  - `hedef`, `gerekce`, `kaynaklar` bugünkü gibi kalır.
  - `alanlar`, sorunu olan alanlardır: `[a for a in IZINLI_ALANLAR if any(k in kodlar for k in ALAN_SORUN[a])]`. Böylece sorunsuz alana öneri şema düzeyinde engellenir (`sorun_yok_gereksiz_degisiklik`).
- Payload `"strict": True` olur (boolean).

- [ ] **Adım 1: Başarısız testleri yaz**

```python
def test_sema_yalnizca_sorunlu_alanlar_ve_uzunluk():
    s = llm.sema_olustur(["title"])
    oge = s["properties"]["fixes"]["items"]["anyOf"]
    assert len(oge) == 1 and oge[0]["properties"]["alan"] == {"const": "title"}
    assert oge[0]["properties"]["yeni_deger"]["maxLength"] == 60

def test_sema_payloadi_strict_boolean(monkeypatch):
    # use_schema=True ile _cagri payload'ı yakalanır
    assert p["response_format"]["json_schema"]["strict"] is True
```

- [ ] **Adım 2: Testlerin başarısız olduğunu gör**

Çalıştır: `py -m pytest tests/test_llm.py tests/test_llm_akisi.py -k sema -v`
Beklenen: FAIL.

- [ ] **Adım 3: Uygula**

- [ ] **Adım 4: Testlerin geçtiğini gör**

Çalıştır: `py -m pytest -q`
Beklenen: tümü geçer.

- [ ] **Adım 5: LM Studio desteğini elle sına (LM Studio açık olmalı)**

Test sunucusu açıkken (`handover.md` §5) model sorunu olan üç test sitesi sayfasını bir dosyaya yaz: `<scratchpad>/sema_sina.txt`.

Çalıştır: `py deney.py --adresler <scratchpad>/sema_sina.txt --modeller qwen/qwen3.5-9b --kosullar sifir --retry 0 --varyantlar temel,sema`

Beklenen: `__sema` klasöründeki `rapor.json` dosyalarında `reddedilen` içinde `title_uzunluk_*`, `meta_uzunluk_*` ve `sorun_yok_gereksiz_degisiklik` yok, `json_gecerli` true.

LM Studio şemayı uygulamıyorsa sonuç `SORUNLAR_VE_COZUMLER.md`'ye yazılır ve Görev 9'da `sema` varyantı çalıştırılmaz.

- [ ] **Adım 6: Commit (kullanıcı isterse)**

`git commit -m "Alan ve uzunluk kısıtlı JSON şeması"`

---

### Görev 9: Eşleştirilmiş deney ve varsayılan kararı (LM Studio, uzun süre)

**Dosyalar:**
- Değiştir: `seo_app/boru.py` (`VARSAYILAN_AYARLAR`, yalnızca karar adımında)
- Değiştir: `SORUNLAR_VE_COZUMLER.md`, `handover.md` §7–§9

**Arayüzler:**
- Tüketir: Görev 1–8'in tümü.

- [ ] **Adım 1: Deneyi başlat (arka planda, kullanıcıya süre ve durdurma yolu söylenerek)**

```bash
py deney.py --adresler test_setleri/dogrulama_cok_sayfa.txt --modeller qwen/qwen3.5-9b --embed-model text-embedding-qwen3-embedding-0.6b --kosullar sifir --retry 1 --varyantlar temel,girdi_sozlugu,sayisal_geri,aday3,sema
```

Süre tahmini: ~100 sayfa × (1+1+1+3+1) çağrı birimi × ~100 sn ≈ 20 saat. Durdurulursa aynı komut `--devam <ZAMAN>` ile sürer. Görev 8 Adım 5 başarısızsa `sema` listeden çıkarılır.

- [ ] **Adım 2: RAG koşulunu aynı deneye ekle**

```bash
py deney.py --adresler test_setleri/dogrulama_cok_sayfa.txt --modeller qwen/qwen3.5-9b --embed-model text-embedding-qwen3-embedding-0.6b --kosullar ornek+bilgi --retry 1 --varyantlar temel --devam <ZAMAN>
```

- [ ] **Adım 3: Birleştir**

Çalıştır: `py deney.py --birlestir <ZAMAN> --referans sifir`
Beklenen: `sonuclar/_deneyler/<ZAMAN>/` altında `karsilastirma.csv`, `kosul_farklari.csv`, `sorun_farklari.csv`.

- [ ] **Adım 4: Karar kurallarını uygula**

Kararlar `sorun_farklari.csv`, `kapsam=metin` satırlarına göre verilir.

| Varyant | Varsayılan olur, eğer |
|---|---|
| `sayisal_geri` | `yalniz_kosul > yalniz_referans` ve `p < 0.05`. Maliyeti yok; p ≥ 0.05 ama `yalniz_referans == 0` ise de alınır. |
| `aday3` | `p < 0.05` ve `ort_model_suresi_sn` artışı kullanıcıca kabul edilir. |
| `sema` | `p < 0.05` ya da `title/meta uzunluk + gereksiz` retleri sıfıra iner ve çözüm düşmez. |
| `girdi_sozlugu` | `girdi_kaynakli_uydurma_orani ≥ 0.30` (temel varyantta) ve `p < 0.05`. Ayrıca bu varyantta kabul edilen önerilerden rastgele 20 tanesi elle okunur ve gerçek uydurma 2'yi geçmez. |
| RAG (`ornek+bilgi` ↔ `sifir`, `temel`) | `ornek+bilgi`, sifirden anlamlı iyi değilse varsayılan koşul `sifir` olur. Bilgi tabanı rapordaki açıklama için kalır. Bu, handover §9'daki "sabit `ornek+bilgi`" kararını değiştirir; kullanıcı onayı gerekir. |

- [ ] **Adım 5: Varsayılanları güncelle ve testleri koş**

Kabul edilen varyantların ayarları `VARSAYILAN_AYARLAR`'a yazılır. Varsayılanı test eden testler güncellenir.

Çalıştır: `py -m pytest -q`
Beklenen: tümü geçer.

- [ ] **Adım 6: Belgele**

`SORUNLAR_VE_COZUMLER.md`'deki beş 16 Kasım kaydının "Durum" satırları sonuçla güncellenir. `handover.md` §7 (son değişiklikler) ve §9 (kararlar) güncellenir. `graphify update .` çalıştırılır.

- [ ] **Adım 7: Commit (kullanıcı isterse)**

`git commit -m "Deney sonucuna göre varsayılan üretim ayarları"`

---

## Bu planın dışında kalan (ayrı iş)

- **İnsan etiketi toplama** (handover §11 madde 2: `etiketle.py`, iki etiketçi, κ ≥ 0,6). Bu, kodlama değil süreç işidir.
- **İnce ayar (LoRA/SFT/DPO):** en az birkaç yüz insan etiketli metin önerisi oluşmadan başlanmaz. Bugün 75 tekil metin (adres, alan) çifti var, insan etiketi yok.
- **`ALT_LIMIT` sınırını kaldırmak ya da toplu (çok çağrılı) görsel önerisi:** Görev 1 ölçümü ayırdıktan sonra ayrı karar.
