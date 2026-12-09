# Login taşıma: uygulama planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/oturum` paneli bir oturumu alt oturumlarıyla birlikte taşıma metnine yazar. Yeni login'de bu metni bir oturuma yapıştırmak, oturumları açar veya onlara mesaj gönderir ve rapor yazar.

**Architecture:** Mod (`hooks/register.tsx`) Desktop listesindeki `startedBy` alanından alt oturumları bulur ve `[oturum:tasima v1]` işaretli metni panoya koyar. `bin/sessions.py` her satıra transcript yolunu ekler. Yeni `skills/oturum-tasi/SKILL.md` metni yeni login'de işler: eşleşen oturuma `send_message`, eşleşmeyene `start_session`, sonunda rapor. `install.sh` skill'i her makinede bağlar.

**Tech Stack:** TypeScript/TSX mod (`claude-code` engine API), `claude plugin test`, Python 3 (yalnız standart kütüphane), `python3 -m unittest`, Markdown skill.

**Spec:** `docs/superpowers/specs/2026-12-09-login-tasima-design.md` (kullanıcı onayı 2026-12-09: "Onaylıyorum").

## Global Constraints

- Code, yorum ve isimler İngilizce. Kullanıcıya görünen metinler Türkçe ve spec'teki biçimde.
- Taşıma metninin ilk satırı tam olarak: `[oturum:tasima v1] Bu metni oturum-tasi skill'iyle işle.`
- Blok satırları ve sırası: `Oturum ismi:`, `Makine:`, `Klasör:`, `Prompt:`, varsa `Alt oturumlar:`. Her seviye iki boşluk daha girintili. En çok 3 seviye (ana blok + 2 alt seviye).
- Bloklar arasında bir boş satır olur. Metin başlığı ile ilk blok arasında da bir boş satır olur.
- Devir notu olmayan oturum: `Prompt: devir notu yok. Transcript: <yol>`. Yol yoksa `Transcript: bilinmiyor`.
- Derin oturum satırı: `yazılmayan N oturum (3 seviyeden derin)`.
- Bilinmeyen makine veya klasör: `bilinmiyor`.
- State shape etiketleri: `data` için `oturum-5`, `archived` için `oturum-archived-3`.
- Python yalnız standart kütüphane kullanır.
- Repo'ya kişisel bilgi yazılmaz: IP, kullanıcı adı, gerçek makine adı, ev klasörü yolu. Testler uydurma adlar kullanır (`mbp`, `/w/...`).
- `skills/oturum-tasi/SKILL.md` Türkçe ve sade-teknik-turkce Sıkı kipindedir. `sade-lint.py` 0 bulgu verir.
- Her commit'ten sonra push ve clone güncelleme yapılır (`local/repo-rules.md`). Komut: `git push -q origin HEAD:main`. Sonra ana checkout'ta ve `local/machines.md` makinelerinde `git pull -q`.
- Mod veya hook değişince testler geçtikten sonra üç makinede `./install.sh` çalışır. Sonra `./install.sh --check` çalışır (`local/repo-rules.md`).
- Test komutları: mod `cd local-mods/oturum && claude plugin test .`, Python `cd local-mods/oturum/bin && python3 -m unittest test_sessions`, skill `cd scripts/tests && python3 -m unittest test_skills`, hepsi `scripts/verify.sh`.
- secret-guard, Bash heredoc'unda `set(` görünce komutu engeller. Python script'ini Write ile dosyaya yaz, Bash ile yalnız çalıştır.

## Review Focus

1. Kullanıcı limit bitince açık oturumlarla çalışıyordur. Açık (canlı) satırın "Prompt'u kopyala" düğmesi de alt oturumları taşımalı. Test: Task 3, `the copy button of an open session also carries its child sessions`.
2. Metin Mac'te kopyalanır. Blok `Mac (bu makine)` yazmamalı, makinenin host adını yazmalı. Yeni login'deki skill kendi makinesini host adıyla tanır. Test: Task 2, `a block of this machine carries its host name, not "(bu makine)"`.
3. Oturumun worktree'si silinmiş. Blok var olmayan klasörü göstermemeli, ana repo klasörünü yazmalı. Test: Task 2, `a picked session in a worktree that is gone carries the main repo folder`.
4. Devir notu prompt'unda satır sonu var. Blok biçimi bozulmamalı, prompt tek satır olmalı. Test: Task 2, `a prompt with line breaks is one line in the block`.
5. Aynı metin yeni login'de ikinci kez yapıştırılır. Oturumlar artık var: skill yeni oturum açmamalı, mesaj göndermeli. Test: Task 7, kabul denemesi 4. madde (model davranışı, otomatik test yok).

## Spec'ten ayrılan noktalar

Bu noktalar spec'i 2026-12-09'da doğrulanan araç davranışına uyarlar. Kullanıcı planı onaylarken bunları da onaylar.

1. Eşleştirme makineye bakmaz. Neden: `list_sessions` ve `get_session` makine adı vermiyor (2026-12-09 doğrulandı: `cwd`, `isRemote` var, host yok). Eşleştirme başlık ve klasörle yapılır.
2. "kart bekliyor: N" sayısını dağıtıcı hesaplar: mesaj giden ana bloğun bu login'de eşleşmeyen alt blok sayısı. Ana oturumdan geri rapor beklenmez.
3. Yapıştırılan oturumun başlığı ana bloğun başlığı yapılır (`set_session_title`, `self`). Neden: Desktop başlığı ilk mesajdan üretir. Başlık değişmezse sonraki taşıma o oturumla eşleşmez.
4. Makine adı: bu makine için `sessions.py` `host` değeri, SSH makinesi için `local/machines.md` adı. SSH bağlantısı sırayla aranır: tam ad, `/` ile ayrılan ad parçası, `recentFolders`, bu makinede klasör. Neden: Desktop'taki bağlantı adları `local/machines.md` adlarından farklı olabilir (bu kullanıcıda "Ubuntu/Platform" ve "Platform").
5. Silinmiş worktree: panel, kopyalama anında `cwdExists` false ise bloğa ana repo klasörünü yazar. Skill bu makinede `test -d` ile kontrol eder. Worktree yoksa ana repo klasöründe `use_worktree: true` ile açar.
6. Tek ana blokta sıra: önce alt oturumlar ve ilk rapor, sonra ana bloğun prompt'u. Neden: devir notu prompt'u kullanıcı onayı bekletir.
7. `own_initiative` kartı `cwd` ve `host` alamaz (araç açıklaması). Kart yalnız aynı repo'daki alt oturum için önerilir. Başka repo'daki alt oturum raporda "başarısız: kart başka klasörde açılamaz" olur.
8. Alt oturumun transcript satırı panelde yoksa blok ana oturumun makinesini yazar.
9. Taşıma metninde `Klasör:` oturumun açıldığı klasördür, worktree dahil. Eski "Seçilenlerin bilgilerini kopyala" ana repo klasörünü yazıyordu.

## Dosya yapısı

| Dosya | Görev |
|---|---|
| `local-mods/oturum/bin/sessions.py` | Satıra `transcript` alanı |
| `local-mods/oturum/bin/test_sessions.py` | Transcript alanı testi |
| `local-mods/oturum/types/index.d.ts` | `OturumSession.transcript`, `OturumMachine.host`, `OturumDesktop.startedBy` |
| `local-mods/oturum/hooks/register.tsx` | `startedBy` okuma, `Row.desk`, `byDesk`, taşıma metni, iki kopyalama düğmesi, arşiv hata satırı |
| `local-mods/oturum/hooks/register.test.tsx` | Taşıma metni testleri |
| `skills/oturum-tasi/SKILL.md` (yeni) | Yeni login'de metni işleyen talimat |
| `scripts/tests/test_skills.py` (yeni) | Skill klasörü, `ALL_SKILLS` ve işaret uyumu testi |
| `install.sh` | `ALL_SKILLS` listesine `oturum-tasi` |
| `scripts/install_hooks.sh` | `EXPECT_SESSIONS_PY`, `EXPECT_MOD_OTURUM` |
| `docs/oturum_mod.md`, `local-mods/oturum/README.md`, `README.md` | Doküman |

Taşıma metni kodu `register.tsx` içinde kalır. Mod tek dosya deseniyle yazılmış. Mod motorunun ikinci bir hook modülünü göreli import ile yükleyip yüklemediği doğrulanmadı.

---

### Task 1: Transcript yolu ve tipler

**Files:**
- Modify: `local-mods/oturum/bin/sessions.py` (`collect_local`, satır 366-385 civarı)
- Modify: `local-mods/oturum/bin/test_sessions.py` (`ScanTests`)
- Modify: `local-mods/oturum/types/index.d.ts`
- Modify: `scripts/install_hooks.sh` (`EXPECT_SESSIONS_PY`)

**Interfaces:**
- Consumes: yok.
- Produces:
  - `sessions.py` satırı: `"transcript": str`, transcript dosyasının o makinedeki mutlak yolu.
  - `OturumSession.transcript?: string | null`
  - `OturumMachine.host?: string | null` (sessions.py zaten yazıyor, tipte yoktu)
  - `OturumDesktop.startedBy?: string`

- [ ] **Step 1: Testi yaz**

`local-mods/oturum/bin/test_sessions.py` içinde `ScanTests` sınıfına, `test_ai_title_is_used_without_custom_title` testinden sonra ekle:

