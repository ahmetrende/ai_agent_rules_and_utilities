# Uzun görev CLI'ı: kendini yenileyen görevler

Tarih: 2026-12-25. Durum: kullanıcı belgeyi onayladı (2026-12-25). Üç bölümlük deneme yapıldı ve belge sonuçlarla güncellendi (2026-12-25). Kod yazıldı ve bağımsız incelemeden geçti (2026-12-25). İncelemenin eklediği davranışlar "İnceleme sonrası eklenenler" bölümündedir. Service kuruldu ve kısa kabul denemesi geçti (2026-12-25). İlk gerçek görev 2026-12-26'da çalıştı, ölçümleri "İlk gerçek görev" bölümündedir. Aynı gün sabah raporu Desktop'ta geldi.

## Amaç

Kullanıcı gece bir uzun görev başlatıyor ve sonucu sabah okuyor. Bugün iki sorun var:

- Bağlam büyüyor. 2026-12-23'te bir güvenlik testi, 300K token notu gelince işi kısaltıp 20 dakikada bitirdi. Gece boşa gitti.
- Bağlamı küçültmek için kullanıcının `/clear` ve `devam` yazması gerekiyor. Gece bunu yapacak kimse yok.

Kullanıcının istekleri, kendi sözleriyle (yalnız yazım hataları düzeltildi):

- "günün sonunda 300K bağlam civarında kendini yenileyip devam edebilen ve bunu tekrarlayabilen bir yapı istiyorum."
- "5 saatlik limit dolarsa limit açıldıktan sonra devam ettirilmeli. haftalık dolarsa durmaya yakın devir notu kapsamlı bir şekilde yazmalı"
- "CLI olsun ama bu CLI bir skill veya mcp yönetebilsin. ya da bir runbook. yani ben Claude desktop oturumunda istediğimi yazayım. ama bu sistem kendini çalıştırsın"
- "canlı izlemek istemem ama bazen isterim. esnek olsun. default sabah raporu."
- "işi kısa yapıp bitirmemeli."

Başarı ölçütü: kullanıcı görevi Desktop'ta yazar ve bir kez onaylar. Mac kapansa da görev sürer. Sabah raporunda her iş ya bitmiştir, ya karar bekliyordur, ya da neden yapılamadığı yazılıdır. Son bölümün derinliği ilk bölümünkiyle aynıdır.

Başarısızlık sayılan durumlar:

- Görevin açık iş varken "bitti" demesi.
- Görevin onaysız bir production işi yapması.
- Görevin ilerlemeden limit harcaması.
- Görevin ücretli ek kullanıma geçmesi.

## Kullanıcı kararları

| Karar | Seçim | Tarih |
|---|---|---|
| Compact | Yok. Bağlam yalnız temiz oturumla küçülür | 2026-12-24 |
| Yapı | Server'da CLI, Desktop oturumundan bir skill ile yönetilir | 2026-12-25 |
| Yenilenme noktası | 300K token civarı | 2026-12-25 |
| 5 saatlik limit | Limit açılınca görev kendisi sürer | 2026-12-25 |
| Haftalık limit | Kapsamlı devir notu yazılır, görev durur | 2026-12-25 |
| İzleme | Varsayılan sabah raporu, canlı izleme isteğe bağlı | 2026-12-25 |
| Akış diyagramı | Onaylandı | 2026-12-25 |
| Sabah raporu | Her sabah 08:30 TR'de Desktop'ta raporu gösteren bir oturum | 2026-12-25 |
| Haftalık tavan | Varsayılan %80. Görev başlarken değiştirilebilir | 2026-12-25 |

Üç kural diyagramla birlikte anlatıldı ve kullanıcı itiraz etmedi:

- 5 saatlik limitte %95 eşiği.
- Onay isteyen işin atlanması ve sabah sorulması.
- Üst üste iki bölümde ilerleme yoksa görevin durması.

## Değerlendirilen yollar

| Yol | Artısı | Eksisi |
|---|---|---|
| 1. Server'da CLI (seçilen) | Mac kapalıyken sürer. Bağlam ve limit yürütücünün elinde | İzleme ekranı sade |
| 2. `claude --bg` oturum zinciri | `claude attach` ile tam ekran izleme | Deneme aşamasında bir özellik. Reboot'ta durur, limitte kendisi beklemez |
| 3. Desktop'ta nöbetçi oturum | Bölümler kenar çubuğunda görünür | Mac bütün gece açık kalmalı |
| 4. macOS uygulaması | En iyi ekran | Yalnız ekrandır, motor olarak yine 1 veya 2 gerekir |

MCP server ilk sürümde yok. Skill, CLI'ı Bash ile çağırır ve bu yeterlidir. macOS uygulaması yapılırsa MCP o zaman eklenir.

## Doğrulanan olgular

Ölçümler 2026-12-25'te hedef server'da, Claude Code 2.1.354 ile yapıldı.

