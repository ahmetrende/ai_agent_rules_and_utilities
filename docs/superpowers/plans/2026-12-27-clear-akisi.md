# Clear akışı: uygulama planı

Tasarım: `docs/superpowers/specs/2026-12-27-clear-akisi-design.md`. Her görevde önce test yazılır, testin hata verdiği görülür, sonra code yazılır.

## Görev 1: hook'un küçük düzeltmeleri

Dosyalar: `hooks/context-pressure.sh`, `hooks/handoff-load.sh`, `hooks/tests/run-tests.sh`.

1. `JQ_WORK`: `mcp__ccd_session_mgmt__clear_session` iş sayılmaz. Metin iki script'te aynı kalmalı, test bunu denetler.
2. `handoff_ask()`: "clear'a hazırlan", "clear’a hazırlan", "cleara hazırlan", "clear a hazırlan", "clear için hazırlan" eşleşir. Olumsuz biçimler eşleşmez: `hazırlanma` (sözcük sonu), `hazırlanmayın`, `hazırlanmadı`, `hazırlanmaz`, `hazırlanmıyor`. "hazırlanmanı istiyorum" olumludur. Desende köşeli parantez içine Türkçe harf konmaz (C locale).
3. "Handoff request" metni, clear'a hazırlanma isteğini de anlatır.

## Görev 2: hazır bayrağı

1. Ana thread'in her olayında `<state>/<oturum>.ready` silinir. İstisna: `/devam` ile başlayan istem.
2. `stop_check()` yeniden düzenlenir. `stop_hook_active` doğruysa hook yanıtı geri göndermez, ama denetimleri yine yapar. Neden: geri gönderilen yanıtın ikinci bitişinde bayrak yazılmalı.
3. Denetimler geçince ve satır `CLEAR` ise bayrak yazılır. `COMPACT` satırında yazılmaz. Arka planda iş varsa yazılmaz.
4. Biçim: `{"handoff": "<yol>", "written": <epoch>, "tokens": <sayı veya null>, "ts": <epoch>}`. Geçici dosya ve `mv` ile yazılır.
5. Eşik altına inince ve not yüklenince bayrak öteki durum dosyalarıyla birlikte silinir.

## Görev 3: ilk biten turda hazır olma

1. Eşik metni değişir: "Only at a natural stopping point" yerine tur biterken not ve CLEAR satırı istenir. Uzun görev metni aynı kalır.
2. 10K adım notu da turun CLEAR satırıyla bitmesini ister.
3. Stop: satır yoksa ve bu turda iş yapıldıysa yanıt bir kez geri gider. İş yapılmadıysa, not varsa ve eski değilse yalnız bayrak yazılır.
4. Geri göndermeyen durumlar: eşik altı, uzun görev, arka planda iş, `stop_hook_active`, "Devir notlarını yaz" sözünü içeren yanıt. Son durumda auto mode not yazımını reddetmiştir ve hook metni satırın yazılmamasını ister.

## Görev 4: yeni oturumun onay kuralı

`hooks/handoff-load.sh`, `frame` metni. İlk mesaj "devam" ise veya mod'un parantezli "devam (...)" mesajıysa:

1. Yeni oturum sıradaki adımın istendiğini veya onaylandığını biten oturumun transcript'inde arar.
2. Bulursa bloktan sonra sormadan başlar.
3. Bulamazsa bugünkü gibi onay ister.
4. Prod, silme ve geri alınamayan adım yine yeni onay ister.
5. Yalnız selam gelirse bugünkü gibi durur.

## Görev 5: `local-mods/clear-flow/`

Dosyalar: `.claude-plugin/plugin.json`, `hooks/hooks.json`, `hooks/register.tsx`, `hooks/register.test.tsx`, `types/index.d.ts`, `README.md`.

1. State: `clear-flow.ready` (bayrağın içeriği veya null). Types dosyasında `PluginState` tanımı olmalı.
2. `turn.complete` (ana thread): `next(e)` sonrası bayrağı oku. Stop hook'u daha geç yazabilir, bu yüzden 1 ve 3 saniye sonra yeniden oku.
3. `turn.start` ve komut olmayan `prompt.submit`: state'i boşalt.
4. `AbovePrompt`: `hasSurvey` veya `isWorking` doğruysa veya state boşsa `next(e)`. Değilse `~350K · not 14:42`, iki düğme ve `/devam` ipucu.
5. Basma: bayrağı yeniden oku. Yoksa uyarı göster. Varsa `$.clock.after` içinden `$.command.run({ command: 'clear' })`. İkinci basma yok sayılır.
6. `session.end`, `reason: 'clear'`: biten oturumun bayrağını `next(e)` öncesinde oku. "Bekle" seçilmediyse ve bayrak varsa 1 saniye sonra mesaj gönder. Bu yol, process içinde çalışan `/clear` için de geçerlidir.
7. Mesaj `asUser` olmadan gider: `devam (kullanıcı "Clear yap ve devam et" düğmesine bastı)`. Öteki yollar: `devam (kullanıcı /devam yazdı)`, `devam (kullanıcı /clear yazdı)`.
8. Bekleme sırasında kullanıcı mesaj yazdıysa mesaj gitmez.
9. `/devam`: `$.command.register`, `command.run` hook'u. Bayrak yoksa metin döner: önce "clear'a hazırlan" yazılmalı.
10. `$` alan yardımcı fonksiyonlar dosyanın en üst düzeyinde olmalı. Aksi hâlde `claude plugin validate` hata verir.

Denenecek: `/devam` yazılınca `UserPromptSubmit` hook'u çalışıyor mu.

## Görev 6: kurulum yerleri ve doküman

05289d0 commit'i `secret-mask` modunu hangi dosyalara eklediyse `clear-flow` da oralara eklenir. Ek olarak `docs/handoff_and_limit_hooks.md` ve README güncellenir. `EXPECT_` sayıları yeni test sayılarına göre değişir.

## Görev 7: denetim ve kurulum

1. `scripts/verify.sh` takımlarını çalıştır.
2. Commit, push ve kurulum ayrı komutlarla yapılır.
3. Her makinede `./install.sh --check` çalıştır.
4. Kabul denemesi: atılacak bir Desktop oturumunda iki düğme ve `/devam`.
