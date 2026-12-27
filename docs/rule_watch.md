# rule-watch hook'u

`hooks/rule-watch.py` dört küçük iş yapar. Dördü de kural dosyalarıyla ilgilidir. Fikir, [claude-code-best-practice](https://github.com/shanraisshan/claude-code-best-practice) repo'sundaki ipuçlarından geldi: kuralın uygulanmasını hook'a bırak, skill kullanımını ölç.

| İş | Event | Ne yapar |
|---|---|---|
| Kural değişikliği notu | SessionStart, UserPromptSubmit | Açık oturum, kural dosyası değişince farkı bir sonraki mesajda görür. |
| Skill kullanım kaydı | PreToolUse (matcher `Skill`) | Claude'un kendisi yüklediği her skill bir log'a yazılır. |
| Yanıt biçimi kaydı | Stop | Her son yanıt `rule_check.py` ile denetlenir. Sonuç bir log'a yazılır. |
| Uzunluk kontrolü | Stop, UserPromptSubmit | 10 satırı aşan kısa cevabı bir kez geri gönderir. |

Hook hiçbir araç çağrısını engellemez. Yalnız uzunluk kontrolü bir yanıtı geri gönderir. Her yol 0 ile çıkar. Hatalar `~/.claude/hooks/state/rule-watch.log` dosyasına yazılır.

`UZUN_GOREV=1` ortam değişkeni varsa hook hiçbir şey yapmaz. Bu değişkeni uzun görev CLI'ı (`uzun_gorev/`) kendi bölümlerine verir. Bölümün yanıtlarını kullanıcı okumaz, bu yüzden biçim raporuna girmezler.

## Kural değişikliği notu

Claude Code `~/.claude/CLAUDE.md` dosyasını ve import ettiği dosyaları oturum açılırken bir kez okur. Oturum açıkken `AGENTS.md` değişirse oturum eski kuralla devam eder. Örnek: Platform'da `git pull` yapıldı, orada açık bir oturum var.

1. SessionStart'ta hook kural dosyalarının bir kopyasını alır: `state/rule-watch/<session_id>.json`.
2. Her UserPromptSubmit'te hook dosyaları diskteki hâlleriyle karşılaştırır.
3. Bir dosya değiştiyse hook unified diff'i mesaja ekler (`additionalContext`). Sonra yeni kopyayı kaydeder. Aynı değişiklik bir kez gönderilir.

Okunan dosyalar:

- `<config>/CLAUDE.md`. `<config>`, `CLAUDE_CONFIG_DIR` ayarlıysa odur, değilse `~/.claude`.
- Oturumun klasöründe ve her üst klasörde: `CLAUDE.md`, `.claude/CLAUDE.md`, `CLAUDE.local.md`.
- Bu dosyaların `@yol` ile import ettiği dosyalar, en çok 5 seviye. Code block ve inline code içindeki `@yol` sayılmaz.

Sınırlar:

- `.claude/rules/` klasörleri okunmaz. Bu repo o klasörü kullanmaz.
- Not en çok 8000 karakterdir. Bir dosyanın farkı en çok 3000 karakterdir. Fark kesilirse not, okunacak dosyanın yolunu yazar.
- Hook kurulmadan önce açılmış bir oturumda kopya yoktur. O oturumun ilk mesajı yalnız kopyayı kaydeder. Sonraki değişiklikler not olarak gelir.
- Terim profili (`generated/term_profile.md`) not vermez. `install.sh` ve haftalık iş onu yeniden üretir. 2026-12-21'de art arda üç not yalnız mesaj sayısını taşıdı.
- 14 günden eski kopyalar SessionStart'ta silinir.
- Kopyalar `local/` dosyalarının metnini de içerir. Klasörün izni 700, dosyaların izni 600'dür.

## Skill kullanım kaydı

Claude bir skill'i Skill aracıyla yükler. Hook bu çağrı için `state/skill-usage.jsonl` dosyasına bir satır yazar. Satırda zaman, oturum, skill adı ve çağrıyı bir subagent'ın yapıp yapmadığı vardır. Skill'in argümanları yazılmaz.

Kullanıcının `/ad` ile başlattığı skill Skill aracını kullanmaz. Bu yüzden log'a girmez. Amaç, Claude'un bir skill'i gerektiği yerde kendiliğinden yükleyip yüklemediğini görmektir. Örnek: README yazılırken `humanizer-tr` ve `sade-teknik-turkce` yüklenmeli.

## Yanıt biçimi kaydı

Stop'ta hook son yanıtı (`last_assistant_message`) alır. Türünü kendisi seçer:

- Son üç dolu satırdan biri `⏳ Arka planda devam ediyor.` ise `interim`.
- Code block dışındaki bir satır `## ` ile başlıyorsa `detailed`.
- Diğer durumlarda `short`.

Sonra `rule_check.py` içindeki `check()` fonksiyonunu çağırır. `state/reply-format.jsonl` dosyasına bir satır yazar: zaman, oturum, tür, dolu satır sayısı ve sorunlar. Yanıtın son satırı `context-pressure.sh` hook'unun istediği CLEAR veya COMPACT satırıysa denetim bu satırı saymaz. Yanıtın metni yazılmaz. Bazı sorun metinleri yanıttan en çok 60 karakter alıntılar.

Biçim sorunları yalnız kaydedilir. Tek istisna çok uzun kısa cevaptır (sonraki bölüm).

`rule_check.py` bu yüzden `hooks/` klasöründedir. `scripts/rule_check.py` eski komutlar çalışsın diye bir wrapper'dır.

## Uzunluk kontrolü

Kısa cevabın sınırı 5 satırdır. Hook, "Senden:" satırından önce 10'dan çok satırı olan kısa cevabı geri gönderir (`decision: "block"`). Claude cevabı yeniden, daha kısa yazar. Uzun cevap da ekranda kalır.

- Cevap bir turda en çok bir kez geri döner (`stop_hook_active`).
- Code block içindeki satırlar sayılmaz.
- Geri gönderme metni hata, risk, doğrulanmamış bilgi ve kullanıcıya kalan işin korunmasını ister. Bu bilgiler için sınır aşılabilir.

Şu cevaplar geri dönmez:

- Kullanıcının son mesajında "detay", "açıkla", "adım adım" veya "anlat" geçiyor. UserPromptSubmit bu mesajda `state/rule-watch/<session_id>.detail` dosyasını yazar, sonraki mesajda siler.
- Cevap `detailed` veya `interim` türündedir.
- Cevapta çizgi (`━`) satırı yoktur.
- Cevap "Handoff yüklendi" ile başlar. Bu bloğu `handoff-load.sh` ister.

Karar (2026-12-28): 25 Aralık'tan beri 767 cevabın 63'ü 10 satırı aşıyordu. Kullanıcı yalnız bunların geri dönmesini seçti. Her ihlal geri dönseydi cevapların yaklaşık yarısı iki kez yazılırdı. Sınır, `rule-watch.py` içindeki `SEND_BACK_OVER` satırıdır.

Log satırında geri gönderilen cevap `sent_back`, aynı turdaki sonraki cevap `again` alanını taşır.

## Rapor

```bash
python3 ~/.claude/hooks/rule-watch.py --report
```

Son 7 günün sayılarını yazar. Başka bir gün sayısı için sonuna sayıyı ekle: `--report 30`. Komut hiçbir şey yazmaz. `./install.sh --status` bu raporu tablonun altında bu makine için gösterir.

Rapor şunları içerir:

- Yanıt sayısı ve sorunlu yanıtların payı.
- Geri gönderilen yanıt sayısı ve yeniden yazıldığı hâlde uzun kalanların sayısı.
- Türlere göre yanıt sayısı.
- En sık 10 sorun türü. Satır numaraları ve alıntılar gruplamadan önce silinir.
- Skill başına çağrı sayısı. Subagent çağrıları ayrıca belirtilir.

## Log'lar

| Dosya | İçerik |
|---|---|
| `~/.claude/hooks/state/skill-usage.jsonl` | Skill çağrıları |
| `~/.claude/hooks/state/reply-format.jsonl` | Yanıt biçimi denetimleri |
| `~/.claude/hooks/state/rule-watch/` | Oturum başına kural kopyaları ve detay isteği işaretleri |
| `~/.claude/hooks/state/rule-watch.log` | Hatalar |

Bir log 512 KB'yi geçerse yeni yarısı kalır. Sınırı `RULE_WATCH_MAX_LOG_BYTES` değiştirir.

## Kurulum ve test

- `install.sh` hook'u ve `rule_check.py` dosyasını `~/.claude/hooks/` altına kopyalar. Kayıtlar `scripts/hooks_settings.py` içindeki "Group D" satırlarıdır.
- Test'ler: `hooks/tests/run-rw-tests.py`. Beklenen sayı `scripts/install_hooks.sh` içindeki `EXPECT_RW` satırıdır. Kurulum test'leri PATH'teki python3 ile ve `/usr/bin/python3` ile çalıştırır.
- Codex için bu hook yoktur.

## Kaldırma

1. `~/.claude/settings.json` içinde komutu `~/.claude/hooks/rule-watch.py` olan dört kaydı sil.
2. `~/.claude/hooks/rule-watch.py` ve `~/.claude/hooks/rule_check.py` dosyalarını sil.
3. İstersen log'ları ve `state/rule-watch/` klasörünü sil.

`install.sh` bir sonraki çalışmada hook'u yeniden kurar. Kalıcı kaldırmak için önce repo'daki kayıtları ve `HOOK_FILES` satırını değiştir.
