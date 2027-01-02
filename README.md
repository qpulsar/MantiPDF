# MantıPDF

> **"PDF’ye lezzet katan editör."**

![MantıPDF Logo](resources/splash.png)

## 🥟 Nedir?

**MantıPDF**, PDF dosyalarınızı görüntülemenizi, düzenlemenizi ve yönetmenizi sağlayan modern, kullanıcı dostu ve açık kaynaklı bir masaüstü uygulamasıdır. İsmi, sunduğu temel özelliklerin baş harflerinden oluşur:

- **M**anipüle et
- **A**not al (Annotation)
- **N**ot Tut
- **T**asarla
- **İ**ncele

Kısaca: **MANTI** 🥟

---

## ✨ Özellikler

### 🛠️ Manipülasyon
- **PDF Birleştirme:** Bir veya birden fazla PDF'i (çoklu seçim) mevcut belgeye ekleyin. Bozuk/parolalı dosyalar atlanır ve raporlanır.
- **Klasör Birleştirme:** Bir klasördeki (isteğe bağlı alt klasörler dahil) tüm PDF'leri istediğiniz sırada birleştirin.
- **Sürükle-Bırak:** PDF'leri pencereye bırakarak açın veya açık belgeye ekleyin.
- **PDF Bölme:** Dosyaları sayfa sayfa veya belirli aralıklarla (`1-3,5,7-10`) bölün.
- **Sayfa Yönetimi:** Sayfaları döndürün (Sola, Sağa, 180°), boş sayfa ekleyin (komşu sayfa boyutunda) veya onaylı olarak silin.
- **Sayfa Sıralama:** Küçük resimleri sürükleyerek veya Yukarı/Aşağı/En Üst/En Alt butonlarıyla sıralayın.
- **Parolalı PDF:** Şifreli belgeler açılırken parola sorulur; kaydedince parola koruması kalır.

### 🖋️ Not Alma & Çizim
- **Metin işaretleme:** Vurgulama, altını çizme, üstünü çizme; işaret metnin satırlarını izler. Taranmış sayfalarda alan işaretlenir.
- **Metin kutusu ve not:** Doğrudan sayfanın üzerinde yazılır; çok satır ve Türkçe karakter desteği, yazı tipi, boyut, renk, hizalama.
- **Çizim:** Serbest çizim, çizgi, ok, dikdörtgen, elips. `Shift` ile 45° açı, kare ve daire.
- **Damga:** Hazır damgalar (ONAYLANDI, TASLAK, GİZLİ…) veya kendi metniniz.
- **Düzenleme:** Taşıma, boyutlandırma, çizgi uçlarını sürükleme, renk/kalınlık/opaklık, çoğaltma, öne/arkaya alma, çift tıklayarak metni düzenleme.
- **Geri al / Yinele:** Çizimler, sayfa işlemleri ve birleştirme dahil (en fazla 50 adım).

### 🤖 Yapay Zekâ (isteğe bağlı)
- OpenAI, Anthropic, Google Gemini, Kimi ve **gömülü yerel model** (llama.cpp) desteği; sağlayıcılar arası otomatik yedekleme.
- Belge özetleme, PDF ile sohbet (RAG), seçili metni açıklama/çevirme/yeniden yazma.
- Sözleşme analizi, fatura veri çıkarımı, form doldurma önerileri, zaman çizelgesi, belge karşılaştırma, okunabilirlik analizi.
- **Gizlilik:** Belge açmak anahtar zincirini okumaz ve hiçbir yere metin göndermez. Metin, yalnızca siz soru sorduğunuzda veya bir AI işlemi başlattığınızda gönderilir. Yerel model seçiliyken metin bilgisayarınızdan çıkmaz; model çalışmazsa buluta geçilmez.
- Tüm AI istekleri **arka planda** çalışır; arayüz donmaz. API anahtarları işletim sisteminin anahtar zincirinde (Keychain / Credential Manager / Secret Service) saklanır.

### 🎨 Tasarım & Arayüz
- Tek araç çubuğu, solda araçlar, seçime göre değişen özellik çubuğu; açık, koyu ve sistemle uyumlu tema.
- **Belgede arama:** Türkçe büyük/küçük harf duyarsız (`şeker` = `ŞEKER`), satır sonunda bölünen ifadeleri de bulur.
- **İçindekiler paneli:** PDF yer imlerinden bölümlere gitme.
- Son açılan dosyalar, sayfa numarasına gitme, `Ctrl`+tekerlek veya iki parmakla yakınlaştırma, genişliğe/sayfaya sığdırma.
- Retina/HiDPI ekranlarda ve yüksek yakınlaştırmada keskin görüntü; büyük belgelerde yalnızca görünen küçük resimler üretilir.

### 🧱 Kararlılık
- Kaydetme **atomik**tir: belge önce geçici dosyaya yazılır, sonra yerine taşınır. Hata olsa bile orijinal dosya bozulmaz.
- Kaydedilmemiş değişiklikler için çıkışta/yeni belge açarken uyarı.
- Beklenmeyen hatalar uygulamayı kapatmaz; kullanıcıya bildirilir ve log dosyasına yazılır.
- Başarısız açma işlemi açık belgeyi kapatmaz.

