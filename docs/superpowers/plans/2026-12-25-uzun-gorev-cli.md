# Uzun görev CLI'ı: uygulama planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Kullanıcı Desktop'ta bir uzun görev yazar ve bir kez onaylar. Server'daki yürütücü görevi temiz bağlamlı bölümlerle bitirir, limitlerde bekler ve sabah raporu bırakır.

**Architecture:** `uzun_gorev/` Python paketi üç parçadan oluşur: görev klasörünü yöneten CLI, bölümleri çalıştıran yürütücü (system service) ve bölümün hook'u. Yürütücü her bölümü yeni bir `claude -p` süreciyle açar, `stream-json` olaylarından bağlamı ve limiti izler. Bütün durum görev klasöründeki dosyalardadır, bu yüzden yürütücü her an yeniden başlayabilir.

**Tech Stack:** Python 3 (yalnız standart kütüphane), `python3 -m unittest`, systemd, Bash (kurulum), Markdown skill.

**Spec:** `docs/superpowers/specs/2026-12-25-uzun-gorev-cli-design.md` (kullanıcı onayı 2026-12-25, deneme sonuçlarıyla güncellendi).

## Global Constraints

- Code, yorum ve isimler İngilizce. CLI komutları, komut çıktıları, bölüme giden metinler ve dosya adları spec'teki gibi Türkçe.
- Python yalnız standart kütüphane kullanır. En düşük sürüm 3.9 (macOS'taki `/usr/bin/python3` testleri de çalıştırır).
- Bağlam sınırları: 300K durma isteği, 400K ikinci istek, 450K SIGINT. Model penceresi 1M değilse pencerenin %60, %75 ve %85'i.
- Limitler: 5 saatlik %95. Haftalık tavan varsayılan %80, en çok %95. Kapsamlı not tavandan 5 puan önce istenir.
- Limit okuma aralığı 10 dakika, %75'ten sonra 2 dakika. Limit açılışından 2 dakika sonra yeni bölüm.
- Hata tekrarı: 1, 5, 15 dakika, sonra 30 dakikada bir. 6 saat aralıksız hatada `durdu`. Sessizlik sınırı 45 dakika, `tool_progress` sayılmaz. Arka plan bekleme tavanı 30 dakika.
- Diskte 2 GB'tan az yer varsa yeni bölüm başlamaz.
- `claude` çağrılarının stdin'i her zaman `DEVNULL`. `bypassPermissions` kullanılmaz.
- Görev klasörü `~/uzun-gorev/<tarih>-<kısa ad>/`, izin 0700.
- Repo'ya kişisel bilgi yazılmaz: IP, kullanıcı adı, makine adı, organizasyon kimliği. Testler uydurma değer kullanır.
- Kullanıcıya görünen Türkçe metinler sade-teknik-turkce Sıkı kipindedir. `SKILL.md` için `sade-lint.py` 0 bulgu verir.
- secret-guard, Bash heredoc'unda `set(` görünce ve bir metinde `/proc/` ile `environ` birlikte geçince engeller. Python dosyasını Write ile yaz, Bash ile yalnız çalıştır.
- Her commit'ten sonra push ve Platform'da `git pull -q` (`local/repo-rules.md`). ubuntu makinesi kapalıysa atlanır.
- Birim testleri: `python3 -m unittest discover -s uzun_gorev/tests -t . -p 'test_*.py'` (repo kökünde). Hepsi 60 saniyeden kısa sürer.

## Review Focus

1. Bölüm açık işin satırına not ekler ("yarım: iki dosya okundu"). Denemede oldu. Satır kaybolmuş sayılıp ikinci kez eklenmemeli. Test: Task 1, `test_edited_row_is_not_restored_twice`.
2. Bölüm listeyi `* [ ]` ile veya girintili yazar, ya da dosyayı boşaltır. Açık iş görünmeyince görev "bitti" dememeli. Test: Task 1, `test_star_bullets_and_emptied_list_keep_open_jobs`.
3. Kullanıcı `mesaj` komutuna tırnak, `$`, satır sonu ve Türkçe karakter içeren metin yazar, metin SSH'tan geçer. Bölüme aynen ulaşmalı. Test: Task 7, `test_message_from_stdin_is_kept_byte_for_byte`.
4. Limit beklerken limit erken sıfırlanır. 2026-12-25'te kullanıcı haftalık limiti kendisi sıfırladı. Görev eski açılış saatini beklememeli. Test: Task 6, `test_waiting_ends_early_when_the_limit_drops`.
5. `/usage` metninin biçimi bir CLI güncellemesiyle değişir. Yürütücü bunu %0 saymamalı. Test: Task 3, `test_unknown_usage_text_is_no_reading`.

## Spec'ten ayrılan noktalar

Kullanıcı planı onaylarken bunları da onaylar.

1. Her iş satırı numarayla başlar: `- [ ] 3. ...`, alt satır `3.1`. `baslat` numarasız satıra numara verir. Neden: bölümler satırın metnini değiştiriyor. Satır metinle değil numarayla eşleştirilir.
2. Yürütücünün okuyacağı ayarlar `gorev.md` dosyasının başındaki front matter'dadır: `ad`, `klasor`, `worktree`, `mcp`, `model`, `haftalik-tavan`, `organizasyon`, `izinler`. Spec bu bilgilerin dosyasını söylemiyor.
3. Kurulum paketi `~/.local/share/uzun-gorev/<sürüm>/` altına kopyalar ve `current` bağını değiştirir. Çalışan yürütücü bölüm aralarında sürümün değiştiğini görünce çıkar, systemd onu yeni sürümle açar. Böylece `git pull` çalışan bölümün hook'unu değiştirmez ve güncelleme `sudo` istemez.
4. `cevap`, görev `karar-bekliyor` durumundaysa görevi kuyruğa da geri koyar.
5. Limit beklenirken yürütücü 30 dakikada bir limiti yeniden okur (Review Focus 4).
6. Asıl rapor yazıldıktan sonra yürütücü `rapor.md` dosyasının üstüne kısa raporu yazmaz. `cevap` veya `surdur` bu korumayı kaldırır.

## Dosya yapısı

| Dosya | Görev |
|---|---|
| `uzun_gorev/worklist.py` | İş listesini okur, sayar, düzeltir |
| `uzun_gorev/task.py` | Görev klasörü, front matter, `durum.json`, `istekler/`, kuyruk |
| `uzun_gorev/limits.py` | `/usage` metni, `rate_limit_event`, limit kararı |
| `uzun_gorev/stream.py` | Olay satırlarından bağlam, son hareket, sonuç |
| `uzun_gorev/prompts.py` | Bölüme giden bütün metinler |
| `uzun_gorev/section_hook.py` | Bölümün hook'u (`PostToolBatch`, `Stop`) |
| `uzun_gorev/section.py` | Tek bölümü çalıştırır ve izler |
| `uzun_gorev/runner.py` | Service döngüsü, bölüm sonrası karar, bekleme, worktree |
| `uzun_gorev/report.py` | Modelsiz kısa rapor |
| `uzun_gorev/cli.py`, `uzun_gorev/uzun-gorev` | Komutlar ve çalıştırılabilir giriş |
| `uzun_gorev/uzun-gorev.service.in` | Service şablonu |
| `uzun_gorev/tests/` | Birim testleri ve `fake_claude.py` |
| `scripts/install_uzun_gorev.sh` | İsteğe bağlı kurulum ve `--check` |
| `skills/uzun-gorev/SKILL.md` | Desktop'taki arayüz |
| `runbooks/guvenlik-testi.md` | Örnek runbook |
| `docs/uzun_gorev.md` | Kullanım dokümanı |
| `hooks/context-pressure.sh`, `hooks/handoff-load.sh`, `hooks/session-end-mark.sh`, `hooks/rule-watch.py`, `scripts/term_profile.py` | Bölümleri atlar |
| `install.sh`, `scripts/verify.sh`, `scripts/install_hooks.sh`, `README.md` | Bağlantılar ve test sayıları |

---

### Task 1: İş listesi

**Files:**
- Create: `uzun_gorev/__init__.py` (boş), `uzun_gorev/worklist.py`
- Test: `uzun_gorev/tests/__init__.py` (boş), `uzun_gorev/tests/test_worklist.py`

**Interfaces:**
- Produces:
  - `Row(line: int, mark: str, key: str, text: str)` (frozen dataclass). `mark`: `" "`, `"x"`, `"-"`, `"?"`, `"!"`. `key`: baştaki numara (`"3"`, `"3.1"`), numara yoksa metnin ` → ` ve ` (` öncesi kısmı.
  - `parse(text: str) -> list[Row]`
  - `counts(text: str) -> dict[str, int]` (beş işaretin hepsi, yoksa 0)
  - `number_rows(text: str) -> str`
  - `closed_between(before: str, after: str) -> int`
  - `restore_lost(before: str, after: str) -> tuple[str, list[str]]`
  - `findings_path(row: Row) -> Optional[str]`
  - `reopen_without_findings(text: str, folder: str) -> tuple[str, list[str]]`
  - `answer(text: str, key: str, decision: str) -> str` (satır yoksa veya `[?]` değilse `ValueError`)

- [ ] **Step 1: Testleri yaz**

```python
LIST = "# İş listesi\n\n- [ ] 1. A → bulgular/01.md\n- [ ] 2. B → bulgular/02.md\n- [ ] 3. C → bulgular/03.md\n"

def test_counts_all_marks(self):
    text = "- [ ] 1. a\n- [x] 2. b\n- [-] 3. c\n- [?] 4. d\n- [!] 5. e\nmetin [ ] değil\n"
    self.assertEqual(counts(text), {" ": 1, "x": 1, "-": 1, "?": 1, "!": 1})

def test_edited_row_is_not_restored_twice(self):
    after = LIST.replace("bulgular/02.md", "bulgular/02.md (yarım: iki dosya okundu)")
    self.assertEqual(restore_lost(LIST, after), (after, []))

def test_lost_row_comes_back_open(self):
    before = LIST.replace("- [ ] 2.", "- [x] 2.")
    after = before.replace("- [x] 2. B → bulgular/02.md\n", "")
    text, lost = restore_lost(before, after)
    self.assertEqual(lost, ["2. B → bulgular/02.md"])
    self.assertEqual(counts(text)[" "], 3)

def test_star_bullets_and_emptied_list_keep_open_jobs(self):
    self.assertEqual(counts("  * [ ] 1. a\n")[" "], 1)
    text, lost = restore_lost(LIST, "")
    self.assertEqual((counts(text)[" "], len(lost)), (3, 3))

def test_number_rows_keeps_numbers_and_fills_the_rest(self):
    self.assertEqual(number_rows("- [ ] 2. a\n- [ ] b\n  - [ ] c\n"), "- [ ] 2. a\n- [ ] 3. b\n  - [ ] 3.1. c\n")

def test_closed_between_counts_sub_rows_added_and_closed(self):
    after = LIST.replace("- [ ] 1.", "- [x] 1.") + "  - [x] 3.1. alt → bulgular/031.md\n"
    self.assertEqual(closed_between(LIST, after), 2)
    self.assertEqual(closed_between(LIST, LIST.replace("- [ ] 1.", "- [?] 1.")), 1)

def test_closed_row_without_findings_is_opened(self):
    # folder holds a non-empty bulgular/01.md and an empty bulgular/02.md
    text = LIST.replace("[ ] 1.", "[x] 1.").replace("[ ] 2.", "[!] 2.")
    out, opened = reopen_without_findings(text, self.folder)
    self.assertEqual([r.mark for r in parse(out)], ["x", " ", " "])
    self.assertEqual(opened, ["2. B → bulgular/02.md"])

def test_findings_path_stays_inside_the_folder(self):
    self.assertIsNone(findings_path(parse("- [x] 1. a → bulgular/../../x.md\n")[0]))

def test_answer_opens_the_row_and_adds_the_decision(self):
    text = answer("- [?] 4. Push edilsin mi?\n", "4", "Evet, main'e")
    self.assertEqual(text, "- [ ] 4. Push edilsin mi? Karar: Evet, main'e\n")
    with self.assertRaises(ValueError):
        answer(LIST, "1", "x")
```

- [ ] **Step 2: Testlerin fail ettiğini gör.** Run: `python3 -m unittest uzun_gorev.tests.test_worklist`. Expected: `ModuleNotFoundError: uzun_gorev.worklist`.
- [ ] **Step 3: `worklist.py` dosyasını yaz.** Satır kalıbı: `^\s*[-*] \[( |x|X|-|\?|!)\] (.*)$` (`X` → `x`). `restore_lost` kayıp satırı dosyanın sonuna `- [ ] <metin>` olarak ekler. `answer` içindeki kararın satır sonlarını boşluğa çevirir.
- [ ] **Step 4: Testler geçer.** Run: aynı komut. Expected: `OK`.
- [ ] **Step 5: Commit.** `git commit -m "uzun-gorev: work list parser and repairs"`

### Task 2: Görev klasörü, durum ve kuyruk

**Files:**
- Create: `uzun_gorev/task.py`
- Test: `uzun_gorev/tests/test_task.py`

**Interfaces:**
- Consumes: `worklist.number_rows`, `worklist.parse`
- Produces:
  - `root() -> str`: `UZUN_GOREV_HOME` veya `~/uzun-gorev`
  - `slug(name: str) -> str`: küçük harf ASCII, `-` ile, en çok 40 karakter
  - `STATES = ("kuyrukta", "calisiyor", "limit-bekliyor", "haftalik-limit", "karar-bekliyor", "duraklatildi", "durdu", "iptal", "bitti")`
  - `class TaskError(Exception)`
  - `Task(folder: str)`: `.name`, `.settings: dict`, `.path(*parts) -> str`, `.state() -> dict`, `.update(**fields) -> dict` (atomik: geçici dosya ve `os.replace`), `.log(message: str)`, `.list_text() -> str`, `.write_list(text)`, `.approvals() -> str` (`## Önceden onaylananlar` ve `## Kararlar` bölümlerinin metni)
  - `Task.add_request(kind: str, text: str) -> str`, `Task.pending_requests() -> list[tuple[str, str]]`, `Task.take_requests() -> list[tuple[str, str]]` (her dosyayı önce `.iletildi` adına taşır). `kind`: `mesaj`, `dur`, `dur-2`, `dur-limit`, `not-haftalik`, `duraklat`, `duraklat-hemen`, `iptal`. Son ikisi bölüme iletilmez, yürütücü süreci keser
  - `submit(folder: str) -> Task`, `all_tasks() -> list[Task]`, `find(name: Optional[str]) -> Task`, `next_queued() -> Optional[Task]` (en eski `queued_at`)
  - Front matter ayarları ve varsayılanları: `ad` (zorunlu), `klasor` (zorunlu), `organizasyon` (zorunlu), `worktree: hayir`, `mcp: hayir`, `model: ""`, `haftalik-tavan: 80`, `izinler: ""` (virgülle ayrılmış `--allowedTools` kalıpları)

- [ ] **Step 1: Testleri yaz** (her test geçici `UZUN_GOREV_HOME` kullanır, `make_task(**front)` yardımcısı geçerli bir klasör kurar)

```python
def test_slug_turns_turkish_names_into_ascii(self):
    self.assertEqual(slug("Güvenlik Testi: IŞIK/şube"), "guvenlik-testi-isik-sube")

def test_submit_queues_numbers_rows_and_closes_the_folder_to_others(self):
    task = submit(self.make_task(rows="- [ ] a\n"))
    self.assertEqual(task.state()["durum"], "kuyrukta")
    self.assertIn("- [ ] 1. a", task.list_text())
    self.assertEqual(os.stat(task.folder).st_mode & 0o777, 0o700)

def test_submit_refuses(self):
    for change, word in (({"klasor": "/yok/boyle"}, "klasör"), ({"haftalik-tavan": "96"}, "95"),
                         ({"organizasyon": ""}, "organizasyon"), ({"rows": "metin\n"}, "iş")):
        with self.subTest(change), self.assertRaisesRegex(TaskError, word):
            submit(self.make_task(**change))

def test_submit_twice_is_refused(self):
    folder = self.make_task(); submit(folder)
    with self.assertRaisesRegex(TaskError, "zaten"):
        submit(folder)

def test_requests_are_taken_once_in_order(self):
    task.add_request("mesaj", "bir"); task.add_request("dur", "iki")
    self.assertEqual([t for _, t in task.take_requests()], ["bir", "iki"])
    self.assertEqual(task.take_requests(), [])

def test_find_needs_a_name_only_when_two_tasks_are_active(self):
    # one active + one "bitti": find(None) gives the active one. Two active: TaskError names both.

def test_broken_state_file_is_reported_not_overwritten(self):
    # durum.json = "{": state() raises TaskError with the path, the file keeps its bytes

def test_approvals_hold_the_full_text(self):
    # gorev.md with both sections: approvals() contains every line of both and no other section
```

- [ ] **Step 2: Testlerin fail ettiğini gör.** Run: `python3 -m unittest uzun_gorev.tests.test_task`. Expected: import hatası.
- [ ] **Step 3: `task.py` dosyasını yaz.** `submit` klasörün `root()` altında olmasını ister ve `bulgular/`, `notlar/`, `istekler/` klasörlerini açar. İstek dosyasının adı `<epoch ns>-<kind>.txt`. Türkçe harfler `slug` içinde elle çevrilir (`ı İ ş ğ ü ö ç`), kalanı `unicodedata` NFKD ile.
- [ ] **Step 4: Testler geçer.** Expected: `OK`.
- [ ] **Step 5: Commit.** `git commit -m "uzun-gorev: task folder, state and queue"`

### Task 3: Limitler ve olay akışı

**Files:**
- Create: `uzun_gorev/limits.py`, `uzun_gorev/stream.py`
- Test: `uzun_gorev/tests/test_limits.py`, `uzun_gorev/tests/test_stream.py`

**Interfaces:**
- Produces:
  - `Reading(at: float, five_hour: Optional[int], weekly: Optional[int], five_reset: Optional[float], weekly_reset: Optional[float], overage: bool, source: str)`
  - `parse_usage(text: str, now: float) -> Optional[Reading]`, `from_event(info: dict, now: float) -> Reading`, `newest(a, b) -> Optional[Reading]` (yeni okumada olmayan reset saati eskisinden alınır)
  - `usage_command(claude: str) -> list[str]`, `read_usage(claude: str, now: float) -> Optional[Reading]` (timeout 60 sn, her hata `None`)
  - `decide(r: Optional[Reading], weekly_cap: int) -> str`: sırayla `"overage"`, `"weekly"`, `"five_hour"`, `"weekly_note"`, `"ok"`. `None` → `"ok"`
  - `poll_interval(r: Optional[Reading]) -> int`: 600 veya 120
  - `StreamState(window: int = 1_000_000)`: `.context: int`, `.calls: int`, `.last_activity: float`, `.result: Optional[dict]`, `.reading: Optional[Reading]`, `.overage: bool`, `.denials: list`, `.feed(line: str, now: float) -> list[str]` (`olaylar.log` satırları)

- [ ] **Step 1: Testleri yaz**

```python
USAGE = ("You are currently using your subscription to power your Claude Code usage\n\n"
         "Current session: 44% used · 4h 36m of 5h · resets Dec 25, 10am (UTC)\n"
         "Current week (all models): 12% used · day 3 of 7 · resets Dec 29, 1pm (UTC)\n")
NOW = 1798191665.0  # 2026-12-25 09:41 UTC

def test_usage_text(self):
    r = parse_usage(USAGE, NOW)
    self.assertEqual((r.five_hour, r.weekly, r.overage), (44, 12, False))
    self.assertEqual((r.five_reset, r.weekly_reset), (1798192800.0, 1798549200.0))

def test_reset_with_minutes_and_over_new_year(self):
    text = USAGE.replace("Dec 25, 10am", "Jan 1, 12:30am")
    self.assertEqual(parse_usage(text, 1798747200.0).five_reset, 1798763400.0)

def test_overage_text(self):
    self.assertTrue(parse_usage(USAGE.replace("your subscription", "your overages"), NOW).overage)

def test_unknown_usage_text_is_no_reading(self):
    for text in ("", "Session: 44 percent", "error: not logged in"):
        self.assertIsNone(parse_usage(text, NOW))

def test_event(self):
    info = {"isUsingOverage": False, "unifiedWindows": {"five_hour": {"utilization": 0.44, "resetsAt": 5},
            "seven_day": {"utilization": 0.12, "resetsAt": 9}}}
    self.assertEqual(from_event(info, NOW), Reading(NOW, 44, 12, 5, 9, False, "event"))

def test_decide(self):
    cases = [((95, 10), "five_hour"), ((94, 10), "ok"), ((10, 75), "weekly_note"), ((95, 75), "five_hour"),
             ((95, 80), "weekly"), ((None, 80), "weekly")]
    # each case with weekly_cap=80. One more: overage=True wins over every value.

def test_poll_interval(self):  # 75 → 600, 76 → 120, None → 600

# test_stream.py
def test_context_is_the_sum_of_the_main_thread(self):
    s.feed(assistant(input=2, create=1000, read=50000), 1.0)
    s.feed(assistant(input=2, create=9, read=900000, parent="toolu_1"), 2.0)
    self.assertEqual((s.context, s.calls), (51002, 1))

def test_heartbeat_is_no_activity(self):
    s.feed(assistant(), 10.0); s.feed('{"type":"tool_progress","heartbeat":true}', 99.0)
    self.assertEqual(s.last_activity, 10.0)

def test_result_overage_and_bad_lines(self):
    # a broken line gives one log line and no exception. A result event sets .result and .denials.
    # rate_limit_event with isUsingOverage true sets .overage and .reading.

def test_log_lines_hold_no_command_output(self):
    # a tool_result with "SECRET" gives no log line. A Bash tool_use logs its description, not its command.
```

- [ ] **Step 2: Testlerin fail ettiğini gör.** Run: `python3 -m unittest uzun_gorev.tests.test_limits uzun_gorev.tests.test_stream`.
- [ ] **Step 3: İki dosyayı yaz.** `usage_command`: `[claude, "-p", "/usage", "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence"]`. Reset kalıbı: `resets (\w{3}) (\d+), (\d+)(?::(\d+))?(am|pm) \(UTC\)`. Yıl yazmıyor: `now`'dan 1 günden fazla geride kalan tarih sonraki yıla geçer. Başka saat dilimi yazıyorsa reset `None` olur. `stream.py` `modelUsage` içinde `contextWindow` görürse `window` değerini günceller.
- [ ] **Step 4: Testler geçer.** Expected: `OK`.
- [ ] **Step 5: Canlı kontrol.** Run (Platform'da, repo kökünde): `python3 -c "import time;from uzun_gorev.limits import *;import os;print(read_usage(os.path.expanduser('~/.local/bin/claude'),time.time()))"`. Expected: dolu bir `Reading`, `source='usage'`.
- [ ] **Step 6: Commit.** `git commit -m "uzun-gorev: limit readings and event stream"`

### Task 4: Bölüm metinleri ve bölüm hook'u

**Files:**
- Create: `uzun_gorev/prompts.py`, `uzun_gorev/section_hook.py`
- Test: `uzun_gorev/tests/test_prompts.py`, `uzun_gorev/tests/test_section_hook.py`

**Interfaces:**
- Consumes: `Task`, `worklist.counts`
- Produces:
  - `HEADINGS: tuple[str, ...]`: `hooks/context-pressure.sh` içindeki `DETAIL_HEADINGS` ile aynı sekiz satır
  - `note_paths(task, n: int) -> tuple[str, str, str]`: `notlar/bolum-N-devir.md`, `-detay.md`, `-dokum.md`
  - `first_message(task, n: int, reopened: list[str]) -> str`, `stop_request(task, n: int, kind: str) -> str` (`dur`, `dur-2`, `dur-limit`, `not-haftalik`, `duraklat`), `report_message(task, n: int) -> str`
  - Hook ortamı: `UZUN_GOREV=1`, `UZUN_GOREV_KLASOR`, `UZUN_GOREV_BOLUM`, `UZUN_GOREV_TUR` (`is` veya `rapor`)
  - `section_hook.py` stdin'den hook JSON'u okur, stdout'a yanıt JSON'u yazar, her durumda 0 döner. Hatayı `olaylar.log` dosyasına yazar.

İlk mesajın metni denemedeki metindir (`.claude/uzun-gorev-deneme-2026-12-25/yurutucu.py`, `prompt()`), şu farklarla: ilk satır `[uzun-gorev bölüm N]`, spec'teki 6. kural eklenir, satır numarasının değişmeyeceği yazılır, notlar "not yazabilmiş son bölüm" kuralıyla seçilir.

- [ ] **Step 1: Testleri yaz**

```python
def test_first_message_carries_marker_approvals_and_paths(self):
    text = first_message(task, 1, [])
    self.assertTrue(text.startswith("[uzun-gorev bölüm 1]\n"))
    for part in ("- git push yalnız uzun-gorev/deneme branch'ine", task.path("gorev.md"), task.path("liste.md")):
        self.assertIn(part, text)

def test_notes_come_from_the_last_section_that_wrote_them(self):
    # section 1 has both notes, section 2 only a dump: message 3 names 1-devir, 1-detay and 2-dokum

def test_reopened_rows_are_named(self):  # reopened=["2. B"] → "2. B" and "bulgu dosyası" in the text

def test_stop_requests(self):
    # "dur" says: finish only the first open row. "dur-2" and "dur-limit" say: leave the work half done.
    # "not-haftalik" says: write both notes and go on. Each one but "not-haftalik" ends with "Dur."
    # each one holds both note paths and the eight headings

def test_headings_match_the_handoff_hook(self):
    # read DETAIL_HEADINGS out of hooks/context-pressure.sh and compare

# test_section_hook.py runs the script as a process with a JSON payload
def test_post_tool_batch_delivers_once(self):
    # additionalContext holds both pending texts, the second call prints nothing

def test_subagent_batch_is_skipped(self):  # agent_id set: no output, the request stays pending

def test_stop_with_open_rows_goes_back(self):
    self.assertEqual(out["decision"], "block"); self.assertIn("2 açık iş", out["reason"])

def test_stop_after_a_request_checks_the_notes_once(self):
    # missing detail heading: blocked and named. The second Stop passes.

def test_stop_is_not_blocked_forever(self):
    # open rows and no request: the 4th Stop of one section passes (the runner counts the section)

def test_report_section_needs_a_new_report(self):
    # UZUN_GOREV_TUR=rapor and rapor.md older than the section start: blocked once

def test_broken_input_never_fails(self):  # stdin "x": exit 0, no output, one log line
```

- [ ] **Step 2: Testlerin fail ettiğini gör.** Run: `python3 -m unittest uzun_gorev.tests.test_prompts uzun_gorev.tests.test_section_hook`.
- [ ] **Step 3: İki dosyayı yaz.** Hook sayaçları `istekler/bolum-N-stop` dosyasındadır. Rapor metni spec'in "Sabah raporu" bölümündeki altı başlığı sırayla ister ve yüzeysel kalan işlerin adıyla yazılmasını söyler.
- [ ] **Step 4: Testler geçer.** Expected: `OK`.
- [ ] **Step 5: Commit.** `git commit -m "uzun-gorev: section messages and section hook"`

### Task 5: Tek bölümü çalıştırmak

**Files:**
- Create: `uzun_gorev/section.py`, `uzun_gorev/tests/fake_claude.py`
- Test: `uzun_gorev/tests/test_section.py`

**Interfaces:**
- Consumes: `Task`, `StreamState`, `limits.*`, `prompts.*`
- Produces:
  - `Config` (frozen dataclass): `claude: str`, `silence_s: float = 2700`, `poll_s: Optional[float] = None` (testte limit okuma aralığını ezer), `kill_wait_s: float = 30`, `now: Callable = time.time`, `sleep: Callable = time.sleep`, `read_usage: Callable = limits.read_usage`
  - `thresholds(window: int) -> tuple[int, int, int]`
  - `SectionEnd(cause: str, is_error: bool, result: Optional[dict], reading: Optional[Reading], context: int, session: str)`. `cause`: `"kendi"`, `"baglam"`, `"baglam-kesildi"`, `"limit-5"`, `"limit-hafta"`, `"ek-kullanim"`, `"kullanici"`, `"sessizlik"`
  - `build_command(task, session: str, message: str, cfg) -> list[str]`, `run_section(task, n: int, kind: str, message: str, cfg: Config) -> SectionEnd`

- [ ] **Step 1: `fake_claude.py` yaz.** `FAKE_CLAUDE_SCRIPT` ortam değişkenindeki JSON dosyasını okur. Adımlar: `{"emit": {...}}`, `{"sleep": s}`, `{"write": [yol, metin]}`, `{"batch": true}` (`--settings` içindeki `PostToolBatch` hook'unu çalıştırır ve çıktısını `FAKE_CLAUDE_LOG` dosyasına yazar), `{"exit": kod}`. Argümanlarını ve stdin'in kapalı olduğunu da log'a yazar. SIGINT gelince denemedeki `result` olayını basar (`is_error: true`, `terminal_reason: aborted_streaming`) ve 0 ile çıkar. `auth status` ve `/usage` çağrılarına ortamdan verilen metni basar.
- [ ] **Step 2: Testleri yaz**

```python
def test_thresholds(self):
    self.assertEqual(thresholds(1_000_000), (300_000, 400_000, 450_000))
    self.assertEqual(thresholds(200_000), (120_000, 150_000, 170_000))

def test_command(self):
    # --session-id, --output-format stream-json, --verbose, --permission-mode auto, --permission-prompts none,
    # --add-dir <task folder>. --strict-mcp-config only with mcp: hayir. --allowedTools only with izinler.
    # --model only when set. "bypassPermissions" in no argument. The --settings hooks call this package's hook.

def test_context_requests_go_out_once_each(self):
    # contexts 299K, 301K, 350K, 401K: exactly one "dur" and one "dur-2". cause == "baglam"

def test_kill_at_the_top(self):  # context 451K: SIGINT, cause == "baglam-kesildi", is_error True

def test_five_hour_limit_asks_and_does_not_wait_for_the_work(self):  # one "dur-limit", cause == "limit-5"

def test_weekly_note_then_cap(self):  # 75 → "not-haftalik" once, 80 → "dur-limit", cause == "limit-hafta"

def test_overage_kills_at_once(self):  # no request file is written, cause == "ek-kullanim"

def test_user_requests(self):  # "duraklat" pending: the section ends itself. "duraklat-hemen" or "iptal": SIGINT. cause == "kullanici" for all

def test_silence_with_heartbeats_is_cut(self):  # silence_s=0.5 and tool_progress every 0.1 s: cause == "sessizlik"

def test_a_process_that_ignores_sigint_is_killed(self):  # kill_wait_s=0.5: SIGKILL, is_error True

def test_no_result_event_is_an_error(self):  # exit 0 without a result: is_error True

def test_the_dump_is_written_for_a_cut_section(self):  # notlar/bolum-1-dokum.md exists after a kill
```

- [ ] **Step 3: Testlerin fail ettiğini gör.** Run: `python3 -m unittest uzun_gorev.tests.test_section`.
- [ ] **Step 4: `section.py` dosyasını yaz.** Stdout ayrı bir thread'de okunur ve kuyruğa konur. Ana döngü en çok 1 saniye bekler. Böylece sessizlik ve limit denetimi olay gelmeden de çalışır. Süreç kendi süreç grubunda başlar (`start_new_session=True`), SIGKILL gruba gider. Olay akışı diske yazılmaz, yalnız `olaylar.log`. Transcript yolu `~/.claude/projects/<cwd, harf ve rakam dışı karakterler "-">/<session>.jsonl`. Döküm `hooks/handoff-dump.py` ile üretilir. Kurulu kopyada bu dosya paketin yanındadır (Task 9). Ortama Task 4'teki dört değişken ve `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=1800000` eklenir.
- [ ] **Step 5: Testler geçer.** Expected: `OK`, toplam 20 saniyeden kısa.
- [ ] **Step 6: Commit.** `git commit -m "uzun-gorev: run and watch one section"`

### Task 6: Yürütücü döngüsü ve kısa rapor

**Files:**
- Create: `uzun_gorev/runner.py`, `uzun_gorev/report.py`
- Test: `uzun_gorev/tests/test_runner.py`, `uzun_gorev/tests/test_report.py`

**Interfaces:**
- Consumes: `run_section`, `SectionEnd`, `Task`, `worklist.*`, `limits.decide`
- Produces:
  - `after_section(task, end: SectionEnd, open_jobs: int, closed: int) -> str`: sonraki eylem. `"yeni"`, `"rapor"`, `"bekle-5"`, `"hata"` veya bir durum adı (`"durdu"`, `"duraklatildi"`, `"iptal"`, `"haftalik-limit"`)
  - `retry_delay(failures: int) -> int`: 60, 300, 900, 1800, 1800...
  - `prepare_worktree(task) -> str`: çalışma klasörü. `worktree: evet` ise `<görev>/calisma`, branch `uzun-gorev/<slug>`
  - `org_id(claude: str) -> Optional[str]`: `claude auth status` çıktısındaki `orgId`
  - `class Runner(cfg: Config)`: `.run_task(task) -> str` (son durum), `.run_forever()`
  - `short_report(task, now: float) -> str`

- [ ] **Step 1: Testleri yaz** (sahte saat: `sleep` saati ileri alır, `run_section` yerine hazır `SectionEnd` listesi)

```python
def test_after_section_first_match_wins(self):
    # rows of the spec table in order, one case each. "kullanici"+iptal → "iptal", "kullanici" → "duraklatildi",
    # "ek-kullanim" → "durdu", is_error with cause "kendi" or "sessizlik" → "hata", open 0 → "rapor",
    # "limit-hafta" → "haftalik-limit", "limit-5" → "bekle-5", second section without progress → "durdu", else "yeni"

def test_only_full_sections_count_for_progress(self):
    # two sections with cause "limit-5" and closed=0 do not stop the task. Two with "baglam" and closed=0 do.

def test_waiting_for_the_five_hour_reset(self):
    # five_reset = now+3600: state "limit-bekliyor", the next section starts at reset+120

def test_waiting_ends_early_when_the_limit_drops(self):
    # five_reset = now+4h, the reading at +30 min says 3%: the next section starts at +30 min

def test_reset_time_unknown(self):  # five_reset None: a new reading each 30 min, no section before it is below 95

def test_errors_back_off_and_stop_after_six_hours(self):
    # delays 60, 300, 900, 1800, 1800... One good section resets the count. State "durdu" with the reason.

def test_restart_continues_a_running_task(self):
    # durum.json says "calisiyor", section 3: a new Runner starts section 4 of the same task first

def test_wrong_org_stops_before_a_section(self):  # orgId differs: "durdu", no section started

def test_low_disk_stops_before_a_section(self):  # shutil.disk_usage free < 2 GB

def test_list_repairs_run_after_each_section(self):  # a lost row and a row without findings: both named in message 2

def test_worktree_branch_and_second_call(self):
    # a real git repo: branch uzun-gorev/deneme from HEAD, the user's checkout unchanged. The second call reuses it.

def test_end_states(self):  # after the report section: "[?]" left → "karar-bekliyor", else "bitti"

def test_report_waits_for_the_limit_and_is_not_overwritten(self):
    # weekly cap reached: short report stays. After a full report the runner does not write rapor.md again.

def test_new_version_ends_the_loop_between_sections(self):  # Runner.version_changed() True: run_forever returns

# test_report.py
def test_short_report(self):
    # "14 işin 11'i bitti, 2'si karar bekliyor, 1'i yapılamadı.", then the numbered decisions with their keys,
    # links to findings, denied calls under "Yapılamayanlar", sections, duration and limit change
    # times in Turkey time with "TR"

def test_suffixes(self):  # 1'i 2'si 3'ü 4'ü 5'i 6'sı 7'si 8'i 9'u 10'u 20'si 30'u 40'ı 50'si 60'ı 70'i 80'i 90'ı 100'ü
```

- [ ] **Step 2: Testlerin fail ettiğini gör.** Run: `python3 -m unittest uzun_gorev.tests.test_runner uzun_gorev.tests.test_report`.
- [ ] **Step 3: İki dosyayı yaz.** Yürütücü kuyruğa 5 saniyede bir bakar. Bekleme sırasında `duraklat` ve `iptal` isteklerine de 5 saniyede bir bakar. `run_forever` başında `fcntl` ile tek kopya kilidi alır (`root()/.kilit`). `version_changed` paketin gerçek yolunu `~/.local/share/uzun-gorev/current` hedefiyle karşılaştırır.
- [ ] **Step 4: Testler geçer.** Expected: `OK`.
- [ ] **Step 5: Commit.** `git commit -m "uzun-gorev: runner loop and short report"`

### Task 7: Komutlar

**Files:**
- Create: `uzun_gorev/cli.py`, `uzun_gorev/uzun-gorev` (çalıştırılabilir, `cli.main` çağırır)
- Test: `uzun_gorev/tests/test_cli.py`

**Interfaces:**
- Consumes: `task.*`, `worklist.answer`, `report.short_report`, `runner.Runner`
- Produces: `main(argv: list[str]) -> int`. Komutlar: `baslat`, `durum`, `izle`, `mesaj`, `cevap`, `duraklat`, `surdur`, `iptal`, `rapor`, `surum` ve service için `yurut`. Çıkış kodu: 0 oldu, 1 yapılamadı (`HATA: <neden>` stderr'de), 2 yanlış kullanım. `durum --json` ve `rapor --goruldu` skill içindir.

- [ ] **Step 1: Testleri yaz**

```python
def test_start_and_status(self):
    self.assertEqual(run("baslat", folder), 0)
    self.assertRegex(out("durum"), r"kuyrukta.*0/3 iş")

def test_status_warns_when_the_service_is_not_running(self):  # lock free and a queued task: "yürütücü çalışmıyor"

def test_message_from_stdin_is_kept_byte_for_byte(self):
    text = "tek ' çift \" dolar $HOME `x`\nikinci satır ğüşıöç"
    run("mesaj", "-", stdin=text)
    self.assertEqual(task.pending_requests()[0][1], text)

def test_message_is_no_approval(self):  # the stored text is delivered under "bilgi, onay değildir"

def test_answer_updates_list_and_task_file_and_queues(self):
    # state "karar-bekliyor": after `cevap 4 "Evet"` row 4 is open, gorev.md "## Kararlar" holds the decision
    # with the question and the time, the state is "kuyrukta"

def test_answer_of_a_wrong_number(self):  # exit 1, "4 numaralı bekleyen karar yok"

def test_pause_now_and_later(self):  # `duraklat` writes the request "duraklat", `--hemen` writes "duraklat-hemen"

def test_resume_only_stopped_tasks(self):  # durdu, duraklatildi, haftalik-limit, karar-bekliyor → kuyrukta. bitti → exit 1

def test_resume_with_a_new_weekly_cap(self):  # `surdur --tavan 90` changes the setting. 96 → exit 1

def test_watch_tail(self):  # `izle --son 30dk` prints only newer lines and exits

def test_two_tasks_need_a_name(self):  # exit 1 and both names in the message
```

- [ ] **Step 2: Testlerin fail ettiğini gör.** Run: `python3 -m unittest uzun_gorev.tests.test_cli`.
- [ ] **Step 3: `cli.py` dosyasını yaz.** `argparse` ile. `mesaj` ve `cevap` metni `-` ise stdin'den okur. `izle` dosya sonunu izler, Ctrl-C ile 0 döner.
- [ ] **Step 4: Testler geçer.** Expected: `OK`.
- [ ] **Step 5: Uçtan uca test.** `test_cli.py` içine `test_end_to_end_with_fake_claude` ekle: `yurut` ayrı süreçte, üç bölümlük sahte senaryo (300K isteği, SIGINT, bitiş) ve rapor bölümü. Beklenen: durum `bitti`, `rapor.md` rapor bölümünün metni, `durum.json` içinde 4 bölüm.
- [ ] **Step 6: Commit.** `git commit -m "uzun-gorev: command line"`

### Task 8: Mevcut hook'lar ve terim profili

**Files:**
- Modify: `hooks/context-pressure.sh`, `hooks/handoff-load.sh`, `hooks/session-end-mark.sh` (`set` satırlarından sonra, stdin okunmadan önce), `hooks/rule-watch.py` (`main`, `--report` kolundan sonra), `scripts/term_profile.py` (`clean_text`), `scripts/install_hooks.sh` (`EXPECT_A`, `EXPECT_A_FALLBACK`, `EXPECT_RW`)
- Test: `hooks/tests/run-tests.sh`, `hooks/tests/run-rw-tests.py`, `scripts/tests/test_term_profile.py`
- Docs: `docs/handoff_and_limit_hooks.md`, `docs/rule_watch.md`

- [ ] **Step 1: Testleri yaz.** Her hook için aynı girdi iki kez verilir. `UZUN_GOREV=1` ile: çıkış 0, çıktı yok, state klasöründe yeni dosya yok. Değişken yokken veya `UZUN_GOREV=0` iken: bugünkü davranış (300K notu, not yükleme, ended satırı, biçim kaydı). Terim profili: ilk satırı `[uzun-gorev bölüm 3]` olan mesaj için `clean_text` `None` döner, aynı metin işaretsiz döner.
- [ ] **Step 2: Testlerin fail ettiğini gör.** Run: `scripts/verify.sh`. Expected: `hooks-A`, `hooks-RW` ve `scripts` FAILED.
- [ ] **Step 3: Değişiklikleri yap.** Bash hook'larında: `[ "${UZUN_GOREV-}" = "1" ] && exit 0`. `rule-watch.py`: `os.environ.get("UZUN_GOREV") == "1"` ise 0 döner. `EXPECT_` sayılarını güncelle.
- [ ] **Step 4: `scripts/verify.sh` geçer.** Expected: `verify: 12 ok, 0 failed, 0 skipped`.
- [ ] **Step 5: Commit, push ve kurulum.** `git commit -m "hooks: stay out of the sections of a long task"`. Sonra Mac'te ve Platform'da `./install.sh` ve `./install.sh --check`. Expected: çıkış 0.

### Task 9: Kurulum ve doğrulama

**Files:**
- Create: `uzun_gorev/uzun-gorev.service.in`, `scripts/install_uzun_gorev.sh`, `scripts/tests/test_install_uzun_gorev.py`
- Modify: `install.sh` (`--uzun-gorev` ve `--check` satırı, başlıktaki açıklama), `scripts/verify.sh` (`unittest_suite uzun-gorev`), `README.md`

**Interfaces:**
- Produces: `scripts/install_uzun_gorev.sh [--check] [--no-service]`. Yerler: paket `~/.local/share/uzun-gorev/<sürüm>/uzun_gorev/`, yanında `handoff-dump.py`. `current` bağı ve `~/.local/bin/uzun-gorev` bağı. Sürüm: paket dosyalarının ve `hooks/handoff-dump.py` dosyasının birleşik SHA-256 değerinin ilk 12 hanesi.

Service şablonu:

```ini
[Unit]
Description=uzun-gorev runner
After=network-online.target
Wants=network-online.target

[Service]
User=@USER@
WorkingDirectory=@HOME@
Environment=PATH=@HOME@/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin
Environment=LANG=C.UTF-8
ExecStart=/usr/bin/python3 @HOME@/.local/share/uzun-gorev/current/uzun_gorev/uzun-gorev yurut
Restart=always
RestartSec=5
KillSignal=SIGTERM
TimeoutStopSec=60
MemoryMax=40%
OOMPolicy=continue

[Install]
WantedBy=multi-user.target
```

- [ ] **Step 1: Testleri yaz** (geçici HOME, `--no-service`): kurulum paketi, iki bağı ve sürüm klasörünü kurar. İkinci kurulum "değişmedi" der. Bir dosya değişince yeni sürüm klasörü açılır ve `current` ona geçer. `--check` kurulu değilse "kurulu değil" yazar ve 0 döner, sürüm farklıysa 1 döner. Linux olmayan sistemde açık bir mesajla 1 döner. Şablonda `@` kalmaz. `systemd-analyze verify` varsa service dosyasını kabul eder.
- [ ] **Step 2: Testlerin fail ettiğini gör.** Run: `python3 -m unittest discover -s scripts/tests -p 'test_install_uzun_gorev.py'`.
- [ ] **Step 3: Script'i ve şablonu yaz.** Service adımı: şablonu doldur, kurulu dosyayla aynıysa dokunma. Farklıysa `sudo` gerektiğini söyle, terminal varsa sor, yoksa komutları yazdır. SIGTERM gelince yürütücü süreci SIGINT ile keser ve durumu `calisiyor` bırakır (Task 6'daki yeniden başlama yolu). Bu davranışın testini `test_runner.py` içine ekle: `test_sigterm_leaves_the_task_resumable`. Çalışan bölümün sürümünü bozmamak için en son 3 sürüm klasörü tutulur.
- [ ] **Step 4: `scripts/verify.sh` geçer.** Expected: `verify: 13 ok, 0 failed, 0 skipped`.
- [ ] **Step 5: Commit.** `git commit -m "uzun-gorev: optional install as a system service"`

### Task 10: Skill, runbook ve doküman

**Files:**
- Create: `skills/uzun-gorev/SKILL.md`, `runbooks/guvenlik-testi.md`, `docs/uzun_gorev.md`, `local.example/uzun-gorev.md`
- Modify: `install.sh` (`ALL_SKILLS`), `README.md`, `scripts/tests/test_skills.py`

- [ ] **Step 1: Testleri yaz.** `test_skills.py`: SKILL.md içindeki her `uzun-gorev <komut>` gerçek bir komuttur (`cli.py` ayrıştırıcısından alınır). `runbooks/*.md` dosyalarında front matter, `## Sorular`, `## Sınırlar` ve `## İş listesi` vardır, iş listesi `worklist.parse` ile okunur ve kişisel bilgi içermez (IP kalıbı, `/home/`, `/Users/`).
- [ ] **Step 2: Testlerin fail ettiğini gör.** Run: `cd scripts/tests && python3 -m unittest test_skills`.
- [ ] **Step 3: SKILL.md yaz** (sade-teknik-turkce Sıkı kip). İçerik, spec'teki sırayla:
  1. Ne zaman çalışır: kullanıcı "uzun görev" der, gece sürecek bir iş ister veya var olan görev için durum, mesaj, karar, duraklatma ister.
  2. Server: `local/uzun-gorev.md` dosyasındaki SSH hedefi. Dosya yoksa kullanıcıya sor. Oturum server'daysa SSH kullanma.
  3. Başlatma: runbook ara, projeyi oku, işleri yarım bölüme sığacak boyda numaralı yaz, gece çıkacak kararları soru kartıyla baştan sor, tek ekranda özet göster (işler, sınırlar, onaylananlar, model, organizasyon, limitler, tavan, server'daki commit), kullanıcının açık onayını bekle, sonra dosyaları yaz ve `baslat` çalıştır.
  4. Başlatmadan önce iki kontrol: klasör server'da var mı, commit ve commit edilmemiş değişiklik farkı.
  5. Onay kuralı: `gorev.md` içine yalnız kullanıcının sohbette yazdığı cümle onay olarak yazılır.
  6. Cümle ve komut tablosu: "durum ne?", "şunu da ekle", "duraklat", "devam et", kararlar için `cevap`. Metin SSH'ta `mesaj -` ile stdin'den gider.
  7. Sabah raporu: `create_scheduled_task`, `cronExpression: "30 8 * * *"`, `taskId: uzun-gorev-rapor-<ad>`. Araç hata verirse görev yine başlar. Skill bunu söyler ve Mac oturumunda yazılacak cümleyi verir. Görev kapandıysa ve rapor gösterildiyse zamanlanmış görevi sil.
  8. Biten görevi runbook yapma: `local/runbooks/`, hedef bilgisi olmadan.
- [ ] **Step 4: `docs/uzun_gorev.md`, runbook, örnek dosya ve README satırlarını yaz.** Doküman: kurulum, komutlar, durumlar tablosu, dosyalar, sorun giderme.
- [ ] **Step 5: Kontroller geçer.** Run: `python3 skills/sade-teknik-turkce/scripts/sade-lint.py skills/uzun-gorev/SKILL.md` ve `scripts/verify.sh`. Expected: 0 bulgu, `verify: 13 ok, 0 failed, 0 skipped`.
- [ ] **Step 6: Commit, push, iki makinede `./install.sh` ve `--check`.** `git commit -m "uzun-gorev: skill, runbook and docs"`

### Task 11: Kabul

Bu görev Platform'a kalıcı bir system service kurar. Başlamadan önce kullanıcıdan onay al.

- [ ] **Step 1: Kurulum.** Platform'da `./install.sh --uzun-gorev`. Expected: service `active`, `uzun-gorev surum` ile repo sürümü aynı.
- [ ] **Step 2: Kısa gerçek görev.** Denemedeki hata incelemesi, iki iş, `haftalik-tavan` o anki yüzdenin 5 puan üstü. Bak: rapor bölümü çalışıyor, `durum` ve `izle` doğru, bölüm `claude` komutunu buluyor, `reply-format.jsonl` dosyasında bölüm satırı yok.
- [ ] **Step 3: Kesintiler.** Bölüm sürerken `sudo systemctl restart uzun-gorev`. Expected: görev yeni bölümle sürer, liste sağlam. Sonra `mesaj`, `duraklat`, `surdur` ve `cevap` birer kez denenir.
- [ ] **Step 4: 300K ölçümü.** İlk 300K'lık bölümün süresini ve 5 saatlik limitteki payını ölç. Spec'teki "en çok %10-14" tahminini ölçümle değiştir.
- [ ] **Step 5: Zamanlanmış görev.** Server'daki bir Desktop oturumunda skill'in raporu kurduğunu gör. Kurulamıyorsa spec'i ve skill'i buna göre düzelt.
- [ ] **Step 6: Gerçek gece görevi.** Kullanıcı bir gece görevi seçer. Kullanıcı raporu okur ve derinliği onaylar. Sonuç spec'in "Durum" satırına yazılır.