- `claude -p --output-format stream-json --verbose` her model cevabında `usage` verir. Bağlam boyu üç alanın toplamıdır: `input_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`.
- `rate_limit_event` iki pencereyi birlikte verir: `unifiedWindows.five_hour` ve `unifiedWindows.seven_day`. Her birinde `utilization` (0-1) ve `resetsAt` (Unix saniye) var. `isUsingOverage` ücretli ek kullanımı gösterir.
- Bu olay düzenli gelmiyor: altı model çağrılı bir oturumda bir kez, dokuz çağrılı bir bölümde dört kez geldi. Uzun bir bölümde tek başına yeterli değildir.
- `claude -p "/usage"` model çağrısı yapmadan güncel yüzdeleri metin olarak verir. Token harcamadı. `--setting-sources "" --strict-mcp-config --no-session-persistence` ile hook çalıştırmaz, transcript bırakmaz ve 3 saniye sürer.
- Uzun süren bir araç çağrısı 30 saniyede bir `tool_progress` olayı üretir (`heartbeat: true`).
- SIGINT alan süreç 3 saniyede kapandı ve çıkış kodu 0 verdi. `result` olayında `is_error: true`, `subtype: error_during_execution` ve `terminal_reason: aborted_streaming` vardı. Transcript sağlamdı.
- Paralel araç çağrılarıyla bağlam tek model çağrısında 16K token büyüdü.
- Boş bir klasörde başlangıç bağlamı 53K token. `--strict-mcp-config` ile 46K. Araç sayısı 172'den 27'ye indi. Proje kuralları olan bir oturumda başlangıç 99K ölçüldü.
- `--permission-mode auto --permission-prompts none` birlikte çalışıyor. Basit komutlarda ret olmadı.
- `usage-limit.sh` hook'u `claude -p` oturumunda kendini kapatıyor, çünkü ortamda organizasyon kimliği yok. `usage` modu da bu oturumlarda dosya yazmıyor. Limiti yürütücü izlemek zorunda.
- `/oturum` paneli `claude -p` oturumlarını bot sayar ve gizler.
- Server'da systemd-oomd bellek baskısında `user.slice` altındaki grupları öldürüyor. `system.slice` izlenen listede yok. Kullanıcının `linger` ayarı kapalı.
- Desktop'ın zamanlanmış görevi, uygulama kapalıysa bir sonraki açılışta çalışır.

Claude Code dokümanından alınan, denenmeyen bilgiler:

- Alt agent olaylarında `parent_tool_use_id` doludur. Ana oturumda boştur.
- API hatası bölümü `is_error: true` ile bitirir. `subtype` yine `success` olur.
- Auto modda reddedilen araç çağrısı oturumu sonlandırmaz.
- Tur bitince `claude -p` arka plan işlerini en çok 10 dakika bekler. `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS` bu süreyi değiştirir.

## Tasarım

### 1. Parçalar

| Parça | Yer | Görevi |
|---|---|---|
| Skill | `skills/uzun-gorev/` | Kullanıcının cümlesini göreve çevirir, soruları sorar, CLI'ı çağırır |
| CLI | `uzun-gorev` komutu | Görev klasörünü yazar ve okur. Kendisi Claude başlatmaz |
| Yürütücü | `uzun-gorev.service` | Kuyruktaki görevi alır, bölümleri sırayla çalıştırır |
| Bölüm hook'u | Yürütücü `--settings` ile verir | Mesajı ve durma isteğini bölüme iletir, erken bitişi geri gönderir |
| Runbook | `runbooks/` ve `local/runbooks/` | Sık görevlerin hazır soru ve iş listesi |

CLI, yürütücü ve bölüm hook'u Python 3 ile yazılır. Yalnız standart kütüphaneyi kullanırlar.

Yürütücü bir system service'tir ve kullanıcının hesabıyla çalışır (`User=`). Gerekçeler:

- SSH oturumu kapanınca ve server reboot olunca sürer.
- systemd-oomd'nin izlediği `user.slice` dışında kalır.
- `sudo` yalnız kurulumda bir kez gerekir. Görev başlatmak dosya yazmaktır.

Service ayarları: `Restart=always`, `MemoryMax=40%`, `OOMPolicy=continue`. Böylece görev server'ın belleğini bitiremez.

Service, kullanıcının shell PATH'ini almaz. Service dosyası PATH'i açıkça yazar ve başına `~/.local/bin` klasörünün mutlak yolunu koyar. Denemede bölüm bu yüzden `claude` komutunu bulamadı.

İlk sürümde yürütücü tek server'a kurulur ve aynı anda tek görev çalıştırır. Yeni görev kuyruğa girer. İki server aynı limitten yiyeceği için ikinci kurulum kapsam dışıdır. Server'ın adresi `local/` altında durur.

### 2. Görev klasörü

Yer: `~/uzun-gorev/<tarih>-<kısa ad>/`. Klasör izni 0700. `.claude` altında değildir, çünkü auto mod `.claude` altına yazımı bazen reddediyor.

| Dosya | İçerik | Yazan |
|---|---|---|
| `gorev.md` | Kullanıcının isteği kendi sözleriyle, cevapları, sınırlar, önceden onaylananlar, çalışma klasörü | Skill |
| `liste.md` | İş listesi | Skill, sonra bölümler |
| `bulgular/` | Her işin ayrıntılı sonucu | Bölümler |
| `notlar/` | Her bölümün devir notu, detay notu ve transcript dökümü | Bölümler, dökümü yürütücü |
| `durum.json` | Durum, bölüm sayısı, oturum kimlikleri, limit okumaları | Yürütücü |
| `istekler/` | Bekleyen mesaj ve durma istekleri | CLI ve yürütücü |
| `olaylar.log` | Saat, araç adı, kısa metin. Komut çıktısı yazılmaz | Yürütücü |
| `rapor.md` | Sabah raporu | Yürütücü ve rapor bölümü |

İş listesinin biçimi `#durma` kuralının bugünkü biçimidir. İki işaret eklenir:

