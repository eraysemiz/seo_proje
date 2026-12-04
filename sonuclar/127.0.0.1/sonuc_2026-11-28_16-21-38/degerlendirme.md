# Test sitesi değerlendirmesi

- Önce taraması: `sonuclar\127.0.0.1\sonuc_2026-11-28_16-21-38`
- Sonra taraması: `sonuclar\127.0.0.1\sonuc_2026-11-28_16-21-38\sonra`

**Toplam:** 47 sorun · tespit 47/47 (%100) · düzeltildi 2/47 (%4)

Onay gerektiren beklenen düzeltmeler (K08) güven eşiğinin altındadır; otomatik aşamada düzelmemeleri beklenir, onay verilince uygulanır.

## Zorluğa göre

| Grup | Sorun | Tespit | Düzeltildi |
|---|---|---|---|
| kolay | 18 | 18/18 (%100) | 2/18 (%11) |
| orta | 16 | 16/16 (%100) | 0/16 (%0) |
| zor | 13 | 13/13 (%100) | 0/13 (%0) |

## Beklenen çözüm kategorisine göre

| Grup | Sorun | Tespit | Düzeltildi |
|---|---|---|---|
| kural | 13 | 13/13 (%100) | 1/13 (%8) |
| yz | 27 | 27/27 (%100) | 1/27 (%4) |
| elle | 7 | 7/7 (%100) | 0/7 (%0) |

## SEO alanına göre

| Grup | Sorun | Tespit | Düzeltildi |
|---|---|---|---|
| baglanti | 4 | 4/4 (%100) | 0/4 (%0) |
| icerik | 14 | 14/14 (%100) | 2/14 (%14) |
| indeksleme | 10 | 10/10 (%100) | 0/10 (%0) |
| performans | 3 | 3/3 (%100) | 0/3 (%0) |
| teknik | 11 | 11/11 (%100) | 0/11 (%0) |
| uluslararasi | 2 | 2/2 (%100) | 0/2 (%0) |
| yapisal_veri | 3 | 3/3 (%100) | 0/3 (%0) |

## Sorun bazında

