# CodeMedic AI

CodeMedic AI, HTTP telemetrisi ve yapılandırılmış loglardan olay açan bir yazılım güvenilirliği MVP’sidir. Örnek fiyat teklifi servisindeki bir arızayı tespit eder, ilgili logu aynı istekle eşleştirir ve kayıtlı düzeltmeyi ayrı bir konteynerde sınar. Bir inceleyici düzeltmeyi onayladıktan sonra, yapılandırılmış GitHub deposunda taslak PR açabilir.

![CodeMedic AI dashboard. Demo trafiği, olay kanıtları, regresyon kontrolleri ve onay.](docs/dashboard.png)

## Başlatma ve demo

Windows’ta `Start-CodeMedic.cmd` dosyasına çift tıklayın. Docker Desktop ve servisler hazır olduğunda dashboard tarayıcıda açılır. Bir demo oluşturup dashboard’u açmak için PowerShell’de `.\Start-CodeMedic.cmd demo` çalıştırın. Bu iki seçenek Windows’ta Docker Desktop kullanır.

Elle başlatmak için Docker Compose v2 veya üzeri ve Python 3.13 gerekir. Aşağıdaki komutları proje dizininden Windows PowerShell’de çalıştırın.

```powershell
docker compose up --build --wait
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m scripts.demo
```

macOS ve Linux’ta sanal ortamın Python yolu `.venv/bin/python` olur.

