"""Downloads the models at build time, so they ship with the function."""
from pathlib import Path

from huggingface_hub import snapshot_download

MODELS_DIR = Path(__file__).parent / "models"
CONFIG_FILES = ["config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json"]
MODELS = {
    "embedding": ("qdrant/all-MiniLM-L6-v2-onnx", "d13954661f83248295ba75c1ed411eef3b7b936e", "model.onnx"),
    "reranker": ("Xenova/ms-marco-MiniLM-L-6-v2", "a09144355adeed5f58c8ed011d209bf8ee5a1fec", "onnx/model.onnx"),
}

for name, (repo, revision, model_file) in MODELS.items():
    snapshot_download(
        repo, revision=revision, local_dir=MODELS_DIR / name, allow_patterns=[*CONFIG_FILES, model_file]
    )
