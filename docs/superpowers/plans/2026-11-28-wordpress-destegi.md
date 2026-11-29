# WordPress desteği — uygulama planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Yönetici modunun bir WordPress sitesini REST API üzerinden, mevcut onay/yedek/geri alma akışıyla düzeltebilmesi ve taramanın WP'ye özgü sorunları raporlaması.

**Architecture:** `WordPressAdaptoru` her WP alanını sanal bir yol olarak sunar (`wp/pages/12/title`). `duzeltme.uygula` / `kararlari_coz` değişmeden çalışır. Ayrı bir planlayıcı (`wp_plan.py`) bulguları bu alanlara eşler. Tarama denetimleri `wp_denetim.py`'de, `canli.canli_denetim`'den çağrılır.

**Tech Stack:** Python 3.12, requests (var olan), pytest, pywebview + Flask masaüstü. Yeni bağımlılık yok.

**Spec:** `docs/superpowers/specs/2026-11-28-wordpress-destegi-design.md`

## Global Constraints

- Yeni dış bağımlılık eklenmez.
- `oto_uygula` varsayılanı False kalır; onaylı aşamada güven eşiği onay yerine geçmez; `toplu_onaylanabilir_mi` değişmez.
- Uygulama parolası yalnızca `SEO_WP_PAROLA` ortam değişkeninden okunur; `tanim()`, `degisiklikler.json`, `son_uygulama.json`, `manifest.json`, `uygulama_gunlugu.jsonl`, masaüstü ayar dosyası ve süreç argümanlarında geçmez.
- http yalnızca `localhost`, `127.0.0.1`, `*.localhost`, `*.test`, `*.local` ana makinelerinde kabul edilir.
- Yalnızca `status == "publish"` olan yazı/sayfa hedeflenir.
- Geri alma WP'ye DELETE göndermez, hiçbir şey silmez.
- Etkin yoklamalar (`/?author=1`, `/wp-json/wp/v2/users`, `/xmlrpc.php`) yalnızca yönetici modunda.
- Kod/yorum dili mevcut stille aynı: ASCII Türkçe tanımlayıcılar, kullanıcı metinleri Türkçe karakterli.
- Her görev sonunda `py -m pytest -q` yeşil (başlangıç: 395 geçti, 1 atlandı). Commit yalnızca kullanıcı isteyince; görevlerin "commit" adımları kullanıcı izni olmadan atlanır.

## Review Focus

