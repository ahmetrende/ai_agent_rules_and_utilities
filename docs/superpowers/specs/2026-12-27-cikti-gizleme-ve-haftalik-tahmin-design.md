# Komut çıktısında şifre gizleme ve haftalık limit tahmini

Tarih: 2026-12-27. Durum: kullanıcı iki tasarımı da onayladı. Code yazıldı ve iki makineye kuruldu.

İki özellik birbirinden bağımsızdır. Her biri ayrı commit olur. Biri onaylanmazsa öteki yine yapılabilir.

## Kullanıcı kararları

| Karar | Seçim | Tarih |
|---|---|---|
| Gizleme kapsamı | Seçimi kullanıcı Claude'a bıraktı: "buna sen karar ver. çalışma düzenim bozulmasın. ama dogrusunu seç" | 2026-12-27 |
| Limit tahmini | Yalnız haftalık limit | 2026-12-27 |
| Tasarım onayı | İki özellik de yapılacak | 2026-12-27 |
| Tahminin biçimi | Gün, son 24 saatte günün bölümü | 2026-12-27 |
| Oturum beklerken bildirim | Yapılmayacak. Uygulamanın kendi bildirimi yeterli | 2026-12-27 |

# Bölüm A: komut çıktısında şifre gizleme

## Amaç

`secret-guard` komutu çalışmadan önce kontrol eder. Komutun çıktısına bakmaz. Tanımadığı bir komut token yazdırırsa token Claude'a gider ve transcript'te kalır.

Yeni özellik Bash çıktısındaki tanınan gizli değerleri, Claude görmeden önce gizler. Çalışma düzeni bozulmaz: normal çıktı hiç değişmez.

## Ölçüm

Son 14 günün Bash çıktıları, iki makine:

| Kural | Çıktı | Değişecek olan |
|---|---|---|
| Geniş kural (`content_search.py` içindeki `mask()`), yalnız Mac | 38.140 | 1.986 (%5,2) |
| Dar kural, Mac | 38.819 | 9 (%0,02) |
| Dar kural, Linux makinesi | 63.545 | 9 (%0,01) |

Kazanç da küçüktür: 14 günde iki makinede 18 çıktı. Bunların kaçının gerçek şifre olduğuna bakılmadı. 15'i URL içindeki şifredir ve bir kısmı test verisi olabilir.

## Doğrulanan olgular

Denemeler 2026-12-27'de Claude Code 2.1.354 ile, sahte bir değerle yapıldı.

- `PostToolUse` hook'u başarılı komutun çıktısını `updatedToolOutput` ile değiştirebiliyor. Transcript'e değişmiş çıktı yazılıyor, özgün değer yazılmıyor.
- Hook, hata koduyla biten komutun çıktısını değiştiremiyor. `PostToolUseFailure` yalnız `additionalContext` kabul ediyor. Denemede Claude özgün değeri gördü. Mac'te 14 günde 1.379 Bash çağrısı hatayla bitti.
- Mod'un `tool.call` hook'u iki durumda da çıktıyı değiştirebiliyor. Hatalı komutta gizlenmiş metin `{ deny: metin }` ile dönünce çağrı hatalı görünmeye devam ediyor.
- Uzun çıktı bir dosyaya kaydediliyor (denemede 86,9 KB). Claude'un gördüğü önizleme gizleniyor. Kaydedilen dosyada özgün değer kalıyor.
- Python hook'unun boş çalışması Mac'te ortanca 29 ms sürdü. Mod ayrı process açmıyor.

## Yaklaşımlar

1. Mod (önerilen). Hatalı komutları da kapsar. Çağrı başına process açmaz. Kurallar TypeScript ile yazılır ve `mask()` listesinden ayrı durur. Mod'un kapalı olduğu oturumda çalışmaz.
2. `PostToolUse` hook'u. `secret-guard` ile aynı dilde ve yerde durur. Hatalı komutları kapsamaz. Her Bash çağrısına bir process ekler. Mac'te güvenlik taraması process açılışını yavaşlatıyor ve bu, `secret-guard`'da timeout'a yol açmıştı.
3. İkisi birden. Aynı kuralın iki kopyası olur. Mod zaten iki durumu da kapsadığı için ek kazanç yoktur.

