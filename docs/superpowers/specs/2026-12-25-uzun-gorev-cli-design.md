# Uzun görev CLI'ı: kendini yenileyen görevler

Tarih: 2026-12-25. Durum: kullanıcı akışı onayladı, belge onayı bekleniyor. Ürün kodu yok.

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

Üç kural diyagramla birlikte anlatıldı ve kullanıcı itiraz etmedi:

- 5 saatlik limitte %95, haftalık limitte %90 ve %95 eşikleri.
- Onay isteyen işin atlanması ve sabah sorulması.
- Üst üste iki bölümde ilerleme yoksa görevin durması.

## Değerlendirilen yollar

| Yol | Artısı | Eksisi |
|---|---|---|
| 1. Server'da CLI (seçilen) | Mac kapalıyken sürer. Bağlam ve limit programın elinde | İzleme ekranı sade |
| 2. `claude --bg` oturum zinciri | `claude attach` ile tam ekran izleme | Deneme aşamasında bir özellik. Reboot'ta durur, limitte kendisi beklemez |
| 3. Desktop'ta nöbetçi oturum | Bölümler kenar çubuğunda görünür | Mac bütün gece açık kalmalı |
| 4. macOS uygulaması | En iyi ekran | Yalnız ekrandır, motor olarak yine 1 veya 2 gerekir |

MCP server ilk sürümde yok. Skill, CLI'ı Bash ile çağırır ve bu yeterlidir. macOS uygulaması yapılırsa MCP o zaman eklenir.

## Doğrulanan olgular

Ölçümler 2026-12-25'te hedef server'da, Claude Code 2.1.354 ile yapıldı.

- `claude -p --output-format stream-json --verbose` her model cevabında `usage` verir. Bağlam boyu üç alanın toplamıdır: `input_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`. Alt agent olaylarında `parent_tool_use_id` doludur.
- `rate_limit_event` iki pencereyi birlikte verir: `unifiedWindows.five_hour` ve `unifiedWindows.seven_day`. Her birinde `utilization` (0-1) ve `resetsAt` (Unix saniye) var. `isUsingOverage` ücretli ek kullanımı gösterir.
- Bu olay altı model çağrılı bir oturumda yalnız bir kez geldi. Uzun bir bölümde tek başına yeterli değildir.
- `claude -p "/usage"` model çağrısı yapmadan güncel yüzdeleri metin olarak verir. Token harcamadı.
- Boş bir klasörde başlangıç bağlamı 53K token. `--strict-mcp-config` ile 46K. Araç sayısı 172'den 27'ye indi. Proje kuralları olan bir oturumda başlangıç 99K ölçüldü.
- `--permission-mode auto --permission-prompts none` birlikte çalışıyor. Basit komutlarda ret olmadı.
- `usage-limit.sh` hook'u `claude -p` oturumunda kendini kapatıyor, çünkü ortamda organizasyon kimliği yok. `usage` modu da bu oturumlarda dosya yazmıyor. Limiti program izlemek zorunda.
- `/oturum` paneli `claude -p` oturumlarını bot sayar ve gizler.
- Server'da systemd-oomd bellek baskısında `user.slice` altındaki grupları öldürüyor. `system.slice` izlenen listede yok. Kullanıcının `linger` ayarı kapalı.
- Desktop'ın zamanlanmış görevi, uygulama kapalıysa bir sonraki açılışta çalışır.

Claude Code dokümanından alınan, denenmeyen bilgiler:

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
| Bölüm hook'u | Yürütücü `--settings` ile verir | Mesajı ve durma isteğini çalışan bölüme iletir |
| Runbook | `runbooks/` ve `local/runbooks/` | Sık görevlerin hazır soru ve iş listesi |

CLI ve yürütücü Python 3 ile yazılır ve yalnız standart kütüphaneyi kullanır.

Yürütücü bir system service'tir ve kullanıcının hesabıyla çalışır (`User=`). Gerekçeler:

- SSH oturumu kapanınca ve server reboot olunca sürer.
- systemd-oomd'nin izlediği `user.slice` dışında kalır.
- `sudo` yalnız kurulumda bir kez gerekir. Görev başlatmak dosya yazmaktır.

Service ayarları: `Restart=always`, `MemoryMax=40%`, `OOMPolicy=continue`. Böylece görev server'ın belleğini bitiremez.

Bir server'da aynı anda tek görev çalışır. Yeni görev kuyruğa girer.

### 2. Görev klasörü

Yer: `~/uzun-gorev/<tarih>-<kısa ad>/`. Klasör izni 0700. `.claude` altında değildir, çünkü auto mod `.claude` altına yazımı bazen reddediyor.

| Dosya | İçerik | Yazan |
|---|---|---|
| `gorev.md` | Kullanıcının isteği kendi sözleriyle, cevapları, sınırlar, önceden onaylananlar, çalışma klasörü | Skill |
| `liste.md` | İş listesi | Skill, sonra bölümler |
| `bulgular/` | Her işin ayrıntılı sonucu | Bölümler |
| `durum.json` | Durum, bölüm sayısı, oturum kimlikleri, limit okumaları | Yürütücü |
| `istekler/` | Bekleyen mesaj ve durma istekleri | CLI ve yürütücü |
| `olaylar.log` | Saat, araç adı, kısa metin. Komut çıktısı yazılmaz | Yürütücü |
| `rapor.md` | Sabah raporu | Yürütücü ve rapor bölümü |

İş listesinin biçimi `context-pressure.sh` hook'unun bugünkü biçimidir. Bir işaret eklenir:

```
- [ ] açık
- [x] bitti
- [-] kullanıcı vazgeçti
- [?] karar gerekiyor: <soru ve seçenekler>
- [!] yapılamadı: <neden>
```

Hook yalnız `- [ ]` satırını açık sayar. `[?]` ve `[!]` satırları bölümün bitmesini engellemez.

Bir iş yarım bölüme sığacak boyda olmalıdır. Daha büyük işi skill baştan böler. Bölüm de çalışırken işi alt satırlara bölebilir ve yeni iş ekleyebilir. Bölüm hiçbir satırı silemez.

### 3. Görevi başlatma

1. Kullanıcı Desktop'ta isteğini yazar. Örnek: "Bu servisi baştan sona güvenlik testinden geçir, uzun görev olsun."
2. Skill uygun runbook var mı bakar. Varsa onun sorularını ve listesini alır.
3. Skill projeyi okur ve iş listesini çıkarır.
4. Skill gece çıkabilecek kararları tahmin eder ve hepsini baştan sorar.
5. Skill tek ekranda özet gösterir. Özette işler, sınırlar, önceden onaylananlar, model, organizasyon, limitler ve limit tavanı vardır.
6. Kullanıcı onaylar. Skill `uzun-gorev baslat` çalıştırır.

Mac'teki oturumda skill aynı komutu SSH ile çalıştırır. Server adresi `local/machines.md` dosyasından gelir. Proje klasörü server'da yoksa skill başlatmaz ve bunu söyler.

Görev bir git repo'sunda kod değiştirecekse program ayrı bir worktree ve `uzun-gorev/<ad>` branch'i açar. Böylece kullanıcının açık oturumlarıyla çakışmaz. Bölüm bu branch'e commit eder. Push yalnız başta onaylandıysa yapılır.

### 4. Bölüm

Her bölüm yeni bir `claude -p` oturumudur:

- Oturum kimliğini program seçer (`--session-id`). Hook'un uzun görev kaydını (`<state>/<oturum>.long`) `liste.md` yoluyla önceden yazar.
- `CTX_PRESSURE_LONG_THRESHOLD=300000` verilir. 300K'da hook bugünkü notu gönderir: elindeki işi bitir, listeyi güncelle, devir notunu ve detay notunu yaz, `DURAKLADI:` ile dur.
- İlk mesaj `#durma` içerir. Mesaj `gorev.md`, `liste.md` ve önceki bölümün iki notunun yolunu verir.
- MCP varsayılan olarak kapalıdır (`--strict-mcp-config`). Görev isterse hepsi açılır. Tek tek seçim ilk sürümde yok.

