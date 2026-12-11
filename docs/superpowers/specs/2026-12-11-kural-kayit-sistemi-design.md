# Kural kayıt sistemi: tasarım

Tarih: 2026-12-11 · Durum: onay bekliyor

## Amaç ve neden

CodeMedic bugün tek bir arızayı tanıyor (`quote-service /quote demo-1`, `QUOTE_DIVIDE_BY_ZERO`) ve tek bir düzeltme biliyor. Kural sabitleri `clinic/repair.py` içinde duruyor ve `store`, `validator`, `publisher`, dashboard ile testler bu sabitlere doğrudan bağlı. Kullanıcının hedefi, CodeMedic'i ileride **başka servislerin hatalarını da gerçekten yakalayan** bir temele dönüştürmek. Bunun ilk adımı, yeni arıza imzalarının ve düzeltmelerin çekirdeğe dokunmadan eklenebilmesi.

## Hedefler

- Her kural `clinic/rules/` altında ayrı bir Python modülü olur. Kayıt sistemi bu modülleri otomatik keşfeder.
- Kural iki katmandan oluşur:
  - **Teşhis** (zorunlu): eşleşme koşulu ile Türkçe/İngilizce kök neden metni. Herhangi bir servis için yazılabilir.
  - **Düzeltme tarifi** (isteğe bağlı): yama, hedef dosyalar, kontrol listesi ve arızayı yeniden üreten test senaryosu.
- Çekirdek (`store`, `validator`, `publisher`, dashboard) hiçbir kural adını, dosya yolunu ya da hata kodunu bilmez. Hepsini kayıt sisteminden alır.
- Mevcut teklif kuralı yeni yapıya davranışı değişmeden taşınır. Mevcut 16 test geçmeye devam eder; yalnızca sabitleri nereden aldıkları değişir.
- Düzeltmesi olmayan bir teşhisin nasıl görüneceğini kanıtlamak için ikinci bir örnek kural eklenir.

## Hedef dışı

- Dış GitHub reposundan kaynak çekip düzeltme doğrulamak. Düzeltme tarifleri şimdilik yalnızca kaynağı imajda olan servisler için çalışır. Bu sonraki adım.
- YAML veya başka bir bildirim formatı.
- Kuralları panelden, API'den ya da veritabanından eklemek.
- Tespit algoritmasını (`detector.py`) değiştirmek.

## Kesinlikle istenmeyenler (anti-hedefler)

- **Worker'ın dışarıdan gelen kodu çalıştırması.** Kurallar ve yamalar imaja gömülü kalır. İş dosyası yalnızca kural kimliği ve parmak izi taşır; worker kuralı kendi kayıt sisteminden bulur. Bugünkü güvenlik modeli aynen korunur.
- **Mevcut SQLite verisinin bozulması.** `quote-empty-v1` kimliği ve parmak izi formülü aynı kalır. Eski olay ve öneri kayıtları "obsolete" durumuna düşmez.

## Kısıtlar

- Validator imajı yalnızca gerekli dosyaları kopyalıyor (`Dockerfile`, `validator` aşaması). `clinic/rules/` de bu listeye eklenmeli. Validator, kural modüllerini içe aktarırken FastAPI uygulamasını ya da `store`'u yüklememeli.
- Validator konteyneri ağsız, salt okunur ve 96 MB bellek sınırıyla çalışıyor. Test senaryosu geçici dizinde alt süreç olarak çalışmaya devam eder.

## Değerlendirilen yaklaşımlar

1. **Her kural bir Python modülü** (seçilen). Karmaşık eşleşmelere izin verir ve güvenlik modelini korur. Eksisi: yeni kural eklemek kod yazmayı ve yeni bir sürüm çıkarmayı gerektirir.
2. **Teşhis için YAML, düzeltme için Python.** Yeni servise kod yazmadan teşhis eklenebilir, ama iki format olur ve YAML zamanla küçük bir dile dönüşür. Gerekirse 1. yolun üstüne sonradan eklenebilir.
3. **Kuralları panelden veya veritabanından eklemek.** Elendi: yalıtılmış worker'ın dışarıdan gelen kodu çalıştırmasını gerektirir.

Kullanıcı 1. yolu seçti.

## Tasarım

### Kural arayüzü: `clinic/rules/base.py`

