---
name: oturum-tasi
description: |
  "[oturum:tasima v1]" ile başlayan taşıma metnini işler. Metni /oturum paneli kopyalar.
  Metin, başka bir Claude login'indeki oturumların devir notlarını ve alt oturumlarını taşır.
  Var olan oturum kendini clear eder ve yalnız taşınan notu yükler. Skill olmayan oturumu
  aynı ad ve klasörle açar. Sonunda başarılı / başarısız raporu yazar. Mesajın ilk satırı "[oturum:tasima v1]" ile başlıyorsa
  bu skill'i kullan.
---

# oturum-tasi

Kullanıcının iki Claude login'i var. Bir login'in limiti bitince kullanıcı öteki login'e geçer. Desktop her login'in oturumlarını ayrı tutar. `/oturum` paneli eski login'deki oturumların devir notlarını bir taşıma metnine yazar. Kullanıcı bu metni yeni login'de bir oturumun mesaj kutusunda yapıştırır. Bu skill metni işler.

## Ne zaman çalışır

1. Mesajın ilk satırı `[oturum:tasima v1]` ile başlar.
2. Mesajı kullanıcı yazdıysa "Kullanıcı yapıştırdı" bölümünü uygula.
3. Bu oturumu başka bir oturum açtıysa "Başka oturumdan mesaj geldi" bölümünü uygula. Örnek: ilk mesaj bir `start_session` brief'i veya kullanıcının tıkladığı karttır. Neden: uygulama böyle bir turda `start_session` ile oturum açmayı reddeder. Bu ret 2026-12-09'da görüldü.
4. Mesaj başka bir oturumdan geldiyse "Başka oturumdan mesaj geldi" bölümünü uygula. Desktop böyle bir mesajı gönderen oturumun başlığıyla işaretler.
5. Mesajı başka bir oturum gönderdiyse ve ikinci satırı `Önce clear: evet` ise "Clear isteği geldi" bölümünü uygula. Bu durumda 3. ve 4. maddeyi uygulama.
6. SessionStart hook'u "The transfer block of this session is in <dosya>" yazdıysa "Clear sonrası" bölümünü uygula. Bu durumda işaret aranmaz.
7. İşaret yoksa metni işleme. Sürüm `v1` değilse metni işleme. İki durumda da kullanıcıya şu satırı yaz: "Bu metin oturum-tasi biçiminde değil."

## Metnin biçimi

```
[oturum:tasima v1] Bu metni oturum-tasi skill'iyle işle.

Oturum ismi: <başlık>
Makine: <makine adı>
Klasör: <klasör>
Prompt: <devir notu prompt'u>
Alt oturumlar:
  Oturum ismi: <başlık>
  Makine: <makine adı>
  Klasör: <klasör>
  Prompt: <devir notu prompt'u>
```

- Girintisiz `Oturum ismi:` satırı bir ana blok başlatır.
- İki boşluk girintili bloklar, üstündeki bloğun alt oturumlarıdır. Her seviye iki boşluk daha girintilidir.
- `Alt oturumlar:` satırı yalnız alt oturumu olan blokta vardır.
- `yazılmayan N oturum` satırı, panelin yazmadığı derin oturumları sayar. Bu satırı rapora aynen ekle.
- `Prompt:` satırı, o bloğun oturumunun ilk işidir. Bu oturum yalnız kendi bloğunun prompt'unu uygular.
- `Prompt: devir notu yok. Transcript: <yol>` satırında devir notu yoktur. O bloğun oturumu transcript dosyasını okur.

- `Önce clear: evet` satırını panel yazmaz. Skill bu satırı yalnız var olan oturuma giden mesaja koyar. Satır, işaret satırının hemen altında durur.

Blok metni: bir blok ve altındaki bütün bloklar. Blok metnini göndermeden önce girintiyi azalt. Bloğun ilk satırı girintisiz olur. Blok metninin önüne işaret satırını ve bir boş satır koy.

Clear'lı blok metni: işaret satırı, altında `Önce clear: evet` satırı, sonra bir boş satır, sonra blok. Var olan oturuma her zaman clear'lı blok metnini gönder. Yeni açılan oturuma `Önce clear: evet` satırını yazma.