Bölümün kuralları ilk mesajda yazar:

1. İlk açık işten başla. İş yarım kalmış olabilir. Önce ne kadarının yapıldığına bak.
2. Bulguyu bulduğun anda `bulgular/` altına yaz. Sonraki bölüm yalnız dosyaları görür.
3. Soru sorma, cevap verecek kimse yok. Karar gereken işi `[?]` yap ve sıradakine geç.
4. Derinliği düşürme. İşi kısaltarak kapatma.
5. Geniş okumayı alt agent'lara ver. Alt agent sonucu dosyaya yazar ve kısa özet döner.

Program her olaydan ana oturumun bağlamını hesaplar. Bölüm 300K notuna uymazsa iki sınır var:

- 400K: program bölüm hook'uyla durma isteği gönderir.
- 450K: program süreci keser (SIGINT). Sonraki bölüm listeden sürer.

Model penceresi 1M token değilse eşikler pencerenin %60, %75 ve %85'i olur.

### 5. Bölüm bitince

Program sırayla kontrol eder. İlk uyan satır geçerlidir.

| Durum | Yapılan |
|---|---|
| Kullanıcı duraklattı | `duraklatildi`. `surdur` komutunu bekler |
| Ücretli ek kullanım başladı | `durdu`. Rapora yazılır |
| Haftalık limit %95 veya üstü | `haftalik-limit`. Rapora açılış saati yazılır |
| 5 saatlik limit %95 veya üstü | `limit-bekliyor`. Açılıştan 2 dakika sonra yeni bölüm |
| Açık iş yok, `[?]` var | Rapor bölümü, sonra `karar-bekliyor` |
| Açık iş yok | Rapor bölümü, sonra `bitti` |
| Üst üste iki bölümde hiçbir iş kapanmadı | `durdu`. Rapora yazılır |
| Üst üste üç bölüm hatayla bitti | `durdu`. Aralarda 1, 5 ve 15 dakika beklenir |
| Hiçbiri | Hemen yeni bölüm |

"İş kapandı", bir satırın `[ ]` durumundan başka bir işarete geçmesidir. Alt satırlar da sayılır.

Limit bekledikten sonra da yeni bölüm açılır, eski oturum sürdürülmez. Beş saat sonra cache geçersizdir. Eski oturumu sürdürmek 300K token'ı yeniden okutur, temiz bölüm 100K'dan az okur.

### 6. Limitler

- Okuma: program bölüm başlamadan ve bölüm sürerken `claude -p "/usage"` çalıştırır. Aralık 10 dakikadır. Yüzde 75'i geçince 2 dakikaya iner.
- `/usage` metni okunamazsa program son `rate_limit_event` değerini kullanır ve bunu log'a yazar.
- 5 saatlik %95: program durma isteği gönderir. Bölüm liste ve notları yazar, sonra durur.
- Haftalık %90: program kapsamlı devir notu ister. Bölüm notu yazar ve çalışmayı sürdürür.
- Haftalık %95: bölüm notları günceller ve durur. Limit açılınca görev kendisi başlamaz. Kullanıcı `surdur` der.
- Kullanıcı başlangıçta daha düşük bir haftalık tavan verebilir. Örnek: "haftalığın en çok %60'ına kadar git".
- Limit, notlar yazılmadan dolarsa iş kaybolmaz. Liste ve bulgular disktedir.

Görev, server'daki CLI girişinin organizasyonundan harcar. Kullanıcı aynı organizasyonla Desktop'ta da çalışıyorsa limit ortaktır. Program login değiştirmez.

`usage` modunun dosyası kaynak olarak kullanılmaz. Mod `claude -p` oturumunda yazmıyor ve bir pencere içinde yüzdeyi hiç düşürmüyor. 2026-12-25'te uygulama haftalık %4 gösterirken bu dosyada %61 yazıyordu.

