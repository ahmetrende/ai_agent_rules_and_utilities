# Clear akışı: tek tıkla temizle ve devam et

Tarih: 2026-12-27. Durum: code yazıldı, testleri geçti ve iki makineye kuruldu. Desktop'ta "Clear yap ve devam et" düğmesi denendi ve çalıştı. "Clear yap, bekle" düğmesi ve `/devam` Desktop'ta denenmedi.

## Amaç

Bağlam 300K token'ı geçince ilk biten turda her şey hazır olur. Kullanıcı tek düğmeyle oturumu temizler. İş kaldığı yerden sürer. Temizlemek zorunlu değildir.

## Kullanıcı kararları

| Karar | Seçim |
|---|---|
| Yer | Mesaj kutusunun üstünde iki düğme: "Clear yap ve devam et", "Clear yap, bekle" |
| Düğmenin çıkmadığı durum | Not hazır değil veya arka planda iş var |
| Elle yazılan `/clear` | İş yine kendiliğinden sürsün. Desktop'ta `/clear` ile yapılamıyor. Kullanıcı yerine `/devam` komutunu seçti |
| Yeni oturum | İstenen veya onaylanan adıma sormadan başlar. Prod, silme ve onaysız adım yine sorulur |
| Hook'un tanıyacağı sözler | "clear'a hazırlan", "cleara hazırlan" |

Uzun görev (`#durma`) istisnadır. Onun 550K kuralı değişmez.

## Doğrulanan olgular

Motor denemeleri Linux makinesinde Claude Code 2.1.354 ile, `claude -p` ve stream-json girdisiyle yapıldı.

- Mod `$.command.run({ command: 'clear' })` ile kendi oturumunu temizleyebiliyor. Process kapanmıyor. Yeni oturum kimliği yaklaşık 0,3 saniyede geliyor.
- Mod bu olayı `session.end` ile, `reason: 'clear'` değeriyle görüyor. Mod'un değişkenleri temizlikten sonra da duruyor.
- `SessionStart` hook'ları `source: clear` ile çalışıyor. `handoff-load.sh` biten oturumun notunu yükledi.
- Mod temizlikten 1 saniye sonra `$.prompt.submit` ile mesaj gönderdi. Yeni tur başladı. İlk yanıt `Handoff yüklendi: …` satırıyla geldi.
- `asUser` olmadan da çalışıyor. Bu durumda Claude mesajı mod'un adıyla görüyor.

Desktop denemesi, Claude Code 2.1.355, atılacak bir oturum:

- Mod oturumu temizledi ve 1 saniye sonra mesaj gönderdi. Yeni tur kendiliğinden başladı.
- Uygulama yeni oturum kimliğini aynı oturuma bağladı. Oturumun adı değişmedi. Remote Control açık kaldı.
- Deneme modunun kopyalanmasını auto mode önce reddetti ("Undermining Oversight"). Kullanıcı izin verince deneme sürdü.

Desktop kabul denemesi, kurulu mod, gerçek bir oturum (27.12.2026, 18:39 TR):

- Kullanıcı "Clear yap ve devam et" düğmesine bastı. Oturum temizlendi. Devam mesajı yaklaşık 2 saniye sonra gitti.
- Biten oturumun notu yüklendi. Yeni oturum sıradaki adımı nottan buldu.
- Eski konuşma ekrandan silindi. "Undo clear" düğmesi çıkmadı. (Kullanıcının gözlemi.)

Desktop uygulaması, log ve uygulama paketi (yalnız okundu):

- Desktop'ta yazılan `/clear`, Claude Code process'ini kapatıyor. Uygulama yeni process'i ancak yeni bir mesaj gelince açıyor. Log'daki 239 clear'ın 239'unda process'ten önce bir mesaj var.
- Arka planda iş sürerken uygulama `/clear` komutunu process'e gönderebiliyor. Bu yol kodda görüldü, denenmedi.
- Uygulama, process'in kendi temizliğini bildiren `conversation_reset` olayını tanıyor. Koda göre eski konuşma ekrandan silinmeyebilirdi. Kabul denemesinde silindi.

## Plandan sapma: elle yazılan `/clear`

İlk plan şuydu: uygulama `/clear` sonrası Claude Code'u yeniden açar, mod o anda "devam" gönderir. Ölçüm bunu çürüttü. `/clear` sonrası çalışan bir process yok, mod da yok.

Kullanıcının seçimi: mod `/devam` komutunu ekler. Komut ilk düğmeyle aynı işi yapar: temizler ve sürdürür. `/clear` bugünkü gibi kalır, sonra "devam" yazılır.

Terminalde ve arka planda iş varken `/clear` process'in içinde çalışır. Mod bu durumda işi kendisi sürdürür.

## Tasarım

### 1. Hook metni ve Stop denetimi (`hooks/context-pressure.sh`)