1. WP kayıtta içeriği değiştirince (kses/normalize) yazının geri kalanının sessizce budanması → yazma geri alınır, öneri `basarisiz` (Görev 2 testi `test_kayit_farki_geri_alinir`).
2. Uygulamadan sonra WP panelinden elle düzenlenen alanı geri almanın ezmesi → alan atlanır (Görev 3 `test_geri_al_sonraki_duzenlemeyi_ezmez`).
3. 401/403/ağ hatası yarım aşamada → hata öneriye yazılır, diğer alanlar devam eder (Görev 2 `test_yetki_hatasi_wordpress_hatasi`, Görev 5 `test_yetkisiz_yazma_basarisiz_kaydedilir`).
4. Taranan URL'nin WP nesnesine eşlenememesi (arşiv, kategori, ana sayfa = yazı listesi) → `atla`, çökme yok (Görev 5 `test_eslenemeyen_sayfa_atlanir`).
5. Parolanın bir hata mesajına/günlüğe düşmesi (ör. `requests` istisnasında URL'de kimlik) → kimlik URL'ye değil `Session.auth`'a konur; test tüm çıktı dosyalarında parolayı arar (Görev 5 `test_parola_hicbir_dosyada_yok`).

---

### Task 1: WP tarama denetimleri

**Files:**
- Create: `seo_app/wp_denetim.py`
- Modify: `seo_app/canli.py` (`sitemap_bilgisi` aday listesi, `canli_denetim` imzası ve çağrı), `seo_app/boru.py` (varsayılan ayar `wp_etkin_yoklama: False`, `canli_denetim` çağrılarına geçir), `seo_app/kurallar.py` (`ACIKLAMA`, `DUZELTME`, kod tablosu ~L800)
- Test: `tests/test_wp_denetim.py`

**Interfaces:**
- Produces: `wp_izleri(html: str) -> dict` → `{"wordpress": bool, "surum": str|None, "yoast": bool, "rankmath": bool}`
- Produces: `wp_denetimi(html: str, site_koku: str, etkin: bool = False, al=None) -> list[tuple[str, str, str]]` → `(kod, ciddiyet, ayrinti)`; `al(url, yonlendir: bool) -> (durum_kodu, son_url, metin)` enjekte edilebilir (varsayılan `canli._al` üzerine ince sarmalayıcı); sonuç `canli._onbellek[("wp", site_koku, etkin)]`'de önbelleklenir.
- Produces: `canli.canli_denetim(getirme, zaman_asimi=..., wp_yoklama=False)`

Sorun kodları (hepsi `elle`, katman `site`; tabloda `("guvenlik"|"teknik", "wordpress", ciddiyet, "site")`):

| Kod | Ciddiyet | Koşul |
|---|---|---|
| `wp_surum_gorunuyor` | dusuk | generator meta `WordPress \d` |
| `wp_seo_eklentisi_yok` | dusuk | WP var, Yoast/RankMath izi yok |
| `wp_seo_eklentisi_cakisiyor` | orta | ikisinin de izi var |
| `wp_kullanici_adi_gorunuyor` | orta | etkin: `/?author=1` (yönlendirmesiz) 30x → `Location` `/author/<ad>/`, ya da `/wp-json/wp/v2/users` 200 ve boş olmayan JSON listesi |
| `wp_xmlrpc_acik` | orta | etkin: `/xmlrpc.php` GET 405 ya da gövdede `XML-RPC server accepts POST requests only` |

İz tespiti: WP = generator `WordPress` ya da `/wp-content/` / `/wp-includes/` ya da `rel="https://api.w.org/"`. Yoast = `<!-- This site is optimized with the Yoast SEO` ya da `yoast-schema-graph`. RankMath = `<!-- Search Engine Optimization by Rank Math` ya da `rank-math-schema`.

- [ ] **Step 1: Failing testler** (`tests/test_wp_denetim.py`)

```python
def test_izler_wp_yoast(): assert wp_izleri(HTML_WP_YOAST) == {"wordpress": True, "surum": "6.4.2", "yoast": True, "rankmath": False}
def test_wp_degilse_bulgu_yok(): assert wp_denetimi("<html><head></head></html>", "https://a.test") == []
def test_surum_ve_eklenti_yok(): kodlar == {"wp_surum_gorunuyor", "wp_seo_eklentisi_yok"}
def test_iki_eklenti_cakisiyor(): "wp_seo_eklentisi_cakisiyor" in kodlar
def test_etkin_kapaliyken_istek_yok(): sahte al çağrılmaz (çağrı listesi boş) ve kullanıcı/xmlrpc kodları yok
def test_author_yonlendirmesi(): al("/?author=1") -> (301, "https://a.test/author/admin/", "") => "wp_kullanici_adi_gorunuyor", ayrinti içinde "admin"
def test_users_listesi(): al(".../wp-json/wp/v2/users") -> (200, ..., '[{"slug":"admin"}]') => kod var
def test_users_401_bulgu_degil(): (401, ..., "") ve author 404 => kod yok
def test_xmlrpc_405(): => "wp_xmlrpc_acik"
def test_sitemap_adaylari_wp(): robots'ta sitemap yokken WP sitesinde adaylar == [kok+"/sitemap.xml", kok+"/sitemap_index.xml", kok+"/wp-sitemap.xml"]
def test_kodlarin_aciklamasi_var(): her yeni kod ACIKLAMA, DUZELTME ve kategoriler.kategori(kod) == "elle"
def test_canli_denetim_wp_bulgusu_site_katmaninda(): canli_denetim(getirme_wp, wp_yoklama=False) sorunlarında {"sorun": "wp_surum_gorunuyor", "katman": "site"}
```

- [ ] **Step 2:** `py -m pytest tests/test_wp_denetim.py -q` → FAIL (modül yok)
- [ ] **Step 3:** `wp_denetim.py`'yi yaz; `canli_denetim` sonunda `for kod, c, a in wp_denetimi(getirme.get("html") or "", site_koku, wp_yoklama): add(kod, c, a)`. `sitemap_bilgisi(site_koku, robots, zaman_asimi, wp=False)`: `wp` True ve robots'ta sitemap yoksa adaylara `sitemap_index.xml`, `wp-sitemap.xml` eklenir; ilk açılan geçerli olunca durur (mevcut döngü). `canli_denetim` `wp=wp_izleri(html)["wordpress"]` geçirir.
- [ ] **Step 4:** `py -m pytest -q` → hepsi yeşil (mevcut 395 + yeni)
- [ ] **Step 5: Commit** (yalnızca kullanıcı isteyince)

### Task 2: `WordPressAdaptoru` — okuma, yazma, alan yazılabilirliği

**Files:**
- Create: `seo_app/wordpress.py`, `tests/wp_sahte.py` (sahte REST sunucusu)
- Modify: `seo_app/yazma.py` (`ADAPTORLER["wordpress"]`, döngüsel içe aktarmayı önlemek için tembel kayıt ya da `wordpress.py` `yazma`'dan miras alır ve `yazma.py` sonunda içe aktarılır)
- Test: `tests/test_wordpress_adaptor.py`

**Interfaces:**
- Produces: `class WordPressHatasi(OSError)`
- Produces: `class WordPressAdaptoru(SiteAdaptoru)`; `tur = "wordpress"`
  - `__init__(self, site_url: str, kullanici: str, parola: str, alanlar=(), oturum=None)`; adres kuralı Global Constraints; ihlalde `YolGuvenligiHatasi`.
  - `tanim() -> {"tur": "wordpress", "site": site_url_sonu_slashsiz, "kullanici": kullanici}`
  - `oku(yol) -> bytes`, `yaz(yol, veri) -> bytes` (geri okunan gerçek bayt), `var_mi`, `listele() -> sorted(alanlar ∪ okunanlar)`
  - `alan_yazilabilir_mi(yol) -> bool` (çekirdek `title`/`content.html` → True; `meta/<k>` → yazının `meta` nesnesinde `k` anahtarı varsa)
  - `nesne(tur, kimlik) -> dict` (context=edit JSON, önbellekli)
  - `icerik_yazabilir_mi() -> bool` (`/wp/v2/users/me?context=edit` → `capabilities.unfiltered_html`)
  - `sayfa_bul(url: str, html: str) -> tuple[str, int] | None`
  - `seo_alanlari(tur, kimlik) -> dict` → `{"title": "meta/_yoast_wpseo_title" | "meta/rank_math_title" | None, "meta_description": ... }`
- Yol biçimi: `wp/(posts|pages)/<int>/(title|content.html|meta/<anahtar>)`; başka biçim `YolGuvenligiHatasi`.
- `tests/wp_sahte.py`: `class SahteWP` — `nesneler: {(tur, id): dict}`, `istekler: list[(metot, url, params|json)]`, `normalize: Callable[[alan, str], str] | None`, `yetki: int = 200`, `unfiltered_html: bool = True`; `get(url, params=None, timeout=None, allow_redirects=True)` ve `post(url, json=None, timeout=None)` `requests.Response` benzeri nesne döndürür (`status_code`, `json()`, `text`, `url`, `headers`, `raise_for_status()`); `auth` niteliği taşır.

Uç noktalar: `GET {site}/wp-json/wp/v2/{tur}/{id}?context=edit`, `POST {site}/wp-json/wp/v2/{tur}/{id}` gövde `{"title": v}` | `{"content": v}` | `{"meta": {k: v}}`; `GET {site}/wp-json/wp/v2/{tur}?slug=<s>&context=edit&status=publish`.

`sayfa_bul`: önce HTML'de `<link rel="alternate" type="application/json" href=".../wp/v2/(posts|pages)/(\d+)">`; yoksa URL'nin son yol parçası slug olarak `pages` sonra `posts` aranır, dönen `link` `url_anahtari` ile URL'ye eşitse kabul. Bulunan nesne `status != "publish"` ise None.

`yaz` sırası: önce şimdiki değeri oku → POST → geri oku → gönderilenle eşit değilse eski değeri POST ile geri yaz ve `WordPressHatasi("WordPress içeriği kaydederken değiştirdi; değişiklik geri alındı")`. HTTP ≥ 400 → `WordPressHatasi` (mesajda durum kodu ve WP `message`; parola yok).

- [ ] **Step 1: Failing testler**

```python
def test_tanimda_parola_yok(): "parola" not in json.dumps(a.tanim()) and PAROLA not in json.dumps(a.tanim())
def test_http_yerel_disi_reddedilir(): pytest.raises(YolGuvenligiHatasi, WordPressAdaptoru, "http://ornek.com", "u", "p")
def test_http_yerel_kabul(): WordPressAdaptoru("http://site.test", "u", "p", oturum=SahteWP())
def test_oku_title_raw(): a.oku("wp/pages/12/title") == "Hakkımızda".encode()
def test_gecersiz_yol(): pytest.raises(YolGuvenligiHatasi, a.oku, "wp/../x")
def test_yaz_title_dogru_istek(): son POST == ("POST", ".../wp/v2/pages/12", {"title": "Yeni"}) ve dönüş b"Yeni"
def test_yaz_meta(): POST gövdesi {"meta": {"_yoast_wpseo_metadesc": "..."}}
def test_kayit_farki_geri_alinir(): sahte.normalize budar → WordPressHatasi; son POST eski değeri yazar; nesnenin değeri eskisiyle aynı
def test_yetki_hatasi_wordpress_hatasi(): yetki=401 → WordPressHatasi ve str(e) içinde PAROLA yok
def test_meta_yazilabilirlik(): meta'da anahtar yoksa alan_yazilabilir_mi False
def test_seo_alanlari_yoast_ve_rankmath()
def test_sayfa_bul_alternate_link(); test_sayfa_bul_slug_ve_link_eslesmesi(); test_sayfa_bul_taslak_none()
def test_icerik_yazabilir_mi_unfiltered_html()
def test_listele_alanlar_ve_okunanlar()
```

- [ ] **Step 2:** `py -m pytest tests/test_wordpress_adaptor.py -q` → FAIL
- [ ] **Step 3:** uygula; kimlik `oturum.auth = (kullanici, parola)`, istek zaman aşımı 20 sn.
- [ ] **Step 4:** `py -m pytest -q` → yeşil
- [ ] **Step 5: Commit** (kullanıcı isteyince)

### Task 3: Yedek, geri alma ve `uygula`'nın gerçek bayt kullanması

**Files:**
- Modify: `seo_app/wordpress.py` (`yedekle`, `geri_al`), `seo_app/duzeltme.py:1874-1889` (`yaz` dönüşü), `seo_app/yazma.py` (`SiteAdaptoru.geri_al(self, yedek_klasor, son_yazilan=None)` imzası; yerel adaptör parametreyi kabul eder ve yok sayar)
- Test: `tests/test_wordpress_adaptor.py`, `tests/test_yonetici_modu.py` (yerel davranış değişmedi testi)

**Interfaces:**
- Produces: `WordPressAdaptoru.yedekle(hedef_klasor) -> dict` (`hedef/dosyalar/<yol>` + `manifest.json` `{"adaptor": tanim(), "zaman", "dosyalar": {yol: sha256}}`; klasör zaten varsa `FileExistsError` — yerel ile aynı)
- Produces: `WordPressAdaptoru.geri_al(yedek_klasor, son_yazilan: dict | None = None) -> {"eslesiyor": bool, "dosya_sayisi": int, "geri_yazilan": int, "silinen": [], "atlanan": [{"yol", "neden"}]}` — şimdiki hash `son_yazilan[yol]`'dan (araç son yazdığı) ve manifest'ten farklıysa alan atlanır; geri yazmada `yaz`'ın kayıt farkı hatası `atlanan`'a "UYUMSUZ" nedeniyle düşer; `eslesiyor` = atlanan yok ve manifest anahtarlarında hash eşit.
- `duzeltme.uygula`: `yazilan = adaptor.yaz(dosya, yeni)`; `gercek = yazilan if isinstance(yazilan, bytes) else yeni`; `guncel`, `dosyalar[...]["sonra"]`, günlük `sonra` = `ozet_hash(gercek)`.
- `yonetici.geri_al` `adaptor.geri_al(bilgi["yedek"], plan.get("dosya_guncel"))` çağırır (plan okunabiliyorsa).

- [ ] **Step 1: Failing testler**

```python
def test_yedek_duzeni(): yedek/dosyalar/wp/pages/12/title var; manifest["adaptor"] == a.tanim()
def test_geri_al_alanlari_geri_yazar(): değişen alan eski değerine döner, eslesiyor True, sahte.istekler'de "DELETE" yok
def test_geri_al_sonraki_duzenlemeyi_ezmez(): araç yazdıktan sonra sahte nesne elle değişir → atlanan[0]["yol"] == "wp/pages/12/title", eslesiyor False, değer elle yazılan
def test_baska_siteye_ait_yedek_reddedilir(): YolGuvenligiHatasi
def test_uygula_gercek_bayti_kaydeder(): yaz farklı bayt döndüren sahte adaptörle plan["dosya_guncel"][d] == ozet_hash(gercek)
def test_yerel_geri_al_son_yazilan_yok_sayilir(): mevcut yerel geri alma testi son_yazilan ile de geçer
```

- [ ] **Step 2:** ilgili testler FAIL
- [ ] **Step 3:** uygula
- [ ] **Step 4:** `py -m pytest -q` → yeşil
- [ ] **Step 5: Commit** (kullanıcı isteyince)

### Task 4: Adaptör seçimi ve kimlik bilgisi (`yonetici.py`)

**Files:**
- Modify: `seo_app/yonetici.py` (`hedef_dogrula`, `asama_uygula` L245, `geri_al` L339, `tara_ve_planla` imzası)
- Test: `tests/test_yonetici_wp.py`

**Interfaces:**
- Produces: `hedef_dogrula(kok, temel_url, sonuc_kok=None, wp: dict | None = None, alanlar=(), oturum=None) -> (adaptor, temel_url)`. `wp = {"site": str, "kullanici": str}` verilirse WP yolu: parola `os.environ.get("SEO_WP_PAROLA")`, yoksa `YoneticiHatasi("WordPress uygulama parolası verilmedi (SEO_WP_PAROLA).")`; `temel_url`'nin ana makinesi `wp["site"]`'ınkiyle aynı olmalı. `kok` WP'de yok sayılır.
- Produces: `adaptor_kur(tanim: dict, temel_url, sonuc_kok, alanlar=(), oturum=None) -> (adaptor, temel_url)` — `tanim["tur"]`'a göre `hedef_dogrula`'yı yerel (`kok=tanim["kok"]`) ya da WP (`wp={"site": tanim["site"], "kullanici": tanim["kullanici"]}`) için çağırır. `asama_uygula` ve `geri_al` bunu kullanır; WP'de `alanlar = plan["dosya_hashleri"].keys()`.
- Produces: `tara_ve_planla(..., wp=None, oturum=None)`; `ayarlar` içine `wp_etkin_yoklama = True` (yönetici modunda her zaman; yerel sitede WP izi yoksa etkisiz).
- Testlerde `oturum` enjeksiyonu: `yonetici.WP_OTURUMU` modül değişkeni yok; fonksiyon parametresi kullanılır, `asama_uygula`/`geri_al`/`uygula_ve_dogrula` `oturum=None` parametresini iletir.

- [ ] **Step 1: Failing testler**

```python
def test_parola_yoksa_hata(monkeypatch): delenv("SEO_WP_PAROLA") → YoneticiHatasi
def test_wp_hedefi_adaptor_kurar(monkeypatch): setenv; adaptor.tur == "wordpress"
def test_farkli_ana_makine_reddedilir()
def test_adaptor_kur_yerel_ayni(): tanim {"tur": "yerel", "kok": ...} → YerelDosyaAdaptoru
```

- [ ] **Step 2–4:** FAIL → uygula → `py -m pytest -q` yeşil
- [ ] **Step 5: Commit** (kullanıcı isteyince)

### Task 5: WP planlayıcı ve uçtan uca onay akışı

**Files:**
- Create: `seo_app/wp_plan.py`
- Modify: `seo_app/yonetici.py` (`tara_ve_planla`: `adaptor.tur == "wordpress"` ise `wp_plan.plan_uret`), `seo_app/kurallar.py`/`kategoriler.py` (`wp_seo_alanlari_rest_kapali` kodu: `elle`, ACIKLAMA/DUZELTME)
- Test: `tests/test_wp_plan.py`

**Interfaces:**
- Consumes: Görev 2–4 arayüzleri; `duzeltme.Plan`, `Plan.ekle`, `Plan.atla`, `duzeltme._model_metni`, `duzeltme.Sayfa`, `duzeltme._elle_ekle`, `duzeltme.TITLE_KODLARI`, `META_KODLARI`, `H1_KODLARI`, `duzeltme.anlamsiz_alt_mi`.
- Produces: `plan_uret(kayitlar, tarama_bulgulari, adaptor, temel_url, dil="tr", yz=None, gunluk=None, oturum=None, esik=None) -> dict` — `duzeltme.plan_uret` ile aynı anahtarlar.

Davranış:
- Her kayıt için render HTML `Plan.oturum.get(url)` ile alınır (`Cache-Control: no-cache`); `Sayfa(dosya=<sanal title yolu>, metin=html, url, kayit)` model bağlamı içindir; `p.metin()` önbelleğine sanal yolların gerçek alan değeri `adaptor.oku` ile yazılır (`Plan.ekle` konumları alan metnine göre hesaplar).
- Eşleme tasarımın §5 tablosu. Skaler alan: `p.ekle(kod, yol, [(0, len(eski), deger)], eski or "(yok)", deger, gerekce, "model", url=url, duzenleme={"parca": 0, "onek": "", "sonek": "", "kacis": "duz", "alan": <alan>, "dogrulama": {...}, "deger": deger}, ...)`.
- H1 → `title` alanı: `risk="yuksek"`, `etki="SEO eklentisi yoksa sayfanın <title>'ı da değişir; menü ve breadcrumb metinleri etkilenebilir."`
- SEO şablonu: mevcut değer boş ya da `%%\w+%%` / `%\w+%` içeriyorsa eklenen değişikliğe `d["zorunlu_onay"] = "sayfa SEO şablonundan kopar; tek tek onaylanmalı"`.
- SEO alanı yazılabilir değilse title/meta kodları `_elle_ekle` + bir kez `p.ek_bulgular.append({"sorun": "wp_seo_alanlari_rest_kapali", "url": temel_url})`.
- Alt metni: `adaptor.icerik_yazabilir_mi()` False → `atla(kod, url, "kullanıcının unfiltered_html yetkisi yok; içerik yazılmaz")`. Görsel ham içerikte `src` (sorgusuz yol, `-\d+x\d+` boyut eki yok sayılarak) ile bulunursa `alt` parçası `kacis="nitelik"` ile (bugünkü `yz_alt` ile aynı parça kurma); bulunmazsa `atla(..., "görsel tema ya da eklenti tarafından basılıyor")`.
- `h1_yok` ve diğer `kural`/`yz` kodları (ör. charset, OG, canonical, JSON-LD): `_elle_ekle`; elle kaydının `duzeltme` metninin başına "WordPress: tema ya da SEO eklentisi ayarından düzeltin. " eklenir (test: `test_head_bulgusu_wp_talimatiyla_elle`). `elle` kodları da `_elle_ekle`.
- Eşlenemeyen sayfa: sayfa bulguları `atla(..., "WordPress yazısına ya da sayfasına eşlenemedi")`.

- [ ] **Step 1: Failing testler** (sahte model `tests/conftest.py` `sahte_model` deseni ya da `yz` yerine `.iste` döndüren sahte istemci; sahte WP Görev 2)

```python
def test_onaysiz_post_yok(): tara_ve_planla(... wp=..., oturum=sahte) sonrası sahte.istekler'de POST yok
def test_oto_uygula_varsayilan_kapali(): plan["oto_uygula"] is False ve hiçbir d["onay_turu"] == "otomatik"
def test_onayli_meta_yazilir(): kararlar {"kararlar": {id: {"karar": "onay"}}} → uygula_ve_dogrula(..., tekrar_tara=False) → POST {"meta": {"_yoast_wpseo_metadesc": deger}}
def test_toplu_onay_yuksek_risk_h1i_kapsamaz(): {"kararlar": {h1_id: {"karar": "onay", "toplu": True}}} → durum "onay_bekliyor", POST yok
def test_sablon_degeri_zorunlu_onay(): mevcut "%%title%% %%sep%% %%sitename%%" → d["zorunlu_onay"] dolu ve toplu onayla yazılmaz
def test_seo_alani_kapaliysa_elle(): meta'da anahtar yok → plan["elle"]'de title kodu, plan["ek_bulgular"]'da "wp_seo_alanlari_rest_kapali"
def test_alt_metni_icerige_yazilir(): content.raw '<img src="/wp-content/uploads/a-300x200.jpg">' → onay → POST content alt="..." içerir
def test_unfiltered_html_yoksa_alt_atlanir()
def test_eslenemeyen_sayfa_atlanir(): kategori arşivi URL'si → plan["atlanan"]'da neden "eşlenemedi"
def test_yetkisiz_yazma_basarisiz_kaydedilir(): POST 403 → d["durum"] == "basarisiz", uygulama_gunlugu.jsonl kaydı var
def test_geri_al_uctan_uca(): onay → uygula → yonetici.geri_al → alan eski değer, plan durumları "geri_alindi"
def test_parola_hicbir_dosyada_yok(): sonuç klasöründeki tüm dosyalarda PAROLA geçmez
```

- [ ] **Step 2:** FAIL
- [ ] **Step 3:** uygula
- [ ] **Step 4:** `py -m pytest -q` → yeşil
- [ ] **Step 5: Commit** (kullanıcı isteyince)

### Task 6: CLI argümanları ve önbelleksiz yeniden tarama

**Files:**
- Modify: `yonet.py` (`tara` alt komutu: `--wp-site`, `--wp-kullanici`; `--kok` artık `--wp-site` yoksa zorunlu — elle denetim, argparse `required` kalkar), `seo_app/canli.py` (`sayfa_getir(..., onbelleksiz=False)` → `Cache-Control: no-cache`, `Pragma: no-cache` başlıkları), `seo_app/boru.py` (ayar `onbelleksiz: False` → `sayfa_getir`'e), `seo_app/yonetici.py` (`_tekrar_tara` ayarlara `onbelleksiz: True`; WP hedefinde rapora "sayfa önbelleği varsa sonuçlar gecikebilir" notu `plan["notlar"]`)
- Test: `tests/test_yonet_cli_wp.py`

**Interfaces:**
- Consumes: `tara_ve_planla(..., wp={"site", "kullanici"})`
- `yonet.py tara --wp-site https://site.test --wp-kullanici admin --url https://site.test/` ; parola argüman olarak **kabul edilmez** (`--wp-parola` yok).

- [ ] **Step 1: Failing testler**

```python
def test_kok_ya_da_wp_site_zorunlu(): ikisi de yoksa çıkış kodu != 0 ve Türkçe hata
def test_wp_argumanlari_tara_ve_planlaya_gider(monkeypatch): yakalanan wp == {"site": "https://site.test", "kullanici": "admin"}
def test_parola_argumani_yok(): "--wp-parola" ayrıştırıcıda tanımsız
def test_tekrar_tarama_onbelleksiz(): _tekrar_tara'nın topluca_analiz'e verdiği ayarlarda onbelleksiz True
def test_sayfa_getir_no_cache_basligi()
```

- [ ] **Step 2–4:** FAIL → uygula → `py -m pytest -q` yeşil
- [ ] **Step 5: Commit** (kullanıcı isteyince)

### Task 7: Masaüstü arayüzü

**Files:**
- Modify: `masaustu/cekirdek.py` (`tara(...)`: `hedef_turu`, `wp_site`, `wp_kullanici`, `wp_parola`; `calistir(..., ortam_ek=None)`), `masaustu/surecler.py` (`Surec(..., ortam_ek=None)` → `ortam()`'a eklenir), `masaustu/api.py` (`/tara` gövdesinden alanlar; parola yanıt/günlükte dönmez), `masaustu/ayarlar.py` (`hedef_turu: "yerel"`, `wp_site: ""`, `wp_kullanici: ""`; parola alanı **yok**), `masaustu/arayuz/index.html`, `uygulama.js`, `stil.css` (yönetici modunda "Yerel klasör | WordPress sitesi" seçimi; WP'de site adresi, kullanıcı adı, `type="password"` uygulama parolası; "Parola kaydedilmez" notu)
- Test: `tests/test_masaustu_wp.py`

**Interfaces:**
- `Cekirdek.tara(mod, adresler, kok, model, sohbet, gomme, sayfa, derinlik, site_modu, wp=None)`; `wp = {"site", "kullanici", "parola"}`. Parola `self._wp_parola` bellekte tutulur (onaylı aşama ve geri alma alt süreçleri için), `ortam_ek={"SEO_WP_PAROLA": parola}` ile geçer; `argumanlar` listesinde yer almaz.
- Onaylı uygulama ve geri alma çağrıları (`uygula`, `geri_al`) plan WP ise aynı `ortam_ek`'i verir; parola bellekte yoksa `KullaniciHatasi("Parola gerekli", "WordPress uygulama parolasını yeniden girin.")`.

- [ ] **Step 1: Failing testler**

```python
def test_parola_argumanda_yok(): yakalanan Surec argv'sinde parola yok, ortam_ek["SEO_WP_PAROLA"] == parola
def test_parola_ayarlara_yazilmaz(): ayar dosyası içeriğinde parola yok
def test_wp_hedefi_kok_istemez(): kok boş + wp verili → KullaniciHatasi yok
def test_parolasiz_geri_al_hatasi()
```

- [ ] **Step 2–4:** FAIL → uygula → `py -m pytest -q` yeşil
- [ ] **Step 5:** `py build_exe.py` → çıkış 0; `masaustu/oto_test.py` var olan duman testleri çalışıyorsa çalıştır.
- [ ] **Step 6: Commit** (kullanıcı isteyince)

### Task 8: Belgeler ve graf

**Files:**
- Modify: `README.md` (WordPress bölümü: uygulama parolası oluşturma, HTTPS şartı, yazılabilen/yazılamayan alanlar, Yoast/RankMath alanlarını REST'e açma notu, masaüstü kullanımı, köprü eklentisi = ikinci aşama), `handover.md` (mimari: sanal alan adaptörü, `wp_plan`, `wp_denetim`, güvenlik kararları §8)
- Ana kopyada (git dışı) `SORUNLAR_VE_COZUMLER.md`: iş sırasında çözülen sorunlar varsa kayıt.

- [ ] **Step 1:** README/handover güncelle
- [ ] **Step 2:** `py -m pytest -q` → yeşil; sayıyı not et
- [ ] **Step 3:** `graphify update .` → çıkış 0
- [ ] **Step 4: Commit** (kullanıcı isteyince)
