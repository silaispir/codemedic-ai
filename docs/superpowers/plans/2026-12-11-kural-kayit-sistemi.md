# Kural Kayıt Sistemi Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Amaç:** `clinic/repair.py` içindeki tek kuralı, `clinic/rules/` altında otomatik keşfedilen, teşhis ve isteğe bağlı düzeltmeden oluşan kurallara dönüştürmek.

**Mimari:** Kurallar `clinic/rules/base.py` içindeki `Rule` ve `Repair` dataclass'larıyla tanımlanır. Kayıt sistemi `clinic/rules/__init__.py` içindedir. Store, validator, publisher ve dashboard kural ayrıntılarını yalnızca kayıt sisteminden ya da öneri ve kök neden kayıtlarından okur.

**Teknoloji:** Python 3.13, FastAPI, pytest, vanilla JS, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-11-kural-kayit-sistemi-design.md`

## Genel Kısıtlar

- Commit ve push **yalnızca kullanıcı isterse** yapılır. Commit mesajlarına Claude co-author satırı eklenmez.
- `quote-empty-v1` kimliği ve parmak izi korunur. Değer `ca273f5abd51495881732cfb53a1cf47aa87c2f3d89db08d0bd352aed8acb844` olarak kalmalı.
- İş dosyası biçimi `{"job_id", "rule", "fingerprint"}` olarak kalır. Worker kod ya da yama almaz.
- `clinic/rules` paketi `clinic.store`, `clinic.api` veya `fastapi` içe aktarmaz; validator imajında çalışmalı.
- Testler: `<venv>\Scripts\python.exe -m pytest -q -p no:cacheprovider` (proje kökünden).

## İnceleme Odağı

1. **Eski SQLite kayıtları.** `root_cause.summary` düz İngilizce metin olabilir ve `has_repair` bulunmayabilir. Panel çökmemeli, öneri akışı çalışmalı. Test: Görev 3, `test_legacy_root_cause_still_submits`.
2. **Bilinmeyen kural kimliği taşıyan iş ya da öneri.** Kural silinmişse validator işi atlamalı, öneri `obsolete` olmalı. Testler: Görev 4 `test_validator_skips_unknown_rule`, Görev 3 `test_proposal_for_removed_rule_is_obsolete`.
3. **İki kuralın aynı gözleme eşleşmesi.** Küçük `priority` kazanmalı, eşitlikte kimlik sırası belirleyici olmalı. Test: Görev 1, `test_diagnose_prefers_priority_then_id`.
4. **Hatalı kural modülü** (yinelenen kimlik ya da `target` `sources` içinde değil). Uygulama açık bir `RuleError` ile durmalı. Test: Görev 1, `test_registry_rejects_invalid_rules`.
5. **Windows CRLF.** Kaynak dosya CRLF ile okunursa `before` karşılaştırması bozulmamalı. Teklif kuralında `ADAPTER` zaten `eol=lf`; publisher'daki CRLF toleransı korunur. Mevcut publisher testleri bunu kapsar.

---

### Görev 1: Kural arayüzü ve kayıt sistemi

**Dosyalar:**
- Oluştur: `clinic/rules/__init__.py`, `clinic/rules/base.py`
- Test: `tests/test_rules.py`

**Arayüzler:**
- Üretir:
  - `Text(tr: str, en: str)` ve `as_dict() -> dict[str, str]`
  - `Repair(target, before, after, context: tuple[str, ...], sources: tuple[str, ...], checks: dict[str, Text], run_checks: Callable[[Path], dict[str, bool]], pr_title: str, pr_body: Text)`
  - `Rule(id, summary: Text, basis: Text, log_code: str, matches: Callable[[dict, dict], bool], log_message: Text | None = None, repair: Repair | None = None, priority: int = 100)`
  - `Rule.fingerprint -> str | None`: düzeltme yoksa `None`, varsa `sha256("\0".join((id, before, after, *context içerikleri)))`. Context içerikleri proje kökünden (`Path(base.__file__).parents[2]`) `utf-8` ile okunur.
  - `Rule.diff -> str | None`: bugünkü `unified_diff` biçimi, `a/{target}` → `b/{target}`.
  - `class RuleError(Exception)`
  - `rules.all_rules() -> tuple[Rule, ...]`, `rules.get(rule_id: str) -> Rule | None`, `rules.diagnose(observation: dict, signals: dict) -> Rule | None`
  - `rules.build_registry(candidates: Iterable[Rule]) -> dict[str, Rule]`: doğrular; yinelenen kimlikte, `target not in sources` durumunda ya da boş `checks` olduğunda `RuleError` fırlatır.
  - Modül seviyesinde `_REGISTRY: dict[str, Rule]`. İçe aktarmada `pkgutil.iter_modules` ile `base` dışındaki modüllerin `RULE` değerlerinden oluşturulur. Testler bunu `monkeypatch` ile değiştirir.

- [ ] **Adım 1: Başarısız testleri yaz** (`tests/test_rules.py`). Kurallar testin içinde `Rule(...)` ile kurulur:
  - `test_registry_rejects_invalid_rules`: aynı kimlikli iki kural → `pytest.raises(RuleError)`; `target` `sources` içinde değil → `RuleError`.
  - `test_diagnose_prefers_priority_then_id`: her zaman eşleşen `b` (priority 10) ve `a` (priority 100) → `diagnose` sonucu `b`. Priority eşitse → `a`. Hiç eşleşme yoksa → `None`.
  - `test_rule_without_repair_has_no_fingerprint`: `Rule(..., repair=None).fingerprint is None`.
- [ ] **Adım 2: Testleri çalıştır.** Beklenen: `ModuleNotFoundError: clinic.rules`.
- [ ] **Adım 3: `base.py` ve `__init__.py` dosyalarını yaz.** `diagnose`, `sorted(_REGISTRY.values(), key=lambda r: (r.priority, r.id))` sırasıyla ilk eşleşeni döndürür.
- [ ] **Adım 4: Testleri çalıştır.** Beklenen: 3 passed.

### Görev 2: Teklif kuralını ve teşhis-only kuralı taşı

**Dosyalar:**
- Oluştur: `clinic/rules/quote_empty.py`, `clinic/rules/upstream_timeout.py`
- Test: `tests/test_rules.py`

**Arayüzler:**
- Tüketir: Görev 1'in `Rule`, `Repair`, `Text` tipleri.
- Üretir:
  - `quote_empty.RULE`:
    - `id="quote-empty-v1"`, `log_code="QUOTE_DIVIDE_BY_ZERO"`
    - `matches`: bugünkü `repair.correlate` mantığı.
    - `target="demo_service/pricing.py"`, `context=("demo_service/api.py",)`, `sources=("demo_service/__init__.py", "demo_service/api.py", "demo_service/pricing.py")`
    - `checks`: bugünkü üç kimlik aynı sırayla. Etiketler `scripts/demo_text.py` içindeki Türkçe/İngilizce metinlerdir.
    - `run_checks(root)`: bugünkü `validator.validate` gövdesindeki baseline → normal → after → empty → normal akışı. `CONTRACT` ile `run_contract` bu modüle taşınır. Hedef dosyayı `before` / `after` ile kendisi yazar.
    - `summary`, `basis`, `log_message`: panelin `quoteCause`, `quoteBasis` ve `quoteLog` çevirilerinden alınır.
    - `pr_title="Handle empty quote quantities"`. `pr_body.en`, bugünkü publisher gövdesindeki iki cümledir.
  - `upstream_timeout.RULE`:
    - `id="upstream-timeout-v1"`, `log_code="UPSTREAM_TIMEOUT"`, `repair=None`
    - `matches`: `"error" in signals` ve logların herhangi birinde `level == "error"` ile `code == "UPSTREAM_TIMEOUT"` var. Servis, rota ve sürüm şartı yok.
    - `summary.tr`: "Bağımlı bir servis zamanında yanıt vermedi."

- [ ] **Adım 1: Başarısız testleri yaz.**
  - `test_quote_rule_keeps_fingerprint`: `rules.get("quote-empty-v1").fingerprint == "ca273f5abd51495881732cfb53a1cf47aa87c2f3d89db08d0bd352aed8acb844"`.
  - `test_quote_rule_diff_matches_previous`: diff içinde `+    if quantity <= 0:` ve `--- a/demo_service/pricing.py` geçiyor.
  - `test_registry_discovers_both_rules`: `{r.id for r in rules.all_rules()} == {"quote-empty-v1", "upstream-timeout-v1"}`.
  - `test_upstream_rule_matches_any_service`: `service="billing"` ve `UPSTREAM_TIMEOUT` error logu ile `diagnose(obs, {"error": {...}}).id == "upstream-timeout-v1"`. Error sinyali yoksa → `None`.
  - `test_quote_rule_checks_pass_in_temp_copy`: `sources` dosyaları `tmp_path`'e kopyalanır, `run_checks(tmp_path)` sonucu üç kontrolün hepsi `True`.
- [ ] **Adım 2: Testleri çalıştır.** Beklenen: FAIL (`get` → `None`).
- [ ] **Adım 3: İki modülü yaz.**
- [ ] **Adım 4: Testleri çalıştır.** Beklenen: 8 passed.

### Görev 3: Store'u kayıt sistemine bağla

**Dosyalar:**
- Değiştir: `clinic/store.py` (`update_incident` :103-143, `proposal` :181-211, `submit` :221-235)
- Test: `tests/test_flow.py`

**Arayüzler:**
- Tüketir: `rules.diagnose`, `rules.get`, `Rule.fingerprint`, `Rule.diff`.
- Üretir:
  - `root_cause = {"rule", "log_code", "trace_id", "summary": {"tr","en"}, "basis": {"tr","en"}, "log_message": {"tr","en"} | None, "has_repair": bool}`
  - Öneri yükü ek alanlar taşır: `"target": str`, `"check_labels": {kimlik: {"tr","en"}}`.

- [ ] **Adım 1: `tests/test_flow.py` dosyasını güncelle ve yeni testleri yaz.**
  - Yardımcı ayarlamalar:
    - `from clinic import repair` yerine `from clinic import rules`; `QUOTE = rules.get("quote-empty-v1")`.
    - `repair.ERROR_CODE` yerine `QUOTE.log_code`; `repair.CHECKS` yerine `tuple(QUOTE.repair.checks)`.
    - `test_stale_validation_is_not_reused`: `monkeypatch.setitem(rules._REGISTRY, QUOTE.id, replace(QUOTE, repair=replace(QUOTE.repair, after=QUOTE.repair.after + "\n")))`.
  - Yeni testler:
    - `test_diagnosis_without_repair_rejects_proposal`: 12 başarılı istek ve ardından `service="billing"`, `route="/charge"`, `code="UPSTREAM_TIMEOUT"`, status 500 olan bir istek → `root_cause.rule == "upstream-timeout-v1"`, `has_repair is False`, `summary["tr"]` dolu. `POST .../proposal` → 409.
    - `test_proposal_for_removed_rule_is_obsolete`: Öneri oluşturulduktan sonra `monkeypatch.delitem(rules._REGISTRY, "quote-empty-v1")` → detay `validation.state == "obsolete"`.
    - `test_legacy_root_cause_still_submits`: Olay oluşturulduktan sonra SQLite'taki `root_cause` eski biçimle değiştirilir (`{"rule": "quote-empty-v1", "log_code": ..., "trace_id": ..., "summary": "text", "basis": "text"}`) → `POST .../proposal` 202 döner ve `diff` alanı içerir.
- [ ] **Adım 2: Testleri çalıştır.** Beklenen: yeni testler FAIL.
- [ ] **Adım 3: `store.py` dosyasını güncelle.**
  - `submit`, kuralı `rules.get(incident["root_cause"]["rule"])` ile bulur. Kural yoksa ya da `repair` yoksa `Conflict("No registered repair matches the observed evidence.")` fırlatır.
  - `proposal`, `rules.get(job["rule"])` sonucu `None` ise ya da parmak izi farklıysa `obsolete` döner.
- [ ] **Adım 4: Tüm testleri çalıştır.** Beklenen: hepsi geçer. Publisher testleri Görev 5'e kadar `clinic.repair` içe aktarmaya devam eder; bu yüzden `repair.py` Görev 5'te silinir.

### Görev 4: Validator'ı kayıt sistemine bağla

**Dosyalar:**
- Değiştir: `clinic/validator.py`, `Dockerfile` (validator aşamasına `COPY clinic/rules clinic/rules`)
- Test: `tests/test_flow.py`

**Arayüzler:**
- Tüketir: `rules.get`, `Repair.sources`, `Repair.run_checks`, `Rule.fingerprint`.
- Üretir: `validate(rule: Rule) -> dict` (sonuç biçimi değişmez), `process_pending(queue: Path) -> None`.

- [ ] **Adım 1: Başarısız testi yaz.** `test_validator_skips_unknown_rule`: Kuyruğa `{"job_id": uuid4().hex, "rule": "missing", "fingerprint": "x"}` yazılır, `process_pending` çağrılır → `.result.json` oluşmaz. Ayrıca mevcut `test_review_requires_isolated_contract_result` geçmeye devam etmeli.
- [ ] **Adım 2: Testi çalıştır.** Beklenen: FAIL ya da hata. Mevcut kod sabit `RULE_ID` ile karşılaştırdığı için test zaten geçebilir; geçerse adım 3 sonrasında da geçtiğini doğrula.
- [ ] **Adım 3: `validator.py` dosyasını güncelle.**
  - `validate(rule)`: proje kökünden `rule.repair.sources` dosyalarını geçici dizine kopyalar. İmajdaki `target` içeriği `before` ile aynı değilse `ValueError` fırlatır. Ardından `checks = rule.repair.run_checks(root)` çağırır.
  - Bilinen hata türleri (`OSError`, `ValueError`, `SubprocessError`) yakalanır. Bu durumda kontrollerin hepsi `False` olur ve `detail` alanı bugünkü metinle doldurulur.
  - `process_pending`, işi `{"job_id", "rule", "fingerprint"}` eşitliği ve `rule.repair is not None` koşuluyla kabul eder.
- [ ] **Adım 4: Tüm testleri çalıştır.** Beklenen: hepsi geçer.

### Görev 5: Publisher'ı genelleştir ve `repair.py`'yi kaldır

**Dosyalar:**
- Değiştir: `clinic/publisher.py`, `clinic/api.py:130-136` (`publish` çağrısı)
- Sil: `clinic/repair.py`
- Test: `tests/test_publisher.py`, `tests/test_flow.py` (`FakePublisher.publish` imzası)

**Arayüzler:**
- Tüketir: `Rule`, `Repair`.
- Üretir:
  - `GitHubPublisher.publish(incident_id: str, validation: dict, rule: Rule) -> dict`
  - `baseline_tree(commit_sha, rule) -> str`: `target` ve `context` yollarının her birini ağaçta dizin dizin yürüyerek bulur.
  - `candidate_tree(base_tree, rule) -> str`
  - Dal adı: `f"codex/codemedic-{incident_id}-{rule.fingerprint[:10]}"`.
  - API, kuralı `rules.get(proposal["job"]["rule"])` ile bulur. Kural yoksa 409 döner.

- [ ] **Adım 1: Testleri güncelle ve yeni testi yaz.**
  - Mevcut sahte transport, yolları `QUOTE.repair.target` ve `context` üzerinden kullanacak şekilde güncellenir.
  - `test_publisher_finds_nested_target`: hedefi `services/a/b/pricing.py` olan, `replace` ile türetilmiş bir kural ve bu yolu içeren sahte ağaç → yayımlama başarılı olur ve aday ağaçta `path == "services/a/b/pricing.py"`.
- [ ] **Adım 2: Testleri çalıştır.** Beklenen: FAIL.
- [ ] **Adım 3: Publisher ve API'yi güncelle, `repair.py` dosyasını sil.** PR gövdesi `rule.repair.pr_body.en` ile bugünkü doğrulama cümlesinden oluşur.
- [ ] **Adım 4: Testleri çalıştır ve artık referans kalmadığını kontrol et.** `grep -rn "clinic.repair\|from clinic import repair" .` boş dönmeli.

### Görev 6: Dashboard, betikler ve README

**Dosyalar:**
- Değiştir: `clinic/static/dashboard.js` (:209, :243, :279, :337-341), `README.md` ("İşleyiş" altına "Yeni kural ekleme"), gerekiyorsa `scripts/demo.py`

**Arayüzler:**
- Tüketir: Görev 3'ün `root_cause` ve öneri alanları.

- [ ] **Adım 1: `dashboard.js` dosyasını güncelle.**
  - Yardımcı `localized(value)`: değer metinse olduğu gibi, nesneyse `value[ui.lang] ?? value.en` döner.
  - Kök neden ve gerekçe `localized(root.summary)` / `localized(root.basis)` ile gösterilir. Hiçbiri yoksa `t("noCause")`.
  - Log satırı: `root.log_message` varsa ve `log.code === root.log_code` ise `localized(root.log_message)` gösterilir.
  - `repairSection`: `record.root_cause.has_repair === false` ise yalnızca `t("noRepair")` gösterilir, düğme eklenmez.
  - Yama başlığı `proposal.target ?? "demo_service/pricing.py"` ile oluşturulur.
  - Kontrol etiketi: önce `proposal.check_labels?.[name]`, sonra `checkLabels`, en son kimliğin kendisi.
  - `ui.lang` gerçek dil değişkeninin adı değilse, dosyadaki dil değişkeni kullanılır.
- [ ] **Adım 2: README'ye "Yeni kural ekleme" bölümünü yaz.** 5-8 satır olacak:
  - `clinic/rules/<ad>.py` içinde `RULE = Rule(...)` tanımlanır.
  - Düzeltme isteğe bağlıdır.
  - `sources` imajda bulunmalıdır.
  - `pytest` çalıştırılır.
- [ ] **Adım 3: Tam doğrulama.**
  - `pytest -q`. Beklenen: 16'nın üzerinde test, hepsi geçer.
  - Docker'sız duman testi: API (18765), demo (18766) ve validator süreçleri, ardından `scripts.demo --approve`. Beklenen: üç kontrolün hepsi "Geçti", çıkış kodu 0.
  - Tarayıcıda panel: olay detayında Türkçe kök neden metni, yama başlığı ve kontrol etiketleri görünür.
  - Docker çalışıyorsa `docker compose config --quiet` ve `Start-CodeMedic.cmd demo`.