- Eşik metni değişir. Bugün "Only at a natural stopping point" der. Yeni metin, eşiği geçen ilk biten turda notları ve CLEAR satırını ister.
- Eşik üstünde iş yapılan bir tur CLEAR satırı olmadan biterse Stop denetimi yanıtı bir kez geri gönderir.
- İstisna: uzun görev, arka planda süren iş ve auto mode'un not yazımını reddettiği tur.
- Bekleyen bir soru istisna değildir. Soru nota yazılır, yeni oturum soruyu tekrar sorar.
- İş yapılmayan turda (yalnız soru ve cevap) not yeniden yazılmaz. Not eski değilse düğmeler yine çıkar.
- `clear_session` çağrısı artık iş sayılmaz (`JQ_WORK`). Bugün bu çağrı yanıtın gereksiz yere geri gönderilmesine yol açıyor.

### 2. Hazır bayrağı

- Bütün denetimler geçince Stop hook'u `<state>/<oturum>.ready` dosyasını yazar. İçerik: not yolu, notun yazılma zamanı, bağlam boyutu.
- `UserPromptSubmit` bu dosyayı siler. Yani tur sürerken düğme yoktur.
- Yazma geçici dosya ve `mv` ile yapılır. Mod yarım dosya okumaz.

### 3. Yeni mod: `local-mods/clear-flow/`

Ayrı mod olmasının nedeni, hatasının öteki modları etkilememesidir.

- `AbovePrompt` satırı: `~350K · not 14:42` ve iki düğme. Mod satırı yalnız hazır bayrağı varken çizer.
- "Clear yap ve devam et": mod `clear` çalıştırır, `session.end` olayını bekler, sonra devam mesajını gönderir.
- "Clear yap, bekle": mod yalnız `clear` çalıştırır.
- `/devam`: ilk düğmenin aynısı. Bayrak yoksa temizlemez ve nedenini yazar.
- Mod düğmeye basılınca bayrağı yeniden okur. Bayrak yoksa temizlemez, kısa bir uyarı gösterir.
- Mod aynı bayrakla iki kez temizlemez.
- Temizlik hata verirse mod devam mesajını göndermez.
- Kullanıcı temizlikten sonra kendisi mesaj yazdıysa mod mesaj göndermez.

Devam mesajı `asUser` olmadan gider. Neden: mesajı kullanıcı yazmadı, düğmeye bastı. Transcript bunu doğru göstermeli. Mesaj yeni bir onay sayılmaz, yalnız nottaki onaylı adımı başlatır.

### 4. Yeni oturumun davranışı (`hooks/handoff-load.sh`)

Bugünkü metin, ilk mesaj "devam" ise onay ister. Yeni kural:

- Sıradaki adımı kullanıcı istemiş veya onaylamışsa yeni oturum bunu biten oturumun transcript'inde doğrular. Sonra sormadan başlar.
- Transcript'te onay yoksa sorar.
- Prod, silme ve geri alınamayan adım her durumda sorulur.

### 5. "clear'a hazırlan" sözü

`handoff_ask()` şu biçimleri tanır: "clear'a hazırlan", "clear’a hazırlan" (kıvrık kesme), "cleara hazırlan", "clear için hazırlan". 400 karakter sınırı ve olumsuz fiil kuralı aynı kalır. Söz 300K altında da çalışır: not yazılır, bayrak konur, düğmeler çıkar.

## Test

Hook testleri (`hooks/tests/run-tests.sh`):

1. Eşik üstünde iş yapılan tur CLEAR satırı olmadan biterse yanıt bir kez geri gider, ikinci kez gitmez.
2. Uzun görevde ve arka planda iş varken yanıt geri gitmez.
3. Denetimler geçince `.ready` yazılır. Yeni istem onu siler.
4. Not eskiyse `.ready` yazılmaz.
5. `clear_session` çağrısı notu eski yapmaz.
6. Dört "hazırlan" biçimi eşleşir. "clear'a hazırlanma" ve uzun yapıştırma eşleşmez.
7. Yükleme metni onaylı adım kuralını taşır.

Mod testleri (`claude plugin test`):

1. Bayrak yokken satır çizilmez, varken iki düğme çizilir.
2. İlk düğme `clear` ve bir mesaj üretir. İkinci düğme yalnız `clear` üretir.
3. `clear` hata verirse mesaj gitmez.
4. Çift tıklama tek `clear` üretir.
5. Kullanıcının kendi mesajı devam mesajını iptal eder.
6. `/devam` bayrak varken temizler ve sürdürür. Bayrak yokken yalnız uyarı yazar.
7. `reason` değeri `clear` olmayan bitişte mesaj gitmez.

Kabul denemesi: atılacak bir Desktop oturumunda iki düğme ve `/devam`.

## Doğrulanmayanlar

- Temizlikten sonra eski konuşmanın Desktop ekranında kalıp kalmadığı.
- Düğmelerin Desktop'ta ve SSH oturumunda görünüşü.

## Kapsam dışı

- 300K eşiğini değiştirmek.
- Onaysız, kendiliğinden temizlik.
- Uygulamaya desteklenmeyen yoldan mesaj göndermek.
