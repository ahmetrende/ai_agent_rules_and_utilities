# Login taşıma: devir notlarını alt oturumlarıyla başka login'e taşıma

Tarih: 2026-12-09. Durum: kullanıcı tasarımı onayladı, spec onayı bekleniyor.

## Amaç

Kullanıcının iki Claude login'i var. Bir login'in limiti bitince işe öteki login'le devam ediyor. Desktop her login'in oturumlarını ayrı tutuyor. Alt oturum, başlatıldığı login'de kalıyor. Bu yüzden yeni login'de ana oturum da alt oturumları da görünmüyor.

Kullanıcının istekleri, kendi sözleriyle:

- "devir notu bilgilerini kopyala dediğimde; ana oturumun devir notunu ve ona bağlı alt oturumların devir notu bilgisini kopyalamalı ve diğer tarafa gittiğimde o taraf aynı alt oturumları açabilmeli."
- "aktif olarak 10 oturumda çalışıyorum. limitim bitti, diğer logine girdiğimde bu 10 devir notunu ilgili oturumlara girsin. eğer oturum yoksa yeni session başlatsın"
- "tek yapıştırma sonrası başarılı / başarısız raporu da istiyorum."

Başarı ölçütü: eski login'de bir kopyalama, yeni login'de bir yapıştırma. Sonunda her oturum ya devam ediyor ya da raporda nedeniyle başarısız görünüyor. Alt oturumlar kendi ana oturumlarının altında görünüyor.

## Kullanıcı kararları

| Karar | Seçim | Tarih |
|---|---|---|
| Yeni login'de başlatma | Tek yapıştırma: kopyalanan metin bir oturuma yapıştırılır, o oturum dağıtır | 2026-12-08 |
| Alt oturumun yeri | Kendi ana oturumunun altında | 2026-12-08 |
| Var olan ana oturumun eksik alt oturumları | Ana oturum her biri için kart gösterir, kullanıcı tıklar | 2026-12-08 |
| Rapor | Yapıştırmadan sonra her oturum için başarılı / başarısız satırı | 2026-12-08 |

## Doğrulanan olgular

- Desktop oturum kayıtları `~/Library/Application Support/Claude/claude-code-sessions/<hesap>/<org>/local_<id>.json` altında, login başına bir klasörde durur. `list_sessions` yalnız o an açık login'in oturumlarını verir (2026-12-08: 67 açık kayıt, 66 satır, çağıran oturum hariç).
- Alt oturum satırında `startedBy` ve `nestedUnder` alanları vardır (`list_sessions`). 24 alt oturumun hepsi ana oturumuyla aynı login'deydi. İki login'in oturum kimlikleri ve transcript kimlikleri ortak değildi.
- Deneme 1 (2026-12-08): `start_session` ile açılan bir oturum, ilk turunda kendi alt oturumunu `start_session` ile açtı. Alt oturum onun altında listelendi.
- Deneme 2 (2026-12-08): başka bir oturumun mesajıyla uyanan oturum `start_session` çağırmadı. Model kendi kuralını gösterdi: böyle bir turda yalnız kart önerilebilir. Uygulamanın da engelleyip engellemediği denenmedi.
- `detach_session`, bir oturumun açtığı oturumu üst düzeye taşır. Taşınan oturumun turları bitince açan oturuma artık haber gitmez.
- `send_message` sonucu teslim durumunu verir: "delivered", "queued" veya "unconfirmed". Desktop oturumundan notun okunduğuna dair geri bildirim gelmez.

## Doğrulanmayanlar

- Limiti bitmiş login'de `/oturum` panelinin çalışması. Panel model kullanmaz, bu yüzden çalışması beklenir.
- Uygulamanın, mesajla uyanan oturumun `start_session` çağrısını kendisinin de reddetmesi.
- Alt oturumları olan bir oturum `detach_session` ile taşınınca alt oturumların onun altında kalması.

## Tasarım

### 1. Kopyalama (eski login'de, `/oturum` paneli)

