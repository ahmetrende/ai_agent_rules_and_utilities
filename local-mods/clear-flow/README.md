# clear-flow

Bağlam eşiği geçilince oturumu tek tıkla temizler ve işi devir notundan sürdürür.

Bir tur bittiğinde devir notları hazırsa mesaj kutusunun üstünde bir satır çıkar. Satırda bağlam boyutu, notun yazılma saati ve iki düğme vardır:

- **Clear yap ve devam et:** oturumu temizler. Sonra `devam (...)` mesajını gönderir ve iş nottan sürer.
- **Clear yap, bekle:** yalnız temizler.

`/devam` yazmak ilk düğmeyle aynı işi yapar. Arkasına metin yazarsan metin de yeni oturuma gider. Örnek: `/devam önce testleri çalıştır`.

Mod yalnız düğmeye basınca veya `/devam` yazınca temizler. Temizlemeden hemen önce notun hâlâ hazır olduğunu yeniden denetler.

## Not hazır değilken `/devam`

`/devam` önce notu yazdırır. Mod oturuma "clear'a hazırlan" mesajını gönderir. Not yazılınca mod oturumu temizler ve işi sürdürür. İkinci bir tıklama gerekmez.

- Mod notu bir kez ister. Not yazılamazsa oturum temizlenmez ve şu satır çıkar: "Devir notu yazılamadı, oturum temizlenmedi."
- Beklerken yazdığın her mesaj beklemeyi bitirir. O zaman oturum temizlenmez.
- Tur sürerken `/devam` yazarsan istek o turun bitmesini bekler.
- Yeni konuşmanın başına `/devam` yazdığın andaki son cevap gelir. Notu yazan turun cevabı gelmez.
- Düğme satırı beklerken çıkmaz.

## Satır ne zaman çıkmaz

- Not yok, eksik veya son işten eski.
- Tur sürüyor.

## Düğmesiz satır

Not hazırken arka planda iş sürüyorsa satır düğmesiz çıkar ve nedeni yazar. Örnek: "Clear düğmesi yok: arka planda iş sürüyor (subagent:running). İş bitince /devam yaz. Beklemeden temizlemek için /clear, sonra "devam" yaz."

- Bazı işler bitmez. Örnek: `/loop` veya uzun bir izleme. O zaman `/clear` yaz, sonra "devam" yaz. Not hazır olduğu için iş nottan sürer. Arka plandaki iş `/clear` sonrasında da sürebilir. O zaman sonucu yeni konuşmaya düşer.
- Sayılan işler: çalışan agent, arka plan komutu, Monitor aracının işi ve zamanlanmış uyanma (`/loop`). Bu işler temizlikten sonra da sürer. Sonuçları yeni konuşmaya düşer.
- Biten iş sayılmaz.
- Yayınlanan bir artifact'in canlı izleyicisi sayılmaz. Bu izleyici oturum açık kaldıkça çalışır. Temizlikten sonra gelen artifact yorumu yeni konuşmada tur başlatır.

Notun hazır olduğunu `hooks/context-pressure.sh` belirler. Hook, tur biterken `~/.claude/hooks/state/<session_id>.ready` dosyasını yazar. Oturumdaki sonraki olay dosyayı siler.

## `/clear` ile farkı

Desktop uygulamasında yazılan `/clear` Claude Code'u kapatır. Uygulama onu ancak yeni bir mesajla açar. Bu yüzden `/clear` yazınca arkasından "devam" yazmak gerekir. Mod oturumu Claude Code'u kapatmadan temizler.

Bunun sonuçları:

- Yeni skill'ler gelir: mod temizlikten sonra `/reload-skills` çalıştırır.
- Yeni kurulan bir mod gelmez. Claude Code bir modun `/reload-plugins` çalıştırmasını reddeder. Komutu sen yaz. Claude Code güncellemesi için `/clear` yaz.
- Eski konuşma Desktop ekranından silinir. Yalnız son cevap kalır (aşağıdaki bölüm).
- Uygulamanın "Undo clear" düğmesi çıkmaz.

Terminalde `/clear` Claude Code'u kapatmaz. Not hazırsa mod orada `/clear` sonrasında da işi sürdürür.

## Clear'dan önceki son cevap

Mod temizlemeden önceki son cevabı yeni konuşmanın başına aynen koyar. Satırın başlığı "Clear'dan önceki son cevap" olur. İki düğme ve `/devam` bunu yapar.

- Claude aynı metni not olarak alır. Bu yüzden eski cevaptaki maddeye yeni oturumda cevap verebilirsin. Örnek: "1: evet".
- Cevabın sonundaki `CLEAR · ~487K tokens · ...` satırı taşınmaz. O sayı eski konuşmanın boyutudur.
- Uygulama satırı çizemezse Claude ilk cevabına bu metinle başlar.
- Satır yalnız ekrandadır. Claude Code yeniden başlayınca kaybolur. Eski konuşmanın tamamı transcript dosyasında kalır.
- Desktop'ta elle yazılan `/clear` Claude Code'u kapatır. O yolda satır çıkmaz.

## Devam mesajı

Mesaj modun adıyla gider, çünkü metni kullanıcı yazmadı. Mesaj yeni bir onay sayılmaz. Yeni oturum sıradaki adımın onayını biten oturumun transcript'inde arar. Bulursa sormadan başlar. Prod'a dokunan veya geri alınamayan adımı her zaman sorar.

Hook tarafı ve kapatma: ai_agent_rules repo'sunda `docs/handoff_and_limit_hooks.md`, "Tek tıkla clear" bölümü.