### 7. İzinler

- Bölümler auto modda çalışır. Onay isteyecek çağrı otomatik reddedilir.
- `bypassPermissions` kullanılmaz.
- Kullanıcının `deny` kuralları ve `secret-guard` hook'u bölümlerde de geçerlidir.
- Başta onaylanan işler `gorev.md` içinde yazar. Gerekirse komut kalıpları `--allowedTools` ile verilir. Kullanıcı bu kalıpları onay ekranında görür.
- Production'a yazan, silen veya geri alınamayan iş başta onaylanmadıysa `[?]` olur.
- Reddedilen her çağrı raporda "yapılamayanlar" altında yazar (`permission_denials`).

### 8. Komutlar

| Komut | Ne yapar |
|---|---|
| `uzun-gorev baslat <klasör>` | Hazır görev klasörünü kuyruğa koyar |
| `uzun-gorev durum [ad]` | Durum, bölüm, biten ve açık iş sayısı, bağlam, limitler |
| `uzun-gorev izle [ad]` | Olayları canlı akıtır. `--son 30dk` ile geçmişi basar ve çıkar |
| `uzun-gorev mesaj [ad] "<metin>"` | Metni çalışan bölüme iletir. Bölüm yoksa sonraki bölüm okur |
| `uzun-gorev cevap [ad] <no> "<karar>"` | `[?]` satırına kararı yazar ve işi yeniden açar |
| `uzun-gorev duraklat [ad]` | Notlar yazılınca durur. `--hemen` süreci keser |
| `uzun-gorev surdur [ad]` | Duran görevi kuyruğa geri koyar |
| `uzun-gorev iptal [ad]` | Görevi kapatır. Dosyalar kalır |
| `uzun-gorev rapor [ad]` | Raporu basar |

Tek görev varsa ad gerekmez. Kullanıcı bu komutları ezberlemez. Desktop'ta "durum ne?", "şunu da ekle" veya "duraklat" yazar, skill komuta çevirir.

Desktop'taki bir oturum sürekli akış gösteremez. Kullanıcı canlı izlemek isterse skill Terminal paneli için `uzun-gorev izle` komutunu verir.

Mesaj iletimi: bölüm hook'u her araç çağrısı grubundan sonra `istekler/` klasörüne bakar (`PostToolBatch`). Mesajı bağlama ekler ve isteği iletildi olarak işaretler.

### 9. Sabah raporu

Program her bölümden sonra listeden kısa bir rapor üretir. Bu yüzden rapor gecenin her anında günceldir ve model kullanmaz.

Açık iş kalmayınca program ayrı bir rapor bölümü açar. Bu bölüm bütün bulguları temiz bağlamla okur ve asıl raporu yazar. Son çalışma bölümü önceki bölümlerin ayrıntısını bilmediği için raporu o yazmaz. Limit izin vermezse kısa rapor geçerli kalır.

Raporun sırası:

1. Durum tek cümleyle. Örnek: "14 işin 11'i bitti, 2'si karar bekliyor, 1'i yapılamadı."
2. Kararını bekleyenler. Her biri tek başına anlaşılır, seçenekli ve numaralıdır.
3. Bulgular, önem sırasıyla. Her biri kendi dosyasına link verir.
4. Yapılamayanlar ve nedenleri.
5. Süre, bölüm sayısı ve limitlerdeki artış.

Raporun kullanıcıya nasıl geleceği açık sorudur (bkz. "Kullanıcıya sorulacaklar").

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

Yürütücü her bölüme `UZUN_GOREV=1` ortam değişkenini verir. İki hook buna bakar:

- `session-end-mark.sh`: bu oturumu "biten oturum" olarak kaydetmez. Aksi hâlde kullanıcının aynı projede açtığı yeni oturum, bölümün notunu kendi notu sanabilir.
- `handoff-load.sh`: bu oturuma not yüklemez. Aksi hâlde bölüm, kullanıcının temizlediği oturumun notunu tüketebilir.