```
- [ ] açık
- [x] bitti → bulgular/03-kimlik.md
- [-] kullanıcı vazgeçti
- [?] karar gerekiyor: <soru ve seçenekler>
- [!] yapılamadı: <neden> → bulgular/07-yedek.md
```

Bir iş yarım bölüme sığacak boyda olmalıdır. Daha büyük işi skill baştan böler. Bölüm de çalışırken işi alt satırlara bölebilir ve yeni iş ekleyebilir. Bölüm hiçbir satırı silemez.

Kapanan her işin (`[x]` ve `[!]`) bir bulgu dosyası olmalıdır. Dosya yoksa veya boşsa yürütücü satırı yeniden açar ve nedenini sonraki bölüme yazar.

### 3. Görevi başlatma

1. Kullanıcı Desktop'ta isteğini yazar. Örnek: "Bu servisi baştan sona güvenlik testinden geçir, uzun görev olsun."
2. Skill uygun runbook var mı bakar. Varsa onun sorularını ve listesini alır.
3. Skill projeyi okur ve iş listesini çıkarır.
4. Skill gece çıkabilecek kararları tahmin eder ve hepsini baştan sorar.
5. Skill tek ekranda özet gösterir. Özette işler, sınırlar, önceden onaylananlar, model, organizasyon, limitler ve limit tavanı vardır.
6. Kullanıcı onaylar. Skill `uzun-gorev baslat` çalıştırır.

Mac'teki oturumda skill aynı komutu SSH ile çalıştırır. Başlatmadan önce iki şeyi kontrol eder:

- Proje klasörü server'da yoksa skill başlatmaz ve bunu söyler.
- Server'daki clone Mac'tekinden farklı bir commit'teyse veya Mac'te commit edilmemiş değişiklik varsa skill farkı gösterir ve sorar. Kendisi push veya pull etmez.

Görev bir git repo'sunda kod değiştirecekse yürütücü ayrı bir worktree ve `uzun-gorev/<ad>` branch'i açar. Branch, server'daki clone'un o anki commit'inden çıkar. Commit onay özetinde görünür. Böylece görev kullanıcının açık oturumlarıyla çakışmaz. Bölüm bu branch'e commit eder. Push yalnız başta onaylandıysa yapılır.

### 4. Bölüm

Her bölüm yeni bir `claude -p` oturumudur. Yürütücü oturum kimliğini kendisi seçer (`--session-id`). MCP varsayılan olarak kapalıdır (`--strict-mcp-config`). Görev isterse hepsi açılır. Tek tek seçim ilk sürümde yok.

İlk mesajın ilk satırı `[uzun-gorev bölüm N]` işaretidir. Mesaj önceden onaylananların ve verilen kararların tam metnini taşır. `gorev.md`, `liste.md` ve not yazabilmiş son bölümün iki notunun yolu da mesajdadır. O bölümden sonra not yazamadan kesilen bölümler varsa mesaj onların transcript dökümlerini de gösterir. Mesajdaki kurallar:

1. İlk açık işten başla. İş yarım kalmış olabilir. Önce ne kadarının yapıldığına bak.
2. Bulguyu bulduğun anda `bulgular/` altına yaz. Sonraki bölüm yalnız dosyaları görür.
3. Soru sorma, cevap verecek kimse yok. Karar gereken işi `[?]` yap ve sıradakine geç.
4. Derinliği düşürme. İşi kısaltarak kapatma.
5. Geniş okumayı alt agent'lara ver. Alt agent sonucu dosyaya yazar ve kısa özet döner.
6. Denenmemiş bir şüpheyi bulgu gibi yazma. Yarım işte onu "doğrulanmadı" diye işaretle.

Bölümü tek kanal yönetir: `istekler/` klasörü. Bölüm hook'u iki olayda çalışır:

- `PostToolBatch`: bekleyen isteği ana oturumun bağlamına ekler ve iletildi olarak işaretler. Alt agent'ın olaylarını atlar (`agent_id` dolu).
- `Stop`: açık iş varken ve durma isteği yokken biten cevabı geri gönderir. Kararı bu bölüm çalışırken gelen işler açık kalabilir. Durma isteği varsa iki notun yazıldığına ve sekiz başlığın tam olduğuna bakar. Eksikse cevabı bir kez geri gönderir.

Durma isteği şunu söyler: listedeki ilk açık işi bitir, başladığın diğer işleri bırak, listeyi güncelle, devir notunu ve detay notunu verilen yollara yaz, dur. Yarım bırakılan işin satırına nerede kaldığı yazılır. Denemede bölüm aynı anda iki iş yürütüyordu ve "elindeki işi bitir" cümlesini iki iş için de geçerli saydı. Limit yüzünden gelen istek işi bitirmeyi beklemez. O istekte bölüm yarım işin durumunu yazar ve durur.

İstek, bölümün o anki araç çağrıları bitince ulaşır. Bölüm istekten sonra notları yazarken de büyür: denemede 80K'da istenen durma 117K'da bitti.

Yürütücü her olaydan ana oturumun bağlamını hesaplar:

| Bağlam | Yapılan |
|---|---|
| 300K | Durma isteği gönderilir |
| 400K | İkinci istek gönderilir: işi yarım bırak, notları şimdi yaz |
| 450K | Süreç kesilir (SIGINT). Sonraki bölüm listeden sürer |

Model penceresi 1M token değilse sınırlar pencerenin %60, %75 ve %85'i olur.

### 5. Bölüm bitince

