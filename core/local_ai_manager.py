import os
import threading
from PyQt6.QtCore import QObject, pyqtSignal, QStandardPaths

class LocalAIManager(QObject):
    """Manages local AI model files and downloading."""
    
    download_progress = pyqtSignal(int, str)
    download_completed = pyqtSignal(bool, str)
    
    # Predefined models for the user to choose from
    RECOMMENDED_MODELS = {
        "Llama 3.2 3B (Dengeli)": {
            "repo_id": "bartowski/Llama-3.2-3B-Instruct-GGUF",
            "filename": "Llama-3.2-3B-Instruct-Q4_K_M.gguf",
            "size": "2.2 GB"
        },
        "Phi-3 Mini (Hızlı)": {
            "repo_id": "microsoft/Phi-3-mini-4k-instruct-gguf",
            "filename": "Phi-3-mini-4k-instruct-q4.gguf",
            "size": "2.3 GB"
        }
    }

    def __init__(self):
        super().__init__()
        # Models live in the user's home (works on macOS, Windows and Linux)
        self.models_dir = os.path.join(os.path.expanduser("~"), ".mantipdf", "models")
        try:
            os.makedirs(self.models_dir, exist_ok=True)
        except OSError:
            # Fall back to the platform specific app data directory
            base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
            self.models_dir = os.path.join(base or os.getcwd(), "models")
            os.makedirs(self.models_dir, exist_ok=True)

    def get_model_path(self, model_name):
        """Returns the absolute path to a model file if it exists."""
        model_info = self.RECOMMENDED_MODELS.get(model_name)
        if not model_info:
            return None
        
        path = os.path.join(self.models_dir, model_info["filename"])
        return path if os.path.exists(path) else None

    def is_model_installed(self, model_name):
        """Checks if the specified model is already downloaded."""
        return self.get_model_path(model_name) is not None

    def download_model(self, model_name):
        """Starts a background thread to download the model."""
        model_info = self.RECOMMENDED_MODELS.get(model_name)
        if not model_info:
            self.download_completed.emit(False, "Geçersiz model adı.")
            return

        thread = threading.Thread(target=self._download_task, args=(model_info,), daemon=True)
        thread.start()

    def _download_task(self, model_info):
        """Internal download task runner."""
        try:
            self.download_progress.emit(0, "Bağlantı kuruluyor...")
            
            from huggingface_hub import hf_hub_download  # lazy: optional dependency
            # Note: hf_hub_download doesn't natively expose incremental progress easily 
            # without complex callbacks, but for a start we'll use the basic version.
            path = hf_hub_download(
                repo_id=model_info["repo_id"],
                filename=model_info["filename"],
                local_dir=self.models_dir
            )
            
            if os.path.exists(path):
                self.download_completed.emit(True, path)
            else:
                self.download_completed.emit(False, "Dosya kaydedilemedi.")
                
        except Exception as e:
            self.download_completed.emit(False, str(e))

    def get_installed_models(self):
        """Returns a list of model names that are currently installed."""
        installed = []
        for name in self.RECOMMENDED_MODELS:
            if self.is_model_installed(name):
                installed.append(name)
        return installed
