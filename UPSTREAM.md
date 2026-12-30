# Upstream kaynakları

Bu repo'daki İngilizce skill'ler, aşağıdaki repo'lardan değiştirilmeden kopyalandı. Türkçe sürümler bu kopyalardan uyarlandı.

| Skill | Kaynak repo | Commit | Lisans | Repo'daki klasör |
|---|---|---|---|---|
| i-have-adhd | https://github.com/ayghri/i-have-adhd | `1ecea1993b7fce257ffbd686c070948b5e07eda6` | MIT, Ayoub Ghriss | `skills/i-have-adhd` |
| humanizer | https://github.com/blader/humanizer | `a7d8ee075f06e624024beac0d4485b179a5e16ab` | MIT, Siqi Chen | `skills/humanizer` |
| asd-ste100 | https://github.com/danyuchn/asd-ste100-skill | `c5026c9e262e62bf8c500a46a195a92b2469765f` | MIT, Dustin Yuchen Teng | `skills/asd-ste100` |

## Türkçe sürümler

| Türkçe skill | Kaynağı | Not |
|---|---|---|
| `adhd-tr` | i-have-adhd | Kurallar korundu. Örneklerin çoğu çıkarıldı, kalanlar Türkçeye çevrildi. Öncelik bölümü eklendi. |
| `humanizer-tr` | humanizer | Örüntüler Türkçe karşılıklarıyla değiştirildi. Türkçe örüntü listeleri gözleme dayanır, ölçülmedi. |
| `sade-teknik-turkce` | asd-ste100 (ilke olarak) | Bu repo'dan önce ayrıca yazılmıştı. `~/.agents/skills` klasöründen taşındı. |

`sade-teknik-turkce` bu repo'nun özgün içeriğidir. asd-ste100'ün fikrinden yola çıkar, ondan metin kopyalamaz. Kök dizindeki MIT lisansı bu skill'i de kapsar.

## Wikipedia kaynaklı işaretler

`ai-writing-signs` bu repo'nun İngilizce skill'idir. humanizer'da olmayan işaretleri taşır. Bu skill'deki ve `humanizer-tr`'deki Wikipedia kaynaklı işaretler, https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing sayfasının Kasım 2026 hâlinden alınan fikirlerdir. Sayfa CC BY-SA 4.0 lisanslıdır. Metin kopyalanmadı ve çevrilmedi. İşaretler bu repo'nun kendi sözcükleriyle yazıldı. Bu yüzden iki skill kök dizindeki MIT lisansıyla gelir.

## Kopyalanan dosyalar

- i-have-adhd: `skills/i-have-adhd/SKILL.md`, `LICENSE`. Plugin, hook ve eval dosyaları kopyalanmadı.
- humanizer: `SKILL.md`, `LICENSE`.
- asd-ste100: `SKILL.md`, `LICENSE`, `references/`, `examples/`, `scripts/`.

## Upstream güncellemesi

1. Kaynak repo'yu yeni commit'te clone et.
2. Yukarıdaki dosyaları ilgili klasöre kopyala.
3. Bu dosyadaki commit değerini güncelle.
4. Değişiklikleri ilgili Türkçe sürüme elle aktar.

Lisans metinleri her skill klasöründe `LICENSE` dosyası olarak durur. Türkçe sürümler de kaynaklarının `LICENSE` dosyasını taşır.

Kök dizindeki `LICENSE` (MIT) bu repo'nun kendi içeriği içindir. Yukarıdaki upstream skill'ler ve onlardan uyarlanan `adhd-tr` ile `humanizer-tr`, kaynaklarının MIT lisansıyla gelir. Asıl yazarlar her klasördeki `LICENSE` dosyasında ve bu dosyanın tablosunda yazar.
