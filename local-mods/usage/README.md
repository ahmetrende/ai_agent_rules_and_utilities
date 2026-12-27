# usage

Claude Code motorunun `session.measure` olayıyla ittiği plan kullanımını bir dosyaya yazar.
Amaç: `usage-limit.sh` hook'unun modele `get_usage` çağrısı yaptırmasını gereksiz kılmak.

Yazdığı dosyalar (`<config>` = `CLAUDE_CONFIG_DIR` veya `~/.claude`):

- `<config>/usage-feed/feed-<org>_<hesap>.json`: son okuma. Biçim `usage-limit.sh` içindeki `usage.json` ile aynı (`ts`, `five.pct`, `five.reset`, `week.pct`, `week.reset`), artı `source: "mod"`.
- `<config>/usage-feed/history-<org>_<hesap>.jsonl`: son 200 okuma.
- `<config>/usage-feed/week-<org>_<hesap>.jsonl`: haftalık pencerenin noktaları (`ts`, `pct`, `reset`). Saatte en çok bir satır, son 48 satır. Yalnız haftalık tahmin okur.
- `$.store` anahtarları `last` ve `history`.
- `<config>/usage-feed/context-<oturum kimliği>.json`: oturumun context penceresi (`ts`, `by`, `window`, `tokens`, `percent`). `hooks/context-pressure.sh` okur. Yalnız `window` pozitif sayıysa yazılır.

Aynı hesabın iki oturumu aynı `feed` dosyasına yazar. Mod yazmadan önce dosyayı okur ve pencere türü başına birleştirir: daha geç `resetsAt` kazanır, yalnız eski okumada olan tür korunur. Aynı pencerede fark 2 puandan büyükse yeni ölçülen değer kazanır, küçükse yüksek olan kalır. `ts` yazma anıdır (heartbeat). `mts` değerlerin ölçüldüğü andır. `history` dosyası diskten okunup eklenir: tüm oturumların okumasını tutar.

Yazma anları: ilk okuma, ana turun sonu, bir pencerenin tam puan değişmesi, uzun araç döngüsünde en çok 60 sn'de bir (araç çağrısından sonra). Bu son yazma yalnız aynı turda bir `session.measure` geldikten sonra yapılır. Yeniden yükleme bir şey yazmaz.
Durum satırı: `5h 6% (02:47) · W 45%`. Uygulama satırın başına mod adını (`usage`) yazar. `$.ui.status` bu adı gizleme seçeneği vermez. Modun eski adı `usage-feed` idi. Ad 2026-12-14'te kısaldı. Veri klasörü `<config>/usage-feed` adını korudu, çünkü hook'lar ve oturum modu orayı okur. `5h` 5 saatlik penceredir, `W` bütün modellerin haftalık penceresidir. Tek modelin haftalık penceresi satırda yoktur, dosyalarda vardır. Kısa biçim 2026-12-15'te geldi: Desktop'un mesaj kutusu altına klasör, makine ve branch menüleri eklendi, uzun satır SSH oturumunda kesildi. Parantezdeki süre (saat:dakika) 5 saatlik pencerenin geçen kısmıdır. Bir zamanlayıcı satırı dakikada bir, metin aynı olsa da yeniden gönderir. Uygulama çalışan SSH oturumuna yeniden bağlanınca satır böylece en geç bir dakikada geri gelir. Yüzdeler yalnız yeni okumayla değişir. Pencere bitince satır `5h reset` der.

Haftalık tahmin (2026-12-27): haftalık limit sıfırlanmadan önce dolacaksa satırın sonuna günü yazılır. Örnek: `W 76% (~Pzt)`. Varışa 24 saatten az kalınca günün bölümü de yazılır: `W 90% (~Pzt sabah)`, `(~bugün akşam)`, `(~bu gece)`. Tahmin işi durdurmaz. Kurallar `docs/usage_mod.md` içindedir.

Hook, ayar veya araç çağrısı değiştirmez. Kurulum, kaldırma ve tasarım notu: ai_agent_rules repo'sunda `docs/usage_mod.md`.