```python
@dataclass(frozen=True)
class Text:            # iki dilli metin
    tr: str
    en: str

@dataclass(frozen=True)
class Repair:
    target: str                    # yamanın uygulandığı dosya, repo köküne göre ("demo_service/pricing.py")
    before: str                    # hedef dosyanın beklenen hâli
    after: str                     # yamalı hâli
    context: tuple[str, ...]       # testin dayandığı ama değişmeyen dosyalar ("demo_service/api.py")
    sources: tuple[str, ...]       # validator'ın geçici kopyaya aldığı dosyalar (target + context + __init__ vb.)
    checks: dict[str, Text]        # kontrol kimliği → panel etiketi (sıralı)
    run_checks: Callable[[Path], dict[str, bool]]  # geçici kök dizinde kontrolleri çalıştırır
    pr_title: str
    pr_body: str
    # türetilen: fingerprint, diff (aşağıda)

@dataclass(frozen=True)
class Rule:
    id: str
    summary: Text                  # kök neden
    basis: Text                    # kanıtın gerekçesi
    log_code: str                  # kanıt olarak eşleşen log kodu (root_cause.log_code ve paneldeki log çevirisi için)
    matches: Callable[[dict, dict], bool]   # (observation, signals) → bool
    log_message: Text | None = None # bu log kodu için panelde gösterilecek çeviri (bugünkü quoteLog)
    repair: Repair | None = None
    priority: int = 100            # küçük olan önce denenir
```

- `fingerprint` = `sha256("\0".join((rule.id, before, after, *context dosya içerikleri)))`. Teklif kuralında bu, bugünkü formülle birebir aynı değeri verir (tek context dosyası `api.py`). Test bunu sabit bir değerle doğrular.
- `diff`, bugünkü `unified_diff` çıktısının aynısıdır.

### Kayıt sistemi: `clinic/rules/__init__.py`

- `pkgutil.iter_modules` ile paketteki `base` dışındaki modülleri tarar. Her modül `RULE` adında bir `Rule` tanımlar.
- Yükleme sırasında doğrulanır: kimlikler benzersiz olmalı, `Repair.target` `sources` içinde olmalı, `checks` boş olmamalı. Hata varsa uygulama başlarken açık bir hata mesajıyla durur.
- Fonksiyonlar:
  - `all_rules()`
  - `get(rule_id) -> Rule | None`
  - `diagnose(observation, signals) -> Rule | None` (öncelik, sonra kimlik sırasıyla ilk eşleşen)

### Kurallar

- `clinic/rules/quote_empty.py`: bugünkü kural, kimliği `quote-empty-v1`. Bugünkü `CONTRACT` metni ve `run_contract` buraya taşınır. Davranış aynı kalır: `baseline_reproduces_fault`, `candidate_handles_empty_quote`, `positive_quotes_unchanged`.
- `clinic/rules/upstream_timeout.py` (**benim kararım**, ikinci örnek): yalnızca teşhis içerir, düzeltmesi yoktur. Herhangi bir servisten gelen 5xx anomalisi `UPSTREAM_TIMEOUT` log koduyla geliyorsa "bağımlı bir servis zamanında yanıt vermedi" teşhisini koyar. Amaç, kuralın servis adına bağlı olmadığını ve düzeltmesiz teşhisin uçtan uca çalıştığını göstermek. Demo servisine yeni bir arıza eklenmez; bu kural birim ve akış testleriyle sınanır.

### Çekirdekteki değişiklikler

- **`store.update_incident`:** `repair.correlate` yerine `rules.diagnose` kullanılır. `root_cause` şunları içerir:
  - `rule`, `trace_id`, `log_code` (eşleşen logun kodu),
  - `summary` ve `basis` (`{"tr":…, "en":…}` biçiminde),
  - `has_repair` (bool).
