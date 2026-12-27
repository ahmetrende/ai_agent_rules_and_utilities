# secret-mask

Bash komutunun çıktısındaki tanınan gizli değerleri, Claude görmeden önce gizler. Değerin yerine kuralın adını yazar. Örnek: `[hidden: github]`. Çıktının geri kalanı değişmez.

Gizlenenler: özel anahtar, URL içindeki şifre, `Bearer` token'ı, AWS gizli anahtarı, JWT ve bilinen önekli token'lar (GitHub, GitLab, Slack, Google, `sk-`).

Mod yalnız Bash sonucuna bakar. Read, Grep, MCP ve WebFetch sonuçları değişmez. `ad=değer` biçimindeki metinler gizlenmez, çünkü böyle bir kural çıktıların %5'ini değiştiriyordu.

Shell içindeki kullanım etkilenmez. `TOKEN=$(komut)` değeri almaya devam eder.

Mod hata verirse çıktı aynen geçer. Debug log'a yalnız kuralın adı ve sayı yazılır, değer yazılmaz.

Kuralların listesi, bilinen açıklar ve kapatma: ai_agent_rules repo'sunda `docs/secret_guard.md`, "Komut çıktısı: secret-mask modu" bölümü.