```python
    def test_row_has_the_transcript_path(self):
        path = self.session_file("s1", {"cwd": "/x", "aiTitle": "T"})
        item = sessions.collect_local(3)["sessions"][0]
        self.assertEqual(item["transcript"], path)
```

- [ ] **Step 2: Testin fail ettiğini gör**

Run: `cd local-mods/oturum/bin && python3 -m unittest test_sessions.ScanTests.test_row_has_the_transcript_path`
Expected: FAIL, `KeyError: 'transcript'`.

- [ ] **Step 3: Alanı ekle**

`local-mods/oturum/bin/sessions.py`, `collect_local` içinde:

Bul:
```python
                    "sizeBytes": info.st_size,
                    "handoff": handoff,
```
Değiştir:
```python
                    "sizeBytes": info.st_size,
                    # The transcript file on this machine: a transfer text names it when the
                    # session has no handoff.
                    "transcript": path,
                    "handoff": handoff,
```

- [ ] **Step 4: Testin geçtiğini gör**

Run: `cd local-mods/oturum/bin && python3 -m unittest test_sessions`
Expected: `Ran 91 tests`, `OK`.

- [ ] **Step 5: Tipleri güncelle**

`local-mods/oturum/types/index.d.ts`:

Bul:
```ts
  sizeBytes: number
  cwdExists: boolean
  handoff: OturumHandoff | null
}
```
Değiştir:
```ts
  sizeBytes: number
  cwdExists: boolean
  // The transcript file on its machine. Older output has none.
  transcript?: string | null
  handoff: OturumHandoff | null
}
```

Bul:
```ts
export type OturumMachine = {
  name: string
```
Değiştir:
```ts
export type OturumMachine = {
  name: string
  // The host name of the machine (sessions.py short_host). A transfer text names this machine
  // by it. Missing when the machine did not answer.
  host?: string | null
```

Bul:
```ts
// A session of the Desktop app's list that is not archived. id is its local_ id; last is the
// epoch seconds of its last activity. A closed row of the pane is matched to one of these.
export type OturumDesktop = { id: string; title: string; cwd: string; last: number }
```
Değiştir:
```ts
// A session of the Desktop app's list that is not archived. id is its local_ id; last is the
// epoch seconds of its last activity. A closed row of the pane is matched to one of these.
// startedBy is the local_ id of the session that started it with start_session (list_sessions).
export type OturumDesktop = { id: string; title: string; cwd: string; last: number; startedBy?: string }
```

- [ ] **Step 6: Beklenen test sayısını güncelle**

`scripts/install_hooks.sh`:

Bul: `EXPECT_SESSIONS_PY=90  # python3 -m unittest, local-mods/oturum/bin`
Değiştir: `EXPECT_SESSIONS_PY=91  # python3 -m unittest, local-mods/oturum/bin`

- [ ] **Step 7: verify çalıştır**

Run: `scripts/verify.sh`
Expected: `oturum-py: ok 91 tests`, `verify: 9 ok, 0 failed, 0 skipped`.

- [ ] **Step 8: Commit ve push**

```bash
git add local-mods/oturum/bin/sessions.py local-mods/oturum/bin/test_sessions.py local-mods/oturum/types/index.d.ts scripts/install_hooks.sh
git commit -m "oturum: sessions.py rows carry the transcript path; types for transfer text"
git push -q origin HEAD:main
```
Sonra ana checkout'ta ve `local/machines.md` makinelerinde `git pull -q`.

---

### Task 2: Taşıma metni ve "Seçilenlerin bilgilerini kopyala"

**Files:**
- Modify: `local-mods/oturum/hooks/register.tsx`
- Modify: `local-mods/oturum/hooks/register.test.tsx`
- Modify: `scripts/install_hooks.sh` (`EXPECT_MOD_OTURUM`)

**Interfaces:**
- Consumes: Task 1 tipleri (`transcript`, `host`, `startedBy`).
- Produces (Task 3 kullanır):
  - `type DeskSession = { machine: string; session: OturumSession; handoff: OturumHandoff | null }`
  - `type TransferCtx = { machines: readonly OturumMachine[]; desktop: readonly OturumDesktop[]; byDesk: ReadonlyMap<string, DeskSession> }`
  - `Row.desk: OturumDesktop | null`, satırın Desktop oturumu (açık veya kapalı).
  - `buildRows(...)` dönüşünde `byDesk: Map<string, DeskSession>`
  - `childrenOf(ctx: TransferCtx, id: string): OturumDesktop[]`
  - `transferText(ctx: TransferCtx, rows: readonly Row[]): string`
  - Pane içinde `ctx: TransferCtx` sabiti.

- [ ] **Step 1: Test sabitlerini ve fixture alanını ekle**

`local-mods/oturum/hooks/register.test.tsx`:

Bul:
```ts
const file = (path: string, exists: boolean) => ({ path, exists })
```
Değiştir:
```ts
const file = (path: string, exists: boolean) => ({ path, exists })

// The first line of a transfer text (the oturum-tasi skill reads texts that start with it).
const TRANSFER_HEAD = "[oturum:tasima v1] Bu metni oturum-tasi skill'iyle işle."
// The transcript of "Notsuz oturum" in OUTPUT.
const TRANSCRIPT_N = '/cfg/projects/-w-none/cccccccc-3333.jsonl'
```

Bul (OUTPUT içindeki notsuz oturum):
```ts
          sessionId: 'cccccccc-3333',
          title: 'Notsuz oturum',
          cwd: '/w/none',
          project: 'none',
          gitBranch: null,
          orgId: null,
          account: null,
          lastActivity: ACTIVE,
          sizeBytes: 1,
          cwdExists: true,
          handoff: null,
```
Değiştir:
```ts
          sessionId: 'cccccccc-3333',
          title: 'Notsuz oturum',
          cwd: '/w/none',
          project: 'none',
          gitBranch: null,
          orgId: null,
          account: null,
          lastActivity: ACTIVE,
          sizeBytes: 1,
          cwdExists: true,
          transcript: TRANSCRIPT_N,
          handoff: null,
```

- [ ] **Step 2: Var olan kopyalama testini yeni biçime çevir**

Bul (test `the copy button puts name, folder and prompt of the picked sessions on the clipboard` içinde):
```ts
  const text = w.copied.at(-1)!.text
  const blocks = text.split('\n\n')
  expect(blocks).toHaveLength(2)
  for (const block of blocks) {
    const lines = block.split('\n')
    expect(lines).toHaveLength(3)
    expect(lines[0]).toMatch(/^Oturum ismi: /)
    expect(lines[1]).toMatch(/^Klasör: /)
    expect(lines[2]).toMatch(/^Prompt: /)
  }
  expect(text).toContain('Oturum ismi: Kart akışı')
  expect(text).toContain('Oturum ismi: Notsuz oturum')
  expect(text).toContain("Prompt: devir notu henüz yok (notlar yazılınca Yenile'ye bas)")
```
Değiştir:
```ts
  const text = w.copied.at(-1)!.text
  const [head, ...blocks] = text.split('\n\n')
  expect(head).toBe(TRANSFER_HEAD)
  expect(blocks).toHaveLength(2)
  for (const block of blocks) {
    const lines = block.split('\n')
    expect(lines).toHaveLength(4)
    expect(lines[0]).toMatch(/^Oturum ismi: /)
    expect(lines[1]).toMatch(/^Makine: /)
    expect(lines[2]).toMatch(/^Klasör: /)
    expect(lines[3]).toMatch(/^Prompt: /)
  }
  expect(text).toContain('Oturum ismi: Kart akışı\nMakine: mac\nKlasör: /w/cards\n')
  expect(text).toContain('Oturum ismi: Notsuz oturum')
  expect(text).toContain(`Prompt: devir notu yok. Transcript: ${TRANSCRIPT_N}`)
```

Testin adını da değiştir:

Bul: `test('the copy button puts name, folder and prompt of the picked sessions on the clipboard', async ($, on) => {`
Değiştir: `test('the copy button puts a transfer text of the picked sessions on the clipboard', async ($, on) => {`

- [ ] **Step 3: Arşiv hata satırı testlerini güncelle**

Bul:
```ts
  expect(
    (await ui.find({ type: 'Text', text: /^Arşiv listesi okunamadı: / }))?.text,
  ).toMatch(/Arşivlenenler de görünüyor\.$/)
```
Değiştir:
```ts
  expect(
    (await ui.find({ type: 'Text', text: /^Arşiv listesi okunamadı: / }))?.text,
  ).toMatch(/Arşivlenenler de görünüyor\. Kopyalanan metinde alt oturumlar yok\.$/)
```

Bul:
```ts
    'Arşiv listesi okunamadı: cevap JSON liste değil. Arşivlenenler de görünüyor.',
```
Değiştir:
```ts
    'Arşiv listesi okunamadı: cevap JSON liste değil. Arşivlenenler de görünüyor. Kopyalanan metinde alt oturumlar yok.',
```

- [ ] **Step 4: Yeni testleri dosyanın sonuna ekle**

`local-mods/oturum/hooks/register.test.tsx` sonuna ekle:

```ts
// A Desktop list row (list_sessions) for the transfer tests.
const deskRow = (id: string, title: string, cwd: string, extra: Record<string, unknown> = {}) => ({
  sessionId: id,
  title,
  cwd,
  isArchived: false,
  lastActivityAt: new Date(ACTIVE * 1000).toISOString(),
  ...extra,
})
const DESK_KART = deskRow('local_k', 'Kart akışı', '/w/cards')
// Kart akışı (mac) started Notsuz oturum (mac). Notsuz oturum started Zeta işi (ubuntu).
const FAMILY = [
  DESK_KART,
  deskRow('local_n', 'Notsuz oturum', '/w/none', { startedBy: 'local_k' }),
  deskRow('local_z', 'Zeta işi', '/srv/zeta', { startedBy: 'local_n' }),
]
// OUTPUT with the Kart akışı session changed by `change`.
const withKart = (change: Record<string, unknown>) => {
  const mac = OUTPUT.machines[0]!
  const kart = { ...mac.sessions[0]!, ...change }
  return { ...OUTPUT, machines: [{ ...mac, sessions: [kart, mac.sessions[1]!, mac.sessions[2]!] }, ...OUTPUT.machines.slice(1)] }
}
// Picks the closed Kart akışı row (its Desktop session local_k) and presses the copy button.
const copyKart = async (ui: Awaited<ReturnType<typeof openBulk>>) => {
  await ui.press({ key: 'pick:desk:local_k' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })
}

test('a picked child session whose parent is picked too is written once, under the parent', async ($, on) => {
  const w = world(on, [ok(OUTPUT)], archiveOf([DESK_KART, deskRow('local_z', 'Zeta işi', '/srv/zeta', { startedBy: 'local_k' })]))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:desk:local_z' })
  await copyKart(ui)

  const text = w.copied.at(-1)!.text
  expect(text.match(/Oturum ismi: Zeta işi/g)).toHaveLength(1)
  expect(text).toContain('\nAlt oturumlar:\n  Oturum ismi: Zeta işi\n  Makine: ubuntu\n  Klasör: /srv/zeta\n  Prompt: Zeta devam promptu.')
  expect(text).not.toContain('\n\nOturum ismi: Zeta işi')
  await ui.unmount()
})

test('a failed Desktop list gives a transfer text without child sessions and says so', async ($, on) => {
  const w = bulkWorld(on, LIVE_KART, undefined, OUTPUT, () => ({ deny: 'server not connected' }))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied.at(-1)!.text).toBe(
    [TRANSFER_HEAD, '', 'Oturum ismi: Kart akışı', 'Makine: mac', 'Klasör: /w/cards', 'Prompt: Devam et: kart akışı testleri.'].join('\n'),
  )
  expect((await ui.find({ type: 'Text', text: /^Arşiv listesi okunamadı: / }))?.text).toMatch(
    /Kopyalanan metinde alt oturumlar yok\.$/,
  )
  await ui.unmount()
})

test('a block of this machine carries its host name, not "(bu makine)"', async ($, on) => {
  const out = { ...OUTPUT, machines: [{ ...OUTPUT.machines[0]!, name: 'Mac (bu makine)', host: 'mbp' }, ...OUTPUT.machines.slice(1)] }
  const w = bulkWorld(on, LIVE_KART, undefined, out)
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied.at(-1)!.text).toContain('\nOturum ismi: Kart akışı\nMakine: mbp\n')
  expect(w.copied.at(-1)!.text).not.toContain('bu makine')
  await ui.unmount()
})

test('a peer without a session is a block with unknown machine, folder and transcript', async ($, on) => {
  const w = bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Yalnız peer [p1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied.at(-1)!.text).toBe(
    [TRANSFER_HEAD, '', 'Oturum ismi: Yalnız peer', 'Makine: bilinmiyor', 'Klasör: bilinmiyor', 'Prompt: devir notu yok. Transcript: bilinmiyor'].join('\n'),
  )
  await ui.unmount()
})

test('a child session without a transcript row takes the machine of its parent and an unknown transcript', async ($, on) => {
  const w = world(on, [ok(OUTPUT)], archiveOf([DESK_KART, deskRow('local_l', 'Kayıp oturum', '/w/lost', { startedBy: 'local_k' })]))
  const ui = await openBulk($, on)
  await copyKart(ui)

  expect(w.copied.at(-1)!.text).toContain(
    '\n  Oturum ismi: Kayıp oturum\n  Makine: mac\n  Klasör: /w/lost\n  Prompt: devir notu yok. Transcript: bilinmiyor',
  )
  await ui.unmount()
})

test('a session deeper than 3 levels is not written and the text counts it', async ($, on) => {
  const deep = [...FAMILY, deskRow('local_d', 'Derin oturum', '/w/deep', { startedBy: 'local_z' })]
  const w = world(on, [ok(OUTPUT)], archiveOf(deep))
  const ui = await openBulk($, on)
  await copyKart(ui)

  const text = w.copied.at(-1)!.text
  expect(text).toContain('\n    Oturum ismi: Zeta işi\n')
  expect(text).not.toContain('Derin oturum')
  expect(text.endsWith('\n\nyazılmayan 1 oturum (3 seviyeden derin)')).toBe(true)
  await ui.unmount()
})

test('a prompt with line breaks is one line in the block', async ($, on) => {
  const handoff = { ...OUTPUT.machines[0]!.sessions[0]!.handoff!, prompt: 'Satır bir.\n  Satır iki.' }
  const w = bulkWorld(on, LIVE_KART, undefined, withKart({ handoff }))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied.at(-1)!.text.endsWith('\nPrompt: Satır bir. Satır iki.')).toBe(true)
  await ui.unmount()
})

const WORKTREE = '/w/cards/.claude/worktrees/k'

test('a picked session in a worktree that is gone carries the main repo folder', async ($, on) => {
  const w = bulkWorld(on, LIVE_KART, undefined, withKart({ cwd: WORKTREE, startCwd: WORKTREE, folder: '/w/cards', cwdExists: false }))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied.at(-1)!.text).toContain('\nKlasör: /w/cards\n')
  await ui.unmount()
})

test('a picked session in a worktree that is still there carries the worktree folder', async ($, on) => {
  const w = bulkWorld(on, LIVE_KART, undefined, withKart({ cwd: WORKTREE, startCwd: WORKTREE, folder: '/w/cards', cwdExists: true }))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied.at(-1)!.text).toContain(`\nKlasör: ${WORKTREE}\n`)
  await ui.unmount()
})
```

- [ ] **Step 5: Testlerin fail ettiğini gör**

Run: `cd local-mods/oturum && claude plugin test .`
Expected: FAIL, 11 test. Güncellenen 3 test ve 8 yeni test fail eder. Örnek hata: `head` değeri `TRANSFER_HEAD` değil, `Oturum ismi: Kart akışı`. `a picked session in a worktree that is gone carries the main repo folder` eski kodla da geçer, çünkü eski kod da ana repo klasörünü yazıyordu.

- [ ] **Step 6: Dosya başı yorumunu, import'u ve sabitleri güncelle**

`local-mods/oturum/hooks/register.tsx`:

Bul:
```ts
// The pane lists the sessions that have a handoff, with search, account and machine filters
// and a sort order. A time select sets how many days back the script looks (default 7).
```
Değiştir:
```ts
// The pane lists the sessions that have a handoff, with search, account and machine filters
// and a sort order. A time select sets how many days back the script looks (default 7).
// The copy buttons write a transfer text (marker [oturum:tasima v1]) for the picked sessions
// and for a session with child sessions. The oturum-tasi skill reads it in another login.
```

Bul:
```ts
  OturumHit,
  OturumPeer,
```
Değiştir:
```ts
  OturumHit,
  OturumMachine,
  OturumPeer,
```

Bul:
```ts
const SEARCH_IN_PANE = "Arama kutusu panelde: sözcüğü yaz ve Enter'a bas."
```
Değiştir:
```ts
const SEARCH_IN_PANE = "Arama kutusu panelde: sözcüğü yaz ve Enter'a bas."

// The folder of a git worktree that Claude made: <repo>/.claude/worktrees/<name>.
const WORKTREE_MARK = '/.claude/worktrees/'
// The first line of a transfer text. The oturum-tasi skill reads texts that start with it.
const TRANSFER_HEAD = "[oturum:tasima v1] Bu metni oturum-tasi skill'iyle işle."
// A transfer text holds the top block and two levels of child sessions under it.
const MAX_DEPTH = 3
// sessions.py names this machine "<name> (bu makine)" (local_name).
const LOCAL_SUFFIX = ' (bu makine)'
const UNKNOWN = 'bilinmiyor'
```

Bul:
```ts
const data = atom({ plugin: 'oturum', key: 'data' } as const, null as OturumData | null, {
  shape: 'oturum-4',
})
```
Değiştir:
```ts
const data = atom({ plugin: 'oturum', key: 'data' } as const, null as OturumData | null, {
  shape: 'oturum-5',
})
```

Bul:
```ts
const archived = atom({ plugin: 'oturum', key: 'archived' } as const, null as OturumArchived | null, {
  shape: 'oturum-archived-2',
})
```
Değiştir:
```ts
const archived = atom({ plugin: 'oturum', key: 'archived' } as const, null as OturumArchived | null, {
  shape: 'oturum-archived-3',
})
```

Bul:
```ts
const folderOf = (s: OturumSession): string =>
  s.folder || (s.cwd ? s.cwd.split('/.claude/worktrees/')[0]! : '')
```
Değiştir:
```ts
const folderOf = (s: OturumSession): string =>
  s.folder || (s.cwd ? s.cwd.split(WORKTREE_MARK)[0]! : '')
```

