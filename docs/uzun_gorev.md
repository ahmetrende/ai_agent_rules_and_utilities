# Uzun görev

Saatler süren bir işi bir Linux server'daki yürütücü yapar. İşi Desktop'ta kendi cümlenle yazarsın ve bir kez onaylarsın. Mac kapansa da görev sürer. Sabah raporu Desktop'ta gelir.

Yürütücü işi bölümlere ayırır. Her bölüm yeni bir `claude -p` oturumudur ve boş bağlamla başlar. Bölümler birbirini görmez, yalnız görev klasöründeki dosyaları görür. Bağlam 300 bin token'a gelince bölüm notlarını yazar ve kapanır. Sonraki bölüm ilk açık işten sürer. Compact kullanılmaz.

Tasarımın gerekçeleri: `docs/superpowers/specs/2026-12-25-uzun-gorev-cli-design.md`.

## Kurulum

Gerekenler: systemd olan bir Linux server, python3 (3.9 veya yenisi), git ve `~/.local/bin/claude`. Server'daki Claude CLI giriş yapmış olmalı.

1. Repo'yu server'a clone et ve normal kurulumu yap: `./install.sh`.
2. Server'da `./install.sh --uzun-gorev` çalıştır. Script paketi kurar. Service için `sudo` komutlarını gösterir ve sorar.
3. Desktop'ı kullandığın makinede `local.example/uzun-gorev.md` dosyasını `local/uzun-gorev.md` olarak kopyala. SSH hedefini yaz.

`./install.sh --check` kurulu sürümü repo ile karşılaştırır. Yürütücü kurulu değilse bunu yazar ve hata saymaz.

Güncelleme için `git pull` sonrası 2. adımı yeniden çalıştır. Service dosyası değişmediyse `sudo` gerekmez. Çalışan bölüm eski sürümle biter. Yürütücü yeni sürüme iki bölüm arasında geçer.

Yürütücüyü tek server'a kur. İkinci server aynı kullanım limitinden harcar.

## Kullanım

Desktop'ta bir oturum aç ve isteğini yaz. Örnek: "Bu servisi baştan sona güvenlik testinden geçir, uzun görev olsun." `uzun-gorev` skill'i iş listesini çıkarır, gece çıkabilecek kararları sorar, özet gösterir ve onayını bekler.

Görev sürerken aynı oturuma veya başka bir oturuma "durum ne?", "şunu da ekle" veya "duraklat" yazabilirsin. Skill cümleni komuta çevirir.

Komutları server'da elle de çalıştırabilirsin. Tek görev varsa ad gerekmez.

| Komut | Ne yapar |
|---|---|
| `uzun-gorev baslat <klasor>` | Hazır görev klasörünü kuyruğa koyar |
| `uzun-gorev durum [ad]` | Durum, bölüm, iş sayıları, bağlam ve limitler. `--json` aynı bilgiyi JSON olarak basar |
| `uzun-gorev izle [ad]` | Olayları canlı gösterir. Ctrl-C ile çıkılır |
| `uzun-gorev izle [ad] --son 30dk` | Son yarım saatin olaylarını basar ve çıkar. Birimler: sn, dk, sa, gun |
| `uzun-gorev mesaj [ad] "<metin>"` | Bölüme bilgi veya yeni iş iletir. Onay taşımaz |
| `uzun-gorev cevap [ad] <no> "<karar>"` | Bekleyen karara cevap yazar ve işi yeniden açar |
| `uzun-gorev duraklat [ad]` | Bölüm notlarını yazar, sonra görev durur. `--hemen` süreci keser |
| `uzun-gorev surdur [ad]` | Duran görevi kuyruğa koyar. `--tavan 90` haftalık tavanı değiştirir |
| `uzun-gorev iptal [ad]` | Görevi kapatır. Dosyalar kalır |
| `uzun-gorev rapor [ad]` | Raporu basar |
| `uzun-gorev surum` | Kurulu sürümü basar |

`mesaj` ve `cevap` metin yerine `-` alırsa metni stdin'den okur. Çıkış kodu: 0 oldu, 1 yapılamadı, 2 yanlış kullanım.

