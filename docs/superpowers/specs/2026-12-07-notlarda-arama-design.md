# /oturum: notlarda ve kayıtlarda arama (tasarım)

Tarih: 2026-12-07. Durum: tasarım onaylandı, spec gözden geçirme bekliyor.

## Amaç

Kullanıcı eski bir kararı veya yapılmış bir işi bulmak ister. Ayrıca bir işin en son hangi oturumda, hangi makinede ve hangi hesapta yapıldığını görmek ister.

Kullanıcının seçimleri:

- Kaynak: devir notları, memory ve transcript'ler.
- Arayüz: /oturum paneli.
- Yöntem: indekssiz anlık arama. SQLite indeks elendi, çünkü bakım ve durum dosyası ister.

Başarı ölçütü: kullanıcı bir sözcük yazar. Panel, sözcüğün geçtiği oturumları en yeni eşleşme üstte olacak biçimde gösterir. Her satırda makine, hesap ve zaman görünür.

## Ölçümler (2026-12-07)

| Ölçüm | Mac | Uzak Linux makine |
|---|---|---|
| Transcript | 5,5 GB, 1923 dosya | 4,9 GB, 1063 dosya |
| Memory md | 145 | 928 |
| Devir notu (find, derinlik 6) | 46 dosya, 0,7 sn | 606 dosya, 3,0 sn |
| Transcript saklama süresi | en eski kayıt 4 ay önce | 14 gün (cleanupPeriodDays) |

Python ile arama, Mac'te bütün transcript'lerde:

- Tek süreç: 52,6 sn.
- 8 süreç (mmap ve bytes regex): 6,7-9,6 sn.

Ham dosya araması işe yaramaz. Kurallar ve CLAUDE.md her transcript'e gömülü. Örnek: "partition" ham aramada 1923 dosyanın 1140'ında çıktı. Kayıt düzeyinde arama aynı sözcüğü 348 dosyada buldu.

## Kapsam

Yapılacak:

1. `sessions.py --search "<sorgu>"`: bu makinede arar.
2. `sessions.py --search "<sorgu>" --all`: bu makinede ve `local/machines.md` makinelerinde paralel arar (SSH).
3. Panelde ayrı arama kutusu ve sonuç bölümü.
4. `/oturum ara <sorgu>` komutu.

Yapılmayacak:

- İndeks, durum dosyası, arka plan işi.
- Tam ifade araması, regex, tarih filtresi.
- tool_result, thinking ve attachment kayıtlarında arama.
- Sonuçtan oturum açma.

## Sorgu kuralları

