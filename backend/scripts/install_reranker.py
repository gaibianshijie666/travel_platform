"""仅由用户显式运行，下载本地中英双语 BGE 精排模型并校验固定版本的 SHA-256。"""

from pathlib import Path

if __package__:
    from .install_bge import install
else:
    from install_bge import install

BASE_URL = "https://huggingface.co/Xenova/bge-reranker-base/resolve/280bcc27a84e0b898c251e06fddb25171bd9b101/"
MODEL_DIR = Path(__file__).resolve().parents[2] / ".local" / "bge-reranker-base"
FILES = {
    "tokenizer.json": (17098079, "48564c5c7d3fa64d85d95e65414a542385f88b0f128fd8d4163fd7a57f2be05c"),
    "onnx/model_int8.onnx": (278825308, "2059d8ef0b6e935b4845e11b38c9af9e9e2e7b91f69fc99efe03254e0a7da8d3"),
}


if __name__ == "__main__":
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for name, spec in FILES.items():
        install(name, *spec, url=BASE_URL, target=MODEL_DIR)
    print("BGE-Reranker-Base 已就绪。")
