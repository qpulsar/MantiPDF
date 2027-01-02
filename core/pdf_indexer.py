import logging
import re

from core.pdf_search import fold
from core.security_manager import SecurityManager

logger = logging.getLogger("pdf_indexer")


def keyword_passages(page_texts, question, count=5, size=1000):
    """Passages sharing the most words with the question; works offline."""
    passages = []
    for number, text in enumerate(page_texts, 1):
        text = text.strip()
        passages += [f"[Sayfa {number}] {text[i:i + size]}" for i in range(0, len(text), size)]
    # Word beginnings: Turkish suffixes change the rest of a word
    stems = {w[:5] for w in re.findall(r"\w{3,}", fold(question))}
    folded = [fold(p) for p in passages]
    weight = {s: 1 / (1 + sum(s in f for f in folded)) for s in stems}
    score = [sum(w for s, w in weight.items() if s in f) for f in folded]
    best = sorted(range(len(passages)), key=lambda i: (-score[i], i))[:count]
    return [passages[i] for i in sorted(best)]


class PDFIndexer:
    """Handles indexing of PDF content for RAG.

    Heavy dependencies (langchain, FAISS) are imported lazily so that the
    application still starts when the optional AI packages are missing.
    """

    EMBEDDING_PROVIDERS = ("openai", "gemini")

    def __init__(self):
        self.vector_store = None
        self.embeddings = None

    def clear(self):
        self.vector_store = None

    def initialize_embeddings(self, provider):
        """Creates the embedding model of ``provider``; False without a key."""
        self.embeddings = None
        api_key = SecurityManager.get_api_key(provider)
        if not api_key:
            return False
        if provider == "openai":
            from langchain_openai import OpenAIEmbeddings
            self.embeddings = OpenAIEmbeddings(openai_api_key=api_key)
        elif provider == "gemini":
            from langchain_google_genai import GoogleGenerativeAIEmbeddings
            # "models/embedding-001" was retired (404); use the current model
            self.embeddings = GoogleGenerativeAIEmbeddings(google_api_key=api_key,
                                                           model="models/gemini-embedding-001")
        return self.embeddings is not None

    def index_texts(self, page_texts, provider):
        """Sends the texts to ``provider`` to build the index.

        Only call this to answer a question of the user, never on opening a
        document. Safe to call from a worker thread.
        """
        self.vector_store = None
        if not self.initialize_embeddings(provider):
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
        self.vector_store = FAISS.from_documents(splits, self.embeddings)
        return True

    def similarity_search(self, query, k=3):
        if not self.vector_store:
            return []
        return self.vector_store.similarity_search(query, k=k)