Panel, `list_sessions` satırlarından `startedBy` alanını da saklar. Bir panel satırının alt oturumları şunlardır: `startedBy` değeri bu satırın Desktop oturumu olan ve arşivlenmemiş Desktop oturumları. Desktop satırı ile panel satırı bugünkü gibi eşleşir: aynı başlık ve aynı klasör.

"Prompt'u kopyala":

- Alt oturumu olmayan satırda çıktı değişmez. Yalnız prompt kopyalanır.
- Alt oturumu olan satırda taşıma metni kopyalanır. Metinde bu satır tek ana blok olur.

"Seçilenlerin bilgilerini kopyala" her zaman taşıma metni kopyalar. Seçili her satır bir ana blok olur. Seçili bir alt oturumun ana oturumu da seçiliyse alt oturum yalnız ana bloğun altında yazar.

Taşıma metninin biçimi:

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

- Bloklar arasında boş satır olur. Alt oturum blokları iki boşlukla girintilenir.
- Alt oturumun da alt oturumu varsa onlar iki boşluk daha girintili yazılır. En çok 3 seviye yazılır. Daha derin oturumlar yazılmaz ve metnin sonunda "yazılmayan N oturum" satırı olur.
- Devir notu olmayan oturumun prompt satırı şöyledir: `Prompt: devir notu yok. Transcript: <transcript yolu>`. Transcript yolu bilinmiyorsa `Transcript: bilinmiyor` yazar.
- Makine adı `sessions.py` satırından gelir. Bu Mac için yerel makine adı yazılır.

### 2. Yapıştırma (yeni login'de)

Kullanıcı taşıma metnini bir oturuma yapıştırır. İlk satırdaki `[oturum:tasima v1]` işareti `oturum-tasi` skill'ini çağırır. Skill şu adımları uygular.

Metinde tek ana blok varsa yapıştırılan oturum o ana oturum olur:

1. Ana bloğun prompt'unu okur ve işe devam eder.
2. Her alt oturum için bu login'de eşleşen oturumu arar (bkz. Eşleştirme).
3. Eşleşen alt oturuma `send_message` ile kendi bloğunu gönderir.
4. Eşleşmeyen alt oturumu `start_session` ile açar. Bu tur kullanıcının yapıştırmasıyla başladığı için açma izinlidir.
5. Raporu yazar.

Metinde iki veya daha çok ana blok varsa yapıştırılan oturum dağıtıcı olur:

1. Her ana blok için bu login'de eşleşen oturumu arar.
2. Eşleşen ana oturuma `send_message` ile kendi bloğunu gönderir. Mesaj, eksik alt oturumlar için kart önermesini söyler, çünkü mesajla uyanan tur oturum açamaz.
3. Eşleşmeyen ana oturumu `start_session` ile açar. Açılan oturumun brief'i kendi bloğudur. O oturum ilk turunda tek ana blok kuralını uygular ve alt oturumlarını kendisi açar.
4. Açılan ana oturumun ilk turu bitince dağıtıcı onu `detach_session` ile üst düzeye taşır.
5. Yapıştırma turunun sonunda ilk raporu yazar. Açılan bütün oturumların ilk turu bitince son raporu yazar.

Dağıtıcı işe kendisi devam etmez. Yalnız dağıtır ve rapor yazar.

### 3. Eşleştirme

Bu login'deki bir oturum, bloktaki oturumla şu üçü aynıysa eşleşir: başlık, makine ve klasör. Worktree klasöründe ana repo klasörü karşılaştırılır. Arşivlenmiş oturum eşleşmez. Birden çok oturum eşleşirse son hareketi en yeni olan seçilir.

### 4. Yeni oturumun yeri

- Makine bu Mac ise oturum bloktaki klasörde açılır (`cwd`).
- Makine bir SSH makinesiyse skill önce `list_start_targets` çağırır. Adı makine adıyla aynı olan SSH bağlantısı seçilir. Yoksa son klasörleri bloktaki klasörü içeren bağlantı seçilir. İkisi de yoksa oturum açılmaz ve raporda "başarısız: SSH bağlantısı bulunamadı" yazar.
- Bloktaki klasör bir worktree ise ve hâlâ duruyorsa oturum o klasörde açılır (`use_worktree` false). Klasör silinmişse oturum ana repo klasöründe açılır.
- Yeni oturumun başlığı bloktaki başlıktır. Böylece sonraki taşımada eşleşir.