- [ ] **Step 7: `Row` tipine `desk` alanını ekle**

Bul:
```ts
  // The Desktop session of a closed row: picking it sends the request with send_message.
  wake: OturumDesktop | null
}
```
Değiştir:
```ts
  // The Desktop session of the row, open or closed, or null. A transfer text finds the child
  // sessions of the row by it.
  desk: OturumDesktop | null
  // The Desktop session of a closed row: picking it sends the request with send_message.
  wake: OturumDesktop | null
}

// A transcript row of a Desktop session and the handoff a transfer block shows for it.
type DeskSession = { machine: string; session: OturumSession; handoff: OturumHandoff | null }
```

- [ ] **Step 8: `buildRows` içinde `desk` ve `byDesk` hesapla**

Bul:
```ts
): { rows: Row[]; hidden: number; archivedHidden: number; clearedHidden: number; emptyHidden: number } => {
```
Değiştir:
```ts
): {
  rows: Row[]
  hidden: number
  archivedHidden: number
  clearedHidden: number
  emptyHidden: number
  byDesk: Map<string, DeskSession>
} => {
```

Bul:
```ts
    const key = deskKey(d.title, d.cwd.split('/.claude/worktrees/')[0]!)
```
Değiştir:
```ts
    const key = deskKey(d.title, d.cwd.split(WORKTREE_MARK)[0]!)
```

Bul:
```ts
    if (!cur || (x.session.lastActivity ?? 0) > (cur.lastActivity ?? 0)) newestByKey.set(key, x.session)
  }
```
Değiştir:
```ts
    if (!cur || (x.session.lastActivity ?? 0) > (cur.lastActivity ?? 0)) newestByKey.set(key, x.session)
  }
  // The Desktop session of every transcript, rows and hidden ones. byDesk goes the other way: a
  // transfer block of a child session reads its machine, folder and handoff there. When two
  // transcripts match one Desktop session, byDesk keeps the first (machine order, newest first).
  const deskOf = new Map<OturumSession, OturumDesktop>()
  const byDesk = new Map<string, DeskSession>()
  for (const x of all) {
    if (cleared.has(x.session)) continue
    const desk = desktopOf(x.session, deskByKey, newestByKey)
    if (!desk) continue
    deskOf.set(x.session, desk)
    if (!byDesk.has(desk.id)) {
      byDesk.set(desk.id, {
        machine: x.machine,
        session: x.session,
        handoff: x.session.handoff ?? chainHandoff(x.session, prev),
      })
    }
  }
```

Bul:
```ts
        handoffFromClear: false,
        wake: null,
```
Değiştir:
```ts
        handoffFromClear: false,
        desk: null,
        wake: null,
```

Bul:
```ts
      wake: !peer && !offlinePairs.has(x.session) && !isCleared ? desktopOf(x.session, deskByKey, newestByKey) : null,
```
Değiştir:
```ts
      desk: deskOf.get(x.session) ?? null,
      wake: !peer && !offlinePairs.has(x.session) && !isCleared ? (deskOf.get(x.session) ?? null) : null,
```

Bul:
```ts
  return { rows: [...rows, ...peerOnly], hidden, archivedHidden, clearedHidden, emptyHidden }
```
Değiştir:
```ts
  return { rows: [...rows, ...peerOnly], hidden, archivedHidden, clearedHidden, emptyHidden, byDesk }
```

- [ ] **Step 9: `loadArchived` içinde `startedBy` oku**

Bul:
```ts
          isArchived?: unknown
          lastActivityAt?: unknown
        }[]) {
```
Değiştir:
```ts
          isArchived?: unknown
          lastActivityAt?: unknown
          startedBy?: unknown
        }[]) {
```

Bul:
```ts
            desktop.push({ id: row.sessionId, title: row.title, cwd: row.cwd, last })
```
Değiştir:
```ts
            desktop.push({
              id: row.sessionId,
              title: row.title,
              cwd: row.cwd,
              last,
              ...(typeof row.startedBy === 'string' && row.startedBy ? { startedBy: row.startedBy } : {}),
            })
```

- [ ] **Step 10: `pickedText` yerine taşıma metni fonksiyonlarını yaz**

Bul:
```ts
// What "Seçilenlerin bilgilerini kopyala" puts on the clipboard: name, folder and prompt of each
// picked session, a blank line between sessions. A session whose handoff is not listed yet says
// so: the user presses Yenile after the notes are written.
// The check box key of a row: the peer key of an open session, 'desk:<id>' of a closed Desktop
// session that can be woken, or null (no box).
const pickKeyOf = (r: Row): string | null => (r.peer ? r.peer.key : r.wake ? `desk:${r.wake.id}` : null)

const pickedText = (rows: Row[], keys: string[]): string =>
  rows
    .filter(r => {
      const key = pickKeyOf(r)
      return key !== null && keys.includes(key)
    })
    .map(r =>
      [
        `Oturum ismi: ${r.title}`,
        `Klasör: ${(r.session && folderOf(r.session)) || 'bilinmiyor'}`,
        `Prompt: ${r.handoff ? r.handoff.prompt : "devir notu henüz yok (notlar yazılınca Yenile'ye bas)"}`,
      ].join('\n'),
    )
    .join('\n\n')
```
Değiştir:
```ts
// The check box key of a row: the peer key of an open session, 'desk:<id>' of a closed Desktop
// session that can be woken, or null (no box).
const pickKeyOf = (r: Row): string | null => (r.peer ? r.peer.key : r.wake ? `desk:${r.wake.id}` : null)

// The picked rows, in list order.
const pickedRows = (rows: Row[], keys: string[]): Row[] =>
  rows.filter(r => {
    const key = pickKeyOf(r)
    return key !== null && keys.includes(key)
  })

// What a transfer text is built from: the machines of the refresh, the Desktop list and the
// transcript row of each Desktop session.
type TransferCtx = {
  machines: readonly OturumMachine[]
  desktop: readonly OturumDesktop[]
  byDesk: ReadonlyMap<string, DeskSession>
}

// One block of a transfer text and the blocks of its child sessions.
type TransferNode = { title: string; machine: string; folder: string; prompt: string; children: TransferNode[] }

const oneLine = (text: string): string => text.replace(/\s*\n\s*/g, ' ').trim()

// The machine name a block carries: the host name for this machine, so that the session that
// reads the text can tell its own machine; the machines.md name for an SSH machine.
const machineLabel = (machines: readonly OturumMachine[], name: string | null): string => {
  if (!name) return UNKNOWN
  if (!name.endsWith(LOCAL_SUFFIX)) return name
  return machines.find(m => m.name === name)?.host || name.slice(0, -LOCAL_SUFFIX.length)
}

// The folder a block carries: the folder the session was opened in (a worktree stays a
// worktree), or the main repo when that worktree is gone from its machine.
const blockFolder = (s: OturumSession | null, d: OturumDesktop | null): string => {
  const opened = d?.cwd || s?.startCwd || s?.cwd || ''
  if (!opened) return UNKNOWN
  const gone = s?.cwdExists === false && opened.includes(WORKTREE_MARK)
  return gone ? opened.split(WORKTREE_MARK)[0]! : opened
}

const promptLine = (handoff: OturumHandoff | null, s: OturumSession | null): string =>
  handoff ? oneLine(handoff.prompt) : `devir notu yok. Transcript: ${s?.transcript || UNKNOWN}`

// The Desktop sessions that the session `id` started. The list holds no archived session.
const childrenOf = (ctx: TransferCtx, id: string): OturumDesktop[] => ctx.desktop.filter(d => d.startedBy === id)

// The blocks of the child sessions of `parentId` at `level` (the top block is level 1). A
// session deeper than MAX_DEPTH is not written: it and the sessions under it go to dropped.
// seen holds every id of the tree and stops a loop.
const childNodes = (
  ctx: TransferCtx,
  parentId: string,
  parentMachine: string,
  level: number,
  seen: Set<string>,
  dropped: { n: number },
): TransferNode[] =>
  childrenOf(ctx, parentId).flatMap(d => {
    if (seen.has(d.id)) return []
    seen.add(d.id)
    if (level > MAX_DEPTH) {
      dropped.n += 1
      childNodes(ctx, d.id, parentMachine, level + 1, seen, dropped)
      return []
    }
    const hit = ctx.byDesk.get(d.id) ?? null
    const machine = hit ? machineLabel(ctx.machines, hit.machine) : parentMachine
    return [
      {
        title: d.title,
        machine,
        folder: blockFolder(hit?.session ?? null, d),
        prompt: promptLine(hit?.handoff ?? null, hit?.session ?? null),
        children: childNodes(ctx, d.id, machine, level + 1, seen, dropped),
      },
    ]
  })

const blockLines = (node: TransferNode, indent: string): string[] => [
  `${indent}Oturum ismi: ${node.title}`,
  `${indent}Makine: ${node.machine}`,
  `${indent}Klasör: ${node.folder}`,
  `${indent}Prompt: ${node.prompt}`,
  ...(node.children.length > 0
    ? [`${indent}Alt oturumlar:`, node.children.map(c => blockLines(c, `${indent}  `).join('\n')).join('\n\n')]
    : []),
]

// The transfer text of some rows: the marker line, then one top block per row with its child
// sessions. A row that is in the tree of another row is written only in that tree.
const transferText = (ctx: TransferCtx, rows: readonly Row[]): string => {
  const tops = rows.map(r => {
    const seen = new Set<string>(r.desk ? [r.desk.id] : [])
    const dropped = { n: 0 }
    const machine = machineLabel(ctx.machines, r.machine)
    const node: TransferNode = {
      title: r.title,
      machine,
      folder: blockFolder(r.session, r.desk),
      prompt: promptLine(r.handoff, r.session),
      children: r.desk ? childNodes(ctx, r.desk.id, machine, 2, seen, dropped) : [],
    }
    // seen now holds the ids under this row only.
    if (r.desk) seen.delete(r.desk.id)
    return { r, node, under: seen, dropped: dropped.n }
  })
  const kept = tops.filter(t => !t.r.desk || !tops.some(o => o !== t && o.under.has(t.r.desk!.id)))
  const dropped = kept.reduce((n, t) => n + t.dropped, 0)
  return [
    TRANSFER_HEAD,
    ...kept.map(t => blockLines(t.node, '').join('\n')),
    ...(dropped > 0 ? [`yazılmayan ${dropped} oturum (${MAX_DEPTH} seviyeden derin)`] : []),
  ].join('\n\n')
}
```

