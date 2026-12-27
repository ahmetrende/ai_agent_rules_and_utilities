# Bot için kural export'u

Bu belge, kuralların CLAUDE.md okumayan bir bot'a nasıl taşındığını anlatır.

## Neden

Bazı bot'lar CLAUDE.md dosyalarını okumaz. Örnek: Claude Agent SDK ile çalışan ve `setting_sources=[]` kullanan bir Slack bot'u. Bu ayar bir güvenlik kararıdır. Dışarıdaki bir ayar dosyası bot'a tool izni veremez. Böyle bir bot kuralların bir kopyasını kendi repo'sunda tutar.

## Ne gider

`exports/bot.json` listesi gidecek parçaları seçer:

- `sections`: `AGENTS.md` içindeki `## ` bölümleri. Bölümdeki import satırlarının yerine dosyanın metni gelir.
- `skills`: `skills/` altındaki skill klasörleri.
- `line_edits`: bot'a uymayan tek satırlar. Her düzenleme bir bölümdeki tam satırı (`old`) değiştirir (`new`). `new` değeri `null` ise satır silinir. Düzenleme import satırını da silebilir. Örnek: Kahya'ya `local/override.md` ve terim profili gitmez. Bu yüzden export bugün hiçbir `local/` dosyası içermez.

Desktop uygulamasına, Claude Code araçlarına ve kişisel bilgiye bağlı bölümler listede yoktur. Örnek: "Yanıt biçimi", "Ben", "Skill'ler".

## Komutlar

- `python3 scripts/bot_rules.py --print`: kural metnini yazar.
- `python3 scripts/bot_rules.py --manifest`: JSON manifest yazar. İçinde commit, kural metninin sha256'sı ve her skill dosyasının sha256'sı vardır. Git'in yok saydığı dosyalar listeye girmez. Örnek: `.DS_Store`.
  - `dirty`: Metni üreten bir dosya commit'ten farklıysa değer `true` olur. İki script de bu dosyalara dahildir.
  - `untracked_imports`: Metne giren ama git'te olmayan dosyaların yolu ve sha256'sı. Örnek: `local/override.md`. Böyle bir dosya yoksa bu alan da yoktur.
- `python3 scripts/bot_rules.py --check`: listedeki her bölümün ve skill'in var olduğunu kontrol eder. `line_edits` girdilerini de kontrol eder. `scripts/verify.sh` bu kontrolü çalıştırır. Şu girdiler hata verir:
  - Listede iki kez geçen bölüm veya skill.
  - Aynı satırı değiştiren iki düzenleme.
  - `new` anahtarı olmayan düzenleme. Satırı silmek için `new` değerine `null` yaz.
  - Metin veya `null` olmayan `new` değeri.
  - Bilinmeyen anahtar. Örnek: `nwe`.

Listedeki bir bölümde `local/` dosyasını çağıran bir import satırı kalırsa kural metni o makinenin dosyasını da içerir. `line_edits` bu satırı silebilir.

## Bot tarafında senkron

1. Bot repo'su kural metnini, skill dosyalarını ve manifest'i kopyalar.
2. Kontrol zamanı gelince bot repo'su yeni manifest'i alır ve kendi kopyasıyla karşılaştırır.
3. Fark varsa bir kişi diff'i okur ve kopyayı günceller. Kopya otomatik güncellenmez.

Bir bölümün adı değişirse `--check` hata verir. Bu durumda `exports/bot.json` listesini de güncelle. `AGENTS.md` içinde düzenlenen bir satır değişirse `--check` yine hata verir. Bu durumda `line_edits` içindeki `old` satırını güncelle.
