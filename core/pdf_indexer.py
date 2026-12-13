import logging

from core.security_manager import SecurityManager

logger = logging.getLogger("pdf_indexer")


class PDFIndexer:
    """Handles indexing of PDF content for RAG.

    Heavy dependencies (langchain, FAISS) are imported lazily so that the
    application still starts when the optional AI packages are missing.
    """

    def __init__(self):
        self.vector_store = None
        self.embeddings = None

    def clear(self):
        self.vector_store = None

    def initialize_embeddings(self, provider=None):
        """Initializes the embedding model. Tries OpenAI, then Gemini."""
        providers = [provider] if provider else ["openai", "gemini"]
        for prov in providers:
            api_key = SecurityManager.get_api_key(prov)
            if not api_key:
                continue
            try:
                if prov == "openai":
                    from langchain_openai import OpenAIEmbeddings
                    self.embeddings = OpenAIEmbeddings(openai_api_key=api_key)
                    return True
                if prov == "gemini":
                    from langchain_google_genai import GoogleGenerativeAIEmbeddings
                    # "models/embedding-001" was retired (404); use the current model
                    self.embeddings = GoogleGenerativeAIEmbeddings(google_api_key=api_key,
                                                                   model="models/gemini-embedding-001")
                    return True
            except Exception as e:
                logger.warning(f"Embedding provider {prov} unavailable: {e}")
        return False

    def index_texts(self, page_texts):
        """Indexes a list of page texts. Safe to call from a worker thread."""
        if not self.embeddings and not self.initialize_embeddings():
            return False

        from langchain_community.vectorstores import FAISS
        from langchain_text_splitters import RecursiveCharacterTextSplitter
        from langchain_core.documents import Document

        documents = [
            Document(page_content=text, metadata={"page": page_num, "source": "pdf"})
            for page_num, text in enumerate(page_texts)
            if text and text.strip()
        ]
        if not documents:
            return False

        splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
        splits = splitter.split_documents(documents)
        try:
            self.vector_store = FAISS.from_documents(splits, self.embeddings)
        except Exception:
            # Embedding model may be invalid/expired: re-initialise next time
            self.embeddings = None
            raise
        return True

    def index_document(self, fitz_doc):
        """Backward compatible wrapper. Must be called on the GUI thread."""
        return self.index_texts([page.get_text() for page in fitz_doc])

    def similarity_search(self, query, k=3):
        if not self.vector_store:
            return []
        return self.vector_store.similarity_search(query, k=k)