## Tasarım

Yeni mod: `local-mods/secret-mask/`. Ayrı mod olmasının nedeni, hatasının `usage` ve `oturum` modlarını etkilememesidir.

Mod yalnız Bash aracının sonucuna bakar. Read, Grep, MCP ve WebFetch sonuçları değişmez.

### Gizlenen değerler

| Ad | Tanınan biçim |
|---|---|
| `private-key` | `BEGIN ... PRIVATE KEY` başlığı ve ardından en az 60 karakter anahtar verisi |
| `url-password` | `şema://kullanıcı:şifre@host` içindeki şifre |
| `bearer` | `Bearer` sözcüğünden sonra en az 20 karakterlik token |
| `aws-secret` | `aws_secret_access_key` veya `SecretAccessKey` adından sonra 40 karakter |
| `github`, `gitlab`, `slack`, `google`, `sk` | Servisin bilinen token öneki ve uzunluğu |
| `jwt` | Üç parçalı JWT |

Code yazılırken iki ayrıntı değişti:

- `private-key` sınırı 200 karakterden 60'a indi. Neden: ed25519 anahtarı 64, EC anahtarı 164 karakterdir ve 200 sınırı ikisini de kaçırıyordu. 14 günlük çıktıda 60-199 karakterlik bir eşleşme yoktu.
- `%40` gibi kodlanmış karakter içeren URL şifresi de gizlenir. `%s` gibi biçim kalıpları gizlenmez.

Gerçek kurallarla sayım: Mac 38.983 çıktının 10'u (%0,026), Linux makinesi 63.626 çıktının 9'u (%0,014). Sınır %0,1 idi.

### Bilerek gizlenmeyenler

- `ad=değer` biçimindeki genel eşleşmeler. Geniş kuralın değiştirdiği 1.986 çıktının yalnız 53 kadarında biçiminden tanınan bir değer vardı. Kalanlar bu tür eşleşmelerdi.
- AWS erişim anahtarının kimliği (`AKIA...`, `ASIA...`). Bu değer tek başına erişim vermez. Anahtar listesi incelenirken gerekir.
- `localhost`, `127.*`, `0.0.0.0` ve `[::1]` adresindeki URL şifresi.
- Kullanıcı adıyla aynı olan URL şifresi. Örnek: `postgres:postgres`.
- Değişken, desen veya yer tutucu olan değer. Örnekler: `$DB_PASS`, `<password>`, `changeme`.

### Claude'un gördüğü metin

Değerin yerine kuralın adı yazılır: `[hidden: github]`. Çıktının geri kalanı aynen kalır.

Çıktıda bir değer gizlendiyse Claude'a şu not eklenir:

```
secret-mask hid 1 value in this output (github). The file or service still has the real value.
Do not write the text "[hidden: ...]" into a file and do not use it in an Edit.
To use the value, pass it between commands in the shell. To see it, ask the user to run the command in a terminal.
```

Not yalnız başarılı komutta eklenir. Hatalı komutun sonucu ek not alamıyor, bu yüzden aynı not hata metninin sonuna yazılır.

Shell içindeki kullanım etkilenmez. `TOKEN=$(komut)` değeri almaya devam eder, çünkü mod yalnız sonucu değiştirir.

### Hata durumları

- Mod hata verirse çıktı değişmeden geçer. Hata debug log'una yazılır. Neden: bu özellik ek bir katmandır, bozulunca bütün Bash çağrılarını durdurmamalı.
- Mod log'a değer yazmaz. Yalnız kuralın adını ve sayıyı yazar.
- Görsel sonuç (`isImage`) değişmez.

### Kalan açıklar

- Uzun çıktının diske kaydedilen dosyası özgün değeri tutar. Claude bu dosyayı Read ile açarsa değer görünür. Bash ile açarsa gizlenir.
- Arka planda çalışan komutun çıktı dosyası da aynı durumdadır.
- Bash bir dosyayı değiştirirse Claude Code dosyanın farkını transcript'e yazar. Mod bu farkı değiştirmez. Claude farkı görmez. 14 günde iki makinede 6 fark, tanınan bir değer içeriyordu.
- Codex oturumları kapsam dışıdır.