### 5. Rapor

Rapor iki adımdır. İlk rapor yapıştırma turunun sonunda yazılır: mesaj gitti, açıldı veya başarısız. Son rapor, açılan bütün oturumların ilk turu bitince yazılır. Uygulama bu anda dağıtıcıyı uyandırır. Her oturum bir satırdır:

| Durum | Anlamı |
|---|---|
| mesaj gitti (teslim / kuyrukta / belirsiz) | Var olan oturuma mesaj gitti. Notun okunduğu bilinmez. |
| yeni açıldı, N alt oturum açtı | Yeni açılan oturumun ilk turu bitti. |
| kart bekliyor: N | Var olan ana oturumun N eksik alt oturumu kart bekliyor. Bu sayı yalnız ana oturum raporunu gönderirse bilinir. |
| başarısız: sebep | Oturum açılamadı veya mesaj gitmedi. |

Son satır toplamdır: "N oturum: X mesaj, Y yeni, Z başarısız".

### 6. Talimatın yeri

Dağıtma talimatı `skills/oturum-tasi/SKILL.md` dosyasındadır. `install.sh` içindeki `ALL_SKILLS` listesine eklenir ve her makinede `~/.claude/skills` altına bağlanır. Taşıma metni yalnız veri taşır. Talimat değişince eski metinler de yeni talimatla işlenir.

## Hata durumları

- Metin `[oturum:tasima v1]` ile başlamıyorsa skill çalışmaz.
- Bir blokta başlık veya klasör yoksa o blok raporda "başarısız: blok eksik" olur. Öteki bloklar işlenir.
- `start_session` veya `send_message` hata verirse oturum raporda "başarısız: <hata>" olur. Skill aynı çağrıyı tekrar denemez.
- Açılan bir oturum ilk turunu bitirmezse son rapor yazılmaz. İlk raporda o satır "açıldı, çalışıyor" olarak kalır.

## Kapsam dışı

- Panelde ayrı bir "devirleri uygula" düğmesi. Kullanıcı tek yapıştırmayı seçti.
- Eski login'in Desktop kayıtlarını yeni login'in klasörüne kopyalamak. Uygulamanın iç dosyalarıdır.
- Limiti bitmiş oturumlara yeni devir notu yazdırmak. Limit bitince oturum tur çalıştıramaz. Taşınan şey en son yazılmış nottur.

## Test

Mod testleri (`hooks/register.test.tsx`):

1. Alt oturumu olan satırda "Prompt'u kopyala" taşıma metnini koyar. Metin işaret satırıyla başlar ve alt oturum bloğunu içerir.
2. Alt oturumu olmayan satırda "Prompt'u kopyala" yalnız prompt koyar.
3. Arşivlenmiş alt oturum metne girmez.
4. Ana oturumu da seçilen alt oturum metinde bir kez, ana bloğun altında yazar.
5. Devir notu olmayan oturumda prompt satırı transcript yolunu verir.
6. 3 seviyeden derin oturum yazılmaz ve "yazılmayan N oturum" satırı çıkar.
7. `list_sessions` okunamazsa metin alt oturumsuz yazılır ve panel bunu bir satırla söyler.

Kurulum testi: `scripts/verify.sh` skill'in kurulu olduğunu ve `install.sh --check` sonucunu kontrol eder.

Kabul denemesi (iki login'le, kullanıcıyla):

1. Eski login'de alt oturumu olan bir ana oturumun prompt'unu kopyala. Yeni login'de boş bir oturuma yapıştır. Alt oturumlar onun altında açılmalı ve rapor gelmeli.
2. Eski login'de üç oturum seç ve kopyala. Biri yeni login'de aynı adla var olsun. Yapıştırınca o oturuma mesaj gitmeli, ikisi yeni açılmalı, rapor üç satır olmalı.
3. Limiti bitmiş login'de `/oturum` panelini aç ve kopyala.
