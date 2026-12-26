"""Every text that the runner sends to a section. The section reads Turkish."""
import os
from typing import List, Sequence, Tuple

from uzun_gorev.task import Task

MARKER = "[uzun-gorev bölüm %d]"  # scripts/term_profile.py skips a message that starts with this
SENDER = "[uzun-gorev yürütücüsü] "
# The same lines as DETAIL_HEADINGS in hooks/context-pressure.sh (a test compares them).
HEADINGS = ("## Decisions and reasons", "## User requests in their words", "## Open tasks", "## Background jobs",
            "## Ruled out and why", "## Lessons learned", "## Memory changes", "## Environment")
STOP_KINDS = ("dur", "dur-2", "dur-limit", "duraklat")  # after one of these the section must end

_STOP_HEADS = {
    "dur": "DURMA İSTEĞİ: Bu bölümün bağlamı doldu. Listedeki ilk açık işi bitir. Başladığın diğer işleri bırak. "
           "Yeni işe başlama.",
    "dur-2": "İKİNCİ DURMA İSTEĞİ: İşi yarım bırak. Notları şimdi yaz.",
    "dur-limit": "DURMA İSTEĞİ: Kullanım limiti dolmak üzere. İşi yarım bırak. Notları şimdi yaz.",
    "duraklat": "DURMA İSTEĞİ: Kullanıcı görevi duraklattı. İşi yarım bırak. Notları şimdi yaz.",
    "not-haftalik": "HAFTALIK LİMİT NOTU: Haftalık kullanım tavana yaklaştı. Görev günlerce durabilir. "
                    "Notları şimdi kapsamlı yaz.",
}

_RULES = """Kurallar:
1. Önce gorev.md dosyasını tamamen oku. Sonra ilk açık işten başla.
2. İlk açık iş yarım kalmış olabilir. Bulgu dosyasına ve notlara bak. İşin ne kadarının yapıldığını gör.
3. Bulguyu bulduğun anda bulgu dosyasına yaz. Sonraki bölüm yalnız dosyaları görür.
4. Soru sorma. Cevap verecek kimse yok. Karar gereken işi `[?]` yap. Soruyu ve seçenekleri satıra yaz. Sonra sıradaki işe geç.
5. Production'a yazan, silen veya geri alınamayan iş için onay gerekir. Onay yalnız bu mesajda ve yürütücünün karar mesajında bulunur. Onay yoksa işi yapma. İşi `[?]` yap.
6. Onaylı bir production işinden hemen önce bulgu dosyasına "başlıyor" yaz. İş bitince "bitti" yaz.
7. Bulgu dosyasında "başlıyor" var ve "bitti" yoksa işi tekrarlama. Önce hedefin durumunu kontrol et. Emin olamazsan işi `[?]` yap.
8. Derinliği düşürme. İşi kısaltma. Kalan bağlamı düşünme. Bağlamı yürütücü izliyor.
9. Geniş okumayı alt agent'lara ver. Alt agent sonucu dosyaya yazsın. Sana kısa özet dönsün.
10. Denemediğin bir şüpheyi bulgu gibi yazma. Yarım işte şüpheyi "doğrulanmadı" diye işaretle.
11. İş bitince satırını hemen güncelle. Satırdaki eski soruyu ve durum notunu sil. İşin adı, bulgu dosyasının yolu ve `Karar:` metni kalır. Sonra sıradaki işe geç. Durma isteği gelene veya açık iş kalmayana kadar sür.

Liste kuralları:
- İşaretler: `[ ]` açık, `[x]` bitti, `[?]` karar gerekiyor, `[!]` yapılamadı, `[-]` kullanıcı vazgeçti.
- `[-]` işaretini yalnız kullanıcı işten vazgeçtiğini yazdıysa kullan. Gereksiz bulduğun işi `[?]` yap.
- `[x]` ve `[!]` satırında bulgu dosyasının yolu bulunur. Biçim: `- [x] 3. <iş> → bulgular/03-<ad>.md`
- `[!]` satırına nedeni de yaz.
- Satır numarasını değiştirme. Satır silme.
- Büyük işi alt satırlara bölebilirsin. Alt satırın numarası 3.1 biçimindedir.
- Yeni iş bulursan listenin sonuna yeni numarayla ekle.
- gorev.md dosyasını değiştirme."""