- [ ] **Step 11: Pane içinde `ctx`, kopyalama düğmesi ve arşiv satırı**

Bul:
```ts
    const shown = view(built.rows, q, acc, mach, order)
```
Değiştir:
```ts
    const shown = view(built.rows, q, acc, mach, order)
    const ctx: TransferCtx = { machines: d.machines, desktop: arch?.desktop ?? [], byDesk: built.byDesk }
```

Bul:
```ts
              onPress={press => {
                const text = pickedText(built.rows, pickedKeys)
                if (!text) {
                  $.ui.toast('Önce oturum seç')
                  return
                }
                return copy($, text, press.surface, 'Seçilenlerin bilgileri')
              }}
```
Değiştir:
```ts
              onPress={press => {
                const rows = pickedRows(built.rows, pickedKeys)
                if (rows.length === 0) {
                  $.ui.toast('Önce oturum seç')
                  return
                }
                return copy($, transferText(ctx, rows), press.surface, 'Seçilenlerin bilgileri')
              }}
```

Bul:
```ts
          <Text dimColor size="caption">{`Arşiv listesi okunamadı: ${arch.error}. Arşivlenenler de görünüyor.`}</Text>
```
Değiştir:
```ts
          <Text dimColor size="caption">{`Arşiv listesi okunamadı: ${arch.error}. Arşivlenenler de görünüyor. Kopyalanan metinde alt oturumlar yok.`}</Text>
```

- [ ] **Step 12: Testlerin geçtiğini gör**

Run: `cd local-mods/oturum && claude plugin test .`
Expected: `79 pass`, `0 fail`.

- [ ] **Step 13: Beklenen test sayısını güncelle ve verify çalıştır**

`scripts/install_hooks.sh`:

Bul: `EXPECT_MOD_OTURUM=70   # claude plugin test, oturum`
Değiştir: `EXPECT_MOD_OTURUM=79   # claude plugin test, oturum`

Run: `scripts/verify.sh`
Expected: `mod-oturum: ok 79/79`, `verify: 9 ok, 0 failed, 0 skipped`.

- [ ] **Step 14: Commit ve push**

```bash
git add local-mods/oturum/hooks/register.tsx local-mods/oturum/hooks/register.test.tsx scripts/install_hooks.sh
git commit -m "oturum: copy a transfer text with child sessions for the picked sessions"
git push -q origin HEAD:main
```
Sonra ana checkout'ta ve `local/machines.md` makinelerinde `git pull -q`.

---

### Task 3: Satırın "Prompt'u kopyala" düğmesi

**Files:**
- Modify: `local-mods/oturum/hooks/register.tsx` (pane kartları)
- Modify: `local-mods/oturum/hooks/register.test.tsx`
- Modify: `scripts/install_hooks.sh` (`EXPECT_MOD_OTURUM`)

**Interfaces:**
- Consumes: Task 2: `TransferCtx`, `ctx`, `childrenOf`, `transferText`, `Row.desk`. Test dosyasında `TRANSFER_HEAD`, `TRANSCRIPT_N`, `deskRow`, `DESK_KART`, `FAMILY`, `LIVE_KART`.
- Produces: `hasChildren(ctx: TransferCtx, r: Row): boolean`.

- [ ] **Step 1: Testleri yaz**

`local-mods/oturum/hooks/register.test.tsx` sonuna ekle:

```ts
// The transfer text of Kart akışı with FAMILY: two levels of child sessions.
const TRANSFER_KART = [
  TRANSFER_HEAD,
  '',
  'Oturum ismi: Kart akışı',
  'Makine: mac',
  'Klasör: /w/cards',
  'Prompt: Devam et: kart akışı testleri.',
  'Alt oturumlar:',
  '  Oturum ismi: Notsuz oturum',
  '  Makine: mac',
  '  Klasör: /w/none',
  `  Prompt: devir notu yok. Transcript: ${TRANSCRIPT_N}`,
  '  Alt oturumlar:',
  '    Oturum ismi: Zeta işi',
  '    Makine: ubuntu',
  '    Klasör: /srv/zeta',
  '    Prompt: Zeta devam promptu.',
].join('\n')

test('the copy button of a closed session with child sessions copies the transfer text', async ($, on) => {
  const w = world(on, [ok(OUTPUT)], archiveOf(FAMILY))
  const ui = await openBulk($, on)
  await ui.press({ key: 'prompt:aaaaaaaa-1111' })

  expect(w.copied.map(c => c.text)).toEqual([TRANSFER_KART])
  expect(w.toasts.at(-1)).toBe('Taşıma metni kopyalandı')
  await ui.unmount()
})

test('the copy button of an open session also carries its child sessions', async ($, on) => {
  const w = bulkWorld(on, LIVE_KART, undefined, OUTPUT, archiveOf(FAMILY))
  const ui = await openBulk($, on)
  await ui.press({ key: 'prompt:aaaaaaaa-1111' })

  expect(w.copied.map(c => c.text)).toEqual([TRANSFER_KART])
  await ui.unmount()
})

test('the copy button of a session without child sessions copies only the prompt', async ($, on) => {
  const w = world(on, [ok(OUTPUT)], archiveOf(FAMILY))
  const ui = await openBulk($, on)
  await ui.press({ key: 'prompt:dddddddd-4444' })

  expect(w.copied.map(c => c.text)).toEqual(['Zeta devam promptu.'])
  expect(w.toasts.at(-1)).toBe('Prompt kopyalandı')
  await ui.unmount()
})

test('an archived child session does not count: the copy button copies only the prompt', async ($, on) => {
  const archivedChild = deskRow('local_n', 'Notsuz oturum', '/w/none', { startedBy: 'local_k', isArchived: true })
  const w = world(on, [ok(OUTPUT)], archiveOf([DESK_KART, archivedChild]))
  const ui = await openBulk($, on)
  await ui.press({ key: 'prompt:aaaaaaaa-1111' })

  expect(w.copied.map(c => c.text)).toEqual(['Devam et: kart akışı testleri.'])
  expect(w.toasts.at(-1)).toBe('Prompt kopyalandı')
  await ui.unmount()
})
```

- [ ] **Step 2: Testlerin fail ettiğini gör**

Run: `cd local-mods/oturum && claude plugin test .`
Expected: FAIL. İlk iki yeni test fail eder: kopyalanan metin `Devam et: kart akışı testleri.`, beklenen `TRANSFER_KART`. Son iki yeni test geçer, çünkü davranış zaten böyle.

- [ ] **Step 3: `hasChildren` yaz ve düğmeyi değiştir**

`local-mods/oturum/hooks/register.tsx`:

Bul:
```ts
// The transfer text of some rows: the marker line, then one top block per row with its child
```
Değiştir:
```ts
// True when the row's Desktop session started at least one session that is not archived.
const hasChildren = (ctx: TransferCtx, r: Row): boolean => !!r.desk && childrenOf(ctx, r.desk.id).length > 0

// The transfer text of some rows: the marker line, then one top block per row with its child
```

Bul:
```ts
                <Button key={`prompt:${id}`} onPress={press => copy($, ho.prompt, press.surface, 'Prompt')}>
                  Prompt'u kopyala
                </Button>
```
Değiştir:
```ts
                <Button
                  key={`prompt:${id}`}
                  onPress={press =>
                    hasChildren(ctx, r)
                      ? copy($, transferText(ctx, [r]), press.surface, 'Taşıma metni')
                      : copy($, ho.prompt, press.surface, 'Prompt')
                  }
                >
                  Prompt'u kopyala
                </Button>
```

- [ ] **Step 4: Testlerin geçtiğini gör**

Run: `cd local-mods/oturum && claude plugin test .`
Expected: `83 pass`, `0 fail`.

- [ ] **Step 5: Beklenen test sayısını güncelle ve verify çalıştır**

`scripts/install_hooks.sh`:

Bul: `EXPECT_MOD_OTURUM=79   # claude plugin test, oturum`
Değiştir: `EXPECT_MOD_OTURUM=83   # claude plugin test, oturum`

Run: `scripts/verify.sh`
Expected: `mod-oturum: ok 83/83`, `verify: 9 ok, 0 failed, 0 skipped`.

- [ ] **Step 6: Commit ve push**