Neden: var olan oturumda eski bağlam durur. Eski bağlam ve taşınan not birlikte kalırsa oturum biten işleri yeniden önerebilir.

## Hazırlık

1. Araçları yükle. ToolSearch sorgusu: `select:mcp__ccd_session_mgmt__list_sessions,mcp__ccd_session_mgmt__send_message,mcp__ccd_session_mgmt__detach_session,mcp__ccd_session_mgmt__set_session_title,mcp__ccd_session__start_session,mcp__ccd_session__list_start_targets`.
2. Bu makinenin adını bul. Komut: `python3 -c 'import socket; print(socket.gethostname().split(".")[0])'`.
3. Bu login'in oturumlarını oku. Çağrı: `list_sessions` ile `limit: 500`. Bu liste arşivlenmiş oturumları içermez.
4. SSH bağlantılarını oku. Çağrı: `list_start_targets`.
5. Blokları ayır. Bir blokta `Oturum ismi:` satırı yoksa o blok eksiktir. Bir blokta `Klasör:` satırı yoksa veya değeri `bilinmiyor` ise o blok da eksiktir. Eksik bloğu raporda "başarısız: blok eksik" diye yaz. Öteki blokları işle.

## Eşleştirme

Bir blok, bu login'deki bir oturumla iki koşul doğruysa eşleşir:

1. Oturumun başlığı, bloktaki `Oturum ismi:` değeriyle aynıdır.
2. Oturumun klasörü, bloktaki `Klasör:` değeriyle aynıdır. Klasörde `/.claude/worktrees/` varsa yalnız ondan önceki kısmı karşılaştır.

- Birden çok oturum eşleşirse `lastActivityAt` değeri en yeni olanı seç.
- `list_sessions` makine adı vermez. Bu yüzden eşleştirme makineye bakmaz.
- Bu oturum `list_sessions` sonucunda yoktur. Bu yüzden bu oturum hiçbir blokla eşleşmez.

## Yeni oturumun yeri

Bloğun makinesini şu sırayla bul. İlk uyan kural geçerlidir.

1. `Makine:` değeri bu makinenin adıysa oturumu bu makinede aç.
2. Bir SSH bağlantısının adı `Makine:` değeriyle aynıysa oturumu o bağlantıda aç. Büyük ve küçük harf farkını yok say.
3. SSH bağlantısının adını `/` işaretinden böl. Bir parça `Makine:` değeriyle aynıysa ve böyle tek bağlantı varsa oturumu o bağlantıda aç.
4. Bir SSH bağlantısının `recentFolders` listesinde bloktaki klasör varsa ve böyle tek bağlantı varsa oturumu o bağlantıda aç. Bloktaki klasörün ana repo klasörü de sayılır.
5. Bloktaki klasör bu makinede varsa oturumu bu makinede aç. Bloktaki klasörün ana repo klasörü de sayılır. Kontrol komutu: `test -d '<klasör>'`.
6. Hiçbir kural uymazsa oturumu açma. Raporda "başarısız: <makine> makinesine buradan ulaşılamıyor, bloğu o makinedeki bir oturumda yapıştır" yaz. `<makine>` bloktaki `Makine:` değeridir. Örnek: metin bir SSH makinesindeki oturumda yapıştırıldı, blok ise Mac'e ait.

`start_session` alanları:

- Oturum bu makinede açılırsa `cwd` bloktaki klasördür.
  - Klasör bir worktree ise ve duruyorsa `use_worktree: false` ver.
  - Klasör bir worktree ise ve durmuyorsa `cwd` ana repo klasörüdür. `use_worktree: true` ver.
  - Klasör bir worktree değilse `use_worktree: false` ver.
  - Klasör yoksa ve ana repo klasörü de yoksa oturumu açma. Raporda "başarısız: klasör yok" yaz.