[Güvenilirlik paneli](http://127.0.0.1:8765/) · [OpenAPI arayüzü](http://127.0.0.1:8765/docs) · [Örnek servis](http://127.0.0.1:8766/quote)

Panel Türkçe açılır. Üstteki **Dil** menüsünden İngilizceyi seçebilirsiniz. Seçim tarayıcıda saklanır. Terminal demosu için İngilizce çıktı `--lang en` ile alınabilir.

1. Betik 14 başarılı istek gönderir ve ardından `quantity=0` ile iki HTTP 500 yanıtı üretir. Her iki isteğin telemetrisini alıp aynı olaya bağlandıklarını kontrol eder.
2. Sonraki üç başarılı istek, trafiği toparlandı olarak işaretler. Betik izole test isteğini sıraya alır ve sonucu bekler.
3. Panelde **Olaylar** bölümünden en son olayı açın. **Olası neden** ve **Kanıtlar** bölümleri hatanın nedenini ve ilgili logları gösterir. **Kod değişikliğini göster** ile yamayı inceleyin. Yerel demo için **İnceleme anahtarı** alanına `local-demo-review` yazıp **Onayla** veya **Reddet** seçin. Onayı komut satırından vermek için betiği `--approve` ile çalıştırabilirsiniz.

Betik yeniden çalıştırıldığında yeni iz ve olay kayıtları oluşturur. `docker compose down` servisleri durdurur ve demo geçmişini disk üzerinde tutar. Varsayılan portlar doluysa `.env.example` dosyasını `.env` olarak kopyalayıp `CODEMEDIC_PORT` ve `CODEMEDIC_DEMO_PORT` değerlerini değiştirin. Betiğe karşılık gelen URL’leri `--clinic` ve `--service` ile verin. Özel bir inceleyici anahtarı kullanıyorsanız aynı değeri betiğin ortamında `CODEMEDIC_REVIEW_KEY` olarak tanımlayın.

## İşleyiş

```mermaid
flowchart LR
    DEMO["Örnek fiyat teklifi servisi"] -->|Ölçüm ve yapılandırılmış log| API["FastAPI"]
    API --> DB[("SQLite")]
    API --> DETECT["Kayan pencere ve olay korelasyonu"]
    DETECT --> API
    API -->|Sabit kural ve iş kimliği| QUEUE["Doğrulama kuyruğu"]
    QUEUE -->|Test isteği| WORKER["Ağsız test konteyneri"]
    WORKER -->|Test sonucu| QUEUE
    API <--> UI["Dashboard ve inceleyici"]
    API -->|Açık onay ve yayımlama isteği| PR["GitHub taslak PR"]
```

- **Toplama.** `POST /api/telemetry`, servis ve sürüm kimliğini, uç nokta şablonunu, iz kimliğini, işlem süresini, HTTP durumunu ve isteğe ait yapılandırılmış logları kabul eder. `X-Ingest-Key` gerekir. Aynı servis ve iz kimliğinin birebir tekrarı ikinci gözlem oluşturmaz. SQLite olayları, gözlemleri ve inceleme kararlarını kalıcı tutar.
- **Tespit.** Her servis, rota ve sürüm için önceki en fazla 20 anomali olarak işaretlenmemiş gözlem kullanılır. İlk değerlendirme 12 gözlemden sonra başlar. Gecikme için artışın en az 50 ms ve z skorunun en az 3 olması gerekir. HTTP 5xx için istek göstergesi (0 veya 1), önceki 5xx oranıyla Bernoulli varyansı üzerinden karşılaştırılır. Ölçek tabanları sabit örneklerde sıfıra bölmeyi önler.
- **Olay ve kök neden.** Aynı rota ve sürümdeki anomaliler tek aktif olayda toplanır. Üç ardışık anomalisiz ve 5xx olmayan istek olayı toparlandı olarak işaretler. `quote-service /quote demo-1` üzerindeki anormal 5xx ile aynı izdeki `QUOTE_DIVIDE_BY_ZERO` logu bir kök neden hipotezi oluşturur.
- **Doğrulama.** İş dosyası kayıtlı kural kimliği ve kaynak parmak izi taşır. Worker yalnızca kendi imajındaki sabit yama ve testleri kullanır. Geçici bir kopyada arızayı yeniden üretir, adayın sıfır adet için HTTP 422 döndürdüğünü kontrol eder ve dört geçerli fiyat teklifini eski sürümle karşılaştırır. Konteyner ağsız çalışır, ayrıcalıksız kullanıcı ve salt okunur kök dosya sistemi kullanır. Yazılabilir alanı test kuyruğu ve geçici bellek diskidir. Docker soketi ve GitHub anahtarı worker’a bağlanmaz. [Compose konteyner özellikleri](https://docs.docker.com/reference/compose-file/container-spec/)
- **İnceleme.** Geçen kontrol sonucu ve yama dashboard’da görünür. İnceleyici onayı SQLite’a kaydedilir. Adayın parmak izi değiştiğinde yeniden test ve onay gerekir. Örnek servisteki düzeltme yalnızca test kopyasına uygulanır.

### Yeni kural ekleme

Kurallar `clinic/rules/` altında ayrı Python modülleridir ve otomatik keşfedilir. Her modül `RULE = Rule(...)` tanımlar ([örnek teşhis](clinic/rules/upstream_timeout.py), [örnek düzeltme](clinic/rules/quote_empty.py)).

- **Teşhis** zorunludur. Kural; kimlik, `matches(observation, signals)` fonksiyonu, kanıt log kodu ve Türkçe/İngilizce kök neden ile gerekçe metinlerinden oluşur. Herhangi bir servis için yazılabilir. Birden fazla kural eşleşirse küçük `priority` kazanır.
- **Düzeltme** (`Repair`) isteğe bağlıdır. Hedef dosyanın önceki ve sonraki hâlini, testin dayandığı `context` dosyalarını, worker'ın geçici kopyaya aldığı `sources` dosyalarını ve arızayı yeniden üreten `run_checks(root)` fonksiyonunu tanımlar. `sources` içindeki dosyalar imajda bulunmalıdır. Kurallar ve yamalar imaja gömülü kalır; worker kuyruktan yalnızca kural kimliğini ve parmak izini alır.
- Düzeltmesi olmayan bir teşhiste panel kök nedeni gösterir ama doğrulama düğmesi sunmaz.
- Kuralı ekledikten sonra `pytest` çalıştırın. Hatalı bir kural (yinelenen kimlik, `sources` içinde olmayan hedef) uygulama başlarken `RuleError` verir.

## İsteğe bağlı GitHub taslak PR

Varsayılan yerel demoda GitHub yayını kapalıdır. Yayın akışını denemek için:

1. Bu projenin kaynaklarını erişiminiz olan bir GitHub test deposuna koyun. Varsayılan dalda test edilen `demo_service/pricing.py` ve `demo_service/api.py` dosyaları bulunmalıdır.
2. `.env.example` dosyasını `.env` olarak kopyalayın. `CODEMEDIC_GITHUB_REPO` değerini `OWNER/REPO` biçiminde girin. Sadece hedef depoya erişen ve **Contents: read/write** ile **Pull requests: read/write** izinleri olan fine-grained token’ı `CODEMEDIC_GITHUB_TOKEN` değişkenine verin. Alım ve inceleme için farklı anahtarlar seçin. Yayının etkinleşmesi için inceleyici anahtarı en az 24 karakter olmalıdır. [Token izinleri](https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens)
3. `docker compose up --build --wait` komutuyla yapılandırmayı yükleyin ve yeni bir demo çalıştırın. Panelde görünen hedefi kontrol edin, **Onayla** seçin, ardından **Taslak PR aç** düğmesine basın.

Yayın akışı, varsayılan daldaki iki kaynak dosyanın test edilen sürümlerle eşleştiğini denetler. Düzeltmeyi bir yan dalda tek dosyaya uygular ve aynı dal için var olan PR’ı yeniden kullanır. Varsayılan dal ilerlediyse yeni PR açmadan durur. Birleştirme veya dağıtım adımı yoktur. [Git nesneleri ve dallar](https://docs.github.com/en/rest/git/refs) · [Taslak PR uç noktası](https://docs.github.com/en/rest/pulls/pulls#create-a-pull-request)

## Testler ve ölçümler

```powershell
.\.venv\Scripts\python.exe -m pytest -q
docker compose config --quiet
```

29 Kasım 2026’da bu çalışma alanında iki Docker Compose demo koşusu yapıldı. Otomatik testlerde 16 test geçti.

| Ölçüm | Birinci koşu | İkinci koşu |
| --- | --- | --- |
| Toplanan istek | 19 | 19 |
| Olay korelasyonu | 2 HTTP 500, 1 olay | 2 HTTP 500, 1 olay |
| İlk arıza isteğinin başlangıcından dashboard API okumasına | 52,0 ms | 57,1 ms |
| İzole test süresi | 6.705 ms | 7.150 ms |
| İzole regresyon kontrolleri | 3/3 geçti | 3/3 geçti |

Süreler bu iki yerel koşuya aittir. Tarayıcı akışında yama ve kanıtlar görüntülendi, yanlış inceleyici anahtarı reddedildi ve yerel onay kaydedildi. GitHub entegrasyonu API taklidiyle test edildi. Canlı doğrulama için bir hedef depo ve erişim anahtarı gerekir.

MVP’de bir arıza imzası ve bir kayıtlı düzeltme vardır. Kök neden analizi kurala dayanır. Demo gecikmesi servis işleme süresini ölçer, ağ ve telemetri aktarımını kapsamaz. Eşikler bu senaryoda sınandı. Üretim trafiğinde doğruluk, kapasite veya yanlış alarm oranı ölçülmedi. Yerel dashboard tek inceleyici anahtarı kullanır ve genel erişime açılmak üzere tasarlanmamıştır.
