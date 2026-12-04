## Ölçüm koşulları (3 Aralık 2026, sonra)

- Programın `sonuc_2026-12-03_21-39-38` planından 48 değişiklik uygulandıktan sonra alındı (25 title, 23 meta açıklama). 3 öneri onay bekliyor, 1 öneri reddedildi, 26 öneri doğrulamadan geçmediği için uygulanmadı. Ölçüm için siteye ayrıca elle yazılmadı.
- Adres listesi, PageSpeed ayarı (mobil, adres başına 3 koşu) ve Screaming Frog sürümü (24.3) "önce" ile aynı. 150 PageSpeed koşusunun hepsi tamamlandı.
- `karsilastirma.md` içinde değişen HTML alanı sayısı 48 (25 title, 23 açıklama); uygulanan değişiklik sayısıyla aynı.

## Sayıların göstermediği içerik sorunu

48 yeni değer canlı sayfa metniyle karşılaştırıldı (sayfada geçmeyen sözcük ve en az 5 sayfada tekrarlanan ifade taraması, ardından elle okuma; kapsamlı bir doğruluk denetimi değildir).

| Sorun | Alan sayısı | Adresler |
|---|---:|---|
| Ortak "sentetik test yorumu" bloğundaki ifade ürün bilgisi gibi açıklamaya taşınmış | 6 | `/tw-40-l-seyahat-cantasi/`, `/tw-laptop-cantasi/`, `/tw-uyku-tulumu/`, `/8f3a2c91e7d0/`, `/tw-seyahat-yastigi/`, `/tw-pasaport-kilifi/` (açıklama) |
| Paylaşım düğmeleri açıklamaya içerik gibi girmiş ("sosyal medya paylaşım linkleri") | 1 | `/tw-test-canonical/` (açıklama) |
| Sayfada karşılığı olmayan iddia | 4 | `/tw-indirimli-urunler/` (title ve açıklama), `/tw-valiz-secme-rehberi/` (title: "Malzeme"), `/tw-kamp-alisveris-rehberi/` (açıklama: sayfa yalnızca anahtar kelime yığını, "kapsamlı rehber" yok) |

Kalan 37 alanda bu taramayla benzer bir sorun görülmedi; `/tw-blog/` ("kapsamlı rehberler") ve `/tw-seyahat-rehberi/` ("pratik ipuçları") gibi genel süsleyici sözler sayılmadı. Ayrıca üç açıklamada yazım hatası canlıda: 40 L çanta ve kamp matında "Tasima", uyku tulumunda "tasıma". Marka yazımı tutarsız: bazı başlıklarda "Travelworld", çoğunda "travelworld".