Bölümler `baslat`, `mesaj`, `cevap`, `duraklat`, `surdur` ve `iptal` komutlarını çalıştıramaz. Bir bölüm kendi sorusunu onaylayamasın diye CLI bunları reddeder.

## Durumlar

| Durum | Anlamı | Sonra ne olur |
|---|---|---|
| `kuyrukta` | Sırasını bekliyor. Aynı anda tek görev çalışır | Yürütücü alır |
| `calisiyor` | Bir bölüm çalışıyor veya hatadan sonra yeniden denenecek | |
| `limit-bekliyor` | 5 saatlik limit %95 veya üstünde | Limit açılınca kendisi sürer |
| `haftalik-limit` | Haftalık kullanım tavana ulaştı (varsayılan %80) | `surdur` bekler |
| `karar-bekliyor` | Açık iş kalmadı, cevaplanmamış karar var | `cevap` veya `mesaj` görevi yeniden başlatır |
| `duraklatildi` | Sen duraklattın | `surdur` bekler |
| `durdu` | Bir sorun var. `durum` nedenini yazar | Nedeni düzelt, sonra `surdur` |
| `iptal`, `bitti` | Görev kapandı | |

Limit yüzünden durma isteği alan bölümün notlarını yazmak için 15 dakikası vardır. Süre dolarsa, 5 saatlik limit %98'e çıkarsa veya haftalık kullanım tavanı 3 puan aşarsa yürütücü bölümü keser. Sonraki bölüm transcript dökümünden sürer.

`durdu` nedenleri: üst üste iki bölümde hiçbir iş kapanmadı (çalışırken karar alan bölüm sayılmaz), 6 saat boyunca her bölüm hata verdi, hesap ücretli ek kullanıma geçti, CLI girişi yok veya başka bir organizasyonda, diskte 2 GB'tan az yer var.

## Dosyalar

Her görevin klasörü `~/uzun-gorev/<tarih>-<kısa ad>/` altındadır. Klasörü yalnız sen okuyabilirsin (0700).

| Dosya | İçerik |
|---|---|
| `gorev.md` | Ayarlar, isteğin, onayların ve kararların. Yalnız okumak içindir |
| `liste.md` | İş listesi |
| `bulgular/` | Her işin ayrıntılı sonucu |
| `notlar/` | Her bölümün devir notu, detay notu ve transcript dökümü |
| `rapor.md` | Sabah raporu |
| `olaylar.log` | Saat, araç adı ve kısa metin. Komut ve komut çıktısı yazılmaz |
| `durum.json` | Yürütücünün durumu. Elle değiştirme |
| `istekler/` | Bölüme iletilecek ve iletilmiş istekler |
| `calisma/` | `worktree: evet` ise görevin git worktree'si |

İş listesindeki işaretler:

```
- [ ] 1. açık
- [x] 2. bitti → bulgular/02-kimlik.md
- [-] 3. sen vazgeçtin
- [?] 4. karar gerekiyor: soru ve seçenekler
- [!] 5. yapılamadı: neden → bulgular/05-yedek.md
```

Yürütücü satırları numarasıyla tanır. Bir bölüm satır silerse satır açık olarak geri gelir. Bulgu dosyası olmayan kapalı iş yeniden açılır. Sen bir mesaj veya karar yazmadıysan bölümün `[-]` yaptığı iş de yeniden açılır.

`gorev.md` başındaki ayarlar:

| Ayar | Varsayılan | Anlamı |
|---|---|---|
| `ad` | zorunlu | Görevin adı |
| `klasor` | zorunlu | Bölümlerin çalıştığı klasör |
| `organizasyon` | zorunlu | `claude auth status` çıktısındaki `orgId` |
| `worktree` | `hayir` | `evet` ise bölümler ayrı bir branch'te çalışır: `uzun-gorev/<ad>` |
| `mcp` | `hayir` | `evet` ise bölümler MCP server'larını yükler |
| `model` | boş | Boşsa CLI'ın varsayılan modeli |
| `haftalik-tavan` | `80` | En çok 95 |
| `izinler` | boş | Virgülle ayrılmış `--allowedTools` kalıpları |

