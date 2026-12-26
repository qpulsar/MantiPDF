# MantiPDF Görevleri

## 🧱 Kararlılık ve Platform Uyumluluğu (Aralık 2026)

### Giderilen çökme nedenleri
- [x] **Render bellek hatası:** `QImage`, geçici `pix.samples` arabelleğini kopyalamadan kullanıyordu (serbest bırakılmış belleğe erişim). Birleştirme/silme sonrası tüm küçük resimler yeniden çizildiği için en sık bu işlemlerde çöküyordu. → `PDFHandler.fitz_pixmap_to_qimage` ile kopyalanıyor.
- [x] **PyQt6 + yakalanmamış istisna = süreç sonlanması:** Qt olay işleyicilerinden kaçan her Python hatası uygulamayı kapatıyordu. → `main.py` içinde global `sys.excepthook` / `threading.excepthook`, `faulthandler` ve dosya loglama; görüntüleyici olayları ayrıca `try/except` ile sarıldı.
- [x] **Bayat PyMuPDF nesneleri:** Sayfa silme, taşıma, birleştirme ve (aynı dosyaya) kaydetme sonrası seçili `Annot`/`Page` referansları geçersiz kalıyordu. → `PDFViewer._reset_interaction_state`, `MainWindow.refresh_document_views`.
- [x] Kare/dikdörtgen notlara tıklayınca `list(None)` hatası (köşe noktası olmayan nesneler "çizgi" sayılıyordu).
- [x] Klasör birleştirme diyaloğunda sıralama: `QListWidget.clear()` ile silinen öğeler yeniden ekleniyordu (C++ nesnesi silinmiş). → `takeItem()`.
- [x] Küçük resim sürükle-bırak: Qt sürükleme döngüsü içindeyken liste yeniden kuruluyor ve sürüklenen öğe siliniyordu. → Bırakma ertelendi, Qt'ye taşıma yapılmadığı bildiriliyor.
- [x] Başarısız "Aç" işlemi önce mevcut belgeyi kapatıyordu. → Yeni belge başarıyla açılmadan eski kapatılmıyor.
- [x] Tek sayfa kalınca silme, kaydedilemeyen 0 sayfalı PDF üretiyordu. → Son sayfa korunuyor.
- [x] AI çağrıları arayüz iş parçacığını kilitliyordu ("yanıt vermiyor"). → `core/worker.py` ile arka plan; PyMuPDF erişimi yalnızca ana iş parçacığında.
- [x] `ai_handler.py` içinde eksik `import os` (yerel model çağrısında `NameError`).

### Mantık hataları
- [x] Sayfayı aşağı/en alta taşıma çalışmıyordu (`fitz.move_page` "öncesine ekle" semantiği).
- [x] Döndürülmüş sayfalar iki kez döndürülerek gösteriliyordu; döndürülmüş sayfalarda not koordinatları düzeltildi.
- [x] Menüdeki düzenleme araçları hiç etkinleşmiyordu; menü + araç çubuğundaki çift kısayollar Qt'de "belirsiz" sayılıp çalışmıyordu.
- [x] Seçim modunda metin seçimi (AI menüsü) hiç tetiklenmiyordu.
- [x] Okunabilirlik analizinde metin isteme eklenmiyordu (f-string hatası); karşılaştırılan ikinci PDF kapatılmıyordu.
- [x] Gemini embedding modeli (`embedding-001`) kaldırılmış → `gemini-embedding-001`.

### Kararlılık / güvenlik iyileştirmeleri
- [x] Atomik kaydetme (geçici dosya + `os.replace`); Windows'ta kilitli dosya senaryosunda değişiklikler kaybolmuyor.
- [x] Kaydedilmemiş değişiklik uyarısı (çıkış, yeni belge, belge kapatma).
- [x] Parolalı PDF desteği; resim vb. dosyalar PDF'e dönüştürülerek açılıyor (orijinal dosyanın üzerine yazılmıyor).
- [x] Çoklu dosya birleştirmede hatalı dosyalar atlanıp raporlanıyor; tek seferde arayüz güncellemesi.
- [x] Komut satırından / macOS "Birlikte Aç" ile dosya açma.

### Çapraz platform
- [x] Yazılabilir kullanıcı dizinleri (`QStandardPaths`): log, ikon önbelleği; salt okunur kurulumlarda (`.app`, Program Files) çalışır.
- [x] Tema ikonları her açılışta tüm temalar için yeniden üretilmiyor (hızlı açılış).
- [x] HiDPI/Retina keskin görüntüleme; macOS `⌫` tuşu ile silme; `Ctrl+W`, `Ctrl+Q`.
- [x] `llama-cpp-python` derleyici gerektirdiği için `requirements-local-ai.txt`'ye taşındı (CI kurulumu kırılmasın); AI paketleri tembel import ediliyor.
- [x] `tests/` altında pytest testleri ve CI'da (3 platform) ekransız test adımı.

