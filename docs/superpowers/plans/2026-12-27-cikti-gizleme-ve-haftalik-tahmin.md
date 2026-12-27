# Komut çıktısında şifre gizleme ve haftalık limit tahmini: uygulama planı

> Yürütme: ana oturumda, superpowers:executing-plans ile. Her görev kendi testiyle biter.

**Goal:** Bash çıktısındaki tanınan şifreler Claude'a ve transcript'e ulaşmaz. Durum satırı, haftalık limit erken dolacaksa zamanını yazar.

**Architecture:** Tahmin `usage` mod'una eklenir. Gizleme ayrı bir mod'dur (`secret-mask`), `tool.call` hook'u Bash sonucunu değiştirir.

**Tech Stack:** Claude Code mod API'si (TypeScript), `claude plugin test`, bash kurulum script'i.

**Spec:** `docs/superpowers/specs/2026-12-27-cikti-gizleme-ve-haftalik-tahmin-design.md`

## Global Constraints

- Code, yorum, test adı ve commit mesajı İngilizce. Doküman ve README Türkçe.
- Test, log ve doküman gerçek şifre içermez. Testlerdeki sahte değerler parçalardan birleştirilir.
- Mod'lar Claude Code 2.1.308 ve üstünde çalışır.

## Review Focus

1. Aynı çıktıda iki farklı gizli değer: ikisi de gizlenir, not iki kuralı sayar.
2. Tek satırda `\n` metniyle yazılmış özel anahtar (JSON çıktısı): gizlenir.
3. Çok uzun çıktı: kurallar süreyi patlatmaz.
4. Gece yarısından sonraki varış: gün adı yanlış güne kaymaz.
5. Haftalık dosyada başka pencerenin noktaları: hesaba girmez.

### Task 1: haftalık tahmin

**Files:** Modify `local-mods/usage/hooks/register.ts`, `register.test.ts`, `README.md`, `.claude-plugin/plugin.json` (0.4.0).

**Interfaces:**
- `type Point = { ts: number; pct: number; reset: number }`
- `forecast(points: readonly Point[], now: Point, stop: number): number | null` (varış, epoch saniye)
- `dayPart(at: number, nowS: number): string` (`Pzt`, `Pzt sabah`, `bugün akşam`, `bu gece`)
- Dosya: `<config>/usage-feed/week-<org>_<hesap>.jsonl`, en çok 48 satır, saatte en çok bir satır

- [x] Testleri yaz: sabit hız, sıfırlanmadan önce dolmama, kısa geçmiş, düşüş, başka pencere, gün bölümü sınırları, bozuk satır, saatte tek satır, `WEEK_STOP2_PCT` okuma, yeniden yükleme
- [x] `claude plugin test local-mods/usage` yeni testlerde fail eder
- [x] Code'u yaz
- [x] Testler geçer, `claude plugin validate` hata vermez
- [x] Commit

### Task 2: secret-mask mod'u

**Files:** Create `local-mods/secret-mask/{.claude-plugin/plugin.json,hooks/hooks.json,hooks/register.ts,hooks/register.test.ts,README.md}`. Modify `local-mods/.claude-plugin/marketplace.json`.

**Interfaces:**
- `RULES: readonly { name: string; find: RegExp; hide: (m: RegExpMatchArray) => string | null }[]`
- `mask(text: string): { text: string; names: string[] }`
- `note(names: readonly string[]): string`

- [x] Testleri yaz: her biçim, bilerek gizlenmeyenler, değişmeyen çıktı, hatalı komut, öteki araçlar, kural hatası, Review Focus 1-3
- [x] Testler fail eder, code yazılır, testler geçer
- [x] Commit

### Task 3: kurulum ve dokümanlar

**Files:** Modify `scripts/install_hooks.sh`, `scripts/hooks_settings.py`, `scripts/verify.sh`, `scripts/tests/test_install_hooks.py`, `docs/secret_guard.md`, `docs/usage_mod.md`, `README.md`.

- [x] `MOD_FILES`, `MOD_DIRS`, `MOD_PLUGINS`, `PLUGIN_IDS`, `EXPECT_MOD_SECRET_MASK` üçüncü mod'u tanır
- [x] Kurallar 14 günlük çıktıda yeniden sayılır: oran en çok %0,1
- [x] `verify_parallel.sh` bütün takımlarda geçer
- [x] Commit, push, iki makinede kurulum ve `--check`
- [x] Kabul denemesi: yeni oturumda sahte token gizlenir