- Oturum bir SSH bağlantısında açılırsa `target: "ssh"` ver. `host` bağlantının adıdır. `cwd` bloktaki klasördür. `use_worktree: false` ver.
- Her durumda `context: "fresh"` ver.
- `title` bloktaki `Oturum ismi:` değeridir. Sonraki taşıma bu başlıkla eşleşir.
- `prompt` bloğun blok metnidir.
- `background` şu metindir: "Bu oturum başka bir Claude login'inden taşındı. Kullanıcı /oturum panelinden taşıma metnini kopyaladı. Kullanıcı metni bu login'de yapıştırdı. Prompt'taki blok bu oturumun devir notunu ve alt oturumlarını verir. oturum-tasi skill'i bu bloğu işler."

## Kullanıcı yapıştırdı

Kullanıcı taşıma metnini yapıştırarak blokların açılmasını istedi. Bu yüzden `start_session` çağrısında `initiation: "user_asked"` ver.

### Tek ana blok

Önce ana blok için eşleşen oturumu ara. Bkz. "Eşleştirme".

- Ana blok bir oturumla eşleşirse ana bloğun oturumu bu login'de zaten var. O oturuma clear'lı blok metnini gönder. Çağrı: `send_message`. Sonra raporu yaz ve dur. Bu oturumun başlığını değiştirme. Alt blokları işleme. `Prompt:` satırını uygulama.
- Ana blok hiçbir oturumla eşleşmezse iki koşula bak. Klasörleri "Eşleştirme" bölümündeki gibi karşılaştır.
  - Birinci koşul: yapıştırılan metin bu oturumun ilk kullanıcı mesajıdır.
  - İkinci koşul: bu oturumun klasörü bloktaki klasörle aynıdır.
  - İki koşul da doğruysa bu oturum ana bloğun oturumudur. Aşağıdaki adımları uygula.
  - Bir koşul yanlışsa ana blok için yeni oturum aç. Çağrı: `start_session` ile `wake_when_done: true`. Sonra "İki veya daha çok ana blok" bölümünün 4. adımından devam et.

1. Bu oturumun başlığını ana bloğun `Oturum ismi:` değeri yap. Çağrı: `set_session_title` ile `session_id: "self"`. Başlık zaten aynıysa bu adımı atla.
2. Her doğrudan alt blok için eşleşen oturumu ara.
3. Alt blok bir oturumla eşleşirse o oturuma clear'lı blok metnini gönder. Çağrı: `send_message`.
4. Alt blok hiçbir oturumla eşleşmezse yeni oturum aç. Çağrı: `start_session`. Bkz. "Yeni oturumun yeri".
5. İlk raporu yaz. Bkz. "Rapor".
6. Ana bloğun `Prompt:` satırını uygula.

Açılan alt oturumların ilk turu bitince Desktop bu oturumu uyandırır. O turda son raporu yaz. O turda `start_session` çağırma.

### İki veya daha çok ana blok

Bu oturum dağıtıcıdır. Dağıtıcı hiçbir bloğun `Prompt:` satırını uygulamaz. Dağıtıcı yalnız dağıtır ve rapor yazar.

1. Her ana blok için eşleşen oturumu ara.
2. Ana blok bir oturumla eşleşirse o oturuma clear'lı blok metnini gönder. Çağrı: `send_message`.
3. Ana blok hiçbir oturumla eşleşmezse yeni oturum aç. Çağrı: `start_session` ile `wake_when_done: true`.
4. İlk raporu yaz.

Açılan ana oturumların ilk turu bitince Desktop dağıtıcıyı uyandırır. O turda şu adımları uygula:

1. Ailedeki oturumları oku. Çağrı: `list_sessions` ile `linked: true`.
2. Her açılan ana oturum için `startedBy` değeri o oturum olan satırları say. Bu sayı, rapordaki "N alt oturum açtı" değeridir.
3. Her açılan ana oturumu üst düzeye taşı. Çağrı: `detach_session`.
4. Son raporu yaz.
5. Bir açılan ana bloğun alt bloğu varsa kullanıcıya şunu yaz: "<başlık> oturumunda alt oturumlar kart olarak bekliyor. O oturumda karta tıkla veya 'kartları başlat' yaz."

Bu uyanma turunda `start_session` çağırma.

