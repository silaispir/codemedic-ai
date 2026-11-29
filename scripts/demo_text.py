"""User-facing messages for the scripted demo."""

TEXT = {
    "warmup": ("Önce 14 başarılı istek gönderildi.", "Warm-up: 14 successful HTTP requests."),
    "quote_error": (
        "Adet {quantity}: HTTP {expected} ve kayıt bekleniyordu. Yanıt HTTP {received} ({telemetry}).",
        "Quantity {quantity}: expected HTTP {expected} and accepted telemetry, got HTTP {received} ({telemetry}).",
    ),
    "ungrouped": (
        "İki HTTP 500 yanıtı aynı olayda bulunamadı.",
        "The two HTTP 500 responses did not correlate to one incident.",
    ),
    "missing_cause": (
        "Açık olay veya olası hata nedeni bulunamadı.",
        "Expected an open incident with a correlated root-cause hypothesis.",
    ),
    "incident": (
        "Olay {incident}: {count} anomali. İki HTTP 500 hatası aynı olaya bağlandı (panel verisine kadar {ms} ms).",
        "Incident {incident}: {count} anomalies; both HTTP 500 responses correlated ({ms} ms to API readback).",
    ),
    "cause": (
        "Olası neden: İstekte adet sıfır olduğu için fiyat hesabı sıfıra bölme hatası verdi.",
        "Likely cause: The pricing calculation divided by zero because the request quantity was zero.",
    ),
    "no_recovery": (
        "Üç başarılı isteğin ardından olay toparlandı olarak işaretlenmedi.",
        "The incident did not recover after three successful requests.",
    ),
    "recovery": (
        "Sonraki üç istek başarıyla yanıtlandı. Trafik normale döndü.",
        "Three successful requests followed. Traffic recovered.",
    ),
    "passed": ("Geçti", "Passed"),
    "failed": ("Başarısız", "Failed"),
    "baseline_reproduces_fault": (
        "Eski kod sıfır adetle HTTP 500 hatası veriyor",
        "Original code returns HTTP 500 for zero quantity",
    ),
    "candidate_handles_empty_quote": (
        "Önerilen kod sıfır adedi HTTP 422 ile reddediyor",
        "Proposed code rejects zero quantity with HTTP 422",
    ),
    "positive_quotes_unchanged": (
        "Geçerli tekliflerin fiyatı aynı kalıyor",
        "Valid quotes retain the same price",
    ),
    "elapsed": ("İzole test süresi: {ms} ms.", "Isolated validation: {ms} ms."),
    "approved": ("Onay kaydedildi.", "Approval recorded."),
    "awaiting": (
        "Sonucu incelemek veya onaylamak için panelde Olaylar bölümüne git.",
        "Open Incidents in the console to review or approve the change.",
    ),
    "dashboard": ("Panel: {url}", "Dashboard: {url}"),
    "test_failure": ("İzole test tamamlanamadı: {state}.", "Isolated test could not complete: {state}."),
    "obsolete": ("düzeltme değişti", "repair changed"),
    "expired": ("zaman aşımı", "timed out"),
    "timeout": ("İzole test için bekleme süresi doldu.", "Timed out waiting for isolated validation."),
    "http_error": ("Sunucu HTTP {status} döndürdü.", "The server returned HTTP {status}."),
    "network_error": (
        "Servislere ulaşılamadı. CodeMedic AI’ın çalıştığını kontrol et.",
        "Could not reach the services. Check that CodeMedic AI is running.",
    ),
    "error": ("Demo başarısız: {message}", "Demo failed: {message}"),
}


def translate(language: str, key: str, **values) -> str:
    return TEXT[key][language == "en"].format(**values)