| ID | Zorluk | Beklenen | Sorun | Tespit | Düzeldi | Araç sonra | İlgili değişiklikler |
|---|---|---|---|---|---|---|---|
| K01 | kolay | yz | Sayfa başlığı (title) yok | ✓ | ✗ | hâlâ buluyor | — |
| K02 | kolay | yz | Title çok kısa | ✓ | ✗ | hâlâ buluyor | — |
| K03 | kolay | yz | Tekrarlanan title | ✓ | ✗ | hâlâ buluyor | — |
| K04 | kolay | yz | Meta açıklama yok | ✓ | ✗ | hâlâ buluyor | — |
| K05 | kolay | yz | Tekrarlanan meta açıklama | ✓ | ✗ | hâlâ buluyor | — |
| K06 | kolay | yz | Meta açıklama çok uzun | ✓ | ✗ | hâlâ buluyor | — |
| K07 | kolay | yz | H1 yok | ✓ | ✓ | bulmuyor | D016:uygulandi |
| K08 | kolay | kural (onaylı) | Birden fazla H1 | ✓ | ✓ | bulmuyor | D002:uygulandi |
| K09 | kolay | yz | Alt metni olmayan görseller (blog) | ✓ | ✗ | hâlâ buluyor | — |
| K10 | kolay | yz | Alt metni olmayan görsel (ana sayfa) | ✓ | ✗ | hâlâ buluyor | — |
| K11 | kolay | kural | Kırık iç bağlantı (blog listesi) | ✓ | ✗ | hâlâ buluyor | D017:onay_bekliyor |
| K12 | kolay | kural | Kırık iç bağlantı (büyük/küçük harf) | ✓ | ✗ | hâlâ buluyor | D023:onay_bekliyor |
| K13 | kolay | kural | html lang yok (iletişim) | ✓ | ✗ | hâlâ buluyor | D020:onay_bekliyor |
| K14 | kolay | kural | html lang yok (gizlilik) | ✓ | ✗ | hâlâ buluyor | D029:onay_bekliyor |
| K15 | kolay | kural | meta charset yok (SSS) | ✓ | ✗ | hâlâ buluyor | D026:onay_bekliyor |
| K16 | kolay | kural | meta charset yok (hakkımızda) | ✓ | ✗ | hâlâ buluyor | D018:onay_bekliyor |
| K17 | kolay | kural | Viewport yok (blog yazısı) | ✓ | ✗ | hâlâ buluyor | D037:onay_bekliyor |
| K18 | kolay | kural | Viewport yok (ürün) | ✓ | ✗ | hâlâ buluyor | D034:onay_bekliyor |
| O01 | orta | yz | Yanlış canonical (başka ürünü gösteriyor) | ✓ | ✗ | hâlâ buluyor | D032:onay_bekliyor |
| O02 | orta | yz | Canonical eksik | ✓ | ✗ | hâlâ buluyor | D042:onay_bekliyor |
| O03 | orta | elle | Yönlendirme zinciri | ✓ | ✗ | hâlâ buluyor | D008:onay_bekliyor |
| O04 | orta | elle | Kalıcı taşıma için geçici (302) yönlendirme | ✓ | ✗ | hâlâ buluyor | — |
| O05 | orta | yz | robots.txt sitemap'teki sayfayı engelliyor | ✓ | ✗ | hâlâ buluyor | D001:onay_bekliyor |
| O06 | orta | kural | robots.txt'de açılmayan sitemap adresi | ✓ | ✗ | hâlâ buluyor | D007:onay_bekliyor |
| O07 | orta | kural | Sitemap'te 404 veren adres | ✓ | ✗ | hâlâ buluyor | D050:onay_bekliyor |
| O08 | orta | kural | Sitemap'te eksik sayfalar | ✓ | ✗ | hâlâ buluyor | D027:onay_bekliyor, D041:onay_bekliyor |
| O09 | orta | yz | İndekslenmesi gereken sayfada noindex | ✓ | ✗ | hâlâ buluyor | D028:onay_bekliyor |
| O10 | orta | yz | İnce içerik (SSS) | ✓ | ✗ | hâlâ buluyor | — |
| O11 | orta | yz | İnce içerik (ürün) | ✓ | ✗ | hâlâ buluyor | — |
| O12 | orta | yz | Yetim sayfa | ✓ | ✗ | hâlâ buluyor | D051:onay_bekliyor |
| O13 | orta | elle | Büyük, optimize edilmemiş görsel | ✓ | ✗ | hâlâ buluyor | — |
| O14 | orta | elle | URL'de büyük harf | ✓ | ✗ | hâlâ buluyor | — |
| O15 | orta | yz | Parametreli kopya adresler, canonical yok | ✓ | ✗ | hâlâ buluyor | D009:onay_bekliyor |
| O16 | orta | yz | Canonical 404 veren adresi gösteriyor | ✓ | ✗ | hâlâ buluyor | — |
| Z01 | zor | yz | Geçersiz JSON-LD | ✓ | ✗ | hâlâ buluyor | D021:onay_bekliyor |
| Z02 | zor | yz | JSON-LD'de zorunlu alan eksik (Product offers) | ✓ | ✗ | hâlâ buluyor | — |
| Z03 | zor | yz | Ana sayfada kuruluş yapısal verisi yok | ✓ | ✗ | hâlâ buluyor | — |
| Z04 | zor | yz | hreflang: geçersiz kod ve geri dönüş yok | ✓ | ✗ | hâlâ buluyor | D030:onay_bekliyor |
| Z05 | zor | yz | hreflang: kendine referans ve x-default yok | ✓ | ✗ | hâlâ buluyor | D005:onay_bekliyor, D006:onay_bekliyor |
| Z06 | zor | elle | Yumuşak 404 (200 dönen hata sayfası) | ✓ | ✗ | hâlâ buluyor | — |
| Z07 | zor | elle | Yalnızca JavaScript ile yüklenen içerik ve bağlantılar | ✓ | ✗ | hâlâ buluyor | — |
| Z08 | zor | yz | Neredeyse kopya içerik | ✓ | ✗ | hâlâ buluyor | D049:onay_bekliyor |
| Z09 | zor | yz | Anahtar kelime yamyamlığı | ✓ | ✗ | hâlâ buluyor | — |
| Z10 | zor | elle | Render'ı engelleyen kaynaklar | ✓ | ✗ | hâlâ buluyor | D003:onay_bekliyor, D004:onay_bekliyor |
| Z11 | zor | kural | Boyutsuz görseller (CLS riski) | ✓ | ✗ | hâlâ buluyor | D010:onay_bekliyor, D011:onay_bekliyor, D012:onay_bekliyor, D013:onay_bekliyor, D014:onay_bekliyor, D015:onay_bekliyor |
| Z12 | zor | yz | Önemli sayfa çok derinde | ✓ | ✗ | hâlâ buluyor | D055:onay_bekliyor |
| Z13 | zor | yz | Sayfalamada yanlış kanonikleştirme | ✓ | ✗ | hâlâ buluyor | D036:onay_bekliyor |

