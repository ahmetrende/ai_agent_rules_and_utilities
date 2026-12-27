# oturum modu: Claude oturumları ve devir notları ekranı

Mod `/oturum` komutunu ve Claude Desktop'ta bir yan panel ekler. Panel bu makinedeki ve SSH ile bağlı makinelerdeki oturumları gösterir. Her oturumun son devir notunun metadata'sı da görünür.

Kaynak: `local-mods/oturum/`. Mod hook, ayar veya not değiştirmez. Yalnız kendi tarama cache'ini yazar (bkz. "Tarama cache'i"). İki iş dışında bir şey göndermez. "Toplu devir notu" düğmesine basınca seçilen oturumlara mesaj gönderir. Oturumun başlığını Desktop uygulaması verdiyse aynı başlığı aynen yeniden yazar (bkz. "Başlık kilidi").

## Ne gösterir

`/oturum` çalışınca iki şey olur. Komut cevabı yalnız özeti yazar: başlık satırı, kullanım ölçümleri ve sayılar. Yan panel açılır ve oturumları arama, filtre ve sıralamayla listeler.

Panel devir notu olan oturumları ve açık oturumları gösterir. Kapalı ve notsuz oturumların sayısı en altta yazar. `agent-a9` gibi alt agent oturumları gösterilmez.

Bot oturumları da gösterilmez. Bot oturumunu bir program Agent SDK veya `claude -p` ile açar. Örnek: Slack bot'u, alarm bot'u. Transcript'in ilk 50 satırındaki `entrypoint` değeri `sdk-` ile başlar (`sdk-py`, `sdk-ts`, `sdk-cli`). Desktop (`claude-desktop`) ve terminal (`cli`) oturumları gösterilir. Sayıları en altta "bot N gizli" olarak yazar. 2026-12-01 ölçümü: bir makinede 7 günde 259 bot oturumu vardı, hiçbirinde devir notu yoktu.

Her oturum bir bloktur. Bloklar numaralıdır ve aralarında bir boş satır vardır. Blokta şunlar yazar:

- Kalın başlık: numara ve oturum adı. Oturum adı önce `customTitle`, yoksa `aiTitle`, ikisi de yoksa oturum kimliğinin ilk 8 karakteridir.
- Küçük satır: makine · hesap · devir notunun son yazılma saati (`yyyy-MM-dd HH:mm`, Türkiye saati). Yerel makine "Mac (bu makine)" diye yazar.
- Klasör: yeni oturumun açılacağı klasör. Worktree oturumunda ana repo klasörüdür.
- Uyarılar, yalnız gerektiğinde: "⚠ nottan sonra 2 sa daha çalıştı" (oturum devir notundan 10 dakikadan uzun süre sonra da çalıştıysa not eski olabilir) ve "⚠ detay notu yok".
- Sohbetteki cevap yalnız özettir (2026-12-14'ten beri): başlık satırı, kullanım ölçümleri ve sayılar. Oturum listesi yalnız yan paneldedir. `sessions.py --text` listeyi yine yazar. Orada prompt code block'ta yazar. Devir notunun yolu prompt'un içindedir, ayrıca yazılmaz. Yan panelde prompt yazmaz: "Prompt'u kopyala" ve "Klasörü kopyala" düğmeleri panoya kopyalar.

Prompt: "Önceki oturumun işine devam ediyorum. <yol> devir notunu ve bağlı detay notunu tamamen oku. Açık görünen her işin bitmediğini git log ve dosyalarla doğrula. READ FIRST bölümünü özetle ve onayımı bekle."

Panel son harekete göre sıralar ve hepsini gösterir. `sessions.py --text` çıktısında devir notu en yeni olan üsttedir ve en çok 15 oturum yazar.

Yan panelin üstünde son yenileme saati ve "Yenile" düğmesi, altında arama kutusu (oturum adı, yol veya hesap), onun altında yan yana dört açılır menü vardır: zaman, hesap, makine ve sıralama (yeniden eskiye, eskiden yeniye, ada göre).

### Zaman

Zaman menüsü listenin kaç gün geriye gideceğini seçer: son 3, 7, 14 veya 30 gün. Varsayılan 7 gündür. Bu pencerede hareket eden oturumlar listelenir. Seçim değişince script o gün sayısıyla yeniden çalışır ve "Son N günün oturumları yükleniyor" bildirimi çıkar. Seçim `/oturum` ve "Yenile" için de geçerlidir. Alt satır pencereyi yazar: "Son 7 gün · Gösterilen: ...".

Pencere büyüdükçe tarama uzar. 2026-11-29'da üç makinede ölçülen süreler: 3 gün 0,9 sn, 7 gün 5 sn, 14 gün 15 sn, 30 gün 23 sn. 2026-12-27'den beri tarama cache kullanır: Mac'te 30 günlük tarama ilk seferde 20 sn, sonra 0,2 sn sürdü.

İki okuma aynı anda çalışabilir. Örnek: menüden 30 gün, hemen sonra 3 gün seçilir. Panel yalnız en son başlayan okumanın sonucunu tutar. Geç biten eski okuma yeni verinin üstüne yazmaz.

### Tarama cache'i

`sessions.py` her transcript'in tarama sonucunu dosyanın boyutu ve zamanıyla birlikte `~/.claude/oturum-cache.json` dosyasında tutar. Değişmeyen transcript yeniden okunmaz. Neden: panel toplu devir isteğinden sonra listeyi 10 sn'de bir okuyor.

- Dosyayı yalnız kullanıcı okuyabilir (mod 600). İçinde oturum adı, klasör ve son üç mesajın kısaltılmış metni vardır. Hepsi transcript'ten gelir.
- Silinen veya 30 gündür değişmeyen transcript'in kaydı dosyadan çıkar.
- Script değişince cache kullanılmaz, yeniden yazılır.
- Dosyayı silebilirsin. Sonraki okuma baştan tarar.

### Hesap

Hesap, oturumun başladığı Claude organizasyonudur. Transcript bunun kimliğini tutar (`credential_org`). Kimliğin adı `local/accounts.md` dosyasından gelir. Örnek: `local.example/accounts.md`. Dosyada olmayan veya transcript'te kimliği olmayan oturumda "hesap bilinmiyor" yazar. Hesap menüsünün varsayılanı "Bu hesap"tır: paneli açan oturumun hesabı. "Tümü" bütün hesapları gösterir.

Bir oturum öteki login'e taşınınca aynı ad ve klasörde iki transcript olur. Desktop listesi yalnız o anki login'in oturumlarını verir. Bu yüzden panel o anki hesabın transcript'ini seçer (2026-12-27):

- Desktop oturumu o anki hesabın transcript'iyle eşleşir. Öteki hesabın daha yeni transcript'i bu oturumu almaz.
- Arşiv listesi öteki hesabın satırını gizlemez.
- Aynı adlı açık oturum önce o anki hesabın transcript'ine eşlenir.
- 10 dakika içinde taşınan oturum, eski login'de "/clear öncesi" sayılmaz. Yeni login'de sayılır.

## İçerikte arama

Panelde ikinci bir kutu vardır: "İçerikte ara: notlar, memory, transcript (bütün makineler)". Sözcüğü yaz ve Enter'a bas. `/oturum ara` paneli açar, liste yenilenmez. Kısa yol: `/oturum ara <sorgu>` aramayı hemen başlatır.

Arama bu makinede ve `local/machines.md` makinelerinde aynı anda çalışır. İndeks yoktur. Her arama dosyaları yeniden okur. Ölçüm (2026-12-07): Mac'te 5,3 GB transcript 8 süreçle 4-6 sn. 4,9 GB transcript'li bir Linux makinesinde disk cache boşken ilk arama 25 sn, sonraki aramalar 5 sn. Bellek en çok 600 MB.

Aranan yerler:

- Transcript'ler: senin yazdığın mesajlar, Claude'un metni ve araç girdileri (komut, SQL). Araç girdisinin yalnız değerleri aranır, alan adları (`command`, `file_path`) aranmaz. Araç çıktıları, thinking ve eklenen bağlam aranmaz. Bot oturumları ve alt agent transcript'leri (`agent-*.jsonl`) aranmaz.
- Devir notları ve detay notları: `.claude` klasörleri ve `~/.claude/handoff-archive`. Transcript silinse de not bulunur. Arama ev klasöründen en çok 6 klasör derine iner. `worktrees`, `node_modules`, `.git`, `Library`, `.Trash`, `.cache` ve `.npm` klasörlerine girmez. Bu yüzden worktree içindeki taslak not çıkmaz. Ev klasörü dışında açılan projelerin not klasörleri de okunur.
- Dökümler (`~/.claude/handoff-dumps`): yalnız oturumun transcript'i artık yoksa.
- Memory dosyaları: `~/.claude/projects/*/memory/*.md`.

Kurallar:

- Büyük/küçük harf ayrımı yoktur. `İ`, `I`, `ı` ve `i` aynı harf sayılır.
- Sözcükler VE ile bağlanır. Bütün sözcükler aynı mesajda veya aynı satırda geçmelidir.
- 2 harften kısa sözcük atılır. En çok 6 sözcük kullanılır.

Sonuç kartında başlık, `makine · hesap · son eşleşme · N eşleşme · kaynaklar` satırı, alıntı ve kopyalama düğmeleri vardır. Transcript eşleşmesinde hesap, eşleşmenin olduğu andaki hesaptır. Satır yalnız notta eşleştiyse hesap, transcript'teki son hesaptır. Klasörü o makinede olmayan oturumda makine adından sonra "klasör bu makinede yok" yazar. Bu satır Desktop'un bir SSH oturumundan tuttuğu kopya olabilir. Bazen SSH makinesinde transcript silinir ama devir notu kalır. Bu durumda iki satır birleşir. Satır SSH makinesinde kalır, hesap ve transcript eşleşmeleri kopyadan gelir. En yeni eşleşme üsttedir. Panel en çok 30 sonuç, komut cevabı en çok 15 sonuç gösterir. "Aramayı kapat" sonuç bölümünü gizler.

Alıntıda bilinen gizli bilgi biçimleri `***` olur (2026-12-27, kullanıcı kararı): `password=...`, `--password ...`, `IDENTIFIED BY '...'`, URL içindeki şifre, Bearer değeri, private key, AWS, GitHub, Slack, GitLab ve Google anahtarları, JWT. Bu biçimlere uymayan bir gizli bilgi yine görünebilir. `/oturum ara <sorgu>` cevabı çalışan oturumun transcript'ine girer. Panel kutusundaki arama transcript'e girmez.

## Toplu devir notu

Panel, açık Claude oturumlarından seçtiklerine devir notu yazma isteği gönderir. Ayrı bir liste getirme düğmesi yoktur. `/oturum` ve "Yenile" düğmesi hem `sessions.py` verisini hem de açık oturumları (`ListAgents` aracı) yeniler.

1. Her satırda ☐ kutusu vardır. Kutu satırın ilk satırıdır. 2026-12-14'ten önce yalnız istek gidebilen satırların kutusu vardı. Kullanıcı kutusuz satırın notunu da kopyalamak istedi. Devir isteği yalnız açık oturumlara ve aşağıdaki Desktop oturumlarına gider. Başka satırın yalnız bilgileri kopyalanır.
2. Kapalı veya bağlantısı olmayan bir oturum Desktop'ın oturum listesinde varsa onun da kutusu vardır. Eşleşme: aynı başlık ve aynı klasör (worktree için ana repo). Hesap kuralı için bkz. "Hesap". Desktop'ta bu başlık ve klasörde tek oturum varsa o, zincirin en yeni kaydına bağlanır: Desktop listesindeki son hareket saati kayıt dosyasından saatlerce farklı olabiliyor (2026-11-30'da 9,5 sa). Birden çok oturum varsa son hareket farkı en çok 10 dk olan eşleşir. Bu oturuma istek `ccd_session_mgmt` sunucusunun `send_message` aracıyla gider ve Desktop oturumu uyandırır (2026-11-30'da Mac'teki kapalı bir oturumda doğrulandı, SSH oturumunda doğrulanmadı). Oturum bir tur çalışır ve o anki hesabın limitinden harcar. "Tümünü seç" kapalı oturumları seçmez. Seçilen açık oturumun kapalı alt oturumları isteği yine alır (bkz. "Alt oturumlar"). Listede olmayan kapalı oturum için önce onu Desktop'ta aç, sonra "Yenile"ye bas.
3. Kutuları seç. "Tümünü seç" filtrelerin gösterdiği açık satırları seçer. "Seçimi temizle" seçimi siler. Her seçim, basış anında satırın bütün kimliklerini tutar: açık oturumun anahtarı (`ad [ref]`), Desktop oturumu (`desk:<id>`) ve transcript (`sess:<makine>:<session id>`). Bunlardan biri değişince satır seçili kalır. Örnek: uyandırılan kapalı oturum açık oturum anahtarı alır. `ListAgents` bir okumada oturumu listelemezse seçim silinmez. Neden: 2026-12-14'te 16 oturum seçildi ve bazıları kopyada yoktu.
   - Seçim satırını sırayla arar: önce transcript, sonra Desktop oturumu, sonra açık oturum anahtarı. İlk eşleşen seviye kazanır. /clear öncesi olmayan satırlara önce bakılır. Desktop seviyesinde birden çok satır varsa en yeni satır seçilir. Neden (Fable incelemesi, 2026-12-14): "herhangi bir kimlik eşleşsin" kuralı seçimi başka satıra taşıyordu. Örnek: aynı adlı iki açık oturum transcript'lerini değiştirdi ve ikisi de seçili göründü. Transcript önce gelir, çünkü resume edilen oturum aynı session id'yi kullanır (Claude Code varsayılanı, doğrudan doğrulanmadı). /clear sonrasında eski satır gizlidir, seçim Desktop oturumuyla yeni transcript'e geçer.
   - Kutuyu kapatmak, o satırı bulan bütün seçimleri siler. Açık oturum bir okumada listelenmeyip sonra geri gelirse satır seçili olmaz.
   - Düğmelerdeki sayı seçili satır sayısıdır. Seçilen satırlarla giden alt oturumlar "+ N alt oturum" diye ayrı yazılır. Hiçbir satırı bulamayan seçim sayılmaz. Butonların altında "N seçili oturum listede yok" yazar. Örnek neden: oturum zaman penceresinden çıktı veya makinesi okunamadı.
4. "Seçilenler için devir notu yazdır (N)" düğmesine bas. Hiç seçim yokken düğme soluk görünür ve basınca "Önce oturum seç" yazar. Seçimlerin hiçbiri satır bulamazsa "Seçilen oturumlar listede yok" yazar. Seçili oturumlara sırayla birer mesaj gider. İstek gitmeyen satırda "gönderilemedi" ve neden yazar: paneli açan oturum ("devir notunu bu oturumda iste") veya ulaşılamayan oturum (açık değil, Desktop listesinde de yok). Gönderim sürerken düğmeye yeniden basmak bir şey göndermez, "Gönderim sürüyor" toast'ı çıkar. Neden: çift basış her oturuma iki mesaj gönderiyordu ve kapalı oturumlar iki kez uyanıyordu (Fable incelemesi, 2026-12-14). Panel isteği ilk gönderimden itibaren gösterir.
   - Seçilen oturumların hepsi isteğe başta yazılır. Sırası gelmeyen satırda "devir isteği sırada", butonların altında "N oturum sırada" yazar. Gönderim yarıda kalırsa (örnek: `/reload-plugins`) kalan satırlar "gönderilemedi: gönderim yarıda kaldı" der.
   - Bir gönderim 2 dakika cevap vermezse panel sıradaki oturuma geçer. Satırda "2 dk cevap gelmedi, istek gitmiş olabilir" yazar. 2026-12-27 ölçümünde en uzun gönderim 45 sn sürdü.
5. İstekten sonra panel notları 10 sn'de bir yeniden okur (2026-12-21'e kadar 20 sn) (`sessions.py`, bir okuma 3 sn kadar). Satırda "not bekleniyor" veya "not yazıldı HH:MM TR" yazar. Not, istekten en çok 10 sn önce yazılmışsa da yazılmış sayılır, çünkü makinelerin saati biraz farklı olabilir. /clear öncesi transcript'te istekten sonra yazılmış not da sayılır: oturum notu yazar, kullanıcı sonra /clear yapar. Panel bir okumada gördüğü not zamanını isteğe kaydeder. Sonraki okuma o satırı göremezse (makine okunamadı, zaman penceresi) not yine yazılmış sayılır. Butonların altında "Devir notu yazdırma sürüyor: 3/8 yazıldı" yazar. İstek bir oturuma gitmezse aynı satır onu adıyla ve sebebiyle yazar: "1 oturuma gönderilemedi: \"Panel\" (paneli açan oturum, ...)". En çok 3 ad yazılır, sonra "+N daha". Sebep 60 karakterde kesilir. Toast yalnız adları yazar. Hepsi yazılınca "Devir notu yazdırma bitti (8/8)" toast'ı çıkar ve okuma durur. 20 dk içinde yazmayan oturum varsa okuma yine durur. Toast kaç oturumun yazmadığını ve okunamayan makineyi söyler. Yeni istek eski isteğin okumalarını durdurur, sürmekte olan okuma da bir sonraki adımda durur. Modül yeniden yüklenirse okuma durur. O zaman panel "Notları okumak için Yenile'ye bas" der. 24 saatten eski istek gösterilmez.
   - Transcript'i olmayan açık oturumun (yalnız adıyla görünen satır) notu izlenemez. Satırda "not izlenemiyor" yazar. Panel bu oturumu beklemez.
6. Notu güncel olan oturum notları yeniden yazmayabilir. O zaman iki dosyaya `touch -c` uygular ve "zaten güncel" yazar. Panel isteğin bittiğini dosya zamanından anlar. Bu izni panel verir, model kendi başına vermez. Koşullar: oturumun kendi notu ve detay notu var, nottan sonra en çok 2 dakika çalışma var, oturum boşta veya kapalı, panel notları son 5 dakikada okudu. O zaman mesajda `[oturum:not-guncel <session id>]` işareti ve izin kuralı olur. Hook kimliği kendi oturumuyla karşılaştırır. Alıcı oturumdaki `hooks/context-pressure.sh` izin cümlesini yalnız bu işaret kendi kimliğini taşıyorsa ve iki dosya da diskte varsa ekler. Worktree oturumunda cümle, `touch -c`'nin `<proje>/.claude/` içindeki dosyalara uygulanmasını, taslak yollarına uygulanmamasını söyler: dokunulan taslak hedeften yeni görünür ve eski taslak hedefin üstüne kopyalanır. Neden (Fable incelemesi, 2026-12-14): karar modele kalınca eski not güncel görünebiliyordu.

Eşleştirme oturum adıyla yapılır. `ListAgents` satırında yalnız ad, ref, tür ve durum vardır. Oturum kimliği, makine ve zaman yoktur. Bu yüzden bir açık oturumun adı `sessions.py` oturumunun adıyla birebir aynıysa ikisi eşleşir. Önce çalışan bir sürecin tuttuğu transcript seçilir. `sessions.py` her makinede `~/.claude/sessions/<pid>.json` kayıtlarını okur. Süreç çalışıyorsa ve başlangıç işareti (`procStart`) tutuyorsa transcript'e `live` yazar: oturum adı, Desktop oturum kimliği (`hostSessionId`) ve son kayıt zamanı. İşaret yoksa veya biçimi tanınmıyorsa transcript canlı sayılmaz. Kaydın son yazımı transcript'in son yazımından 10 dakikadan fazla sonraysa da canlı sayılmaz. Bu durumlarda panel eskisi gibi başlıkla eşler. 2026-12-14'te Platform'daki 14 canlı oturumda iki zaman aynıydı ve hepsinin işareti tanındı. Aynı adda birden çok canlı transcript varsa kaydı en yeni olan önce gelir. Canlı transcript yoksa en yeni son hareketli oturumlar sırayla eşleşir. /clear ile sonraki transcript'e geçmiş eski transcript, canlı görünse de önce seçilmez, çünkü /clear sonrasında kaydın eski transcript'i göstermeye devam edip etmediği doğrulanmadı. Paneli çizen oturum `ListAgents` listesinde yoktur. Panel bu oturumu `$.session.id()` ile bulur. Satırında "bu oturum" yazar ve aynı adlı açık oturum ona eşlenmez. Neden: 2026-12-14'te açık oturum aynı adlı, daha yeni ve boş bir transcript'e eşlendi. Asıl satır kutusuz kaldı ve "eski kopya" dedi. Canlı iki transcript farklı Desktop oturumlarına aitse /clear zinciri sayılmaz. 2026-12-14'te aynı ad ve klasörle 4 dakika sonra açılan yeni oturum, eskisini "/clear öncesi" diye gizlemişti. Canlı transcript Desktop listesindeki kendi oturumuna kimlikle eşlenir. "Eski kopya" işareti, kendi Desktop oturumu veya çalışan süreci olan satıra konmaz. Eşleşen oturumun devir notu olmasa da satırı görünür. Remote Control bir oturumu Desktop başlığından farklı bir adla listeleyebilir. 2026-12-22'de bir oturumun Desktop başlığı aynı kaldı. Remote Control adı ise oturumun son konusuna benzeyen başka bir addı. Adın neden farklı olduğu doğrulanmadı. `ListAgents` ref'i hiçbir yerel kimlikten türetilemedi: oturum kimliği, Desktop kimliği ve bridge kimliği denendi, 23 oturumda eşleşme çıkmadı. Bu yüzden panel eleme yapar. Koşul iki parçadır. Adı hiçbir oturumla ve Remote Control'ü açık hiçbir Desktop başlığıyla eşleşmeyen tek bir Remote Control satırı kalmıştır. Desktop listesinde Remote Control'ü açık (`remoteControlActive`), adı `ListAgents` listesinde olmayan tek bir oturum kalmıştır. O zaman panel ikisini eşler. Satır oturumun başlığını, makinesini ve son hareketini gösterir. İkinci satırın sonunda "Remote Control adı farklı: <ad>" yazar. İki taraftan birinde birden çok aday varsa panel eşlemez. Risk: Desktop listesi eskiyse tek kalan iki aday farklı oturumlar olabilir. Ad farkı satırda yazdığı için bu durum görülebilir. Eşlenmeyen her Remote Control satırının altına panel adayları yazar. Aday, Desktop listesinde Remote Control'ü açık olan ve adı `ListAgents` listesinde olmayan oturumdur. Her aday tek satırdır: ad, makine, son hareket ve kullanıcının son mesajı. Örnek: "aday: Kanban işi · mac · son hareket 2026-11-23 10:48 · son mesaj: görseli upload ettin mi?". Son mesaj 80 karakterde kesilir. Adaylar son harekete göre sıralanır, en yeni üsttedir. Panel Remote Control adını her adayın başlığı ve son üç mesajıyla karşılaştırır. Ortak sözcüğü olan tek aday varsa o aday ilk sıraya gelir ve satırı "olası aday:" ile başlar. İki veya daha çok adayın ortak sözcüğü varsa hiçbiri işaretlenmez. Karşılaştırmada dört harften kısa sözcük sayılmaz. Büyük-küçük harf ve ı/i farkı sayılmaz. Bir sözcük ötekinin başıysa ortak sayılır. Örnek: "talebi" ve "talebini". Panel "olası" adayı eşlemez: hangi oturum olduğuna kullanıcı karar verir (kullanıcı kararı, 2026-12-22). Neden: `ListAgents` bir oturumun son mesajını vermez, ad benzerliği yalnız bir ipucudur. Transcript'i bilinmeyen adayın satırında "makine bilinmiyor" yazar. Son hareketi Desktop listesinden gelir, son mesajı yoktur. `sessions.py` son mesajları `lastPrompts` alanıyla verir: kullanıcının yazdığı son üç mesaj, her biri tek satır ve en çok 200 karakter. Komut, araç sonucu, hook notu, task bildirimi, yapıştırılan içerik ve subagent mesajı sayılmaz. Mesaj gizli bilgi taşıyabilir. Bu yüzden metin kısaltılır ve yalnız aday satırında görünür. `/oturum` komutunun sohbet çıktısında yer almaz. Bu alanı vermeyen eski çıktıda aday satırı son mesajı yazmaz. Oturumu bulunamayan açık oturum yalnız adıyla görünür. Makine, hesap ve son hareket bilinmez. Sıralamada bu satır en yeni sayılır ve "Yeniden eskiye" sırasında en üstte durur. Neden: sona giden satır filtreler yüzünden gözden kaçabilir (kullanıcı kararı, 2026-12-22). Böyle bir satırın ikinci satırında `ListAgents` türü (yoksa bölüm adı) ve ref yazar. Örnek: "tür Remote Control · ref e2 · kaydı bulunamadı, ad eşleşmedi · meşgul". Bilinmeyen tür olduğu gibi yazar. Neden: 2026-12-05'te Platform panelinde "dba-e2" adlı bir satır çıktı, kenar çubuğunda böyle bir oturum yoktu ve türü görünmüyordu.

Desktop uygulamasında arşivlenen oturumlar varsayılan olarak gizlenir. Arşiv bilgisi transcript dosyalarında değil, uygulamanın kendi oturum listesindedir. Mod bu listeyi `ccd_session_mgmt` MCP sunucusunun `list_sessions` aracıyla (`include_archived`) okur. `/oturum` ve "Yenile" bunu da yeniler. Eşleştirme oturum adı ve klasörle yapılır. Aynı ad ve klasördeki oturumlardan biri arşivli değilse hiçbiri gizlenmez. Açık oturumlar hiçbir zaman gizlenmez. Filtrelerin yanındaki "☐ Arşivlenenleri göster" düğmesi gizlenenleri "arşivlendi" durumuyla gösterir. Alt bilgide "arşivlenen N gizli" yazar. MCP sunucusuna ulaşılamazsa, 1 dakika cevap gelmezse veya cevap JSON liste değilse hiçbir oturum gizlenmez. Panel "Arşiv listesi okunamadı: ... Arşivlenenler de görünüyor." satırını yazar. Liste uzunsa (yaklaşık 25K token üstü) motor sonucu moda vermez. Onun yerine "Output has been saved to <dosya>" notunu verir. Mod bu dosyayı okur. 2026-12-14: 137 oturum 100.798 karakter tuttu ve bu not geldi. `/reload-plugins` arşiv listesini yeniden okumaz. Kurulumdan sonra `/oturum` çalıştır veya "Yenile"ye bas.

/clear öncesi kayıtlar da varsayılan olarak gizlenir. /clear, Desktop'ta aynı oturumu yeni bir transcript ile sürdürür. Eski transcript ayrı bir kapalı satır gibi görünür ama bağlamı yeni transcript'tedir. Kapalı bir satır şu koşullarda /clear öncesi sayılır: aynı makinede, aynı klasörde (worktree için ana repo, alt klasör farkı sayılmaz) ve aynı başlıkta başka bir transcript, bu satırın dosyasının son yazılmasından 0-10 dk sonra başlamış (`firstActivity`). 2026-11-29 ölçümünde fark 3-30 sn, 2026-11-30'da iki kez 3 dk idi (biri hesap değişimiyle). Risk: aynı başlık ve klasörde 10 dk içinde açılan ayrı bir oturum aynı zincir sayılır ve eski satır gizlenir. Kullanıcı bu riski kabul etti (2026-11-30). Daha geç veya önce başlayan transcript ayrı oturum sayılır. Açık oturum hiçbir zaman gizlenmez. Alt bilgide "/clear öncesi N gizli" yazar. Kendi devir notu olmayan bir satır bir /clear zincirinin devamıysa zincirdeki en yeni not gösterilir: "devir notu ... (/clear öncesi)" ve "⚠ not /clear öncesinden, güncel değil" uyarısı. "Prompt'u kopyala" bu notu verir.

Kullanıcının hiç yazmadığı açık oturum (yalnız komut çalıştırılmış, örnek: içinde yalnız `/oturum` olan oturum) devir notu yoksa gizlenir: yazılacak bir geçmişi yoktur. Alt bilgide "geçmişi olmayan açık N gizli" yazar. sessions.py bunu `hasPrompt` alanıyla verir: komut, komut çıktısı, araç sonucu ve meta kayıtları sayılmaz. Bu alanı vermeyen eski çıktı gizlenmez. "☐ /clear öncesini göster" düğmesi bunları "/clear öncesi" durumuyla gösterir.

Eski kopyalar da varsayılan olarak gizlenir (2026-12-18, kullanıcı isteği). Eski kopya kapalı bir satırdır: aynı başlık ve klasörde daha yeni son hareketli başka bir satır vardır. Kendi Desktop oturumu veya çalışan süreci olan satır eski kopya sayılmaz. Bağlantısı olmayan, arşivlenen veya /clear öncesi satır da sayılmaz: bu satırları kendi durumları ve düğmeleri yönetir. Filtrelerin yanındaki "☐ Eski kopyaları göster" düğmesi gizlenenleri "eski kopya" durumuyla gösterir. Seçili eski kopya gizlenmez, böylece kutusu kaldırılabilir. Arama gizli eski kopyayı bulmaz: önce düğmeyi aç. Hesap veya makine filtresi yeni kopyayı göstermiyorsa eski kopya gizlenmez. Örnek: oturum öteki login'e taşındı, panel eski login'de açıldı (2026-12-27). Alt bilgide "eski kopya N gizli" yazar. Sayının nedeni: yanlış bir işaret satırı iz bırakmadan gizlemesin. 2026-12-14'te açık bir oturumun kendi satırı yanlışlıkla "eski kopya" demişti. O gün karar "işaretle, gizleme" idi. Kullanıcı 2026-12-18'de kararı değiştirdi.

Her satırın ikinci satırında makine, hesap, son hareket saati ve durum (boşta, çalışıyor, meşgul, bağlantı yok, kapalı) yazar. "bağlantı yok (Yenile'yi dene)": `ListAgents` oturumu listeliyor ama çevrimdışı veriyor, panel o oturuma doğrudan mesaj gönderemez. Oturum Desktop'ın listesinde varsa istek kapalı oturumdaki gibi Desktop üzerinden gider. 2026-12-09'da böyle bir oturum isteği aldı ve devir notunu yazdı. Desktop listesinde olmayan oturuma istek gitmez, yalnız bilgileri kopyalanır. 2026-11-30'da Platform'daki Remote Control oturumları bir yenilemede çevrimdışı, birkaç dakika sonraki yenilemede boştaydı. Panel durumu Yenile'de ve `/oturum` açılırken okur, 10 sn sonra listeyi bir kez daha okur. 2026-11-30'da ilk okuma uzak Remote Control oturumlarını eksik verdi, sonraki okuma tam verdi. İkinci okuma yeniden denemez. "kapalı": oturum `ListAgents` listesinde hiç yok. Sıralama son harekete göredir. Gönderimden sonra satırda "devir isteği gönderildi HH:MM TR" veya "gönderilemedi: sebep" yazar.

Mesajda `[oturum:toplu-devir]` işareti vardır. Alıcı oturumdaki `hooks/context-pressure.sh` bu işareti görünce tam devir notu isteğini (kurallar ve dosya yolu) o tura ekler. Hook notu gelmezse mesajın kendisi kısa kuralları da taşır.

Panel devir notunu yalnız adındaki oturum kimliğiyle bulur: `<ad>-handoff-<session id>.md` veya `handoff-<session id>.md`. Başka adla yazılan not panelde görünmez. Örnek: 2026-12-17'de bir oturum notu `RDS-Inventory-handoff-20261217.md` adıyla yazdı, panel oturumu notsuz saydı. O günden beri hook, "devir notunu yenile" gibi elle bir istekte de doğru yolu verir.

Terminalde çalışan `claude` (Desktop oturumu veya Remote Control değil) `ListAgents` listesinde yoktur. Panel onu kapalı sayar. Kendi adıyla bir notu yoksa satırı gösterilmez ve "devir notu olmayan kapalı" sayısına girer.

Sınırlar:

- Çevrimdışı oturum mesaj alamaz.
- Çalışan oturum mesajı sıradaki adımında okur.
- Her oturum bir tur çalışır ve o anki hesabın limitinden harcar.
- Başka izin kipindeki oturum mesajı kullanıcının onayına kadar tutabilir.
- "Gönderildi", mesajın alıcının kuyruğuna girdiği anlamına gelir. Notun yazıldığını göstermez.

"Seçilenlerin bilgilerini kopyala" butonu seçili oturumların taşıma metnini panoya koyar. Buton önce notları yeniden okur ("Devir notları yeniden okunuyor"), böylece Yenile'ye basmadan en son notlar gelir. Son okuma 15 sn'den kısa süre önce bittiyse yeniden okumaz. Süre okumanın bitişinden ölçülür: cache boşken 14 veya 30 günlük okuma 15-23 sn sürer. Kopya tutmazsa toast "1 dk içinde düğmeye tekrar bas" der. Bu sürede ikinci basış okumadan kopyalar. Toast kopyalanan oturum sayısını yazar. Notu henüz yazılmamış, yeniden okumada bulunamayan oturum veya okunamayan makine varsa bunu da yazar. Metin `[oturum:tasima v1]` satırıyla başlar. Her oturum için dört satır yazar: "Oturum ismi:", "Makine:", "Klasör:" ve "Prompt:". Oturumlar arasında boş satır olur. Devir notu olmayan oturumda prompt satırı transcript dosyasının yolunu verir. Notlar yazılınca Yenile'ye bas, sonra kopyala. Seçim yokken buton soluk görünür.

### Alt oturumlar

Bir oturumun `start_session` ile açtığı oturum onun alt oturumudur. Bağ, Desktop listesindeki `startedBy` alanından gelir. Bu alan yalnız Desktop oturumlarında vardır. Kullanıcı alt oturumları tek tek seçmek istemedi (2026-12-17).

- Ana oturumu listede görünen alt oturum ayrı satırda çıkmaz. Ana satırın ikinci satırı alt oturum sayısını yazar. Örnek: "kapalı · 2 alt oturum". Alt bilgide "ana oturumu listede olan alt oturum N gizli" yazar.
- Sayı, taşıma metninin ana oturumun altına yazdığı oturumları sayar: iki seviye. Daha derindeki oturum kendi satırıyla görünür. Ana satırı gizli bir alt oturumsa, o alt oturumun altındaki oturum da sayılmaz: gizli satır başka satırı gizlemez.
- Filtre veya arama ana satırı göstermezse alt oturum kendi satırıyla görünür. Arşivlenmiş veya Desktop listesinde olmayan oturumun alt oturumu da kendi satırıyla görünür.
- Seçili satır gizlenmez. Örnek: aramayla bulunup seçilen alt oturum arama silinince de görünür. Kutusu kapatılınca satırı yeniden gizlenir.
- Devir isteği, seçilen satırın alt oturumlarına da gider. Satırı olmayan alt oturum da isteği alır. Örnek: notu olmayan kapalı alt oturum Desktop üzerinden uyanır, bir tur çalışır ve notunu yazar. Kullanıcının hiç yazmadığı, notsuz alt oturum istek almaz: yazacak bir şeyi yoktur. Paneli açan oturum uyandırılmaz, "gönderilemedi" sayılır. Toast alt oturum sayısını yazar: "3 oturuma gönderildi (2 alt oturum dahil)".
- Satırında Desktop bağı olmayan açık oturum (makinesi okunamadığı için yalnız adıyla görünen satır veya transcript'i Desktop oturumuyla eşleşmeyen satır) aynı başlık ve klasördeyse alt oturum sayılır. Süreci başka bir Desktop oturumunu gösteren açık oturum sayılmaz. Bir satır yalnız bir alt oturumun yerini tutar. İstek ona açık oturum anahtarıyla bir kez gider. Neden (Fable incelemesi, 2026-12-18): böyle bir oturum isteği hem anahtarıyla hem Desktop üzerinden, iki kez alıyordu.
- "Tümünü seç", açık satırların yanında ana satırı açık olmayan gizli açık alt oturumları da seçer. Seçilen satır görünür. Ana satırı açık olan alt oturum seçilmez: istek ona ana satırla gider. Neden (Fable incelemesi, 2026-12-18): kapalı ana satır, açık alt oturumlarını "Tümünü seç"ten saklıyordu.
- İlerleme sayacı alt oturumları da sayar. Ana satırın altında "alt oturumlara devir isteği: 2 gönderildi · 1/2 not yazıldı" yazar.
- Kopyala düğmesi alt oturumları ana oturumun altına yazar. Toast alt oturum sayısını ve notu henüz yazılmamış alt oturumları da yazar.
- Risk: "Tümünü seç" ve devir isteği, seçilen açık oturumların kapalı alt oturumlarını da uyandırır. Her biri bir tur çalışır ve o anki hesabın limitinden harcar.

### Başka login'e taşıma

Desktop her login'in oturumlarını ayrı tutar. Bir login'in limiti bitince oturumları öteki login'de görünmez. Taşıma metni bu oturumları alt oturumlarıyla öteki login'e taşır.

1. Eski login'de `/oturum` panelini aç.
2. Taşınacak oturumları seç. "Seçilenlerin bilgilerini kopyala" butonuna bas. Tek oturum için o oturumun "Prompt'u kopyala" butonu da yeter.
3. Yeni login'e geç. Bir oturum aç. Metni yapıştır ve gönder.

- Alt oturumu olan oturumda "Prompt'u kopyala" taşıma metnini kopyalar. Alt oturumu olmayan oturumda yalnız prompt'u kopyalar.
- Alt oturum, onu `start_session` ile açan oturumun altına yazılır. Arşivlenmiş alt oturum yazılmaz. En çok 3 seviye yazılır.
- Metni `oturum-tasi` skill'i işler. Oturum bu login'de yoksa skill onu aynı ad ve klasörle açar. Oturum bu login'de varsa skill ona `Önce clear: evet` satırlı bir mesaj gönderir. Tek oturumluk metin yeni bir oturuma aynı klasörde yapıştırılırsa yapıştırılan oturum o oturum olur.
- Var olan oturum kendini temizler ve yalnız taşınan notu yükler. Oturumun eski notu yüklenmez. Temizlikten sonra o oturuma "devam" yaz. Auto mod temizliği önce reddedebilir. O zaman uygulama tur bitince o oturumda izin sorar. İzin verirsen oturum temizlenir. İzin sorulmazsa o oturumda `/clear` yaz: sonuç aynıdır. Akış 2026-12-22'de geçici bir oturumla denendi. Neden: eski bağlam ve taşınan not birlikte kalınca oturum biten işleri yeniden önerebiliyordu (2026-12-22).
- Mekanizma: oturum `~/.claude/hooks/handoff-next.sh` ile `hooks/state/next-load/<oturum kimliği>` kaydını yazar. `handoff-load.sh` bu kaydı Desktop oturum kimliğiyle eşleştirir. Kimlik yoksa projede son biten tek oturumla eşleştirir. Kayıt 3 gün geçerlidir. Oturum kayıttan sonra kendi devir notunu yazdıysa o not yüklenir.
- Skill oturumları başlık ve klasörle eşleştirir. Desktop'un oturum listesi makine adı vermez.
- Temizlenen oturum, "devam" yazdığın turda eksik alt oturumlarını açar. Temizlenemeyen oturum yeni oturum açamaz. O oturum eksik alt oturumları için kart önerir.
- Skill yapıştırma turunun sonunda ilk raporu yazar. Açılan oturumların ilk turu bitince son raporu yazar. Her oturum bir satırdır.
- SSH makinesindeki oturum için skill Desktop'taki SSH bağlantısını arar. `local/machines.md` içindeki makine adı Desktop'taki bağlantı adıyla aynıysa bağlantı kesin bulunur.
- Taşıma metni en son yazılmış devir notunu taşır. Limiti bitmiş oturum yeni not yazamaz.

## Başlık kilidi

Mod, Desktop uygulamasının verdiği oturum başlığını kalıcı yapar (2026-12-18, kullanıcı isteği). Neden: Claude uygulaması 19.39161.0'dan beri /clear'dan sonra başlığı değiştiriyor. Yeni başlık /clear'dan sonraki ilk mesajdan üretilir. Uygulama yalnız kaynağı `auto` veya boş olan başlığı değiştirir. Kullanıcının yazdığı başlık (`user`) ve `set_session_title` ile konan başlık (`tool`) kalır. Devir notunun dosya adı ve `/oturum` eşleştirmesi başlığı kullanır. Başlık değişince ikisi de bozulur.

1. Mod bu oturumu `ccd_session_mgmt` sunucusunun `get_session` aracıyla okur (`self`). Okuma zamanları: oturum başlarken, her ana turun başında ve tur bittikten 20 sn sonra. Neden: uygulama başlığı bir mesajdan birkaç saniye sonra verir.
2. Etiket `"<başlık>" (auto-generated title)` ile başlıyorsa mod aynı başlığı `set_session_title` ile yazar. Kaynak `tool` olur. Ad değişmez.
3. Sonraki okuma yazmanın tuttuğunu görür. Sonra okumalar durur. Uygulama başlığı yine `auto` yaparsa mod en çok 3 kez yazar, sonra bırakır. Uygulama yazmayı toplam 6 kez reddederse mod da bırakır.
4. Başlığın kaynağı başkaysa mod bir şey yazmaz. O oturumda bir daha okumaz. Neden: kullanıcının başlığında `set_session_title` kullanıcıdan onay ister.
5. Başlık henüz yoksa mod sonraki turda yine okur.
6. Yeni oturum önce geçici bir otomatik başlık alır. Asıl başlık birkaç saniye sonra gelir (Desktop log'ları: 2026-12-05, 2026-12-11, 2026-12-14). Bu yüzden 10 dakikadan yeni oturumda mod iki okuma bekler. İki okuma en az 10 sn arayla aynı başlığı görünce mod yazar. Daha eski oturumda ilk okumada yazar. `createdAt` /clear'da değişmez (2026-12-18'de doğrulandı). Desktop /clear'da Claude Code sürecini yeniden başlatır. Mod da yeniden yüklenir. Oturum başı okuması çoğu durumda başlığı yeni ad gelmeden yazar.
7. Alt agent turları okuma başlatmaz. Okuma turu bekletmez: Desktop cevap vermese de tur başlar. 2 dakikada bitmeyen okuma başarısız sayılır. Bu okuma geç biterse bir şey yazmaz.

Sınırlar:

- Kullanıcı başlığı istediği zaman değiştirebilir. Mod kullanıcının başlığına dokunmaz.
- Kaynağı boş olan başlığın etikette nasıl göründüğü doğrulanmadı. Etiket `(auto-generated title)` demiyorsa mod yazmaz. Böyle bir başlık /clear'dan sonra yine değişebilir.
- Okuma ile yazma arasında kullanıcı başlığı değiştirirse yazma kullanıcının başlığına gider. Uygulama o zaman onay sorar. Bu aralık milisaniyelerdir. API bunu kapatmaya izin vermiyor.
- Desktop uygulaması olmayan oturumda (terminal, `claude -p`) bu sunucu yoktur. Mac uykudayken SSH oturumu da sunucuya ulaşamaz. Arka arkaya 3 başarısız okumadan sonra mod 30 dakika bekler, sonra yine dener. Hatalar yalnız debug log'a gider.
- Uygulama yeni adı oturum başı okumasından önce verirse mod yeni adı kilitler. Bu yarış ölçülmedi.
- Yeni oturumda kilit genellikle ikinci turda olur. Uygulama asıl adı ilk cevaptan 20 sn sonra hâlâ vermediyse mod geçici adı kilitleyebilir.
- 10 dakikadan yeni bir oturumda kilitten önce /clear yapılırsa başlık değişebilir. Mod yeniden yüklenince ilk okumayı unutur.
- Geçici başlık ve tırnaklı başlığın etiketteki yazımı eski log'lardan ve tahminden gelir. Gerçek oturumda yeni sürümle doğrulanmadı.

## Veri nereden gelir

Veri `local-mods/oturum/bin/sessions.py` script'inden gelir. Python 3 kurulu olmalı. Başka paket gerekmez.

- Oturumlar: `<config>/projects/*/*.jsonl`. `<config>` değeri `CLAUDE_CONFIG_DIR` veya `~/.claude`. Alt klasörlerdeki subagent dosyaları sayılmaz. Bot oturumları (`entrypoint` `sdk-` ile başlar) atlanır ve `botsHidden` alanında sayılır. Bot sayımı dosya zamanına bakar, son kayda bakmaz. Script tek başına çalışınca son 3 günde değişen ve zaman damgalı son kaydı da bu pencerede olan dosyaları alır (`--days N` ile değişir). Panel `--days` değerini Zaman menüsünden verir, varsayılan 7.
- Devir notu: oturumun cwd klasöründeki ve açıldığı ilk klasördeki (`startCwd`) `.claude/` içinde `*-handoff-<oturum kimliği>.md` veya `handoff-<oturum kimliği>.md`. Cwd bir worktree ise (`/.claude/worktrees/` içeriyorsa) ana repo'nun `.claude/` klasörüne de bakılır. Birden çok dosya varsa en yenisi seçilir.
- Döküm: `<config>/handoff-dumps/<devir notu adı>.transcript.md`.

Script'i elle de çalıştırabilirsin:

- `python3 local-mods/oturum/bin/sessions.py --text` bu makineyi komut cevabındaki biçimde yazar.
- `python3 local-mods/oturum/bin/sessions.py --json` bu makineyi JSON olarak yazar.
- `python3 local-mods/oturum/bin/sessions.py --all --text` SSH makinelerini de ekler. Aynı oturum iki makinede görünürse klasörü o makinede olan kayıt kalır.

## machines.md biçimi

SSH makineleri `local/machines.md` dosyasından okunur. Dosya repo'da yoktur, makineye özeldir. Örnek: `local.example/machines.md`. Her makine bir satırdır:

```
- <makine adı>: `ssh <ssh argümanları>`, repo yolu `<repo yolu>`
```

Repo klasörü şu sırayla bulunur:

1. `AI_AGENT_RULES_DIR` ortam değişkeni.
2. `<config>/CLAUDE.md` içindeki `@<yol>/AGENTS.md` satırı.
3. Script'in üç seviye üstündeki klasör, içinde `AGENTS.md` varsa.

`machines.md` yoksa bu bir hata sayılmaz. Panel yalnız bu makineyi gösterir ve bir not yazar. Makine satırı biçime uymuyorsa not düşülür, satır atlanır.

## SSH gereksinimi

Her uzak makine için script şu komutu çalıştırır. Bu makine ve uzak makineler aynı anda taranır. Kapalı bir makine listeyi yaklaşık 3 sn bekletir (`ConnectTimeout`). 2026-12-27'ye kadar 10 sn idi. 3 sn'de bağlantı kurmayan açık makine o okumada hata satırı olur, Yenile yeniden dener.

```
ssh -n -o BatchMode=yes -o ConnectTimeout=3 <argümanlar> 'cd <repo yolu> && python3 local-mods/oturum/bin/sessions.py --json --days N'
```

- `BatchMode=yes` olduğu için şifre sorulmaz. Anahtarla giriş (ssh-agent veya parolasız anahtar) hazır olmalı.
- Uzak makinede repo'nun güncel olması gerekir. Script orada yoksa `git pull` çalıştır.
- Bir makine hata verirse panelde adının altında ilk stderr satırı görünür. Diğer makineler yine gösterilir.
- `~/x` biçimindeki repo yolu uzakta `"$HOME"/x` olarak açılır.

## Kurulum

Mod `local-mods` marketplace'indedir. `usage` ile aynı yoldan kurulur. Desktop uygulaması SSH ile bir sunucuya bağlıysa Claude Code sunucuda çalışır. Modu o sunucuya kur. Panel o oturumda sunucunun ve `machines.md` içindeki makinelerin verisini gösterir.

Kurulumdan önce repo'nun kökünde şunları çalıştır:

1. `python3 -m unittest discover -s local-mods/oturum/bin`
2. `claude plugin validate local-mods/oturum`
3. `claude plugin test local-mods/oturum`

## Sınırlar

- Tarama, değişen transcript dosyasını baştan sona okur. 10 MB üstü dosyalar taramayı yavaşlatır. Liste için süre sınırı 90 sn (komut) ve makine başına 75 sn'dir (SSH). Süreyi aşan makine hata satırı olur, öteki makineler listelenir. Arama için sınır 150 sn ve makine başına 120 sn'dir.
- Motor script çıktısının ilk 4 MB'ını verir. Çıktı daha uzunsa panel hata yazar ve daha kısa bir süre seçmeyi önerir. 2026-12-27'de iki makinenin 30 günlük çıktısı yaklaşık 1,1 MB idi.
- Yalnız son N günde değişen oturumlar listelenir. Daha eski oturum görünmez. Panelde en çok 30 gün seçilebilir.
- Devir notu cwd'ye göre aranır. Not başka bir klasöre yazıldıysa "devir notu yok" görünür.
- "son hareket" transcript'teki zaman damgalı son kayıttır (`lastRecord`). Oturum bitince veya /clear'da dosyanın sonuna zaman damgasız bir maliyet kaydı yazılır, dosya saati bu yüzden dakikalar, bazen günler sonrasını gösterir. Uyarılar da bu saate göre hesaplanır.
- Oturum adı ve cwd transcript içindeki en yeni kayıttan okunur. `firstActivity` ilk `timestamp` alanından okunur. Biçim değişirse alan boş kalır.
- `$.process.run` komutu Claude Code motorunun çalıştığı makinede çalıştırır. Tip dosyasında "CLI only" yazıyor. Desktop yerel oturumunda çalıştığı 2026-11-23 doğrulandı.
- `sessions.py --text` en çok 15 oturum yazar. Panelde sınır yoktur.
- Mod sonucu `$.state` içinde tutar. Oturum kapanınca veri gider. Panel ilk açılışta boştur, "Yenile" veya `/oturum` gerekir. Zaman seçimi de oturum kapanınca 7 güne döner.
- Mac'te `/home/...` yollarının her kontrolü ~20 ms sürer. sessions.py klasör kontrollerini önbelleğe alır: var olmayan bir üst klasörün altındaki yollara bakmaz.