Yürütücü, bölüm bitince `pending.d` altındaki işaretini siler. `context-pressure.sh` değişmez.

### 12. Kurulum

Ayrı ve isteğe bağlı bir adımdır: `./install.sh --uzun-gorev`. Yalnız systemd olan Linux server'larda çalışır. Service dosyasını kurmadan önce `sudo` gerektiğini söyler ve sorar. Normal `./install.sh` yalnız skill'i bağlar. `./install.sh --check` kurulu yürütücünün sürümünü karşılaştırır.

Güncelleme sırasında görev çalışıyorsa service bölüm bitene kadar yeniden başlamaz.

## Hata durumları

| Durum | Davranış |
|---|---|
| Server reboot olur veya yürütücü çöker | Service açılır, `durum.json` okunur, yeni bölüm başlar |
| 45 dakika hiç olay gelmez | Süreç kesilir, hatalı bölüm sayılır. Arka plan bekleme tavanı 30 dakikadır |
| CLI girişi geçersiz | `durdu`. Rapora "server'da yeniden giriş yap" yazılır |
| `liste.md` bozulur veya satır silinir | Program bölüm başındaki kopyayla karşılaştırır, silinen satırı açık olarak geri ekler |
| Devir notu yazılamaz | Sonraki bölüm liste, bulgular ve transcript dökümüyle sürer |
| Diskte 2 GB'tan az yer var | Yeni bölüm başlamaz, `durdu` |

## Kapsam dışı

- macOS uygulaması ve MCP server.
- Mac'in yürütücü olması.
- Aynı anda birden çok görev.
- Limit dolunca başka login'e geçmek.
- Haftalık limit açılınca kendiliğinden sürmek.

## Koddan önceki deneme

Belge onaylanınca üç bölümlük bir deneme hedef server'da geçici bir script'le çalışır. Eşik 80K token olur. Denemenin cevaplayacağı sorular:

1. `--settings` ile verilen hook, kullanıcının hook'larıyla birlikte çalışıyor mu?
2. Önceden yazılan `.long` kaydı `liste.md` yolunu koruyor mu?
3. Auto mod devir notunun yazılmasına izin veriyor mu?
4. İkinci bölüm ilk açık işten aynı derinlikte sürüyor mu?
5. SIGINT sonrası liste ve transcript sağlam kalıyor mu?
6. Service kullanıcının Claude girişini ve PATH'ini görüyor mu? SSH kapanınca sürüyor mu?
7. `/usage` çağrısı hook çalıştırmadan yapılabiliyor mu?
8. Bir bölüm 5 saatlik limitin yüzde kaçını harcıyor?

Bir cevap tasarımı değiştirirse önce belge güncellenir, sonra plan yazılır.

## Test

- Sahte bir `claude` komutu kayıtlı olayları basar. Bölüm geçişi, iki limit, ilerleme yokluğu, hata tekrarı, ek kullanım ve reboot bu komutla test edilir.
- Saat ve bekleme süresi testte dışarıdan verilir. Test gerçek beklemez.
- Hook değişiklikleri `hooks/tests/` takımına eklenir. Yeni takım `scripts/verify.sh` içine girer.
- Son test gerçek bir gece görevidir. Kullanıcı raporu okur ve derinliği onaylar.

## Yapana bırakılanlar

- Modüllerin ve dosyaların bölünmesi, `durum.json` alanları, log biçimi.
- Komut çıktılarının görünümü. Türkçe ve kısa olmalı.
- `/usage` metninin nasıl ayrıştırılacağı.
- Service'in kullanıcı ortamını nasıl yükleyeceği.

## Kullanıcıya sorulacaklar

1. Sabah raporu nereden gelsin? Öneri: Desktop'ta her sabah 08:30 TR'de açılan bir oturum. Mac kapalıysa ilk açılışta gelir.
2. Görev haftalık limitin ne kadarını kullanabilsin? Bugünkü varsayılan %95. Gece görevi haftanın kalanına çok az limit bırakabilir.