Görev bitince klasörü ve worktree'yi kimse silmez. Branch'i merge ettikten sonra worktree'yi `git worktree remove` ile kaldır, sonra görev klasörünü ve `~/uzun-gorev/.onaylar/<klasör adı>.md` dosyasını sil.

## Onay

Bölümler auto modda çalışır. Onay isteyen araç çağrısı reddedilir, çünkü gece cevap verecek kimse yoktur. Senin `deny` kuralların ve `secret-guard` hook'u bölümlerde de geçerlidir.

Onay iki yolla verilir: başlatmadan önceki özet ve `cevap` komutu. Onay metni `gorev.md` dosyasına yazılır ve her bölümün ilk mesajında aynen yer alır. Bölüm çalışırken verilen karar o bölüme de iletilir.

Auto mode, çalışan bölüme iletilen kararı onay saymayabilir ve işi yine reddedebilir. Reddedilen iş açık kalır ve bölüm sıradaki işe geçer. Başka açık iş kalmayınca bölüm kapanır. Sonraki bölüm kararı ilk mesajında alır ve işi yeniden dener. Ret olmazsa çalışan bölüm işi kendisi yapar.

Yürütücü ayarları ve onayları `~/uzun-gorev/.onaylar/` altındaki kopyadan okur. Bir bölüm `gorev.md` dosyasını değiştirirse değişiklik geçerli olmaz ve sonraki bölümden önce eski metin geri yazılır. Bu yüzden dosyayı elle değiştirmek de işe yaramaz.

Onaylanmamış bir production işi listede `[?]` olur, sabah sana sorulur.

## Runbook

Sık yaptığın bir görevin sorularını, sınırlarını ve iş listesini runbook olarak saklayabilirsin. `runbooks/` herkese açıktır ve hedef adı içermez. `local/runbooks/` kişiseldir ve git'e girmez. Aynı ad iki yerde varsa `local/` geçerlidir. Örnek: `runbooks/guvenlik-testi.md`.

Biten bir görev için Desktop'ta "bunu runbook yap" yaz. Skill runbook'u hedef bilgisi olmadan `local/runbooks/` altına yazar.

## Sorun giderme

| Belirti | Bak |
|---|---|
| `durum` "yürütücü çalışmıyor" diyor | `systemctl status uzun-gorev` ve `journalctl -u uzun-gorev -n 50` |
| Görev beklenenden erken durdu | `durum` çıktısındaki neden, sonra `olaylar.log` |
| Bölüm hata verip kapanıyor | `istekler/bolum-<n>-hata.log`. `claude` komutunun hata çıktısı buradadır |
| Limit yüzdesi görünmüyor | `olaylar.log` içinde "/usage okunamadı" satırı. CLI güncellemesi metnin biçimini değiştirmiş olabilir |
| Sabah raporu gelmedi | Desktop'ta zamanlanmış görevler. Mac kapalıysa rapor uygulamanın ilk açılışında gelir |

Service durunca veya server yeniden başlayınca görev kaybolmaz. Yürütücü açılınca yarım kalan bölümün kaydını kapatır ve yeni bir bölüm başlatır.

## Kaldırma

Çalışan görevi önce duraklat. Sonra server'da:

```bash
sudo systemctl disable --now uzun-gorev
```

```bash
sudo rm /etc/systemd/system/uzun-gorev.service && sudo systemctl daemon-reload
```

```bash
rm -r ~/.local/share/uzun-gorev ~/.local/bin/uzun-gorev
```

Görev klasörleri `~/uzun-gorev/` altında kalır.

## Geliştirme

- Kod `uzun_gorev/` klasöründedir ve yalnız Python standart kütüphanesini kullanır.
- Testler: `python3 -m unittest discover -s uzun_gorev/tests -t . -p 'test_*.py'`. `scripts/verify.sh` de bu testleri çalıştırır.
- `uzun_gorev/tests/fake_claude.py` kayıtlı olayları basan sahte bir `claude` komutudur. Testler limit harcamaz.
- Yürütücü her bölüme `UZUN_GOREV=1` verir. Devir notu hook'ları ve `rule-watch.py` bu değeri görünce hiçbir şey yapmaz.