- **`store.submit`:** Kural bulunamazsa ya da kuralın `repair`'i yoksa `Conflict("No registered repair matches the observed evidence.")` döner (bugünkü mesaj, dashboard çevirisi hazır). İş dosyası `{"job_id", "rule", "fingerprint"}` olarak kalır. Öneriye `diff`, `target` ve `check_labels` yazılır.
- **`store.proposal`:** Kuralı `job["rule"]` ile bulur. Kural silinmişse ya da parmak izi değişmişse sonuç `obsolete` olur. Kontrol kümesi kuralın `checks` anahtarlarıyla karşılaştırılır.
- **`validator`:** `process_pending`, işin kuralını kendi kayıt sisteminden bulur. Kural yoksa, düzeltmesi yoksa ya da parmak izi uymuyorsa işi atlar. `validate(rule)` şu adımları izler:
  - `sources` dosyalarını geçici dizine kopyalar,
  - imajdaki hedef dosyanın `before` ile aynı olduğunu doğrular,
  - `run_checks(root)` çağırır.

  Sonuç biçimi değişmez.
- **`publisher`:**
  - `publish(incident_id, validation, repair)` imzası kullanılır.
  - `baseline_tree`, `demo_service` dizinine sabitlenmek yerine her yolu (`target` ve `context`) ağaçta dizin dizin yürüyerek bulur.
  - Dal adı `codex/codemedic-{incident}-{fingerprint[:10]}` olarak kalır.
  - PR başlığı ve gövdesi kuraldan gelir.
- **`clinic/repair.py`:** Silinir. Testler `clinic.rules` üzerinden kurala erişir.
- **Dashboard:**
  - `quote-empty-v1` sabit kontrolü kalkar. Kök neden metni `root_cause.summary[lang]` alanından gelir. Eski kayıtlarda bu alan düz metin olabilir; o durumda doğrudan gösterilir.
  - `has_repair === false` ise **Doğrula** düğmesi yerine "Bu teşhis için kayıtlı bir düzeltme yok" (`noRepair`) gösterilir.
  - Yama başlığı `proposal.target` alanından, kontrol etiketleri `proposal.check_labels[lang]` alanından gelir. Eski kayıtlar için bugünkü `checkLabels` eşlemesi yedek olarak kalır.
  - Log mesajı çevirisi (`dashboard.js:209`) de kural kimliğine sabitlenmeyecek şekilde düzenlenir. `root_cause.log_message[lang]` varsa ve log kodu `root_cause.log_code` ile eşleşiyorsa o gösterilir.
  - Eski kayıtlarda `has_repair` yoksa düzeltme varmış gibi davranılır. Bu güvenlidir, çünkü `submit` her durumda kayıt sistemini kontrol eder.
- **`scripts/demo.py`, `scripts/demo_text.py`:** Kontrol kimlikleri değişmediği için yalnızca içe aktarmalar güncellenir.
- **`Dockerfile`:** `validator` aşamasına `COPY clinic/rules clinic/rules` eklenir.
- **README:** "İşleyiş" bölümüne kısa bir "Yeni kural ekleme" alt başlığı eklenir.

### Testler

- Mevcut 16 test, sabitleri `rules.get("quote-empty-v1")` üzerinden alacak şekilde güncellenir.
- Yeni testler:
  - kayıt sistemi kuralları keşfediyor ve yinelenen kimliği reddediyor,
  - teklif kuralının parmak izi bugünkü değerle aynı,
  - `UPSTREAM_TIMEOUT` kuralı başka bir servis adıyla olay açıp teşhis koyuyor,
  - düzeltmesiz teşhiste `proposal` 409 dönüyor,
  - validator bilinmeyen kural kimliği taşıyan işi atlıyor,
  - publisher iç içe dizindeki hedef dosyayı buluyor.
- Uçtan uca: Docker'sız duman testi (API + demo + validator süreçleri ve `scripts.demo --approve`) tekrar çalıştırılır. Docker Desktop açıksa Compose demosu da çalıştırılır.

## İnşacıya bırakılanlar

- Modül içindeki yardımcı fonksiyonların adları ve küçük yapı kararları.
- Kayıt sisteminin önbellekleme şekli (modül seviyesinde bir kez yükleme yeterli).

## Benim kararlarım (kontrol et)

1. İkinci örnek kural, düzeltmesi olmayan `UPSTREAM_TIMEOUT` teşhisi. Demo servisine yeni bir arıza eklenmiyor.
2. `clinic/repair.py` siliniyor; uyumluluk katmanı bırakılmıyor.
3. Kural kimliği ve parmak izi formülü korunuyor, böylece mevcut veriler geçerli kalıyor.
4. Bu belge repoya yazıldı ama commit edilmedi. Commit yalnızca sen istersen yapılacak.