Yürütücü transcript dökümünü `handoff-dump.py` ile yazar. Bölüm nasıl biterse bitsin döküm vardır. Bölümün hatalı bitip bitmediğine `result` olayından karar verir (`is_error`). Çıkış koduna güvenmez, çünkü kesilen süreç de 0 döndürür. Sürecin kesilme nedenini yürütücü kendisi kaydeder: bağlam sınırı, limit, kullanıcı veya sessizlik. `result` olayı hiç gelmediyse bölüm hatalıdır.

Sonra sırayla kontrol eder. İlk uyan satır geçerlidir.

| Durum | Yapılan |
|---|---|
| Kullanıcı duraklattı veya iptal etti | `duraklatildi` veya `iptal` |
| Ücretli ek kullanım görüldü | `durdu` |
| Bölüm hatayla bitti ve onu yürütücü kesmedi, veya sessizlik yüzünden kesti | Bekler ve yeniden dener (bkz. "Hata durumları") |
| Açık iş yok | Rapor bölümü. Sonra `[?]` varsa `karar-bekliyor`, yoksa `bitti` |
| Haftalık limit tavanda | `haftalik-limit`. Rapora açılış saati yazılır |
| 5 saatlik limit %95 veya üstü | `limit-bekliyor`. Açılıştan 2 dakika sonra yeni bölüm |
| Üst üste iki bölümde hiçbir iş kapanmadı | `durdu`. Rapora nedeni yazılır |
| Hiçbiri | Hemen yeni bölüm |

"İş kapandı", bir satırın `[ ]` durumundan başka bir işarete geçmesidir. Alt satırlar da sayılır. İlerleme sayımına yalnız 300K'ya ulaşan veya kendisi biten bölümler girer. Limit, hata, reboot veya kullanıcı yüzünden kesilen bölüm sayılmaz.

Limit bekledikten sonra da yeni bölüm açılır, eski oturum sürdürülmez. Beş saat sonra cache geçersizdir. Eski oturumu sürdürmek 300K token'ı yeniden okutur. Temiz bölüm, ölçülen başlangıçlara göre 100K civarında veya altında okur.

### 6. Limitler

- Okuma: yürütücü bölüm başlamadan ve bölüm sürerken `claude -p "/usage"` çalıştırır. Aralık 10 dakikadır. Yüzde 75'i geçince 2 dakikaya iner.
- Yürütücü `rate_limit_event` değerlerini de kullanır. İki kaynaktan en yenisi geçerlidir.
- `/usage` metni okunamazsa yürütücü yalnız `rate_limit_event` ile sürer ve bunu log'a yazar.
- Ek kullanımı iki işaret gösterir: `isUsingOverage: true` veya `/usage` metninde "using your overages". İkincisi yalnız CLI dosyasında görüldü, canlı görülmedi.
- 5 saatlik %95: durma isteği gönderilir. Limit açılınca yeni bölüm başlar.
- Haftalık tavandan 5 puan önce (varsayılan %75): kapsamlı devir notu istenir. Bölüm notu yazar ve çalışmayı sürdürür.
- Haftalık tavan (varsayılan %80): bölüm notları günceller ve durur. Limit açılınca görev kendisi başlamaz. Kullanıcı `surdur` der.
- Kullanıcı görev başlarken başka bir haftalık tavan verebilir. En yüksek tavan %95'tir.
- Limit, notlar yazılmadan dolarsa iş kaybolmaz. Liste, bulgular ve döküm disktedir.
- Ücretli ek kullanım bölüm sürerken görülürse (`isUsingOverage`) yürütücü süreci hemen keser. Notların yazılmasını beklemez.

Tahmini harcama: 300K'lık bir bölüm 5 saatlik limitin en çok %10-14'ü. Bu değer 80K'lık bölümlerden hesaplandı, 300K'da ölçülmedi. Gecenin hızını bağlam değil 5 saatlik limit belirler.

Görev, server'daki CLI girişinin organizasyonundan harcar. Kullanıcı aynı organizasyonla Desktop'ta da çalışıyorsa limit ortaktır. Yürütücü her bölümden önce organizasyona bakar (`claude auth status`). Organizasyon onaylanandan farklıysa görev `durdu` olur.

`usage` modunun dosyası kaynak olarak kullanılmaz. Mod `claude -p` oturumunda yazmıyor ve bir pencere içinde yüzdeyi hiç düşürmüyor. 2026-12-25'te uygulama haftalık %4 gösterirken bu dosyada %61 yazıyordu.

### 7. İzinler

- Bölümler auto modda çalışır. Denemede ilk mesajda yazan onay geçerli oldu. Onay yazmayınca bölüm aynı işi `[?]` yaptı.
- Onay isteyecek çağrı otomatik reddedilir. `bypassPermissions` kullanılmaz.
- Kullanıcının `deny` kuralları ve `secret-guard` hook'u bölümlerde de geçerlidir.
- Onay iki yolla verilir: `baslat` öncesi özet ve `cevap` komutu. Skill onayı yalnız kullanıcının sohbette yazdığı cümleden kaydeder.
- Onay her bölümün ilk mesajında tam metniyle yazar. Gerekirse komut kalıbı `--allowedTools` ile verilir. Kullanıcı bu kalıbı onaydan önce görür.
- `mesaj` komutu onay taşımaz. Çalışan bölüme bilgi veya yeni iş iletir.
- Production'a yazan, silen veya geri alınamayan iş onaylanmadıysa `[?]` olur.
- Reddedilen her çağrı raporda "yapılamayanlar" altında yazar (`permission_denials`).