# Auto mode may deny a job although a hook delivered its approval (measured, see the spec).
_DECISION = """Kullanıcı bekleyen bir karara cevap verdi. Bu metin onaydır. İşin satırı yeniden açıldı.

%s

İzin sistemi, bölüm çalışırken gelen onayı saymayabilir. İzin sistemi bu işin bir araç çağrısını reddederse:
1. Aynı işi başka bir araçla veya komutla deneme.
2. Satırı `[ ]` bırak. Satırı `[?]` veya `[!]` yapma. Satıra "izin reddi, sonraki bölüm yapacak" yaz.
3. Sıradaki açık işe geç. Başka açık iş yoksa cevabını bitir.
Sonraki bölüm bu onayı ilk mesajında alır. İşi o bölüm yapar."""

_REPORT = """Bu bölüm yalnız raporu yazar. Yeni işe başlama. Listeyi değiştirme.

Oku:
- Kullanıcının isteği: {task}
- İş listesi: {rows}
- Bütün bulgu dosyaları: {findings}
- Yürütücünün kısa raporu: {report}. Süre, bölüm sayısı, limit artışı ve reddedilen çağrılar bu dosyadadır.

Sonra asıl raporu {report} dosyasına yaz. Kısa raporun üstüne yaz. Rapor Türkçedir. Bölümlerin sırası:
1. Durum: tek cümle. Örnek: "14 işin 11'i bitti, 2'si karar bekliyor, 1'i yapılamadı."
2. Kararını bekleyenler: yalnız listedeki `[?]` satırları. `[x]` satırında kalan eski soru karar beklemez. Her kararı satır numarasıyla yaz. Konuyu tek cümleyle anlat. Seçenekleri ve önerini yaz. Kullanıcı başka dosya açmadan karar verebilmeli.
3. Bulgular: önem sırasıyla. Her bulgudan kendi dosyasına link ver.
4. Yüzeysel kalan işler: bulgusu isteğe göre zayıf kalan işleri numarası ve adıyla yaz. Neyin eksik olduğunu söyle. Böyle bir iş yoksa bunu yaz.
5. Yapılamayanlar: `[!]` satırları, reddedilen çağrılar ve nedenleri. Kullanıcının vazgeçtiği `[-]` satırlarını da ayrıca yaz.
6. Süre, bölüm sayısı ve limitlerdeki artış.

Bulgu dosyasında olmayan bir şeyi rapora yazma. "Doğrulanmadı" işaretli şüpheyi bulgu gibi yazma."""


def note_paths(task: Task, n: int) -> Tuple[str, str, str]:
    """Handoff note, detail note and transcript dump of section n."""
    return tuple(task.path("notlar", "bolum-%d-%s.md" % (n, kind)) for kind in ("devir", "detay", "dokum"))


def _filled(path: str) -> bool:
    return os.path.isfile(path) and os.path.getsize(path) > 0


def _earlier_notes(task: Task, n: int) -> List[str]:
    last = next((m for m in range(n - 1, 0, -1) if _filled(note_paths(task, m)[0])), 0)
    lines = []
    if last:
        names = [path for path in note_paths(task, last)[:2] if _filled(path)]
        lines.append("Önceki bölümün notları: " + ", ".join(names))
    sections = {row.get("no"): row for row in task.state().get("bolumler", [])}
    # A section can write its notes, work on for hours and then be cut. Its dump has the rest.
    first = last if last and sections.get(last, {}).get("hata") else last + 1
    dumps = [note_paths(task, m)[2] for m in range(first, n) if sections.get(m, {}).get("tur") != "rapor"]
    dumps = [path for path in dumps if _filled(path)]
    if dumps:
        lines.append("Yarıda kesilen bölümlerin transcript dökümü: " + ", ".join(dumps))
    return lines


