# Codex kurulumu

Codex, repo kökündeki kuralları, terim listesini ve ortak skill'leri kullanır. `codex/` klasörü kurulum ve Codex araçları için gereken uyarlamaları içerir. Claude Code kurulumu için [ana README](../README.md) geçerlidir.

## Kurulum ve kontrol

Python 3.9 veya üzeri gerekir. Codex eski transcript'leri `.jsonl.zst` olarak sıkıştırır. Bunları okumak için `zstd` komutu da gerekir. Komutları repo kökünde çalıştır.

```sh
python3 -EsB codex/install.py --check
python3 -EsB codex/install.py
python3 -EsB codex/install.py --refresh
python3 -EsB codex/install.py --check
```

Bağlı worktree kullanıyorsan her komuta `--personal-dir /yol/ai_agent_rules/local` ekle. O klasördeki terim override'ları ve makine ayarları her iki agent'a da uygulanır.

Codex Desktop'ta Ayarlar içindeki Hooks bölümünü aç. CLI'da `/hooks` komutunu kullan. Yeni hook'ları incele. Güvenilir olarak işaretle. Yeni oturum aç. Kayıt ve güven durumunu şu komut gösterir.

```sh
python3 -EsB codex/oturum.py hooks
```

Kurulum, Codex'in okuduğu global `AGENTS.md` veya `AGENTS.override.md` dosyasını günceller. Kendi kurallarını içeren dosyaya işaretli bir blok ekler. Önceki dosyalar `~/.codex/ai-agent-rules/backups/` altında saklanır. En yeni 10 yedek ve ilk yedek kalır. İlk yedek, kurulumdan önceki dosyaları tutar. Kural dosyası 32 KiB'ı aşarsa kurulum uyarır. Codex varsayılan ayarla bu sınırdan sonrasını okumaz. Son değişiklikleri geri almak için kurulum çıktısındaki yedek adını kullan.

```sh
python3 -EsB codex/install.py --rollback install-YEDEK-ADI
```

Kurulum, repo'dan silinen dosyaları kurulu kopyadan da siler. Hook komutundaki Python yolu çalıştığı sürece değişmez. Komut değişirse Codex hook'u yeni onaya kadar atlar.

Geri alma, kurulumdan sonra değişen bir dosya bulursa durur. `CODEX_HOME` ayarlıysa Codex dosyaları o klasörde bulunur. `--codex-home` ve `--skills-dir` parametreleri geçici test klasörlerini seçer.

## Oturumlar

Desktop veya CLI'da `$oturum` skill'ini seç. Aşağıdaki komutlar terminalde de çalışır.

```sh
python3 -EsB codex/oturum.py liste --gun 7
python3 -EsB codex/oturum.py ara 'index migration'
python3 -EsB codex/oturum.py devir OTURUM_KIMLIGI --dokum
python3 -EsB codex/oturum.py tasima OTURUM_KIMLIGI
python3 -EsB codex/oturum.py kullanim
```

- `liste`, klasör, başlık, hesap, makine, tarih ve arşiv filtrelerini destekler. Canlı durum için Codex App Server'ı kullanır.
- `ara`, kullanıcı ve agent metnini, araç girdilerini, memory'yi ve devir notlarını arar. Sıkıştırılmış transcript'ler de aranır. Okunamayan transcript sayısı stderr'e yazılır. `--hepsi`, `local/machines.md` içindeki makineleri ekler. Uzak makinede aynı repo ve Python kurulu olmalı.
- `devir --iste`, seçilen oturumlara Codex kuyruğundan devir isteği gönderir. `devir --dokum`, yerel transcript'i ortak renderer ile yazdırır.
- `tasima`, Claude Code ve Codex'in okuyabildiği `[oturum:tasima v1]` metnini üretir. `tasima --hepsi` uzak oturumları da seçmene izin verir.
- `al` taşıma bloklarını listeler. `al --uygula` onaylı blokları hedef makinenin etkin login'inde işler. Uzak makineyi `local/machines.md` dosyasından bulur. Uzak makinede aynı Codex uyarlaması ve etkin bir login gerekir. Her blok için yeni oturum açılır. Aynı ad ve klasörde açık bir oturum varsa o oturum arşivlenir. Çalışan oturum arşivlenmez, blok hata verir. Arşivlenen oturum silinmez, Codex'te arşivden geri alınabilir.
- Codex, Claude Desktop'ın özel panelini açmaz. Seçim, arama ve devir işlemleri skill veya CLI üzerinden yapılır.

## Hook'lar ve roller

Secret Guard ortak denetimleri kullanır. Hook girdisi okunamazsa çağrı engellenir. Codex dokümanına göre `write_stdin`, denetimden geçmiş bir komuta metin yollarken hook'u yeniden çalıştırmaz. Bu metin denetlenmez. Codex'in kayıtlı hook'ları doğrulama durumu, Codex'in kendi güven ayarlarına bağlıdır. Kurulum, Claude dizinindeki eski Codex adapter kaydını Codex altında kurulan adapter'a taşır. `local/secret-guard.local.json` makineye özel desenleri ekler.

Bağlam %60'a ulaştığında hook devir notu yazar. Eşik en fazla 300.000 token olur. Hook, sıkıştırma, kesinti ve oturum kapanışında da not kaydeder. Notlar ve transcript dökümleri Codex'in özel veri klasöründe kalır. 30 günden eski dökümler ve oturum durum dosyaları silinir. Notlar silinmez. `/clear` sonrası yalnız son 3 günün notlarına bakılır. Bunlardan yalnız biri son 10 dakikada yazıldıysa o not yüklenir. Birden çok aday kalırsa agent hangisi olduğunu sorar.

Kullanım eşiği, ortak [usage-limit.conf](../hooks/usage-limit.conf) dosyasından gelir. 5 saatlik pencere %95'te durur. Haftalık pencere %90'da sorar. %95'te durur. Hook, Codex transcript'inde gelen limit bilgisini kullanır. `kullanim` komutu anlık bilgiyi App Server'dan okur. `#limit-devam` o pencerenin bekleyen durağını atlar.

Hook iki eşik dosyasını birleştirir: `codex/install.py` tarafından yazılan kopya ve `~/.claude/hooks/usage-limit.conf`. Bir anahtar ikisinde de varsa `~/.claude` altındaki değer geçerlidir. Repo'daki `hooks/usage-limit.conf` değişirse `codex/install.py` dosyasını yeniden çalıştır.

`rules-reader`, `rules-coder` ve `rules-reviewer` Codex'in özel agent rolleridir. Kullanılabilir modeli devralırlar. Okuma ve review rollerinin çalışma sınırları rol talimatında açıklanır. Codex, rol dosyasında `sandbox_mode` ayarını desteklemez: rol üst oturumun sandbox'ını kullanır (kaynak: [Codex · Subagents](https://developers.openai.com/codex/subagents), 2026-12-27). Bu yüzden okuma ve review rollerinin salt okunurluğu yalnız talimata dayanır. Claude Code'daki reader ve reviewer'da ise Bash yoktur.

## Test

```sh
python3 -EsB -m unittest discover -s codex/tests
```

Ortak kodu ve Claude Code davranışını denetlemek için `scripts/verify.sh` çalıştır.