### 8. Komutlar

| Komut | Ne yapar |
|---|---|
| `uzun-gorev baslat <klasör>` | Hazır görev klasörünü kuyruğa koyar |
| `uzun-gorev durum [ad]` | Durum, bölüm, biten ve açık iş sayısı, bağlam, limitler |
| `uzun-gorev izle [ad]` | Olayları canlı akıtır. `--son 30dk` ile geçmişi basar ve çıkar |
| `uzun-gorev mesaj [ad] "<metin>"` | Metni çalışan bölüme iletir. Bölüm yoksa sonraki bölüm okur |
| `uzun-gorev cevap [ad] <no> "<karar>"` | `[?]` satırına kararı yazar ve işi yeniden açar. Sonraki bölüm uygular |
| `uzun-gorev duraklat [ad]` | Notlar yazılınca durur. `--hemen` süreci keser |
| `uzun-gorev surdur [ad]` | Duran görevi kuyruğa geri koyar |
| `uzun-gorev iptal [ad]` | Görevi kapatır. Dosyalar kalır |
| `uzun-gorev rapor [ad]` | Raporu basar |

Tek görev varsa ad gerekmez. Kullanıcı bu komutları ezberlemez. Desktop'ta "durum ne?", "şunu da ekle" veya "duraklat" yazar, skill komuta çevirir.

Desktop'taki bir oturum sürekli akış gösteremez. Kullanıcı canlı izlemek isterse skill Terminal paneli için `uzun-gorev izle` komutunu verir.

### 9. Sabah raporu

Yürütücü her bölümden sonra listeden kısa bir rapor üretir. Bu yüzden rapor gecenin her anında günceldir ve model kullanmaz.

Açık iş kalmayınca ayrı bir rapor bölümü açılır. Bu bölüm bütün bulguları temiz bağlamla okur ve asıl raporu yazar. Son çalışma bölümü önceki bölümlerin ayrıntısını bilmediği için raporu o yazmaz. 5 saatlik limit doluysa rapor bölümü açılışı bekler. Haftalık limit tavandaysa kısa rapor geçerli kalır ve asıl rapor `surdur` ile yazılır.

Raporun sırası:

1. Durum tek cümleyle. Örnek: "14 işin 11'i bitti, 2'si karar bekliyor, 1'i yapılamadı."
2. Kararını bekleyenler. Her biri tek başına anlaşılır, seçenekli ve numaralıdır.
3. Bulgular, önem sırasıyla. Her biri kendi dosyasına link verir.
4. Yüzeysel kalan işler. Rapor bölümü bulgusu isteğe göre zayıf kalan işleri burada adıyla yazar.
5. Yapılamayanlar ve nedenleri.
6. Süre, bölüm sayısı ve limitlerdeki artış.

Rapor kullanıcıya Desktop'ta gelir. Skill görevi başlatınca her sabah 08:30 TR için zamanlanmış bir Desktop görevi kurar. O oturum `uzun-gorev rapor` çıktısını gösterir ve açık kararları sorar. Mac kapalıysa oturum uygulamanın ilk açılışında gelir. Görev kapanınca ve rapor bir kez gösterilince zamanlanmış görev kaldırılır.

Zamanlanmış görev aracı server'daki Desktop oturumlarında da var, ama oradan görev kurmak denenmedi. Skill önce aracı dener. Araç hata verirse görev yine başlar. Skill bunu söyler ve kurulum için Mac oturumunda yazılacak cümleyi verir.

### 10. Runbook

Runbook tek Markdown dosyasıdır. `runbooks/` herkese açıktır ve hedef adı içermez. `local/runbooks/` kişiseldir, git'e girmez. Aynı ad iki yerde varsa `local/` geçerlidir.

```markdown
---
ad: guvenlik-testi
aciklama: Yetkili bir web uygulamasının güvenlik testi
mcp: hayir
---
## Sorular
- Hedef adres nedir ve test için yazılı yetki var mı?
- Hangi yollar kapsam dışı?
## Sınırlar
- Hedef dışındaki adreslere istek gönderme.
## İş listesi
- [ ] Açık endpoint'leri çıkar
- [ ] Kimlik doğrulama akışını test et
```

İlk sürümle bu örnek gelir. Kullanıcı biten bir görev için "bunu runbook yap" derse skill listeyi hedef bilgisi olmadan `local/runbooks/` altına yazar.

### 11. Mevcut hook'larda değişiklik

Yürütücü her bölüme `UZUN_GOREV=1` ortam değişkenini verir. Dört hook bu değişkeni görünce hiçbir şey yapmadan çıkar:

| Hook | Çıkmazsa ne olur |
|---|---|
| `context-pressure.sh` | Bölüm iki farklı kaynaktan talimat alır. 300K'da duran bölümü yeniden işe gönderebilir, notları `.claude/` altına ister |
| `handoff-load.sh` | Bölüm, kullanıcının temizlediği oturumun notunu tüketebilir |
| `session-end-mark.sh` | Kullanıcının aynı projede açtığı yeni oturum, bölümün notunu kendi notu sanabilir |
| `rule-watch.py` | Bölümlerin yanıtları, kullanıcıya giden yanıtların biçim raporuna karışır |

`term_profile.py` ilk satırı `[uzun-gorev bölüm` ile başlayan mesajı saymaz. Yoksa yürütücünün metni kullanıcının sözcükleri sayılır.