### Kurulum

`scripts/install_hooks.sh`, `scripts/hooks_settings.py` ve `scripts/verify.sh` üçüncü mod'u tanır. `docs/secret_guard.md` yeni katmanı anlatır. Açık oturumlar mod'u `/reload-plugins` ile veya yeni oturumda alır.

## Test

Mod testleri:

1. Tablodaki her biçim için bir sahte değer gizlenir ve çıktının geri kalanı aynı kalır.
2. "Bilerek gizlenmeyenler" listesindeki her örnek değişmeden geçer.
3. Gizlenecek değer yoksa mod aldığı sonucu aynen döndürür.
4. Hatalı komutta değer gizlenir ve çağrı hatalı kalır.
5. Read, Grep ve MCP sonucu değişmez.
6. Kural çalışırken hata olursa çıktı aynen geçer.

Kurulumdan önce mod'un kuralları 14 günlük çıktılarda yeniden sayılır. Oran %0,1'i geçerse kurulum durur.

Kabul denemesi: yeni oturumda sahte bir token yazdıran komut çalışır. Claude `[hidden: github]` görür ve transcript'te değer bulunmaz.

# Bölüm B: haftalık limit tahmini

## Amaç

Durum satırı bugün yalnız yüzdeyi gösterir: `5h 6% (02:47) · W 76%`. Kullanıcı haftanın yetip yetmeyeceğini kendisi hesaplar. Yeni özellik, haftalık limit sıfırlanmadan önce dolacaksa zamanını yazar.

Hedef %95'tir, çünkü `usage-limit.sh` işi orada durdurur (`WEEK_STOP2_PCT`).

## Ölçüm

Eski haftalık okumalarla tahmin geriye dönük denendi. Hız, son 24 saatteki artıştan hesaplandı.

| Tahmin edilen süre | Ortanca hata | 10 tahminin 8'inde en çok | En kötü |
|---|---|---|---|
| 0-6 saat | 2,9 saat | 4,0 saat | 11,8 saat |
| 6-12 saat | 5,4 saat | 6,7 saat | 9,3 saat |
| 12-24 saat | 5,4 saat | 9,9 saat | 14,0 saat |
| 24 saatten uzun | 12,9 saat | 15,8 saat | 22,3 saat |

Örnek küçüktür: 2-3 haftalık pencere. Sonuçlar kaba bir ölçü verir.

Pencere başından beri ortalama hız daha kötü çıktı. 24 saat sonrası için ortanca hatası 10 puandı. Son 24 saatin hızında bu hata 1 puandı, ama yalnız 9 okumayla ölçüldü.

Tahmin saati bilmez. 24 saatten uzun tahminde gün de bir kayabilir. `Pzt 06:55` gibi bir saat olduğundan kesin görünür.

## Yaklaşımlar

| Biçim | Örnek | Sonucu |
|---|---|---|
| Gün, son 24 saatte günün bölümü (önerilen) | `W 76% (~Pzt)`, sonra `W 90% (~Pzt sabah)` | Hata payına daha yakın. Bölüm yine de bir kayabilir |
| Her zaman saat | `W 76% (~Pzt 07:00)` | Daha ayrıntılı, ama ortanca 3-13 saat yanılır |

Hız için iki yol denendi: son 24 saat ve pencere başından beri ortalama. Son 24 saat seçildi. Bir gece ile bir gündüzü birlikte kapsar ve hatası daha küçüktür.

## Tasarım

Değişiklik `local-mods/usage/hooks/register.ts` içindedir.

### Veri

Bugünkü geçmiş dosyası son 200 okumayı tutar. Yoğun günde bu 24 saati kapsamıyor: iki dosya 18,8 ve 35,7 saat kapsadı.

Yeni dosya: `<config>/usage-feed/week-<org>_<hesap>.jsonl`. Mod saatte en çok bir satır ekler: ölçüm zamanı, yüzde, sıfırlanma zamanı. Dosya son 48 satırı tutar. İki oturum aynı dosyaya yazar. Mod yazmadan önce dosyayı okur. Son satır bir saatten yeniyse yeni satır eklemez.

