import os
import time
import logging
import threading

from core.security_manager import SecurityManager
from core.pdf_indexer import PDFIndexer, keyword_passages
from core.local_ai_manager import LocalAIManager
from core.worker import run_in_background
from PyQt6.QtCore import QObject, pyqtSignal, QSettings

logger = logging.getLogger("ai_handler")

LOCAL_CONTEXT = 4096  # tokens; the limit of the Phi-3 4k model
LOCAL_ANSWER = 512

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
        self.document_key = None      # document the next question is about
        self._page_texts = []
        self._indexed_for = None      # (document key, provider) of the vector index
        self._local_llm = None # Cache for local LLM instance
        self._current_local_model_path = None
        self._lock = threading.Lock()  # Serialises provider calls (llama.cpp is not thread-safe)

    def set_provider(self, provider):
        """Sets the active AI provider."""
        self.current_provider = provider
        self.settings.setValue("provider", provider)

    def reload_provider(self):
        """Picks up the provider chosen in the settings dialog."""
        self.settings.sync()
        self.current_provider = self.settings.value("provider", "openai")

    def get_active_model(self):
        """Returns the configured model for the current provider."""
        return self.settings.value(f"{self.current_provider}_model")

    def set_document(self, key, page_texts):
        """Remembers the text of the open document for the next question.

        Purely local: no key is read and nothing is sent until a question is
        asked. ``page_texts`` must already be extracted on the GUI thread.
        """
        self.document_key = key
        self._page_texts = list(page_texts)

    def reset_context(self):
        """Forget the document (e.g. after it was closed or changed)."""
        self.document_key = None
        self._page_texts = []
        self._indexed_for = None
        self.indexer.clear()

    def _document_context(self, question, key, page_texts):
        """Passages relevant to the question. Runs on the worker thread.

        The text only ever goes to the provider the user selected; providers
        without an embedding service (and the local model) use a local search.
        """
        provider = self.current_provider
        if provider in PDFIndexer.EMBEDDING_PROVIDERS:
            try:
                if self._indexed_for != (key, provider) or self.indexer.vector_store is None:
                    self._indexed_for = None
                    if self.indexer.index_texts(page_texts, provider):
                        self._indexed_for = (key, provider)
                if self._indexed_for:
                    return [d.page_content for d in self.indexer.similarity_search(question)]
            except Exception as e:
                logger.warning(f"Semantic search failed, using local search: {e}")
        return keyword_passages(page_texts, question)

    def generate_response_async(self, prompt, system_prompt="Sen yardımcı bir PDF asistanısın.",
                                use_context=True, on_result=None):
        """Runs generate_response on a worker thread.

        Results are delivered through ``response_received`` / ``error_occurred``
        (and optionally ``on_result``) on the GUI thread.
        """
        self.progress_updated.emit(10, "AI isteği gönderiliyor...")
        # Snapshot: another document may be opened before the worker starts
        document = (self.document_key, self._page_texts) if use_context and self.document_key else None

        def work():
            return self.generate_response(prompt, system_prompt=system_prompt,
                                          use_context=use_context, emit=False, document=document)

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
                          use_context=True, emit=True, document=None):
        """
        Blocking entry point for generating AI responses with retry and fallback logic.
        Prefer generate_response_async from GUI code.

        When ``emit`` is False no signals are emitted; failures raise RuntimeError.
        """
        with self._lock:
            return self._generate_response_locked(prompt, system_prompt, stream, use_context, emit, document)

    def _generate_response_locked(self, prompt, system_prompt, stream, use_context, emit, document=None):
        # Get list of potential providers
        all_providers = ["openai", "anthropic", "gemini", "kimi", "local"]
        
        # Reorder to start with current preferred provider
        providers_to_try = [self.current_provider] + [p for p in all_providers if p != self.current_provider]
        if self.current_provider == "local":
            # Choosing the local model means: nothing leaves this computer
            providers_to_try = ["local"]
        
        # Add context if requested
        if use_context and document:
            context_text = "\n---\n".join(self._document_context(prompt, *document))
            if context_text:
                system_prompt += f"\n\nPDF BAĞLAMI:\n{context_text}\n\nLütfen SADECE yukarıdaki bağlama dayanarak cevap ver. Eğer cevap bağlamda yoksa, bunu belirt."

        last_error = None
        for provider in providers_to_try:
            api_key = SecurityManager.get_api_key(provider) if provider != "local" else None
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
        elif self.current_provider == "local":
            error_msg = f"Yerel model yanıt veremedi; metin hiçbir yere gönderilmedi. Hata: {last_error}"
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
                    n_ctx=LOCAL_CONTEXT,
                    n_threads=os.cpu_count(),
                    verbose=False
                )
                self._current_local_model_path = model_path
            
            self.progress_updated.emit(60, "Yerel model yanıt üretiyor...")
            
            # No cloud fallback exists for long texts: shorten them to fit the model
            def tokens(text):
                return self._local_llm.tokenize(text.encode("utf-8"), add_bos=False)
            room = max(0, LOCAL_CONTEXT - LOCAL_ANSWER - 64 - len(tokens(system_prompt)))
            prompt_tokens = tokens(prompt)
            shortened = len(prompt_tokens) > room
            if shortened:
                prompt = self._local_llm.detokenize(prompt_tokens[:room]).decode("utf-8", "ignore")

            # Format prompt for instruct models
            formatted_prompt = f"<|system|>\n{system_prompt}\n<|user|>\n{prompt}\n<|assistant|>\n"
            
            response = self._local_llm(
                formatted_prompt,
                max_tokens=LOCAL_ANSWER,
                stop=["<|end|>", "</s>", "<|eot_id|>"],
                echo=False
            )
            
            result = response["choices"][0]["text"].strip()
            if result and shortened:
                result += "\n\n(Metin yerel model için uzun olduğundan yalnızca baş kısmı kullanıldı.)"
            return result
            
        except Exception as e:
            logger.error(f"Lokal AI Hatası: {e}")
            raise Exception(f"Yerel model çalıştırılamadı: {str(e)}")
