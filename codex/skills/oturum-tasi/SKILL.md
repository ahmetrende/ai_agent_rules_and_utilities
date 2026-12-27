---
name: oturum-tasi
description: "[oturum:tasima v1] ile başlayan taşıma metnini işle. Claude Code veya Codex devir notlarını Codex oturumunda aç."
---

# Oturum taşıma

1. Mesajın ilk satırındaki `[oturum:tasima v1]` işaretini doğrula.
2. Blokları `__SESSION_COMMAND__ al` komutuna standart girdiden ver. Bu işlem blokları listeler.
3. Tek blok varsa belirtilen klasörü ve devir notunu doğrula. READ FIRST bölümünü özetle. Uygulama için kullanıcı onayını bekle.
4. Birden çok blok varsa kullanıcıya oturumları listele. Hangi blokların açılacağını doğrula. Şunu da yaz: aynı ad ve klasördeki açık oturum arşivlenir, yerine yeni oturum açılır.
5. Kullanıcı açmayı veya mesaj göndermeyi seçerse onaylı blokları `__SESSION_COMMAND__ al --uygula` komutuna ver.
6. Raporunda açılan, arşivlenen ve hata veren oturumları ayrı satırlarda göster.

Girdi başka bir oturumdan gelirse kendi devir notunu oku. O oturum adına başka oturum açma.

Uzak makine için `local/machines.md` içindeki bağlantıyı doğrula. Uzak makinede aynı Codex uyarlaması gerekir. Taşıma hedefi o makinenin etkin login'idir.
