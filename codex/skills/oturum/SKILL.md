---
name: oturum
description: Codex oturumlarını listele, transcript ve devir notlarında ara, devir isteği gönder veya kullanım limitini göster.
---

# Oturum

İşleme göre aşağıdaki komutu kullan. Sonuçta oturum adı, klasör, makine ve durum bilgisi ver.

| İstek | Komut |
| --- | --- |
| Son oturumları listele | `__SESSION_COMMAND__ liste` |
| Başlık, hesap veya makine filtrele | `__SESSION_COMMAND__ liste --filtre AD --hesap HESAP --makine MAKINE` |
| Diğer makinelerdeki oturumları ekle | `__SESSION_COMMAND__ liste --hepsi` |
| İçerikte ara | `__SESSION_COMMAND__ ara "SÖZCÜKLER"` |
| Yerel devir notu ve transcript dökümü yaz | `__SESSION_COMMAND__ devir OTURUM --dokum` |
| Seçilen oturumlara devir isteği gönder | `__SESSION_COMMAND__ devir OTURUM1 OTURUM2 --iste` |
| Taşıma metni hazırla | `__SESSION_COMMAND__ tasima OTURUM1 OTURUM2` |
| Kullanım limitini ve sıfırlanma saatini göster | `__SESSION_COMMAND__ kullanim` |

- Kullanıcı birden çok oturumu seçebilsin. Aynı adlı oturumları klasör ve kimlikle ayırt et.
- `--iste` seçilen oturumlara mesaj yollar. Kullanıcının seçtiği oturumlarla sınırla.
- Sıraya alınan istek, devir notunun yazıldığını göstermez. Listeyi yenile. Not yolunu kontrol et.
- Kullanıcı arama sonucu istediğinde yalnız eşleşen kısa alıntıyı göster. Gizli değerleri çıkar.
- `tasima` çıktısını tek bir text code block'a koy. Kullanıcı metni yeni oturuma yapıştırabilsin.