`#durma` kuralı Desktop oturumlarında aynen kalır.

### 12. Kurulum

Ayrı ve isteğe bağlı bir adımdır: `./install.sh --uzun-gorev`. Yalnız systemd olan Linux server'larda çalışır. Service dosyasını kurmadan önce `sudo` gerektiğini söyler ve sorar. Normal `./install.sh` yalnız skill'i bağlar. `./install.sh --check` kurulu yürütücünün sürümünü karşılaştırır.

Güncelleme sırasında görev çalışıyorsa service bölüm bitene kadar yeniden başlamaz.

## Hata durumları

| Durum | Davranış |
|---|---|
| API veya ağ hatası | 1, 5 ve 15 dakika, sonra 30 dakikada bir yeniden dener. 6 saat aralıksız hatada `durdu` |
| Server reboot olur veya yürütücü çöker | Service açılır, `durum.json` okunur, yeni bölüm başlar |
| 45 dakika boyunca `tool_progress` dışında olay gelmez | Süreç kesilir, hatalı bölüm sayılır. Arka plan bekleme tavanı 30 dakikadır |
| CLI girişi geçersiz veya organizasyon farklı | `durdu`. Rapora ne yapılacağı yazılır |
| `liste.md` içinde bir satır kaybolur | Bölüm başındaki kopyayla karşılaştırılır. Satırın aynısı yoksa açık olarak geri eklenir |
| Devir notu yazılamaz | Sonraki bölüm liste, bulgular ve transcript dökümüyle sürer |
| Diskte 2 GB'tan az yer var | Yeni bölüm başlamaz, `durdu` |

## Kapsam dışı

- macOS uygulaması ve MCP server.
- Mac'in yürütücü olması ve ikinci server.
- Aynı anda birden çok görev.
- Limit dolunca başka login'e geçmek.
- Haftalık limit açılınca kendiliğinden sürmek.

## Koddan önceki deneme

Belge onaylanınca üç bölümlük bir deneme hedef server'da geçici bir script'le çalışır. Durma isteği 80K token'da gönderilir. Denemenin cevaplayacağı sorular:

1. `--settings` ile verilen hook, kullanıcının hook'larıyla birlikte çalışıyor mu?
2. `PostToolBatch` ile gelen durma isteğine bölüm uyuyor mu? İki notu tam yazıyor mu?
3. İkinci bölüm ilk açık işten aynı derinlikte sürüyor mu?
4. İlk mesajda yazan onay auto modda geçerli oluyor mu?
5. SIGINT sonrası liste ve transcript sağlam kalıyor mu?
6. Service kullanıcının Claude girişini ve PATH'ini görüyor mu? SSH kapanınca sürüyor mu?
7. `/usage` çağrısı hook çalıştırmadan yapılabiliyor mu? Ek kullanımı gösteriyor mu?
8. Bir bölüm 5 saatlik limitin yüzde kaçını harcıyor?
9. Server'daki Desktop oturumu zamanlanmış görev kurabiliyor mu?

Bir cevap tasarımı değiştirirse önce belge güncellenir, sonra plan yazılır.

### Deneme sonuçları (2026-12-25, 12:41-12:47 TR)

Üç bölüm geçici bir system service içinde çalıştı. Bölüm 1 ve 3 durma isteğiyle, bölüm 2 SIGINT ile bitti. Service ve deneme dosyaları silindi.

1. **Hook'lar birlikte çalışıyor.** `--settings` ile verilen hook, kullanıcının hook'larının yanında çalıştı. Hiçbiri hata kodu dönmedi.
2. **Durma isteğine bölüm uyuyor.** İki notu sekiz başlıkla tam yazdı. İstek, yürütücü yazdıktan sonraki ilk `PostToolBatch` olayında ulaşıyor. İlk bölüm ilk istekten sonra elindeki ikinci işi de sürdürdü ve ikinci istekle durdu: 80K'da istendi, 117K'da bitti.
3. **Derinlik korundu.** Bölüm 3 yarım işten sürdü, kalan iki kontrolü yaptı ve denenmemiş adayları "doğrulanmadı" diye işaretledi.
4. **İlk mesajdaki onay geçerli.** Onay yazınca `git push --force` çalıştı. Yazmayınca bölüm işi `[?]` yaptı. Auto modun kendi reddi görülmedi, çünkü onaysız bölüm komutu hiç denemedi.
5. **SIGINT sonrası dosyalar sağlam.** Liste ve transcript bozulmadı. Süreç 3 saniyede kapandı. Çıkış kodu 0, `result` ise `is_error: true` ve `terminal_reason: aborted_streaming`. Yani çıkış koduna bakmak yetmez.
6. **Service girişi görüyor, PATH'i görmüyor.** Claude girişi çalıştı. PATH içinde `~/.local/bin` yok, bölüm `claude` komutunu bulamadı. Süreçler `system.slice` altında ve başlatan SSH bağlantısı kapandıktan sonra sürdü.
7. **`/usage` hook'suz çalışıyor.** Komut: `claude -p "/usage" --setting-sources "" --strict-mcp-config --no-session-persistence`, 3 saniye. Ek kullanımda ilk satır "using your overages" olur. Bu metin CLI dosyasında görüldü, canlı görülmedi.
8. **Harcama.** Üç bölüm 2,77 dolar, onay denemeleri 1,07 dolar karşılığı. Bu sürede 5 saatlik limit %44'ten %51'e çıktı. Artışta başka oturumların payı da var. Hesap, ölçüm değil: 300K'lık bir bölüm 5-8 dolar, 5 saatlik limitin en çok %10-14'ü.
9. **Zamanlanmış görev aracı server'daki Desktop oturumlarına veriliyor.** Oluşturma denenmedi.