## Başka oturumdan mesaj geldi

Bu oturum bloğun oturumudur. Bu oturumu başka bir oturum açtı veya ona mesaj gönderdi. Böyle bir turda yeni oturum açılamaz. Bu yüzden eksik alt oturum için kart öner. Bu oturumun başlığını değiştirme.

1. Her doğrudan alt blok için eşleşen oturumu ara.
2. Alt blok bir oturumla eşleşirse o oturuma clear'lı blok metnini gönder. Çağrı: `send_message`.
3. Alt blok hiçbir oturumla eşleşmezse kart öner. Çağrı: `start_session` ile `initiation: "own_initiative"`. `title`, `prompt`, `background` ve `context` alanları "Yeni oturumun yeri" bölümündeki gibidir.
4. Kart `cwd` ve `host` alamaz. Kart bu oturumun klasöründe açılır.
   - Her kartta `use_worktree: false` ver. Neden: SSH makinesinde `use_worktree: true` kartı açılırken düşer. Hata `remote_path_rejected` idi (2026-12-09).
   - İki klasör farklı repo'daysa kart önerme. Raporda "başarısız: kart başka klasörde açılamaz" yaz.
   - Alt bloğun klasörü farklıysa kartın `prompt`'unun başına şu satırı koy: "Bu oturum üst oturumun klasöründe açıldı. Asıl klasörün: <alt bloğun klasörü>. Dosya değiştirmeden önce bu farkı kullanıcıya söyle."
5. Kısa rapor yaz. Her kart için kartın başlığını ve alt bloğun klasörünü yaz. Kullanıcıya şu satırı yaz: "Kartları açmak için karta tıkla veya bu oturumda 'kartları başlat' yaz."
6. Bloğun `Prompt:` satırını uygula.

## Clear isteği geldi

Bu oturum bu login'de zaten vardı. Kullanıcı bu oturumun yalnız taşınan devir notuyla devam etmesini istedi (2026-12-22). Bu oturum kendini clear eder. Clear sonrası `handoff-load.sh` hook'u taşınan notu yükler. Hook bu oturumun kendi eski notunu yüklemez.

1. `Prompt:` satırından devir notunun yolunu al. Yol `-handoff-` içerir ve `.md` ile biter.
2. Satır `devir notu yok` diyorsa clear çağırma. "Başka oturumdan mesaj geldi" bölümünü uygula. Raporda "clear yapılmadı: devir notu yok" yaz.
3. Yükleme kaydını yaz. Blok metninde `Önce clear: evet` satırı olmaz. Komut:

   ```
   "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/hooks/handoff-next.sh" '<devir notunun yolu>' <<'BLOK'
   <blok metni>
   BLOK
   ```

4. Komut `ok <oturum kimliği>` yazmazsa clear çağırma. "Başka oturumdan mesaj geldi" bölümünü uygula. Raporda "clear yapılmadı: <hata>" yaz.
5. Bu oturumda arka plan işi varsa clear çağırma. Örnek arka plan işi: background komut, subagent, loop. `clear_session` bu işleri durdurur. Kullanıcıya şu satırı yaz: "Bu oturumda arka plan işi var: <iş>. Taşınan not için bu oturumda /clear yaz." Sonra dur.
6. Clear'ı çağır. Önce aracı yükle. ToolSearch sorgusu: `select:mcp__ccd_session_mgmt__clear_session`. Çağrı: `clear_session` ile `session_id: "self"`. Clear bu tur bitince olur. Sonuç "a hook then changed it" diyorsa çağrıyı bir kez, sonuçta yazan girdiyle yinele.
7. Auto mod çağrıyı reddedebilir. O zaman başka araç çağırma ve turu bitir. Clear için başka yol arama. Kullanıcıya şu satırı yaz: "Uygulama temizleme izni sorarsa izin ver. Sormazsa bu oturumda /clear yaz." Uygulama izni tur bitince sorar. İzin gelirse aynı girdiyle çağrıyı bir kez yap. Bu akış 2026-12-22'de görüldü. Araç hiç yoksa kullanıcıya yalnız "/clear yaz, sonra 'devam' yaz" satırını yaz. Yükleme kaydı kullanıcının yazdığı /clear için de geçerlidir.
8. Çağrı kabul edildiyse kullanıcıya şu satırı yaz: "Bu oturum şimdi temizlenecek. Sonra bu oturuma 'devam' yaz."

