import os
import time
import logging
import threading

from core.security_manager import SecurityManager
from core.pdf_indexer import PDFIndexer
from core.local_ai_manager import LocalAIManager
from core.worker import run_in_background
from PyQt6.QtCore import QObject, pyqtSignal, QSettings

logger = logging.getLogger("ai_handler")

class AIHandler(QObject):
    """Central handler for AI requests and provider management."""
    
    # Signals for async communication
    response_received = pyqtSignal(str)
    error_occurred = pyqtSignal(str)
    progress_updated = pyqtSignal(int, str)

    def __init__(self):
        super().__init__()
        self.settings = QSettings("MantiPDF", "AI")
        self.current_provider = self.settings.value("provider", "openai")
        self.indexer = PDFIndexer()
        self.local_manager = LocalAIManager()
        self.indexed_doc_path = None
        self._local_llm = None # Cache for local LLM instance
        self._current_local_model_path = None
        self._lock = threading.Lock()  # Serialises provider calls (llama.cpp is not thread-safe)
        self._indexing_path = None

    def set_provider(self, provider):
        """Sets the active AI provider."""
        self.current_provider = provider
        self.settings.setValue("provider", provider)

    def get_active_model(self):
        """Returns the configured model for the current provider."""
        return self.settings.value(f"{self.current_provider}_model")

    def prepare_pdf_context(self, page_texts, filepath):
        """Indexes the PDF in the background.

        ``page_texts`` must be a list of strings already extracted on the GUI
        thread - PyMuPDF documents must never be used from worker threads.
        """
        if not filepath or self.indexed_doc_path == filepath or self._indexing_path == filepath:
            return
        # Without an embedding provider key there is nothing to do.
        if not (SecurityManager.has_api_key("openai") or SecurityManager.has_api_key("gemini")):
            return

        self._indexing_path = filepath
        self.indexed_doc_path = None
        self.progress_updated.emit(0, "Belge dizinleniyor...")

        def done(ok):
            if self._indexing_path != filepath:
                return  # another document was opened meanwhile
            self._indexing_path = None
            if ok:
                self.indexed_doc_path = filepath
                self.progress_updated.emit(100, "Dizinleme tamamlandı.")
            else:
                self.progress_updated.emit(100, "Dizinleme yapılamadı.")

        def failed(msg):
            self._indexing_path = None
            logger.warning(f"Indexing failed: {msg}")
            self.progress_updated.emit(100, "Dizinleme başarısız.")

        run_in_background(self.indexer.index_texts, list(page_texts), on_result=done, on_error=failed)

    def reset_context(self):
        """Forget the indexed document (e.g. after it was closed or changed)."""
        self.indexed_doc_path = None
        self._indexing_path = None
        self.indexer.clear()

    def generate_response_async(self, prompt, system_prompt="Sen yardımcı bir PDF asistanısın.",
                                use_context=True, on_result=None):
        """Runs generate_response on a worker thread.

        Results are delivered through ``response_received`` / ``error_occurred``
        (and optionally ``on_result``) on the GUI thread.
        """
        self.progress_updated.emit(10, "AI isteği gönderiliyor...")

        def work():
            return self.generate_response(prompt, system_prompt=system_prompt,
                                          use_context=use_context, emit=False)

        def done(result):
            self.progress_updated.emit(100, "Hazır.")
            if result:
                if on_result:
                    on_result(result)
                else:
                    self.response_received.emit(result)

        def failed(msg):
            self.progress_updated.emit(100, "AI isteği başarısız.")
            self.error_occurred.emit(msg)

        run_in_background(work, on_result=done, on_error=failed)

    def run_async(self, fn, *args, on_result=None):
        """Runs an arbitrary blocking AI helper (e.g. StructuringHandler) in background."""
        def failed(msg):
            self.progress_updated.emit(100, "AI isteği başarısız.")
            self.error_occurred.emit(msg)
        run_in_background(fn, *args, on_result=on_result, on_error=failed)

    def generate_response(self, prompt, system_prompt="Sen yardımcı bir PDF asistanısın.", stream=False,
                          use_context=True, emit=True):
        """
        Blocking entry point for generating AI responses with retry and fallback logic.
        Prefer generate_response_async from GUI code.

        When ``emit`` is False no signals are emitted; failures raise RuntimeError.
        """
        with self._lock:
            return self._generate_response_locked(prompt, system_prompt, stream, use_context, emit)

    def _generate_response_locked(self, prompt, system_prompt, stream, use_context, emit):
        # Get list of potential providers
        all_providers = ["openai", "anthropic", "gemini", "kimi", "local"]
        
        # Reorder to start with current preferred provider
        providers_to_try = [self.current_provider] + [p for p in all_providers if p != self.current_provider]
        
        # Add context if requested
        if use_context and self.indexed_doc_path:
            try:
                relevant_docs = self.indexer.similarity_search(prompt)
            except Exception as e:
                logger.warning(f"Context search failed: {e}")
                relevant_docs = []
            context_text = "\n---\n".join([d.page_content for d in relevant_docs])
            system_prompt += f"\n\nPDF BAĞLAMI:\n{context_text}\n\nLütfen SADECE yukarıdaki bağlama dayanarak cevap ver. Eğer cevap bağlamda yoksa, bunu belirt."

        last_error = None
        for provider in providers_to_try:
            api_key = SecurityManager.get_api_key(provider)
            if not api_key and provider != "local":
                continue
                
            if emit:
                self.progress_updated.emit(50, f"{provider.capitalize()} üzerinden yanıt oluşturuluyor...")
            
            # Try the provider (with up to 2 internal retries for transient errors)
            for attempt in range(2):
                try:
                    result = None
                    if provider == "openai":
                        result = self._call_openai(prompt, system_prompt, api_key, stream)
                    elif provider == "anthropic":
                        result = self._call_anthropic(prompt, system_prompt, api_key, stream)
                    elif provider == "gemini":
                        result = self._call_gemini(prompt, system_prompt, api_key, stream)
                    elif provider == "kimi":
                        result = self._call_kimi(prompt, system_prompt, api_key, stream)
                    elif provider == "local":
                        result = self._call_local(prompt, system_prompt, stream)
                    
                    if result:
                        if emit:
                            self.response_received.emit(result)
                        return result
                        
                except Exception as e:
                    last_error = str(e)
                    # If it's a 503 or 429, wait and retry
                    if "503" in last_error or "429" in last_error:
                        time.sleep(1) # Small delay before retry
                        continue
                    else:
                        break # Other errors: try next provider
            
            # If we reach here, this provider failed.
            logger.warning(f"Provider {provider} failed: {last_error}. Trying next available provider...")

        # If all providers failed
        if last_error is None:
            error_msg = "Yapılandırılmış bir AI sağlayıcısı yok. Lütfen AI Ayarları'ndan bir API anahtarı girin veya yerel model indirin."
        else:
            error_msg = f"Tüm AI sağlayıcıları başarısız oldu. Son hata: {last_error}"
        if emit:
            self.error_occurred.emit(error_msg)
            return None
        raise RuntimeError(error_msg)

    def _call_openai(self, prompt, system_prompt, api_key, stream):
        from openai import OpenAI
        client = OpenAI(api_key=api_key)
        model = self.get_active_model() or "gpt-5.4"
        
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt}
            ],
            stream=stream
        )
        
        if stream:
            # Handle streaming logic
            return None
        else:
            return response.choices[0].message.content

    def _call_anthropic(self, prompt, system_prompt, api_key, stream):
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        model = self.get_active_model() or "claude-sonnet-4.6"
        
        message = client.messages.create(
            model=model,
            max_tokens=1024,
            system=system_prompt,
            messages=[
                {"role": "user", "content": prompt}
            ]
        )
        return message.content[0].text

    def _call_gemini(self, prompt, system_prompt, api_key, stream):
        from google import genai
        client = genai.Client(api_key=api_key)
        model_id = self.get_active_model() or "gemini-3.1-flash"
        
        full_prompt = f"{system_prompt}\n\nKullanıcı İstemi: {prompt}"
        # This will raise exception on 503/429 for the caller to handle
        response = client.models.generate_content(model=model_id, contents=full_prompt)
        return response.text

    def _call_kimi(self, prompt, system_prompt, api_key, stream):
        """Kimi (Moonshot) is OpenAI-compatible."""
        from openai import OpenAI
        client = OpenAI(api_key=api_key, base_url="https://api.moonshot.cn/v1")
        model = self.get_active_model() or "kimi-k2.6"
        
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt}
            ],
            stream=stream
        )
        return response.choices[0].message.content

    def _call_local(self, prompt, system_prompt, stream):
        """Uses llama-cpp-python to generate responses from a local GGUF model."""
        try:
            model_name = self.settings.value("local_model_name", "Llama 3.2 3B (Dengeli)")
            model_path = self.local_manager.get_model_path(model_name)
            
            if not model_path:
                raise Exception(f"Yerel model dosyası bulunamadı. Lütfen ayarlardan '{model_name}' modelini indirin.")
            
            # Lazy load the local LLM
            if self._local_llm is None or self._current_local_model_path != model_path:
                from llama_cpp import Llama
                self.progress_updated.emit(20, "Yerel model belleğe yükleniyor (bu biraz zaman alabilir)...")
                self._local_llm = Llama(
                    model_path=model_path,
                    n_ctx=2048, # Context window
                    n_threads=os.cpu_count(),
                    verbose=False
                )
                self._current_local_model_path = model_path
            
            self.progress_updated.emit(60, "Yerel model yanıt üretiyor...")
            
            # Format prompt for instruct models
            formatted_prompt = f"<|system|>\n{system_prompt}\n<|user|>\n{prompt}\n<|assistant|>\n"
            
            response = self._local_llm(
                formatted_prompt,
                max_tokens=512,
                stop=["<|end|>", "</s>", "<|eot_id|>"],
                echo=False
            )
            
            result = response["choices"][0]["text"].strip()
            return result
            
        except Exception as e:
            logger.error(f"Lokal AI Hatası: {e}")
            raise Exception(f"Yerel model çalıştırılamadı: {str(e)}")