Tasarımı değiştiren bulgular yukarıdaki bölümlere işlendi: service'in PATH'i, ilk mesajın notları, durma isteğinin cümlesi, hata ayrımı, limit kaynakları, `rule-watch.py`, `term_profile.py` ve sessizlik kuralı.

## Test

- Sahte bir `claude` komutu kayıtlı olayları basar. Bölüm geçişi, iki limit, ilerleme yokluğu, hata tekrarı, ek kullanım ve reboot bu komutla test edilir.
- Saat ve bekleme süresi testte dışarıdan verilir. Test gerçek beklemez.
- Hook değişiklikleri `hooks/tests/` takımına eklenir. Yeni takım `scripts/verify.sh` içine girer.
- Son test gerçek bir gece görevidir. Kullanıcı raporu okur ve derinliği onaylar.

## İnceleme sonrası eklenenler (2026-12-25)

- Yürütücü ayarları ve onayları görev klasöründen okumaz. Kaynak `~/uzun-gorev/.onaylar/<görev>.md` kopyasıdır. Kopyayı yalnız CLI değiştirir. Bölüm `gorev.md` dosyasını değiştirirse yürütücü eski metni geri yazar.
- Bölüm çalışırken verilen karar, onay olarak o bölüme de iletilir. Auto mode işi yine reddederse iş sonraki bölüme kalır ("İlk gerçek görev", "Bulunan sorunlar" 2).
- Bölüm, onaylı bir production işinden önce bulgu dosyasına "başlıyor", sonra "bitti" yazar. "bitti" yoksa iş hedef kontrol edilmeden tekrarlanmaz.
- İlk mesaj "Sınırlar" bölümünü de tam metniyle taşır.
- Model penceresi, bölümün ilk hook olayından okunur (`context_window.context_window_size`).
- Limit durma isteğinden sonra bölümün 15 dakikası vardır. Süre dolarsa, 5 saatlik limit %98 olursa veya haftalık tavan 3 puan aşılırsa süreç kesilir.
- Kesilen bölümün aldığı mesaj sonraki bölüme yeniden iletilir. Okunmamış mesaj varken görev kapanmaz. `karar-bekliyor` durumunda gelen mesaj görevi kuyruğa koyar.
- `[-]` satırı kullanıcının mesajı veya kararı yoksa yeniden açılır. Raporda "Vazgeçilenler" bölümü vardır.
- Tanınmayan işaret (`[~]`, `[]`) açık iş sayılır.
- İş kapatan bir bölüm, hata serisini bitirir.
- Haftalık limit okunamıyorsa görev sürer. Rapor ve `durum` bunu uyarı olarak yazar.
- `claude` komutu Bash araçlarını ayrı oturumlarda başlatıyor (2026-12-25'te ölçüldü). SIGKILL gerekirse yürütücü alt süreçleri de öldürür.

## Kabul denemesi (2026-12-25, 16:57-17:11 TR)

Üç işlik gerçek görev hedef server'daki service'te çalıştı. Çalışma klasörü repo'nun atılabilir bir kopyasıydı ve worktree açıktı. Haftalık tavan, not eşiği hemen aşılsın diye 30 yapıldı. Görev altı bölüm ve 13 dakika sürdü.

- Bölüm sürerken `systemctl restart` yapıldı. Süreç 1 saniyede kapandı, 3 saniye sonra yeni bölüm başladı. Liste ve notlar sağlamdı.
- Tırnak, `$` ve satır sonu içeren `mesaj` bölüme aynen ulaştı. Bölüm mesaja uydu.
- `duraklat` 35 saniyede notlarıyla durdu. `surdur` yeni bölüm açtı.
- Çalışan görev varken yeni sürüm kuruldu. Yürütücü yeni sürüme iki bölüm arasında geçti.
- Sınırla çelişen iş `[?]` oldu. `cevap` onayı verince sonraki bölüm işi yaptı ve yalnız görevin branch'ine commit etti.
- Bölüm kendiliğinden yeni bir sorun buldu, listeye 4. iş olarak ekledi ve karar istedi. Sorun gerçekti: hook testleri `UZUN_GOREV=1` ortamında fail ediyordu. Düzeltildi.
- Bölümlerin yanıtları `reply-format.jsonl` dosyasına yazılmadı.
- 5 saatlik limit %64'ten %75'e çıktı. Artışta başka oturumların payı da var. 80-110K'lık bir bölüm 1-3 puan harcadı. 300K'lık bölüm ölçülmedi.

Denenmeyenler: limit yüzünden bekleme (gerçek limitle), 300K durma isteği, zamanlanmış sabah raporu, skill'in Desktop'taki akışı. Hepsi ilk gerçek görevde denendi.

## İlk gerçek görev (2026-12-26, 00:55-04:03 TR)

Görev, var olan bir web uygulamasına yeni bir modülün arka ucunu yazdı. Kullanıcı görevi Desktop'ta skill ile hazırladı ve bir kez onayladı. Görev 15 işle başladı. Bölümler ve kullanıcı kararları listeyi 24 işe çıkardı. Sonunda 21 iş bitti, 3 iş karar bekledi. Bölümler toplam 1 saat 31 dakika çalıştı.

| Bölüm | Süre | Son bağlam | Kapanan iş | 5 saatlik limit | Bitiş nedeni |
|---|---|---|---|---|---|
| 1 | 20 dk | 317K | 9 | %49 → %60 | bağlam |
| 2 | 18 dk | 320K | 6 | %60 → %67 | bağlam |
| 3 | 12 dk | 325K | 10 | %67 → %71 | bağlam |
| 4 | 40 dk | 345K | 4 | %72 → %96 | 5 saatlik limit |
| 5 (rapor) | 1 dk | 126K | 0 | %0 → %0 | kendi bitti |

"Kapanan iş" sütunu, karar bekleyen duruma geçen işleri de sayar.

- Bölümler yaklaşık 55K bağlamla açıldı. Aynı hesabın Desktop oturumları 98-117K ile açılıyor.
- 300K durma isteği üç bölümde de çalıştı. İstek 2-55 saniyede ulaştı. Bölümler sonraki 47-107 saniyede notlarını yazdı ve kapandı. Yeni bölüm 3 saniye sonra başladı.
- Limitte bekleme çalıştı. Limit %95'e gelince istek yazıldı ve bölüm 7 dakika sonra kapandı. İstek, alt agent'ın çalıştığı araç çağrısı bitene kadar bekledi (3 dakika 40 saniye). Limit 04:00'da açıldı, görev 04:02'de sürdü.
- Haftalık limit 6 puan arttı (%43 → %49).
- Yukarıdaki limit artışlarına aynı hesabın başka oturumları da girer. İki makinedeki transcript'lere göre bu sürede ağırlıklı token'ların %35'i görevindi. Ağırlıklar bir varsayımdır: input 1, cache yazma 2, cache okuma 0,1, output 5. Modeller arasındaki fark hesaba katılmadı.
- Bu paya göre 320K'lık bir bölüm 5 saatlik limitten 1-2 puan harcadı. Denemedeki hesap en çok 10-14 puandı.
- 4. bölüm yaklaşık 18 puan harcadı. Bu bölümde üç Fable incelemesi çalıştı ve bölümün ağırlıklı token'larının üçte ikisi Fable'ındı. Fable incelemesi olan görev, 5 saatlik pencerenin başında başlatılmalı.
- Rapor bulgu dosyalarına dayandı. Yüzeysel kalan işleri ve denenmemiş varsayımları ayrı bölümde yazdı. Kullanıcı derinliği henüz değerlendirmedi.

Bulunan sorunlar:

1. **Düzeltildi: limit isteğinden sonra bağlam isteği de gidiyordu.** 4. bölüm "işi yarım bırak, notları yaz" isteğini aldı. Hemen ardından bağlam 300K'yı geçti ve "ilk açık işi bitir" isteği geldi. Bölüm ikinci isteğe uydu ve limit %96 iken 3 dakika daha çalıştı. Artık limit veya duraklatma isteğinden sonra `dur` isteği yazılmaz. 400K'daki `dur-2` isteği yine yazılır, çünkü o da işi yarım bıraktırır.
2. **Düzeltildi: auto mode, çalışan bölüme iletilen kararı her zaman onay saymıyor.** Kullanıcı bir dosya değişikliğini onayladı ve karar 3. bölüme hook ile iletildi. Auto mode değişikliği yine reddetti. 6. bölüm aynı kararı ilk mesajında aldı ve işi yaptı.
   - İlk ölçüm (2026-12-26, geçici klasörler, Sonnet, kullanıcı ayarları yüklenmeden): karar hook ile gelince 6 denemenin 6'sında ret, ilk mesajda olunca 3 denemenin 3'ünde izin.
   - İkinci ölçüm (aynı gün, gerçek yürütücü, Sonnet, kullanıcı ayarlarıyla): karar hook ile gelince 9 denemenin 9'unda izin. 3'ünde Edit aracı kullanıldı. Yani ret her zaman gelmiyor. Farkın nedeni bilinmiyor.
   - Çözüm (kullanıcının seçimi): reddedilen iş `[ ]` kalır ve bölüm sıradaki işe geçer. Yalnız böyle işler kaldıysa `Stop` hook'u bölümün kapanmasına izin verir. Sonraki bölümün ilk mesajı bu işleri adıyla sayar ve yeniden denenmesini ister. Karar alan bölüm, "iki bölümde iş kapanmadı" sayımına girmez.
   - Deneme: ilk bölümdeki değişikliği yapay bir hook reddetti. İlk sürümde 3 denemenin 1'inde sonraki bölüm eski redde bakıp işi hiç denemedi. İlk mesaja "yeniden dene" bölümü eklenince 3 denemenin 3'ünde sonraki bölüm işi yaptı.
3. **Düzeltildi: rapor dört reddin üçünde nedeni yazamıyordu.** Yürütücü artık her reddin nedenini `durum.json` ve rapora yazar. `deny` kuralının metni komutu içerdiği için yalnız "deny kuralı" yazılır. Nedeni bilinmeyen üç ret `secret-guard` hook'undan gelmişti (`set-dump` kuralı). İlgili işler yine de bitti.

## Yapana bırakılanlar

- Modüllerin ve dosyaların bölünmesi, `durum.json` alanları, log biçimi.
- Komut çıktılarının görünümü. Türkçe ve kısa olmalı.
- `/usage` metninin nasıl ayrıştırılacağı.
- Service'in kullanıcı ortamını nasıl yükleyeceği.
