# Etiketleme sonuçları (tek insan etiketçi, ilk geçiş)

Kaynak: `kor_etiketleme_78_dolu.csv`, 78 öneri, eksik satır yok. "Kötü" = etiket `yanlis` ya da uydurma `evet`.

| | Öneri | dogru | kismen | yanlis | uydurma evet | Türkçe 3 / 2 / 1 |
|---|---:|---:|---:|---:|---:|---|
| Tümü | 78 | 53 | 20 | 5 | 9 | 66 / 11 / 1 |
| Uygulanan | 48 | 38 | 9 | 1 | 7 | 39 / 8 / 1 |

## Doğrulayıcı (model üretimi 77 öneri; kural tabanlı D053 hariç)

| | Kötü, reddedildi | Kötü, geçti | İyi, geçti | İyi, reddedildi |
|---|---:|---:|---:|---:|
| Canlı koşudaki doğrulayıcı | 4 | 7 | 44 | 22 |
| Yeni doğrulayıcı (çevrimdışı) | 8 | 3 | 39 | 27 |

Yeni sütun, aynı kayıtlı değerlerin yeniden denetlenmesidir; yeniden üretim ve uzunluk kırpması yoktur, canlı sonuç değildir.

## Sınırlar
- Tek etiketçi; etiketçiler arası uyum (Cohen kappa) yoktur.
- Benzer ifadeler her satırda aynı etiketlenmemiştir (ör. "kapsamlı" ve test yorumundan gelen "kullanışlı").