1. Sorgu boşluklarla sözcüklere bölünür. `"` ve `\` karakterleri sözcükten silinir.
2. 2 harften kısa sözcük atılır. En çok 6 sözcük kullanılır.
3. Geçerli sözcük kalmazsa script şu hatayı verir: "Sorgu boş: en az 2 harfli bir sözcük yaz."
4. Büyük/küçük harf ayrımı yoktur. Katlama: `İ`, `I` ve `ı` → `i`, sonra `lower()`. Böylece "INDEX" ile "index" ve "Işık" ile "ışık" eşleşir.
5. Sözcükler VE ile bağlanır. Bir kaydın eşleşmesi için bütün sözcükler aynı kayıtta geçmelidir.

Kayıt tanımı:

- Transcript'te: bir JSONL satırı.
- Not, detay, döküm ve memory dosyasında: bir metin satırı.

## Kaynaklar

### Transcript

- Yol: `<config>/projects/*/*.jsonl`. Alt agent transcript'leri dahil değildir.
- Bot oturumları atlanır: `is_bot()` (ilk 50 satırda entrypoint `sdk-*`).
- Aranan metin:
  - `type: user` kaydında kullanıcının yazdığı metin. `isMeta` kayıtları ve komut çıktıları (`<command-`, `<local-command-`) sayılmaz.
  - `type: assistant` kaydında `text` blokları.
  - `type: assistant` kaydında `tool_use` girdisi (JSON metni). Örnek: çalıştırılan komut, SQL.
- Aranmayan: tool_result, thinking, attachment, api-request-blob ve öteki kayıt türleri.
- Eşleşme zamanı: kaydın `timestamp` alanı.

### Devir notu ve detay notu

- Dosya adı kalıbı: `*handoff-<oturum id>.md` ve `*handoff-<oturum id>.detay.md`.
- Notlar transcript'ten bağımsız bulunur. Neden: bir makinede transcript 14 gün sonra silinir, notlar kalır.
- Arama yerleri:
  1. `$HOME` altında `.claude` klasörleri. Derinlik en çok 6. Atlanan klasörler: `node_modules`, `.git`, `Library`, `.Trash`, `.cache`, `.npm`, `worktrees`, `<config>/projects`, `<config>/plugins`. Bu yerler `<config>/handoff-archive` klasörünü de kapsar.
  2. Transcript klasörü `$HOME` dışındaysa o klasörün `handoff_dirs()` sonucu.
- Eşleşme zamanı: dosyanın mtime değeri.

### Döküm

- Yol: `<config>/handoff-dumps/*.transcript.md`.
- Yalnız o oturumun transcript'i bu makinede yoksa aranır. Transcript varsa döküm onun kopyasıdır.

### Memory

- Yol: `<config>/projects/*/memory/*.md`.
- Satır başlığı: frontmatter `name:` değeri. Yoksa dosya adı.
- Eşleşme zamanı: dosyanın mtime değeri.

## Sonuç satırı

Satır anahtarı:

- Oturuma bağlı kaynaklar (transcript, not, detay, döküm) için: makine ve oturum id. Aynı oturumun bütün kaynakları tek satırdır.
- Memory için: makine ve dosya yolu.

Alanlar:

| Alan | Değer |
|---|---|
| `kind` | `session` veya `memory` |
| `machine` | makine adı |
| `sessionId` | oturum id (memory'de yok) |
| `title` | transcript'teki son customTitle, yoksa aiTitle, yoksa not başlığı, yoksa id'nin ilk 8 karakteri |
| `folder` | `session_folder()` sonucu. Transcript yoksa notun klasörünün üst klasörü |
| `orgId`, `account` | eşleşme anındaki hesap (aşağıya bak) |
| `lastMatch` | en yeni eşleşmenin zamanı (epoch) |
| `matches` | eşleşen kayıt sayısı, bütün kaynaklar toplamı |
| `sources` | eşleşen kaynaklar: `transcript`, `not`, `detay`, `döküm`, `memory` |
| `excerpt` | en yeni eşleşmeden alıntı |
| `handoff` | oturumun en yeni devir notu: yol ve prompt. Yoksa null |
| `path` | memory dosyasının yolu (yalnız memory) |

Hesap kuralı:

1. Script transcript'te `credential_org` kayıtlarının yerini bulur.
2. En yeni eşleşmeden önceki son kayıt hesabı verir.
3. Eşleşmeden önce kayıt yoksa ilk kayıt kullanılır.
4. Transcript yoksa hesap "hesap bilinmiyor" olur.

Kullanıcı aynı oturumda hesap değiştirebilir. Bu kural, işin yapıldığı anın hesabını verir.

Alıntı kuralı:

- Kaynak: en yeni eşleşen kayıt. Zaman eşitse not, transcript'ten önce gelir.
- Uzunluk: en çok 160 karakter. Merkez: ilk sözcüğün ilk geçtiği yer.
- Boşluklar tek boşluğa iner. Kesilen uca `…` eklenir.

Sıralama ve sınır:

1. Satırlar `lastMatch` değerine göre sıralanır, en yeni üstte.
2. Her makine en çok 30 satır döndürür. Toplam sayıyı da döndürür.
3. `--all` sonuçları birleştirir. Önce `drop_copies()` kuralı uygulanır: aynı oturum iki makineden gelirse klasörü diskte olan makinenin satırı kalır.
4. Birleşik listede ilk 30 satır kalır.
5. Bir makinenin toplamı döndürdüğü satırdan fazlaysa sonuç "30+ sonuç, ilk 30 gösteriliyor" diye işaretlenir.

## Script arayüzü

Komut:

```
python3 sessions.py --search "<sorgu>" [--all] [--json | --text]
```

- `--search`, `--days` değerine bakmaz. Arama bütün zamanı kapsar.
- Uzak makinede çalışan komut: `sessions.py --search <shlex.quote(sorgu)> --json`.
- JSON çıktısı: `generated`, `query`, `words`, `elapsedMs`, `results`, `more`, `machines` (her makine için `name`, `ok`, `error`, `count`, `unreadable`), `notes`, `text`.
- `text`: komut cevabı için Markdown. İlk 15 satırı içerir.

Hız:

- Dosyalar `ProcessPoolExecutor` ile taranır. Süreç sayısı `min(8, os.cpu_count())`.
- Havuz açılmazsa script dosyaları tek süreçte tarar.
- Her dosya mmap ile açılır. Bytes regex ilk sözcüğü arar. Script yalnız eşleşen satırı JSON olarak çözer.
- Hedef: Mac'te bütün transcript'ler için 15 sn veya daha az.

## Panel

1. Mevcut filtre kutusunun altına ikinci bir kutu eklenir. Yer tutucu: "İçerikte ara: notlar, memory, transcript (bütün makineler)".
2. Kullanıcı Enter'a basınca panel `sessions.py --all --search <sorgu> --json` çalıştırır. Bekleme sınırı: 150 sn.
3. Arama sürerken bölüm "Aranıyor: <sorgu>…" yazar.
4. Yeni bir arama eskisinin sonucunu geçersiz kılar. Panel her aramaya bir başlangıç zamanı verir. Eski aramanın cevabı geç gelirse panel onu yazmaz.
5. Sonuç bölümü oturum listesinin üstündedir. Başlık: `Arama "<sorgu>": N sonuç · M sn`. Yanında "Aramayı kapat" düğmesi var.
6. Panelde oturum verisi yoksa da arama bölümü görünür.

Sonuç kartı:

- 1. satır: başlık.
- 2. satır (soluk): `makine · hesap · son eşleşme <tarih saat> TR · N eşleşme · <kaynaklar>`.
- 3. satır: alıntı.
- Düğmeler: "Prompt'u kopyala" (devir notu varsa), "Klasörü kopyala" (klasör varsa). Memory satırında "Yolu kopyala".

Hata gösterimi:

- SSH hatası: `Hata: <makine>: <hata>` satırı. Öteki makinelerin sonuçları yine görünür.
- Uzak makinede eski script varsa (`--search` bilinmiyor): `Hata: <makine>: sessions.py eski, --search yok. Kurulumu güncelle.`
- Okunamayan dosyalar: alt bilgide `okunamayan N dosya`.

State:

- Yeni atom: `search`, shape `oturum-search-1`, tip `OturumSearch | null`.
- `types/index.d.ts`: `OturumSearch` ve `OturumHit` tipleri. `PluginState.oturum.search` satırı (`claude plugin validate` bunu ister).

## Komut

- `/oturum ara <sorgu>`: aramayı çalıştırır, paneli açar, `text` alanını cevap olarak verir.
- `/oturum` ve öteki argümanlar: bugünkü davranış.

## Test

Python (`bin/test_sessions.py`), geçici klasörde:

1. Katlama: "İNDEX", "Işık", "ŞEMA" sorguları küçük harfli metni bulur.
2. Kayıt seçimi: tool_result, thinking, attachment, `isMeta` ve komut çıktısı eşleşmez. Kullanıcı metni, assistant metni ve tool_use girdisi eşleşir.
3. VE kuralı: sözcükler ayrı kayıtlardaysa eşleşme yok.
4. Bot transcript'i atlanır.
5. Not, transcript'i olmayan oturum için de bulunur. Hesap "hesap bilinmiyor" olur.
6. Döküm yalnız transcript yoksa aranır.
7. Memory satırı `name:` başlığını alır.
8. Hesap eşleşme anındaki `credential_org` kaydından gelir.
9. Sıralama ve 30 sınırı. `more` işareti.
10. `drop_copies()` arama sonuçlarına uygulanır.
11. Boş sorgu hatası.
12. Uzak makinede `--search` bilinmiyorsa hata satırı.

Mod (`hooks/register.test.tsx`):

1. Arama kutusu doğru argv ile süreç çalıştırır.
2. Kartlar ve kopyalama düğmeleri.
3. "Aramayı kapat" bölümü gizler.
4. `/oturum ara x` aramayı çalıştırır ve `text` döner.
5. Geç gelen eski arama cevabı yeni sonucu ezmez.
6. Veri yokken arama bölümü görünür.
7. Makine hatası satırı.

Test sayısı değişince `scripts/install_hooks.sh` içindeki `EXPECT_SESSIONS_PY` ve `EXPECT_MOD_OTURUM` güncellenir.

## Doküman

- `docs/oturum_mod.md`: "### İçerikte arama" bölümü.
- `local-mods/oturum/README.md`: tek satır.

## Riskler

- Alıntı, komut veya SQL içinden gizli bilgi gösterebilir. Panel yereldir. `/oturum ara` cevabı ise çalışan oturumun transcript'ine girer.
- Uzak Linux makinede bellek baskısı görüldü (systemd-oomd). 8 süreç ve mmap'in bellek etkisi ölçülmedi. Uygulamada ölçülecek. Gerekirse Linux'ta süreç sayısı düşürülür.
- Eski kayıtlar yalnız notlarda, memory'de ve dökümde kalır. Transcript saklama süresi makineye göre değişir.