### Hesap

1. Mod aynı haftalık pencerenin son 24 saatteki en eski noktasını alır.
2. Nokta en az 12 saat eski değilse tahmin yazılmaz.
3. Hız, iki yüzde arasındaki farkın geçen süreye bölümüdür.
4. Mod %95'e varış zamanını bu hızla hesaplar.
5. Yüzde pencere içinde 2 puandan çok düşmüşse düşüşten önceki noktalar kullanılmaz. Haftalık sayaç 2026-12-25'te böyle düşmüştü.

%95 eşiği `usage-limit.conf` dosyasındaki `WEEK_STOP2_PCT` değerinden okunur. Dosya okunamazsa 95 kullanılır.

### Durum satırı

Tahmin yalnız şu koşulların hepsi sağlanınca görünür:

- Haftalık yüzde eşiğin altında.
- Hız sıfırdan büyük.
- Varış zamanı sıfırlanmadan en az 6 saat önce. Bu pay, tahminin hatası kadardır. Payın içindeki tahmin satırı bir açıp bir kapatırdı.

Biçim:

- Varışa 24 saatten çok varsa yalnız gün: `W 76% (~Pzt)`.
- 24 saatten az varsa gün ve bölümü: `W 90% (~Pzt sabah)`.
- Aynı gün içindeyse `bugün`: `W 92% (~bugün akşam)`. Gece için `bu gece`.
- Bölümler: sabah 06-12, öğlen 12-18, akşam 18-24, gece 00-06. Saat dilimi Türkiye saatidir (UTC+3).
- Gün 06:00'da başlar. Pazartesi 03:00 `Paz gece` diye yazılır. `Pzt gece` yazsaydı pazartesi akşamından sonrası sanılabilirdi.

Tahmin satırın sonunda durur. Dar SSH penceresinde satır kesilirse yalnız tahmin kaybolur, bugünkü bilgiler kalır.

Tahmin yoksa satır bugünkü gibi kalır. `usage-limit.sh` değişmez. Tahmin hiçbir işi durdurmaz.

## Test

1. Son 24 saatte sabit hızla artan yüzde doğru günü verir.
2. Limit sıfırlanmadan önce dolmuyorsa satır değişmez.
3. 12 saatten kısa geçmişte tahmin yazılmaz.
4. Yüzde düşünce düşüşten önceki noktalar kullanılmaz.
5. Başka pencerenin noktaları kullanılmaz.
6. Gün bölümü sınırları (05:59 ve 06:00), `bugün` ve `bu gece` doğru yazılır.
7. Bozuk satırı olan dosya okunur, bozuk satır atlanır.
8. İki oturum bir saat içinde tek satır yazar.

Kabul denemesi: kurulumdan 12 saat sonra, haftalık hız yüksekse satırda tahmin görünür.

# Kabul denemesi

2026-12-27, Linux makinesi, Claude Code 2.1.354, `claude -p`, kurulu mod, sahte token:

- Başarılı ve hatalı komutta Claude `[hidden: github]` gördü. Hatalı komut hatalı kaldı.
- Alt agent'ın Bash sonucu da gizlendi.
- Üç transcript'in hiçbirinde özgün değer yoktu.

# Doğrulanmayanlar

- Gizlenmiş çıktının Desktop ekranında nasıl göründüğü. Transcript'e bakıldı, ekrana bakılmadı.
- Tahminli satırın SSH oturumunda kesilip kesilmediği.
- Tahminin canlı oturumda göründüğü. Nokta dosyası kurulumda boştur, ilk tahmin en erken 12 saat sonra gelir.

# Kapsam dışı

- 5 saatlik limit tahmini. Eski okumalarda en kötü 29 puan yanıldı.
- Read çıktısını gizlemek. Claude gizlenmiş satırı doğru düzenleyemez.
- MCP sonuçlarını gizlemek. Mac'te 14 günde 17.682 çağrının 7'sinde gerçek görünen bir eşleşme vardı.
- Eski transcript'lerdeki değerleri silmek.
