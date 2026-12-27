# oturum

`/oturum` komutunu ve Claude Desktop'ta bir yan panel ekler.
Panel, Claude oturumlarını ve son devir notlarının metadata'sını gösterir. Bu makineyi ve `local/machines.md` içindeki SSH makinelerini kapsar.

Panelde ve `/oturum ara <sorgu>` komutunda içerik araması vardır. `/oturum ara` yalnız paneli açar. Aranan yerler: transcript, devir notu ve memory, bütün makinelerde. Ayrıntı: `docs/oturum_mod.md`, "İçerikte arama".

`/oturum` script'in hazır özet metnini (`text`) döndürür. Panel devir notu olan oturumları ve açık oturumları listeler. Her oturum bir bloktur: ad, makine, hesap, son hareket, durum, klasör, devir notu zamanı ve uyarılar. Bloklar arasında boş satır vardır. Üstte arama kutusu, Zaman, Hesap, Makine ve Sıralama seçicileri vardır. Hesap seçicisinin varsayılanı "Bu hesap"tır (2026-12-21): paneli açan oturumun hesabı. Bu oturum listede yoksa en yeni kullanım ölçümünün hesabı alınır. İkisi de bilinmiyorsa bütün hesaplar görünür. Hesabı bilinmeyen açık oturum satırları bu varsayılanda da görünür. "Tümü" bütün hesapları gösterir.

Panelin ve `/oturum` metninin üstünde her hesabın son kullanım ölçümü vardır: 5-hour limit, Weekly ve ölçüm saati. Değerler usage modunun bu makinede yazdığı `usage-feed/feed-*.json` dosyalarından gelir. Sıfırlanma saati geçmiş bir pencere "sıfırlandı" olarak görünür.

Veri `bin/sessions.py` script'inden gelir (Python 3, yalnız standart kütüphane). Mod hook, ayar veya not değiştirmez. Script yalnız kendi tarama cache'ini yazar: `~/.claude/oturum-cache.json`. İki iş dışında bir şey göndermez: "Toplu devir notu" düğmesi mesaj gönderir. Başlık kilidi Desktop'un verdiği başlığı aynen yeniden yazar.

## Başlık kilidi

Desktop uygulaması /clear'dan sonra otomatik başlığı değiştirir (19.39161.0'dan beri). Mod, başlık kilitlenene kadar bu oturumu `get_session` ile okur. Okuma zamanları: oturum başı, ana tur başı ve tur bitiminden 20 sn sonra. Etiket `(auto-generated title)` diyorsa aynı başlığı `set_session_title` ile yazar. Kaynak `tool` olur ve /clear başlığı değiştirmez. Kullanıcının veya bir agent'ın koyduğu başlığa dokunmaz. Yeni oturumda geçici başlığı yazmamak için iki okumanın aynı başlığı görmesini bekler. Ayrıntı: `docs/oturum_mod.md`, "Başlık kilidi".

## Toplu devir notu

Açık oturumlar `/oturum` ve "Yenile" ile otomatik yüklenir (çevrimdışılar hariç). Her satırda ☐ kutusu vardır. İstek açık oturumlara ve Desktop listesindeki kapalı oturumlara gider. Başka satırın yalnız bilgileri kopyalanır. Seçim satırın oturum anahtarını, Desktop oturumunu ve transcript'ini tutar, biri değişince satır seçili kalır. Eşleştirme oturum adıyla yapılır: aynı adlı iki açık oturum en yeni son hareketli iki oturumla eşleşir. Desktop'ta arşivlenen oturumlar gizlenir (`ccd_session_mgmt` `list_sessions` ile okunur, ad ve klasörle eşleşir). "Arşivlenenleri göster" düğmesi onları "arşivlendi" olarak gösterir. Aynı başlık ve klasörde daha yeni satırı olan kapalı satır (eski kopya) da gizlenir. "Eski kopyaları göster" düğmesi onları gösterir. Filtre yeni kopyayı göstermiyorsa eski kopya gizlenmez. Liste okunamazsa hiçbiri gizlenmez ve panel bunu yazar. "Seçilenler için devir notu yazdır (N)" düğmesi seçilen her oturuma `[oturum:toplu-devir]` işaretli bir mesaj gönderir. Alıcı oturumda `hooks/context-pressure.sh` işareti tam devir notu isteğine çevirir. Notu güncel olan oturum yalnız `touch -c` uygular ve "zaten güncel" yazar. Panel istekten sonra notları 10 sn'de bir okur, satırda "not bekleniyor" veya "not yazıldı" yazar, hepsi yazılınca "Devir notu yazdırma bitti (N/N)" der. İstek bir oturuma gitmezse panel o oturumun adını ve sebebini yazar, en çok 3 ad, sonra "+N daha". 2 dakika cevap vermeyen gönderim başarısız sayılır ve sıradaki oturuma geçilir. Kopyala düğmesi notları önce yeniden okur. Ana oturumu listede olan alt oturum ayrı satırda çıkmaz. Ana satır alt oturum sayısını yazar. İstek ve kopya, seçilen satırın alt oturumlarını da kapsar. Notu olmayan kapalı alt oturum da uyanır ve notunu yazar.

Sınırlar:

- Çevrimdışı oturum mesaj alamaz.
- Çalışan oturum mesajı sıradaki adımında okur.
- Her oturum bir tur çalışır ve o anki hesabın limitinden harcar.
- Başka izin kipindeki oturum mesajı kullanıcının onayına kadar tutabilir.

Dosyalar:

- `bin/sessions.py`: oturumları ve devir notlarını tarar. `--json`, `--text`, `--all`, `--days N`, `--search SORGU`.
- `bin/content_search.py`: içerik araması: transcript, not, döküm ve memory dosyalarında eşleşme bulur.
- `bin/test_sessions.py`, `bin/test_content_search.py`: script testleri.
- `hooks/register.tsx`: `/oturum` komutu, panel ve başlık kilidi.
- `hooks/register.test.tsx`: mod testleri.
- `types/index.d.ts`: JSON şeması ve `$.state` anahtarı.

Testler (repo kökünden):

- `python3 -m unittest discover -s local-mods/oturum/bin`
- `claude plugin test local-mods/oturum`
- `claude plugin validate local-mods/oturum`

Kurulum, makine listesi biçimi ve sınırlar: ai_agent_rules repo'sunda `docs/oturum_mod.md`.

"Seçilenlerin bilgilerini kopyala" butonu seçili oturumların taşıma metnini panoya koyar. Metin `[oturum:tasima v1]` satırıyla başlar. Her oturum için dört satır yazar: "Oturum ismi:", "Makine:", "Klasör:" ve "Prompt:". Alt oturumlar girintili yazılır. Alt oturumu olan oturumda "Prompt'u kopyala" da taşıma metnini kopyalar. Metni öteki login'de bir oturuma yapıştır: `oturum-tasi` skill'i olmayan oturumları açar. Var olan oturumlar kendini temizler ve yalnız taşınan notu yükler. Ayrıntı: `docs/oturum_mod.md`, "Başka login'e taşıma".
