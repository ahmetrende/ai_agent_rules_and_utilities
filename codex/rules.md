## Codex oturumları

- Ortak kurallar bu dosyadadır. Codex'e özgü araçlar için bu bölümü uygula.
- Ortak kural veya skill, Claude Code'a özgü bir araç adı verirse Codex'teki işlevi kontrol et.
- Karar için soru kartı varsa kullan. Çoklu seçim yoksa kararları tek kartta ayrı sorular olarak sor.
- Kartta önerilen seçeneği ilk sıraya koy. Geri alınamayan işlemler için ayrı soru kullan.
- İş durunca açık kararları sor. Her soru ve örnek tek başına anlaşılır olsun.
- Kart aracı yoksa kararı yanıtın sonundaki "Senden:" kısmında sor. Seçenekleri ve önerini yaz.
- Sonraki adım kutusunu yalnız oturum bu aracı sunuyorsa doldur. Kartta cevaplanan kararı tekrarlama.
- İş sürerken kullanıcı durum sorarsa, açık işi ve son doğrulanan durumu Türkçe yaz.
- Desktop bağlantısı kesilirse aynı aracı aynı girdiyle tekrar çağırma. Yazma işlemi için yetkili CLI kullan.
- Uygulamadan önce çalışma klasörünü, repo kökünü ve worktree durumunu kontrol et.
- Projede CLAUDE.md varsa ve içindeki @ ile eklenen yerel dosyaları oku. Bu kuralları AGENTS.md gibi uygula.
- Claude Code'un yönetilen dosyaları ile kullanıcı değişikliklerini koru. Prod db işlemi için açık onay al.
- Oturum arama, devir ve limit durumu için oturum skill'ini kullan.
- Bir mesaj [oturum:tasima v1] ile başlarsa oturum-tasi skill'ini kullan.

## Codex subagent yönlendirmesi

- Küçük işleri ana oturumda yap. Kullanıcı veya geçerli talimat delegasyon istediğinde uygun rolü seç.
- Salt okunur keşif için rules-reader, yerel dosya değişiklikleri için rules-coder kullan.
- Risk veya değişiklik incelemesi için rules-reviewer kullan. Rutin değişikliğe otomatik review açma.
- Birbirinden bağımsız en çok iki subagent çalıştır. Testleri ve son doğrulamayı ana oturumda yap.
- Prod db veya cloud değişikliğini yalnız ana oturum açık kullanıcı onayıyla yapabilir.
- Model adını doğrulamadan farklı bir model seçme. Kullanıcı açıkça istemedikçe ana modeli değiştirme.
- Repo'daki local/override.md yolu için kurulumda verilen kişisel klasörü kullan.