## 🎨 Arayüz ve Çizim Araçları (Aralık 2026)
- [x] Yeni arayüz: tek araç çubuğu, araç şeridi, özellik çubuğu, başlangıç ekranı, açık/koyu/sistem teması. `qt-material` bağımlılığı kaldırıldı.
- [x] Çizim motoru yeniden yazıldı: Türkçe karakterler, taşımada kaybolan ok uçları, boyutlandırmada sıfırlanan yazı biçimi, kalın çizgide kayan şekiller, döndürülmüş sayfalarda yanlış yerleşen notlar.
- [x] Metni izleyen vurgulama; yeni araçlar: altını/üstünü çizme, serbest çizim, ok, dikdörtgen, hazır ve özel damgalar.
- [x] Geri al / Yinele (nesneler, sayfa işlemleri, birleştirme).
- [x] Küçük resimlerin yalnızca görünenlerinin üretilmesi.
- [x] Parolalı belge kaydedilince korumanın kalkması; yazdırma hatası ve sayfa yönü.

### Sonraki adımlar (öneri sırasıyla)
- [x] Belgede metin arama (`Ctrl+F`) ve yer imleri (içindekiler) paneli
- [ ] Sürekli kaydırmalı sayfa görünümü
- [ ] Form alanlarını doldurma
- [ ] İmza ve görsel ekleme
- [ ] Kalıcı karartma (redaction)
- [ ] OCR (Tesseract kurulumu gerekir)
- [ ] Çoklu sayfa seçimi (toplu silme, döndürme, dışa aktarma)
- [ ] Parola koyma/kaldırma, dosya boyutu küçültme, filigran ve sayfa numarası
- [ ] Sayfa ekleme/silme sonrası AI dizininin artımlı güncellenmesi
- [ ] Çeviri altyapısı (Qt Linguist)
- [ ] Artık kullanılmayan `gui/icons/` klasörünün ve derleme betiklerindeki kaydının silinmesi

---

# MantiPDF AI Entegrasyon Görevleri

## ✅ Tamamlananlar (Yapılanlar)

### Hazırlık ve Güvenlik
- [x] `keyring` ve gerekli AI kütüphanelerinin (`openai`, `anthropic`, `google-generativeai`, `langchain`) `requirements.txt`'ye eklenmesi
- [x] `core/security_manager.py` oluşturulması (API anahtarlarının macOS Keychain'de güvenli saklanması)
- [x] AI Ayarları diyaloğunun (`gui/ai_settings_dialog.py`) oluşturulması (OpenAI, Anthropic, Gemini desteği)

### AI Temel Altyapı
- [x] `core/ai_handler.py` modüler yapısının kurulması
- [x] OpenAI, Anthropic ve Google Gemini sağlayıcı entegrasyonları
- [x] `core/pdf_indexer.py` ile PDF içeriklerinin FAISS vektör veritabanına dizinlenmesi (RAG altyapısı)

### Kullanıcı Arayüzü (GUI) Entegrasyonu
- [x] Ana pencereye AI menüsünün eklenmesi
- [x] AI Assistant yan panelinin (`gui/ai_assistant_dock.py`) oluşturulması (Sohbet ve Hızlı Aksiyonlar)
- [x] PDF Viewer üzerinde metin seçme (Text Selection) özelliği
- [x] Seçili metin üzerinde sağ tık AI aksiyonları (Açıkla, Özetle, Çevir)

### AI Özellikleri - Aşama 1 & 2
- [x] Akıllı özetleme (Tüm belge veya seçili alan)
- [x] Anahtar kavram ve ilişki çıkarımı
- [x] PDF ile Sohbet (Belge bazlı soru-cevap)
- [x] Seçili metin analizi (AI ile açıklama)

---

## ⏳ Devam Edenler ve Yapılacaklar

### AI Özellikleri - Aşama 3: Bilgi Yapılandırma (Altyapı Öncelikli)
- [x] **Zihin Haritası ve Bilgi Grafı Altyapısı**: Veri yapısının (JSON/Graph) oluşturulması ve LLM'den bu formatta çıktı alma (StructuringHandler)
- [ ] Zihin haritası görselleştirme (Kullanıcı yöntem belirlediğinde entegre edilecek)
- [x] Zaman çizelgesi (Timeline) çıkarımı (Özellikle raporlar ve tarihsel belgeler için)

### AI Özellikleri - Aşama 4: İş ve Profesyonel
- [x] Sözleşme analizi: Riskli maddelerin ve kritik yükümlülüklerin tespiti
- [x] Fatura / Belge veri çıkarımı: Tablo ve tutar extraction altyapısı
- [x] PDF Form otomatik doldurma asistanı (Tespit ve Öneri)

### Analiz ve Optimizasyon
- [x] Belge karşılaştırma (AI Diff): İki PDF arasındaki anlamsal farkların tespiti
- [x] Bias / Ton ve Okunabilirlik analizi (Metin seviyesi tespiti)
- [x] Metin Yeniden Yazma Geliştirmesi: Akademik dil, sadeleştirme ve farklı ton seçeneklerinin UI'a eklenmesi

### Gelişmiş Özellikler & Yayın
- [x] Yerel model (Gömülü Llama-cpp) desteğinin tam entegrasyonu (Offline AI)
    - [x] Gerekli bağımlılıkların eklenmesi (llama-cpp-python, huggingface_hub)
    - [x] core/local_ai_manager.py: Model indirme ve dosya yönetimi altyapısı
    - [x] core/ai_handler.py: _call_local metodunun implementasyonu
    - [x] gui/ai_settings_dialog.py: Model indirme UI ve durum göstergesi
- [ ] Multimodal destek: PDF içindeki görsellerin ve diyagramların yorumlanması
- [ ] Kullanıcı alışkanlıklarına göre kişiselleştirme altyapısı
- [x] Performans iyileştirmeleri, log temizliği ve gizlilik odaklı optimizasyonlar