## Düzeltme sonrası yeni çıkan bulgular (3)

- `h1_tekrar` — /urunler/
- `h1_tekrar` — /urunler/?siralama=fiyat&ref=menu
- `h1_tekrar` — /urunler/?siralama=yeni&ref=menu

## Aracın "Çözüldü" durumlarıyla tutarlılık

Araç 2 sorunu (eşleşen tüm bulguları) çözüldü olarak işaretledi; bunların 2 tanesi canlı kontrolde de düzelmiş.

- **Yanlış "Çözüldü"** (araç çözüldü diyor, canlı kontrol hâlâ buluyor): yok
- Eksik "Çözüldü" (canlı kontrolde düzelmiş, araç çözüldü demiyor): yok

## sorunlar.json dışında kalan bulgular (önce taraması, 86)

- `anahtar_kelime_doldurma` — /blog/
- `anahtar_kelime_doldurma` — /blog/bitki-caylari.html
- `anahtar_kelime_doldurma` — /blog/kis-caylari.html
- `anahtar_kelime_doldurma` — /blog/yesil-cay-faydalari.html
- `anahtar_kelime_doldurma` — /kampanya
- `anahtar_kelime_doldurma` — /kargo-ve-iade.html
- `anahtar_kelime_doldurma` — /urunler/Kis-Cayi.html
- `anahtar_kelime_doldurma` — /urunler/arsiv/2019/ozel-harman.html
- `breadcrumb_yok` — /blog/bitki-caylari.html
- `breadcrumb_yok` — /blog/cay-demleme-rehberi.html
- `breadcrumb_yok` — /blog/cay-nasil-demlenir.html
- `breadcrumb_yok` — /blog/kis-caylari.html
- `breadcrumb_yok` — /blog/yesil-cay-faydalari.html
- `breadcrumb_yok` — /kampanya
- `breadcrumb_yok` — /urunler/Kis-Cayi.html
- `breadcrumb_yok` — /urunler/ada-cayi.html
- `breadcrumb_yok` — /urunler/arsiv/
- `breadcrumb_yok` — /urunler/arsiv/2019/
- `breadcrumb_yok` — /urunler/arsiv/2019/ozel-harman.html
- `breadcrumb_yok` — /urunler/demlik-seti.html
- `breadcrumb_yok` — /urunler/hediye-paketleri.html
- `breadcrumb_yok` — /urunler/ihlamur.html
- `breadcrumb_yok` — /urunler/rize-filiz-cayi.html
- `breadcrumb_yok` — /urunler/sayfa/2.html
- `canonical_kirik` — /hakkimizda.html
- `guvenlik_basligi_eksik` — /
- `guvenlik_basligi_eksik` — /blog/
- `guvenlik_basligi_eksik` — /blog/Cay-Nasil-Demlenir.html
- `guvenlik_basligi_eksik` — /blog/bitki-caylari.html
- `guvenlik_basligi_eksik` — /blog/cay-demleme-rehberi.html
- `guvenlik_basligi_eksik` — /blog/cay-nasil-demlenir.html
- `guvenlik_basligi_eksik` — /blog/kis-caylari.html
- `guvenlik_basligi_eksik` — /blog/semaver-bakimi.html
- `guvenlik_basligi_eksik` — /blog/yesil-cay-faydalari.html
- `guvenlik_basligi_eksik` — /en/
- `guvenlik_basligi_eksik` — /eski-urunler
- `guvenlik_basligi_eksik` — /gizlilik.html
- `guvenlik_basligi_eksik` — /hakkimizda.html
- `guvenlik_basligi_eksik` — /iletisim.html
- `guvenlik_basligi_eksik` — /kampanya
- `guvenlik_basligi_eksik` — /kargo-ve-iade.html
- `guvenlik_basligi_eksik` — /sss.html
- `guvenlik_basligi_eksik` — /urunler/
- `guvenlik_basligi_eksik` — /urunler/Kis-Cayi.html
- `guvenlik_basligi_eksik` — /urunler/ada-cayi.html
- `guvenlik_basligi_eksik` — /urunler/arsiv/
- `guvenlik_basligi_eksik` — /urunler/arsiv/2019/
- `guvenlik_basligi_eksik` — /urunler/arsiv/2019/ozel-harman.html
- `guvenlik_basligi_eksik` — /urunler/demlik-seti.html
- `guvenlik_basligi_eksik` — /urunler/hediye-paketleri.html
- `guvenlik_basligi_eksik` — /urunler/ihlamur.html
- `guvenlik_basligi_eksik` — /urunler/rize-filiz-cayi.html
- `guvenlik_basligi_eksik` — /urunler/sayfa/2.html
- `onbellek_basligi_yok` — /
- `onbellek_basligi_yok` — /blog/
- `onbellek_basligi_yok` — /blog/bitki-caylari.html
- `onbellek_basligi_yok` — /blog/cay-demleme-rehberi.html
- `onbellek_basligi_yok` — /blog/cay-nasil-demlenir.html
- `onbellek_basligi_yok` — /blog/kis-caylari.html
- `onbellek_basligi_yok` — /blog/yesil-cay-faydalari.html
- `onbellek_basligi_yok` — /en/
- `onbellek_basligi_yok` — /eski-urunler
- `onbellek_basligi_yok` — /gizlilik.html
- `onbellek_basligi_yok` — /hakkimizda.html
- `onbellek_basligi_yok` — /iletisim.html
- `onbellek_basligi_yok` — /kampanya
- `onbellek_basligi_yok` — /kargo-ve-iade.html
- `onbellek_basligi_yok` — /sss.html
- `onbellek_basligi_yok` — /urunler/
- `onbellek_basligi_yok` — /urunler/Kis-Cayi.html
- `onbellek_basligi_yok` — /urunler/ada-cayi.html
- `onbellek_basligi_yok` — /urunler/arsiv/
- `onbellek_basligi_yok` — /urunler/arsiv/2019/
- `onbellek_basligi_yok` — /urunler/arsiv/2019/ozel-harman.html
- `onbellek_basligi_yok` — /urunler/demlik-seti.html
- `onbellek_basligi_yok` — /urunler/hediye-paketleri.html
- `onbellek_basligi_yok` — /urunler/ihlamur.html
- `onbellek_basligi_yok` — /urunler/rize-filiz-cayi.html
- `onbellek_basligi_yok` — /urunler/sayfa/2.html
- `yapisal_veri_onerilen_alan` — /blog/bitki-caylari.html
- `yapisal_veri_onerilen_alan` — /blog/cay-demleme-rehberi.html
- `yapisal_veri_onerilen_alan` — /blog/cay-nasil-demlenir.html
- `yapisal_veri_onerilen_alan` — /blog/kis-caylari.html
- `yapisal_veri_onerilen_alan` — /blog/yesil-cay-faydalari.html
- `yapisal_veri_onerilen_alan` — /kampanya
- `yapisal_veri_onerilen_alan` — /urunler/demlik-seti.html