```bash
git add local-mods/oturum/hooks/register.tsx local-mods/oturum/hooks/register.test.tsx scripts/install_hooks.sh
git commit -m "oturum: the copy button of a session with child sessions copies the transfer text"
git push -q origin HEAD:main
```
Sonra ana checkout'ta ve `local/machines.md` makinelerinde `git pull -q`.

---

### Task 4: `oturum-tasi` skill'i ve kurulum listesi

**Files:**
- Create: `scripts/tests/test_skills.py`
- Create: `skills/oturum-tasi/SKILL.md`
- Modify: `install.sh` (`ALL_SKILLS`, satır 83-84)

**Interfaces:**
- Consumes: Task 2: `register.tsx` içindeki `TRANSFER_HEAD` satırı (test işaret uyumunu kontrol eder).
- Produces: `oturum-tasi` skill'i. `install.sh` onu `~/.claude/skills/oturum-tasi` altına bağlar. `install.sh --check` bağlantıyı kontrol eder.

- [ ] **Step 1: Testi yaz**

`scripts/tests/test_skills.py`:

```python
import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def all_skills():
    """The names in the ALL_SKILLS line of install.sh."""
    with open(os.path.join(REPO, "install.sh"), encoding="utf-8") as handle:
        match = re.search(r"^ALL_SKILLS=\(([^)]*)\)", handle.read(), re.M)
    return match.group(1).split() if match else []


def front_matter(path):
    """The front matter of a SKILL.md file, as raw text."""
    with open(path, encoding="utf-8") as handle:
        match = re.match(r"^---\n(.*?)\n---\n", handle.read(), re.S)
    return match.group(1) if match else ""


class SkillTests(unittest.TestCase):
    def test_every_skill_folder_is_installed_and_named_like_its_folder(self):
        root = os.path.join(REPO, "skills")
        folders = sorted(
            name for name in os.listdir(root) if os.path.isfile(os.path.join(root, name, "SKILL.md"))
        )
        self.assertEqual(sorted(all_skills()), folders)
        for name in folders:
            head = front_matter(os.path.join(root, name, "SKILL.md"))
            self.assertRegex(head, r"(?m)^name: %s$" % re.escape(name))
            self.assertRegex(head, r"(?m)^description:")

    def test_oturum_tasi_reads_the_marker_the_pane_writes(self):
        head = front_matter(os.path.join(REPO, "skills", "oturum-tasi", "SKILL.md"))
        self.assertIn("[oturum:tasima v1]", head)
        path = os.path.join(REPO, "local-mods", "oturum", "hooks", "register.tsx")
        with open(path, encoding="utf-8") as handle:
            self.assertIn(
                "const TRANSFER_HEAD = \"[oturum:tasima v1] Bu metni oturum-tasi skill'iyle işle.\"",
                handle.read(),
            )
```

- [ ] **Step 2: Testin fail ettiğini gör**

Run: `cd scripts/tests && python3 -m unittest test_skills`
Expected: FAIL. `test_every_skill_folder_is_installed_and_named_like_its_folder` geçer, çünkü 6 skill iki yerde de var. `test_oturum_tasi_reads_the_marker_the_pane_writes` `FileNotFoundError` ile fail eder.

- [ ] **Step 3: Skill dosyasını yaz**

`skills/oturum-tasi/SKILL.md`:

~~~~markdown
---
name: oturum-tasi
description: |
  "[oturum:tasima v1]" ile başlayan taşıma metnini işler. Metni /oturum paneli kopyalar.
  Metin, başka bir Claude login'indeki oturumların devir notlarını ve alt oturumlarını taşır.
  Skill var olan oturuma mesaj gönderir. Olmayan oturumu start_session ile açar. Sonunda
  başarılı / başarısız raporu yazar. Mesajın ilk satırı "[oturum:tasima v1]" ile başlıyorsa
  bu skill'i kullan.
---

# oturum-tasi

Kullanıcının iki Claude login'i var. Bir login'in limiti bitince kullanıcı öteki login'e geçer. Desktop her login'in oturumlarını ayrı tutar. `/oturum` paneli eski login'deki oturumların devir notlarını bir taşıma metnine yazar. Kullanıcı bu metni yeni login'de bir oturumun mesaj kutusunda yapıştırır. Bu skill metni işler.

## Ne zaman çalışır

1. Mesajın ilk satırı `[oturum:tasima v1]` ile başlar.
2. Mesajı kullanıcı yazdıysa "Kullanıcı yapıştırdı" bölümünü uygula.
3. Mesaj bu oturumun ilk mesajıysa "Kullanıcı yapıştırdı" bölümünü uygula. Örnek: `start_session` brief'i veya kullanıcının tıkladığı kart.
4. Mesaj başka bir oturumdan geldiyse "Başka oturumdan mesaj geldi" bölümünü uygula. Desktop böyle bir mesajı gönderen oturumun başlığıyla işaretler.
5. İşaret yoksa metni işleme. Sürüm `v1` değilse metni işleme. İki durumda da kullanıcıya şu satırı yaz: "Bu metin oturum-tasi biçiminde değil."

## Metnin biçimi

```
[oturum:tasima v1] Bu metni oturum-tasi skill'iyle işle.

Oturum ismi: <başlık>
Makine: <makine adı>
Klasör: <klasör>
Prompt: <devir notu prompt'u>
Alt oturumlar:
  Oturum ismi: <başlık>
  Makine: <makine adı>
  Klasör: <klasör>
  Prompt: <devir notu prompt'u>
```

- Girintisiz `Oturum ismi:` satırı bir ana blok başlatır.
- İki boşluk girintili bloklar, üstündeki bloğun alt oturumlarıdır. Her seviye iki boşluk daha girintilidir.
- `Alt oturumlar:` satırı yalnız alt oturumu olan blokta vardır.
- `yazılmayan N oturum` satırı, panelin yazmadığı derin oturumları sayar. Bu satırı rapora aynen ekle.
- `Prompt:` satırı, o bloğun oturumunun ilk işidir. Bu oturum yalnız kendi bloğunun prompt'unu uygular.
- `Prompt: devir notu yok. Transcript: <yol>` satırında devir notu yoktur. O bloğun oturumu transcript dosyasını okur.

Blok metni: bir blok ve altındaki bütün bloklar. Blok metnini göndermeden önce girintiyi azalt. Bloğun ilk satırı girintisiz olur. Blok metninin önüne işaret satırını ve bir boş satır koy.

## Hazırlık

1. Araçları yükle. ToolSearch sorgusu: `select:mcp__ccd_session_mgmt__list_sessions,mcp__ccd_session_mgmt__send_message,mcp__ccd_session_mgmt__detach_session,mcp__ccd_session_mgmt__set_session_title,mcp__ccd_session__start_session,mcp__ccd_session__list_start_targets`.
2. Bu makinenin adını bul. Komut: `python3 -c 'import socket; print(socket.gethostname().split(".")[0])'`.
3. Bu login'in oturumlarını oku. Çağrı: `list_sessions` ile `limit: 500`. Bu liste arşivlenmiş oturumları içermez.
4. SSH bağlantılarını oku. Çağrı: `list_start_targets`.
5. Blokları ayır. Bir blokta `Oturum ismi:` satırı yoksa o blok eksiktir. Bir blokta `Klasör:` satırı yoksa veya değeri `bilinmiyor` ise o blok da eksiktir. Eksik bloğu raporda "başarısız: blok eksik" diye yaz. Öteki blokları işle.

## Eşleştirme

Bir blok, bu login'deki bir oturumla iki koşul doğruysa eşleşir:

1. Oturumun başlığı, bloktaki `Oturum ismi:` değeriyle aynıdır.
2. Oturumun klasörü, bloktaki `Klasör:` değeriyle aynıdır. Klasörde `/.claude/worktrees/` varsa yalnız ondan önceki kısmı karşılaştır.

- Birden çok oturum eşleşirse `lastActivityAt` değeri en yeni olanı seç.
- `list_sessions` makine adı vermez. Bu yüzden eşleştirme makineye bakmaz.
- Bu oturum `list_sessions` sonucunda yoktur. Bu yüzden bu oturum hiçbir blokla eşleşmez.

## Yeni oturumun yeri

Bloğun makinesini şu sırayla bul. İlk uyan kural geçerlidir.

1. `Makine:` değeri bu makinenin adıysa oturumu bu makinede aç.
2. Bir SSH bağlantısının adı `Makine:` değeriyle aynıysa oturumu o bağlantıda aç. Büyük ve küçük harf farkını yok say.
3. SSH bağlantısının adını `/` işaretinden böl. Bir parça `Makine:` değeriyle aynıysa ve böyle tek bağlantı varsa oturumu o bağlantıda aç.
4. Bir SSH bağlantısının `recentFolders` listesinde bloktaki klasör varsa ve böyle tek bağlantı varsa oturumu o bağlantıda aç. Bloktaki klasörün ana repo klasörü de sayılır.
5. Bloktaki klasör bu makinede varsa oturumu bu makinede aç. Bloktaki klasörün ana repo klasörü de sayılır. Kontrol komutu: `test -d '<klasör>'`.
6. Hiçbir kural uymazsa oturumu açma. Raporda "başarısız: SSH bağlantısı bulunamadı" yaz.

`start_session` alanları:

- Oturum bu makinede açılırsa `cwd` bloktaki klasördür.
  - Klasör bir worktree ise ve duruyorsa `use_worktree: false` ver.
  - Klasör bir worktree ise ve durmuyorsa `cwd` ana repo klasörüdür. `use_worktree: true` ver.
  - Klasör bir worktree değilse `use_worktree: false` ver.
  - Klasör yoksa ve ana repo klasörü de yoksa oturumu açma. Raporda "başarısız: klasör yok" yaz.
- Oturum bir SSH bağlantısında açılırsa `target: "ssh"` ver. `host` bağlantının adıdır. `cwd` bloktaki klasördür. `use_worktree: false` ver.
- Her durumda `context: "fresh"` ver.
- `title` bloktaki `Oturum ismi:` değeridir. Sonraki taşıma bu başlıkla eşleşir.
- `prompt` bloğun blok metnidir.
- `background` şu metindir: "Bu oturum başka bir Claude login'inden taşındı. Kullanıcı /oturum panelinden taşıma metnini kopyaladı. Kullanıcı metni bu login'de yapıştırdı. Prompt'taki blok bu oturumun devir notunu ve alt oturumlarını verir. oturum-tasi skill'i bu bloğu işler."

## Kullanıcı yapıştırdı

Kullanıcı taşıma metnini yapıştırarak blokların açılmasını istedi. Bu yüzden `start_session` çağrısında `initiation: "user_asked"` ver.

### Tek ana blok

Bu oturum ana bloğun oturumudur.

1. Bu oturumun başlığını ana bloğun `Oturum ismi:` değeri yap. Çağrı: `set_session_title` ile `session_id: "self"`. Başlık zaten aynıysa bu adımı atla.
2. Her doğrudan alt blok için eşleşen oturumu ara.
3. Alt blok bir oturumla eşleşirse o oturuma blok metnini gönder. Çağrı: `send_message`.
4. Alt blok hiçbir oturumla eşleşmezse yeni oturum aç. Çağrı: `start_session`. Bkz. "Yeni oturumun yeri".
5. İlk raporu yaz. Bkz. "Rapor".
6. Ana bloğun `Prompt:` satırını uygula.

Açılan alt oturumların ilk turu bitince Desktop bu oturumu uyandırır. O turda son raporu yaz. O turda `start_session` çağırma.

### İki veya daha çok ana blok

Bu oturum dağıtıcıdır. Dağıtıcı hiçbir bloğun `Prompt:` satırını uygulamaz. Dağıtıcı yalnız dağıtır ve rapor yazar.

1. Her ana blok için eşleşen oturumu ara.
2. Ana blok bir oturumla eşleşirse o oturuma blok metnini gönder. Çağrı: `send_message`.
3. Ana blok hiçbir oturumla eşleşmezse yeni oturum aç. Çağrı: `start_session` ile `wake_when_done: true`.
4. İlk raporu yaz.

Açılan ana oturumların ilk turu bitince Desktop dağıtıcıyı uyandırır. O turda şu adımları uygula:

1. Ailedeki oturumları oku. Çağrı: `list_sessions` ile `linked: true`.
2. Her açılan ana oturum için `startedBy` değeri o oturum olan satırları say. Bu sayı, rapordaki "N alt oturum açtı" değeridir.
3. Her açılan ana oturumu üst düzeye taşı. Çağrı: `detach_session`.
4. Son raporu yaz.

Bu uyanma turunda `start_session` çağırma.

## Başka oturumdan mesaj geldi

Bu oturum, bloğun var olan oturumudur. Başka oturumun mesajıyla başlayan turda yeni oturum açılamaz. Bu yüzden eksik alt oturum için kart öner.

1. Her doğrudan alt blok için eşleşen oturumu ara.
2. Alt blok bir oturumla eşleşirse o oturuma blok metnini gönder. Çağrı: `send_message`.
3. Alt blok hiçbir oturumla eşleşmezse kart öner. Çağrı: `start_session` ile `initiation: "own_initiative"`. `title`, `prompt`, `background` ve `context` alanları "Yeni oturumun yeri" bölümündeki gibidir.
4. Kart `cwd` ve `host` alamaz. Kart bu oturumun klasöründe açılır.
   - Alt bloğun klasörü bu oturumun klasörüyle aynıysa `use_worktree: false` ver.
   - Alt bloğun ana repo klasörü bu oturumun ana repo klasörüyle aynıysa `use_worktree: true` ver.
   - İki klasör farklı repo'daysa kart önerme. Raporda "başarısız: kart başka klasörde açılamaz" yaz.
5. Kısa rapor yaz.
6. Bloğun `Prompt:` satırını uygula.

## Rapor

Rapor, bu oturumun işlediği her bloğu bir satıra yazar. Tek ana blokta bu oturumun kendi bloğu rapora girmez.

| Durum | Ne zaman |
|---|---|
| mesaj gitti (teslim) | `send_message` sonucunda `delivery: delivered` var. |
| mesaj gitti (kuyrukta) | `send_message` sonucunda `delivery: queued` var. |
| mesaj gitti (belirsiz) | `send_message` sonucunda `delivery: unconfirmed` var. |
| kart bekliyor: N | Mesaj giden ana bloğun N alt bloğu bu login'de hiçbir oturumla eşleşmedi. Bu durumu mesaj durumunun arkasına ekle. |
| açıldı, çalışıyor | `start_session` oturumu açtı. Oturumun ilk turu henüz bitmedi. Yalnız ilk raporda kullan. |
| yeni açıldı, N alt oturum açtı | Açılan oturumun ilk turu bitti. Yalnız son raporda kullan. |
| başarısız: sebep | Oturum açılmadı veya mesaj gitmedi. |

Son satır toplamdır: `N oturum: X mesaj, Y yeni, Z başarısız`.

Örnek ilk rapor:

```
Taşıma raporu (ilk)
1. Kart akışı: mesaj gitti (teslim), kart bekliyor: 1
2. Zeta işi: açıldı, çalışıyor
3. Dba işleri: başarısız: SSH bağlantısı bulunamadı
3 oturum: 1 mesaj, 1 yeni, 1 başarısız
```

## Hatalar

- `start_session` hata verirse o bloğu raporda "başarısız: <hata>" diye yaz. Aynı çağrıyı tekrar yapma.
- `send_message` hata verirse o bloğu raporda "başarısız: <hata>" diye yaz. Aynı çağrıyı tekrar yapma.
- Bir araç yüklenmezse o araca bağlı blokları raporda "başarısız: <araç adı> yok" diye yaz.
- `send_message` aracı yoksa `SendMessage` aracını kullan. `to` alanına oturumun `sessionId` değerini yaz.
~~~~

- [ ] **Step 4: Skill metnini lint'le**

Run: `python3 skills/sade-teknik-turkce/scripts/sade-lint.py skills/oturum-tasi/SKILL.md`
Expected: `0 bulgu (0 sert, baseline 0)`.

- [ ] **Step 5: `ALL_SKILLS` listesine ekle**

`install.sh`:

Bul:
```bash
# All skills in this repo. English versions load on demand.
ALL_SKILLS=(adhd-tr humanizer-tr sade-teknik-turkce i-have-adhd humanizer asd-ste100)
```
Değiştir:
```bash
# All skills in this repo. English versions load on demand. oturum-tasi loads when a message
# starts with the transfer marker of the /oturum pane ([oturum:tasima v1]).
ALL_SKILLS=(adhd-tr humanizer-tr sade-teknik-turkce i-have-adhd humanizer asd-ste100 oturum-tasi)
```

- [ ] **Step 6: Testlerin geçtiğini gör**

Run: `cd scripts/tests && python3 -m unittest test_skills`
Expected: `Ran 2 tests`, `OK`.

Run: `scripts/verify.sh`
Expected: `scripts: ok <n> tests` (n bir önceki sayıdan 2 fazla), `verify: 9 ok, 0 failed, 0 skipped`.

- [ ] **Step 7: Kurulum kontrolü**

Run: `./install.sh --check`
Expected: `Skill links` bölümünde `oturum-tasi` bağlı değil diye görünür. Başka fark yoksa çıkış kodu 1 ve fark sayısı 1. Kurulum Task 6'da yapılır.

- [ ] **Step 8: Commit ve push**

```bash
git add scripts/tests/test_skills.py skills/oturum-tasi/SKILL.md install.sh
git commit -m "skills: oturum-tasi reads the /oturum transfer text in another login"
git push -q origin HEAD:main
```
Sonra ana checkout'ta ve `local/machines.md` makinelerinde `git pull -q`.

---

### Task 5: Doküman

**Files:**
- Modify: `docs/oturum_mod.md` ("Toplu devir notu" bölümü, satır 91)
- Modify: `local-mods/oturum/README.md` (satır 42)
- Modify: `README.md` (skill tablosu, `skills/adhd-tr` satırının olduğu tablo)

**Interfaces:**
- Consumes: Task 2-4 davranışı.
- Produces: yok.

- [ ] **Step 1: `docs/oturum_mod.md` kopyalama paragrafını değiştir**

