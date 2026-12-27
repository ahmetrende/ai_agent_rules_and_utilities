# clear-flow

Bağlam eşiği geçilince oturumu tek tıkla temizler ve işi devir notundan sürdürür.

Bir tur bittiğinde devir notları hazırsa mesaj kutusunun üstünde bir satır çıkar. Satırda bağlam boyutu, notun yazılma saati ve iki düğme vardır:

- **Clear yap ve devam et:** oturumu temizler. Sonra `devam (...)` mesajını gönderir ve iş nottan sürer.
- **Clear yap, bekle:** yalnız temizler.

`/devam` yazmak ilk düğmeyle aynı işi yapar. Arkasına metin yazarsan metin de yeni oturuma gider. Örnek: `/devam önce testleri çalıştır`. Not hazır değilse mod temizlemez ve "clear'a hazırlan" yazmanı ister.

Mod kendiliğinden temizlemez. Temizlemeden hemen önce notun hâlâ hazır olduğunu yeniden denetler.

## Satır ne zaman çıkmaz

- Not yok, eksik veya son işten eski.
- Arka planda iş sürüyor veya zamanlanmış bir uyanma var (`/loop`). O iş temizlikten sonra da sürerdi.
- Tur sürüyor.

Notun hazır olduğunu `hooks/context-pressure.sh` belirler. Hook, tur biterken `~/.claude/hooks/state/<session_id>.ready` dosyasını yazar. Oturumdaki sonraki olay dosyayı siler.

## `/clear` ile farkı

Desktop uygulamasında yazılan `/clear` Claude Code'u kapatır. Uygulama onu ancak yeni bir mesajla açar. Bu yüzden `/clear` yazınca arkasından "devam" yazmak gerekir. Mod oturumu Claude Code'u kapatmadan temizler.

Bunun sonuçları:

- Yeni skill'ler gelir: mod temizlikten sonra `/reload-skills` çalıştırır.
- Yeni kurulan bir mod gelmez. Claude Code bir modun `/reload-plugins` çalıştırmasını reddeder. Komutu sen yaz. Claude Code güncellemesi için `/clear` yaz.
- Eski konuşma Desktop ekranında kalabilir. Bağlam yine de sıfırlanır.
- Uygulamanın "Undo clear" düğmesi çıkmayabilir. (Denenmedi.)

Terminalde `/clear` Claude Code'u kapatmaz. Not hazırsa mod orada `/clear` sonrasında da işi sürdürür.

## Devam mesajı

Mesaj modun adıyla gider, çünkü metni kullanıcı yazmadı. Mesaj yeni bir onay sayılmaz. Yeni oturum sıradaki adımın onayını biten oturumun transcript'inde arar. Bulursa sormadan başlar. Prod'a dokunan veya geri alınamayan adımı her zaman sorar.

Hook tarafı ve kapatma: ai_agent_rules repo'sunda `docs/handoff_and_limit_hooks.md`, "Tek tıkla clear" bölümü.