Bu turda alt blokları işleme. Bu turda `Prompt:` satırını uygulama. Bu turda devir notu yazma. Neden: kayıttan sonra yazılan devir notu, taşınan notun yerine yüklenir.

Yükleme kaydı 3 gün geçerlidir.

## Clear sonrası

Hook taşınan notu bağlama koydu. Hook blok dosyasının yolunu yalnız alt oturum varsa yazar. Bu bölümü kullanıcının başlattığı ilk turda uygula. Böyle bir turda `start_session` oturum açabilir.

1. Blok dosyasını oku.
2. "Hazırlık" bölümünü uygula.
3. Her doğrudan alt blok için eşleşen oturumu ara.
4. Alt blok bir oturumla eşleşirse o oturuma clear'lı blok metnini gönder. Çağrı: `send_message`.
5. Alt blok hiçbir oturumla eşleşmezse yeni oturum aç. Çağrı: `start_session` ile `initiation: "user_asked"`. Bkz. "Yeni oturumun yeri".
6. Raporu yaz. Rapor yalnız alt blokları sayar.
7. Blok dosyasını sil. Komut: `rm '<blok dosyası>'`.

`Prompt:` satırını uygulama. Hook notu zaten yükledi.

## Rapor

Rapor, bu oturumun işlediği her bloğu bir satıra yazar. Tek ana blokta bu oturumun kendi bloğu rapora girmez. Ana blok var olan bir oturumla eşleştiyse rapor yalnız ana bloğun satırıdır.

| Durum | Ne zaman |
|---|---|
| mesaj gitti (teslim) | `send_message` sonucunda `delivery: delivered` var. |
| mesaj gitti (kuyrukta) | `send_message` sonucunda `delivery: queued` var. |
| mesaj gitti (belirsiz) | `send_message` sonucunda `delivery: unconfirmed` var. |
| kart bekliyor: N | Mesaj giden ana bloğun N alt bloğu bu login'de hiçbir oturumla eşleşmedi. Bu durumu mesaj durumunun arkasına ekle. |
| açıldı, çalışıyor | `start_session` oturumu açtı. Oturumun ilk turu henüz bitmedi. Yalnız ilk raporda kullan. |
| yeni açıldı, N alt oturum açtı | Açılan oturumun ilk turu bitti. Yalnız son raporda kullan. |
| başarısız: sebep | Oturum açılmadı veya mesaj gitmedi. |

Mesaj giden her oturum kendini clear etmeyi dener. Clear'dan sonra tur kendiliğinden başlamaz. Mesaj giden oturum varsa raporun altına şu satırı yaz: "Mesaj giden oturumlara bak. Temizleme izni isteyen oturumda izin ver. Sonra her birinde 'devam' yaz."

Son satır toplamdır: `N oturum: X mesaj, Y yeni, Z başarısız`.

Örnek ilk rapor:

```
Taşıma raporu (ilk)
1. Kart akışı: mesaj gitti (teslim), kart bekliyor: 1
2. Zeta işi: açıldı, çalışıyor
3. Dba işleri: başarısız: mbp makinesine buradan ulaşılamıyor, bloğu o makinedeki bir oturumda yapıştır
3 oturum: 1 mesaj, 1 yeni, 1 başarısız
```

## Hatalar

- `start_session` hata verirse o bloğu raporda "başarısız: <hata>" diye yaz. Aynı çağrıyı tekrar yapma.
- `send_message` hata verirse o bloğu raporda "başarısız: <hata>" diye yaz. Aynı çağrıyı tekrar yapma.
- Bir araç yüklenmezse o araca bağlı blokları raporda "başarısız: <araç adı> yok" diye yaz.
- `send_message` aracı yoksa `SendMessage` aracını kullan. `to` alanına oturumun `sessionId` değerini yaz.
