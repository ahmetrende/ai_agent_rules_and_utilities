# Login eşleme: iki login'de aynı sohbet

Tarih: 2026-12-28. Durum: araç yazıldı (`scripts/login_sync.py`), testler geçti. Gerçek kayıtlarla henüz çalışmadı. Kullanım: [docs/login_esleme.md](../../login_esleme.md).

## Amaç

Bir login'in limiti bitince kullanıcı öteki login'e geçer ve aynı sohbetten sürdürür. Devir notu taşımaz, prompt yapıştırmaz.

## Kullanıcı kararları

| Karar | Seçim |
|---|---|
| Yöntem | Hep aynı sohbet: iki login'deki oturum aynı transcript'i kullanır |
| Hangi oturumlar | Son 7 günde kullanılan açık oturumlar, kendiliğinden |
| Aynı adlı ama ayrı sohbetli çiftler | En yeni sohbet kalır. Eskisi diskte kalır |
| Üçüncü login (başka hesap) | Katılmaz |

Maliyet kullanıcıya söylendi: geçişten sonraki ilk mesaj bütün geçmişi yeni login'in limitinden okur.

## Denemenin sonucu

Deneme 28.12.2026 00:09-00:14 TR arasında yapıldı. Biri Mac'te, biri SSH makinesinde iki atılacak oturum kullanıldı. Uygulama 19.56994.1, Claude Code 2.1.355.

- Öteki login iki sohbeti de açtı ve eski kod sözcüğünü bildi. İlk login'e dönünce iki oturum da öteki login'de verilen yeni sözcüğü bildi.
- Claude Code her geçişte bir bildirim gösterir: "Claude can't use thinking from another organization". Eski düşünme metni öteki organizasyonda kullanılamaz. Sohbet sürer. İlk cevaplar daha yavaş olabilir ve daha çok token harcar.
- Öteki login'e yazılan kayıtta 23 alan (SSH'ta 24) vardı. Uygulama kalan alanları kendisi doldurdu. Alanlar:
  - Aynen kopyalanan: `recordKind`, `cliSessionId`, `cwd`, `originCwd`, `createdAt`, `lastActivityAt`, `model`, `effort`, `title`, `titleSetAtMs`, `permissionMode`, `completedTurns`, `lastAssistantUuid`, `lastAssistantCliSessionId`, `chromePermissionMode`. Mac oturumunda `folderPlace`. SSH oturumunda `sshConfig` ve `sshRemoteTranscriptPath`.
  - Yeni değer alan: `sessionId` (dosya adıyla aynı yeni `local_<uuid>`), `isArchived: false`, `titleSource: "user"`, `enabledMcpTools: {}`, `remoteMcpServersConfig: []`, `alwaysAllowedReasons: []`, `sessionPermissionUpdates: []`.
- SSH oturumunda uygulama eski süreci bulamadı ve yenisini başlattı. Eski süreç yaşasaydı ne olacağı denenmedi.
- Bekleyici script, tanımadığı bir login görünce durdu. Bu yüzden dönüşteki kayıt güncellemesi çalışmadı. Dönüş yine de geçti, çünkü iki kayıt aynı transcript'i gösteriyordu.

## Uygulamayla ilgili olgular

- Oturum kaydı: `claude-code-sessions/<hesap>/<organizasyon>/local_<id>.json`. Sohbeti `cliSessionId` seçer. SSH oturumunda `sshRemoteTranscriptPath` da gerekir.
- Login geçişinde uygulama bekleyen kayıtları yazar, listeyi boşaltır, öteki klasörü diskten okur. Ekranda olmayan login'in kaydı bu yüzden güvenle değişir.
- `main.log` geçişi yazar: `[LocalSessionManager] Org changed from … to …`. Hesap da değişiyorsa uygulama kısa süre eski hesap ve yeni organizasyonla başlar, sonra doğru hesaba geçer.
- Geçiş, bu makinedeki oturum süreçlerini durdurur. SSH makinesindekiler yaşar.

## Tasarım

Tek script: `scripts/login_sync.py` (yalnız Python standart kütüphanesi, 3.9). Yalnız macOS'ta, kullanıcının launchd servisi olarak çalışır. Kurulum isteğe bağlıdır: `./install.sh --login-sync`.

1. **Ayar:** `~/.claude/login-sync/config.json`. İçinde hesap, iki organizasyon ve gün sayısı durur. Kimlikler repo'ya girmez.
2. **Ekrandaki login:** Script başlarken `main*.log` içindeki son geçiş satırını okur. Bulamazsa yazmaz. Ayarda olmayan bir login gelince bekler, durmaz.
3. **Eşitleme:** Ekrandaki login'in kaydı değişince öteki login'deki eşi güncellenir. Kayıt geçişten önce hazır olur.
4. **Eş bulma:** Önce script'in kendi eş listesi, sonra aynı `cliSessionId`, sonra aynı ad ve aynı makine. Ad birden çok oturuma uyuyorsa eşleme yapılmaz, log'a yazılır.
5. **Eş yoksa** denemedeki alanlarla yeni kayıt açılır.
6. **Taşınan alanlar:** sohbet kimliği, SSH transcript yolu, klasör ve worktree alanları, SSH adresi, ad, son etkinlik, tur sayısı, son cevap kimliği. Klasörü farklı çiftlerde yeni sohbetin klasörü geçerlidir.
7. **Silinen alanlar:** `sshRemoteProcessId`, `sshReattach` ve eski sohbete ait özet ve hata alanları.
8. **Yedek:** Var olan bir kayıt ilk kez değişmeden önce `~/.claude/login-sync/backup/` altına kopyalanır.
9. **Yazma:** geçici dosya, `rename`, izin 600. Yazmadan hemen önce ekrandaki login yeniden okunur.
10. **Koruma:** Kayıtta beklenen alanlar yoksa script yazmaz ve log'a yazar. Uygulama güncellemesi kayıt biçimini bozarsa bu devreye girer.
11. **Kapatma:** `./install.sh --login-sync off`. Yedekten geri dönme komutu da bulunur.

## Code yazılırken çözülenler

- **SSH'ta süren tur:** Uygulamanın code'u okundu (19.56994.1). Kayıtta `sshRemoteProcessId` var ama `sshReattach` yoksa uygulama o süreci sonlandırır, sonra yenisini başlatır. Script bu yüzden süreç kimliğini taşır ve `sshReattach` alanını siler. İki süreç aynı sohbete yazmaz. Süren tur, oturum yeni login'de açılınca kesilir. Kullanıcı macOS bildirimiyle uyarılır. Bu yol gerçek bir geçişte henüz denenmedi.
- Yeni login'de tur çalışmadıysa eski login'deki `sshReattach` kalır. Dönünce uygulama eski sürece yeniden bağlanır.
- Eşlemeden önce var olan ikinci sohbetin SSH süreci makinede kalabilir. Script onu durdurmaz.
- Arşivleme öteki login'e geçer. Uygulamanın `archived-sessions.idx` dosyası, arşivden çıkan oturum için güncellenir.
- Silinen eş yeniden açılmaz.
- Üst ve alt oturum bağı (`spawnedFrom`) taşınmaz.
- Ayardaki iki login dışında hiçbir organizasyona dokunulmaz.

## Kabul

1. Testler geçici klasörde geçer. Gerçek kayıt klasörüne yazan test yoktur.
2. Kuru koşu, eşlenecek oturumları listeler ve hiçbir şey yazmaz. Kullanıcı listeyi görür.
3. Kullanıcı login değiştirir, gerçek bir oturumda sürdürür ve geri döner. İki yönde de aynı sohbet görünür.