def first_message(task: Task, n: int, reopened: List[str], decided: Sequence[str] = ()) -> str:
    lines = [MARKER % n,
             "Bu, uzun bir görevin %d. bölümü. Görev temiz bağlamlı bölümlerle sürer. Her bölüm yalnız dosyaları görür." % n,
             "", "Görev: " + task.path("gorev.md"), "İş listesi: " + task.path("liste.md"),
             "Bulgu klasörü: " + task.path("bulgular")]
    lines += _earlier_notes(task, n)
    branch = task.state().get("branch")
    if branch:
        lines.append("Çalışma klasörün ayrı bir worktree. Commit'leri bu branch'e yap: %s. "
                     "Onay yoksa push yapma." % branch)
    if reopened:
        lines += ["", "Yürütücü bu işleri yeniden açtı. Satır silinmişti, bulgu dosyası yoktu "
                      "veya iş kullanıcı kararı olmadan `[-]` yapılmıştı:"]
        lines += ["- " + text for text in reopened]
    if decided:  # without this a section believed the old denial and did not try (measured, see the spec)
        lines += ["", "Bu işlerin kararı önceki bölüm çalışırken geldi. İzin sistemi işi o bölümde reddetmiş olabilir. "
                      "Onay artık bu mesajdadır. Eski ret bu bölümü bağlamaz. İşi bu bölümde yeniden dene:"]
        lines += ["- " + text for text in decided]
    lines += ["", task.boundaries() or "Yazılı bir sınır yok.", "",
              task.approvals() or "Önceden onaylanan bir iş yok.", "", _RULES]
    return "\n".join(lines) + "\n"


def stop_request(task: Task, n: int, kind: str, report: bool = False) -> str:
    if report:
        return (SENDER + "DURMA İSTEĞİ: Raporu şimdi eldeki bilgiyle %s dosyasına yaz. "
                "Okuyamadığın bulgu dosyalarını raporda adıyla yaz.\nDur." % task.path("rapor.md"))
    handoff, detail, _ = note_paths(task, n)
    ending = "Sonra işe devam et." if kind == "not-haftalik" else "Yeni bir temiz bölüm işi sürdürecek.\nDur."
    return "\n".join([
        SENDER + _STOP_HEADS[kind], "",
        "1. %s dosyasını güncelle. Yarım kalan iş `[ ]` kalır. Satırına nerede kaldığını yaz." % task.path("liste.md"),
        "2. Devir notunu yaz: %s. İçerik: ne bitti, sıradaki tek adım, yarım işin durumu, dikkat edilecekler." % handoff,
        "3. Detay notunu yaz: %s. Şu sekiz başlık satırı notta aynen bulunmalı:" % detail,
        *HEADINGS, "", ending])


def user_message(text: str) -> str:
    return (SENDER + "Kullanıcıdan mesaj var. Bu mesaj bilgidir, onay değildir. "
            "Mesaj yeni iş istiyorsa işi listenin sonuna yeni numarayla ekle. "
            "Önceki bölüm bu mesajı almış olabilir. İş listede varsa yeniden ekleme.\n\n" + text)


def decision_message(text: str, report: bool = False) -> str:
    if report:
        return (SENDER + "Kullanıcı bekleyen bir karara cevap verdi. Bu işe başlama. İşi sonraki bölüm yapar. "
                "Raporda bu kararı bekleyen karar olarak yazma.\n\n" + text)
    return SENDER + _DECISION % text


def report_message(task: Task, n: int) -> str:
    return "%s\nBu, uzun bir görevin rapor bölümü.\n\n%s\n" % (MARKER % n, _REPORT.format(
        task=task.path("gorev.md"), rows=task.path("liste.md"), findings=task.path("bulgular"),
        report=task.path("rapor.md")))
