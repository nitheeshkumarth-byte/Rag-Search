"""Load MiniLM directly with ONNX Runtime and tokenize workplace record chunks."""

from functools import cached_property
from hashlib import file_digest
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.request import urlopen

import numpy as np
import onnxruntime
from tokenizers import Tokenizer


MODEL_BASE = ("https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/"
              "1110a243fdf4706b3f48f1d95db1a4f5529b4d41/")


class MiniLM:
    def __init__(self, model_directory):
        self.directory = Path(model_directory) / "all-MiniLM-L6-v2" / "onnx"
        self.lock = Lock()

    def model_file(self, name, source, expected_hash):
        destination = self.directory / name
        if not destination.is_file():
            self.directory.mkdir(parents=True, exist_ok=True)
            temporary = None
            try:
                with urlopen(MODEL_BASE + source, timeout=90) as response, NamedTemporaryFile(
                    dir=self.directory, delete=False
                ) as output:
                    temporary = Path(output.name)
                    while chunk := response.read(1024 * 1024):
                        output.write(chunk)
                with temporary.open("rb") as downloaded:
                    if file_digest(downloaded, "sha256").hexdigest() != expected_hash:
                        raise ValueError(f"MiniLM file integrity check failed for {name}.")
                temporary.replace(destination)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        return destination

    @cached_property
    def chunk_tokenizer(self):
        path = self.model_file("tokenizer.json", "tokenizer.json",
                               "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037")
        tokenizer = Tokenizer.from_file(str(path))
        tokenizer.no_truncation()
        tokenizer.no_padding()
        return tokenizer

    @cached_property
    def tokenizer(self):
        tokenizer = Tokenizer.from_str(self.chunk_tokenizer.to_str())
        tokenizer.enable_truncation(max_length=256)
        tokenizer.enable_padding(pad_id=0, pad_token="[PAD]", length=256)
        return tokenizer

    @cached_property
    def session(self):
        path = self.model_file("model.onnx", "onnx/model.onnx",
                               "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452")
        options = onnxruntime.SessionOptions()
        options.log_severity_level = 3
        return onnxruntime.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])

    def __call__(self, texts):
        vectors = []
        with self.lock:
            for start in range(0, len(texts), 32):
                encoded = self.tokenizer.encode_batch(list(texts[start:start + 32]))
                ids = np.asarray([item.ids for item in encoded], dtype=np.int64)
                mask = np.asarray([item.attention_mask for item in encoded], dtype=np.int64)
                hidden = self.session.run(None, {
                    "input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids),
                })[0]
                pooled = (hidden * mask[..., None]).sum(axis=1) / np.maximum(mask.sum(axis=1, keepdims=True), 1)
                norm = np.linalg.norm(pooled, axis=1, keepdims=True)
                vectors.extend((pooled / np.maximum(norm, 1e-12)).astype(np.float32))
        return vectors

    def chunks(self, text):
        with self.lock:
            offsets = self.chunk_tokenizer.encode(text, add_special_tokens=False).offsets
        return [text[offsets[start][0]:offsets[min(start + 239, len(offsets) - 1)][1]]
                for start in range(0, len(offsets), 240)] or [text]
