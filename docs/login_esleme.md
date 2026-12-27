# Login eşleme

Claude masaüstü uygulamasında iki login kullanıyorsan, iki login aynı sohbeti gösterir. Bir login'in limiti bitince öteki login'e geçersin ve aynı oturumda yazmaya devam edersin. Devir notu taşımazsın.

Yalnız macOS'ta çalışır. Kurulum isteğe bağlıdır.

## Kurulum

1. Ne yapacağını gör. Bu komut hiçbir şey yazmaz.

   ```bash
   ./install.sh --login-sync plan
   ```

2. Kur ve başlat.

   ```bash
   ./install.sh --login-sync
   ```

Kurulum iki login'i oturum kayıtlarından bulur ve `~/.claude/login-sync/config.json` dosyasına yazar. Tam iki login bulamazsa durur. O zaman dosyayı elle yaz:

```json
{"account": "<hesap kimliği>", "orgs": ["<login 1>", "<login 2>"], "days": 7}
```

Kimlikler `~/Library/Application Support/Claude/claude-code-sessions/<hesap>/<login>/` klasör adlarıdır.

## Ne yapar

Uygulama her login için ayrı oturum kaydı tutar. Kayıttaki `cliSessionId` sohbeti seçer. Servis, ekrandaki login'in kayıtlarını 2 saniyede bir kontrol eder ve değişikliği öteki login'deki eş kayda yazar.

- Son 7 günde kullandığın açık oturumlar eşlenir. Süreyi `days` belirler.
- Eş, önce aynı sohbetten, sonra aynı ad ve aynı makineden bulunur. Aynı ad iki kez geçiyorsa oturum eşlenmez.
- Eş yoksa öteki login'de yeni kayıt açılır.
- İki eşin sohbeti farklıysa yeni olan kalır. Eski sohbetin transcript dosyası diskte durur.
- `/clear`, yeni ad ve arşivleme öteki login'e de geçer.
- Öteki login'de sildiğin veya sonradan arşivlediğin oturum yeniden açılmaz.

## Bilmen gerekenler

- Servis ekrandaki login'e yazmaz. Öteki login'deki sohbet daha yeniyse servis onu ancak sen o login'e geçince alır.
- Login değiştirince uygulama Mac'teki oturumların süren işini keser.
- SSH makinesinde süren iş, geçişten sonra da devam eder. Oturumu yeni login'de açarsan uygulama o işi durdurur ve sohbeti yeni bir süreçle açar. Servis bu oturumların adını bir macOS bildirimiyle söyler. İşin bitmesini istiyorsan oturumu açmadan bekle.
- Geçişten sonraki ilk mesaj bütün geçmişi yeni login'in limitinden okur.
- Claude Code geçişten sonra "Claude can't use thinking from another organization" bildirimini gösterir. Sohbet sürer.
- Üçüncü bir login ekrandaysa servis bekler.

## Komutlar

| Komut | Ne yapar |
|---|---|
| `./install.sh --login-sync plan` | Sıradaki değişiklikleri listeler. Yazmaz. |
| `./install.sh --login-sync status` | Ekrandaki login'i, eş sayısını ve son log satırlarını gösterir. |
| `./install.sh --login-sync off` | Servisi durdurur, bilgisayar açılınca da başlamaz. Kayıtlar olduğu gibi kalır. |
| `./install.sh --login-sync restore` | Kayıtların ilk hâlini geri getirir. Önce `off` çalıştır. |

`restore` ekrandaki login'e dokunmaz. Kalan kayıtlar için öteki login'e geç ve komutu yeniden çalıştır. Servisin açtığı kayıtlar silinmez, `~/.claude/login-sync/removed/` klasörüne taşınır.

`git pull` çalışan servisi değiştirmez. Güncellemek için `./install.sh --login-sync` komutunu yeniden çalıştır. `./install.sh --check` farkı gösterir.

## Güvenlik önlemleri

- Bir kayıt ilk kez değişmeden önce `~/.claude/login-sync/backup/` altına kopyalanır.
- Servis ekrandaki login'i uygulamanın `main.log` dosyasından okur. Bulamazsa yazmaz.
- Kayıtta beklenen alanlar yoksa servis o kayda dokunmaz ve log'a yazar. Uygulama güncellemesi kayıt biçimini değiştirirse bu önlem devreye girer.
- Log: `~/.claude/login-sync/sync.log`. Oturum adları bu dosyada geçer.