Bul:
```markdown
"Seçilenlerin bilgilerini kopyala" butonu seçili oturumların bilgilerini tek seferde panoya koyar. Her oturum için üç satır yazar: "Oturum ismi:", "Klasör:" ve "Prompt:". Oturumlar arasında boş satır olur. Devir notu henüz listede olmayan oturumda prompt yerine bir uyarı yazar: notlar yazılınca Yenile'ye bas, sonra kopyala. Seçim yokken buton soluk görünür.
```
Değiştir:
```markdown
"Seçilenlerin bilgilerini kopyala" butonu seçili oturumların taşıma metnini panoya koyar. Metin `[oturum:tasima v1]` satırıyla başlar. Her oturum için dört satır yazar: "Oturum ismi:", "Makine:", "Klasör:" ve "Prompt:". Oturumlar arasında boş satır olur. Devir notu olmayan oturumda prompt satırı transcript dosyasının yolunu verir. Notlar yazılınca Yenile'ye bas, sonra kopyala. Seçim yokken buton soluk görünür.

### Başka login'e taşıma

Desktop her login'in oturumlarını ayrı tutar. Bir login'in limiti bitince oturumları öteki login'de görünmez. Taşıma metni bu oturumları alt oturumlarıyla öteki login'e taşır.

1. Eski login'de `/oturum` panelini aç.
2. Taşınacak oturumları seç. "Seçilenlerin bilgilerini kopyala" butonuna bas. Tek oturum için o oturumun "Prompt'u kopyala" butonu da yeter.
3. Yeni login'e geç. Bir oturum aç. Metni yapıştır ve gönder.

- Alt oturumu olan oturumda "Prompt'u kopyala" taşıma metnini kopyalar. Alt oturumu olmayan oturumda yalnız prompt'u kopyalar.
- Alt oturum, onu `start_session` ile açan oturumun altına yazılır. Arşivlenmiş alt oturum yazılmaz. En çok 3 seviye yazılır.
- Metni `oturum-tasi` skill'i işler. Tek oturumluk metinde yapıştırılan oturum o oturum olur ve alt oturumlarını açar. Çok oturumluk metinde yapıştırılan oturum yalnız dağıtır: var olan oturuma mesaj gönderir, olmayanı açar.
- Skill oturumları başlık ve klasörle eşleştirir. Desktop'un oturum listesi makine adı vermez.
- Mesaj alan var olan oturum yeni oturum açamaz. Eksik alt oturumları için kart önerir.
- Skill yapıştırma turunun sonunda ilk raporu yazar. Açılan oturumların ilk turu bitince son raporu yazar. Her oturum bir satırdır.
- SSH makinesindeki oturum için skill Desktop'taki SSH bağlantısını arar. `local/machines.md` içindeki makine adı Desktop'taki bağlantı adıyla aynıysa bağlantı kesin bulunur.
- Taşıma metni en son yazılmış devir notunu taşır. Limiti bitmiş oturum yeni not yazamaz.
```

- [ ] **Step 2: `local-mods/oturum/README.md` kopyalama paragrafını değiştir**

Bul:
```markdown
"Seçilenlerin bilgilerini kopyala" butonu seçili oturumların bilgilerini tek seferde panoya koyar. Her oturum için üç satır yazar: "Oturum ismi:", "Klasör:" ve "Prompt:". Oturumlar arasında boş satır olur. Devir notu henüz listede olmayan oturumda prompt yerine bir uyarı yazar: notlar yazılınca Yenile'ye bas, sonra kopyala. Seçim yokken buton soluk görünür.
```
Değiştir:
```markdown
"Seçilenlerin bilgilerini kopyala" butonu seçili oturumların taşıma metnini panoya koyar. Metin `[oturum:tasima v1]` satırıyla başlar. Her oturum için dört satır yazar: "Oturum ismi:", "Makine:", "Klasör:" ve "Prompt:". Alt oturumlar girintili yazılır. Alt oturumu olan oturumda "Prompt'u kopyala" da taşıma metnini kopyalar. Metni öteki login'de bir oturuma yapıştır: `oturum-tasi` skill'i oturumları açar veya onlara mesaj gönderir. Ayrıntı: `docs/oturum_mod.md`, "Başka login'e taşıma".
```

- [ ] **Step 3: `README.md` skill tablosuna satır ekle**

`README.md` içinde `| \`skills/adhd-tr\` |` ile başlayan tabloyu bul. Tablonun son skill satırından sonra ekle:

```markdown
| `skills/oturum-tasi` | `/oturum` panelinin taşıma metnini işler. Oturumları alt oturumlarıyla başka login'e taşır. |
```

- [ ] **Step 4: Dokümanı lint'le**

Run: `sed -n '/^### Başka login/,/^## /p' docs/oturum_mod.md | python3 skills/sade-teknik-turkce/scripts/sade-lint.py`
Expected: sert bulgu yok. Esnek kipte uyarılar kabul edilir.

- [ ] **Step 5: Commit ve push**

```bash
git add docs/oturum_mod.md local-mods/oturum/README.md README.md
git commit -m "docs: transfer text and the oturum-tasi skill"
git push -q origin HEAD:main
```
Sonra ana checkout'ta ve `local/machines.md` makinelerinde `git pull -q`.

---

### Task 6: Üç makinede kurulum ve skill tetik testi

**Files:** yok (kurulum ve ölçüm).

**Interfaces:**
- Consumes: Task 1-5.
- Produces: üç makinede kurulu mod ve skill. Tetik testinin sonucu.

- [ ] **Step 1: Tam test**

Run: `scripts/verify.sh`
Expected: `verify: 9 ok, 0 failed, 0 skipped`. `oturum-py: ok 91 tests`, `mod-oturum: ok 83/83`.

- [ ] **Step 2: Bu Mac'te kurulum**

Run (ana checkout'ta, `git pull -q` sonrası): `./install.sh`
Sonra: `./install.sh --check`
Expected: çıkış kodu 0. `Skill links` bölümünde `oturum-tasi` bağlı.

- [ ] **Step 3: SSH makinelerinde kurulum**

`local/machines.md` içindeki her makine için:

```bash
ssh <hedef> 'cd <repo yolu> && git pull -q && ./install.sh && ./install.sh --check; echo rc=$?'
```
Expected: her makinede `rc=0`.

- [ ] **Step 4: Skill tetik testi (headless)**

Kurulum skill'i `~/.claude/skills` altına bağladı. Boş bir klasörde iki kez çalıştır:

```bash
T="$(mktemp -d)"
cd "$T" && for i in 1 2; do
  claude -p "$(printf '%s\n\n%s\n%s\n%s\n%s' "[oturum:tasima v1] Bu metni oturum-tasi skill'iyle işle." 'Oturum ismi: Deneme' 'Makine: yok-makine' 'Klasör: /yok/klasor' 'Prompt: devir notu yok. Transcript: bilinmiyor')" \
    --output-format stream-json --verbose --max-turns 2 --allowedTools Skill --disallowedTools Bash Write Edit \
    | grep -c '"skill":"oturum-tasi"'
done
```
Expected: iki çalıştırmada da `1` veya daha büyük bir sayı. Sonuç 0 ise skill description'ını güçlendir ve testi tekrarla. Not: `claude -p` oturumunda Desktop araçları yoktur. Test yalnız skill'in yüklendiğini gösterir.

- [ ] **Step 5: Kullanıcıya durum yaz**

Kurulum sonucunu, tetik testi sonucunu ve Task 7 adımlarını kullanıcıya yaz.

---

### Task 7: Kabul denemesi (kullanıcıyla, iki login)

**Files:** yok.

**Interfaces:**
- Consumes: Task 6 kurulumu.
- Produces: kabul sonucu. Bulunan hatalar yeni task olur.

Kullanıcı her adımı Desktop'ta yapar. Claude sonucu kullanıcının raporundan ve `list_sessions` çıktısından kontrol eder.

- [ ] **Step 1: Tek ana blok.** Eski login'de alt oturumu olan bir ana oturumun "Prompt'u kopyala" düğmesine bas. Yeni login'de boş bir oturuma yapıştır. Beklenen: oturumun başlığı ana bloğun başlığı olur. Alt oturumlar onun altında açılır. İlk rapor ve son rapor gelir.
- [ ] **Step 2: Üç ana blok.** Eski login'de üç oturum seç ve kopyala. Biri yeni login'de aynı başlık ve klasörle var olsun. Beklenen: o oturuma mesaj gider. İkisi yeni açılır ve ilk turdan sonra üst düzeye taşınır. Rapor üç satır ve bir toplam satırıdır.
- [ ] **Step 3: Limiti bitmiş login.** Limiti bitmiş login'de `/oturum` panelini aç ve kopyala. Beklenen: panel açılır ve metin panoya gelir.
- [ ] **Step 4: İkinci yapıştırma.** Step 2'nin metnini aynı login'de ikinci kez bir oturuma yapıştır. Beklenen: yeni oturum açılmaz. Üç oturuma da mesaj gider.
- [ ] **Step 4b: Tek bloklu ikinci yapıştırma.** Step 1'in metnini aynı login'de ikinci kez boş bir oturuma yapıştır. Beklenen: yapıştırılan oturumun başlığı değişmez. Var olan ana oturuma mesaj gider. Alt oturumlara yeni mesaj gitmez. Rapor tek satırdır.
- [ ] **Step 5: Doğrulanmayanları kaydet.** Şu üç gözlemi devir notuna ve gerekirse memory'ye yaz: mesajla uyanan oturumda uygulamanın `start_session` çağrısını engelleyip engellemediği, `detach_session` sonrası alt oturumların ana oturumun altında kalıp kalmadığı, `set_session_title` başlığının transcript'e ve `/oturum` paneline geçip geçmediği.