---

## 🚀 Kurulum

Son sürümü indirin:

| Sistem | İndir |
|---|---|
| 🪟 Windows 10/11 (64 bit) | [MantiPDF-Setup.exe](https://github.com/qpulsar/MantiPDF/releases/latest/download/MantiPDF-Setup.exe) |
| 🍎 macOS – Apple Silicon (M serisi) | [MantiPDF-macOS-AppleSilicon.dmg](https://github.com/qpulsar/MantiPDF/releases/latest/download/MantiPDF-macOS-AppleSilicon.dmg) |
| 🍎 macOS – Intel | [MantiPDF-macOS-Intel.dmg](https://github.com/qpulsar/MantiPDF/releases/latest/download/MantiPDF-macOS-Intel.dmg) |
| 🐧 Linux (x86_64) | [MantiPDF-Linux.AppImage](https://github.com/qpulsar/MantiPDF/releases/latest/download/MantiPDF-Linux.AppImage) |

---

## 🛡️ Güvenlik ve Kurulum

GitHub üzerinden indirilen sürümler dijital olarak imzalanmadığı için işletim sisteminiz güvenlik uyarısı verebilir. Bu uyarıları aşağıdaki adımlarla kolayca geçebilirsiniz:

###  macOS (Gatekeeper)
Uygulama ilk açılışta engellenirse:
1. Uyarıyı **Bitti** ile kapatın.
2. **Sistem Ayarları > Gizlilik ve Güvenlik** bölümünü açıp aşağı kaydırın.
3. MantiPDF için **Yine de Aç** butonuna basın ve onaylayın.

### 🪟 Windows (SmartScreen)
"Windows bilgisayarınızı korudu" uyarısı alırsanız:
1. Penceredeki **Ek bilgi (More info)** bağlantısına tıklayın.
2. Sağ altta beliren **Yine de çalıştır (Run anyway)** butonuna tıklayın.

### 🐧 Linux (AppImage)
İndirdiğiniz `.AppImage` dosyasını çalıştırmak için izin vermeniz gerekebilir:
```bash
chmod +x MantiPDF-Linux.AppImage
./MantiPDF-Linux.AppImage
```

---

## 🧑‍💻 Kaynak Koddan Çalıştırma

1. **Repoyu Klonlayın:**
   ```bash
   git clone https://github.com/qpulsar/MantiPDF.git
   cd MantiPDF
   ```

2. **Sanal Ortam Oluşturun (Önerilen):**
   ```bash
   python -m venv .venv
   source .venv/bin/activate  # Mac/Linux için
   # .venv\Scripts\activate   # Windows için
   ```

3. **Gereksinimleri Yükleyin:**
   ```bash
   pip install -r requirements.txt
   ```

---

   *(İsteğe bağlı)* Gömülü yerel AI modeli için (C/C++ derleyici gerektirir):
   ```bash
   pip install -r requirements-local-ai.txt
   ```

---

## ▶️ Kullanım

```bash
python main.py                  # boş açılır
python main.py belge.pdf        # belgeyi açar
python main.py a.pdf b.pdf      # a.pdf'i açar, b.pdf'i sonuna ekler
```

### ⌨️ Kısayollar
macOS'ta `Ctrl` yerine `⌘` kullanılır.

| İşlem | Kısayol |
|---|---|
| Aç / Kaydet / Farklı Kaydet | `Ctrl+O` / `Ctrl+S` / `Ctrl+Shift+S` |
| Belgeyi Kapat / Çıkış | `Ctrl+W` / `Ctrl+Q` |
| Yazdır | `Ctrl+P` |
| Yakınlaştır / Uzaklaştır | `Ctrl++` / `Ctrl+-` |
| Sayfa gezinme | `Home` `PgUp` `PgDown` `End` |
| Döndür (sol/sağ) | `Ctrl+Shift+L` / `Ctrl+Shift+R` |
| Boş sayfa ekle / Sayfa sil | `Ctrl+Shift+N` / `Ctrl+Shift+D` |
| Sayfa paneli | `Ctrl+T` |
| Geri al / Yinele | `Ctrl+Z` / `Ctrl+Shift+Z` |
| Kopyala / Yapıştır / Çoğalt | `Ctrl+C` / `Ctrl+V` / `Ctrl+D` |
| Genişliğe / sayfaya sığdır, %100 | `Ctrl+2` / `Ctrl+0` / `Ctrl+1` |
| Sayfaya git | `Ctrl+G` |
| Bul / Sonraki / Önceki | `Ctrl+F` / `F3` / `Shift+F3` |
| Seç, Vurgula, Altını çiz, Üstünü çiz | `V` `H` `U` `K` |
| Not, Metin, Serbest çizim | `N` `T` `P` |
| Çizgi, Ok, Dikdörtgen, Elips, Damga | `L` `A` `R` `E` `S` |
| Seçili nesneyi kaydır / sil | Ok tuşları (`Shift`: 10 pt) / `Delete` |
| Yazmayı bitir / Vazgeç | `Ctrl+Enter` / `Esc` |

### 🪵 Log ve Hata Kayıtları
Sorun bildirirken aşağıdaki klasördeki `mantipdf.log` ve `crash.log` dosyalarını ekleyin:

| Sistem | Konum |
|---|---|
| macOS | `~/Library/Application Support/MantiPDF/MantiPDF/logs/` |
| Windows | `%LOCALAPPDATA%\MantiPDF\MantiPDF\logs\` |
| Linux | `~/.local/share/MantiPDF/MantiPDF/logs/` |

---

## 🧪 Testler

Testler arayüzü ekransız (`offscreen`) çalıştırır; CI'da her üç platformda da derlemeden önce koşar.

```bash
pip install -r requirements-dev.txt
QT_QPA_PLATFORM=offscreen python -m pytest -q tests
```

- `tests/test_pdf_handler.py` – açma/kaydetme/birleştirme/bölme/sayfa taşıma, parolalı ve bozuk dosyalar, render bellek güvenliği.
- `tests/test_gui_smoke.py` – geçmişte çökmeye yol açan senaryolar (seçili nesne varken sayfa silme/kaydetme, birleştirme sonrası sıralama, klasör diyaloğu sıralama vb.).
- `tests/test_annotations.py` – çizim motoru: konum, biçim, döndürülmüş sayfa, geri alma, parola koruması.
- `tests/test_search_outline.py` – arama ve içindekiler paneli.
- `tests/test_editing_gui.py` – bütün araçlar gerçek fare/klavye olaylarıyla, yazdırma ve temalar.

---

## 🗂️ Proje Yapısı

```
main.py                    Giriş noktası: loglama, global hata yakalayıcı, tema, splash
core/
  pdf_handler.py           PDF işlemleri (PyMuPDF) – tek iş parçacığında kullanılmalı
  pdf_annotations.py       Nesneleri okuma/yazma (düz sözlükler, PyMuPDF nesnesi tutulmaz)
  pdf_search.py            Türkçe uyumlu metin arama
  worker.py                Engelleyici işleri (AI/ağ) arka planda çalıştırma
  ai_handler.py            AI sağlayıcıları, yedekleme, asenkron istekler
  pdf_indexer.py           RAG dizinleme (FAISS, tembel import)
  local_ai_manager.py      Yerel GGUF model indirme/yönetimi
  security_manager.py      API anahtarları (keyring)
  professional_handler.py, form_handler.py, structuring_handler.py
gui/
  main_window.py           Ana pencere, menüler, belge yaşam döngüsü
  pdf_viewer.py            Sayfa görüntüleme, çizim araçları, nesne ve metin seçimi
  style_bar.py             Araca/seçime göre değişen özellik çubuğu
  theme.py                 Renkler, stil ve çizgi ikonlar (koddan üretilir)
  find_bar.py              Arama çubuğu
  outline_view.py          İçindekiler paneli
  start_page.py            Belge açık değilken görünen başlangıç ekranı
  thumbnail_view.py        Küçük resimler ve sürükle-bırak sıralama
  ...                      Diyaloglar, yapay zekâ paneli
tests/                     pytest testleri
```

> **Geliştirici notu:** PyMuPDF iş parçacığı güvenli değildir. Belgeden metin/görsel her zaman ana (GUI) iş parçacığında alınmalı, yalnızca saf veri arka plana gönderilmelidir. Yapısal değişikliklerden (silme, taşıma, birleştirme, kaydetme) sonra `MainWindow.refresh_document_views()` çağrılarak eski `Page`/`Annot` referansları bırakılmalıdır. Belgeyi değiştiren her yeni işlem `PDFHandler.edit()` üzerinden yapılmalıdır; geri alma adımı böyle oluşur.

---

## 🛠️ Teknoloji Yığını

Bu proje aşağıdaki teknolojiler kullanılarak geliştirilmiştir:

- **Python 3.10+** (macOS, Windows, Linux)
- **PyQt6:** Güçlü ve modern GUI çerçevesi.
- **PyMuPDF (fitz):** PDF işleme ve render motoru.
- **keyring:** API anahtarlarının güvenli saklanması.
- **LangChain + FAISS, OpenAI / Anthropic / Gemini SDK'ları, llama-cpp-python:** AI özellikleri (isteğe bağlı).
- **PyInstaller + GitHub Actions:** Üç platform için otomatik paketleme (`.dmg`, `.exe` kurulum, `.AppImage`).

---

## 👨‍💻 Geliştirici

**Mehmet Emin Korkusuz**

- 🌐 Web: [korkusuz.gen.tr](https://korkusuz.gen.tr)
- 🐙 GitHub: [@qpulsar](https://github.com/qpulsar)

---

> *MantıPDF, kodlamanın lezzetli halidir.* 🥟 
